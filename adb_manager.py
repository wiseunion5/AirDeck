"""
Backend manager untuk AirDeck.
Mengelola deteksi perangkat ADB (USB & Wi-Fi), pairing Wireless Debugging,
konversi USB -> Wi-Fi, Tailscale, peluncuran scrcpy, transfer file, dan kontrol cepat.
"""

from __future__ import annotations

import collections
import ctypes
import glob
import json
import os
import posixpath
import re
import shutil
import socket
import struct
import subprocess
import sys
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

_CONFIG_LOCK = threading.Lock()

if sys.platform == "win32":
    import ctypes.wintypes

    _user32_adb = ctypes.WinDLL("user32", use_last_error=True)
    _user32_adb.PostMessageW.argtypes = [
        ctypes.wintypes.HWND,
        ctypes.wintypes.UINT,
        ctypes.wintypes.WPARAM,
        ctypes.wintypes.LPARAM,
    ]
    _user32_adb.PostMessageW.restype = ctypes.wintypes.BOOL
else:
    _user32_adb = None

if getattr(sys, "frozen", False):
    BASE_DIR = Path(sys.executable).resolve().parent
    RESOURCE_DIR = Path(getattr(sys, "_MEIPASS", BASE_DIR))
else:
    BASE_DIR = Path(__file__).resolve().parent
    RESOURCE_DIR = BASE_DIR

CONFIG_FILE = BASE_DIR / "config.json"

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def is_tailscale_serial(serial: str) -> bool:
    """Cek apakah serial ADB memakai IP CGNAT Tailscale (100.64.0.0/10)."""
    host = serial.split(":", 1)[0].strip()
    parts = host.split(".")
    if len(parts) != 4:
        return False
    try:
        oct1, oct2 = int(parts[0]), int(parts[1])
        return oct1 == 100 and 64 <= oct2 <= 127
    except ValueError:
        return False


@dataclass
class DeviceInfo:
    serial: str
    state: str
    model: str
    connection_type: str  # "USB", "Wi-Fi", atau "Tailscale"
    hw_id: str = ""
    available_transports: Tuple[str, ...] = ()
    transport_serials: Tuple[str, ...] = ()

    @property
    def priority(self) -> int:
        if self.connection_type == "USB":
            return 0
        if self.connection_type == "Wi-Fi":
            if self.serial.startswith("adb-") or "_adb-tls" in self.serial:
                return 2
            return 1
        return 3  # Tailscale

    @property
    def display_label(self) -> str:
        status = "" if self.state == "device" else f" [{self.state}]"
        transports = self.available_transports or (self.connection_type,)
        joined = " • ".join(transports)
        return f"{self.model} ({joined}){status}"


@dataclass
class MdnsService:
    name: str
    service_type: str  # _adb-tls-connect._tcp atau _adb-tls-pairing._tcp
    address: str  # ip:port

    @property
    def kind_label(self) -> str:
        if "pairing" in self.service_type:
            return "Pairing"
        return "Connect"


DEFAULT_CONFIG = {
    "last_wifi_address": "",
    "tailscale_address": "",
    "mode": "virtual_screen_off",  # virtual_screen_off | virtual_display | normal
    "quality": "auto",  # auto | ultralow | low | balanced | high
    "virtual_display_size": "720x1600/300",
    "audio_enabled": True,
    "always_on_top": False,
    "power_off_on_close": True,
    "forward_notifications": True,
    "battery_alerts_enabled": True,
    "auto_usb_to_wifi": True,
    "encrypted_pin": "",
    "saved_devices": [],
    "mirror_window_x": None,
    "mirror_window_y": None,
    "mirror_window_w": 372,
    "mirror_window_h": 584,
    "app_window_x": None,
    "app_window_y": None,
    "app_window_w": 880,
    "app_window_h": 632,
    "app_window_zoomed": False,
}

QUALITY_PRESETS = {
    "auto": {"label": "Otomatis (Adaptif — Rekomendasi)", "short": "Auto", "max_size": "1024", "bitrate": "4M", "fps": "60"},
    "ultralow": {"label": "Ultra Stabil (Jaringan Patah-patah)", "short": "Ultra Stabil", "max_size": "640", "bitrate": "1M", "fps": "24"},
    "low": {"label": "Hemat (Wi-Fi Lemah / 4G)", "short": "Hemat", "max_size": "720", "bitrate": "2M", "fps": "30"},
    "balanced": {"label": "Seimbang (Wi-Fi Normal)", "short": "Seimbang", "max_size": "1024", "bitrate": "4M", "fps": "60"},
    "high": {"label": "HD Tajam (USB / Wi-Fi Kencang)", "short": "HD", "max_size": "1600", "bitrate": "8M", "fps": "60"},
}

QUALITY_LADDER = ("ultralow", "low", "balanced", "high")


class _ICMP_ECHO_REPLY(ctypes.Structure):
    _fields_ = [
        ("Address", ctypes.c_uint32),
        ("Status", ctypes.c_uint32),
        ("RoundTripTime", ctypes.c_uint32),
        ("DataSize", ctypes.c_uint16),
        ("Reserved", ctypes.c_uint16),
        ("Data", ctypes.c_void_p),
        ("Options_Ttl", ctypes.c_ubyte),
        ("Options_Tos", ctypes.c_ubyte),
        ("Options_Flags", ctypes.c_ubyte),
        ("Options_OptionsSize", ctypes.c_ubyte),
        ("Options_OptionsData", ctypes.c_void_p),
        ("_pad", ctypes.c_ubyte * 64),
    ]


_ICMP_READY = False
try:
    _iphlpapi = ctypes.windll.iphlpapi
    _iphlpapi.IcmpCreateFile.restype = ctypes.wintypes.HANDLE
    _iphlpapi.IcmpCloseHandle.argtypes = [ctypes.wintypes.HANDLE]
    _iphlpapi.IcmpCloseHandle.restype = ctypes.wintypes.BOOL
    _iphlpapi.IcmpSendEcho.argtypes = [
        ctypes.wintypes.HANDLE,
        ctypes.wintypes.DWORD,
        ctypes.c_void_p,
        ctypes.wintypes.WORD,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.wintypes.DWORD,
        ctypes.wintypes.DWORD,
    ]
    _iphlpapi.IcmpSendEcho.restype = ctypes.wintypes.DWORD
    _ICMP_READY = True
except Exception:
    _iphlpapi = None


def ping_host_ms(host_ip: str, timeout_ms: int = 750) -> Optional[int]:
    """
    Ukur latensi jaringan (ms) langsung dari kernel Windows (iphlpapi IcmpSendEcho).
    0 beban CPU di HP Android dan 0 spawn proses ADB. Mengembalikan None jika timeout/putus.
    """
    if not _ICMP_READY or not host_ip:
        return None
    ip_only = host_ip.split(":", 1)[0].strip()
    try:
        packed = socket.inet_aton(ip_only)
    except OSError:
        return None
    handle = _iphlpapi.IcmpCreateFile()
    if not handle or handle == ctypes.c_void_p(-1).value:
        return None
    try:
        addr = struct.unpack("<I", packed)[0]
        payload = b"airdeck1"
        reply = _ICMP_ECHO_REPLY()
        cnt = _iphlpapi.IcmpSendEcho(
            handle,
            addr,
            payload,
            len(payload),
            None,
            ctypes.byref(reply),
            ctypes.sizeof(reply),
            timeout_ms,
        )
        if cnt > 0 and reply.Status == 0:
            return int(reply.RoundTripTime)
        return None
    except Exception:
        return None
    finally:
        try:
            _iphlpapi.IcmpCloseHandle(handle)
        except Exception:
            pass


def pick_initial_quality(conn_type: str, rtt_ms: Optional[int] = None) -> str:
    """Pilih preset kualitas awal terbaik berdasarkan jenis jalur (USB/Wi-Fi/Tailscale) dan latensi."""
    if conn_type == "USB":
        return "high"
    if conn_type == "Wi-Fi":
        # Wi-Fi langsung di Seimbang (1024p/4M/60fps) agar stabil tanpa bolak-balik restart ke HD Tajam
        if rtt_ms is None or rtt_ms <= 80:
            return "balanced"
        if rtt_ms <= 160:
            return "low"
        return "ultralow"
    # Tailscale (beda Wi-Fi / seluler)
    if rtt_ms is None:
        return "low"
    if rtt_ms <= 45:
        return "balanced"
    if rtt_ms <= 120:
        return "low"
    return "ultralow"


def evaluate_adaptive_quality(
    current_tier: str,
    conn_type: str,
    rtt_ms: Optional[int],
    jitter_ms: int = 0,
    lag_events: int = 0,
    icmp_ever_ok: bool = True,
) -> str:
    """
    Evaluasi satu sampel jaringan untuk mode Otomatis (Adaptif).
    Mengembalikan:
      'down' -> jaringan benar-benar melambat/patah-patah untuk tier saat ini (turunkan),
      'up'   -> jaringan sangat kencang & stabil untuk naik 1 tier,
      'hold' -> pertahankan tier saat ini.
    """
    if current_tier not in QUALITY_LADDER:
        current_tier = "balanced"
    idx = QUALITY_LADDER.index(current_tier)

    if conn_type == "USB":
        return "up" if idx < len(QUALITY_LADDER) - 1 else "hold"

    # Cek kondisi turun: hanya saat frame drop beruntun nyata (>=3) atau timeout ICMP pada jaringan yang sebelumnya merespons ICMP
    if lag_events >= 3:
        return "down" if idx > 0 else "hold"
    if rtt_ms is None:
        if not icmp_ever_ok:
            return "hold"
        return "down" if idx > 0 else "hold"

    down_limits = {
        "high": (45, 35),       # (max_rtt_ms, max_jitter_ms)
        "balanced": (110, 85),
        "low": (210, 140),
        "ultralow": (99999, 99999),
    }
    max_rtt, max_jit = down_limits[current_tier]
    if rtt_ms > max_rtt or jitter_ms > max_jit:
        return "down" if idx > 0 else "hold"

    # Cek kondisi naik (histeresis lebar & tahan jalur nirkabel maksimal di 'balanced' agar 0 ping-pong)
    if idx >= len(QUALITY_LADDER) - 1:
        return "hold"

    next_tier = QUALITY_LADDER[idx + 1]
    if conn_type in ("Wi-Fi", "Tailscale") and next_tier == "high":
        return "hold"

    up_limits = {
        "low": (75, 35),
        "balanced": (45, 25),
        "high": (10, 8),
    }
    req_rtt, req_jit = up_limits[next_tier]
    if rtt_ms <= req_rtt and jitter_ms <= req_jit:
        return "up"
    return "hold"

VIRTUAL_DISPLAY_PRESETS = {
    "720x1600/300": "720x1600 (HD+ Portrait)",
    "1080x1920/420": "1080x1920 (Full HD)",
    "1280x720/200": "1280x720 (Mode Landscape / Desktop)",
}


def load_config() -> dict:
    cfg = dict(DEFAULT_CONFIG)
    if CONFIG_FILE.exists():
        try:
            data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                cfg.update(data)
        except Exception:
            pass
    if not cfg.get("saved_devices") and (cfg.get("last_wifi_address") or cfg.get("tailscale_address")):
        cfg["saved_devices"] = [
            {
                "name": "HP Utama",
                "wifi": cfg.get("last_wifi_address", ""),
                "tailscale": cfg.get("tailscale_address", ""),
            }
        ]
    return cfg


def save_config(cfg: dict) -> None:
    tmp_path = CONFIG_FILE.with_name(f".config_{uuid.uuid4().hex[:8]}.tmp")
    try:
        with _CONFIG_LOCK:
            payload = json.dumps(dict(cfg), indent=2, ensure_ascii=False)
            tmp_path.write_text(payload, encoding="utf-8")
            os.replace(tmp_path, CONFIG_FILE)
    except Exception:
        try:
            if tmp_path.exists():
                tmp_path.unlink()
        except OSError:
            pass


def _find_binary(name: str, winget_patterns: List[str]) -> Optional[str]:
    # 1. Prioritaskan folder portable tools/ di sebelah AirDeck.exe
    exe_name = name if name.lower().endswith(".exe") else f"{name}.exe"
    for candidate in (
        BASE_DIR / "tools" / exe_name,
        BASE_DIR / "tools" / "scrcpy" / exe_name,
        BASE_DIR / "tools" / "platform-tools" / exe_name,
    ):
        if candidate.exists():
            return str(candidate)

    # 2. Cek PATH sistem
    found = shutil.which(name)
    if found:
        return found

    # 3. Fallback paket WinGet
    local_app = os.environ.get("LOCALAPPDATA", "")
    if local_app:
        winget_root = os.path.join(local_app, "Microsoft", "WinGet", "Packages")
        for pattern in winget_patterns:
            matches = glob.glob(os.path.join(winget_root, pattern), recursive=True)
            if matches:
                return matches[0]
    return None


def extract_otp_code(title: str, text: str) -> Optional[str]:
    """Ekstrak kode OTP 4-8 digit jika teks notifikasi mengandung konteks OTP/verifikasi."""
    combined = f"{title} {text}".strip()
    if not combined:
        return None
    # Wajib cocok dengan batas kata agar tidak terpicu 'pinjaman', 'shopping', 'pemasukan', 'barcode', dll.
    if not re.search(
        r"(?i)\b(?:otp|kode|code|verifikasi|verification|sandi|rahasia|login|masuk|pin|token|auth|passcode|m-?pin)\b",
        combined,
    ):
        return None

    # Hapus pola nominal uang (Rp 50.000 / IDR 100000) dan nomor telepon (+62 / 08xxx)
    cleaned = re.sub(r"(?i)\b(?:rp|idr)\.?\s*\d[\d.,]*", " ", combined)
    cleaned = re.sub(r"(?<!\d)(?:\+62|62|0)8\d(?:[\s-]?\d){7,11}(?!\d)", " ", cleaned)
    # Normalisasi OTP berpemisah 3+3 (mis. 123-456 atau 123 456) menjadi 6 digit utuh
    cleaned = re.sub(r"(?<!\d)(\d{3})[-\s](\d{3})(?!\d)", r"\1\2", cleaned)

    # Prioritas 1a: angka 4-8 digit setelah kata kunci dalam kalimat yang sama (tidak menyeberangi '.'/'!'/'?')
    near_after = re.search(
        r"(?i)\b(?:otp|kode(?:\s+verifikasi|\s+otp|\s+login|\s+masuk|\s+rahasia)?|code|passcode|m-?pin|pin|token|sandi)\b[^.!?\r\n]{0,32}?(?<!\d)(\d{4,8})(?!\d)",
        cleaned,
    )
    if near_after:
        return near_after.group(1)

    # Prioritas 1b: angka 4-8 digit tepat sebelum kata kunci dalam kalimat yang sama (mis. '482910 adalah kode OTP Anda')
    near_before = re.search(
        r"(?i)(?<!\d)(\d{4,8})(?!\d)[^.!?\r\n]{0,24}?\b(?:adalah\s+)?(?:otp|kode|code|passcode|verifikasi|verification|pin|token|sandi)\b",
        cleaned,
    )
    if near_before:
        return near_before.group(1)

    # Prioritas 2: kandidat 4-8 digit berdiri sendiri, hindari tahun (2020-2035) jika ada kandidat lain
    matches = re.findall(r"(?<!\d)(\d{4,8})(?!\d)", cleaned)
    if not matches:
        return None
    non_years = [m for m in matches if not (len(m) == 4 and 2020 <= int(m) <= 2035)]
    pool = non_years or matches
    six_digit = [m for m in pool if len(m) == 6]
    return six_digit[0] if six_digit else pool[0]


class AdbScrcpyManager:
    def __init__(self, logger: Optional[Callable[[str], None]] = None) -> None:
        self.logger = logger or (lambda msg: None)
        self.adb_path = _find_binary(
            "adb",
            [
                "Google.PlatformTools*\\**\\adb.exe",
                "Genymobile.scrcpy*\\**\\adb.exe",
            ],
        )
        self.scrcpy_path = _find_binary(
            "scrcpy",
            [
                "Genymobile.scrcpy*\\**\\scrcpy.exe",
            ],
        )
        self.scrcpy_process: Optional[subprocess.Popen] = None
        self.active_virtual_display_id: Optional[int] = None
        self.active_mode: str = "normal"
        self.active_quality: str = "balanced"
        self.active_texture_size: Optional[Tuple[int, int]] = None
        self.video_ready: bool = False
        self._brightness_lock = threading.Lock()
        self._saved_brightness: Dict[str, Tuple[str, str, str]] = {}
        self._brightness_timers: Dict[str, threading.Timer] = {}
        self._stealth_hold_until: Dict[str, float] = {}
        self._brand_cache: dict = {}
        self._hw_serial_cache: dict = {}
        self._android_ver_cache: dict = {}
        self._notif_known_keys: dict = {}
        self._notif_use_cmd_list: Dict[str, bool] = {}
        self._notif_dyn_cursor: Dict[str, int] = {}
        self.write_scrcpy_log: bool = True
        self._stream_lag_events: int = 0
        self._lag_lock = threading.Lock()

    def consume_stream_lag_events(self) -> int:
        with self._lag_lock:
            val = self._stream_lag_events
            self._stream_lag_events = 0
            return val

    def log(self, message: str) -> None:
        self.logger(message)

    def check_tools(self) -> Tuple[bool, str]:
        missing = []
        if not self.adb_path:
            missing.append("adb")
        if not self.scrcpy_path:
            missing.append("scrcpy")
        if missing:
            return False, f"Tool belum ditemukan: {', '.join(missing)}"
        return True, f"Siap (ADB & scrcpy terdeteksi)"

    def _run_adb(self, args: List[str], timeout: int = 15) -> Tuple[int, str, str]:
        if not self.adb_path:
            return 1, "", "adb.exe tidak ditemukan."
        cmd = [self.adb_path, *args]
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=timeout,
                creationflags=CREATE_NO_WINDOW,
                encoding="utf-8",
                errors="replace",
            )
            return proc.returncode, proc.stdout.strip(), proc.stderr.strip()
        except subprocess.TimeoutExpired:
            return 1, "", "Perintah ADB timeout (HP tidak merespons)."
        except Exception as exc:
            return 1, "", str(exc)

    def list_devices(self) -> List[DeviceInfo]:
        code, out, err = self._run_adb(["devices", "-l"], timeout=10)
        if code != 0:
            self.log(f"Gagal membaca daftar perangkat: {err or out}")
            return []

        devices: List[DeviceInfo] = []
        for line in out.splitlines()[1:]:
            line = line.strip()
            if not line:
                continue
            parts = line.split()
            if len(parts) < 2:
                continue
            serial, state = parts[0], parts[1]
            model_match = re.search(r"model:(\S+)", line)
            model = model_match.group(1).replace("_", " ") if model_match else "Android"
            if is_tailscale_serial(serial):
                conn_type = "Tailscale"
            elif ":" in serial or serial.startswith("adb-") or "_adb-tls" in serial:
                conn_type = "Wi-Fi"
            else:
                conn_type = "USB"
            devices.append(
                DeviceInfo(
                    serial=serial,
                    state=state,
                    model=model,
                    connection_type=conn_type,
                )
            )
        devices.sort(key=lambda d: (0 if d.state == "device" else 1, d.priority, d.serial))
        return devices

    def evict_serial_cache(self, serial: str) -> None:
        """Bersihkan cache berbasis serial IP ketika perangkat putus/offline (mencegah keracunan DHCP)."""
        if not serial:
            return
        if ":" in serial or serial.startswith("adb-"):
            self._hw_serial_cache.pop(serial, None)
            self._brand_cache.pop(serial, None)

    def get_hardware_serial(self, dev: DeviceInfo) -> str:
        """Ambil ID perangkat keras unik (ro.serialno) agar beberapa jalur dari 1 HP digabung menjadi 1 entri."""
        serial = dev.serial
        if serial in self._hw_serial_cache:
            return self._hw_serial_cache[serial]
        # Jalur USB murni: serial ADB sudah merupakan hardware serial
        if dev.connection_type == "USB" and ":" not in serial and not serial.startswith("adb-"):
            self._hw_serial_cache[serial] = serial
            return serial
        # Jalur Wireless Debugging mDNS: adb-<HW_SERIAL>-<rand>._adb-tls-connect._tcp (aman untuk serial bertanda '-')
        if serial.startswith("adb-"):
            head = serial.split(".", 1)[0][4:]
            if "-" in head:
                hw_mdns = head.rsplit("-", 1)[0].strip()
                if hw_mdns and hw_mdns.lower() != "unknown":
                    self._hw_serial_cache[serial] = hw_mdns
                    return hw_mdns
        # Jalur TCP/IP (Wi-Fi / Tailscale): baca ro.serialno sekali lalu cache
        if dev.state == "device":
            rc, out, _ = self._run_adb(["-s", serial, "shell", "getprop", "ro.serialno"], timeout=2)
            hw = out.strip().splitlines()[0].strip() if rc == 0 and out.strip() else ""
            if hw and hw.lower() != "unknown":
                self._hw_serial_cache[serial] = hw
                return hw
        # Jangan gabungkan dua HP bermodel sama via model:; pakai serial unik
        return serial

    def group_devices(self, raw_devices: List[DeviceInfo]) -> List[DeviceInfo]:
        """Gabungkan beberapa jalur ADB (USB/Wi-Fi/Tailscale) dari HP fisik yang sama menjadi 1 DeviceInfo."""
        if not raw_devices:
            return []
        groups: dict = {}
        order: List[str] = []
        for dev in raw_devices:
            hw = dev.hw_id or self.get_hardware_serial(dev)
            dev.hw_id = hw
            if hw not in groups:
                groups[hw] = []
                order.append(hw)
            groups[hw].append(dev)

        grouped: List[DeviceInfo] = []
        for hw in order:
            members = sorted(groups[hw], key=lambda d: (0 if d.state == "device" else 1, d.priority, d.serial))
            primary = members[0]
            online_members = [m for m in members if m.state == "device"]
            transports: List[str] = []
            serials: List[str] = []
            for m in (online_members or members):
                if m.connection_type not in transports:
                    transports.append(m.connection_type)
                if m.serial not in serials:
                    serials.append(m.serial)
            grouped.append(
                DeviceInfo(
                    serial=primary.serial,
                    state=primary.state,
                    model=primary.model,
                    connection_type=primary.connection_type,
                    hw_id=hw,
                    available_transports=tuple(transports),
                    transport_serials=tuple(serials),
                )
            )
        grouped.sort(key=lambda d: (0 if d.state == "device" else 1, d.priority, d.model, d.serial))
        return grouped

    def cleanup_offline_devices(self) -> int:
        """Putuskan entri TCP/IP yang statusnya offline agar daftar perangkat tetap bersih."""
        removed = 0
        for dev in self.list_devices():
            if dev.state == "offline" and ":" in dev.serial:
                self._run_adb(["disconnect", dev.serial], timeout=4)
                self.evict_serial_cache(dev.serial)
                removed += 1
        return removed

    def scan_mdns(self) -> List[MdnsService]:
        code, out, _ = self._run_adb(["mdns", "services"], timeout=8)
        if code != 0 or not out:
            return []
        services: List[MdnsService] = []
        for line in out.splitlines():
            line = line.strip()
            if not line or line.lower().startswith("list of"):
                continue
            parts = re.split(r"\s+", line)
            if len(parts) >= 3:
                services.append(MdnsService(name=parts[0], service_type=parts[1], address=parts[2]))
        return services

    def pair_wifi(self, address: str, code_pin: str) -> Tuple[bool, str]:
        address = address.strip()
        code_pin = code_pin.strip()
        if not address or not code_pin:
            return False, "Alamat IP:Port dan Kode Pairing harus diisi."
        self.log(f"Memulai pairing Wi-Fi ke {address}...")
        rc, out, err = self._run_adb(["pair", address, code_pin], timeout=20)
        msg = out or err
        ok = rc == 0 and "successfully paired" in msg.lower()
        return ok, msg or ("Pairing berhasil." if ok else "Pairing gagal.")

    def _check_adb_state(self, address: str, retries: int = 2) -> str:
        """Cek state ADB perangkat ('device', 'unauthorized', 'offline', atau '')."""
        state = ""
        for idx in range(max(1, retries)):
            rc_st, out_st, err_st = self._run_adb(["-s", address, "get-state"], timeout=2)
            s = (out_st or "").strip().lower()
            if rc_st == 0 and s == "device":
                return "device"
            comb = f"{out_st} {err_st}".lower()
            if "unauthorized" in comb:
                state = "unauthorized"
            elif "offline" in comb:
                state = "offline"
            else:
                state = s or "offline"
            if idx + 1 < retries:
                time.sleep(0.25)
        return state

    def connect_wifi(self, address: str, timeout: int = 15, quiet: bool = False) -> Tuple[bool, str]:
        address = address.strip()
        if not address:
            return False, "Alamat IP:Port tidak boleh kosong."
        if ":" not in address:
            address = f"{address}:5555"
        if not quiet:
            self.log(f"Menyambungkan Wi-Fi ke {address}...")
        rc, out, err = self._run_adb(["connect", address], timeout=timeout)
        msg = out or err
        low = msg.lower()
        ok = rc == 0 and ("connected to" in low or "already connected" in low)

        # Verifikasi state nyata untuk "connected to" maupun "already connected"
        if ok:
            st = self._check_adb_state(address, retries=2)
            if st == "unauthorized":
                return False, f"Perangkat {address} menunggu izin USB/Wireless Debugging (ketuk Izinkan di layar HP)."
            if st != "device":
                # Reset entri nyangkut offline lalu coba sambung ulang 1x bersih
                self._run_adb(["disconnect", address], timeout=3)
                self.evict_serial_cache(address)
                rc, out, err = self._run_adb(["connect", address], timeout=timeout)
                msg = out or err
                low = msg.lower()
                ok = rc == 0 and ("connected to" in low or "already connected" in low)
                if ok:
                    st2 = self._check_adb_state(address, retries=2)
                    if st2 == "unauthorized":
                        return False, f"Perangkat {address} menunggu izin di layar HP."
                    if st2 != "device":
                        self._run_adb(["disconnect", address], timeout=3)
                        self.evict_serial_cache(address)
                        ok = False
                        msg = f"Perangkat {address} merespons tetapi masih offline (cek Wi-Fi/port 5555 di HP)."
        return ok, msg or ("Terhubung." if ok else "Gagal terhubung.")

    def auto_connect_on_startup(self, last_wifi: str = "", tailscale_addr: str = "") -> Tuple[bool, str]:
        self.cleanup_offline_devices()
        existing = [d for d in self.list_devices() if d.state == "device"]
        if existing:
            # Jika baru terhubung via Tailscale, cek cepat apakah Wi-Fi lokal HP saat ini juga terjangkau
            if existing[0].connection_type == "Tailscale":
                candidates: List[str] = []
                live_wifi_ip = self.get_device_wifi_ip(existing[0].serial)
                if live_wifi_ip and not is_tailscale_serial(live_wifi_ip):
                    candidates.append(f"{live_wifi_ip}:5555")
                if last_wifi and not is_tailscale_serial(last_wifi) and last_wifi not in candidates:
                    candidates.append(last_wifi)
                for cand in candidates:
                    ok_local, _ = self.connect_wifi(cand, timeout=2, quiet=True)
                    if ok_local:
                        return True, f"Auto-connect: beralih ke Wi-Fi lokal {cand}."
            return True, f"Sudah terhubung ke {existing[0].model} ({existing[0].connection_type}: {existing[0].serial})."

        # 1. Coba sambungkan cepat ke alamat Wi-Fi lokal terakhir (lebih cepat dari scan mDNS)
        if last_wifi and not is_tailscale_serial(last_wifi):
            ok, _ = self.connect_wifi(last_wifi, timeout=2, quiet=True)
            if ok:
                return True, f"Auto-connect berhasil ke Wi-Fi tersimpan: {last_wifi}"

        # 2. Coba auto-discover Wireless Debugging di Wi-Fi yang sama (mDNS)
        for svc in self.scan_mdns():
            if svc.kind_label == "Connect":
                ok, _ = self.connect_wifi(svc.address, timeout=3, quiet=True)
                if ok:
                    return True, f"Auto-connect berhasil lewat Wi-Fi (mDNS): {svc.address}"

        # 3. Fallback ke alamat Tailscale tersimpan (beda Wi-Fi / 4G)
        if tailscale_addr:
            ok, _ = self.connect_wifi(tailscale_addr, timeout=4, quiet=True)
            if ok:
                return True, f"Auto-connect berhasil lewat Tailscale: {tailscale_addr}"

        # 4. Auto-deteksi HP Android yang sedang ONLINE di jaringan Tailscale (tanpa ketik IP manual)
        ok_ts, peers, _ = self.find_tailscale_android_peers(online_only=True)
        if ok_ts and peers:
            for host, ip in peers:
                addr = f"{ip}:5555"
                ok, _ = self.connect_wifi(addr, timeout=4, quiet=True)
                if ok:
                    return True, f"Auto-connect berhasil lewat Tailscale ({host}): {addr}"

        return False, "Auto-connect: belum ada HP ditemukan (pastikan Wi-Fi/Tailscale HP aktif)."

    def disconnect_wifi(self, address: Optional[str] = None) -> Tuple[bool, str]:
        args = ["disconnect", address] if address else ["disconnect"]
        rc, out, err = self._run_adb(args, timeout=10)
        if address:
            self.evict_serial_cache(address)
        else:
            for k in list(self._hw_serial_cache.keys()):
                if ":" in k or k.startswith("adb-"):
                    self.evict_serial_cache(k)
        msg = out or err or "Koneksi Wi-Fi diputus."
        return rc == 0, msg

    def get_device_wifi_ip(self, serial: str) -> Optional[str]:
        # Satu panggilan shell ringan: prioritaskan wlan0, lalu wlan*, eth* (abaikan loopback/link-local/VPN)
        rc, out, _ = self._run_adb(["-s", serial, "shell", "ip", "-o", "-f", "inet", "addr", "show"], timeout=6)
        if rc == 0 and out:
            fallback_ip: Optional[str] = None
            for line in out.splitlines():
                m = re.match(r"^\d+:\s+([^\s:]+)\s+inet\s+(\d+\.\d+\.\d+\.\d+)/", line.strip())
                if not m:
                    continue
                iface, ip = m.group(1).lower(), m.group(2)
                if ip.startswith(("127.", "169.254.")) or is_tailscale_serial(ip):
                    continue
                if iface == "wlan0":
                    return ip
                if fallback_ip is None and (re.match(r"^wlan\d+$", iface) or re.match(r"^eth\d+$", iface)):
                    fallback_ip = ip
            if fallback_ip:
                return fallback_ip
        rc, out, _ = self._run_adb(["-s", serial, "shell", "ip", "-f", "inet", "addr", "show", "wlan0"], timeout=5)
        if rc == 0 and out:
            match = re.search(r"inet\s+(\d+\.\d+\.\d+\.\d+)/", out)
            if match:
                return match.group(1)
        return None

    def switch_usb_to_wifi(
        self,
        usb_serial: str,
        port: int = 5555,
        known_ip: Optional[str] = None,
        abort_check: Optional[Callable[[], bool]] = None,
    ) -> Tuple[bool, str, Optional[str]]:
        ip = known_ip
        if not ip:
            self.log(f"Mengecek IP Wi-Fi dari perangkat USB ({usb_serial})...")
            ip = self.get_device_wifi_ip(usb_serial)
        if not ip:
            return False, "HP belum tersambung ke Wi-Fi. Pastikan Wi-Fi di HP aktif dan satu jaringan dengan PC.", None

        address = f"{ip}:{port}"
        cur_port = self.get_adb_tcp_port(usb_serial)
        if cur_port != str(port):
            if abort_check and abort_check():
                return False, "Aktivasi TCP/IP dibatalkan karena mirroring USB sedang aktif.", address
            self.log(f"IP Wi-Fi HP terdeteksi: {ip}. Mengaktifkan mode TCP/IP port {port}...")
            rc, out, err = self._run_adb(["-s", usb_serial, "tcpip", str(port)], timeout=15)
            if rc != 0:
                return False, f"Gagal mengaktifkan mode TCP/IP: {err or out}", None
            time.sleep(1.2)
        else:
            self.log(f"Port TCP/IP {port} sudah aktif di {ip}. Menyambungkan Wi-Fi...")

        last_msg = ""
        for attempt in range(3):
            ok, msg = self.connect_wifi(address, timeout=6, quiet=(attempt > 0))
            if ok:
                return True, f"Berhasil! Terhubung ke {address}. Sekarang kabel USB boleh dicabut.", address
            last_msg = msg
            if attempt < 2:
                time.sleep(0.8)
        return False, f"Port {port} aktif, tapi gagal connect ke {address}: {last_msg}", address

    def is_scrcpy_running(self) -> bool:
        return self.scrcpy_process is not None and self.scrcpy_process.poll() is None

    def start_scrcpy(
        self,
        serial: str,
        mode: str = "virtual_screen_off",
        quality: str = "balanced",
        virtual_display_size: str = "720x1600/300",
        audio_enabled: bool = True,
        always_on_top: bool = False,
        power_off_on_close: bool = True,
        window_x: Optional[int] = None,
        window_y: Optional[int] = None,
        borderless: bool = False,
        record_path: Optional[str] = None,
        on_exit: Optional[Callable[[int], None]] = None,
        on_texture_size: Optional[Callable[[int, int], None]] = None,
        skip_stealth_prep: bool = False,
    ) -> Tuple[bool, str]:
        if not self.scrcpy_path:
            return False, "scrcpy.exe tidak ditemukan."
        if self.is_scrcpy_running():
            return False, "Sesi mirroring sudah berjalan. Hentikan dulu sebelum memulai yang baru."

        resolved_q = quality if quality in QUALITY_LADDER else "balanced"
        preset = QUALITY_PRESETS[resolved_q]
        cmd = [
            self.scrcpy_path,
            "-s",
            serial,
            "--window-title",
            f"AirDeck - {serial}",
            "--hwdec=disabled",
            "--max-size",
            preset["max_size"],
            "--video-bit-rate",
            preset["bitrate"],
            "--max-fps",
            preset["fps"],
        ]

        # Catatan: power_off_on_close ditangani oleh AirDeck hanya saat user benar-benar menekan Stop/Tutup,
        # bukan lewat flag --power-off-on-close scrcpy, agar cabut kabel / pindah jalur tidak mengunci layar HP.
        if mode == "virtual_screen_off":
            cmd.append("--turn-screen-off")
        elif mode == "virtual_display":
            cmd.append(f"--new-display={virtual_display_size}")
            cmd.append("--turn-screen-off")

        if not audio_enabled:
            cmd.append("--no-audio")
        if record_path:
            cmd.extend(["--record", str(record_path)])
        if borderless:
            cmd.append("--window-borderless")
        else:
            if always_on_top:
                cmd.append("--always-on-top")
            if window_x is not None and window_y is not None:
                cmd.extend(["--window-x", str(int(window_x)), "--window-y", str(int(window_y))])

        self.active_virtual_display_id = None
        self.active_mode = mode
        self.active_quality = resolved_q
        self.active_texture_size = None
        self.video_ready = False
        with self._lag_lock:
            self._stream_lag_events = 0

        # Stealth brightness mask: saat HP sedang tidur di mode Layar Mati, redupkan kecerahan
        # ke 0 sebelum bangun lalu pulihkan otomatis begitu panel dipadamkan oleh scrcpy.
        if not skip_stealth_prep and mode in ("virtual_screen_off", "virtual_display"):
            self._prepare_stealth_brightness(serial)

        self.log(f"Menjalankan scrcpy ({mode}, kualitas={preset['short']} [{preset['max_size']}p/{preset['bitrate']}/{preset['fps']}fps])...")
        try:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                creationflags=CREATE_NO_WINDOW,
                encoding="utf-8",
                errors="replace",
            )
            self.scrcpy_process = proc
        except Exception as exc:
            self._restore_saved_brightness(serial=serial, force=True)
            self.scrcpy_process = None
            self.active_virtual_display_id = None
            return False, f"Gagal membuka scrcpy: {exc}"

        def _watch(watched_proc: subprocess.Popen, watched_serial: str) -> None:
            lines: collections.deque = collections.deque(maxlen=500)
            try:
                if watched_proc.stdout:
                    for raw_line in watched_proc.stdout:
                        line = raw_line.strip()
                        if not line:
                            continue
                        lines.append(line)
                        is_current = self.scrcpy_process is watched_proc
                        if "Device display turned off" in line:
                            threading.Thread(
                                target=self._restore_saved_brightness,
                                kwargs={"serial": watched_serial, "force": True},
                                daemon=True,
                            ).start()
                        if "INFO: Texture" in line and is_current:
                            self.video_ready = True
                            m_tex = re.search(r"INFO:\s*Texture:\s*(\d+)x(\d+)", line)
                            if m_tex:
                                tw, th = int(m_tex.group(1)), int(m_tex.group(2))
                                if tw > 0 and th > 0:
                                    self.active_texture_size = (tw, th)
                                    if on_texture_size:
                                        try:
                                            on_texture_size(tw, th)
                                        except Exception:
                                            pass
                        m_disp = re.search(r"New display:.*?\(id=(\d+)\)", line)
                        if m_disp and is_current:
                            self.active_virtual_display_id = int(m_disp.group(1))
                            self.log(f"Virtual Display aktif (display id={self.active_virtual_display_id}).")
                        if "ERROR:" in line or "WARN:" in line:
                            self.log(f"scrcpy: {line}")
                            low_l = line.lower()
                            if is_current and "audio" not in low_l and any(
                                k in low_l for k in ("dropped", "underflow", "overflow", "lag", "slow")
                            ):
                                with self._lag_lock:
                                    self._stream_lag_events += 1
            except Exception:
                pass
            finally:
                try:
                    if watched_proc.stdout:
                        watched_proc.stdout.close()
                except Exception:
                    pass
            code = watched_proc.wait()
            self._restore_saved_brightness(serial=watched_serial, force=False)
            if self.scrcpy_process is watched_proc or self.scrcpy_process is None:
                if self.scrcpy_process is watched_proc:
                    self.scrcpy_process = None
                self.video_ready = False
                self.active_virtual_display_id = None
                self.active_texture_size = None
                if self.write_scrcpy_log and lines:
                    try:
                        (BASE_DIR / "scrcpy_last.log").write_text("\n".join(lines), encoding="utf-8")
                    except Exception:
                        pass
            if code != 0:
                tail = " | ".join(list(lines)[-2:]) if lines else "Proses berhenti tak terduga."
                self.log(f"scrcpy berhenti (kode {code}): {tail}")
            if on_exit:
                try:
                    on_exit(code)
                except Exception:
                    pass

        threading.Thread(target=_watch, args=(proc, serial), daemon=True).start()

        return True, "HP Virtual berjalan."

    def make_recording_path(self) -> Path:
        rec_dir = BASE_DIR / "recordings"
        rec_dir.mkdir(exist_ok=True)
        return rec_dir / time.strftime("REC_%Y%m%d_%H%M%S.mp4")

    def _brightness_key(self, serial: str, hw_id: str = "") -> str:
        return hw_id or self._hw_serial_cache.get(serial, serial)

    def _prepare_stealth_brightness(self, serial: str, force_dim: bool = False, hw_id: str = "") -> None:
        """Redupkan kecerahan sementara ke 0 (validasi angka dulu) & simpan per perangkat agar tidak nyangkut saat pindah jalur."""
        bkey = self._brightness_key(serial, hw_id)
        with self._brightness_lock:
            existing = self._saved_brightness.get(bkey)
        if existing is not None:
            _, orig_b, orig_m = existing
            self._run_adb(
                ["-s", serial, "shell", "settings put system screen_brightness_mode 0; settings put system screen_brightness 0"],
                timeout=3,
            )
            with self._brightness_lock:
                # Perbarui serial aktif ke jalur terbaru agar pemulihan tidak dikirim ke serial lama yang mati
                self._saved_brightness[bkey] = (serial, orig_b, orig_m)
                if force_dim:
                    self._stealth_hold_until[bkey] = time.monotonic() + 4.5
                old_t = self._brightness_timers.pop(bkey, None)
                if old_t:
                    old_t.cancel()
                t = threading.Timer(5.0, self._restore_saved_brightness, kwargs={"serial": serial, "hw_id": bkey, "force": True})
                t.daemon = True
                self._brightness_timers[bkey] = t
                t.start()
            return

        # Validasi nilai angka DI DALAM shell sebelum meredupkan agar nilai non-numerik tidak pernah menelantarkan layar di 0
        if force_dim:
            shell_cmd = (
                "b=$(settings get system screen_brightness); "
                "m=$(settings get system screen_brightness_mode); "
                'case "$b" in ""|*[!0-9]*) echo "INVALID|$b|$m" ;; '
                '*) case "$m" in 0|1) settings put system screen_brightness_mode 0; settings put system screen_brightness 0; echo "DIMMED|$b|$m" ;; '
                '*) echo "INVALID|$b|$m" ;; esac ;; '
                "esac"
            )
        else:
            shell_cmd = (
                "w=$(dumpsys power | grep -m1 'mWakefulness='); "
                "b=$(settings get system screen_brightness); "
                "m=$(settings get system screen_brightness_mode); "
                'case "$w" in '
                '*Awake*) echo "SKIP|$b|$m" ;; '
                '*) case "$b" in *[!0-9]*|"") echo "INVALID|$b|$m" ;; '
                '*) case "$m" in 0|1) settings put system screen_brightness_mode 0; settings put system screen_brightness 0; echo "DIMMED|$b|$m" ;; '
                '*) echo "INVALID|$b|$m" ;; esac ;; esac ;; '
                "esac"
            )
        rc, out, _ = self._run_adb(["-s", serial, "shell", shell_cmd], timeout=4)
        if rc != 0 or not out:
            return
        parts = out.strip().splitlines()[-1].split("|")
        if len(parts) == 3 and parts[0] == "DIMMED":
            orig_b, orig_m = parts[1].strip(), parts[2].strip()
            if orig_b.isdigit() and orig_m in ("0", "1"):
                with self._brightness_lock:
                    self._saved_brightness[bkey] = (serial, orig_b, orig_m)
                    if force_dim:
                        self._stealth_hold_until[bkey] = time.monotonic() + 4.5
                    old_t = self._brightness_timers.pop(bkey, None)
                    if old_t:
                        old_t.cancel()
                    t = threading.Timer(5.0, self._restore_saved_brightness, kwargs={"serial": serial, "hw_id": bkey, "force": True})
                    t.daemon = True
                    self._brightness_timers[bkey] = t
                    t.start()

    def _restore_saved_brightness(
        self,
        serial: str = "",
        hw_id: str = "",
        force: bool = False,
        _retry: int = 0,
    ) -> None:
        """Pulihkan kecerahan & mode kecerahan asli HP (aman saat panel OFF, otomatis pindah ke jalur aktif jika serial lama putus)."""
        now = time.monotonic()
        targets: List[Tuple[str, str, str, str]] = []
        with self._brightness_lock:
            keys = [self._brightness_key(serial, hw_id)] if (serial or hw_id) else list(self._saved_brightness.keys())
            for bkey in keys:
                saved = self._saved_brightness.get(bkey)
                if not saved:
                    continue
                if not force and now < self._stealth_hold_until.get(bkey, 0.0):
                    continue
                self._saved_brightness.pop(bkey, None)
                self._stealth_hold_until.pop(bkey, None)
                old_t = self._brightness_timers.pop(bkey, None)
                if old_t:
                    old_t.cancel()
                saved_serial, orig_b, orig_m = saved
                targets.append((bkey, serial or saved_serial, orig_b, orig_m))

        for bkey, target_serial, orig_b, orig_m in targets:
            cmd_str = f"settings put system screen_brightness {orig_b}; settings put system screen_brightness_mode {orig_m}"
            rc, _, _ = self._run_adb(["-s", target_serial, "shell", cmd_str], timeout=5)
            if rc != 0:
                # Cari jalur lain yang masih online milik HP yang sama
                restored = False
                for s_cand, hw_cand in list(self._hw_serial_cache.items()):
                    if hw_cand == bkey and s_cand != target_serial:
                        rc2, _, _ = self._run_adb(["-s", s_cand, "shell", cmd_str], timeout=4)
                        if rc2 == 0:
                            restored = True
                            break
                if not restored and _retry < 2:
                    with self._brightness_lock:
                        self._saved_brightness[bkey] = (target_serial, orig_b, orig_m)
                        t = threading.Timer(
                            2.5,
                            self._restore_saved_brightness,
                            kwargs={"serial": target_serial, "hw_id": bkey, "force": True, "_retry": _retry + 1},
                        )
                        t.daemon = True
                        self._brightness_timers[bkey] = t
                        t.start()

    def stop_scrcpy(self, embedded_hwnd: int = 0, keep_stealth_brightness: bool = False) -> None:
        proc = self.scrcpy_process
        self.scrcpy_process = None
        self.active_virtual_display_id = None
        self.active_texture_size = None
        self.video_ready = False
        if proc and proc.poll() is None:
            try:
                if embedded_hwnd and _user32_adb is not None:
                    WM_CLOSE = 0x0010
                    _user32_adb.PostMessageW(ctypes.wintypes.HWND(embedded_hwnd), WM_CLOSE, 0, 0)
                    proc.wait(timeout=3)
                else:
                    proc.terminate()
                    proc.wait(timeout=3)
            except Exception:
                try:
                    proc.terminate()
                    proc.wait(timeout=2)
                except Exception:
                    try:
                        proc.kill()
                        proc.wait(timeout=1)
                    except Exception:
                        pass
            try:
                if proc.stdout:
                    proc.stdout.close()
            except Exception:
                pass
        if not keep_stealth_brightness:
            self._restore_saved_brightness(force=True)

    def wake_screen(self, serial: str) -> Tuple[bool, str]:
        rc, _, err = self._run_adb(["-s", serial, "shell", "input", "keyevent", "KEYCODE_WAKEUP"], timeout=8)
        if rc == 0:
            return True, "Layar HP dibangunkan."
        return False, f"Gagal membangunkan layar: {err}"

    def is_device_locked(self, serial: str) -> bool:
        rc, out, _ = self._run_adb(["-s", serial, "shell", "dumpsys", "window", "policy"], timeout=6)
        if rc != 0 or not out:
            return False
        return bool(re.search(r"\b(?:showing|mIsShowing|mDreamingLockscreen)=true\b", out))

    def get_screen_size(self, serial: str) -> Tuple[int, int]:
        rc, out, _ = self._run_adb(["-s", serial, "shell", "wm", "size"], timeout=5)
        if rc == 0 and out:
            matches = re.findall(r"(\d+)x(\d+)", out)
            if matches:
                w, h = int(matches[-1][0]), int(matches[-1][1])
                if w > 100 and h > 100:
                    return w, h
        return 720, 1600

    def unlock_with_pin(self, serial: str, pin: str) -> Tuple[bool, str]:
        pin = pin.replace("\r", "").replace("\n", "").strip()
        if not pin:
            return False, "PIN/password kosong."
        if not self.is_device_locked(serial):
            return True, "Layar HP sudah tidak terkunci."
        # Jalankan swipe + input PIN + Enter dalam satu sesi shell agar cepat.
        # Bungkus PIN dengan single-quote POSIX agar karakter #, *, ?, ~, $, dll. aman dari shell mksh.
        w, h = self.get_screen_size(serial)
        cx = w // 2
        y1 = int(h * 0.78)
        y2 = int(h * 0.25)
        # AOSP `input text` mengubah literal `%s` menjadi spasi; pecah di `%s` agar `%` + `s` terkirim utuh
        pin_segments = [seg.replace(" ", "%s").replace("'", "'\\''") for seg in pin.split("%s")]
        input_steps: List[str] = []
        for idx, seg in enumerate(pin_segments):
            if idx > 0:
                input_steps.append("input text '%'")
                input_steps.append("input text 's'")
            if seg:
                input_steps.append(f"input text '{seg}'")
        joined_input = "; ".join(input_steps) if input_steps else ":"
        shell_cmd = (
            "w=$(dumpsys power | grep -m1 'mWakefulness='); "
            'case "$w" in *Awake*) ;; *) input keyevent KEYCODE_WAKEUP; sleep 0.2 ;; esac; '
            f"input swipe {cx} {y1} {cx} {y2} 130; "
            "sleep 0.25; "
            f"{joined_input}; "
            "sleep 0.1; "
            "input keyevent 66"
        )
        rc, _, err = self._run_adb(["-s", serial, "shell", shell_cmd], timeout=10)
        if rc != 0:
            return False, f"Gagal mengirim PIN/password: {err}"
        stealth_active = self.is_scrcpy_running() and self.active_mode in ("virtual_screen_off", "virtual_display")
        if stealth_active:
            return True, "PIN/password dikirim ke HP (layar fisik tetap mati)."
        return True, "PIN/password dikirim ke HP."

    def get_adb_tcp_port(self, serial: str) -> str:
        """Cek properti service.adb.tcp.port (kosong / -1 jika TCP/IP belum aktif pasca-restart)."""
        rc, out, _ = self._run_adb(["-s", serial, "shell", "getprop", "service.adb.tcp.port"], timeout=3)
        return out.strip() if rc == 0 and out else ""

    def sleep_screen(self, serial: str, timeout: int = 8) -> Tuple[bool, str]:
        rc, _, err = self._run_adb(["-s", serial, "shell", "input", "keyevent", "KEYCODE_SLEEP"], timeout=timeout)
        if rc == 0:
            return True, "Layar fisik HP dimatikan."
        return False, f"Gagal mematikan layar: {err}"

    def open_developer_options(self, serial: str, wake: bool = True) -> Tuple[bool, str]:
        if wake:
            self._run_adb(["-s", serial, "shell", "input", "keyevent", "KEYCODE_WAKEUP"], timeout=8)
        display_id = self.find_virtual_display_id(serial) if self.active_mode == "virtual_display" else None
        cmd = ["-s", serial, "shell", "am", "start"]
        if display_id and display_id > 0:
            cmd.extend(["--display", str(display_id)])
        cmd.extend(["-a", "android.settings.APPLICATION_DEVELOPMENT_SETTINGS"])
        rc, out, err = self._run_adb(cmd, timeout=10)
        if rc == 0 and "Error:" not in (out + "\n" + err):
            return True, "Halaman Opsi Pengembang dibuka di layar HP."
        return False, f"Gagal membuka Opsi Pengembang: {err or out}"

    def find_virtual_display_id(self, serial: str) -> Optional[int]:
        if not self.is_scrcpy_running() or self.active_mode != "virtual_display":
            self.active_virtual_display_id = None
            return None
        if self.active_virtual_display_id is not None:
            return self.active_virtual_display_id
        rc, out, _ = self._run_adb(["-s", serial, "shell", "dumpsys", "display"], timeout=8)
        if rc != 0 or not out:
            return None
        # Parse per baris/blok DisplayDeviceInfo & LogicalDisplay (hindari regex lintas blok yang menangkap displayId=0)
        blocks = re.split(r"(?=\b(?:DisplayDeviceInfo|LogicalDisplay|Display\s+#)\b)", out)
        for blk in blocks:
            if "scrcpy" not in blk.lower():
                continue
            for pat in (r"\bmDisplayId=(\d+)", r"\bdisplayId=(\d+)", r"Display\s+#(\d+)"):
                m = re.search(pat, blk)
                if m and int(m.group(1)) > 0:
                    self.active_virtual_display_id = int(m.group(1))
                    return self.active_virtual_display_id
        return None

    def list_apps(self, serial: str) -> Tuple[bool, List[Tuple[str, str, bool]], str]:
        if not self.scrcpy_path:
            return False, [], "scrcpy.exe tidak ditemukan."
        try:
            proc = subprocess.run(
                [self.scrcpy_path, "-s", serial, "--list-apps"],
                capture_output=True,
                text=True,
                timeout=30,
                creationflags=CREATE_NO_WINDOW,
                encoding="utf-8",
                errors="replace",
            )
            out = (proc.stdout or "") + "\n" + (proc.stderr or "")
        except Exception as exc:
            return False, [], f"Gagal memuat daftar aplikasi: {exc}"

        apps: List[Tuple[str, str, bool]] = []
        lines = out.splitlines()
        in_list = False
        pending_name: Optional[str] = None
        pending_is_user: bool = False

        for line in lines:
            if "List of apps:" in line:
                in_list = True
                continue
            if not in_list:
                continue
            # Dukung nama aplikasi >= 30 karakter yang hanya dipisah 1 spasi dari package name
            m = re.match(r"^\s*([*-])\s+(.+?)\s+([a-zA-Z][a-zA-Z0-9_]*(?:\.[a-zA-Z0-9_]+)+)\s*$", line)
            if m:
                is_user = m.group(1) == "-"
                apps.append((m.group(2).strip(), m.group(3).strip(), is_user))
                pending_name = None
                continue
            m_wrap_head = re.match(r"^\s*([*-])\s+(.+?)\s*$", line)
            if m_wrap_head and not line.strip().startswith("["):
                pending_is_user = m_wrap_head.group(1) == "-"
                pending_name = m_wrap_head.group(2).strip()
                continue
            if pending_name:
                m_pkg = re.match(r"^\s{4,}([a-zA-Z][a-zA-Z0-9_]*(?:\.[a-zA-Z0-9_]+)+)\s*$", line)
                if m_pkg:
                    apps.append((pending_name, m_pkg.group(1).strip(), pending_is_user))
                pending_name = None

        # Urutkan: aplikasi pengguna (-) dulu baru sistem (*), masing-masing alfabetis
        apps.sort(key=lambda item: (0 if item[2] else 1, item[0].lower()))
        if not apps:
            return False, [], "Daftar aplikasi tidak terbaca."
        return True, apps, f"{len(apps)} aplikasi ditemukan."

    def launch_app(self, serial: str, package_name: str, app_name: str = "") -> Tuple[bool, str]:
        safe_pkg = package_name.replace("'", "'\\''")
        component = ""
        for resolve_cmd in (
            f"cmd package resolve-activity --brief '{safe_pkg}'",
            f"cmd package resolve-activity --brief -a android.intent.action.MAIN -c android.intent.category.LAUNCHER '{safe_pkg}'",
        ):
            rc, out, _ = self._run_adb(["-s", serial, "shell", resolve_cmd], timeout=8)
            if rc == 0 and out:
                for line in reversed(out.splitlines()):
                    s = line.strip()
                    if "/" in s and not s.startswith("priority=") and "No activity" not in s:
                        component = s
                        break
            if component:
                break

        display_id = self.find_virtual_display_id(serial) if self.active_mode == "virtual_display" else 0
        if display_id is None:
            display_id = 0

        if component:
            safe_comp = component.replace("'", "'\\''")
            shell_launch = (
                f"am start --display {display_id} "
                f"-a android.intent.action.MAIN -c android.intent.category.LAUNCHER -n '{safe_comp}'"
            )
        elif display_id > 0:
            # Di Virtual Display, wajib pakai -p agar Intent.parseCommandArgs tidak membacanya sebagai URI
            shell_launch = (
                f"am start --display {display_id} "
                f"-a android.intent.action.MAIN -c android.intent.category.LAUNCHER -p '{safe_pkg}'"
            )
        else:
            shell_launch = f"monkey -p '{safe_pkg}' -c android.intent.category.LAUNCHER 1"

        rc2, out2, err2 = self._run_adb(["-s", serial, "shell", shell_launch], timeout=10)
        label = app_name or package_name
        combined = f"{out2}\n{err2}"
        if rc2 == 0 and "Error:" not in combined and "Error type" not in combined:
            target_info = f"Virtual Display (id={display_id})" if display_id > 0 else "layar utama"
            return True, f"Membuka {label} di {target_info}."
        return False, f"Gagal membuka {label}: {err2 or out2}"

    def send_keyevent(self, serial: str, keycode: str, label: str = "") -> Tuple[bool, str]:
        display_id = self.find_virtual_display_id(serial) if self.active_mode == "virtual_display" else None
        if display_id and keycode in ("KEYCODE_BACK", "KEYCODE_HOME", "KEYCODE_APP_SWITCH"):
            args = ["-s", serial, "shell", "input", "-d", str(display_id), "keyevent", keycode]
        else:
            args = ["-s", serial, "shell", "input", "keyevent", keycode]
        rc, _, err = self._run_adb(args, timeout=6)
        if rc == 0:
            return True, f"Tombol {label or keycode} dikirim."
        return False, f"Gagal mengirim {label or keycode}: {err}"

    def statusbar_action(self, serial: str, action: str) -> Tuple[bool, str]:
        # action: expand-notifications | expand-settings | collapse
        rc, _, err = self._run_adb(["-s", serial, "shell", "cmd", "statusbar", action], timeout=6)
        if rc == 0:
            names = {
                "expand-notifications": "Bilah notifikasi dibuka.",
                "expand-settings": "Quick Settings dibuka.",
                "collapse": "Bilah status ditutup.",
            }
            return True, names.get(action, f"Status bar: {action}")
        return False, f"Gagal menjalankan statusbar ({action}): {err}"

    def take_screenshot(self, serial: str) -> Tuple[bool, str]:
        if not self.adb_path:
            return False, "adb.exe tidak ditemukan."
        shots_dir = BASE_DIR / "screenshots"
        shots_dir.mkdir(exist_ok=True)
        fname = time.strftime("SS_%Y%m%d_%H%M%S.png")
        out_path = shots_dir / fname
        display_id = self.find_virtual_display_id(serial) if self.active_mode == "virtual_display" else None
        cmd = [self.adb_path, "-s", serial, "exec-out", "screencap", "-p"]
        if display_id and display_id > 0:
            cmd.extend(["-d", str(display_id)])
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                timeout=12,
                creationflags=CREATE_NO_WINDOW,
            )
            if proc.returncode == 0 and proc.stdout and proc.stdout.startswith(b"\x89PNG\r\n\x1a\n"):
                out_path.write_bytes(proc.stdout)
                return True, f"Screenshot disimpan: screenshots\\{fname}"
            return False, "Gagal mengambil screenshot (pastikan layar tidak dilindungi FLAG_SECURE)."
        except Exception as exc:
            return False, f"Error screenshot: {exc}"

    def list_phone_dir_detailed(
        self, serial: str, remote_path: str = "/sdcard/Download"
    ) -> Tuple[bool, List[Tuple[str, bool, int, str]], str]:
        """Kembalikan daftar (nama, is_dir, size_bytes, date_str) di folder HP, folder di atas lalu file terbaru."""
        clean_path = posixpath.normpath(re.sub(r"/+", "/", remote_path or "/"))
        if not clean_path.startswith("/"):
            clean_path = "/" + clean_path
        # Wajib akhiri '/' agar symlink seperti /sdcard menampilkan isi folder, bukan entri symlink itu sendiri
        ls_target = "/" if clean_path == "/" else f"{clean_path}/"
        escaped = ls_target.replace("'", "'\\''")
        rc, out, err = self._run_adb(["-s", serial, "shell", f"ls -lt -- '{escaped}'"], timeout=10)
        if rc != 0:
            ok_fb, simple, msg_fb = self.list_phone_dir(serial, clean_path)
            if not ok_fb:
                return False, [], msg_fb
            return True, [(n, is_d, 0, "") for n, is_d in simple], msg_fb

        dirs: List[Tuple[str, bool, int, str]] = []
        files: List[Tuple[str, bool, int, str]] = []
        symlinks: List[Tuple[str, int, str]] = []
        line_re = re.compile(
            r"^([dlcbps-])\S+\s+\d+\s+\S+\s+\S+\s+(\d+)\s+(\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2})\s+(.+)$"
        )
        non_empty_lines = 0
        for raw in out.splitlines():
            s = raw.rstrip("\r\n")
            s_l = s.lstrip()
            if not s_l or s_l.startswith("total ") or s_l.startswith("ls: "):
                continue
            non_empty_lines += 1
            m = line_re.match(s_l)
            if not m:
                continue
            ftype, sz_str, dt_str, name = m.group(1), m.group(2), m.group(3), m.group(4)
            if name in (".", ".."):
                continue
            try:
                sz = int(sz_str)
            except ValueError:
                sz = 0
            if ftype == "l":
                if " -> " in name:
                    name = name.split(" -> ", 1)[0]
                symlinks.append((name, sz, dt_str))
            elif ftype == "d":
                dirs.append((name, True, 0, dt_str))
            else:
                files.append((name, False, sz, dt_str))

        if symlinks:
            checks = []
            for idx, (sname, _, _) in enumerate(symlinks):
                full_sym = posixpath.join(clean_path, sname).replace("'", "'\\''")
                checks.append(f"[ -d '{full_sym}' ] && echo {idx}")
            rc_sym, out_sym, _ = self._run_adb(["-s", serial, "shell", "; ".join(checks)], timeout=5)
            dir_indices = {int(x.strip()) for x in out_sym.splitlines() if x.strip().isdigit()} if rc_sym == 0 else set()
            for idx, (sname, sz, dt_str) in enumerate(symlinks):
                if idx in dir_indices:
                    dirs.append((sname, True, 0, dt_str))
                else:
                    files.append((sname, False, sz, dt_str))

        dirs.sort(key=lambda x: x[0].lower())
        entries = dirs + files
        if non_empty_lines > 0 and not entries:
            ok_fb, simple, msg_fb = self.list_phone_dir(serial, clean_path)
            if ok_fb:
                return True, [(n, is_d, 0, "") for n, is_d in simple], msg_fb
        return True, entries, f"{len(entries)} item di {clean_path}"

    def delete_phone_path(self, serial: str, remote_path: str) -> Tuple[bool, str]:
        raw = (remote_path or "").strip()
        if not raw.startswith("/") or ".." in raw.split("/"):
            return False, "Path tidak valid."
        clean = posixpath.normpath(re.sub(r"/+", "/", raw))
        protected = ("", "/", "/sdcard", "/storage", "/storage/emulated", "/storage/emulated/0", "/storage/self", "/storage/self/primary")
        if clean in protected:
            return False, "Folder sistem utama tidak boleh dihapus."
        escaped = clean.replace("'", "'\\''")
        rc, out, err = self._run_adb(["-s", serial, "shell", f"rm -rf -- '{escaped}'"], timeout=15)
        if rc == 0:
            return True, f"Terhapus dari HP: {clean.split('/')[-1]}"
        return False, f"Gagal menghapus: {err or out}"

    def create_phone_dir(self, serial: str, remote_path: str) -> Tuple[bool, str]:
        raw = (remote_path or "").strip()
        if not raw.startswith("/") or ".." in raw.split("/"):
            return False, "Nama folder tidak valid."
        clean = posixpath.normpath(re.sub(r"/+", "/", raw))
        if not clean or clean == "/":
            return False, "Nama folder tidak valid."
        escaped = clean.replace("'", "'\\''")
        rc, out, err = self._run_adb(["-s", serial, "shell", f"mkdir -p -- '{escaped}'"], timeout=10)
        if rc == 0:
            return True, f"Folder dibuat: {clean.split('/')[-1]}"
        return False, f"Gagal membuat folder: {err or out}"

    def list_phone_dir(self, serial: str, remote_path: str = "/sdcard/Download") -> Tuple[bool, List[Tuple[str, bool]], str]:
        """Kembalikan daftar (nama, is_dir) di folder HP, folder di atas dan file terbaru duluan."""
        clean_path = posixpath.normpath(re.sub(r"/+", "/", remote_path or "/"))
        if not clean_path.startswith("/"):
            clean_path = "/" + clean_path
        ls_target = "/" if clean_path == "/" else f"{clean_path}/"
        escaped = ls_target.replace("'", "'\\''")
        rc, out, err = self._run_adb(["-s", serial, "shell", f"ls -1pt -- '{escaped}'"], timeout=10)
        if rc != 0:
            rc, out, err = self._run_adb(["-s", serial, "shell", f"ls -1p -- '{escaped}'"], timeout=10)
        if rc != 0:
            return False, [], f"Folder tidak ditemukan atau tidak bisa diakses: {err or out}"
        dirs: List[Tuple[str, bool]] = []
        files: List[Tuple[str, bool]] = []
        for raw in out.splitlines():
            name = raw.rstrip("\r\n")
            if not name or name in ("./", "../") or name.startswith("ls: "):
                continue
            if name.endswith("/"):
                dirs.append((name[:-1], True))
            else:
                files.append((name, False))
        dirs.sort(key=lambda x: x[0].lower())
        entries = dirs + files
        return True, entries, f"{len(entries)} item di {clean_path}"

    def push_file_to_phone(self, serial: str, local_path: str, remote_dir: str = "/sdcard/Download") -> Tuple[bool, str]:
        clean_local = (local_path or "").strip().rstrip("\\/")
        drive, tail = os.path.splitdrive(clean_local)
        if not clean_local or (drive and tail in ("", "\\", "/")):
            return False, "Tidak dapat mengirim seluruh drive sekaligus; pilih berkas atau folder tertentu."
        fname = os.path.basename(clean_local) or clean_local
        norm_remote = posixpath.normpath(re.sub(r"/+", "/", "/" + (remote_dir or "/sdcard/Download").strip().lstrip("/")))
        dest = ("/" if norm_remote == "/" else norm_remote.rstrip("/") + "/")
        # Pastikan folder tujuan sudah ada saat mengirim folder agar isi folder tidak diratakan (flattened)
        is_dir = os.path.isdir(clean_local)
        if is_dir and norm_remote != "/":
            esc_remote = norm_remote.replace("'", "'\\''")
            self._run_adb(["-s", serial, "shell", f"mkdir -p -- '{esc_remote}'"], timeout=8)
        total_bytes = 0
        try:
            if is_dir:
                for root_d, _, fnames in os.walk(clean_local):
                    for fn in fnames:
                        try:
                            total_bytes += os.path.getsize(os.path.join(root_d, fn))
                        except OSError:
                            pass
                        if total_bytes > 1024 * 1024 * 1024:
                            break
            elif os.path.isfile(clean_local):
                total_bytes = os.path.getsize(clean_local)
        except OSError:
            total_bytes = 0
        dyn_timeout = max(120, min(1800, 120 + int(total_bytes / (512 * 1024))))
        self.log(f"Mengirim {fname} ke HP ({dest})...")
        rc, out, err = self._run_adb(["-s", serial, "push", clean_local, dest], timeout=dyn_timeout)
        if rc == 0:
            return True, f"Terkirim ke HP: {fname} -> {dest}"
        return False, f"Gagal mengirim file: {err or out}"

    def pull_file_from_phone(self, serial: str, remote_path: str, local_dir: Optional[str] = None) -> Tuple[bool, str, Optional[str]]:
        target_dir = Path(local_dir) if local_dir else (BASE_DIR / "downloads")
        target_dir.mkdir(parents=True, exist_ok=True)
        fname = remote_path.rstrip("/").split("/")[-1]
        # Sanitasi karakter ilegal & nama perangkat cadangan DOS di Windows (CON, PRN, AUX, NUL, COM1-9, LPT1-9)
        safe_fname = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", fname).strip(" .") or "downloaded_file"
        stem_chk = safe_fname.split(".", 1)[0].upper()
        if stem_chk in {"CON", "PRN", "AUX", "NUL"} or re.match(r"^(?:COM|LPT)[1-9]$", stem_chk):
            safe_fname = f"_{safe_fname}"
        dest_file = target_dir / safe_fname
        if dest_file.exists():
            p_obj = Path(safe_fname)
            base_stem = p_obj.stem or "downloaded_file"
            ext_sfx = p_obj.suffix
            counter = 1
            while dest_file.exists():
                dest_file = target_dir / f"{base_stem} ({counter}){ext_sfx}"
                counter += 1
        self.log(f"Mengambil {fname} dari HP ke PC...")
        rc, out, err = self._run_adb(["-s", serial, "pull", remote_path, str(dest_file)], timeout=600)
        if rc == 0:
            saved = str(dest_file)
            return True, f"Berhasil diambil ke PC: {saved}", saved
        return False, f"Gagal mengambil file: {err or out}", None

    def _find_tailscale_exe(self) -> Optional[str]:
        ts = shutil.which("tailscale")
        if ts:
            return ts
        for candidate in [
            r"C:\Program Files\Tailscale\tailscale.exe",
            r"C:\Program Files (x86)\Tailscale\tailscale.exe",
        ]:
            if os.path.exists(candidate):
                return candidate
        return None

    def check_tailscale_status(self) -> Tuple[bool, str]:
        ts = self._find_tailscale_exe()
        if not ts:
            return False, "Tailscale belum terpasang di PC ini."
        try:
            proc = subprocess.run(
                [ts, "ip", "-4"],
                capture_output=True,
                text=True,
                timeout=5,
                creationflags=CREATE_NO_WINDOW,
                encoding="utf-8",
                errors="replace",
            )
            ip = proc.stdout.strip().splitlines()[0] if proc.stdout.strip() else ""
            if proc.returncode == 0 and ip:
                return True, f"Tailscale PC aktif: {ip}"
            return False, "Tailscale terpasang, tapi belum login/terhubung."
        except Exception as exc:
            return False, f"Gagal cek Tailscale: {exc}"

    def find_tailscale_android_peers(self, online_only: bool = False) -> Tuple[bool, List[Tuple[str, str]], str]:
        """Temukan semua HP Android di akun Tailscale aktif (hostname, ipv4)."""
        ts = self._find_tailscale_exe()
        if not ts:
            return False, [], "Tailscale belum terpasang di PC ini."
        try:
            proc = subprocess.run(
                [ts, "status", "--json"],
                capture_output=True,
                text=True,
                timeout=6,
                creationflags=CREATE_NO_WINDOW,
                encoding="utf-8",
                errors="replace",
            )
            if proc.returncode != 0 or not proc.stdout.strip():
                return False, [], "Tailscale belum login/aktif."
            data = json.loads(proc.stdout)
            backend_state = str(data.get("BackendState") or "")
            if backend_state and backend_state != "Running":
                return False, [], f"Tailscale sedang tidak aktif ({backend_state})."
            peers_dict = data.get("Peer") or {}
            android_peers: List[Tuple[bool, str, str]] = []
            for peer in peers_dict.values():
                os_name = str(peer.get("OS", "")).lower()
                if os_name != "android":
                    continue
                online = bool(peer.get("Online", False))
                if online_only and not online:
                    continue
                ips = peer.get("TailscaleIPs") or []
                ipv4 = next((ip for ip in ips if "." in str(ip)), "")
                if not ipv4:
                    continue
                host = str(peer.get("HostName") or "Android")
                android_peers.append((online, host, ipv4))
            # Prioritaskan perangkat yang sedang online
            android_peers.sort(key=lambda x: (0 if x[0] else 1, x[1].lower()))
            clean = [(h, ip) for _, h, ip in android_peers]
            if not clean:
                return False, [], "Tidak ada HP Android ditemukan di akun Tailscale ini."
            return True, clean, f"Ditemukan {len(clean)} HP Android di Tailscale."
        except Exception as exc:
            return False, [], f"Gagal memindai Tailscale: {exc}"

    def get_cached_brand_info(self, serial: str, hw_id: str = "") -> Optional[dict]:
        if serial in self._brand_cache:
            return self._brand_cache[serial]
        if hw_id and f"hw:{hw_id}" in self._brand_cache:
            return self._brand_cache[f"hw:{hw_id}"]
        return None

    def get_device_brand_info(self, serial: str, hw_id: str = "") -> dict:
        """Baca merek & model HP dari properti ADB (di-cache per serial & hw_id agar 0 ms saat pindah jalur)."""
        cached = self.get_cached_brand_info(serial, hw_id)
        if cached is not None:
            return cached
        from brand_icons import detect_brand_key, format_friendly_device_name

        rc, out, _ = self._run_adb(
            [
                "-s",
                serial,
                "shell",
                'echo "$(getprop ro.product.manufacturer)|$(getprop ro.product.brand)|$(getprop ro.product.model)|$(getprop ro.product.marketname)"',
            ],
            timeout=5,
        )
        mfr = brd = mdl = mkt = ""
        if rc == 0 and out:
            parts = out.strip().splitlines()[-1].split("|")
            if len(parts) >= 4:
                mfr, brd, mdl, mkt = [p.strip() for p in parts[:4]]
        brand_key = detect_brand_key(mfr, brd, mdl, mkt)
        friendly = format_friendly_device_name(brand_key, mdl, mkt, serial)
        info = {
            "manufacturer": mfr,
            "brand": brd,
            "model": mdl,
            "marketname": mkt,
            "brand_key": brand_key,
            "friendly_name": friendly,
        }
        if mfr or brd or mdl:
            self._brand_cache[serial] = info
            if hw_id:
                self._brand_cache[f"hw:{hw_id}"] = info
        return info

    def get_device_telemetry(self, serial: str, hw_id: str = "") -> dict:
        """Ambil info baterai & versi Android secara super ringan (cache versi Android per perangkat)."""
        cache_key = hw_id or serial
        cached_ver = self._android_ver_cache.get(cache_key)
        info = {"battery": "—", "battery_pct": -1, "charging": False, "android": cached_ver or "—"}
        if cached_ver:
            shell_cmd = "dumpsys battery | grep -E 'level:|status:'"
        else:
            shell_cmd = "dumpsys battery | grep -E 'level:|status:'; echo ANDROID=$(getprop ro.build.version.release)"
        rc, out, _ = self._run_adb(["-s", serial, "shell", shell_cmd], timeout=5)
        if rc == 0 and out:
            m_lvl = re.search(r"level:\s*(\d+)", out)
            if m_lvl:
                pct = int(m_lvl.group(1))
                info["battery_pct"] = pct
                info["battery"] = f"{pct}%"
            m_st = re.search(r"status:\s*(\d+)", out)
            if m_st and m_st.group(1) in ("2", "5"):
                info["charging"] = True
            if not cached_ver:
                m_and = re.search(r"ANDROID=(\S+)", out)
                if m_and:
                    ver = f"Android {m_and.group(1)}"
                    self._android_ver_cache[cache_key] = ver
                    info["android"] = ver
        return info

    def open_url_on_phone(self, serial: str, url: str) -> Tuple[bool, str]:
        url = url.strip()
        if not url:
            return False, "URL kosong."
        if not re.match(r"^https?://", url, flags=re.I):
            url = "https://" + url
        # Bungkus single-quote agar karakter '&', '?', ';' di URL tidak dipotong shell Android
        safe_url = url.replace("'", "'\\''")
        display_id = self.find_virtual_display_id(serial) if self.active_mode == "virtual_display" else None
        disp_arg = f"--display {display_id} " if (display_id and display_id > 0) else ""
        rc, out, err = self._run_adb(
            ["-s", serial, "shell", f"am start {disp_arg}-a android.intent.action.VIEW -d '{safe_url}'"],
            timeout=10,
        )
        combined = f"{out}\n{err}"
        if rc == 0 and "Error:" not in combined and "Error type" not in combined:
            return True, f"Link dibuka di browser HP: {url}"
        return False, f"Gagal membuka link di HP: {err or out}"

    def toggle_rotation(self, serial: str) -> Tuple[bool, str]:
        # Prioritaskan orientasi live tekstur scrcpy bila tersedia agar tidak terkecoh user_rotation usang
        if self.active_texture_size and self.active_texture_size[0] > 0 and self.active_texture_size[1] > 0:
            is_currently_landscape = self.active_texture_size[0] > self.active_texture_size[1]
        else:
            rc, out, _ = self._run_adb(["-s", serial, "shell", "settings", "get", "system", "user_rotation"], timeout=6)
            cur = out.strip() if rc == 0 else "0"
            is_currently_landscape = cur in ("1", "3")

        if is_currently_landscape:
            rc, _, err = self._run_adb(
                ["-s", serial, "shell", "settings put system user_rotation 0; settings put system accelerometer_rotation 1"],
                timeout=6,
            )
            if rc == 0:
                return True, "Rotasi layar dikembalikan ke Portrait (Auto)."
            return False, f"Gagal mengubah rotasi layar: {err}"
        rc, _, err = self._run_adb(
            ["-s", serial, "shell", "settings put system accelerometer_rotation 0; settings put system user_rotation 1"],
            timeout=6,
        )
        if rc == 0:
            return True, "Rotasi layar diubah ke Landscape."
        return False, f"Gagal mengubah rotasi layar: {err}"

    def toggle_mute(self, serial: str) -> Tuple[bool, str]:
        rc, _, err = self._run_adb(["-s", serial, "shell", "input", "keyevent", "KEYCODE_VOLUME_MUTE"], timeout=6)
        if rc == 0:
            return True, "Audio HP di-Mute / Unmute."
        return False, f"Gagal mute/unmute: {err}"

    def install_apk(self, serial: str, apk_path: str) -> Tuple[bool, str]:
        fname = os.path.basename(apk_path)
        self.log(f"Memasang APK {fname} ke HP...")
        rc, out, err = self._run_adb(["-s", serial, "install", "-r", apk_path], timeout=180)
        msg = (out or err).strip()
        if rc == 0 and "success" in msg.lower():
            return True, f"APK berhasil dipasang ke HP: {fname}"
        # Fallback ke adb push + pm install -r bila Streamed/Incremental Install gagal lewat Wi-Fi atau Tailscale
        tmp_remote = f"/data/local/tmp/airdeck_{uuid.uuid4().hex[:8]}.apk"
        try:
            rc_p, out_p, err_p = self._run_adb(["-s", serial, "push", apk_path, tmp_remote], timeout=180)
            if rc_p == 0:
                rc_i, out_i, err_i = self._run_adb(["-s", serial, "shell", f"pm install -r '{tmp_remote}'"], timeout=180)
                msg_i = (out_i or err_i).strip()
                if rc_i == 0 and "success" in msg_i.lower():
                    return True, f"APK berhasil dipasang ke HP: {fname}"
                if msg_i:
                    msg = msg_i
            elif err_p or out_p:
                msg = (err_p or out_p).strip()
        finally:
            self._run_adb(["-s", serial, "shell", f"rm -f '{tmp_remote}'"], timeout=10)
        return False, f"Gagal memasang {fname}: {msg}"

    def _parse_notification_blocks(self, raw_text: str) -> List[Tuple[str, str, str, str]]:
        ignore_pkgs = {
            "android",
            "com.android.systemui",
            "com.samsung.android.incallui",
            "com.sec.android.app.shealth",
            "com.arlosoft.macrodroid",
            "com.tailscale.ipn",
            "com.kloninghp.companion",
        }
        friendly_apps = {
            "com.whatsapp": "WhatsApp",
            "com.whatsapp.w4b": "WhatsApp Business",
            "com.google.android.gm": "Gmail",
            "com.instagram.android": "Instagram",
            "org.telegram.messenger": "Telegram",
            "com.google.android.apps.messaging": "Messages",
            "com.samsung.android.messaging": "Messages",
            "com.zhiliaoapp.musically": "TikTok",
            "com.shopee.id": "Shopee",
            "com.tokopedia.tkpd": "Tokopedia",
            "com.gojek.app": "Gojek",
        }

        results: List[Tuple[str, str, str, str]] = []
        blocks = re.split(r"(?=(?:^|\n)\s*NotificationRecord\()", raw_text)
        for blk in blocks:
            if "NotificationRecord(" not in blk:
                continue
            m_head = re.search(r"pkg=([^\s]+).*?key=(\S+).*?flags=0x([0-9a-fA-F]+)", blk, flags=re.S)
            if not m_head:
                continue
            pkg, key, flags_hex = m_head.group(1), m_head.group(2).rstrip(":"), m_head.group(3)
            if pkg in ignore_pkgs:
                continue
            try:
                flags = int(flags_hex, 16)
            except ValueError:
                flags = 0
            # Lewati ongoing (0x2), no_clear (0x20), dan group summary (0x200)
            if flags & (0x2 | 0x20 | 0x200):
                continue

            def _extract_extra_field(field_pat: str) -> str:
                m_f = re.search(
                    rf"android\.(?:{field_pat})=(?:String|SpannableStringBuilder|SpannableString|SpannedString|CharSequence)\s*\((.*?)\)\s*(?=\r?\n\s*(?:[A-Za-z0-9_.]+\s*=|\}})|\Z)",
                    blk,
                    flags=re.S,
                )
                if not m_f:
                    return ""
                return re.sub(r"\s*\r?\n\s*", " ", m_f.group(1)).strip()

            title = _extract_extra_field("title")
            text = _extract_extra_field("bigText") or _extract_extra_field("text")
            if not title and not text:
                continue

            app_label = friendly_apps.get(pkg, pkg.split(".")[-1].capitalize())
            uid = f"{key}|{title}|{text}"
            results.append((uid, app_label, title, text))
        return results

    def fetch_notifications(self, serial: str, hw_id: str = "") -> Optional[List[Tuple[str, str, str, str]]]:
        """
        Baca notifikasi aktif secara SUPER RINGAN (2 tahap):
        1) Panggil `cmd notification list` (~80 ms, <1 KB, hampir 0 beban CPU HP).
        2) Hanya panggil `cmd notification get <key>` untuk kunci baru atau aplikasi pesan/OTP aktif.
        Fallback ke `dumpsys notification --noredact` hanya di Android lama (<11).
        Mengembalikan None jika gagal baca agar state sebelumnya tidak ter-reset.
        """
        ignore_pkgs = {
            "android",
            "com.android.systemui",
            "com.samsung.android.incallui",
            "com.sec.android.app.shealth",
            "com.arlosoft.macrodroid",
            "com.tailscale.ipn",
            "com.kloninghp.companion",
        }
        dynamic_pkgs = (
            "whatsapp",
            "telegram",
            "messaging",
            "mms",
            "sms",
            "gmail",
            "mail",
            "bank",
            "bca",
            "mandiri",
            "bri",
            "bni",
            "gopay",
            "gojek",
            "ovo",
            "dana",
            "shopee",
            "tokopedia",
        )

        cache_id = hw_id or serial
        cmd_list_cap = self._notif_use_cmd_list.get(cache_id)

        if cmd_list_cap is not False:
            rc, out, err = self._run_adb(["-s", serial, "shell", "cmd", "notification", "list"], timeout=4)
            if rc == 0 and ("|" in out or not out.strip()):
                self._notif_use_cmd_list[cache_id] = True
                keys: List[Tuple[str, str]] = []
                for line in out.splitlines():
                    k = line.strip()
                    if not k or "|" not in k:
                        continue
                    parts = k.split("|")
                    pkg = parts[1] if len(parts) > 1 else ""
                    if not pkg or pkg in ignore_pkgs:
                        continue
                    keys.append((k, pkg))

                prev_keys = self._notif_known_keys.get(cache_id)
                cur_key_set = {k for k, _ in keys}

                # Inisialisasi awal: seed UID asli untuk dynamic_pkgs agar Poll ke-2 tidak mengulang notif/OTP lama
                if prev_keys is None:
                    self._notif_known_keys[cache_id] = cur_key_set
                    dyn_seed = [k for k, pkg in keys if any(tag in pkg.lower() for tag in dynamic_pkgs)][:5]
                    seeded: List[Tuple[str, str, str, str]] = [
                        (f"{k}|init|", pkg.split(".")[-1].capitalize(), "", "") for k, pkg in keys
                    ]
                    if dyn_seed:
                        batch_cmds = [f"cmd notification get '{k.replace(chr(39), chr(39) + chr(92) + chr(39) + chr(39))}'" for k in dyn_seed]
                        rc_s, out_s, _ = self._run_adb(["-s", serial, "shell", "; ".join(batch_cmds)], timeout=6)
                        if rc_s == 0 and out_s:
                            seeded.extend(self._parse_notification_blocks(out_s))
                    return seeded

                # Buang key yang sudah tidak ada di statusbar dari known_keys, tahan key baru sampai sukses dibaca
                active_known = prev_keys & cur_key_set
                new_keys = [k for k, _ in keys if k not in active_known]
                to_fetch: List[str] = list(new_keys[:5])
                if len(to_fetch) < 5:
                    dyn_candidates = [
                        k for k, pkg in keys
                        if k not in to_fetch and any(tag in pkg.lower() for tag in dynamic_pkgs)
                    ]
                    if dyn_candidates:
                        slots = 5 - len(to_fetch)
                        start_idx = self._notif_dyn_cursor.get(cache_id, 0) % len(dyn_candidates)
                        rotated = dyn_candidates[start_idx:] + dyn_candidates[:start_idx]
                        picked = rotated[:slots]
                        to_fetch.extend(picked)
                        self._notif_dyn_cursor[cache_id] = (start_idx + len(picked)) % len(dyn_candidates)

                if not to_fetch:
                    self._notif_known_keys[cache_id] = active_known
                    return []

                batch_cmds = []
                for k in to_fetch[:5]:
                    safe_k = k.replace("'", "'\\''")
                    batch_cmds.append(f"cmd notification get '{safe_k}'")
                rc2, out2, _ = self._run_adb(["-s", serial, "shell", "; ".join(batch_cmds)], timeout=6)
                if rc2 != 0:
                    # Jangan tandai new_keys sebagai sudah dibaca saat jaringan gagal sesaat
                    self._notif_known_keys[cache_id] = active_known
                    return None
                # Hanya tandai key yang benar-benar diambil pada batch ini (key burst ke-6+ diambil di poll berikutnya)
                fetched_set = set(to_fetch[:5])
                self._notif_known_keys[cache_id] = active_known | (fetched_set & cur_key_set)
                return self._parse_notification_blocks(out2) if out2 else []

            err_low = f"{out}\n{err}".lower()
            if "unknown command" in err_low or "no shell command" in err_low:
                self._notif_use_cmd_list[cache_id] = False
            elif cmd_list_cap is True:
                # Android 11+ sudah terkonfirmasi dukung cmd notification list; jangan jatuh ke dumpsys berat saat Wi-Fi timeout
                return None

        # Fallback Android lama (<11)
        rc, out, _ = self._run_adb(["-s", serial, "shell", "dumpsys", "notification", "--noredact"], timeout=8)
        if rc != 0 or not out:
            return None
        return self._parse_notification_blocks(out)
