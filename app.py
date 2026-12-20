"""
AirDeck - Aplikasi Desktop Windows untuk Mirroring & HP Virtual Android.
Dirancang untuk koneksi USB, Wi-Fi, dan Tailscale dengan kontrol terpadu yang ringan di HP.
"""

from __future__ import annotations

import collections
import ctypes
import ctypes.wintypes
import datetime
import os
import posixpath
import re
import subprocess
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox
from typing import Dict, List, Optional, Set, Tuple

APP_VERSION = "2.3.1"

import customtkinter as ctk
from PIL import Image
import pystray

from adb_manager import (
    AdbScrcpyManager,
    BASE_DIR,
    DeviceInfo,
    QUALITY_LADDER,
    QUALITY_PRESETS,
    RESOURCE_DIR,
    VIRTUAL_DISPLAY_PRESETS,
    evaluate_adaptive_quality,
    extract_otp_code,
    is_tailscale_serial,
    load_config,
    pick_initial_quality,
    ping_host_ms,
    save_config,
)
from brand_icons import get_brand_icon_paths
from ui_icons import get_icon
import win_drop
import win_security

ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")

# Wajib dipanggil sebelum jendela dibuat agar Taskbar Windows 11 memakai ikon AirDeck (bukan ikon Python)
APP_AUMID_MAIN = "AirDeck.VirtualAndroid.App.1"
APP_AUMID_MIRROR = "AirDeck.VirtualAndroid.PhoneMirror.1"

try:
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_AUMID_MAIN)
except Exception:
    pass

# Token desain terpadu (Ink-Graphite Hardware Deck — sinkron dengan AirDeck Android)
T = {
    "bg_deep": "#0B0D12",
    "bg_rail": "#0F121A",
    "bg_surface": "#12151E",
    "bg_inset": "#151924",
    "bg_raised": "#191D29",
    "bg_input": "#10131C",
    "bg_hover": "#232838",
    "border": "#232836",
    "border_strong": "#32394D",
    "text_primary": "#F1F4F9",
    "text_secondary": "#9CA6BA",
    "text_muted": "#747F96",
    "accent": "#2563EB",
    "accent_hover": "#1D4ED8",
    "accent_subtle": "#172542",
    "accent_text": "#60A5FA",
    "cta_bg": "#F1F4F9",
    "cta_hover": "#DCE2EC",
    "cta_text": "#0B0D12",
    "success": "#4ADE80",
    "success_bg": "#10261C",
    "warning": "#FBBF24",
    "warning_bg": "#261F10",
    "danger": "#DC2626",
    "danger_hover": "#B91C1C",
    "danger_subtle": "#2A1519",
    "danger_text": "#F87171",
}

FONT_UI = "Segoe UI"
FONT_MONO = "Consolas"


def _get_win32_root_hwnd(win: tk.Misc) -> int:
    try:
        user32 = ctypes.windll.user32
        wid = win.winfo_id()
        GA_ROOT = 2
        return int(user32.GetAncestor(wid, GA_ROOT) or user32.GetParent(wid) or wid)
    except Exception:
        return 0


class _WinGUID(ctypes.Structure):
    _fields_ = [
        ("Data1", ctypes.wintypes.DWORD),
        ("Data2", ctypes.wintypes.WORD),
        ("Data3", ctypes.wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]


class _WinPROPERTYKEY(ctypes.Structure):
    _fields_ = [("fmtid", _WinGUID), ("pid", ctypes.wintypes.DWORD)]


class _WinPROPVARIANT(ctypes.Structure):
    _fields_ = [
        ("vt", ctypes.wintypes.WORD),
        ("wReserved1", ctypes.wintypes.WORD),
        ("wReserved2", ctypes.wintypes.WORD),
        ("wReserved3", ctypes.wintypes.WORD),
        ("val", ctypes.c_void_p),
        ("pad", ctypes.c_uint64),
    ]


_IID_IPROPERTYSTORE = _WinGUID(
    0x886D8EEB, 0x8CF2, 0x4446,
    (ctypes.c_ubyte * 8)(0x8D, 0x02, 0xCD, 0xBA, 0x1D, 0xBD, 0xCF, 0x99),
)
_FMTID_AUMID = _WinGUID(
    0x9F4C2855, 0x9F79, 0x4B39,
    (ctypes.c_ubyte * 8)(0xA8, 0xD0, 0xE1, 0xD4, 0x2D, 0xE1, 0xD5, 0xF3),
)
_PKEY_AUMID_ID = _WinPROPERTYKEY(_FMTID_AUMID, 5)
_PKEY_AUMID_PREVENT_PIN = _WinPROPERTYKEY(_FMTID_AUMID, 9)


def _set_window_app_user_model_id(
    win: tk.Misc,
    aumid: Optional[str],
    prevent_pinning: bool = False,
) -> bool:
    """Atur (atau hapus jika None) PKEY_AppUserModel_ID per jendela agar terpisah di Taskbar Windows 11."""
    if sys.platform != "win32":
        return False
    com_inited = False
    ole32 = None
    try:
        hwnd = _get_win32_root_hwnd(win)
        if not hwnd:
            return False

        ole32 = ctypes.WinDLL("ole32", use_last_error=True)
        shell32 = ctypes.WinDLL("shell32", use_last_error=True)
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, ctypes.wintypes.DWORD]
        ole32.CoInitializeEx.restype = ctypes.c_long
        ole32.CoUninitialize.argtypes = []
        ole32.CoUninitialize.restype = None

        hr_com_init = ole32.CoInitializeEx(None, 2)
        if hr_com_init in (0, 1):
            com_inited = True

        if aumid:
            GWL_EXSTYLE = -20
            WS_EX_APPWINDOW = 0x00040000
            WS_EX_TOOLWINDOW = 0x00000080
            user32.GetWindowLongW.argtypes = [ctypes.wintypes.HWND, ctypes.c_int]
            user32.GetWindowLongW.restype = ctypes.c_long
            user32.SetWindowLongW.argtypes = [ctypes.wintypes.HWND, ctypes.c_int, ctypes.c_long]
            user32.SetWindowLongW.restype = ctypes.c_long
            ex_style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            new_ex = (ex_style | WS_EX_APPWINDOW) & ~WS_EX_TOOLWINDOW
            if new_ex != ex_style:
                user32.SetWindowLongW(hwnd, GWL_EXSTYLE, ctypes.c_long(new_ex))

        get_store = shell32.SHGetPropertyStoreForWindow
        get_store.argtypes = [
            ctypes.wintypes.HWND,
            ctypes.POINTER(_WinGUID),
            ctypes.POINTER(ctypes.c_void_p),
        ]
        get_store.restype = ctypes.c_long

        pps = ctypes.c_void_p()
        hr = get_store(hwnd, ctypes.byref(_IID_IPROPERTYSTORE), ctypes.byref(pps))
        if hr != 0 or not pps.value:
            return False

        vtable = ctypes.cast(
            ctypes.cast(pps, ctypes.POINTER(ctypes.c_void_p))[0],
            ctypes.POINTER(ctypes.c_void_p),
        )
        release_fn = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vtable[2])
        set_val_fn = ctypes.WINFUNCTYPE(
            ctypes.c_long,
            ctypes.c_void_p,
            ctypes.POINTER(_WinPROPERTYKEY),
            ctypes.POINTER(_WinPROPVARIANT),
        )(vtable[6])
        commit_fn = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p)(vtable[7])

        try:
            pv = _WinPROPVARIANT()
            buf = None
            if aumid:
                buf = ctypes.create_unicode_buffer(aumid)
                pv.vt = 31
                pv.val = ctypes.cast(buf, ctypes.c_void_p).value
            else:
                pv.vt = 0
            hr_set = set_val_fn(pps, ctypes.byref(_PKEY_AUMID_ID), ctypes.byref(pv))

            if aumid and prevent_pinning:
                pv_pin = _WinPROPVARIANT()
                pv_pin.vt = 11
                pv_pin.val = 0xFFFF
                set_val_fn(pps, ctypes.byref(_PKEY_AUMID_PREVENT_PIN), ctypes.byref(pv_pin))
            elif not aumid:
                pv_empty = _WinPROPVARIANT()
                pv_empty.vt = 0
                set_val_fn(pps, ctypes.byref(_PKEY_AUMID_PREVENT_PIN), ctypes.byref(pv_empty))

            hr_com = commit_fn(pps)
            return hr_set == 0 and hr_com == 0
        finally:
            release_fn(pps)
    except Exception:
        return False
    finally:
        if com_inited and ole32 is not None:
            try:
                ole32.CoUninitialize()
            except Exception:
                pass


def _normalize_addr(addr: str) -> str:
    clean = addr.strip()
    if clean and ":" not in clean:
        return f"{clean}:5555"
    return clean


def _format_file_size(num_bytes: int) -> str:
    if num_bytes <= 0:
        return ""
    if num_bytes < 1024:
        return f"{num_bytes} B"
    if num_bytes < 1024 * 1024:
        return f"{num_bytes / 1024:.0f} KB"
    if num_bytes < 1024 * 1024 * 1024:
        return f"{num_bytes / (1024 * 1024):.1f} MB"
    return f"{num_bytes / (1024 * 1024 * 1024):.2f} GB"


MODE_ITEMS = [
    ("virtual_screen_off", "Layar Mati"),
    ("virtual_display", "Virtual Display"),
    ("normal", "Normal"),
]

MODE_DESCRIPTIONS = {
    "virtual_screen_off": "Layar fisik HP padam sejak awal tanpa tombol nyalakan layar (privat).",
    "virtual_display": "Buka layar Android kedua yang terpisah khusus di jendela PC.",
    "normal": "Layar fisik HP tetap menyala bersamaan dengan mirroring di PC.",
}

QUALITY_LABEL_TO_KEY = {v["label"]: k for k, v in QUALITY_PRESETS.items()}
QUALITY_KEY_TO_LABEL = {k: v["label"] for k, v in QUALITY_PRESETS.items()}

VDISP_LABEL_TO_KEY = {v: k for k, v in VIRTUAL_DISPLAY_PRESETS.items()}
VDISP_KEY_TO_LABEL = {k: v for k, v in VIRTUAL_DISPLAY_PRESETS.items()}


class _HoverTooltip:
    """Tooltip gelap tenang dengan border hairline yang stabil pada widget CTk."""

    def __init__(self, widget: tk.Misc, text: str, delay_ms: int = 260) -> None:
        self.widget = widget
        self.text = text
        self.delay_ms = delay_ms
        self._after_id: Optional[str] = None
        self._leave_id: Optional[str] = None
        self._tip_win: Optional[tk.Toplevel] = None
        self._bind_recursive(widget)

    def _bind_recursive(self, w: tk.Misc) -> None:
        w.bind("<Enter>", self._on_enter, add="+")
        w.bind("<Leave>", self._on_leave, add="+")
        w.bind("<ButtonPress>", self._hide, add="+")
        w.bind("<Destroy>", self._hide, add="+")
        try:
            for child in w.winfo_children():
                self._bind_recursive(child)
        except Exception:
            pass

    def _on_enter(self, _event=None) -> None:
        self._cancel_leave()
        if self._tip_win is None:
            self._schedule()

    def _on_leave(self, _event=None) -> None:
        self._cancel_leave()
        try:
            self._leave_id = self.widget.after(45, self._check_leave)
        except Exception:
            self._hide()

    def _cancel_leave(self) -> None:
        if self._leave_id:
            try:
                self.widget.after_cancel(self._leave_id)
            except Exception:
                pass
            self._leave_id = None

    def _check_leave(self) -> None:
        self._leave_id = None
        try:
            if not self.widget.winfo_exists():
                self._hide()
                return
            px, py = self.widget.winfo_pointerxy()
            rx = self.widget.winfo_rootx()
            ry = self.widget.winfo_rooty()
            rw = self.widget.winfo_width()
            rh = self.widget.winfo_height()
            if rx <= px <= rx + rw and ry <= py <= ry + rh:
                return
        except Exception:
            pass
        self._hide()

    def _schedule(self) -> None:
        self._cancel()
        try:
            self._after_id = self.widget.after(self.delay_ms, self._show)
        except Exception:
            pass

    def _cancel(self) -> None:
        if self._after_id:
            try:
                self.widget.after_cancel(self._after_id)
            except Exception:
                pass
            self._after_id = None

    def _show(self) -> None:
        self._after_id = None
        if self._tip_win is not None or not self.widget.winfo_exists():
            return
        try:
            x = self.widget.winfo_rootx() + self.widget.winfo_width() + 8
            y = self.widget.winfo_rooty() + 2
            screen_w = self.widget.winfo_screenwidth()
            tw = tk.Toplevel(self.widget)
            tw.wm_overrideredirect(True)
            tw.wm_attributes("-topmost", True)
            tw.configure(bg=T["border_strong"])
            lbl = tk.Label(
                tw,
                text=self.text,
                bg=T["bg_surface"],
                fg=T["text_primary"],
                font=(FONT_UI, 9),
                padx=10,
                pady=5,
                justify="left",
            )
            lbl.pack(padx=1, pady=1)
            tw.update_idletasks()
            tip_w = tw.winfo_reqwidth()
            if x + tip_w > screen_w - 8:
                x = max(8, self.widget.winfo_rootx() - tip_w - 8)
            tw.wm_geometry(f"+{x}+{y}")
            self._tip_win = tw
        except Exception:
            self._hide()

    def _hide(self, _event=None) -> None:
        self._cancel()
        self._cancel_leave()
        if self._tip_win is not None:
            try:
                self._tip_win.destroy()
            except Exception:
                pass
            self._tip_win = None


def _attach_tooltip(widget: tk.Misc, text: str) -> _HoverTooltip:
    return _HoverTooltip(widget, text)


if sys.platform == "win32":
    _u32_app = ctypes.WinDLL("user32", use_last_error=True)
    _u32_app.LoadImageW.argtypes = [
        ctypes.wintypes.HINSTANCE,
        ctypes.wintypes.LPCWSTR,
        ctypes.wintypes.UINT,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.wintypes.UINT,
    ]
    _u32_app.LoadImageW.restype = ctypes.wintypes.HANDLE
    _u32_app.SendMessageW.argtypes = [
        ctypes.wintypes.HWND,
        ctypes.wintypes.UINT,
        ctypes.wintypes.WPARAM,
        ctypes.wintypes.LPARAM,
    ]
    _u32_app.SendMessageW.restype = ctypes.c_ssize_t
    _u32_app.DestroyIcon.argtypes = [ctypes.wintypes.HICON]
    _u32_app.DestroyIcon.restype = ctypes.wintypes.BOOL
    _u32_app.GetAncestor.argtypes = [ctypes.wintypes.HWND, ctypes.wintypes.UINT]
    _u32_app.GetAncestor.restype = ctypes.wintypes.HWND
    _u32_app.GetForegroundWindow.argtypes = []
    _u32_app.GetForegroundWindow.restype = ctypes.wintypes.HWND
    _u32_app.IsChild.argtypes = [ctypes.wintypes.HWND, ctypes.wintypes.HWND]
    _u32_app.IsChild.restype = ctypes.wintypes.BOOL
    _u32_app.GetAsyncKeyState.argtypes = [ctypes.c_int]
    _u32_app.GetAsyncKeyState.restype = ctypes.c_short
    _u32_app.MonitorFromWindow.argtypes = [ctypes.wintypes.HWND, ctypes.wintypes.DWORD]
    _u32_app.MonitorFromWindow.restype = ctypes.wintypes.HMONITOR
    _u32_app.MonitorFromPoint.argtypes = [ctypes.wintypes.POINT, ctypes.wintypes.DWORD]
    _u32_app.MonitorFromPoint.restype = ctypes.wintypes.HMONITOR
else:
    _u32_app = None


def _get_work_area_px(win: Optional[tk.Misc] = None, pt: Optional[Tuple[int, int]] = None) -> Tuple[int, int, int, int]:
    """Ambil area kerja monitor aktif (mendukung multi-monitor Windows, piksel fisik tanpa taskbar)."""
    try:
        class _RECT(ctypes.Structure):
            _fields_ = [
                ("left", ctypes.c_long),
                ("top", ctypes.c_long),
                ("right", ctypes.c_long),
                ("bottom", ctypes.c_long),
            ]

        class _MONITORINFO(ctypes.Structure):
            _fields_ = [
                ("cbSize", ctypes.wintypes.DWORD),
                ("rcMonitor", _RECT),
                ("rcWork", _RECT),
                ("dwFlags", ctypes.wintypes.DWORD),
            ]

        if _u32_app is not None:
            MONITOR_DEFAULTTONEAREST = 2
            hmon = None
            if pt is not None:
                hmon = _u32_app.MonitorFromPoint(ctypes.wintypes.POINT(int(pt[0]), int(pt[1])), MONITOR_DEFAULTTONEAREST)
            elif win is not None:
                hwnd = _get_win32_root_hwnd(win)
                if hwnd:
                    hmon = _u32_app.MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST)
            if hmon:
                mi = _MONITORINFO()
                mi.cbSize = ctypes.sizeof(mi)
                _u32_app.GetMonitorInfoW.argtypes = [ctypes.wintypes.HMONITOR, ctypes.POINTER(_MONITORINFO)]
                _u32_app.GetMonitorInfoW.restype = ctypes.wintypes.BOOL
                if _u32_app.GetMonitorInfoW(hmon, ctypes.byref(mi)):
                    r = mi.rcWork
                    if r.right > r.left and r.bottom > r.top:
                        return int(r.left), int(r.top), int(r.right), int(r.bottom)

        rect = _RECT()
        SPI_GETWORKAREA = 0x0030
        if ctypes.windll.user32.SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(rect), 0):
            if rect.right > rect.left and rect.bottom > rect.top:
                return int(rect.left), int(rect.top), int(rect.right), int(rect.bottom)
    except Exception:
        pass
    try:
        u32 = ctypes.windll.user32
        return 0, 0, max(800, int(u32.GetSystemMetrics(0))), max(600, int(u32.GetSystemMetrics(1)) - 48)
    except Exception:
        return 0, 0, 1920, 1032


def _get_windows_idle_ms() -> int:
    """Ambil durasi diam input mouse/keyboard Windows (ms) dari kernel tanpa beban HP."""
    try:
        import ctypes.wintypes as wt

        class _LASTINPUTINFO(ctypes.Structure):
            _fields_ = [("cbSize", wt.UINT), ("dwTime", wt.DWORD)]

        lii = _LASTINPUTINFO()
        lii.cbSize = ctypes.sizeof(lii)
        if ctypes.windll.user32.GetLastInputInfo(ctypes.byref(lii)):
            tick = ctypes.windll.kernel32.GetTickCount()
            return int((tick - lii.dwTime) & 0xFFFFFFFF)
    except Exception:
        pass
    return 0


class KloningHpApp(ctk.CTk):
    def __init__(self, start_in_tray: bool = False) -> None:
        super().__init__()
        self._closing: bool = False
        self.cfg = load_config()
        self.title("AirDeck — Virtual Android Controller")
        self.configure(fg_color=T["bg_deep"])

        app_w = max(860, int(self.cfg.get("app_window_w") or 880))
        app_h = max(624, int(self.cfg.get("app_window_h") or 632))
        app_x = self.cfg.get("app_window_x")
        app_y = self.cfg.get("app_window_y")
        if isinstance(app_x, int) and isinstance(app_y, int):
            wl, wt, wr, wb = _get_work_area_px(pt=(app_x, app_y))
            app_x = max(wl + 8, min(app_x, wr - 240))
            app_y = max(wt + 8, min(app_y, wb - 180))
            self.geometry(f"{app_w}x{app_h}+{app_x}+{app_y}")
        else:
            self.geometry(f"{app_w}x{app_h}")
        self.minsize(820, 624)
        if self.cfg.get("app_window_zoomed") and not start_in_tray:
            self.after(80, lambda: self.state("zoomed"))

        self._font_cache: Dict[Tuple[int, str, bool], ctk.CTkFont] = {}
        self._icon_photo: Optional[tk.PhotoImage] = None
        self._mirror_icon_photo: Optional[tk.PhotoImage] = None
        self._brand_logo_img: Optional[ctk.CTkImage] = None
        self._hicon_cache: Dict[Tuple[str, int], int] = {}
        self._mirror_brand_key: Optional[str] = None
        self._mirror_friendly_name: str = ""
        self._apply_window_icon(self, set_default=True)

        self._save_app_geo_after_id: Optional[str] = None
        self.manager = AdbScrcpyManager(logger=self._log_threadsafe)
        self.raw_devices: List[DeviceInfo] = []
        self.devices: List[DeviceInfo] = []
        self.device_map: Dict[str, DeviceInfo] = {}
        self.mini_remote: Optional[ctk.CTkToplevel] = None
        self.mirror_host: Optional[tk.Frame] = None
        self._embedded_hwnd: int = 0
        self._active_scrcpy_title: Optional[str] = None
        self._save_geo_after_id: Optional[str] = None
        self._user_stopped: bool = False
        self._active_serial: Optional[str] = None
        self._active_hw_id: str = ""
        self._active_session_prefs: Optional[tuple] = None
        self._auto_retry_count: int = 0
        self._auto_retry_after_id: Optional[str] = None
        self._idle_reconnect_busy: bool = False
        self._device_poll_busy: bool = False
        self._notif_poll_busy: bool = False
        self._battery_poll_busy: bool = False
        self._last_device_sig: Tuple[Tuple[str, str], ...] = ()
        self._last_switch_ts: float = 0.0
        self._mirror_session_id: int = 0
        self._failed_serial_until: Dict[str, float] = {}
        self._upgrade_candidate_serial: Optional[str] = None
        self._upgrade_candidate_hits: int = 0
        self._auto_wifi_attempted_usb: Set[str] = set()
        self._cached_apps_by_hw: Dict[str, List[Tuple[str, str, bool]]] = {}
        self._apps_dialog: Optional[ctk.CTkToplevel] = None
        self._apps_dialog_hw: str = ""
        self._transfer_dialog: Optional[ctk.CTkToplevel] = None
        self._transfer_dialog_hw: str = ""
        self._unlock_busy: bool = False
        self._tray_icon: Optional[pystray.Icon] = None
        self._log_visible: bool = False
        self._log_height_delta: int = 0
        self._current_mode: str = self.cfg.get("mode", "virtual_screen_off")
        self._mode_buttons: Dict[str, ctk.CTkButton] = {}
        self._conn_tab_buttons: Dict[str, ctk.CTkButton] = {}
        self._conn_tab_frames: Dict[str, ctk.CTkFrame] = {}
        self._is_recording: bool = False
        self._record_start_ts: float = 0.0
        self._record_timer_id: Optional[str] = None
        self._current_record_path: Optional[str] = None
        self._btn_record: Optional[ctk.CTkButton] = None
        self._btn_screen_on: Optional[ctk.CTkButton] = None
        self._btn_screen_off: Optional[ctk.CTkButton] = None
        self._screen_off_tooltip: Optional[_HoverTooltip] = None
        self._active_mirror_mode: str = self.cfg.get("mode", "virtual_screen_off")
        self._mirror_orientation: str = "portrait"
        self._portrait_mirror_size: Tuple[int, int] = (
            max(340, int(self.cfg.get("mirror_window_w") or 372)),
            max(520, int(self.cfg.get("mirror_window_h") or 584)),
        )
        self._landscape_mirror_size: Optional[Tuple[int, int]] = None
        self._pre_landscape_geo: Optional[Tuple[int, int, int, int]] = None
        self._pending_orientation_tex: Optional[Tuple[int, int]] = None
        self._auto_resizing_mirror: bool = False
        self._auto_resize_release_id: Optional[str] = None
        self._refit_after_ids: List[str] = []
        self._seen_notif_ids: Optional[Dict[str, None]] = None
        self._seen_notif_hw: str = ""
        self._notif_unverified_hinted: bool = False
        self._notif_history: collections.deque = collections.deque(maxlen=60)
        self._notif_dialog: Optional[ctk.CTkToplevel] = None
        self._alerted_bat_high: Dict[str, bool] = {}
        self._alerted_bat_low: Dict[str, bool] = {}
        self._restarting_mirror: bool = False
        self._vdisp_guided_session: int = -1
        self._active_quality_tier: str = "balanced"
        self._pending_quality_pref: Optional[str] = None
        self._quality_change_gen: int = 0
        self._last_rtt_ms: Optional[int] = None
        self._icmp_ever_ok: bool = False
        self._icmp_fail_streak: int = 0
        self._last_active_poll_ts: float = 0.0
        self._rtt_history: List[int] = []
        self._adaptive_bad_hits: int = 0
        self._adaptive_good_hits: int = 0
        self._last_quality_switch_ts: float = 0.0
        self._last_mirror_activity_ts: float = 0.0
        self._quality_poll_busy: bool = False
        self._serial_ip_cache: Dict[str, str] = {}
        self._stop_op_lock = threading.Lock()
        self._drop_queue: collections.deque = collections.deque()
        self._drop_worker_busy: bool = False
        self._drop_lock = threading.Lock()

        self._build_ui()
        self._bind_hotkeys(self)
        self._check_environment()
        self.refresh_devices()
        self._start_tray_icon()

        self.after(350, self._auto_connect_on_startup)
        self.after(5000, self._poll_notifications)
        self.after(20000, self._poll_battery_alerts)
        self.after(8000, self._poll_idle_reconnect)
        # Satu poller terpadu tiap 3 detik untuk deteksi colok/cabut + upgrade jalur (hemat proses ADB)
        self.after(3000, self._poll_device_changes)
        # Monitor latensi jaringan ringan tiap 6 detik untuk kualitas adaptif otomatis (0 beban HP)
        self.after(6000, self._poll_adaptive_quality)

        self.bind("<Configure>", self._on_app_configure)
        self.protocol("WM_DELETE_WINDOW", self._on_window_close_button)

        if start_in_tray:
            self.after(120, self._hide_to_tray)

    # ------------------------------------------------------------------ Fonts & Helpers
    def _safe_after(self, ms: int, fn) -> Optional[str]:
        """Jadwalkan callback ke main thread Tk secara aman dari thread latar tanpa crash saat shutdown."""
        if self._closing:
            return None
        try:
            return self.after(ms, fn)
        except (RuntimeError, tk.TclError):
            return None

    def _font(self, size: int = 12, weight: str = "normal", mono: bool = False) -> ctk.CTkFont:
        key = (size, weight, mono)
        cached = self._font_cache.get(key)
        if cached is not None:
            return cached
        f = ctk.CTkFont(family=FONT_MONO if mono else FONT_UI, size=size, weight=weight)
        self._font_cache[key] = f
        return f

    def _load_brand_logo(self) -> Optional[ctk.CTkImage]:
        if self._brand_logo_img is not None:
            return self._brand_logo_img
        for p in (RESOURCE_DIR / "assets" / "airdeck.png", BASE_DIR / "assets" / "airdeck.png"):
            if p.exists():
                try:
                    img = Image.open(p).convert("RGBA").resize((64, 64), Image.Resampling.LANCZOS)
                    self._brand_logo_img = ctk.CTkImage(light_image=img, dark_image=img, size=(32, 32))
                    return self._brand_logo_img
                except Exception:
                    pass
        return None

    def _set_status_badge(self, text: str, dot_color: str, text_color: str, bg_color: str) -> None:
        if self._closing or not self.winfo_exists():
            return
        self.status_pill.configure(fg_color=bg_color)
        self.status_dot.configure(image=get_icon("dot", dot_color, size=10))
        self.status_lbl.configure(text=text, text_color=text_color)

    def _bind_hotkeys(self, target_win: tk.Misc) -> None:
        """Pasang pintasan keyboard cepat tanpa mengganggu pengetikan di kolom input."""
        def _guard(fn):
            def _handler(event):
                cls = event.widget.winfo_class() if event and event.widget else ""
                if cls in ("Entry", "Text"):
                    return None
                fn()
                return "break"
            return _handler

        for seq, fn in (
            ("<Control-r>", self.refresh_devices),
            ("<Control-R>", self.refresh_devices),
            ("<Control-m>", self._on_toggle_mirror),
            ("<Control-M>", self._on_toggle_mirror),
            ("<Control-u>", self._on_unlock_pin),
            ("<Control-U>", self._on_unlock_pin),
            ("<Control-s>", self._on_screenshot),
            ("<Control-S>", self._on_screenshot),
            ("<Control-f>", self._open_file_transfer_dialog),
            ("<Control-F>", self._open_file_transfer_dialog),
            ("<Control-l>", self._on_open_url_on_phone),
            ("<Control-L>", self._on_open_url_on_phone),
        ):
            target_win.bind(seq, _guard(fn), add="+")

    def _get_autostart_command(self) -> str:
        if getattr(sys, "frozen", False):
            return f'"{Path(sys.executable).resolve()}" --tray'
        pyw = Path(sys.executable).with_name("pythonw.exe")
        runner = pyw if pyw.exists() else Path(sys.executable)
        return f'"{runner}" "{Path(__file__).resolve()}" --tray'

    def _get_autostart_expected_target(self) -> str:
        if getattr(sys, "frozen", False):
            return str(Path(sys.executable).resolve())
        return str(Path(__file__).resolve())

    def _on_toggle_autostart(self) -> None:
        want = bool(self.autostart_var.get())
        ok, msg = win_security.set_windows_autostart(want, self._get_autostart_command())
        self._append_log(msg)
        if not ok:
            self.autostart_var.set(win_security.is_windows_autostart_enabled(self._get_autostart_expected_target()))

    def _current_session_prefs_tuple(self) -> tuple:
        # Kualitas Video diterapkan langsung (live) saat dipilih, sehingga tidak perlu menunggu tombol Terapkan
        return (
            self._current_mode,
            VDISP_LABEL_TO_KEY.get(self.vdisp_var.get(), "720x1600/300"),
            bool(self.audio_var.get()),
        )

    def _update_quality_live_label(self) -> None:
        if self._closing or not hasattr(self, "quality_live_lbl") or not self.winfo_exists():
            return
        q_pref = self.cfg.get("quality", "auto")
        if self.manager.is_scrcpy_running():
            short = QUALITY_PRESETS.get(self._active_quality_tier, QUALITY_PRESETS["balanced"])["short"]
            tr = self._active_transport_type(self._active_serial)
            if q_pref == "auto":
                if tr == "USB":
                    txt = f"Auto: {short} (USB)"
                    col = T["success"]
                elif self._last_rtt_ms is not None:
                    txt = f"Auto: {short} ({self._last_rtt_ms} ms)"
                    col = T["success"] if self._last_rtt_ms <= 45 else (T["warning"] if self._last_rtt_ms <= 110 else T["danger_text"])
                else:
                    txt = f"Auto: {short} ({tr})"
                    col = T["accent_text"]
            else:
                txt = f"Manual: {short}"
                col = T["accent_text"]
            self.quality_live_lbl.configure(text=txt, text_color=col)
        else:
            if q_pref == "auto":
                dev = self._get_selected_device()
                if dev and dev.state == "device":
                    est = pick_initial_quality(dev.connection_type, None)
                    short = QUALITY_PRESETS[est]["short"]
                    self.quality_live_lbl.configure(text=f"Auto siap ({dev.connection_type} -> {short})", text_color=T["text_muted"])
                else:
                    self.quality_live_lbl.configure(text="Mode Adaptif aktif", text_color=T["text_muted"])
            else:
                short = QUALITY_PRESETS.get(q_pref, QUALITY_PRESETS["balanced"])["short"]
                self.quality_live_lbl.configure(text=f"Manual: {short}", text_color=T["text_muted"])

    def _resolve_target_quality(self, serial: str, q_pref: str) -> Tuple[str, Optional[int]]:
        if q_pref in QUALITY_LADDER:
            return q_pref, None
        conn_type = self._active_transport_type(serial)
        if conn_type == "USB":
            return "high", 0
        ip = self._get_probe_ip_for_serial(serial, allow_adb=False)
        rtt = ping_host_ms(ip, timeout_ms=220) if ip else None
        return pick_initial_quality(conn_type, rtt), rtt

    def _get_probe_ip_for_serial(self, serial: str, allow_adb: bool = True) -> Optional[str]:
        if not serial:
            return None
        if serial in self._serial_ip_cache:
            return self._serial_ip_cache[serial]
        host = serial.split(":", 1)[0].strip()
        parts = host.split(".")
        if len(parts) == 4 and all(p.isdigit() for p in parts):
            self._serial_ip_cache[serial] = host
            return host
        if allow_adb and (serial.startswith("adb-") or "_adb-tls" in serial):
            ip = self.manager.get_device_wifi_ip(serial)
            if ip:
                self._serial_ip_cache[serial] = ip
                return ip
        return None

    def _on_quality_changed(self, _value: str = "") -> None:
        self._save_current_prefs()
        self._update_quality_live_label()
        if not self._active_serial or (not self.manager.is_scrcpy_running() and not self._restarting_mirror):
            return
        if self._is_recording:
            self._append_log("Kualitas baru disimpan dan akan diterapkan setelah rekaman selesai.")
            return
        q_pref = self.cfg.get("quality", "auto")
        if self._restarting_mirror:
            # Antrekan pilihan kualitas agar diterapkan segera setelah restart selesai
            self._pending_quality_pref = q_pref
            return
        self._pending_quality_pref = None
        self._quality_change_gen += 1
        my_gen = self._quality_change_gen
        serial = self._active_serial

        def _task() -> None:
            target_tier, rtt = self._resolve_target_quality(serial, q_pref)
            if rtt is not None:
                self._last_rtt_ms = rtt
                self._icmp_ever_ok = True

            def _apply() -> None:
                if self._closing or my_gen != self._quality_change_gen:
                    return
                if self._restarting_mirror:
                    self._pending_quality_pref = q_pref
                    return
                if target_tier != self._active_quality_tier:
                    lbl = QUALITY_PRESETS[target_tier]["short"]
                    reason = "Mode Otomatis" if q_pref == "auto" else f"Pilihan langsung ({lbl})"
                    self._seamless_quality_switch(target_tier, reason)
                else:
                    self._update_quality_live_label()
                    self._update_mirror_window_title()

            self._safe_after(0, _apply)

        self._run_bg(_task)

    def _seamless_quality_switch(self, new_tier: str, reason: str = "") -> None:
        if (
            self._closing
            or self._user_stopped
            or self._restarting_mirror
            or self._is_recording
            or not self._active_serial
            or not self.manager.is_scrcpy_running()
            or new_tier == self._active_quality_tier
        ):
            return
        serial = self._active_serial
        hw_id = self._active_hw_id
        self._restarting_mirror = True
        self._mirror_session_id += 1
        self._last_quality_switch_ts = time.monotonic()
        self._adaptive_bad_hits = 0
        self._adaptive_good_hits = 0
        lbl = QUALITY_PRESETS.get(new_tier, QUALITY_PRESETS["balanced"])["short"]
        note = f" ({reason})" if reason else ""
        self._append_log(f"Menyesuaikan kualitas ke {lbl}{note}...")
        stealth = self._active_mirror_mode in ("virtual_screen_off", "virtual_display")

        def _switch() -> None:
            if stealth:
                self.manager._prepare_stealth_brightness(serial, force_dim=True, hw_id=hw_id)
            self.manager.stop_scrcpy(embedded_hwnd=self._embedded_hwnd, keep_stealth_brightness=stealth)
            self._safe_after(
                0,
                lambda: self._finish_seamless_switch(serial, override_quality=new_tier, preserve_session_prefs=True),
            )

        self._run_bg(_switch)

    def _mark_mirror_activity(self) -> None:
        self._last_mirror_activity_ts = time.monotonic()

    def _is_mirror_user_active(self, idle_threshold_ms: int = 15000) -> bool:
        """
        Cek apakah pengguna sedang aktif memakai jendela mirror HP (fokus + ada input mouse/keyboard
        dalam 15 detik terakhir). Saat HP didiamkan, pencatatan kestabilan kualitas dijeda agar
        trafik kosong tidak disangka jaringan membaik.
        """
        now = time.monotonic()
        if (now - self._last_mirror_activity_ts) < (idle_threshold_ms / 1000.0):
            return True
        if self.mini_remote is None or not self.mini_remote.winfo_exists():
            return False
        try:
            if self.mini_remote.state() == "iconic":
                return False
            if _u32_app is None:
                return False
            fg = int(_u32_app.GetForegroundWindow() or 0)
            if not fg:
                return False
            GA_ROOT = 2
            tk_hwnd = int(self.mini_remote.winfo_id())
            mirror_root = int(_u32_app.GetAncestor(tk_hwnd, GA_ROOT) or tk_hwnd)
            emb = int(self._embedded_hwnd or 0)
            is_mirror_fg = (
                fg == mirror_root
                or fg == tk_hwnd
                or (emb != 0 and (fg == emb or bool(_u32_app.IsChild(fg, emb))))
            )
            if is_mirror_fg and _get_windows_idle_ms() < idle_threshold_ms:
                self._last_mirror_activity_ts = now
                return True
        except Exception:
            pass
        return False

    def _poll_adaptive_quality(self) -> None:
        """
        Pantau kestabilan jaringan tiap 6 detik saat mode Kualitas = Otomatis (Adaptif).
        Memakai ICMP ping kernel Windows (0 beban CPU HP): hanya mencatat kestabilan saat HP
        benar-benar sedang aktif digunakan (dijeda saat diam agar tidak salah menilai trafik kosong).
        """
        if self._closing:
            return
        self.after(6000, self._poll_adaptive_quality)
        if (
            self._quality_poll_busy
            or self.cfg.get("quality", "auto") != "auto"
            or not self.manager.is_scrcpy_running()
            or not self.manager.video_ready
            or self._restarting_mirror
            or self._user_stopped
            or self._is_recording
            or not self._active_serial
        ):
            return

        self._quality_poll_busy = True
        serial = self._active_serial
        cur_tier = self._active_quality_tier
        conn_type = self._active_transport_type(serial)
        user_active = self._is_mirror_user_active()

        def _task() -> None:
            try:
                lag_events = self.manager.consume_stream_lag_events()
                # Saat HP didiamkan & tidak ada lag video nyata, jeda pencatatan kualitas
                if conn_type != "USB" and not user_active and lag_events < 3:
                    return

                now = time.monotonic()
                # Setelah jeda diam panjang (>30 detik), reset histori RTT & counter lama agar tidak muncul jitter palsu
                if self._last_active_poll_ts > 0 and (now - self._last_active_poll_ts) > 30.0:
                    self._rtt_history.clear()
                    self._adaptive_bad_hits = 0
                    self._adaptive_good_hits = 0
                self._last_active_poll_ts = now

                if conn_type == "USB":
                    rtt: Optional[int] = 0
                    jitter = 0
                else:
                    ip = self._get_probe_ip_for_serial(serial, allow_adb=True)
                    if not ip:
                        return
                    rtt = ping_host_ms(ip, timeout_ms=750)
                    if rtt is not None:
                        self._icmp_ever_ok = True
                        self._icmp_fail_streak = 0
                        self._rtt_history.append(rtt)
                        if len(self._rtt_history) > 4:
                            self._rtt_history.pop(0)
                    else:
                        self._icmp_fail_streak += 1
                        # Bersihkan cache IP mDNS jika ping gagal 3x beruntun (antisipasi ganti IP DHCP)
                        if self._icmp_fail_streak >= 3 and (serial.startswith("adb-") or "_adb-tls" in serial):
                            self._serial_ip_cache.pop(serial, None)
                    jitter = (max(self._rtt_history) - min(self._rtt_history)) if len(self._rtt_history) >= 2 else 0

                self._last_rtt_ms = rtt
                decision = evaluate_adaptive_quality(
                    cur_tier,
                    conn_type,
                    rtt,
                    jitter_ms=jitter,
                    lag_events=lag_events,
                    icmp_ever_ok=self._icmp_ever_ok,
                )
                if decision == "up" and conn_type != "USB" and not user_active:
                    decision = "hold"

                idx = QUALITY_LADDER.index(cur_tier) if cur_tier in QUALITY_LADDER else 2
                rtt_txt = f"{rtt} ms" if rtt is not None else "timeout"

                if decision == "down":
                    self._adaptive_bad_hits += 1
                    self._adaptive_good_hits = 0
                    severe_lag = lag_events >= 5
                    need_hits = 2 if severe_lag else 3
                    cooldown_sec = 30.0 if severe_lag else 60.0
                    if self._adaptive_bad_hits >= need_hits and idx > 0 and (now - self._last_quality_switch_ts >= cooldown_sec):
                        target = QUALITY_LADDER[idx - 1]
                        reason = f"jaringan melambat, {rtt_txt}" if lag_events < 3 else f"frame drop / {rtt_txt}"
                        self._safe_after(0, lambda t=target, r=reason: self._seamless_quality_switch(t, r))
                        return
                elif decision == "up":
                    self._adaptive_good_hits += 1
                    self._adaptive_bad_hits = 0
                    if conn_type == "USB" and cur_tier != "high":
                        self._safe_after(0, lambda: self._seamless_quality_switch("high", "jalur USB kencang"))
                        return
                    if self._adaptive_good_hits >= 6 and idx < len(QUALITY_LADDER) - 1 and (now - self._last_quality_switch_ts >= 90.0):
                        target = QUALITY_LADDER[idx + 1]
                        reason = f"jaringan stabil & kencang, {rtt_txt}"
                        self._safe_after(0, lambda t=target, r=reason: self._seamless_quality_switch(t, r))
                        return
                else:
                    self._adaptive_bad_hits = 0
                    self._adaptive_good_hits = 0

                self._safe_after(0, lambda: (self._update_quality_live_label(), self._update_mirror_window_title()))
            finally:
                self._quality_poll_busy = False

        self._run_bg(_task)

    def _update_pending_restart_banner(self) -> None:
        if not hasattr(self, "btn_apply_restart"):
            return
        if (
            self.manager.is_scrcpy_running()
            and self._active_session_prefs is not None
            and self._current_session_prefs_tuple() != self._active_session_prefs
        ):
            self.btn_apply_restart.grid(row=5, column=0, padx=14, pady=(0, 4), sticky="sew")
        else:
            self.btn_apply_restart.grid_forget()

    def _on_apply_settings_now(self) -> None:
        if not self.manager.is_scrcpy_running() or not self._active_serial or self._restarting_mirror:
            return
        serial = self._active_serial
        hw_id = self._active_hw_id
        prev_mode = self._active_mirror_mode
        self._save_current_prefs()
        new_mode = self.cfg.get("mode", "virtual_screen_off")
        stealth = (prev_mode in ("virtual_screen_off", "virtual_display")) and (new_mode in ("virtual_screen_off", "virtual_display"))
        self._restarting_mirror = True
        self._mirror_session_id += 1
        self._append_log("Menerapkan pengaturan baru ke sesi HP Virtual...")
        self.btn_apply_restart.grid_forget()

        def _task() -> None:
            if stealth:
                self.manager._prepare_stealth_brightness(serial, force_dim=True, hw_id=hw_id)
            self.manager.stop_scrcpy(embedded_hwnd=self._embedded_hwnd, keep_stealth_brightness=stealth)
            time.sleep(0.25)
            self._safe_after(0, lambda: self._finish_seamless_switch(serial, preserve_session_prefs=False))

        self._run_bg(_task)

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        # Top Header Bar
        header = ctk.CTkFrame(
            self,
            corner_radius=14,
            fg_color=T["bg_surface"],
            border_width=1,
            border_color=T["border"],
        )
        header.grid(row=0, column=0, padx=16, pady=(10, 8), sticky="ew")
        header.grid_columnconfigure(1, weight=1)

        brand_box = ctk.CTkFrame(header, fg_color="transparent")
        brand_box.grid(row=0, column=0, padx=(14, 12), pady=8, sticky="w")

        logo_img = self._load_brand_logo()
        if logo_img is not None:
            ctk.CTkLabel(brand_box, text="", image=logo_img).grid(row=0, column=0, rowspan=2, padx=(0, 12))

        title_row = ctk.CTkFrame(brand_box, fg_color="transparent")
        title_row.grid(row=0, column=1, sticky="sw")

        ctk.CTkLabel(
            title_row,
            text="AirDeck",
            font=self._font(17, "bold"),
            text_color=T["text_primary"],
        ).pack(side="left")

        ver_badge = ctk.CTkFrame(
            title_row,
            corner_radius=6,
            fg_color=T["bg_raised"],
            border_width=1,
            border_color=T["border"],
        )
        ver_badge.pack(side="left", padx=(8, 0), pady=(2, 0))
        ctk.CTkLabel(
            ver_badge,
            text=f"v{APP_VERSION}",
            font=self._font(10, "bold", mono=True),
            text_color=T["text_muted"],
        ).pack(padx=6, pady=1)

        ctk.CTkLabel(
            brand_box,
            text="Kontrol Android lewat USB, Wi-Fi, dan Tailscale",
            font=self._font(11),
            text_color=T["text_muted"],
        ).grid(row=1, column=1, sticky="nw")

        actions_box = ctk.CTkFrame(header, fg_color="transparent")
        actions_box.grid(row=0, column=2, padx=14, pady=8, sticky="e")

        # Hardware Status Pill (Signature Detail)
        self.status_pill = ctk.CTkFrame(
            actions_box,
            corner_radius=8,
            fg_color=T["warning_bg"],
            border_width=1,
            border_color=T["border"],
        )
        self.status_pill.grid(row=0, column=0, padx=(0, 8))

        pill_inner = ctk.CTkFrame(self.status_pill, fg_color="transparent")
        pill_inner.pack(padx=10, pady=3)

        self.status_dot = ctk.CTkLabel(pill_inner, text="", image=get_icon("dot", T["warning"], size=10))
        self.status_dot.pack(side="left", padx=(0, 6))

        self.status_lbl = ctk.CTkLabel(
            pill_inner,
            text="Memeriksa",
            font=self._font(12, "bold"),
            text_color=T["warning"],
        )
        self.status_lbl.pack(side="left")

        self.btn_refresh = ctk.CTkButton(
            actions_box,
            text="Muat Ulang",
            image=get_icon("refresh", T["text_primary"], size=14),
            compound="left",
            width=104,
            height=32,
            corner_radius=8,
            font=self._font(12),
            fg_color=T["bg_raised"],
            hover_color=T["bg_hover"],
            border_width=1,
            border_color=T["border"],
            text_color=T["text_primary"],
            command=self.refresh_devices,
        )
        self.btn_refresh.grid(row=0, column=1, padx=(0, 8))
        _attach_tooltip(self.btn_refresh, "Perbarui daftar HP terhubung (Ctrl+R)")

        btn_tray = ctk.CTkButton(
            actions_box,
            text="Ke Tray",
            image=get_icon("tray", T["text_secondary"], size=14),
            compound="left",
            width=88,
            height=32,
            corner_radius=8,
            font=self._font(12),
            fg_color=T["bg_raised"],
            hover_color=T["bg_hover"],
            border_width=1,
            border_color=T["border"],
            text_color=T["text_secondary"],
            command=self._hide_to_tray,
        )
        btn_tray.grid(row=0, column=2)
        _attach_tooltip(btn_tray, "Sembunyikan jendela utama ke System Tray pojok kanan bawah")

        # Body (2 balanced columns)
        body = ctk.CTkFrame(self, fg_color="transparent")
        body.grid(row=1, column=0, padx=16, pady=(0, 8), sticky="nsew")
        body.grid_columnconfigure(0, weight=5, uniform="cols")
        body.grid_columnconfigure(1, weight=6, uniform="cols")
        body.grid_rowconfigure(0, weight=1)

        self._build_left_panel(body)
        self._build_right_panel(body)

        # Collapsible Bottom Activity Bar + Auto-Start toggle (0 ekstra tinggi!)
        self.log_frame = ctk.CTkFrame(
            self,
            corner_radius=12,
            fg_color=T["bg_surface"],
            border_width=1,
            border_color=T["border"],
        )
        self.log_frame.grid(row=2, column=0, padx=16, pady=(0, 10), sticky="ew")
        self.log_frame.grid_columnconfigure(0, weight=1)

        log_header = ctk.CTkFrame(self.log_frame, fg_color="transparent")
        log_header.grid(row=0, column=0, padx=10, pady=6, sticky="ew")
        log_header.grid_columnconfigure(1, weight=1)

        self.btn_toggle_log = ctk.CTkButton(
            log_header,
            text="Log Aktivitas",
            image=get_icon("terminal", T["text_secondary"], size=13),
            compound="left",
            width=116,
            height=26,
            corner_radius=6,
            font=self._font(11, "bold"),
            fg_color=T["bg_raised"],
            hover_color=T["bg_hover"],
            text_color=T["text_secondary"],
            command=self._toggle_log_panel,
        )
        self.btn_toggle_log.grid(row=0, column=0, sticky="w")
        _attach_tooltip(self.btn_toggle_log, "Buka atau tutup catatan aktivitas AirDeck")

        self.log_preview_lbl = ctk.CTkLabel(
            log_header,
            text="Siap",
            font=self._font(11, mono=True),
            text_color=T["text_muted"],
            anchor="w",
        )
        self.log_preview_lbl.grid(row=0, column=1, padx=12, sticky="ew")

        self.btn_clear_log = ctk.CTkButton(
            log_header,
            text="Bersihkan",
            width=74,
            height=24,
            corner_radius=6,
            font=self._font(11),
            fg_color="transparent",
            hover_color=T["bg_hover"],
            border_width=1,
            border_color=T["border"],
            text_color=T["text_secondary"],
            command=self._clear_log,
        )

        self.autostart_var = tk.BooleanVar(value=win_security.is_windows_autostart_enabled(self._get_autostart_expected_target()))
        chk_autostart = ctk.CTkCheckBox(
            log_header,
            text="Auto-start Windows",
            variable=self.autostart_var,
            command=self._on_toggle_autostart,
            font=self._font(11),
            text_color=T["text_secondary"],
            checkbox_width=16,
            checkbox_height=16,
            corner_radius=4,
            border_width=1,
            border_color=T["border_strong"],
            fg_color=T["accent"],
            hover_color=T["accent_hover"],
        )
        chk_autostart.grid(row=0, column=3, padx=(8, 2), sticky="e")
        _attach_tooltip(chk_autostart, "Otomatis jalankan AirDeck di System Tray saat laptop dinyalakan")

        self.log_box = ctk.CTkTextbox(
            self.log_frame,
            height=78,
            corner_radius=8,
            fg_color=T["bg_input"],
            border_width=1,
            border_color=T["border"],
            text_color=T["text_secondary"],
            font=self._font(11, mono=True),
        )
        self.log_box.configure(state="disabled")

    def _toggle_log_panel(self) -> None:
        self._log_visible = not self._log_visible
        scale = float(self._get_window_scaling() or 1.0)
        log_extra = 92
        if self._log_visible:
            self.btn_toggle_log.configure(
                text="Tutup Log",
                image=get_icon("chevron_down", T["text_primary"], size=13),
                text_color=T["text_primary"],
            )
            self.btn_clear_log.grid(row=0, column=2, padx=(0, 4), sticky="e")
            self.log_box.grid(row=1, column=0, padx=10, pady=(2, 10), sticky="ew")
            if self.state() == "normal":
                cur_w = round(self.winfo_width() / scale)
                cur_h = round(self.winfo_height() / scale)
                max_h = max(650, int(self.winfo_screenheight() / scale) - 64)
                new_h = min(max_h, max(cur_h + log_extra, 700))
                self._log_height_delta = max(0, new_h - cur_h)
                if self._log_height_delta > 0:
                    self.geometry(f"{cur_w}x{new_h}")
            else:
                self._log_height_delta = 0
        else:
            self.btn_toggle_log.configure(
                text="Log Aktivitas",
                image=get_icon("terminal", T["text_secondary"], size=13),
                text_color=T["text_secondary"],
            )
            self.btn_clear_log.grid_forget()
            self.log_box.grid_forget()
            delta = getattr(self, "_log_height_delta", 0)
            self._log_height_delta = 0
            if delta > 0 and self.state() == "normal":
                cur_w = round(self.winfo_width() / scale)
                cur_h = max(624, round(self.winfo_height() / scale) - delta)
                self.geometry(f"{cur_w}x{cur_h}")

    def _build_left_panel(self, parent: ctk.CTkFrame) -> None:
        left = ctk.CTkFrame(
            parent,
            corner_radius=14,
            fg_color=T["bg_surface"],
            border_width=1,
            border_color=T["border"],
        )
        left.grid(row=0, column=0, padx=(0, 6), sticky="nsew")
        left.grid_columnconfigure(0, weight=1)
        left.grid_rowconfigure(4, weight=1)

        top_row = ctk.CTkFrame(left, fg_color="transparent")
        top_row.grid(row=0, column=0, padx=14, pady=(10, 6), sticky="ew")
        top_row.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            top_row,
            text="Perangkat & Koneksi",
            font=self._font(14, "bold"),
            text_color=T["text_primary"],
        ).grid(row=0, column=0, sticky="w")

        quick_dev = ctk.CTkFrame(top_row, fg_color="transparent")
        quick_dev.grid(row=0, column=1, sticky="e")

        btn_mdns = ctk.CTkButton(
            quick_dev,
            text="Pindai",
            image=get_icon("radar", T["text_secondary"], size=13),
            compound="left",
            width=74,
            height=26,
            corner_radius=6,
            font=self._font(11),
            fg_color=T["bg_raised"],
            hover_color=T["bg_hover"],
            border_width=1,
            border_color=T["border"],
            text_color=T["text_secondary"],
            command=self._on_scan_mdns,
        )
        btn_mdns.grid(row=0, column=0, padx=(0, 6))
        _attach_tooltip(btn_mdns, "Pindai otomatis HP Android yang menyalakan Debug Nirkabel di Wi-Fi yang sama")

        btn_disc = ctk.CTkButton(
            quick_dev,
            text="Putus Wi-Fi",
            image=get_icon("unplug", T["text_secondary"], size=13),
            compound="left",
            width=92,
            height=26,
            corner_radius=6,
            font=self._font(11),
            fg_color=T["bg_raised"],
            hover_color=T["bg_hover"],
            border_width=1,
            border_color=T["border"],
            text_color=T["text_secondary"],
            command=self._on_disconnect_wifi,
        )
        btn_disc.grid(row=0, column=1)
        _attach_tooltip(btn_disc, "Putuskan semua sesi ADB Wi-Fi dan Tailscale yang aktif")

        # Device Selector Dropdown
        self.device_var = tk.StringVar(value="Belum ada perangkat terdeteksi")
        self.device_menu = ctk.CTkOptionMenu(
            left,
            variable=self.device_var,
            values=["Belum ada perangkat terdeteksi"],
            height=34,
            corner_radius=8,
            font=self._font(12, "bold"),
            fg_color=T["bg_raised"],
            button_color=T["bg_hover"],
            button_hover_color=T["border_strong"],
            dropdown_fg_color=T["bg_surface"],
            dropdown_hover_color=T["bg_hover"],
            text_color=T["text_primary"],
            dynamic_resizing=False,
            command=lambda _: self._refresh_telemetry(),
        )
        self.device_menu.grid(row=1, column=0, padx=14, pady=(0, 8), sticky="ew")

        # Signature Live Telemetry Deck (3 structured cells)
        tel_deck = ctk.CTkFrame(
            left,
            corner_radius=10,
            fg_color=T["bg_inset"],
            border_width=1,
            border_color=T["border"],
        )
        tel_deck.grid(row=2, column=0, padx=14, pady=(0, 10), sticky="ew")
        tel_deck.grid_columnconfigure(0, weight=2)
        tel_deck.grid_columnconfigure(1, weight=3)
        tel_deck.grid_columnconfigure(2, weight=5)

        self.tel_bat_lbl = ctk.CTkLabel(
            tel_deck,
            text=" —",
            image=get_icon("battery", T["text_muted"], size=14),
            compound="left",
            font=self._font(12, "bold", mono=True),
            text_color=T["text_secondary"],
            anchor="w",
        )
        self.tel_bat_lbl.grid(row=0, column=0, padx=(10, 4), pady=8, sticky="ew")

        self.tel_os_lbl = ctk.CTkLabel(
            tel_deck,
            text=" Android —",
            image=get_icon("smartphone", T["text_muted"], size=14),
            compound="left",
            font=self._font(11),
            text_color=T["text_secondary"],
            anchor="w",
        )
        self.tel_os_lbl.grid(row=0, column=1, padx=4, pady=8, sticky="ew")

        self.tel_conn_lbl = ctk.CTkLabel(
            tel_deck,
            text=" Menunggu HP",
            image=get_icon("wifi", T["text_muted"], size=14),
            compound="left",
            font=self._font(11, "bold"),
            text_color=T["text_muted"],
            anchor="e",
        )
        self.tel_conn_lbl.grid(row=0, column=2, padx=(4, 10), pady=8, sticky="ew")

        # Segmented Connection Tab Bar
        tab_bar = ctk.CTkFrame(
            left,
            corner_radius=8,
            fg_color=T["bg_rail"],
            border_width=1,
            border_color=T["border"],
        )
        tab_bar.grid(row=3, column=0, padx=14, pady=(0, 8), sticky="ew")
        tab_bar.grid_columnconfigure((0, 1, 2, 3, 4), weight=1)

        tab_defs = [
            ("wifi", "Wi-Fi", "Sambungkan HP lewat IP Wi-Fi lokal yang sama"),
            ("pair", "Pair", "Pasangkan HP baru (Android 11+) pakai kode 6 digit tanpa kabel"),
            ("usb", "USB", "Ubah koneksi kabel USB ke Wi-Fi dan atur aktivasi otomatis"),
            ("remote", "Tailscale", "Akses HP dari beda Wi-Fi atau jaringan seluler lewat Tailscale"),
            ("profiles", "Profil", "Daftar profil banyak HP tersimpan"),
        ]
        for col, (key, label, tip) in enumerate(tab_defs):
            btn = ctk.CTkButton(
                tab_bar,
                text=label,
                height=28,
                corner_radius=6,
                font=self._font(11, "bold"),
                fg_color=T["accent"] if key == "wifi" else "transparent",
                hover_color=T["accent_hover"] if key == "wifi" else T["bg_raised"],
                text_color="#FFFFFF" if key == "wifi" else T["text_secondary"],
                command=lambda k=key: self._select_conn_tab(k),
            )
            btn.grid(row=0, column=col, padx=2, pady=3, sticky="ew")
            _attach_tooltip(btn, tip)
            self._conn_tab_buttons[key] = btn

        # Tab Content Surface
        tab_body = ctk.CTkFrame(
            left,
            corner_radius=10,
            fg_color=T["bg_inset"],
            border_width=1,
            border_color=T["border"],
        )
        tab_body.grid(row=4, column=0, padx=14, pady=(0, 12), sticky="nsew")
        tab_body.grid_columnconfigure(0, weight=1)
        tab_body.grid_rowconfigure(0, weight=1)

        # Tab 1: Connect Wi-Fi
        tab_wifi = ctk.CTkFrame(tab_body, fg_color="transparent")
        tab_wifi.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            tab_wifi,
            text="Alamat IP:Port Wi-Fi lokal",
            font=self._font(12, "bold"),
            text_color=T["text_primary"],
            anchor="w",
        ).grid(row=0, column=0, padx=12, pady=(12, 4), sticky="ew")

        self.entry_wifi_addr = ctk.CTkEntry(
            tab_wifi,
            height=34,
            corner_radius=8,
            fg_color=T["bg_input"],
            border_color=T["border_strong"],
            text_color=T["text_primary"],
            font=self._font(12, mono=True),
            placeholder_text="192.168.x.x:5555",
        )
        if self.cfg.get("last_wifi_address"):
            self.entry_wifi_addr.insert(0, self.cfg["last_wifi_address"])
        self.entry_wifi_addr.bind("<Return>", lambda _e: self._on_connect_wifi())
        self.entry_wifi_addr.grid(row=1, column=0, padx=12, pady=(0, 10), sticky="ew")

        ctk.CTkButton(
            tab_wifi,
            text="Sambungkan Wi-Fi",
            image=get_icon("wifi", "#FFFFFF", size=14),
            compound="left",
            height=34,
            corner_radius=8,
            font=self._font(12, "bold"),
            fg_color=T["accent"],
            hover_color=T["accent_hover"],
            text_color="#FFFFFF",
            command=self._on_connect_wifi,
        ).grid(row=2, column=0, padx=12, pady=(0, 10), sticky="ew")

        ctk.CTkLabel(
            tab_wifi,
            text="Lihat IP HP langsung dari aplikasi AirDeck di Android, atau klik Pindai di atas.",
            font=self._font(11),
            text_color=T["text_muted"],
            justify="left",
            wraplength=290,
            anchor="w",
        ).grid(row=3, column=0, padx=12, pady=(0, 10), sticky="ew")
        self._conn_tab_frames["wifi"] = tab_wifi

        # Tab 2: Pairing Baru
        tab_pair = ctk.CTkFrame(tab_body, fg_color="transparent")
        tab_pair.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            tab_pair,
            text="IP:Port Pairing",
            font=self._font(11, "bold"),
            text_color=T["text_secondary"],
            anchor="w",
        ).grid(row=0, column=0, padx=12, pady=(10, 3), sticky="ew")
        self.entry_pair_addr = ctk.CTkEntry(
            tab_pair,
            height=32,
            corner_radius=8,
            fg_color=T["bg_input"],
            border_color=T["border_strong"],
            font=self._font(12, mono=True),
            placeholder_text="192.168.x.x:41234",
        )
        self.entry_pair_addr.grid(row=1, column=0, padx=12, pady=(0, 8), sticky="ew")

        ctk.CTkLabel(
            tab_pair,
            text="Kode Pairing 6 Digit",
            font=self._font(11, "bold"),
            text_color=T["text_secondary"],
            anchor="w",
        ).grid(row=2, column=0, padx=12, pady=(0, 3), sticky="ew")
        self.entry_pair_code = ctk.CTkEntry(
            tab_pair,
            height=32,
            corner_radius=8,
            fg_color=T["bg_input"],
            border_color=T["border_strong"],
            font=self._font(12, mono=True),
            placeholder_text="482910",
        )
        self.entry_pair_code.bind("<Return>", lambda _e: self._on_pair_wifi())
        self.entry_pair_code.grid(row=3, column=0, padx=12, pady=(0, 10), sticky="ew")

        ctk.CTkButton(
            tab_pair,
            text="Pasangkan Perangkat",
            height=34,
            corner_radius=8,
            font=self._font(12, "bold"),
            fg_color=T["accent"],
            hover_color=T["accent_hover"],
            text_color="#FFFFFF",
            command=self._on_pair_wifi,
        ).grid(row=4, column=0, padx=12, pady=(0, 10), sticky="ew")
        self._conn_tab_frames["pair"] = tab_pair

        # Tab 3: USB -> Wi-Fi (+ Auto aktifkan tcpip 5555 saat USB colok pasca-restart)
        tab_usb = ctk.CTkFrame(tab_body, fg_color="transparent")
        tab_usb.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            tab_usb,
            text="Pindah cepat dari kabel USB ke Wi-Fi",
            font=self._font(12, "bold"),
            text_color=T["text_primary"],
            anchor="w",
        ).grid(row=0, column=0, padx=12, pady=(12, 6), sticky="ew")

        ctk.CTkLabel(
            tab_usb,
            text="1. Pastikan HP dan laptop berada di jaringan Wi-Fi yang sama.\n"
                 "2. Colok kabel USB lalu izinkan USB Debugging di layar HP.\n"
                 "3. Klik tombol di bawah, lalu cabut kabel setelah status siap.",
            font=self._font(11),
            text_color=T["text_secondary"],
            justify="left",
            wraplength=290,
            anchor="w",
        ).grid(row=1, column=0, padx=12, pady=(0, 10), sticky="ew")

        ctk.CTkButton(
            tab_usb,
            text="Ubah USB ke Wi-Fi",
            image=get_icon("usb", "#FFFFFF", size=14),
            compound="left",
            height=34,
            corner_radius=8,
            font=self._font(12, "bold"),
            fg_color=T["accent"],
            hover_color=T["accent_hover"],
            text_color="#FFFFFF",
            command=self._on_usb_to_wifi,
        ).grid(row=2, column=0, padx=12, pady=(0, 10), sticky="ew")

        self.auto_usb_wifi_var = tk.BooleanVar(value=bool(self.cfg.get("auto_usb_to_wifi", True)))
        chk_auto_usb = ctk.CTkCheckBox(
            tab_usb,
            text="Otomatis aktifkan Wi-Fi (port 5555) saat USB dicolok",
            variable=self.auto_usb_wifi_var,
            command=self._save_current_prefs,
            font=self._font(11),
            text_color=T["text_secondary"],
            checkbox_width=16,
            checkbox_height=16,
            corner_radius=4,
            border_width=1,
            border_color=T["border_strong"],
            fg_color=T["accent"],
            hover_color=T["accent_hover"],
        )
        chk_auto_usb.grid(row=3, column=0, padx=12, pady=(0, 10), sticky="w")
        _attach_tooltip(chk_auto_usb, "Berguna setelah HP restart: cukup colok USB sebentar agar Wi-Fi & Tailscale aktif otomatis")
        self._conn_tab_frames["usb"] = tab_usb

        # Tab 4: Beda Wi-Fi (Tailscale)
        tab_remote = ctk.CTkFrame(tab_body, fg_color="transparent")
        tab_remote.grid_columnconfigure(0, weight=1)

        ts_top = ctk.CTkFrame(tab_remote, fg_color="transparent")
        ts_top.grid(row=0, column=0, padx=12, pady=(10, 6), sticky="ew")
        ts_top.grid_columnconfigure(0, weight=1)

        self.ts_status_lbl = ctk.CTkLabel(
            ts_top,
            text="Memeriksa Tailscale...",
            font=self._font(11, "bold"),
            text_color=T["text_secondary"],
            anchor="w",
        )
        self.ts_status_lbl.grid(row=0, column=0, sticky="w")

        btn_ts_ref = ctk.CTkButton(
            ts_top,
            text="",
            image=get_icon("refresh", T["text_secondary"], size=13),
            width=28,
            height=26,
            corner_radius=6,
            fg_color=T["bg_raised"],
            hover_color=T["bg_hover"],
            border_width=1,
            border_color=T["border"],
            command=self._refresh_tailscale_status,
        )
        btn_ts_ref.grid(row=0, column=1, sticky="e")
        _attach_tooltip(btn_ts_ref, "Periksa ulang status Tailscale di PC")

        self.entry_ts_addr = ctk.CTkEntry(
            tab_remote,
            height=34,
            corner_radius=8,
            fg_color=T["bg_input"],
            border_color=T["border_strong"],
            font=self._font(12, mono=True),
            placeholder_text="100.x.y.z:5555",
        )
        if self.cfg.get("tailscale_address"):
            self.entry_ts_addr.insert(0, self.cfg["tailscale_address"])
        self.entry_ts_addr.bind("<Return>", lambda _e: self._on_connect_tailscale())
        self.entry_ts_addr.grid(row=1, column=0, padx=12, pady=(0, 10), sticky="ew")

        ts_btns = ctk.CTkFrame(tab_remote, fg_color="transparent")
        ts_btns.grid(row=2, column=0, padx=12, pady=(0, 8), sticky="ew")
        ts_btns.grid_columnconfigure((0, 1), weight=1)

        ctk.CTkButton(
            ts_btns,
            text="Auto-Deteksi",
            image=get_icon("search", T["text_primary"], size=14),
            compound="left",
            height=34,
            corner_radius=8,
            font=self._font(12, "bold"),
            fg_color=T["bg_raised"],
            hover_color=T["bg_hover"],
            border_width=1,
            border_color=T["border_strong"],
            text_color=T["text_primary"],
            command=self._on_auto_detect_tailscale,
        ).grid(row=0, column=0, padx=(0, 4), sticky="ew")

        ctk.CTkButton(
            ts_btns,
            text="Sambungkan",
            image=get_icon("globe", "#FFFFFF", size=14),
            compound="left",
            height=34,
            corner_radius=8,
            font=self._font(12, "bold"),
            fg_color=T["accent"],
            hover_color=T["accent_hover"],
            text_color="#FFFFFF",
            command=self._on_connect_tailscale,
        ).grid(row=0, column=1, padx=(4, 0), sticky="ew")

        ctk.CTkLabel(
            tab_remote,
            text="Auto-Deteksi mencari HP Android online pada akun Tailscale aktif lalu langsung menyambungkannya.",
            font=self._font(11),
            text_color=T["text_muted"],
            justify="left",
            wraplength=290,
            anchor="w",
        ).grid(row=3, column=0, padx=12, pady=(0, 10), sticky="ew")
        self._conn_tab_frames["remote"] = tab_remote

        # Tab 5: Profil Multi-HP Tersimpan (dengan Edit & Hapus)
        tab_profiles = ctk.CTkFrame(tab_body, fg_color="transparent")
        tab_profiles.grid_columnconfigure(0, weight=1)
        tab_profiles.grid_rowconfigure(0, weight=1)

        self.profiles_scroll = ctk.CTkScrollableFrame(tab_profiles, fg_color="transparent", height=120)
        self.profiles_scroll.grid(row=0, column=0, padx=6, pady=(6, 6), sticky="nsew")

        ctk.CTkButton(
            tab_profiles,
            text="Simpan Profil HP Ini",
            image=get_icon("plus", T["text_primary"], size=14),
            compound="left",
            height=32,
            corner_radius=8,
            font=self._font(12, "bold"),
            fg_color=T["bg_raised"],
            hover_color=T["bg_hover"],
            border_width=1,
            border_color=T["border_strong"],
            text_color=T["text_primary"],
            command=lambda: self._open_add_profile_dialog(edit_index=None),
        ).grid(row=1, column=0, padx=10, pady=(0, 10), sticky="ew")
        self._conn_tab_frames["profiles"] = tab_profiles
        self._render_saved_profiles()

        self._select_conn_tab("wifi")
        self.after(300, self._refresh_tailscale_status)

    def _select_conn_tab(self, key: str) -> None:
        for k, frame in self._conn_tab_frames.items():
            if k == key:
                frame.grid(row=0, column=0, sticky="nsew")
            else:
                frame.grid_forget()
        for k, btn in self._conn_tab_buttons.items():
            if k == key:
                btn.configure(fg_color=T["accent"], hover_color=T["accent_hover"], text_color="#FFFFFF")
            else:
                btn.configure(fg_color="transparent", hover_color=T["bg_raised"], text_color=T["text_secondary"])

    def _build_right_panel(self, parent: ctk.CTkFrame) -> None:
        right = ctk.CTkFrame(
            parent,
            corner_radius=14,
            fg_color=T["bg_surface"],
            border_width=1,
            border_color=T["border"],
        )
        right.grid(row=0, column=1, padx=(6, 0), sticky="nsew")
        right.grid_columnconfigure(0, weight=1)
        right.grid_rowconfigure(5, weight=1)

        right_hdr = ctk.CTkFrame(right, fg_color="transparent")
        right_hdr.grid(row=0, column=0, padx=14, pady=(8, 4), sticky="ew")
        right_hdr.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            right_hdr,
            text="Mode Tampilan & Kontrol",
            font=self._font(14, "bold"),
            text_color=T["text_primary"],
        ).grid(row=0, column=0, sticky="w")

        self.quality_live_lbl = ctk.CTkLabel(
            right_hdr,
            text="Mode Adaptif aktif",
            font=self._font(11, mono=True),
            text_color=T["text_muted"],
        )
        self.quality_live_lbl.grid(row=0, column=1, sticky="e")

        # Mode Segmented Track
        mode_bar = ctk.CTkFrame(
            right,
            corner_radius=8,
            fg_color=T["bg_rail"],
            border_width=1,
            border_color=T["border"],
        )
        mode_bar.grid(row=1, column=0, padx=14, pady=(0, 3), sticky="ew")
        mode_bar.grid_columnconfigure((0, 1, 2), weight=1)

        for col, (m_key, m_label) in enumerate(MODE_ITEMS):
            is_sel = m_key == self._current_mode
            btn = ctk.CTkButton(
                mode_bar,
                text=m_label,
                height=28,
                corner_radius=6,
                font=self._font(12, "bold"),
                fg_color=T["accent"] if is_sel else "transparent",
                hover_color=T["accent_hover"] if is_sel else T["bg_raised"],
                text_color="#FFFFFF" if is_sel else T["text_secondary"],
                command=lambda k=m_key: self._select_mode(k),
            )
            btn.grid(row=0, column=col, padx=3, pady=3, sticky="ew")
            _attach_tooltip(btn, MODE_DESCRIPTIONS.get(m_key, m_label))
            self._mode_buttons[m_key] = btn

        self.mode_desc_lbl = ctk.CTkLabel(
            right,
            text=MODE_DESCRIPTIONS.get(self._current_mode, ""),
            font=self._font(11),
            text_color=T["text_muted"],
            anchor="w",
            justify="left",
            wraplength=400,
        )
        self.mode_desc_lbl.grid(row=2, column=0, padx=16, pady=(1, 4), sticky="ew")
        right.bind(
            "<Configure>",
            lambda e: self.mode_desc_lbl.configure(wraplength=max(240, e.width - 40)) if e.widget is right else None,
        )

        # Configuration Surface
        opts = ctk.CTkFrame(
            right,
            fg_color=T["bg_inset"],
            corner_radius=10,
            border_width=1,
            border_color=T["border"],
        )
        opts.grid(row=3, column=0, padx=14, pady=(0, 5), sticky="ew")
        opts.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            opts,
            text="Kualitas Video",
            font=self._font(12),
            text_color=T["text_secondary"],
        ).grid(row=0, column=0, padx=(12, 10), pady=(6, 3), sticky="w")
        init_q = QUALITY_KEY_TO_LABEL.get(self.cfg.get("quality", "auto"), QUALITY_PRESETS["auto"]["label"])
        self.quality_var = tk.StringVar(value=init_q)
        q_menu = ctk.CTkOptionMenu(
            opts,
            variable=self.quality_var,
            values=list(QUALITY_LABEL_TO_KEY.keys()),
            height=26,
            corner_radius=8,
            font=self._font(11),
            fg_color=T["bg_raised"],
            button_color=T["bg_hover"],
            button_hover_color=T["border_strong"],
            dropdown_fg_color=T["bg_surface"],
            dropdown_hover_color=T["bg_hover"],
            text_color=T["text_primary"],
            command=self._on_quality_changed,
        )
        q_menu.grid(row=0, column=1, padx=(0, 12), pady=(6, 3), sticky="ew")
        _attach_tooltip(q_menu, "Bisa diubah langsung saat HP aktif; mode Otomatis menyesuaikan kualitas ke USB/Wi-Fi & menurunkan otomatis bila patah-patah")

        ctk.CTkLabel(
            opts,
            text="Resolusi Virtual",
            font=self._font(12),
            text_color=T["text_secondary"],
        ).grid(row=1, column=0, padx=(12, 10), pady=2, sticky="w")
        init_vd = VDISP_KEY_TO_LABEL.get(
            self.cfg.get("virtual_display_size", "720x1600/300"),
            VIRTUAL_DISPLAY_PRESETS["720x1600/300"],
        )
        self.vdisp_var = tk.StringVar(value=init_vd)
        self.vdisp_menu = ctk.CTkOptionMenu(
            opts,
            variable=self.vdisp_var,
            values=list(VDISP_LABEL_TO_KEY.keys()),
            height=26,
            corner_radius=8,
            font=self._font(11),
            fg_color=T["bg_raised"],
            button_color=T["bg_hover"],
            button_hover_color=T["border_strong"],
            dropdown_fg_color=T["bg_surface"],
            dropdown_hover_color=T["bg_hover"],
            text_color=T["text_primary"],
            command=lambda _: self._save_current_prefs(),
        )
        self.vdisp_menu.grid(row=1, column=1, padx=(0, 12), pady=2, sticky="ew")

        # Checkbox Grid
        checks = ctk.CTkFrame(opts, fg_color="transparent")
        checks.grid(row=2, column=0, columnspan=2, padx=12, pady=(3, 5), sticky="ew")
        checks.grid_columnconfigure((0, 1), weight=1)

        chk_kwargs = dict(
            font=self._font(11),
            text_color=T["text_primary"],
            checkbox_width=16,
            checkbox_height=16,
            corner_radius=4,
            border_width=1,
            border_color=T["border_strong"],
            fg_color=T["accent"],
            hover_color=T["accent_hover"],
        )

        self.audio_var = tk.BooleanVar(value=bool(self.cfg.get("audio_enabled", True)))
        chk_audio = ctk.CTkCheckBox(checks, text="Audio ke PC", variable=self.audio_var, command=self._save_current_prefs, **chk_kwargs)
        chk_audio.grid(row=0, column=0, sticky="w", pady=(0, 2))
        _attach_tooltip(chk_audio, "Teruskan suara dari HP ke speaker atau headset laptop (Android 11+)")

        self.ontop_var = tk.BooleanVar(value=bool(self.cfg.get("always_on_top", False)))
        chk_ontop = ctk.CTkCheckBox(checks, text="Selalu di Atas", variable=self.ontop_var, command=self._save_current_prefs, **chk_kwargs)
        chk_ontop.grid(row=0, column=1, sticky="w", pady=(0, 2))
        _attach_tooltip(chk_ontop, "Jaga jendela HP virtual tetap mengambang di atas aplikasi lain")

        self.poweroff_var = tk.BooleanVar(value=bool(self.cfg.get("power_off_on_close", True)))
        chk_pwroff = ctk.CTkCheckBox(checks, text="Matikan layar saat tutup", variable=self.poweroff_var, command=self._save_current_prefs, **chk_kwargs)
        chk_pwroff.grid(row=1, column=0, sticky="w", pady=(0, 2))
        _attach_tooltip(chk_pwroff, "Kunci dan padamkan layar fisik HP saat mirroring dihentikan atau ditutup")

        self.notif_fwd_var = tk.BooleanVar(value=bool(self.cfg.get("forward_notifications", True)))
        chk_notif = ctk.CTkCheckBox(checks, text="Notifikasi & OTP ke PC", variable=self.notif_fwd_var, command=self._save_current_prefs, **chk_kwargs)
        chk_notif.grid(row=1, column=1, sticky="w", pady=(0, 2))
        _attach_tooltip(chk_notif, "Mode super ringan: cek notifikasi & salin otomatis OTP setelah sesi terverifikasi")

        self.bat_alert_var = tk.BooleanVar(value=bool(self.cfg.get("battery_alerts_enabled", True)))
        chk_bat = ctk.CTkCheckBox(checks, text="Pengingat baterai (90% / 20%)", variable=self.bat_alert_var, command=self._save_current_prefs, **chk_kwargs)
        chk_bat.grid(row=2, column=0, columnspan=2, sticky="w")
        _attach_tooltip(chk_bat, "Berikan notifikasi di laptop saat baterai HP mencapai 90% (penuh) atau turun ke 20%")

        # Quiet Utility Tools Grid
        tools_wrap = ctk.CTkFrame(right, fg_color="transparent")
        tools_wrap.grid(row=4, column=0, padx=14, pady=(0, 4), sticky="ew")
        tools_wrap.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            tools_wrap,
            text="Alat Cepat",
            font=self._font(11, "bold"),
            text_color=T["text_secondary"],
        ).grid(row=0, column=0, pady=(0, 3), sticky="w")

        tool_row1 = ctk.CTkFrame(tools_wrap, fg_color="transparent")
        tool_row1.grid(row=1, column=0, pady=(0, 3), sticky="ew")
        tool_row1.grid_columnconfigure((0, 1, 2), weight=1)

        tool_style = dict(
            height=28,
            corner_radius=8,
            font=self._font(11),
            fg_color=T["bg_raised"],
            hover_color=T["bg_hover"],
            border_width=1,
            border_color=T["border"],
            text_color=T["text_primary"],
            compound="left",
        )

        btn_m_file = ctk.CTkButton(
            tool_row1,
            text="Transfer File",
            image=get_icon("folder", T["text_secondary"], size=15),
            command=self._open_file_transfer_dialog,
            **tool_style,
        )
        btn_m_file.grid(row=0, column=0, padx=(0, 4), sticky="ew")
        _attach_tooltip(btn_m_file, "Ambil atau kirim berkas HP dan PC, mendukung seret-lepas (Ctrl+F)")

        btn_m_apk = ctk.CTkButton(
            tool_row1,
            text="Pasang APK",
            image=get_icon("package", T["text_secondary"], size=15),
            command=self._on_install_apk,
            **tool_style,
        )
        btn_m_apk.grid(row=0, column=1, padx=4, sticky="ew")
        _attach_tooltip(btn_m_apk, "Pasang berkas .apk dari laptop langsung ke HP dalam satu klik")

        btn_m_link = ctk.CTkButton(
            tool_row1,
            text="Buka Link",
            image=get_icon("link", T["text_secondary"], size=15),
            command=self._on_open_url_on_phone,
            **tool_style,
        )
        btn_m_link.grid(row=0, column=2, padx=(4, 0), sticky="ew")
        _attach_tooltip(btn_m_link, "Buka URL langsung di browser HP (Ctrl+L)")

        tool_row2 = ctk.CTkFrame(tools_wrap, fg_color="transparent")
        tool_row2.grid(row=2, column=0, sticky="ew")
        tool_row2.grid_columnconfigure((0, 1, 2), weight=1)

        self.btn_pin_cfg = ctk.CTkButton(
            tool_row2,
            text=self._pin_button_label(),
            image=get_icon("key", self._pin_icon_color(), size=15),
            command=self._open_pin_settings_dialog,
            **tool_style,
        )
        self.btn_pin_cfg.grid(row=0, column=0, padx=(0, 4), sticky="ew")
        _attach_tooltip(self.btn_pin_cfg, "Atur atau hapus PIN terenkripsi DPAPI (verifikasi 1x per sesi)")

        self.btn_notif_hist = ctk.CTkButton(
            tool_row2,
            text="Notif & OTP",
            image=get_icon("bell", T["text_secondary"], size=15),
            command=self._open_notif_history_dialog,
            **tool_style,
        )
        self.btn_notif_hist.grid(row=0, column=1, padx=4, sticky="ew")
        _attach_tooltip(self.btn_notif_hist, "Lihat riwayat notifikasi & kode OTP masuk sesi ini untuk disalin dalam 1 klik")

        btn_dev_opt = ctk.CTkButton(
            tool_row2,
            text="Opsi Pengembang",
            image=get_icon("wrench", T["text_secondary"], size=15),
            command=self._on_open_dev_options,
            **tool_style,
        )
        btn_dev_opt.grid(row=0, column=2, padx=(4, 0), sticky="ew")
        _attach_tooltip(btn_dev_opt, "Buka halaman Opsi Pengembang langsung di layar HP")

        self._sync_vdisp_state()

        # Flexible spacer di row 5 + tombol opsional "Terapkan Pengaturan" saat mirror sedang aktif
        tk.Frame(right, bg=T["bg_surface"], height=0, highlightthickness=0, bd=0).grid(row=5, column=0, sticky="nsew")
        self.btn_apply_restart = ctk.CTkButton(
            right,
            text="Pengaturan berubah — Terapkan sekarang",
            image=get_icon("refresh", T["accent_text"], size=13),
            compound="left",
            height=26,
            corner_radius=7,
            font=self._font(11, "bold"),
            fg_color=T["accent_subtle"],
            hover_color=T["accent"],
            border_width=1,
            border_color=T["accent"],
            text_color=T["text_primary"],
            command=self._on_apply_settings_now,
        )

        # Primary Start/Stop CTA pinned to bottom (weight=0 -> selalu utuh 40px)
        self.btn_start = ctk.CTkButton(
            right,
            text="Mulai HP Virtual",
            image=get_icon("play", T["cta_text"], size=15),
            compound="left",
            height=40,
            corner_radius=10,
            font=self._font(13, "bold"),
            fg_color=T["cta_bg"],
            hover_color=T["cta_hover"],
            text_color=T["cta_text"],
            command=self._on_toggle_mirror,
        )
        self.btn_start.grid(row=6, column=0, padx=14, pady=(2, 10), sticky="ew")
        _attach_tooltip(self.btn_start, "Mulai atau hentikan sesi mirroring layar HP virtual (Ctrl+M)")

    # ------------------------------------------------------------------ Helpers
    def _apply_window_icon(
        self,
        win: tk.Misc,
        ico_path: Optional[object] = None,
        png_path: Optional[object] = None,
        set_default: bool = False,
    ) -> None:
        if ico_path is None:
            ico_p = RESOURCE_DIR / "assets" / "airdeck.ico"
            if not ico_p.exists():
                ico_p = BASE_DIR / "assets" / "airdeck.ico"
        else:
            ico_p = Path(str(ico_path))

        if png_path is None:
            png_p = RESOURCE_DIR / "assets" / "airdeck.png"
            if not png_p.exists():
                png_p = BASE_DIR / "assets" / "airdeck.png"
        else:
            png_p = Path(str(png_path))

        if ico_p.exists():
            try:
                win.iconbitmap(str(ico_p))
            except Exception:
                pass
        if png_p.exists():
            try:
                if set_default:
                    if self._icon_photo is None:
                        self._icon_photo = tk.PhotoImage(file=str(png_p))
                    win.wm_iconphoto(True, self._icon_photo)
                else:
                    photo = tk.PhotoImage(file=str(png_p))
                    self._mirror_icon_photo = photo
                    win.wm_iconphoto(False, photo)
            except Exception:
                pass

        if ico_p.exists() and _u32_app is not None:
            ico_str = str(ico_p)

            def _load_hicon(px_size: int) -> int:
                key = (ico_str, px_size)
                if key in self._hicon_cache:
                    return self._hicon_cache[key]
                h = int(_u32_app.LoadImageW(None, ico_str, 1, px_size, px_size, 0x0010) or 0)
                if h:
                    self._hicon_cache[key] = h
                return h

            def _set_win32_icon() -> None:
                try:
                    if self._closing or not win.winfo_exists():
                        return
                    hwnd = _get_win32_root_hwnd(win)
                    if not hwnd:
                        return
                    WM_SETICON = 0x0080
                    h_big = _load_hicon(64)
                    h_small = _load_hicon(16)
                    if h_big:
                        _u32_app.SendMessageW(hwnd, WM_SETICON, 1, h_big)
                    if h_small:
                        _u32_app.SendMessageW(hwnd, WM_SETICON, 0, h_small)
                except Exception:
                    pass

            _set_win32_icon()
            win.after(80, _set_win32_icon)
            win.after(280, _set_win32_icon)

    def _active_transport_type(self, serial: Optional[str] = None) -> str:
        s = serial or self._active_serial
        if s:
            raw = next((d for d in self.raw_devices if d.serial == s), None)
            if raw:
                return raw.connection_type
            if is_tailscale_serial(s):
                return "Tailscale"
            if ":" in s or s.startswith("adb-"):
                return "Wi-Fi"
            return "USB"
        dev = self._get_selected_device()
        return dev.connection_type if dev else "Wi-Fi"

    def _active_transport_info(self, dev: DeviceInfo) -> Tuple[str, str]:
        active_type = dev.connection_type
        if self.manager.is_scrcpy_running() and self._active_serial:
            active_type = self._active_transport_type(self._active_serial)
        icon_map = {"USB": "usb", "Wi-Fi": "wifi", "Tailscale": "globe"}
        icon_name = icon_map.get(active_type, "wifi")
        transports = dev.available_transports or (active_type,)
        others = [t for t in transports if t != active_type]
        label = f"{active_type} (+{', '.join(others)})" if others else active_type
        return icon_name, label

    def _update_mirror_window_title(self) -> None:
        if self._closing or self.mini_remote is None or not self.mini_remote.winfo_exists():
            return
        name = self._mirror_friendly_name or (self._active_serial or "Android")
        transport = self._active_transport_type(self._active_serial)
        q_short = QUALITY_PRESETS.get(self._active_quality_tier, QUALITY_PRESETS["balanced"])["short"]
        if transport != "USB" and self._last_rtt_ms is not None and self.cfg.get("quality", "auto") == "auto":
            meta = f"{transport} • {q_short} • {self._last_rtt_ms}ms"
        else:
            meta = f"{transport} • {q_short}"
        if self._is_recording and self._record_start_ts > 0:
            elapsed = max(0, int(time.monotonic() - self._record_start_ts))
            mm, ss = divmod(elapsed, 60)
            self.mini_remote.title(f"[REC {mm:02d}:{ss:02d}] {name} ({meta}) — AirDeck")
        else:
            self.mini_remote.title(f"{name} ({meta}) — AirDeck")

    def _tick_recording_timer(self) -> None:
        self._record_timer_id = None
        if self._closing or not self._is_recording:
            return
        self._update_mirror_window_title()
        self._record_timer_id = self.after(1000, self._tick_recording_timer)

    def _stop_recording_timer(self) -> None:
        if self._record_timer_id:
            try:
                self.after_cancel(self._record_timer_id)
            except Exception:
                pass
            self._record_timer_id = None
        self._record_start_ts = 0.0

    def _render_telemetry_values(
        self,
        dev: Optional[DeviceInfo],
        battery_pct: Optional[int] = None,
        charging: bool = False,
        android_ver: str = "Android —",
    ) -> None:
        if self._closing or not self.winfo_exists():
            return
        if not dev or dev.state != "device":
            self.tel_bat_lbl.configure(
                text=" —",
                image=get_icon("battery", T["text_muted"], size=14),
                text_color=T["text_muted"],
            )
            self.tel_os_lbl.configure(
                text=" Android —",
                image=get_icon("smartphone", T["text_muted"], size=14),
                text_color=T["text_muted"],
            )
            self.tel_conn_lbl.configure(
                text=" Tidak terhubung",
                image=get_icon("wifi", T["text_muted"], size=14),
                text_color=T["text_muted"],
            )
            return

        if battery_pct is not None and battery_pct >= 0:
            if charging:
                bat_color = T["success"]
                bat_icon = "zap"
            elif battery_pct <= 20:
                bat_color = T["danger_text"]
                bat_icon = "battery"
            else:
                bat_color = T["text_primary"]
                bat_icon = "battery"
            self.tel_bat_lbl.configure(
                text=f" {battery_pct}%",
                image=get_icon(bat_icon, bat_color, size=14),
                text_color=bat_color,
            )

        self.tel_os_lbl.configure(
            text=f" {android_ver}",
            image=get_icon("smartphone", T["text_secondary"], size=14),
            text_color=T["text_secondary"],
        )

        icon_name, conn_label = self._active_transport_info(dev)
        conn_color = T["accent_text"] if self.manager.is_scrcpy_running() else T["success"]
        self.tel_conn_lbl.configure(
            text=f" {conn_label}",
            image=get_icon(icon_name, conn_color, size=14),
            text_color=conn_color,
        )

    def _refresh_telemetry(self) -> None:
        dev = self._get_selected_device()
        if not dev or dev.state != "device":
            self._render_telemetry_values(None)
            return
        target_hw = dev.hw_id
        target_serial = dev.serial

        def _task() -> None:
            info = self.manager.get_device_telemetry(target_serial, hw_id=target_hw)
            try:
                binfo = self.manager.get_device_brand_info(target_serial, hw_id=target_hw)
                get_brand_icon_paths(binfo["brand_key"])
            except Exception:
                pass

            def _apply() -> None:
                if self._closing or not self.winfo_exists():
                    return
                cur = self._get_selected_device()
                if not cur or cur.hw_id != target_hw:
                    return
                self._render_telemetry_values(
                    cur,
                    battery_pct=info.get("battery_pct", -1),
                    charging=bool(info.get("charging", False)),
                    android_ver=info.get("android", "Android —"),
                )

            self._safe_after(0, _apply)

        self._run_bg(_task)

    def _start_tray_icon(self) -> None:
        png_path = RESOURCE_DIR / "assets" / "airdeck.png"
        if not png_path.exists():
            png_path = BASE_DIR / "assets" / "airdeck.png"
        try:
            img = Image.open(png_path).resize((64, 64)) if png_path.exists() else Image.new("RGBA", (64, 64), (37, 99, 235, 255))
        except Exception:
            img = Image.new("RGBA", (64, 64), (37, 99, 235, 255))

        menu = pystray.Menu(
            pystray.MenuItem("Buka AirDeck", lambda _icon, _item: self._safe_after(0, self._show_from_tray), default=True),
            pystray.MenuItem("Mulai / Hentikan HP Virtual", lambda _icon, _item: self._safe_after(0, self._on_toggle_mirror)),
            pystray.MenuItem("Transfer File HP - PC", lambda _icon, _item: self._safe_after(0, self._open_file_transfer_dialog)),
            pystray.MenuItem("Buka Link di HP", lambda _icon, _item: self._safe_after(0, self._on_open_url_on_phone)),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Keluar", lambda _icon, _item: self._safe_after(0, self._on_close)),
        )
        self._tray_icon = pystray.Icon("AirDeck", img, "AirDeck — Virtual Android", menu)
        threading.Thread(target=self._tray_icon.run, daemon=True).start()

    def _hide_to_tray(self) -> None:
        self.withdraw()
        self._append_log("Aplikasi disembunyikan ke System Tray.")

    def _show_from_tray(self) -> None:
        self.deiconify()
        if self.cfg.get("app_window_zoomed"):
            try:
                self.state("zoomed")
            except Exception:
                pass
        self.lift()
        self.focus_force()

    def _on_window_close_button(self) -> None:
        if self.manager.is_scrcpy_running() or self._restarting_mirror or self._auto_retry_after_id is not None:
            self._hide_to_tray()
        else:
            self._on_close()

    def _log_threadsafe(self, text: str) -> None:
        self._safe_after(0, lambda t=text: self._append_log(t))

    def _append_log(self, text: str) -> None:
        if self._closing or not self.winfo_exists():
            return
        try:
            ts = datetime.datetime.now().strftime("%H:%M:%S")
            self.log_box.configure(state="normal")
            self.log_box.insert("end", f"[{ts}] {text}\n")
            self.log_box.see("end")
            self.log_box.configure(state="disabled")
            if hasattr(self, "log_preview_lbl"):
                short = text.splitlines()[0]
                if len(short) > 66:
                    short = short[:63] + "..."
                self.log_preview_lbl.configure(text=f"[{ts}] {short}")
        except Exception:
            pass

    def _clear_log(self) -> None:
        if self._closing or not self.winfo_exists():
            return
        self.log_box.configure(state="normal")
        self.log_box.delete("1.0", "end")
        self.log_box.configure(state="disabled")
        if hasattr(self, "log_preview_lbl"):
            self.log_preview_lbl.configure(text="Log dibersihkan")

    def _check_environment(self) -> None:
        ok, msg = self.manager.check_tools()
        if ok:
            self._append_log(msg)
        else:
            self._append_log(f"PERINGATAN: {msg}")
            self._set_status_badge("Tool hilang", T["danger_text"], T["danger_text"], T["danger_subtle"])

    def _select_mode(self, mode_key: str) -> None:
        self._current_mode = mode_key
        for k, btn in self._mode_buttons.items():
            if k == mode_key:
                btn.configure(fg_color=T["accent"], hover_color=T["accent_hover"], text_color="#FFFFFF")
            else:
                btn.configure(fg_color="transparent", hover_color=T["bg_raised"], text_color=T["text_secondary"])
        if hasattr(self, "mode_desc_lbl"):
            self.mode_desc_lbl.configure(text=MODE_DESCRIPTIONS.get(mode_key, ""))
        self._sync_vdisp_state()
        self._save_current_prefs()

    def _save_current_prefs(self) -> None:
        self.cfg["mode"] = self._current_mode
        self.cfg["quality"] = QUALITY_LABEL_TO_KEY.get(self.quality_var.get(), "auto")
        self.cfg["virtual_display_size"] = VDISP_LABEL_TO_KEY.get(self.vdisp_var.get(), "720x1600/300")
        self.cfg["audio_enabled"] = bool(self.audio_var.get())
        self.cfg["always_on_top"] = bool(self.ontop_var.get())
        self.cfg["power_off_on_close"] = bool(self.poweroff_var.get())
        self.cfg["forward_notifications"] = bool(self.notif_fwd_var.get())
        if hasattr(self, "bat_alert_var"):
            self.cfg["battery_alerts_enabled"] = bool(self.bat_alert_var.get())
        if hasattr(self, "auto_usb_wifi_var"):
            self.cfg["auto_usb_to_wifi"] = bool(self.auto_usb_wifi_var.get())
        save_config(self.cfg)

        if self.mini_remote is not None and self.mini_remote.winfo_exists():
            try:
                self.mini_remote.attributes("-topmost", self.cfg["always_on_top"])
            except Exception:
                pass
        self._update_pending_restart_banner()

    def _sync_vdisp_state(self) -> None:
        is_vdisp = self._current_mode == "virtual_display"
        self.vdisp_menu.configure(
            state="normal" if is_vdisp else "disabled",
            text_color=T["text_primary"] if is_vdisp else T["text_muted"],
        )

    def _get_selected_device(self) -> Optional[DeviceInfo]:
        label = self.device_var.get()
        dev = self.device_map.get(label)
        if not dev:
            return None
        if (
            self.manager.is_scrcpy_running()
            and self._active_serial
            and self._active_serial != dev.serial
            and self._active_serial in dev.transport_serials
        ):
            active_raw = next((d for d in self.raw_devices if d.serial == self._active_serial and d.state == "device"), None)
            if active_raw:
                return DeviceInfo(
                    serial=active_raw.serial,
                    state=active_raw.state,
                    model=dev.model,
                    connection_type=active_raw.connection_type,
                    hw_id=dev.hw_id,
                    available_transports=dev.available_transports,
                    transport_serials=dev.transport_serials,
                )
        return dev

    def _get_mirror_device(self) -> Optional[DeviceInfo]:
        """Prioritaskan HP yang sedang di-mirror (isolasi multi-HP agar tombol rail tidak salah kirim ke HP lain)."""
        if (self.manager.is_scrcpy_running() or self._restarting_mirror) and self._active_serial:
            active_raw = next((d for d in self.raw_devices if d.serial == self._active_serial and d.state == "device"), None)
            if active_raw:
                grp = next((g for g in self.devices if g.hw_id == (self._active_hw_id or active_raw.hw_id)), None)
                return DeviceInfo(
                    serial=active_raw.serial,
                    state=active_raw.state,
                    model=grp.model if grp else active_raw.model,
                    connection_type=active_raw.connection_type,
                    hw_id=grp.hw_id if grp else active_raw.hw_id,
                    available_transports=grp.available_transports if grp else (active_raw.connection_type,),
                    transport_serials=grp.transport_serials if grp else (active_raw.serial,),
                )
            if self._active_hw_id:
                grp = next((g for g in self.devices if g.hw_id == self._active_hw_id and g.state == "device"), None)
                if grp:
                    return grp
        return self._get_selected_device()

    def _resolve_live_serial(self, hw_id: str, fallback_serial: str) -> str:
        """Cari serial aktif terbaru milik perangkat tertentu (aman saat failover USB <-> Wi-Fi)."""
        if self._active_serial and (not hw_id or self._active_hw_id == hw_id):
            if any(d.serial == self._active_serial and d.state == "device" for d in self.raw_devices):
                return self._active_serial
        if hw_id:
            m = next((d for d in self.raw_devices if d.hw_id == hw_id and d.state == "device"), None)
            if m:
                return m.serial
        return fallback_serial

    def _set_cfg_on_main(self, key: str, value) -> None:
        def _apply() -> None:
            if self._closing:
                return
            self.cfg[key] = value
            save_config(self.cfg)
        self._safe_after(0, _apply)

    def _run_bg(self, fn) -> None:
        threading.Thread(target=fn, daemon=True).start()

    # ------------------------------------------------------------------ Actions & Unified Poller
    def _auto_connect_on_startup(self) -> None:
        last_wifi = self.cfg.get("last_wifi_address", "")
        ts_addr = self.cfg.get("tailscale_address", "")

        def _task() -> None:
            ok, msg = self.manager.auto_connect_on_startup(last_wifi=last_wifi, tailscale_addr=ts_addr)
            self._log_threadsafe(msg)
            if ok:
                self._safe_after(0, self.refresh_devices)

        self._run_bg(_task)

    def refresh_devices(self) -> None:
        def _task() -> None:
            raw = self.manager.list_devices()
            grouped = self.manager.group_devices(raw)
            self._safe_after(0, lambda: self._update_device_list(raw, grouped))

        self._run_bg(_task)

    def _poll_device_changes(self) -> None:
        """
        Poller terpadu (tiap 3 detik, hanya membaca daemon ADB lokal di PC — 0 beban CPU HP):
        1) Deteksi colok/cabut USB dan perubahan jalur Wi-Fi/Tailscale.
        2) Evaluasi otomatis pindah ke jalur lebih stabil (mis. Wi-Fi -> USB) saat mirroring aktif.
        """
        if self._closing:
            return
        self.after(3000, self._poll_device_changes)
        if self._device_poll_busy:
            return
        self._device_poll_busy = True

        check_upgrade = (
            self.manager.is_scrcpy_running()
            and self.manager.video_ready
            and not self._restarting_mirror
            and not self._user_stopped
            and not self._is_recording
            and bool(self._active_serial)
            and (time.monotonic() - self._last_switch_ts >= 10.0)
        )
        active_serial = self._active_serial

        def _task() -> None:
            try:
                raw = self.manager.list_devices()
                sig = tuple((d.serial, d.state) for d in raw)
                grouped: Optional[List[DeviceInfo]] = None

                # Bersihkan cooldown & cache serial yang sudah terputus/kedaluwarsa
                online_serials = {d.serial for d in raw if d.state == "device"}
                now_prune = time.monotonic()
                for s_old in list(self._failed_serial_until.keys()):
                    if self._failed_serial_until[s_old] <= now_prune or s_old not in online_serials:
                        self._failed_serial_until.pop(s_old, None)
                for s_ip in list(self._serial_ip_cache.keys()):
                    if s_ip not in online_serials:
                        self._serial_ip_cache.pop(s_ip, None)

                if sig != self._last_device_sig:
                    grouped = self.manager.group_devices(raw)
                    self._safe_after(0, lambda r=raw, g=grouped: self._update_device_list(r, g))

                if check_upgrade and active_serial:
                    if grouped is None:
                        grouped = self.manager.group_devices(raw)
                    ready = [d for d in raw if d.state == "device"]
                    cur = next((d for d in ready if d.serial == active_serial), None)
                    if not cur or not ready:
                        self._upgrade_candidate_serial = None
                        self._upgrade_candidate_hits = 0
                        return
                    now_inner = time.monotonic()
                    eligible = [
                        d for d in ready
                        if d.hw_id == cur.hw_id
                        and d.serial != cur.serial
                        and d.priority < cur.priority
                        and self._failed_serial_until.get(d.serial, 0.0) <= now_inner
                    ]
                    if not eligible:
                        self._upgrade_candidate_serial = None
                        self._upgrade_candidate_hits = 0
                        return
                    best = eligible[0]
                    if self._upgrade_candidate_serial == best.serial:
                        self._upgrade_candidate_hits += 1
                    else:
                        self._upgrade_candidate_serial = best.serial
                        self._upgrade_candidate_hits = 1
                    if self._upgrade_candidate_hits >= 2:
                        self._upgrade_candidate_serial = None
                        self._upgrade_candidate_hits = 0
                        self._safe_after(0, lambda b=best, devs=raw, grp=grouped: self._seamless_switch_to(b, devs, grp))
            finally:
                self._device_poll_busy = False

        self._run_bg(_task)

    def _set_wifi_entry_if_unfocused(self, addr: str) -> None:
        if self._closing or not self.winfo_exists() or not hasattr(self, "entry_wifi_addr"):
            return
        try:
            foc = self.focus_get()
            if foc is not None and (foc is self.entry_wifi_addr or str(foc).startswith(str(self.entry_wifi_addr))):
                return
            self.entry_wifi_addr.delete(0, "end")
            self.entry_wifi_addr.insert(0, addr)
        except Exception:
            pass

    def _maybe_auto_enable_usb_wifi(self, grouped: List[DeviceInfo], raw: List[DeviceInfo]) -> None:
        """Aktifkan port 5555 & bersihkan soket offline otomatis saat HP dicolok USB (hanya saat tidak mirroring USB)."""
        if not self.cfg.get("auto_usb_to_wifi", True):
            return
        if self.manager.is_scrcpy_running() or self._restarting_mirror:
            return
        online_usb_serials = {d.serial for d in raw if d.connection_type == "USB" and d.state == "device"}
        self._auto_wifi_attempted_usb &= online_usb_serials

        for g in grouped:
            if g.state != "device" or g.connection_type != "USB":
                continue
            if "Wi-Fi" in g.available_transports:
                continue
            usb_serial = g.serial
            if usb_serial in self._auto_wifi_attempted_usb:
                continue
            self._auto_wifi_attempted_usb.add(usb_serial)

            def _task(ser: str = usb_serial) -> None:
                self.manager.cleanup_offline_devices()
                ip = self.manager.get_device_wifi_ip(ser)
                if not ip or is_tailscale_serial(ip):
                    return
                addr = f"{ip}:5555"
                port = self.manager.get_adb_tcp_port(ser)
                if port == "5555":
                    ok, _ = self.manager.connect_wifi(addr, timeout=3, quiet=True)
                    if ok:
                        self._set_cfg_on_main("last_wifi_address", addr)
                        self._log_threadsafe(f"Auto Wi-Fi: tersambung otomatis ke {addr}.")
                        self._safe_after(0, self.refresh_devices)
                        return
                if self.manager.is_scrcpy_running() or self._restarting_mirror:
                    return
                ok, _, addr2 = self.manager.switch_usb_to_wifi(
                    ser,
                    known_ip=ip,
                    abort_check=lambda: self.manager.is_scrcpy_running() or self._restarting_mirror,
                )
                if ok and addr2:
                    self._set_cfg_on_main("last_wifi_address", addr2)
                    self._log_threadsafe(f"Auto Wi-Fi: port 5555 aktif otomatis ({addr2}). Kabel USB boleh dicabut.")
                    self._safe_after(0, lambda a=addr2: (self._set_wifi_entry_if_unfocused(a), self.refresh_devices()))

            self._run_bg(_task)

    def _update_device_list(
        self,
        raw_devices: List[DeviceInfo],
        grouped_devices: Optional[List[DeviceInfo]] = None,
    ) -> None:
        if self._closing or not self.winfo_exists():
            return
        self.raw_devices = raw_devices
        self._last_device_sig = tuple((d.serial, d.state) for d in raw_devices)
        devices = grouped_devices if grouped_devices is not None else self.manager.group_devices(raw_devices)
        prev_dev = self._get_selected_device()
        prev_hw = prev_dev.hw_id if prev_dev else ""

        self.devices = devices
        self.device_map = {d.display_label: d for d in devices}

        if not devices:
            self.device_menu.configure(values=["Belum ada perangkat terdeteksi"])
            self.device_var.set("Belum ada perangkat terdeteksi")
            self._set_status_badge("Tidak terhubung", T["text_muted"], T["text_secondary"], T["bg_raised"])
            self._refresh_telemetry()
            return

        labels = [d.display_label for d in devices]
        self.device_menu.configure(values=labels)
        matched = next((d for d in devices if prev_hw and d.hw_id == prev_hw), None)
        if matched is not None:
            self.device_var.set(matched.display_label)
        elif self.device_var.get() not in labels:
            self.device_var.set(labels[0])

        ready_count = sum(1 for d in devices if d.state == "device")
        if ready_count > 0:
            if not self.manager.is_scrcpy_running():
                self._set_status_badge(f"{ready_count} HP siap", T["success"], T["success"], T["success_bg"])
        else:
            self._set_status_badge("Cek izin di HP", T["warning"], T["warning"], T["warning_bg"])
        self._refresh_telemetry()
        self._update_quality_live_label()
        self._update_mirror_window_title()

        sel_now = self._get_selected_device()
        live_wifi = next(
            (
                d.serial
                for d in raw_devices
                if d.state == "device"
                and d.connection_type == "Wi-Fi"
                and ":" in d.serial
                and not d.serial.startswith("adb-")
                and "_adb-tls" not in d.serial
                and (not sel_now or not sel_now.hw_id or d.hw_id == sel_now.hw_id)
            ),
            None,
        )
        if live_wifi:
            if live_wifi != self.cfg.get("last_wifi_address"):
                self.cfg["last_wifi_address"] = live_wifi
                save_config(self.cfg)
                self._set_wifi_entry_if_unfocused(live_wifi)
            elif not self.entry_wifi_addr.get().strip():
                self._set_wifi_entry_if_unfocused(live_wifi)

        self._maybe_auto_enable_usb_wifi(devices, raw_devices)

    def _on_scan_mdns(self) -> None:
        self._append_log("Memindai perangkat Wireless Debugging di Wi-Fi (mDNS)...")

        def _task() -> None:
            services = self.manager.scan_mdns()
            connect_addrs: List[str] = []
            for svc in services:
                if svc.kind_label == "Connect":
                    connect_addrs.append(svc.address)

            def _done() -> None:
                if self._closing or not self.winfo_exists():
                    return
                if not services:
                    self._append_log("Tidak ada layanan Wireless Debugging ditemukan di jaringan Wi-Fi saat ini.")
                    return
                first_connect_set = False
                for svc in services:
                    self._append_log(f"Ditemukan [{svc.kind_label}]: {svc.address} ({svc.name})")
                    if svc.kind_label == "Connect" and not first_connect_set:
                        first_connect_set = True
                        self._set_wifi_entry_if_unfocused(svc.address)
                    elif svc.kind_label == "Pairing":
                        self.entry_pair_addr.delete(0, "end")
                        self.entry_pair_addr.insert(0, svc.address)

            self._safe_after(0, _done)

            if connect_addrs:
                self.manager.cleanup_offline_devices()
                for addr in connect_addrs:
                    ok, msg = self.manager.connect_wifi(addr, timeout=4)
                    self._log_threadsafe(msg)
                    if ok:
                        self._set_cfg_on_main("last_wifi_address", addr)
                        self._safe_after(0, lambda a=addr: (self._set_wifi_entry_if_unfocused(a), self.refresh_devices()))
                        break

        self._run_bg(_task)

    def _on_connect_wifi(self) -> None:
        addr = _normalize_addr(self.entry_wifi_addr.get())
        if not addr:
            self._append_log("Masukkan alamat IP:Port terlebih dahulu.")
            return
        self.entry_wifi_addr.delete(0, "end")
        self.entry_wifi_addr.insert(0, addr)

        def _task() -> None:
            ok, msg = self.manager.connect_wifi(addr)
            self._log_threadsafe(msg)
            if ok:
                self._set_cfg_on_main("last_wifi_address", addr)
                self._safe_after(0, self.refresh_devices)

        self._run_bg(_task)

    def _on_pair_wifi(self) -> None:
        addr = self.entry_pair_addr.get().strip()
        code = self.entry_pair_code.get().strip()

        def _task() -> None:
            ok, msg = self.manager.pair_wifi(addr, code)
            self._log_threadsafe(msg)
            if ok:
                self._log_threadsafe("Pairing berhasil. Klik Pindai atau masukkan IP:Port utama di tab Wi-Fi.")
                self._safe_after(0, self.refresh_devices)

        self._run_bg(_task)

    def _on_disconnect_wifi(self) -> None:
        # Jika sesi mirror atau failover aktif berjalan lewat jalur nirkabel (Wi-Fi / Tailscale), hentikan dulu agar tidak auto-reconnect
        active_conn = self._active_transport_type(self._active_serial) if self._active_serial else ""
        if (
            self.manager.is_scrcpy_running()
            or self._restarting_mirror
            or self._auto_retry_after_id is not None
        ) and active_conn in ("Wi-Fi", "Tailscale", ""):
            self._stop_mirror_cleanly()

        def _task() -> None:
            _, msg = self.manager.disconnect_wifi()
            self._log_threadsafe(msg)
            self._safe_after(0, self.refresh_devices)

        self._run_bg(_task)

    def _on_usb_to_wifi(self) -> None:
        usb_devices = [d for d in self.raw_devices if d.connection_type == "USB" and d.state == "device"]
        if not usb_devices:
            self._append_log("Colokkan HP lewat kabel USB dan pastikan USB Debugging aktif terlebih dahulu.")
            return

        target = usb_devices[0]

        def _task() -> None:
            ok, msg, addr = self.manager.switch_usb_to_wifi(target.serial)
            self._log_threadsafe(msg)
            if addr:
                self._set_cfg_on_main("last_wifi_address", addr)
                self._safe_after(0, lambda a=addr: self._set_wifi_entry_if_unfocused(a))
            if ok:
                self._safe_after(0, self.refresh_devices)

        self._run_bg(_task)

    def _cancel_auto_retry(self) -> None:
        if self._auto_retry_after_id is not None:
            try:
                self.after_cancel(self._auto_retry_after_id)
            except Exception:
                pass
            self._auto_retry_after_id = None

    def _poll_idle_reconnect(self) -> None:
        if self._closing:
            return
        # Saat sedang tidak terhubung, cek lebih cepat (8 detik) agar langsung pulih begitu Wi-Fi/Tailscale HP aktif lagi
        has_online = any(d.state == "device" for d in self.devices)
        self.after(18000 if has_online else 8000, self._poll_idle_reconnect)
        if self.manager.is_scrcpy_running() or self._idle_reconnect_busy or has_online:
            return
        self._idle_reconnect_busy = True
        last_wifi = self.cfg.get("last_wifi_address", "")
        ts_addr = self.cfg.get("tailscale_address", "")

        def _task() -> None:
            try:
                ok, msg = self.manager.auto_connect_on_startup(last_wifi=last_wifi, tailscale_addr=ts_addr)
                if ok:
                    self._log_threadsafe(msg)
                    self._safe_after(0, self.refresh_devices)
            finally:
                self._idle_reconnect_busy = False

        self._run_bg(_task)

    def _stop_mirror_cleanly(self) -> None:
        """Hentikan sesi mirroring/failover/restart dengan bersih tanpa kilasan layar menyala di HP."""
        self._user_stopped = True
        self._restarting_mirror = False
        self._mirror_session_id += 1
        stop_sid = self._mirror_session_id
        self._auto_retry_count = 0
        self._cancel_auto_retry()
        stopped_serial = self._active_serial
        stopped_hw = self._active_hw_id
        was_rec = self._is_recording
        rec_file = self._current_record_path
        power_off = bool(self.poweroff_var.get()) if hasattr(self, "poweroff_var") else bool(self.cfg.get("power_off_on_close", True))
        self._is_recording = False
        self._stop_recording_timer()
        self._current_record_path = None
        self._active_session_prefs = None
        self._pending_quality_pref = None
        # Lepas embedded_hwnd ke Desktop sebelum mini_remote.destroy() agar WM_CLOSE menutup rekaman MP4 dengan utuh
        embedded = self._detach_embedded_scrcpy()
        self._close_mini_remote()
        self._set_mirror_button(False)
        self._update_pending_restart_banner()
        if not (was_rec and rec_file):
            self._append_log("Mirroring dihentikan.")

        def _stop_bg() -> None:
            with self._stop_op_lock:
                # Kirim KEYCODE_SLEEP SEBELUM stop_scrcpy bila power_off aktif agar panel fisik tidak sempat menyala terang
                if stopped_serial and power_off:
                    self.manager.sleep_screen(stopped_serial, timeout=3)
                self.manager.stop_scrcpy(embedded_hwnd=embedded, keep_stealth_brightness=False)
                # Hanya pulihkan kecerahan bila belum ada sesi mirror baru yang dimulai pengguna
                if stop_sid == self._mirror_session_id:
                    self.manager._restore_saved_brightness(serial=stopped_serial or "", hw_id=stopped_hw, force=True)
            if was_rec and rec_file:
                try:
                    if os.path.isfile(rec_file) and os.path.getsize(rec_file) > 0:
                        self._log_threadsafe(f"Rekaman disimpan: recordings\\{os.path.basename(rec_file)}")
                    else:
                        self._log_threadsafe("Mirroring dihentikan (rekaman dibatalkan sebelum berkas terbentuk).")
                except OSError:
                    self._log_threadsafe("Mirroring dihentikan.")

        self._run_bg(_stop_bg)

    def _on_toggle_mirror(self) -> None:
        if self.manager.is_scrcpy_running() or self._restarting_mirror or self._auto_retry_after_id is not None:
            self._stop_mirror_cleanly()
            return

        dev = self._get_selected_device()
        if not dev:
            self._append_log("Belum ada perangkat yang dipilih. Sambungkan HP lewat USB, Wi-Fi, atau Tailscale terlebih dahulu.")
            return
        if dev.state != "device":
            self._append_log(f"Perangkat berstatus '{dev.state}'. Cek izin USB atau Wireless Debugging di layar HP.")
            return

        self._save_current_prefs()
        self._user_stopped = False
        self._auto_retry_count = 0
        self._is_recording = False
        self._stop_recording_timer()
        self._current_record_path = None
        self._pending_quality_pref = None
        self._launch_mirror_session(dev.serial, preserve_session_prefs=False, bring_to_front=True)

    def _launch_mirror_session(
        self,
        serial: str,
        record_path: Optional[str] = None,
        override_quality: Optional[str] = None,
        preserve_session_prefs: bool = False,
        bring_to_front: bool = False,
    ) -> None:
        self._restarting_mirror = True
        self._mirror_session_id += 1
        sid = self._mirror_session_id
        self._active_serial = serial
        matched_raw = next((d for d in self.raw_devices if d.serial == serial), None)
        if matched_raw and matched_raw.hw_id:
            self._active_hw_id = matched_raw.hw_id
        else:
            sel = self._get_selected_device()
            if sel and sel.hw_id:
                self._active_hw_id = sel.hw_id
        self._active_scrcpy_title = f"AirDeck - {serial}"
        self._embedded_hwnd = 0
        self._upgrade_candidate_serial = None
        self._upgrade_candidate_hits = 0
        self._rtt_history.clear()
        self._adaptive_bad_hits = 0
        self._adaptive_good_hits = 0
        self._icmp_ever_ok = False
        self._icmp_fail_streak = 0
        self._last_active_poll_ts = 0.0

        # Kunci preferensi sesi aktif (mode, ukuran VD, audio) agar restart internal tidak diam-diam menerapkan mode belum diterapkan
        if preserve_session_prefs and self._active_session_prefs is not None:
            sess_mode, sess_vdisp, sess_audio = self._active_session_prefs
        else:
            sess_mode, sess_vdisp, sess_audio = self._current_session_prefs_tuple()
            self._active_session_prefs = (sess_mode, sess_vdisp, sess_audio)
        self._active_mirror_mode = sess_mode

        q_pref = self._pending_quality_pref or self.cfg.get("quality", "auto")
        self._pending_quality_pref = None
        hw_id = self._active_hw_id
        always_on_top = bool(self.cfg.get("always_on_top", False))
        power_off_on_close = bool(self.cfg.get("power_off_on_close", True))

        self._open_mirror_window(serial, bring_to_front=bring_to_front)

        # Jalankan probe ping & persiapan stealth brightness di thread latar agar UI tidak membeku (tunggu bila proses stop lama masih berjalan)
        def _prep_bg() -> None:
            with self._stop_op_lock:
                if self._closing or self._user_stopped or sid != self._mirror_session_id:
                    return
                if override_quality and override_quality in QUALITY_LADDER:
                    resolved_q = override_quality
                    rtt = self._last_rtt_ms
                else:
                    resolved_q, rtt = self._resolve_target_quality(serial, q_pref)
                if sess_mode in ("virtual_screen_off", "virtual_display"):
                    self.manager._prepare_stealth_brightness(serial, force_dim=False, hw_id=hw_id)

            def _spawn_on_main() -> None:
                if self._closing or self._user_stopped or sid != self._mirror_session_id:
                    self._restarting_mirror = False
                    if self._user_stopped and not self._closing:
                        self._set_mirror_button(False)
                        self._close_mini_remote()
                    return
                self._restarting_mirror = False
                if rtt is not None:
                    self._last_rtt_ms = rtt
                    self._icmp_ever_ok = True
                self._active_quality_tier = resolved_q
                self._last_quality_switch_ts = time.monotonic()

                ok, msg = self.manager.start_scrcpy(
                    serial=serial,
                    mode=sess_mode,
                    quality=resolved_q,
                    virtual_display_size=sess_vdisp,
                    audio_enabled=sess_audio,
                    always_on_top=always_on_top,
                    power_off_on_close=power_off_on_close,
                    borderless=True,
                    record_path=record_path,
                    on_exit=lambda code, s=sid: self._safe_after(0, lambda: self._on_mirror_stopped(code, s)),
                    on_texture_size=lambda tw, th, s=sid: self._safe_after(0, lambda: self._on_mirror_texture_size(tw, th, s)),
                    skip_stealth_prep=True,
                )
                self._append_log(msg)
                if ok:
                    self._set_mirror_button(True)
                    self._update_record_button()
                    self._update_pending_restart_banner()
                    self._update_quality_live_label()
                    self._update_mirror_window_title()
                    if record_path:
                        self._record_start_ts = time.monotonic()
                        self._tick_recording_timer()
                    self._attach_scrcpy_window(wait_attempt=0, find_attempt=0, session_id=sid)
                    self._prewarm_backup_transports(serial)
                    # Jika pengguna mengubah dropdown kualitas selama restart berlangsung, terapkan sekarang
                    if self._pending_quality_pref is not None and not self._is_recording:
                        self._safe_after(250, self._on_quality_changed)
                else:
                    if not self.manager.is_scrcpy_running():
                        self._is_recording = False
                        self._stop_recording_timer()
                        self._current_record_path = None
                        self._active_session_prefs = None
                        self._set_mirror_button(False)
                        self._update_pending_restart_banner()
                        self._update_quality_live_label()
                        self._close_mini_remote()

            self._safe_after(0, _spawn_on_main)

        self._run_bg(_prep_bg)

    def _prewarm_backup_transports(self, active_serial: str) -> None:
        """Siapkan jalur cadangan HP yang sedang aktif secara senyap & bersihkan soket offline agar failover instan."""
        last_wifi = _normalize_addr(self.cfg.get("last_wifi_address", ""))
        ts_addr = _normalize_addr(self.cfg.get("tailscale_address", ""))
        profiles = list(self.cfg.get("saved_devices") or [])
        multi_phone = len(self.devices) > 1 or len(profiles) > 1

        def _task() -> None:
            self.manager.cleanup_offline_devices()
            devs = self.manager.list_devices()
            online_serials = {d.serial for d in devs if d.state == "device"}
            live_ip = self.manager.get_device_wifi_ip(active_serial)
            wifi_cand = f"{live_ip}:5555" if (live_ip and not is_tailscale_serial(live_ip)) else ("" if multi_phone else last_wifi)

            ts_cand = ""
            if multi_phone:
                for p in profiles:
                    pw = _normalize_addr(p.get("wifi", ""))
                    pt = _normalize_addr(p.get("tailscale", ""))
                    if pt and ((wifi_cand and pw == wifi_cand) or active_serial in (pw, pt)):
                        ts_cand = pt
                        break
            else:
                ts_cand = ts_addr

            reconnected = False
            if wifi_cand and wifi_cand != active_serial and wifi_cand not in online_serials:
                ok_w, _ = self.manager.connect_wifi(wifi_cand, timeout=3, quiet=True)
                if ok_w:
                    reconnected = True
            if ts_cand and ts_cand != active_serial and ts_cand not in online_serials:
                ok_t, _ = self.manager.connect_wifi(ts_cand, timeout=3, quiet=True)
                if ok_t:
                    reconnected = True
            if reconnected:
                self._safe_after(0, self.refresh_devices)

        self._run_bg(_task)

    def _seamless_switch_to(
        self,
        target: DeviceInfo,
        all_devs: List[DeviceInfo],
        grouped: Optional[List[DeviceInfo]] = None,
    ) -> None:
        if (
            self._closing
            or self._user_stopped
            or self._restarting_mirror
            or self._is_recording
            or self._active_serial == target.serial
        ):
            return
        self._restarting_mirror = True
        self._mirror_session_id += 1
        self._last_switch_ts = time.monotonic()
        self._update_device_list(all_devs, grouped)
        self._append_log(f"Pindah otomatis ke jalur lebih stabil: {target.connection_type} ({target.serial})...")
        stealth = self._active_mirror_mode in ("virtual_screen_off", "virtual_display")
        hw_id = target.hw_id or self._active_hw_id

        def _switch() -> None:
            if stealth:
                self.manager._prepare_stealth_brightness(target.serial, force_dim=True, hw_id=hw_id)
            self.manager.stop_scrcpy(embedded_hwnd=self._embedded_hwnd, keep_stealth_brightness=stealth)
            self._safe_after(
                0,
                lambda: self._finish_seamless_switch(target.serial, preserve_session_prefs=True),
            )

        self._run_bg(_switch)

    def _finish_seamless_switch(
        self,
        serial: str,
        override_quality: Optional[str] = None,
        record_path: Optional[str] = None,
        preserve_session_prefs: bool = True,
    ) -> None:
        if self._closing:
            return
        if self._user_stopped:
            self._restarting_mirror = False
            self._set_mirror_button(False)
            self._close_mini_remote()
            return
        self._launch_mirror_session(
            serial,
            record_path=record_path,
            override_quality=override_quality,
            preserve_session_prefs=preserve_session_prefs,
            bring_to_front=False,
        )

    def _on_mirror_stopped(self, exit_code: int = 0, session_id: Optional[int] = None) -> None:
        if self._closing:
            return
        if session_id is not None and session_id != self._mirror_session_id:
            return
        if self._restarting_mirror:
            return
        if self._user_stopped:
            self._cancel_auto_retry()
            self._set_mirror_button(False)
            self._update_pending_restart_banner()
            self._close_mini_remote()
            return

        if self._is_recording:
            rec_file = self._current_record_path
            self._is_recording = False
            self._stop_recording_timer()
            self._current_record_path = None
            self._update_record_button()
            if rec_file:
                self._append_log(f"Rekaman dihentikan karena jalur terputus: recordings\\{os.path.basename(rec_file)}")

        if self._active_serial:
            self._failed_serial_until[self._active_serial] = time.monotonic() + 60.0

        max_retries = 4
        if self._auto_retry_count < max_retries:
            self._auto_retry_count += 1
            delays = (0, 1500, 3000, 4500)
            delay_ms = delays[min(self._auto_retry_count - 1, len(delays) - 1)]
            self._set_status_badge(
                f"Pindah jalur {self._auto_retry_count}/{max_retries}",
                T["warning"],
                T["warning"],
                T["warning_bg"],
            )
            self._append_log(
                f"Jalur sebelumnya terputus (kode {exit_code}). Pindah otomatis ke jalur cadangan ({self._auto_retry_count}/{max_retries})..."
            )
            self._cancel_auto_retry()
            self._auto_retry_after_id = self.after(delay_ms, self._attempt_auto_failover)
            return

        self._auto_retry_count = 0
        self._active_session_prefs = None
        self._set_mirror_button(False)
        self._update_pending_restart_banner()
        self._close_mini_remote()
        self._append_log("Gagal menyambung ulang setelah 4 percobaan. Pastikan Wi-Fi atau Tailscale HP aktif lalu coba lagi.")
        self.refresh_devices()

    def _attempt_auto_failover(self) -> None:
        self._auto_retry_after_id = None
        if self._closing or self._user_stopped or self.manager.is_scrcpy_running():
            if self._user_stopped and not self._closing:
                self._set_mirror_button(False)
                self._close_mini_remote()
            return
        last_wifi = _normalize_addr(self.cfg.get("last_wifi_address", ""))
        ts_addr = _normalize_addr(self.cfg.get("tailscale_address", ""))
        profiles = list(self.cfg.get("saved_devices") or [])
        failed_serial = self._active_serial
        target_hw = self._active_hw_id
        multi_phone = len(self.devices) > 1 or len(profiles) > 1

        def _task() -> None:
            all_devs = self.manager.list_devices()
            grouped = self.manager.group_devices(all_devs)
            now_t = time.monotonic()
            ready_all = [d for d in all_devs if d.state == "device"]
            same_hw = [d for d in ready_all if (not target_hw or d.hw_id == target_hw)]
            # Prioritaskan jalur alternatif yang tidak sedang cooldown
            preferred = [
                d for d in same_hw
                if d.serial != failed_serial and self._failed_serial_until.get(d.serial, 0.0) <= now_t
            ]
            if preferred:
                ready = preferred
            elif [d for d in same_hw if d.serial != failed_serial]:
                ready = [d for d in same_hw if d.serial != failed_serial]
            else:
                # Tidak ada jalur alternatif milik HP ini: bersihkan soket offline & sambungkan ulang alamat milik HP ini
                self.manager.cleanup_offline_devices()
                cand_addrs: List[str] = []
                if multi_phone and target_hw:
                    for p in profiles:
                        pw = _normalize_addr(p.get("wifi", ""))
                        pt = _normalize_addr(p.get("tailscale", ""))
                        if failed_serial in (pw, pt) or not profiles:
                            for a in (pw, pt):
                                if a and a not in cand_addrs:
                                    cand_addrs.append(a)
                if not cand_addrs and not multi_phone:
                    for a in (last_wifi, ts_addr):
                        if a and a not in cand_addrs:
                            cand_addrs.append(a)

                for addr in cand_addrs:
                    ok_c, msg_c = self.manager.connect_wifi(addr, timeout=4, quiet=True)
                    if ok_c:
                        self._log_threadsafe(f"Failover: tersambung ulang ke {addr}.")
                if not cand_addrs and not multi_phone:
                    ok, msg = self.manager.auto_connect_on_startup(last_wifi=last_wifi, tailscale_addr=ts_addr)
                    if ok:
                        self._log_threadsafe(msg)

                all_devs = self.manager.list_devices()
                grouped = self.manager.group_devices(all_devs)
                ready_post = [d for d in all_devs if d.state == "device"]
                # Isolasi ketat multi-HP: JANGAN pernah pindah ke HP lain saat target_hw diketahui
                if target_hw:
                    ready = [d for d in ready_post if d.hw_id == target_hw]
                else:
                    ready = ready_post

            def _apply() -> None:
                if self._closing or self._user_stopped or self.manager.is_scrcpy_running():
                    if self._user_stopped and not self._closing:
                        self._set_mirror_button(False)
                        self._close_mini_remote()
                    return
                self._update_device_list(all_devs, grouped)
                if ready:
                    best = ready[0]
                    self._last_switch_ts = time.monotonic()
                    self._append_log(f"Pindah otomatis ke {best.connection_type} ({best.serial})...")
                    self._launch_mirror_session(best.serial, preserve_session_prefs=True, bring_to_front=False)
                else:
                    self._on_mirror_stopped(exit_code=1, session_id=self._mirror_session_id)

            self._safe_after(0, _apply)

        self._run_bg(_task)

    def _set_mirror_button(self, running: bool) -> None:
        if self._closing or not self.winfo_exists():
            return
        if running:
            self._set_status_badge("Mirroring aktif", T["accent_text"], T["accent_text"], T["accent_subtle"])
            self.btn_start.configure(
                text="Hentikan HP Virtual",
                image=get_icon("stop", "#FFFFFF", size=14),
                fg_color=T["danger"],
                hover_color=T["danger_hover"],
                text_color="#FFFFFF",
            )
        else:
            ready_count = sum(1 for d in self.devices if d.state == "device")
            if ready_count > 0:
                self._set_status_badge(f"{ready_count} HP siap", T["success"], T["success"], T["success_bg"])
            else:
                self._set_status_badge("Tidak terhubung", T["text_muted"], T["text_secondary"], T["bg_raised"])
            self.btn_start.configure(
                text="Mulai HP Virtual",
                image=get_icon("play", T["cta_text"], size=15),
                fg_color=T["cta_bg"],
                hover_color=T["cta_hover"],
                text_color=T["cta_text"],
            )
        self._refresh_telemetry()
        self._update_quality_live_label()

    def _is_screen_on_disabled(self) -> bool:
        active_mode = self._active_mirror_mode if (self.manager.is_scrcpy_running() or self._restarting_mirror) else self.cfg.get("mode", "virtual_screen_off")
        return active_mode == "virtual_screen_off"

    def _on_sleep_screen(self) -> None:
        dev = self._get_mirror_device()
        if not dev or dev.state != "device":
            self._append_log("Pilih perangkat yang siap terlebih dahulu.")
            return
        self._run_bg(lambda: self._log_threadsafe(self.manager.sleep_screen(dev.serial)[1]))

    def _is_mirror_hwnd_focused(self) -> bool:
        if not self._embedded_hwnd or self.mini_remote is None or not self.mini_remote.winfo_exists():
            return False
        if _u32_app is None:
            return True
        try:
            fg = int(_u32_app.GetForegroundWindow() or 0)
            if not fg:
                return False
            tk_hwnd = int(self.mini_remote.winfo_id())
            mirror_root = int(_u32_app.GetAncestor(tk_hwnd, 2) or tk_hwnd)
            emb = int(self._embedded_hwnd)
            return fg == mirror_root or fg == tk_hwnd or fg == emb or bool(_u32_app.IsChild(fg, emb))
        except Exception:
            return False

    def _send_scrcpy_hotkey(self, with_shift: bool) -> None:
        if with_shift and self._is_screen_on_disabled():
            return
        if not self._embedded_hwnd or not self.manager.is_scrcpy_running():
            return
        self._focus_embedded_scrcpy()
        user32 = ctypes.windll.user32
        VK_MENU = 0x12
        VK_SHIFT = 0x10
        VK_LSHIFT = 0xA0
        VK_RSHIFT = 0xA1
        VK_O = 0x4F
        KEYEVENTF_KEYUP = 0x0002

        def _fire() -> None:
            if self._closing or not self._is_mirror_hwnd_focused():
                return
            if not with_shift:
                # Pastikan tombol Shift tidak sedang tertahan agar Alt+O tidak berubah menjadi Alt+Shift+O (nyalakan layar)
                if _u32_app is not None and (
                    (_u32_app.GetAsyncKeyState(VK_SHIFT) & 0x8000)
                    or (_u32_app.GetAsyncKeyState(VK_LSHIFT) & 0x8000)
                    or (_u32_app.GetAsyncKeyState(VK_RSHIFT) & 0x8000)
                ):
                    user32.keybd_event(VK_SHIFT, 0, KEYEVENTF_KEYUP, 0)
                    user32.keybd_event(VK_LSHIFT, 0, KEYEVENTF_KEYUP, 0)
                    user32.keybd_event(VK_RSHIFT, 0, KEYEVENTF_KEYUP, 0)
            user32.keybd_event(VK_MENU, 0, 0, 0)
            if with_shift:
                user32.keybd_event(VK_SHIFT, 0, 0, 0)
            user32.keybd_event(VK_O, 0, 0, 0)
            user32.keybd_event(VK_O, 0, KEYEVENTF_KEYUP, 0)
            if with_shift:
                user32.keybd_event(VK_SHIFT, 0, KEYEVENTF_KEYUP, 0)
            user32.keybd_event(VK_MENU, 0, KEYEVENTF_KEYUP, 0)

        self._safe_after(40, _fire)

    def _on_physical_screen_off(self) -> None:
        if self.manager.is_scrcpy_running() and self._embedded_hwnd:
            self._send_scrcpy_hotkey(with_shift=False)
            self._append_log("Layar fisik HP dimatikan (mirror tetap aktif).")
        else:
            self._on_sleep_screen()

    def _on_physical_screen_on(self) -> None:
        if self._is_screen_on_disabled():
            self._append_log("Mode Layar Mati: fitur nyalakan layar fisik HP dinonaktifkan.")
            return
        dev = self._get_mirror_device()
        if dev and dev.state == "device":
            self._run_bg(lambda: self.manager.wake_screen(dev.serial))
        if self.manager.is_scrcpy_running() and self._embedded_hwnd:
            self._send_scrcpy_hotkey(with_shift=True)
            self._append_log("Layar fisik HP dinyalakan.")
        else:
            self._append_log("Layar HP dibangunkan.")

    def _on_open_dev_options(self) -> None:
        dev = self._get_mirror_device()
        if not dev or dev.state != "device":
            self._append_log("Pilih perangkat yang siap terlebih dahulu.")
            return
        allow_wake = not self._is_screen_on_disabled()
        self._run_bg(lambda: self._log_threadsafe(self.manager.open_developer_options(dev.serial, wake=allow_wake)[1]))

    def _send_key(self, keycode: str, label: str) -> None:
        dev = self._get_mirror_device()
        if not dev or dev.state != "device":
            self._append_log("Pilih perangkat yang siap terlebih dahulu.")
            return
        self._run_bg(lambda: self._log_threadsafe(self.manager.send_keyevent(dev.serial, keycode, label)[1]))

    def _statusbar(self, action: str) -> None:
        dev = self._get_mirror_device()
        if not dev or dev.state != "device":
            self._append_log("Pilih perangkat yang siap terlebih dahulu.")
            return
        self._run_bg(lambda: self._log_threadsafe(self.manager.statusbar_action(dev.serial, action)[1]))

    def _on_screenshot(self) -> None:
        dev = self._get_mirror_device()
        if not dev or dev.state != "device":
            self._append_log("Pilih perangkat yang siap terlebih dahulu.")
            return
        self._run_bg(lambda: self._log_threadsafe(self.manager.take_screenshot(dev.serial)[1]))

    def _on_toggle_rotation(self) -> None:
        dev = self._get_mirror_device()
        if not dev or dev.state != "device":
            self._append_log("Pilih perangkat yang siap terlebih dahulu.")
            return
        self._run_bg(lambda: self._log_threadsafe(self.manager.toggle_rotation(dev.serial)[1]))

    def _on_toggle_mute(self) -> None:
        dev = self._get_mirror_device()
        if not dev or dev.state != "device":
            self._append_log("Pilih perangkat yang siap terlebih dahulu.")
            return
        self._run_bg(lambda: self._log_threadsafe(self.manager.toggle_mute(dev.serial)[1]))

    def _on_install_apk(self) -> None:
        dev = self._get_mirror_device() or self._get_selected_device()
        if not dev or dev.state != "device":
            self._append_log("Sambungkan HP terlebih dahulu sebelum memasang APK.")
            return
        target_hw = dev.hw_id or dev.serial
        fallback_serial = dev.serial
        apk_path = filedialog.askopenfilename(
            parent=self,
            title="Pilih berkas APK untuk dipasang ke HP",
            filetypes=[("Android Package (*.apk)", "*.apk")],
        )
        if not apk_path:
            return
        live_ser = self._resolve_live_serial(target_hw, fallback_serial)
        self._run_bg(lambda: self._log_threadsafe(self.manager.install_apk(live_ser, apk_path)[1]))

    def _handle_mirror_dropped_files(self, paths: List[str]) -> None:
        """Tangani drag-and-drop berkas maupun folder utuh dari Explorer ke jendela Mirror secara berurutan."""
        self._mark_mirror_activity()
        dev = self._get_mirror_device()
        if not dev or dev.state != "device":
            self._append_log("Sambungkan HP terlebih dahulu sebelum menyeret berkas.")
            return
        items = [p for p in paths if os.path.isfile(p) or os.path.isdir(p)]
        if not items:
            return
        target_hw = dev.hw_id or dev.serial
        fallback_serial = dev.serial
        self._append_log(f"Menerima {len(items)} item yang diseret ke jendela Mirror...")

        with self._drop_lock:
            for fp in items:
                self._drop_queue.append((target_hw, fallback_serial, fp))
            if self._drop_worker_busy:
                return
            self._drop_worker_busy = True

        def _worker() -> None:
            try:
                while not self._closing:
                    with self._drop_lock:
                        if not self._drop_queue:
                            self._drop_worker_busy = False
                            return
                        hw_k, fb_ser, fp = self._drop_queue.popleft()
                    live_ser = self._resolve_live_serial(hw_k, fb_ser)
                    if os.path.isfile(fp) and fp.lower().endswith(".apk"):
                        _, msg = self.manager.install_apk(live_ser, fp)
                    else:
                        _, msg = self.manager.push_file_to_phone(live_ser, fp, "/sdcard/Download")
                    self._log_threadsafe(msg)
            finally:
                with self._drop_lock:
                    if not self._drop_queue:
                        self._drop_worker_busy = False

        self._run_bg(_worker)

    def _update_record_button(self) -> None:
        if self._btn_record is None or not self._btn_record.winfo_exists():
            return
        if self._is_recording:
            self._btn_record.configure(
                image=get_icon("stop", "#FFFFFF", size=14),
                fg_color=T["danger"],
                hover_color=T["danger_hover"],
                border_color=T["danger"],
            )
        else:
            self._btn_record.configure(
                image=get_icon("record", T["danger_text"], size=15),
                fg_color=T["bg_raised"],
                hover_color=T["bg_hover"],
                border_color=T["border"],
            )

    def _on_toggle_record(self) -> None:
        if self._restarting_mirror or not self.manager.is_scrcpy_running() or self._auto_retry_after_id is not None:
            if not self.manager.is_scrcpy_running():
                self._append_log("Tunggu hingga layar HP Virtual aktif sebelum merekam.")
            return
        dev = self._get_mirror_device()
        if not dev or dev.state != "device":
            self._append_log("Pilih perangkat yang siap terlebih dahulu.")
            return
        serial = dev.serial
        hw_id = dev.hw_id or self._active_hw_id
        stealth = self._active_mirror_mode in ("virtual_screen_off", "virtual_display")

        if self._is_recording:
            rec_file = self._current_record_path
            self._is_recording = False
            self._stop_recording_timer()
            self._current_record_path = None
            self._restarting_mirror = True
            self._mirror_session_id += 1
            self._update_record_button()
            self._update_mirror_window_title()
            self._append_log("Menyelesaikan dan menyimpan rekaman video...")
            emb = self._detach_embedded_scrcpy()

            def _stop_and_resume() -> None:
                if stealth:
                    self.manager._prepare_stealth_brightness(serial, force_dim=True, hw_id=hw_id)
                self.manager.stop_scrcpy(embedded_hwnd=emb, keep_stealth_brightness=stealth)
                time.sleep(0.35)
                if rec_file and os.path.isfile(rec_file) and os.path.getsize(rec_file) > 0:
                    self._log_threadsafe(f"Rekaman selesai: recordings\\{os.path.basename(rec_file)}")
                self._safe_after(
                    0,
                    lambda: self._finish_seamless_switch(serial, record_path=None, preserve_session_prefs=True),
                )

            self._run_bg(_stop_and_resume)
        else:
            rec_path = str(self.manager.make_recording_path())
            self._is_recording = True
            self._current_record_path = rec_path
            self._restarting_mirror = True
            self._mirror_session_id += 1
            self._update_record_button()
            self._append_log(f"Memulai rekam layar ke recordings\\{os.path.basename(rec_path)}...")
            emb = self._detach_embedded_scrcpy()

            def _restart_with_rec() -> None:
                if stealth:
                    self.manager._prepare_stealth_brightness(serial, force_dim=True, hw_id=hw_id)
                self.manager.stop_scrcpy(embedded_hwnd=emb, keep_stealth_brightness=stealth)
                time.sleep(0.35)
                self._safe_after(
                    0,
                    lambda: self._finish_seamless_switch(serial, record_path=rec_path, preserve_session_prefs=True),
                )

            self._run_bg(_restart_with_rec)

    def _render_saved_profiles(self) -> None:
        if not hasattr(self, "profiles_scroll"):
            return
        for child in self.profiles_scroll.winfo_children():
            child.destroy()
        profiles = self.cfg.get("saved_devices") or []
        if not profiles:
            ctk.CTkLabel(
                self.profiles_scroll,
                text="Belum ada profil HP tersimpan",
                font=self._font(11),
                text_color=T["text_muted"],
            ).pack(pady=16)
            return

        for idx, prof in enumerate(profiles):
            row = ctk.CTkFrame(
                self.profiles_scroll,
                fg_color=T["bg_raised"],
                corner_radius=8,
                border_width=1,
                border_color=T["border"],
            )
            row.pack(fill="x", pady=3, padx=2)
            row.grid_columnconfigure(0, weight=1)

            name = prof.get("name", f"HP #{idx + 1}")
            wifi = prof.get("wifi", "")
            ts = prof.get("tailscale", "")

            info_col = ctk.CTkFrame(row, fg_color="transparent")
            info_col.grid(row=0, column=0, padx=(10, 4), pady=6, sticky="ew")

            ctk.CTkLabel(
                info_col,
                text=name,
                font=self._font(12, "bold"),
                text_color=T["text_primary"],
                anchor="w",
            ).pack(anchor="w")

            addr_hint = wifi or ts
            if addr_hint:
                ctk.CTkLabel(
                    info_col,
                    text=addr_hint,
                    font=self._font(10, mono=True),
                    text_color=T["text_muted"],
                    anchor="w",
                ).pack(anchor="w")

            btns = ctk.CTkFrame(row, fg_color="transparent")
            btns.grid(row=0, column=1, padx=6, pady=6, sticky="e")

            if wifi:
                ctk.CTkButton(
                    btns,
                    text="Wi-Fi",
                    width=44,
                    height=26,
                    corner_radius=6,
                    font=self._font(10, "bold"),
                    fg_color=T["accent"],
                    hover_color=T["accent_hover"],
                    text_color="#FFFFFF",
                    command=lambda a=wifi, n=name: self._connect_profile_addr(a, n, "Wi-Fi"),
                ).pack(side="left", padx=2)
            if ts:
                ctk.CTkButton(
                    btns,
                    text="TS",
                    width=34,
                    height=26,
                    corner_radius=6,
                    font=self._font(10, "bold"),
                    fg_color=T["bg_surface"],
                    hover_color=T["bg_hover"],
                    border_width=1,
                    border_color=T["border_strong"],
                    text_color=T["text_primary"],
                    command=lambda a=ts, n=name: self._connect_profile_addr(a, n, "Tailscale"),
                ).pack(side="left", padx=2)

            b_edit = ctk.CTkButton(
                btns,
                text="",
                image=get_icon("edit", T["text_secondary"], size=12),
                width=26,
                height=26,
                corner_radius=6,
                fg_color="transparent",
                hover_color=T["bg_hover"],
                command=lambda i=idx: self._open_add_profile_dialog(edit_index=i),
            )
            b_edit.pack(side="left", padx=(2, 0))
            _attach_tooltip(b_edit, "Ubah nama atau IP profil ini")

            b_del = ctk.CTkButton(
                btns,
                text="",
                image=get_icon("x", T["text_muted"], size=12),
                width=26,
                height=26,
                corner_radius=6,
                fg_color="transparent",
                hover_color=T["danger_subtle"],
                command=lambda i=idx: self._delete_profile(i),
            )
            b_del.pack(side="left", padx=(1, 0))
            _attach_tooltip(b_del, "Hapus profil ini")

    def _connect_profile_addr(self, addr: str, name: str, kind: str) -> None:
        norm = _normalize_addr(addr)
        self._append_log(f"Menyambungkan ke profil '{name}' ({kind}: {norm})...")

        def _task() -> None:
            ok, msg = self.manager.connect_wifi(norm)
            self._log_threadsafe(msg)
            if ok:
                self._safe_after(0, self.refresh_devices)

        self._run_bg(_task)

    def _delete_profile(self, index: int) -> None:
        profiles = list(self.cfg.get("saved_devices") or [])
        if 0 <= index < len(profiles):
            removed = profiles.pop(index)
            self.cfg["saved_devices"] = profiles
            save_config(self.cfg)
            self._render_saved_profiles()
            self._append_log(f"Profil '{removed.get('name', 'HP')}' dihapus.")

    def _style_dialog(self, dlg: ctk.CTkToplevel, title: str, geometry: str, resizable: bool = False) -> None:
        dlg.title(title)
        dlg.geometry(geometry)
        dlg.resizable(resizable, resizable)
        dlg.configure(fg_color=T["bg_deep"])
        dlg.attributes("-topmost", True)
        dlg.bind("<Escape>", lambda _e: dlg.destroy())

    def _create_app_dialog(
        self,
        title: str,
        size_wh: str,
        *,
        resizable: bool = False,
        modal: bool = False,
    ) -> ctk.CTkToplevel:
        """
        Buat dialog CTkToplevel yang selalu berinduk ke `self` (tidak pernah ikut terbunuh saat
        `mini_remote.destroy()`), serta aman dari bug Tk Windows di mana `transient()` pada induk
        `iconic`/`withdrawn` membuat dialog tak terlihat sambil mengunci UI lewat `grab_set()`.
        """
        dlg = ctk.CTkToplevel(self)
        m_wh = re.match(r"^(\d+)x(\d+)$", size_wh.strip())
        geo = size_wh
        anchor_win: Optional[tk.Misc] = None
        if self.mini_remote is not None and self.mini_remote.winfo_exists():
            try:
                if self.mini_remote.state() in ("normal", "zoomed"):
                    anchor_win = self.mini_remote
            except Exception:
                pass
        if anchor_win is None:
            try:
                if self.state() in ("normal", "zoomed"):
                    anchor_win = self
            except Exception:
                pass

        if m_wh:
            dw, dh = int(m_wh.group(1)), int(m_wh.group(2))
            scale = float(self._get_window_scaling() or 1.0)
            try:
                if anchor_win is not None:
                    ax = anchor_win.winfo_rootx()
                    ay = anchor_win.winfo_rooty()
                    aw = round(anchor_win.winfo_width() / scale)
                    ah = round(anchor_win.winfo_height() / scale)
                    px = max(20, ax + round((aw - dw) * scale / 2))
                    py = max(20, ay + round((ah - dh) * scale / 2))
                else:
                    sw = self.winfo_screenwidth()
                    sh = self.winfo_screenheight()
                    px = max(20, round((sw - dw * scale) / 2))
                    py = max(20, round((sh - dh * scale) / 2))
                geo = f"{dw}x{dh}+{px}+{py}"
            except Exception:
                geo = size_wh

        self._style_dialog(dlg, title, geo, resizable=resizable)
        try:
            if self.state() in ("normal", "zoomed"):
                dlg.transient(self)
        except Exception:
            pass
        try:
            dlg.deiconify()
            dlg.lift()
            dlg.focus_force()
            dlg.update_idletasks()
            if modal and dlg.state() == "normal":
                dlg.grab_set()
        except Exception:
            pass
        return dlg

    def _open_add_profile_dialog(self, edit_index: Optional[int] = None) -> None:
        profiles = list(self.cfg.get("saved_devices") or [])
        editing = edit_index is not None and 0 <= edit_index < len(profiles)

        dlg = self._create_app_dialog("Edit Profil HP" if editing else "Simpan Profil HP", "348x296", modal=True)

        card = ctk.CTkFrame(dlg, fg_color=T["bg_surface"], corner_radius=12, border_width=1, border_color=T["border"])
        card.pack(fill="both", expand=True, padx=14, pady=14)

        if editing:
            prof = profiles[edit_index]  # type: ignore[index]
            default_name = prof.get("name", "HP")
            default_wifi = prof.get("wifi", "")
            default_ts = prof.get("tailscale", "")
        else:
            dev = self._get_selected_device()
            default_name = dev.model if dev else "HP Baru"
            default_wifi = self.entry_wifi_addr.get().strip()
            default_ts = self.entry_ts_addr.get().strip()

        ctk.CTkLabel(card, text="Nama HP", font=self._font(11, "bold"), text_color=T["text_secondary"], anchor="w").pack(fill="x", padx=14, pady=(12, 3))
        e_name = ctk.CTkEntry(card, height=32, corner_radius=8, fg_color=T["bg_input"], border_color=T["border_strong"], font=self._font(12))
        e_name.insert(0, default_name)
        e_name.pack(fill="x", padx=14, pady=(0, 8))

        ctk.CTkLabel(card, text="IP Wi-Fi Lokal (opsional)", font=self._font(11, "bold"), text_color=T["text_secondary"], anchor="w").pack(fill="x", padx=14, pady=(0, 3))
        e_wifi = ctk.CTkEntry(card, height=32, corner_radius=8, fg_color=T["bg_input"], border_color=T["border_strong"], font=self._font(12, mono=True), placeholder_text="192.168.x.x:5555")
        if default_wifi:
            e_wifi.insert(0, default_wifi)
        e_wifi.pack(fill="x", padx=14, pady=(0, 8))

        ctk.CTkLabel(card, text="IP Tailscale (opsional)", font=self._font(11, "bold"), text_color=T["text_secondary"], anchor="w").pack(fill="x", padx=14, pady=(0, 3))
        e_ts = ctk.CTkEntry(card, height=32, corner_radius=8, fg_color=T["bg_input"], border_color=T["border_strong"], font=self._font(12, mono=True), placeholder_text="100.x.y.z:5555")
        if default_ts:
            e_ts.insert(0, default_ts)
        e_ts.pack(fill="x", padx=14, pady=(0, 6))

        err_lbl = ctk.CTkLabel(card, text="", font=self._font(11), text_color=T["danger_text"], anchor="w")
        err_lbl.pack(fill="x", padx=14, pady=(0, 6))

        def _save(_e=None) -> None:
            nm = e_name.get().strip() or "HP Baru"
            wf = _normalize_addr(e_wifi.get()) if e_wifi.get().strip() else ""
            ts = _normalize_addr(e_ts.get()) if e_ts.get().strip() else ""
            if not wf and not ts:
                err_lbl.configure(text="Isi minimal satu alamat IP Wi-Fi atau Tailscale.")
                return
            cur_list = list(self.cfg.get("saved_devices") or [])
            entry = {"name": nm, "wifi": wf, "tailscale": ts}
            if editing and edit_index is not None and 0 <= edit_index < len(cur_list):
                cur_list[edit_index] = entry
                log_msg = f"Profil '{nm}' diperbarui."
            else:
                cur_list.append(entry)
                log_msg = f"Profil '{nm}' tersimpan."
            self.cfg["saved_devices"] = cur_list
            save_config(self.cfg)
            self._render_saved_profiles()
            self._append_log(log_msg)
            dlg.destroy()

        e_ts.bind("<Return>", _save)
        ctk.CTkButton(
            card,
            text="Simpan Perubahan" if editing else "Simpan Profil",
            height=34,
            corner_radius=8,
            font=self._font(12, "bold"),
            fg_color=T["accent"],
            hover_color=T["accent_hover"],
            text_color="#FFFFFF",
            command=_save,
        ).pack(fill="x", padx=14, pady=(0, 12))

    def _on_paste_clipboard_to_phone(self) -> None:
        if not self._embedded_hwnd or not self.manager.is_scrcpy_running():
            self._append_log("Mulai HP Virtual terlebih dahulu untuk menempel clipboard ke HP.")
            return
        self._focus_embedded_scrcpy()
        user32 = ctypes.windll.user32
        VK_CONTROL = 0x11
        VK_V = 0x56
        KEYEVENTF_KEYUP = 0x0002

        def _fire() -> None:
            if self._closing or not self._is_mirror_hwnd_focused():
                return
            user32.keybd_event(VK_CONTROL, 0, 0, 0)
            user32.keybd_event(VK_V, 0, 0, 0)
            user32.keybd_event(VK_V, 0, KEYEVENTF_KEYUP, 0)
            user32.keybd_event(VK_CONTROL, 0, KEYEVENTF_KEYUP, 0)

        self._safe_after(40, _fire)
        self._append_log("Clipboard PC ditempel ke HP.")

    def _on_open_url_on_phone(self) -> None:
        dev = self._get_mirror_device()
        if not dev or dev.state != "device":
            self._append_log("Sambungkan HP terlebih dahulu sebelum mengirim tautan.")
            return
        target_hw = dev.hw_id
        fallback_serial = dev.serial

        clip_url = ""
        try:
            clip = self.clipboard_get().strip()
            if clip.startswith(("http://", "https://")) and "\n" not in clip:
                clip_url = clip
        except Exception:
            pass

        dlg = self._create_app_dialog("Buka Tautan di HP", "400x180", modal=True)

        card = ctk.CTkFrame(dlg, fg_color=T["bg_surface"], corner_radius=12, border_width=1, border_color=T["border"])
        card.pack(fill="both", expand=True, padx=14, pady=14)

        hint = "URL dari clipboard terdeteksi (tekan Enter untuk langsung buka)" if clip_url else "Masukkan URL yang ingin dibuka di browser HP"
        ctk.CTkLabel(card, text=hint, font=self._font(11), text_color=T["text_secondary"], anchor="w").pack(fill="x", padx=14, pady=(14, 6))

        entry = ctk.CTkEntry(
            card,
            height=34,
            corner_radius=8,
            fg_color=T["bg_input"],
            border_color=T["border_strong"],
            font=self._font(12, mono=True),
            placeholder_text="https://contoh.com",
        )
        if clip_url:
            entry.insert(0, clip_url)
            entry.select_range(0, "end")
        entry.pack(fill="x", padx=14, pady=(0, 12))
        entry.focus_set()

        def _go(_e=None) -> None:
            url = entry.get().strip()
            if not url:
                return
            dlg.destroy()
            live_ser = self._resolve_live_serial(target_hw, fallback_serial)
            self._run_bg(lambda: self._log_threadsafe(self.manager.open_url_on_phone(live_ser, url)[1]))

        entry.bind("<Return>", _go)
        ctk.CTkButton(
            card,
            text="Buka di Browser HP",
            image=get_icon("globe", "#FFFFFF", size=14),
            compound="left",
            height=34,
            corner_radius=8,
            font=self._font(12, "bold"),
            fg_color=T["accent"],
            hover_color=T["accent_hover"],
            text_color="#FFFFFF",
            command=_go,
        ).pack(fill="x", padx=14, pady=(0, 12))

    def _copy_to_windows_clipboard(self, text: str) -> None:
        if self._closing:
            return
        try:
            self.clipboard_clear()
            self.clipboard_append(text)
            self.update_idletasks()
        except Exception:
            pass

    def _poll_battery_alerts(self) -> None:
        """Polling baterai hemat daya tiap 45 detik dengan busy lock (status per-HP)."""
        if self._closing:
            return
        self.after(45000, self._poll_battery_alerts)
        if self._battery_poll_busy:
            return
        dev = self._get_selected_device()
        if not dev or dev.state != "device":
            return
        self._battery_poll_busy = True
        serial = dev.serial
        target_hw = dev.hw_id or serial

        def _task() -> None:
            try:
                info = self.manager.get_device_telemetry(serial, hw_id=target_hw)
                pct = info.get("battery_pct", -1)
                charging = bool(info.get("charging", False))
                if pct >= 0:
                    def _update_ui() -> None:
                        if self._closing or not self.winfo_exists():
                            return
                        cur = self._get_selected_device()
                        if cur and (cur.hw_id or cur.serial) == target_hw:
                            self._render_telemetry_values(
                                cur,
                                battery_pct=pct,
                                charging=charging,
                                android_ver=info.get("android", "Android —"),
                            )

                    self._safe_after(0, _update_ui)

                    if self.cfg.get("battery_alerts_enabled", True):
                        if charging and pct >= 90 and not self._alerted_bat_high.get(target_hw, False):
                            self._alerted_bat_high[target_hw] = True
                            try:
                                if self._tray_icon:
                                    self._tray_icon.notify(
                                        f"Baterai HP sudah {pct}%. Pengisi daya sudah bisa dicabut.",
                                        "AirDeck — Baterai Hampir Penuh",
                                    )
                            except Exception:
                                pass
                            self._log_threadsafe(f"Pengingat baterai: daya HP sudah {pct}%.")
                        elif not charging or pct < 85:
                            self._alerted_bat_high[target_hw] = False

                        if not charging and pct <= 20 and not self._alerted_bat_low.get(target_hw, False):
                            self._alerted_bat_low[target_hw] = True
                            try:
                                if self._tray_icon:
                                    self._tray_icon.notify(
                                        f"Baterai HP tinggal {pct}%. Segera sambungkan pengisi daya.",
                                        "AirDeck — Baterai HP Lemah",
                                    )
                            except Exception:
                                pass
                            self._log_threadsafe(f"Pengingat baterai: daya HP tinggal {pct}%.")
                        elif charging or pct > 25:
                            self._alerted_bat_low[target_hw] = False
            finally:
                self._battery_poll_busy = False

        self._run_bg(_task)

    def _poll_notifications(self) -> None:
        """
        Polling notifikasi 2-tahap super ringan (cmd notification list ~80 ms) dengan:
        - busy lock agar tidak menumpuk saat jaringan/HP lambat,
        - interval adaptif (8 detik saat aktif/mirroring, 15 detik saat di tray/idle),
        - FIFO seen cache terbatas (400 entri) agar tidak pernah memutar ulang notifikasi lama.
        """
        if self._closing:
            return
        is_active = self.manager.is_scrcpy_running() or (self.state() != "withdrawn")
        next_ms = 8000 if is_active else 15000
        self.after(next_ms, self._poll_notifications)

        if self._notif_poll_busy or not self.cfg.get("forward_notifications") or self._tray_icon is None:
            return
        dev = self._get_selected_device()
        if not dev or dev.state != "device":
            return
        if not win_security.is_session_verified():
            if not self._notif_unverified_hinted:
                self._notif_unverified_hinted = True
                self._append_log(
                    "Notifikasi & Auto-Copy OTP terkunci keamanan: verifikasi sesi 1x lewat tombol PIN Sesi atau Unlock."
                )
            return
        self._notif_unverified_hinted = False

        self._notif_poll_busy = True
        serial = dev.serial
        hw_id = dev.hw_id or serial
        if self._seen_notif_hw != hw_id:
            self._seen_notif_hw = hw_id
            self._seen_notif_ids = None

        def _task() -> None:
            try:
                items = self.manager.fetch_notifications(serial, hw_id=hw_id)
                if items is None:
                    return
                if self._seen_notif_ids is None:
                    self._seen_notif_ids = {item[0]: None for item in items}
                    return
                new_items = [item for item in items if item[0] not in self._seen_notif_ids]
                for item in items:
                    self._seen_notif_ids[item[0]] = None
                while len(self._seen_notif_ids) > 400:
                    oldest_key = next(iter(self._seen_notif_ids))
                    self._seen_notif_ids.pop(oldest_key, None)

                toast_count = 0
                latest_otp: Optional[str] = None
                has_valid_new = False
                for _uid, app_label, title, text in new_items:
                    if not title and not text:
                        continue
                    has_valid_new = True
                    otp = extract_otp_code(title, text)
                    ts_str = datetime.datetime.now().strftime("%H:%M:%S")
                    self._notif_history.appendleft((ts_str, app_label, title, text, otp))
                    if otp:
                        latest_otp = otp
                    header = f"{app_label}: {title}" if title else app_label
                    body = text or title or "Notifikasi baru di HP"
                    if otp:
                        body = f"[OTP {otp} disalin ke clipboard] {body}"
                    if toast_count < 3 or otp:
                        toast_count += 1
                        try:
                            if self._tray_icon:
                                self._tray_icon.notify(body[:180], header[:60])
                        except Exception:
                            pass
                    self._log_threadsafe(f"[{app_label}] {title}: {body}")
                if latest_otp:
                    self._safe_after(0, lambda code=latest_otp: self._copy_to_windows_clipboard(code))
                if has_valid_new:
                    self._safe_after(0, self._refresh_open_notif_dialog)
            finally:
                self._notif_poll_busy = False

        self._run_bg(_task)

    def _refresh_open_notif_dialog(self) -> None:
        if self._notif_dialog is not None and self._notif_dialog.winfo_exists():
            render_fn = getattr(self._notif_dialog, "_airdeck_render", None)
            if callable(render_fn):
                try:
                    render_fn()
                except Exception:
                    pass

    def _open_notif_history_dialog(self) -> None:
        """Tampilkan riwayat notifikasi & kode OTP masuk sesi ini dengan tombol salin 1 klik."""
        if self._notif_dialog is not None and self._notif_dialog.winfo_exists():
            try:
                self._notif_dialog.deiconify()
            except Exception:
                pass
            self._notif_dialog.lift()
            self._notif_dialog.focus_force()
            self._refresh_open_notif_dialog()
            return

        dlg = self._create_app_dialog("Riwayat Notifikasi & OTP", "480x460", resizable=True, modal=False)
        dlg.minsize(400, 360)
        self._notif_dialog = dlg

        top = ctk.CTkFrame(dlg, fg_color="transparent")
        top.pack(fill="x", padx=14, pady=(12, 6))
        top.grid_columnconfigure(0, weight=1)

        info_lbl = ctk.CTkLabel(
            top,
            text="Riwayat notifikasi & kode OTP pada sesi ini (0 beban tambahan ke HP)",
            font=self._font(11),
            text_color=T["text_secondary"],
            anchor="w",
        )
        info_lbl.grid(row=0, column=0, sticky="w")

        def _clear_hist() -> None:
            self._notif_history.clear()
            _render()

        ctk.CTkButton(
            top,
            text="Bersihkan",
            width=82,
            height=26,
            corner_radius=7,
            font=self._font(11),
            fg_color=T["bg_raised"],
            hover_color=T["danger_subtle"],
            border_width=1,
            border_color=T["border"],
            text_color=T["text_secondary"],
            command=_clear_hist,
        ).grid(row=0, column=1, sticky="e")

        scroll = ctk.CTkScrollableFrame(
            dlg,
            corner_radius=10,
            fg_color=T["bg_surface"],
            border_width=1,
            border_color=T["border"],
        )
        scroll.pack(fill="both", expand=True, padx=14, pady=(0, 14))

        def _copy_entry(val: str, btn: ctk.CTkButton, orig_txt: str, is_otp: bool) -> None:
            self._copy_to_windows_clipboard(val)
            log_note = "Kode OTP disalin ke clipboard." if is_otp else "Teks notifikasi disalin ke clipboard."
            self._append_log(log_note)
            orig_fg = T["accent"] if is_otp else T["bg_inset"]
            orig_tc = "#FFFFFF" if is_otp else T["text_primary"]
            if btn.winfo_exists():
                btn.configure(text="Tersalin!", fg_color=T["success_bg"], text_color=T["success"])
                self._safe_after(
                    1500,
                    lambda b=btn, t=orig_txt, fg=orig_fg, tc=orig_tc: b.configure(text=t, fg_color=fg, text_color=tc)
                    if b.winfo_exists()
                    else None,
                )

        def _render() -> None:
            if not dlg.winfo_exists():
                return
            for child in scroll.winfo_children():
                child.destroy()
            items = list(self._notif_history)
            if not items:
                hint = (
                    "Belum ada notifikasi atau OTP yang masuk pada sesi ini."
                    if win_security.is_session_verified()
                    else "Verifikasi sesi 1x lewat tombol PIN Sesi atau Unlock agar notifikasi & OTP mulai tercatat."
                )
                ctk.CTkLabel(
                    scroll,
                    text=hint,
                    font=self._font(12),
                    text_color=T["text_muted"],
                    wraplength=360,
                    justify="center",
                ).pack(pady=36)
                return

            for ts_str, app_label, title, text, otp in items:
                card = ctk.CTkFrame(
                    scroll,
                    fg_color=T["bg_raised"],
                    corner_radius=9,
                    border_width=1,
                    border_color=T["accent"] if otp else T["border"],
                )
                card.pack(fill="x", pady=4, padx=2)
                card.grid_columnconfigure(0, weight=1)

                hdr = f"{app_label}  •  {ts_str}" + (f"  •  OTP {otp}" if otp else "")
                ctk.CTkLabel(
                    card,
                    text=hdr,
                    font=self._font(11, "bold", mono=bool(otp)),
                    text_color=T["success"] if otp else T["accent_text"],
                    anchor="w",
                ).grid(row=0, column=0, padx=(10, 6), pady=(7, 1), sticky="ew")

                msg_txt = f"{title} — {text}" if (title and text) else (title or text)
                ctk.CTkLabel(
                    card,
                    text=msg_txt[:220],
                    font=self._font(11),
                    text_color=T["text_primary"],
                    anchor="w",
                    justify="left",
                    wraplength=320,
                ).grid(row=1, column=0, padx=(10, 6), pady=(0, 8), sticky="ew")

                copy_val = otp if otp else msg_txt
                copy_lbl = f"Salin {otp}" if otp else "Salin"
                b_cp = ctk.CTkButton(
                    card,
                    text=copy_lbl,
                    width=92 if otp else 64,
                    height=28,
                    corner_radius=7,
                    font=self._font(11, "bold"),
                    fg_color=T["accent"] if otp else T["bg_inset"],
                    hover_color=T["accent_hover"] if otp else T["bg_hover"],
                    border_width=0 if otp else 1,
                    border_color=T["border"],
                    text_color="#FFFFFF" if otp else T["text_primary"],
                )
                b_cp.configure(command=lambda v=copy_val, b=b_cp, t=copy_lbl, flag=bool(otp): _copy_entry(v, b, t, flag))
                b_cp.grid(row=0, column=1, rowspan=2, padx=(4, 10), pady=8, sticky="e")

        dlg._airdeck_render = _render  # type: ignore[attr-defined]
        _render()

    def _cancel_mirror_refits(self) -> None:
        for aid in self._refit_after_ids:
            try:
                self.after_cancel(aid)
            except Exception:
                pass
        self._refit_after_ids.clear()

    def _schedule_embedded_refit(self) -> None:
        """Pastikan child HWND scrcpy selalu memenuhi mirror_host setelah rotasi / ganti kualitas."""
        self._cancel_mirror_refits()
        self._resize_embedded_scrcpy()
        for delay_ms in (80, 200, 420, 820):
            try:
                aid = self.after(delay_ms, self._resize_embedded_scrcpy)
                self._refit_after_ids.append(aid)
            except Exception:
                pass

    def _on_mirror_texture_size(self, tex_w: int, tex_h: int, session_id: Optional[int] = None) -> None:
        if self._closing:
            return
        if session_id is not None and session_id != self._mirror_session_id:
            return
        self._apply_mirror_orientation(tex_w, tex_h)

    def _apply_mirror_orientation(self, tex_w: int, tex_h: int) -> None:
        """Sesuaikan ukuran jendela mirror otomatis antara Portrait dan Landscape mengikuti tekstur HP."""
        if (
            self._closing
            or self.mini_remote is None
            or not self.mini_remote.winfo_exists()
            or tex_w <= 0
            or tex_h <= 0
        ):
            return

        new_orient = "landscape" if tex_w > tex_h else "portrait"
        try:
            win_state = self.mini_remote.state()
        except Exception:
            win_state = "normal"

        if win_state == "zoomed":
            self._pending_orientation_tex = None
            self._mirror_orientation = new_orient
            self._schedule_embedded_refit()
            return

        # Jika jendela sedang di-minimize (iconic, posisi -32000,-32000) atau belum tergambar,
        # tunda resize sampai jendela dibuka kembali agar ukuran/posisi Portrait tidak rusak.
        if win_state != "normal" or self.mini_remote.winfo_width() < 50:
            self._pending_orientation_tex = (tex_w, tex_h)
            return
        self._pending_orientation_tex = None

        if new_orient == self._mirror_orientation:
            self._schedule_embedded_refit()
            return

        try:
            scale = float(self.mini_remote._get_window_scaling() or 1.0)
        except Exception:
            scale = 1.0
        wl, wt, wr, wb = _get_work_area_px(win=self.mini_remote)
        work_w_dp = max(640.0, (wr - wl) / scale)
        work_h_dp = max(480.0, (wb - wt) / scale)

        try:
            cur_w_dp = max(340, round(self.mini_remote.winfo_width() / scale))
            cur_h_dp = max(410, round(self.mini_remote.winfo_height() / scale))
            cur_x = int(self.mini_remote.winfo_x())
            cur_y = int(self.mini_remote.winfo_y())
        except Exception:
            cur_w_dp, cur_h_dp = self._portrait_mirror_size
            cur_x, cur_y = wl + 40, wt + 40

        if self._save_geo_after_id:
            try:
                self.after_cancel(self._save_geo_after_id)
            except Exception:
                pass
            self._save_geo_after_id = None

        self._auto_resizing_mirror = True
        if self._auto_resize_release_id:
            try:
                self.after_cancel(self._auto_resize_release_id)
            except Exception:
                pass

        def _release_auto_flag() -> None:
            self._auto_resizing_mirror = False
            self._auto_resize_release_id = None

        self._auto_resize_release_id = self.after(550, _release_auto_flag)

        if new_orient == "landscape":
            self._pre_landscape_geo = (cur_w_dp, cur_h_dp, cur_x, cur_y)
            self._portrait_mirror_size = (max(340, cur_w_dp), max(520, cur_h_dp))

            max_w_dp = max(560, int(work_w_dp * 0.90))
            max_h_dp = max(410, int(work_h_dp * 0.84))

            if self._landscape_mirror_size is not None:
                target_w = min(max_w_dp, max(520, self._landscape_mirror_size[0]))
                target_h = min(max_h_dp, max(410, self._landscape_mirror_size[1]))
            else:
                # Ukuran Landscape ringkas & proporsional (~742x420 dp, ~1113x630 px pada DPI 150%)
                target_w = min(max_w_dp, 742)
                target_h = min(max_h_dp, 420)

            new_w_px = round(target_w * scale)
            new_h_px = round(target_h * scale)
            new_x = max(wl + 8, min(cur_x, wr - new_w_px - 16))
            new_y = max(wt + 8, min(cur_y, wb - new_h_px - 44))
            try:
                self.mini_remote.minsize(520, 410)
                self.mini_remote.geometry(f"{int(target_w)}x{int(target_h)}+{int(new_x)}+{int(new_y)}")
            except Exception:
                pass
        else:
            if self._pre_landscape_geo is not None:
                target_w, target_h, target_x, target_y = self._pre_landscape_geo
            else:
                target_w, target_h = self._portrait_mirror_size
                target_x, target_y = cur_x, cur_y

            target_w = max(340, int(target_w))
            target_h = max(520, int(target_h))
            new_w_px = round(target_w * scale)
            new_h_px = round(target_h * scale)
            new_x = max(wl + 8, min(int(target_x), wr - new_w_px - 16))
            new_y = max(wt + 8, min(int(target_y), wb - new_h_px - 44))
            try:
                self.mini_remote.minsize(340, 520)
                self.mini_remote.geometry(f"{target_w}x{target_h}+{int(new_x)}+{int(new_y)}")
            except Exception:
                pass

        self._mirror_orientation = new_orient
        try:
            self.mini_remote.update_idletasks()
        except Exception:
            pass
        self._schedule_embedded_refit()

    def _on_mirror_map(self, event) -> None:
        if self._closing or self.mini_remote is None or event.widget is not self.mini_remote:
            return
        if self._pending_orientation_tex is not None:
            tw, th = self._pending_orientation_tex
            self._safe_after(80, lambda w=tw, h=th: self._apply_mirror_orientation(w, h))

    def _detach_embedded_scrcpy(self) -> int:
        """Lepas jendela scrcpy dari mini_remote kembali ke Desktop (tersembunyi) agar WM_CLOSE menutup rekaman MP4 dengan utuh."""
        hwnd = int(self._embedded_hwnd or 0)
        self._embedded_hwnd = 0
        if hwnd and _u32_app is not None:
            try:
                user32 = ctypes.windll.user32
                if user32.IsWindow(hwnd):
                    GWL_STYLE = -16
                    WS_CHILD = 0x40000000
                    WS_POPUP = 0x80000000
                    SW_HIDE = 0
                    user32.ShowWindow(hwnd, SW_HIDE)
                    user32.SetParent(hwnd, 0)
                    style = user32.GetWindowLongW(hwnd, GWL_STYLE)
                    restored_style = (style & ~WS_CHILD) | WS_POPUP
                    user32.SetWindowLongW(hwnd, GWL_STYLE, ctypes.c_long(restored_style))
            except Exception:
                pass
        return hwnd

    def _close_mini_remote(self) -> None:
        self._active_scrcpy_title = None
        self._detach_embedded_scrcpy()
        self._cancel_mirror_refits()
        if self._save_geo_after_id:
            try:
                self.after_cancel(self._save_geo_after_id)
            except Exception:
                pass
            self._save_geo_after_id = None
        if self._auto_resize_release_id:
            try:
                self.after_cancel(self._auto_resize_release_id)
            except Exception:
                pass
            self._auto_resize_release_id = None
        self._auto_resizing_mirror = False
        self._pending_orientation_tex = None
        self._stop_recording_timer()
        if self.mini_remote is not None:
            try:
                if self.mini_remote.winfo_exists():
                    self._persist_mirror_geometry()
                    _set_window_app_user_model_id(self.mini_remote, None)
                    self.mini_remote.destroy()
            except Exception:
                pass
            self.mini_remote = None
            self.mirror_host = None
            self._btn_record = None
            self._btn_screen_on = None
            self._btn_screen_off = None
            self._screen_off_tooltip = None
            self._mirror_orientation = "portrait"
            self._pre_landscape_geo = None
            self._landscape_mirror_size = None

    def _apply_mirror_brand_async(self, serial: str, hw_id: str) -> None:
        """Muat merek & ikon taskbar HP di thread latar agar jendela mirror terbuka 0 ms tanpa macet."""
        def _task() -> None:
            binfo = self.manager.get_device_brand_info(serial, hw_id=hw_id)
            bkey = binfo.get("brand_key", "android")
            fname = binfo.get("friendly_name", serial)
            try:
                b_ico, b_png = get_brand_icon_paths(bkey)
            except Exception:
                b_ico, b_png = None, None

            def _apply() -> None:
                if self._closing or self.mini_remote is None or not self.mini_remote.winfo_exists():
                    return
                self._mirror_friendly_name = fname
                self._update_mirror_window_title()
                if self._mirror_brand_key != bkey:
                    self._mirror_brand_key = bkey
                    _set_window_app_user_model_id(
                        self.mini_remote, f"{APP_AUMID_MIRROR}.{bkey}", prevent_pinning=True
                    )
                    self._apply_window_icon(
                        self.mini_remote, ico_path=b_ico, png_path=b_png, set_default=False
                    )

            self._safe_after(0, _apply)

        self._run_bg(_task)

    def _open_mirror_window(self, serial: str, bring_to_front: bool = True) -> None:
        cached = self.manager.get_cached_brand_info(serial, self._active_hw_id)
        dev_sel = self._get_mirror_device()
        if cached is not None:
            brand_key = cached.get("brand_key", "android")
            friendly_name = cached.get("friendly_name", serial)
        else:
            brand_key = "android"
            friendly_name = dev_sel.model if dev_sel else serial
        self._mirror_friendly_name = friendly_name

        try:
            brand_ico, brand_png = get_brand_icon_paths(brand_key)
        except Exception:
            brand_ico, brand_png = None, None

        if self.mini_remote is not None and self.mini_remote.winfo_exists():
            self._update_mirror_window_title()
            self._sync_mirror_screen_controls()
            if self._mirror_brand_key != brand_key:
                self._mirror_brand_key = brand_key
                _set_window_app_user_model_id(
                    self.mini_remote, f"{APP_AUMID_MIRROR}.{brand_key}", prevent_pinning=True
                )
                self._apply_window_icon(
                    self.mini_remote, ico_path=brand_ico, png_path=brand_png, set_default=False
                )
            self.mini_remote.attributes("-topmost", bool(self.cfg.get("always_on_top", False)))
            if bring_to_front:
                self.mini_remote.deiconify()
                self.mini_remote.lift()
            if cached is None:
                self._apply_mirror_brand_async(serial, self._active_hw_id)
            return

        win = ctk.CTkToplevel(self)
        win.configure(fg_color=T["bg_deep"])
        win.minsize(340, 520)
        win.attributes("-topmost", bool(self.cfg.get("always_on_top", False)))

        w = max(340, int(self.cfg.get("mirror_window_w") or 372))
        h = max(520, int(self.cfg.get("mirror_window_h") or 584))
        self._portrait_mirror_size = (w, h)
        self._mirror_orientation = "portrait"
        self._pre_landscape_geo = None
        self._pending_orientation_tex = None
        mx = self.cfg.get("mirror_window_x")
        my = self.cfg.get("mirror_window_y")
        if isinstance(mx, int) and isinstance(my, int):
            wl, wt, wr, wb = _get_work_area_px(pt=(mx, my))
            mx = max(wl + 8, min(mx, wr - 220))
            my = max(wt + 8, min(my, wb - 220))
            win.geometry(f"{w}x{h}+{mx}+{my}")
        else:
            win.geometry(f"{w}x{h}")

        self.mini_remote = win
        self._update_mirror_window_title()
        self._mirror_brand_key = brand_key
        win.update_idletasks()
        _set_window_app_user_model_id(win, f"{APP_AUMID_MIRROR}.{brand_key}", prevent_pinning=True)
        self._apply_window_icon(win, ico_path=brand_ico, png_path=brand_png, set_default=False)
        self._bind_hotkeys(win)
        win_drop.attach_file_drop(win, self._handle_mirror_dropped_files)

        # Precision Hardware Side Control Rail (96px, uniform 4px grid, crisp line icons)
        sidebar = ctk.CTkFrame(win, width=96, corner_radius=0, fg_color=T["bg_rail"])
        sidebar.pack(side="left", fill="y")
        sidebar.pack_propagate(False)

        divider = tk.Frame(win, width=1, bg=T["border"], highlightthickness=0, bd=0)
        divider.pack(side="left", fill="y")

        def _make_cmd(fn, refocus=True):
            def _wrapped():
                self._mark_mirror_activity()
                fn()
                if refocus:
                    self.after(60, self._focus_embedded_scrcpy)
            return _wrapped

        def _add_rail_divider() -> None:
            tk.Frame(sidebar, height=1, bg=T["border"], highlightthickness=0, bd=0).pack(fill="x", padx=10, pady=5)

        btn_stop = ctk.CTkButton(
            sidebar,
            text="Henti",
            image=get_icon("stop", T["danger_text"], size=12),
            compound="left",
            width=80,
            height=30,
            corner_radius=8,
            font=self._font(11, "bold"),
            fg_color=T["danger_subtle"],
            hover_color=T["danger"],
            border_width=1,
            border_color="#4C1D24",
            text_color=T["danger_text"],
            command=_make_cmd(self._on_mirror_window_close, refocus=False),
        )
        btn_stop.pack(side="bottom", padx=8, pady=(6, 10))
        _attach_tooltip(btn_stop, "Hentikan mirroring dan tutup jendela HP virtual (Ctrl+M)")

        btn_unlock = ctk.CTkButton(
            sidebar,
            text="Unlock",
            image=get_icon("unlock", T["accent_text"], size=14),
            compound="left",
            width=80,
            height=30,
            corner_radius=8,
            font=self._font(11, "bold"),
            fg_color=T["accent_subtle"],
            hover_color=T["accent"],
            border_width=1,
            border_color=T["accent"],
            text_color=T["text_primary"],
            command=_make_cmd(self._on_unlock_pin, refocus=False),
        )
        btn_unlock.pack(padx=8, pady=(10, 4))
        _attach_tooltip(btn_unlock, "Buka kunci layar HP (Ctrl+U)")

        _add_rail_divider()

        rail_groups = [
            [
                (
                    ("folder", self._open_file_transfer_dialog, "Transfer File HP dan PC (seret file ke sini juga bisa)", False),
                    ("clipboard", self._on_paste_clipboard_to_phone, "Tempel teks dari clipboard laptop ke HP", True),
                ),
                (
                    ("grid", self._on_open_apps_drawer, "Daftar Aplikasi HP (wajib untuk mode Virtual Display)", False),
                    ("link", self._on_open_url_on_phone, "Buka URL di browser HP (Ctrl+L)", False),
                ),
            ],
            [
                (
                    ("bell", lambda: self._statusbar("expand-notifications"), "Buka bilah notifikasi HP", True),
                    ("sliders", lambda: self._statusbar("expand-settings"), "Buka Quick Settings HP", True),
                ),
                (
                    ("back", lambda: self._send_key("KEYCODE_BACK", "Back"), "Kembali (Back)", True),
                    ("home", lambda: self._send_key("KEYCODE_HOME", "Home"), "Layar utama (Home)", True),
                ),
                (
                    ("recents", lambda: self._send_key("KEYCODE_APP_SWITCH", "Recent Apps"), "Aplikasi terakhir (Recents)", True),
                    ("chevron_up", lambda: self._statusbar("collapse"), "Tutup bilah notifikasi", True),
                ),
            ],
            [
                (
                    ("volume_up", lambda: self._send_key("KEYCODE_VOLUME_UP", "Volume +"), "Naikkan volume HP", True),
                    ("volume_down", lambda: self._send_key("KEYCODE_VOLUME_DOWN", "Volume -"), "Turunkan volume HP", True),
                ),
                (
                    ("volume_mute", self._on_toggle_mute, "Bisukan atau nyalakan suara HP", True),
                    ("rotate", self._on_toggle_rotation, "Putar orientasi layar HP", True),
                ),
                (
                    ("sun", self._on_physical_screen_on, "Nyalakan layar fisik HP", True),
                    ("moon", self._on_physical_screen_off, "Padamkan layar fisik HP (mirror tetap aktif)", True),
                ),
            ],
            [
                (
                    ("camera", self._on_screenshot, "Ambil tangkapan layar ke folder screenshots (Ctrl+S)", True),
                    ("record", self._on_toggle_record, "Mulai atau hentikan rekam layar + suara", False),
                ),
            ],
        ]

        self._btn_record = None
        self._btn_screen_on = None
        self._btn_screen_off = None
        self._screen_off_tooltip = None
        for g_idx, group in enumerate(rail_groups):
            if g_idx > 0:
                _add_rail_divider()
            for (l_ico, l_cmd, l_tip, l_ref), (r_ico, r_cmd, r_tip, r_ref) in group:
                row_f = ctk.CTkFrame(sidebar, fg_color="transparent")
                row_f.pack(fill="x", padx=8, pady=2)
                row_f.grid_columnconfigure((0, 1), weight=1)

                l_btn = ctk.CTkButton(
                    row_f,
                    text="",
                    image=get_icon(l_ico, T["text_primary"], size=15),
                    width=38,
                    height=28,
                    corner_radius=7,
                    fg_color=T["bg_raised"],
                    hover_color=T["bg_hover"],
                    border_width=1,
                    border_color=T["border"],
                    command=_make_cmd(l_cmd, refocus=l_ref),
                )
                l_btn.grid(row=0, column=0, padx=(0, 2), sticky="ew")
                _attach_tooltip(l_btn, l_tip)
                if l_ico == "sun":
                    self._btn_screen_on = l_btn

                is_rec = r_ico == "record"
                r_btn = ctk.CTkButton(
                    row_f,
                    text="",
                    image=get_icon(r_ico, T["danger_text"] if is_rec else T["text_primary"], size=15),
                    width=38,
                    height=28,
                    corner_radius=7,
                    fg_color=T["bg_raised"],
                    hover_color=T["bg_hover"],
                    border_width=1,
                    border_color=T["border"],
                    command=_make_cmd(r_cmd, refocus=r_ref),
                )
                r_btn.grid(row=0, column=1, padx=(2, 0), sticky="ew")
                r_tip_obj = _attach_tooltip(r_btn, r_tip)
                if is_rec:
                    self._btn_record = r_btn
                elif r_ico == "moon":
                    self._btn_screen_off = r_btn
                    self._screen_off_tooltip = r_tip_obj

        self._sync_mirror_screen_controls()
        self._update_record_button()

        host = tk.Frame(win, bg="#000000", highlightthickness=0, bd=0)
        host.pack(side="right", fill="both", expand=True)
        self.mirror_host = host

        host.bind("<Configure>", lambda _e: self._resize_embedded_scrcpy())
        host.bind("<Button-1>", lambda _e: (self._mark_mirror_activity(), self._focus_embedded_scrcpy()))
        win.bind("<FocusIn>", lambda e: self._safe_after(30, self._focus_embedded_scrcpy) if e.widget is win else None)
        win.bind("<Configure>", lambda _e: self._schedule_save_mirror_geometry())
        win.bind("<Map>", self._on_mirror_map)
        win.protocol("WM_DELETE_WINDOW", self._on_mirror_window_close)
        win.update_idletasks()

        if cached is None:
            self._apply_mirror_brand_async(serial, self._active_hw_id)

    def _sync_mirror_screen_controls(self) -> None:
        """Sembunyikan tombol nyalakan layar fisik HP pada mode Layar Mati, tampilkan lagi pada mode lain."""
        if (
            self._btn_screen_on is None
            or self._btn_screen_off is None
            or not self._btn_screen_on.winfo_exists()
            or not self._btn_screen_off.winfo_exists()
        ):
            return
        if self._active_mirror_mode == "virtual_screen_off":
            self._btn_screen_on.grid_forget()
            self._btn_screen_off.configure(
                text="Padam",
                compound="left",
                width=80,
                font=self._font(11, "bold"),
            )
            self._btn_screen_off.grid(row=0, column=0, columnspan=2, padx=0, sticky="ew")
            if self._screen_off_tooltip is not None:
                self._screen_off_tooltip.text = "Pastikan layar fisik HP tetap padam (mirror tetap aktif)"
        else:
            self._btn_screen_on.grid(row=0, column=0, columnspan=1, padx=(0, 2), sticky="ew")
            self._btn_screen_off.configure(
                text="",
                compound="center",
                width=38,
            )
            self._btn_screen_off.grid(row=0, column=1, columnspan=1, padx=(2, 0), sticky="ew")
            if self._screen_off_tooltip is not None:
                self._screen_off_tooltip.text = "Padamkan layar fisik HP (mirror tetap aktif)"

    def _on_mirror_window_close(self) -> None:
        self._stop_mirror_cleanly()

    def _attach_scrcpy_window(
        self,
        wait_attempt: int = 0,
        find_attempt: int = 0,
        session_id: Optional[int] = None,
    ) -> None:
        if self._closing or self.mini_remote is None or not self.mini_remote.winfo_exists() or self.mirror_host is None:
            return
        if session_id is not None and session_id != self._mirror_session_id:
            return
        if not self.manager.is_scrcpy_running():
            return

        title = self._active_scrcpy_title
        if not title:
            return

        if not self.manager.video_ready:
            if wait_attempt < 150:
                self._safe_after(
                    120,
                    lambda: self._attach_scrcpy_window(wait_attempt + 1, 0, session_id=session_id),
                )
            return

        user32 = ctypes.windll.user32
        hwnd = user32.FindWindowW(None, title)
        if hwnd:
            GWL_STYLE = -16
            WS_CHILD = 0x40000000
            WS_POPUP = 0x80000000
            WS_CAPTION = 0x00C00000
            WS_THICKFRAME = 0x00040000

            host_hwnd = self.mirror_host.winfo_id()
            style = user32.GetWindowLongW(hwnd, GWL_STYLE)
            new_style = (style & ~(WS_POPUP | WS_CAPTION | WS_THICKFRAME)) | WS_CHILD
            user32.SetWindowLongW(hwnd, GWL_STYLE, ctypes.c_long(new_style))
            user32.SetParent(hwnd, host_hwnd)
            self._embedded_hwnd = hwnd
            self._auto_retry_count = 0
            if self.manager.active_texture_size:
                self._apply_mirror_orientation(*self.manager.active_texture_size)
            else:
                self._schedule_embedded_refit()
            self._safe_after(250, self._focus_embedded_scrcpy)

            # Panduan otomatis saat mode Virtual Display agar pengguna tidak melihat layar kosong bingung
            if self._active_mirror_mode == "virtual_display" and self._vdisp_guided_session != self._mirror_session_id:
                self._vdisp_guided_session = self._mirror_session_id
                self._append_log("Virtual Display siap. Pilih aplikasi dari Daftar Aplikasi untuk menampilkannya di layar kedua.")
                self._safe_after(450, self._on_open_apps_drawer)
            return

        if find_attempt < 50:
            self._safe_after(
                100,
                lambda: self._attach_scrcpy_window(wait_attempt, find_attempt + 1, session_id=session_id),
            )

    def _focus_embedded_scrcpy(self) -> None:
        if self._closing or not self._embedded_hwnd:
            return
        try:
            user32 = ctypes.windll.user32
            kernel32 = ctypes.windll.kernel32
            cur_tid = kernel32.GetCurrentThreadId()
            target_tid = user32.GetWindowThreadProcessId(self._embedded_hwnd, None)
            if target_tid and target_tid != cur_tid:
                user32.AttachThreadInput(cur_tid, target_tid, True)
                user32.SetFocus(self._embedded_hwnd)
                user32.AttachThreadInput(cur_tid, target_tid, False)
            else:
                user32.SetFocus(self._embedded_hwnd)
        except Exception:
            pass

    def _pin_icon_color(self) -> str:
        if self.cfg.get("encrypted_pin") and win_security.is_session_verified():
            return T["success"]
        if self.cfg.get("encrypted_pin"):
            return T["accent_text"]
        return T["text_secondary"]

    def _pin_button_label(self) -> str:
        if not self.cfg.get("encrypted_pin"):
            return "Atur PIN Sesi"
        if win_security.is_session_verified():
            return "PIN Aktif"
        return "PIN Tersimpan"

    def _refresh_pin_status(self) -> None:
        if not self._closing and hasattr(self, "btn_pin_cfg") and self.winfo_exists():
            self.btn_pin_cfg.configure(
                text=self._pin_button_label(),
                image=get_icon("key", self._pin_icon_color(), size=15),
            )

    def _refresh_tailscale_status(self) -> None:
        def _task() -> None:
            ok, msg = self.manager.check_tailscale_status()
            color = T["success"] if ok else T["warning"]
            self._safe_after(0, lambda: self.ts_status_lbl.configure(text=msg, text_color=color) if self.winfo_exists() else None)

        self._run_bg(_task)

    def _on_auto_detect_tailscale(self) -> None:
        self._append_log("Memindai HP Android di akun Tailscale...")

        def _task() -> None:
            ok, peers, msg = self.manager.find_tailscale_android_peers()
            if not ok or not peers:
                self._log_threadsafe(f"[Tailscale] {msg}")
                return
            for host, ip in peers:
                addr = f"{ip}:5555"
                self._log_threadsafe(f"[Tailscale] Mencoba {host} ({addr})...")
                ok_c, msg_c = self.manager.connect_wifi(addr, timeout=5)
                self._log_threadsafe(f"[Tailscale] {msg_c}")
                if ok_c:
                    def _on_ts_ok(a: str = addr) -> None:
                        if self._closing or not self.winfo_exists():
                            return
                        self.entry_ts_addr.delete(0, "end")
                        self.entry_ts_addr.insert(0, a)
                        self.cfg["tailscale_address"] = a
                        save_config(self.cfg)
                        self.refresh_devices()

                    self._safe_after(0, _on_ts_ok)
                    return

        self._run_bg(_task)

    def _on_connect_tailscale(self) -> None:
        addr = _normalize_addr(self.entry_ts_addr.get())
        if not addr:
            self._append_log("Masukkan IP Tailscale HP terlebih dahulu (contoh: 100.x.y.z:5555).")
            return
        self.entry_ts_addr.delete(0, "end")
        self.entry_ts_addr.insert(0, addr)

        def _task() -> None:
            ok, msg = self.manager.connect_wifi(addr)
            self._log_threadsafe(f"[Tailscale] {msg}")
            if ok:
                self._set_cfg_on_main("tailscale_address", addr)
                self._safe_after(0, self.refresh_devices)

        self._run_bg(_task)

    def _open_file_transfer_dialog(self) -> None:
        dev = self._get_mirror_device()
        if not dev or dev.state != "device":
            self._append_log("Sambungkan HP terlebih dahulu sebelum membuka Transfer File.")
            return

        target_hw = dev.hw_id or dev.serial
        fallback_serial = dev.serial
        if self._transfer_dialog is not None and self._transfer_dialog.winfo_exists():
            if self._transfer_dialog_hw == target_hw:
                try:
                    self._transfer_dialog.deiconify()
                except Exception:
                    pass
                self._transfer_dialog.lift()
                self._transfer_dialog.focus_force()
                return
            try:
                self._transfer_dialog.destroy()
            except Exception:
                pass
            self._transfer_dialog = None

        dlg = self._create_app_dialog(f"Transfer File — {dev.model}", "640x580", resizable=True, modal=False)
        dlg.minsize(540, 480)
        self._transfer_dialog = dlg
        self._transfer_dialog_hw = target_hw

        current_dir = ["/sdcard/Download"]
        transfer_busy = [False]
        selected_files: Set[str] = set()
        loaded_entries: List[Tuple[str, bool, int, str]] = []

        # Quick folder chips
        quick = ctk.CTkFrame(dlg, fg_color="transparent")
        quick.pack(fill="x", padx=14, pady=(12, 6))
        shortcuts = [
            ("Download", "/sdcard/Download"),
            ("Kamera", "/sdcard/DCIM/Camera"),
            ("Pictures", "/sdcard/Pictures"),
            ("Dokumen", "/sdcard/Documents"),
            ("WhatsApp", "/sdcard/Android/media/com.whatsapp/WhatsApp/Media"),
        ]

        path_var = tk.StringVar(value=current_dir[0])

        nav = ctk.CTkFrame(dlg, fg_color="transparent")
        nav.pack(fill="x", padx=14, pady=(0, 8))
        nav.grid_columnconfigure(1, weight=1)

        path_entry = ctk.CTkEntry(
            nav,
            textvariable=path_var,
            height=32,
            corner_radius=8,
            fg_color=T["bg_input"],
            border_color=T["border_strong"],
            font=self._font(12, mono=True),
        )
        path_entry.grid(row=0, column=1, padx=6, sticky="ew")

        search_entry = ctk.CTkEntry(
            dlg,
            height=32,
            corner_radius=8,
            fg_color=T["bg_input"],
            border_color=T["border_strong"],
            font=self._font(12),
            placeholder_text="Cari nama berkas di folder ini (atau seret berkas/folder dari Explorer ke sini)",
        )
        search_entry.pack(fill="x", padx=14, pady=(0, 6))

        status_row = ctk.CTkFrame(dlg, fg_color="transparent")
        status_row.pack(fill="x", padx=16, pady=(0, 6))
        status_row.grid_columnconfigure(0, weight=1)

        status_lbl = ctk.CTkLabel(
            status_row,
            text="Memuat isi folder HP...",
            font=self._font(11),
            text_color=T["text_muted"],
            anchor="w",
        )
        status_lbl.grid(row=0, column=0, sticky="ew")

        last_pulled_file: List[Optional[str]] = [None]

        def _open_last_pulled() -> None:
            fp = last_pulled_file[0]
            if not fp or not os.path.exists(fp):
                return
            try:
                if os.path.isdir(fp):
                    os.startfile(fp)
                    return
                risky_exts = {".exe", ".msi", ".bat", ".cmd", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".ps1", ".scr", ".com", ".hta", ".reg"}
                ext = os.path.splitext(fp)[1].lower()
                if ext in risky_exts:
                    if not messagebox.askyesno(
                        "Konfirmasi Keamanan",
                        f"Berkas '{os.path.basename(fp)}' adalah berkas program/skrip ({ext}).\n\n"
                        "Pilih Yes untuk menjalankan langsung, atau No untuk melihatnya di File Explorer saja.",
                        parent=dlg if dlg.winfo_exists() else self,
                    ):
                        subprocess.Popen(["explorer.exe", f"/select,{os.path.normpath(fp)}"])
                        return
                os.startfile(fp)
            except Exception as exc:
                self._append_log(f"Gagal membuka berkas: {exc}")

        btn_open_pulled = ctk.CTkButton(
            status_row,
            text="Buka File",
            image=get_icon("file", "#FFFFFF", size=12),
            compound="left",
            width=86,
            height=24,
            corner_radius=6,
            font=self._font(11, "bold"),
            fg_color=T["accent"],
            hover_color=T["accent_hover"],
            text_color="#FFFFFF",
            command=_open_last_pulled,
        )

        scroll = ctk.CTkScrollableFrame(
            dlg,
            corner_radius=10,
            fg_color=T["bg_surface"],
            border_width=1,
            border_color=T["border"],
        )
        scroll.pack(fill="both", expand=True, padx=14, pady=(0, 10))

        bottom = ctk.CTkFrame(dlg, fg_color="transparent")
        bottom.pack(fill="x", padx=14, pady=(0, 14))
        bottom.grid_columnconfigure((0, 1, 2), weight=1)

        def _update_multi_pull_btn() -> None:
            if not dlg.winfo_exists():
                return
            n = len(selected_files)
            if n > 0:
                btn_pull_sel.configure(
                    text=f"Ambil Terpilih ({n})",
                    state="normal" if not transfer_busy[0] else "disabled",
                    fg_color=T["accent"],
                    hover_color=T["accent_hover"],
                    text_color="#FFFFFF",
                )
            else:
                btn_pull_sel.configure(
                    text="Ambil Terpilih",
                    state="disabled",
                    fg_color=T["bg_raised"],
                    text_color=T["text_muted"],
                )

        def _toggle_select(full_remote: str, var: tk.BooleanVar) -> None:
            if var.get():
                selected_files.add(full_remote)
            else:
                selected_files.discard(full_remote)
            _update_multi_pull_btn()

        def _render_filtered(_event=None) -> None:
            if not dlg.winfo_exists():
                return
            for child in scroll.winfo_children():
                child.destroy()
            q = search_entry.get().strip().lower()
            filtered = [e for e in loaded_entries if not q or q in e[0].lower()]
            total = len(loaded_entries)
            shown = min(len(filtered), 300)
            extra = " (ketik kata kunci untuk menyaring)" if len(filtered) > 300 else ""
            status_lbl.configure(text=f"Menampilkan {shown} dari {len(filtered)} cocok (total {total} item di {current_dir[0]}){extra}")
            if not filtered:
                ctk.CTkLabel(scroll, text="Tidak ada berkas cocok atau folder kosong", font=self._font(12), text_color=T["text_muted"]).pack(pady=24)
                return

            for name, is_dir, size_b, date_s in filtered[:300]:
                row = ctk.CTkFrame(
                    scroll,
                    fg_color=T["bg_raised"],
                    corner_radius=8,
                    border_width=1,
                    border_color=T["border"],
                )
                row.pack(fill="x", pady=3, padx=2)
                row.grid_columnconfigure(1, weight=1)
                full_remote = f"{current_dir[0].rstrip('/')}/{name}"

                if is_dir:
                    ctk.CTkButton(
                        row,
                        text=f"  {name}",
                        image=get_icon("folder", T["accent_text"], size=15),
                        compound="left",
                        anchor="w",
                        height=34,
                        corner_radius=7,
                        font=self._font(12, "bold"),
                        fg_color="transparent",
                        hover_color=T["bg_hover"],
                        text_color=T["text_primary"],
                        command=lambda p=full_remote: _load_dir(p),
                    ).grid(row=0, column=0, columnspan=2, sticky="ew", padx=4, pady=2)
                    b_rm = ctk.CTkButton(
                        row,
                        text="",
                        image=get_icon("trash", T["text_muted"], size=13),
                        width=28,
                        height=28,
                        corner_radius=6,
                        fg_color="transparent",
                        hover_color=T["danger_subtle"],
                        command=lambda p=full_remote, n=name: _delete_item(p, n),
                    )
                    b_rm.grid(row=0, column=2, padx=(2, 6), pady=3)
                else:
                    sel_var = tk.BooleanVar(value=(full_remote in selected_files))
                    ctk.CTkCheckBox(
                        row,
                        text="",
                        width=20,
                        checkbox_width=16,
                        checkbox_height=16,
                        corner_radius=4,
                        border_width=1,
                        border_color=T["border_strong"],
                        fg_color=T["accent"],
                        hover_color=T["accent_hover"],
                        variable=sel_var,
                        command=lambda p=full_remote, v=sel_var: _toggle_select(p, v),
                    ).grid(row=0, column=0, padx=(8, 2), pady=4)

                    meta_box = ctk.CTkFrame(row, fg_color="transparent")
                    meta_box.grid(row=0, column=1, sticky="ew", padx=(4, 6), pady=4)

                    ctk.CTkLabel(
                        meta_box,
                        text=f"  {name}",
                        image=get_icon("file", T["text_secondary"], size=13),
                        compound="left",
                        anchor="w",
                        font=self._font(12),
                        text_color=T["text_primary"],
                    ).pack(anchor="w", fill="x")

                    meta_parts = [p for p in (_format_file_size(size_b), date_s) if p]
                    if meta_parts:
                        ctk.CTkLabel(
                            meta_box,
                            text="  •  ".join(meta_parts),
                            anchor="w",
                            font=self._font(10, mono=True),
                            text_color=T["text_muted"],
                        ).pack(anchor="w", padx=(20, 0))

                    act = ctk.CTkFrame(row, fg_color="transparent")
                    act.grid(row=0, column=2, padx=6, pady=4, sticky="e")

                    b_pull = ctk.CTkButton(
                        act,
                        text="Ambil",
                        image=get_icon("download", "#FFFFFF", size=12),
                        compound="left",
                        width=74,
                        height=28,
                        corner_radius=6,
                        font=self._font(11, "bold"),
                        fg_color=T["accent"],
                        hover_color=T["accent_hover"],
                        text_color="#FFFFFF",
                        state="disabled" if transfer_busy[0] else "normal",
                    )
                    b_pull.configure(command=lambda p=full_remote, b=b_pull: _pull_files([p], b))
                    b_pull.pack(side="left", padx=(0, 3))

                    b_rm = ctk.CTkButton(
                        act,
                        text="",
                        image=get_icon("trash", T["text_muted"], size=13),
                        width=28,
                        height=28,
                        corner_radius=6,
                        fg_color="transparent",
                        hover_color=T["danger_subtle"],
                        command=lambda p=full_remote, n=name: _delete_item(p, n),
                    )
                    b_rm.pack(side="left")

        search_entry.bind("<KeyRelease>", _render_filtered)

        load_gen = [0]

        def _load_dir(target_path: Optional[str] = None, post_status: Optional[str] = None) -> None:
            prev_dir = current_dir[0]
            raw_in = target_path if target_path is not None else path_var.get().strip()
            norm_p = posixpath.normpath(re.sub(r"/+", "/", "/" + (raw_in or "/sdcard").strip().lstrip("/")))
            current_dir[0] = norm_p if norm_p else "/sdcard"
            path_var.set(current_dir[0])
            if current_dir[0] != prev_dir:
                search_entry.delete(0, "end")
                last_pulled_file[0] = None
                btn_open_pulled.grid_forget()
            selected_files.clear()
            _update_multi_pull_btn()
            load_gen[0] += 1
            my_gen = load_gen[0]
            req_dir = current_dir[0]
            live_ser = self._resolve_live_serial(target_hw, fallback_serial)
            status_lbl.configure(text=f"Membaca {req_dir}...")

            def _task() -> None:
                ok, entries, msg = self.manager.list_phone_dir_detailed(live_ser, req_dir)

                def _done() -> None:
                    if not dlg.winfo_exists() or my_gen != load_gen[0]:
                        return
                    if not ok:
                        loaded_entries.clear()
                        for child in scroll.winfo_children():
                            child.destroy()
                        status_lbl.configure(text=msg)
                        return
                    loaded_entries[:] = entries
                    _render_filtered()
                    if post_status:
                        status_lbl.configure(text=post_status)

                self._safe_after(0, _done)

            self._run_bg(_task)

        def _pull_files(remote_paths: List[str], trigger_btn: Optional[ctk.CTkButton] = None) -> None:
            if transfer_busy[0] or not remote_paths:
                return
            transfer_busy[0] = True
            last_pulled_file[0] = None
            btn_open_pulled.grid_forget()
            _update_multi_pull_btn()
            if trigger_btn and trigger_btn.winfo_exists():
                trigger_btn.configure(state="disabled", text="...")
            live_ser = self._resolve_live_serial(target_hw, fallback_serial)

            def _task() -> None:
                ok_count = 0
                total = len(remote_paths)
                last_msg = ""
                last_saved: Optional[str] = None
                for idx, rp in enumerate(remote_paths, 1):
                    fname = rp.split("/")[-1]
                    self._safe_after(
                        0,
                        lambda i=idx, t=total, f=fname: status_lbl.configure(text=f"Mengambil ({i}/{t}): {f}...") if dlg.winfo_exists() else None,
                    )
                    ok, msg, saved_p = self.manager.pull_file_from_phone(live_ser, rp)
                    self._log_threadsafe(msg)
                    last_msg = msg
                    if ok:
                        ok_count += 1
                        if saved_p:
                            last_saved = saved_p

                def _finish() -> None:
                    transfer_busy[0] = False
                    if not dlg.winfo_exists():
                        return
                    if trigger_btn and trigger_btn.winfo_exists():
                        trigger_btn.configure(state="normal", text="Ambil")
                    selected_files.clear()
                    _update_multi_pull_btn()
                    if total > 1:
                        _render_filtered()
                    summary = last_msg if total == 1 else f"{ok_count}/{total} berkas berhasil diambil ke folder downloads"
                    status_lbl.configure(text=summary)
                    if ok_count > 0:
                        if total == 1 and last_saved and os.path.exists(last_saved):
                            last_pulled_file[0] = last_saved
                            btn_open_pulled.configure(text="Buka File")
                            btn_open_pulled.grid(row=0, column=1, padx=(8, 0), sticky="e")
                        elif total > 1:
                            dl_dir = str(BASE_DIR / "downloads")
                            last_pulled_file[0] = dl_dir
                            btn_open_pulled.configure(text="Buka Folder")
                            btn_open_pulled.grid(row=0, column=1, padx=(8, 0), sticky="e")

                self._safe_after(0, _finish)

            self._run_bg(_task)

        def _push_path_list(files: List[str]) -> None:
            clean_items = [f for f in files if os.path.isfile(f) or os.path.isdir(f)]
            if not clean_items or transfer_busy[0]:
                return
            transfer_busy[0] = True
            last_pulled_file[0] = None
            btn_open_pulled.grid_forget()
            dest = current_dir[0]
            live_ser = self._resolve_live_serial(target_hw, fallback_serial)
            btn_push.configure(state="disabled")
            _update_multi_pull_btn()

            def _task() -> None:
                ok_count = 0
                total = len(clean_items)
                for idx, fp in enumerate(clean_items, 1):
                    fname = os.path.basename(fp.rstrip("\\/")) or fp
                    self._safe_after(
                        0,
                        lambda i=idx, t=total, f=fname: status_lbl.configure(text=f"Mengirim ({i}/{t}): {f}...") if dlg.winfo_exists() else None,
                    )
                    cur_ser = self._resolve_live_serial(target_hw, live_ser)
                    ok, msg = self.manager.push_file_to_phone(cur_ser, fp, dest)
                    self._log_threadsafe(msg)
                    if ok:
                        ok_count += 1

                def _finish() -> None:
                    transfer_busy[0] = False
                    if not dlg.winfo_exists():
                        return
                    btn_push.configure(state="normal")
                    summary = f"{ok_count}/{total} item terkirim ke {dest}"
                    if current_dir[0] == dest:
                        _load_dir(dest, post_status=summary)
                    else:
                        status_lbl.configure(text=summary)

                self._safe_after(0, _finish)

            self._run_bg(_task)

        def _push_files() -> None:
            files = filedialog.askopenfilenames(parent=dlg, title="Pilih berkas dari PC untuk dikirim ke HP")
            if files:
                _push_path_list(list(files))

        def _delete_item(remote_path: str, display_name: str) -> None:
            if transfer_busy[0]:
                return
            if not messagebox.askyesno("Hapus dari HP", f"Hapus '{display_name}' dari HP secara permanen?", parent=dlg):
                return
            if not dlg.winfo_exists():
                return
            last_pulled_file[0] = None
            btn_open_pulled.grid_forget()
            transfer_busy[0] = True
            live_ser = self._resolve_live_serial(target_hw, fallback_serial)
            status_lbl.configure(text=f"Menghapus {display_name}...")

            def _task() -> None:
                ok, msg = self.manager.delete_phone_path(live_ser, remote_path)
                self._log_threadsafe(msg)

                def _done_rm() -> None:
                    transfer_busy[0] = False
                    if not dlg.winfo_exists():
                        return
                    if ok:
                        _load_dir(current_dir[0], post_status=msg)
                    else:
                        status_lbl.configure(text=msg)

                self._safe_after(0, _done_rm)

            self._run_bg(_task)

        def _create_folder() -> None:
            last_pulled_file[0] = None
            btn_open_pulled.grid_forget()
            sub = ctk.CTkToplevel(dlg)
            self._style_dialog(sub, "Buat Folder Baru", "320x154")
            sub.transient(dlg)
            sub.grab_set()
            c = ctk.CTkFrame(sub, fg_color=T["bg_surface"], corner_radius=12, border_width=1, border_color=T["border"])
            c.pack(fill="both", expand=True, padx=12, pady=12)
            ctk.CTkLabel(c, text="Nama folder baru di HP", font=self._font(11, "bold"), text_color=T["text_secondary"], anchor="w").pack(fill="x", padx=12, pady=(10, 4))
            en = ctk.CTkEntry(c, height=32, corner_radius=8, fg_color=T["bg_input"], border_color=T["border_strong"], font=self._font(12))
            en.pack(fill="x", padx=12, pady=(0, 10))
            en.focus_set()

            def _do(_e=None) -> None:
                nm = en.get().strip().replace("/", "_").replace("\\", "_")
                if not nm or nm in (".", ".."):
                    return
                sub.destroy()
                target = f"{current_dir[0].rstrip('/')}/{nm}"
                live_ser = self._resolve_live_serial(target_hw, fallback_serial)

                def _t() -> None:
                    ok, msg = self.manager.create_phone_dir(live_ser, target)
                    self._log_threadsafe(msg)
                    self._safe_after(
                        0,
                        lambda: (_load_dir(current_dir[0], post_status=msg) if ok else status_lbl.configure(text=msg)) if dlg.winfo_exists() else None,
                    )

                self._run_bg(_t)

            en.bind("<Return>", _do)
            ctk.CTkButton(c, text="Buat Folder", height=32, corner_radius=8, font=self._font(12, "bold"), fg_color=T["accent"], hover_color=T["accent_hover"], command=_do).pack(fill="x", padx=12, pady=(0, 10))

        def _open_pc_downloads() -> None:
            dl_dir = BASE_DIR / "downloads"
            try:
                dl_dir.mkdir(parents=True, exist_ok=True)
                os.startfile(str(dl_dir))
            except Exception as exc:
                self._append_log(f"Gagal membuka folder downloads: {exc}")

        def _go_up() -> None:
            cur = current_dir[0].rstrip("/")
            if cur in ("", "/", "/sdcard"):
                _load_dir("/sdcard")
                return
            parent_dir = "/".join(cur.split("/")[:-1]) or "/sdcard"
            _load_dir(parent_dir)

        for label, rpath in shortcuts:
            ctk.CTkButton(
                quick,
                text=label,
                height=28,
                width=84,
                corner_radius=7,
                font=self._font(11),
                fg_color=T["bg_raised"],
                hover_color=T["bg_hover"],
                border_width=1,
                border_color=T["border"],
                text_color=T["text_secondary"],
                command=lambda p=rpath: _load_dir(p),
            ).pack(side="left", padx=(0, 6))

        ctk.CTkButton(
            nav,
            text="Naik",
            image=get_icon("arrow_up", T["text_primary"], size=13),
            compound="left",
            width=72,
            height=32,
            corner_radius=8,
            font=self._font(11),
            fg_color=T["bg_raised"],
            hover_color=T["bg_hover"],
            border_width=1,
            border_color=T["border"],
            text_color=T["text_primary"],
            command=_go_up,
        ).grid(row=0, column=0)

        b_mkdir = ctk.CTkButton(
            nav,
            text="",
            image=get_icon("folder_plus", T["text_primary"], size=14),
            width=36,
            height=32,
            corner_radius=8,
            fg_color=T["bg_raised"],
            hover_color=T["bg_hover"],
            border_width=1,
            border_color=T["border"],
            command=_create_folder,
        )
        b_mkdir.grid(row=0, column=2, padx=(0, 4))
        _attach_tooltip(b_mkdir, "Buat folder baru di lokasi HP saat ini")

        ctk.CTkButton(
            nav,
            text="",
            image=get_icon("refresh", T["text_primary"], size=14),
            width=36,
            height=32,
            corner_radius=8,
            fg_color=T["bg_raised"],
            hover_color=T["bg_hover"],
            border_width=1,
            border_color=T["border"],
            command=lambda: _load_dir(),
        ).grid(row=0, column=3)
        path_entry.bind("<Return>", lambda _e: _load_dir())

        btn_push = ctk.CTkButton(
            bottom,
            text="Kirim ke HP",
            image=get_icon("upload", "#FFFFFF", size=14),
            compound="left",
            height=36,
            corner_radius=8,
            font=self._font(12, "bold"),
            fg_color=T["accent"],
            hover_color=T["accent_hover"],
            text_color="#FFFFFF",
            command=_push_files,
        )
        btn_push.grid(row=0, column=0, padx=(0, 4), sticky="ew")

        btn_pull_sel = ctk.CTkButton(
            bottom,
            text="Ambil Terpilih",
            image=get_icon("download", T["text_primary"], size=14),
            compound="left",
            height=36,
            corner_radius=8,
            font=self._font(12, "bold"),
            fg_color=T["bg_raised"],
            hover_color=T["bg_hover"],
            border_width=1,
            border_color=T["border"],
            text_color=T["text_muted"],
            state="disabled",
            command=lambda: _pull_files(sorted(selected_files)),
        )
        btn_pull_sel.grid(row=0, column=1, padx=4, sticky="ew")

        ctk.CTkButton(
            bottom,
            text="Folder Downloads PC",
            image=get_icon("folder", T["text_primary"], size=14),
            compound="left",
            height=36,
            corner_radius=8,
            font=self._font(12),
            fg_color=T["bg_raised"],
            hover_color=T["bg_hover"],
            border_width=1,
            border_color=T["border"],
            text_color=T["text_primary"],
            command=_open_pc_downloads,
        ).grid(row=0, column=2, padx=(4, 0), sticky="ew")

        win_drop.attach_file_drop(dlg, _push_path_list)
        _load_dir(current_dir[0])

    def _prompt_pin_verification_dialog(self, serial: str, enc_token: str) -> None:
        dlg = self._create_app_dialog("Verifikasi Sesi AirDeck", "348x212", modal=True)

        card = ctk.CTkFrame(dlg, fg_color=T["bg_surface"], corner_radius=12, border_width=1, border_color=T["border"])
        card.pack(fill="both", expand=True, padx=14, pady=14)

        ctk.CTkLabel(
            card,
            text="Masukkan PIN AirDeck untuk membuka sesi\n(berlaku sampai laptop dimatikan)",
            font=self._font(12),
            text_color=T["text_primary"],
            justify="center",
        ).pack(padx=14, pady=(14, 10))

        entry = ctk.CTkEntry(
            card,
            show="•",
            height=34,
            corner_radius=8,
            fg_color=T["bg_input"],
            border_color=T["border_strong"],
            font=self._font(13, mono=True),
        )
        entry.pack(fill="x", padx=16, pady=(0, 6))
        entry.focus_set()

        err_lbl = ctk.CTkLabel(card, text="", font=self._font(11), text_color=T["danger_text"])
        err_lbl.pack(pady=(0, 6))

        def _check(_e=None) -> None:
            entered = entry.get()
            if win_security.verify_pin_match(entered, enc_token):
                win_security.mark_session_verified()
                self._refresh_pin_status()
                self._append_log("PIN terverifikasi. Sesi laptop aktif sampai dimatikan.")
                dlg.destroy()
                self._run_bg(lambda: self._perform_safe_pin_unlock(serial, entered.strip()))
            else:
                err_lbl.configure(text="PIN tidak cocok. Coba lagi.")
                entry.delete(0, "end")

        entry.bind("<Return>", _check)
        ctk.CTkButton(
            card,
            text="Verifikasi dan Buka Kunci",
            height=34,
            corner_radius=8,
            font=self._font(12, "bold"),
            fg_color=T["accent"],
            hover_color=T["accent_hover"],
            text_color="#FFFFFF",
            command=_check,
        ).pack(fill="x", padx=16, pady=(0, 12))

    def _perform_safe_pin_unlock(self, serial: str, pin: str) -> None:
        was_running = self.manager.is_scrcpy_running()
        rec_before = self._current_record_path if self._is_recording else None
        hw_key = self._active_hw_id
        relaunch_scheduled = False
        if was_running:
            self._restarting_mirror = True
        try:
            live_ser = self._resolve_live_serial(hw_key, serial) if hw_key else serial
            _, msg = self.manager.unlock_with_pin(live_ser, pin)
            self._log_threadsafe(msg)

            if was_running:
                time.sleep(0.35)
                if self.manager.is_scrcpy_running():
                    self._restarting_mirror = False
                    self._safe_after(50, self._focus_embedded_scrcpy)
                else:
                    relaunch_scheduled = True
                    next_rec = str(self.manager.make_recording_path()) if rec_before else None
                    if next_rec:
                        self._current_record_path = next_rec
                    target_ser = self._resolve_live_serial(hw_key, live_ser) if hw_key else live_ser
                    self._safe_after(
                        0,
                        lambda s=target_ser, r=next_rec: self._finish_seamless_switch(
                            s, record_path=r, preserve_session_prefs=True
                        ),
                    )
            else:
                self._safe_after(300, self._focus_embedded_scrcpy)
        finally:
            if was_running and not relaunch_scheduled:
                self._restarting_mirror = False
            self._unlock_busy = False

    def _unlock_with_saved_pin(self, serial: str) -> None:
        enc = self.cfg.get("encrypted_pin", "")
        if not enc:
            self._unlock_busy = False
            return

        hello_ok, hello_msg = win_security.try_windows_hello_only(
            "Verifikasi sidik jari atau Windows Hello untuk membuka kunci HP (1x sampai laptop mati)"
        )
        self._safe_after(0, self._refresh_pin_status)
        if hello_ok is False:
            self._unlock_busy = False
            self._log_threadsafe(hello_msg)
            return
        if hello_ok is None:
            self._unlock_busy = False
            self._safe_after(0, lambda: self._prompt_pin_verification_dialog(serial, enc))
            return

        pin = win_security.decrypt_secret(enc)
        if not pin:
            self._unlock_busy = False
            self._log_threadsafe("Gagal mendekripsi PIN tersimpan. Atur ulang lewat tombol PIN Sesi.")
            return
        self._perform_safe_pin_unlock(serial, pin)

    def _on_open_apps_drawer(self) -> None:
        dev = self._get_mirror_device()
        if not dev or dev.state != "device":
            self._append_log("Pilih perangkat yang siap terlebih dahulu.")
            return

        hw_key = dev.hw_id or dev.serial
        fallback_serial = dev.serial
        if self._apps_dialog is not None and self._apps_dialog.winfo_exists():
            if self._apps_dialog_hw == hw_key:
                try:
                    self._apps_dialog.deiconify()
                except Exception:
                    pass
                self._apps_dialog.lift()
                self._apps_dialog.focus_force()
                return
            try:
                self._apps_dialog.destroy()
            except Exception:
                pass
            self._apps_dialog = None

        dlg = self._create_app_dialog(f"Aplikasi HP — {dev.model}", "356x520", resizable=True, modal=False)
        dlg.minsize(320, 420)
        self._apps_dialog = dlg
        self._apps_dialog_hw = hw_key

        top = ctk.CTkFrame(dlg, fg_color="transparent")
        top.pack(fill="x", padx=14, pady=(12, 6))
        top.grid_columnconfigure(0, weight=1)

        search_entry = ctk.CTkEntry(
            top,
            height=32,
            corner_radius=8,
            fg_color=T["bg_input"],
            border_color=T["border_strong"],
            font=self._font(12),
            placeholder_text="Cari aplikasi (WhatsApp, Chrome)",
        )
        search_entry.grid(row=0, column=0, padx=(0, 6), sticky="ew")

        filter_state = ["all"]
        filter_btns: Dict[str, ctk.CTkButton] = {}
        loading_apps = [False]

        filter_bar = ctk.CTkFrame(dlg, corner_radius=8, fg_color=T["bg_rail"], border_width=1, border_color=T["border"])
        filter_bar.pack(fill="x", padx=14, pady=(0, 6))
        filter_bar.grid_columnconfigure((0, 1, 2), weight=1)

        status_lbl = ctk.CTkLabel(
            dlg,
            text="Memuat daftar aplikasi dari HP...",
            font=self._font(11),
            text_color=T["text_muted"],
            anchor="w",
        )
        status_lbl.pack(fill="x", padx=16, pady=(0, 6))

        scroll = ctk.CTkScrollableFrame(
            dlg,
            corner_radius=10,
            fg_color=T["bg_surface"],
            border_width=1,
            border_color=T["border"],
        )
        scroll.pack(fill="both", expand=True, padx=14, pady=(0, 14))

        def _launch(pkg: str, name: str) -> None:
            dlg.destroy()
            live_ser = self._resolve_live_serial(hw_key, fallback_serial)
            self._run_bg(lambda: self._log_threadsafe(self.manager.launch_app(live_ser, pkg, name)[1]))
            self._safe_after(300, self._focus_embedded_scrcpy)

        def _render_list(_event=None, error_msg: str = "") -> None:
            if not dlg.winfo_exists():
                return
            for child in scroll.winfo_children():
                child.destroy()
            if error_msg:
                status_lbl.configure(text=error_msg)
                ctk.CTkLabel(scroll, text=error_msg, font=self._font(11), text_color=T["danger_text"], wraplength=280).pack(pady=24)
                return
            query = search_entry.get().strip().lower()
            apps = self._cached_apps_by_hw.get(hw_key, [])
            mode = filter_state[0]
            filtered = [
                item for item in apps
                if (mode == "all" or (mode == "user" and item[2]) or (mode == "sys" and not item[2]))
                and (not query or query in item[0].lower() or query in item[1].lower())
            ]
            status_lbl.configure(text=f"Menampilkan {len(filtered)} aplikasi (klik untuk membuka)")
            if not filtered:
                ctk.CTkLabel(scroll, text="Tidak ada aplikasi ditemukan", font=self._font(12), text_color=T["text_muted"]).pack(pady=24)
                return
            for name, pkg, is_user in filtered[:150]:
                ctk.CTkButton(
                    scroll,
                    text=f"  {name}",
                    image=get_icon("smartphone" if is_user else "wrench", T["accent_text"] if is_user else T["text_muted"], size=14),
                    compound="left",
                    anchor="w",
                    height=34,
                    corner_radius=7,
                    font=self._font(12, "bold" if is_user else "normal"),
                    fg_color=T["bg_raised"] if is_user else T["bg_inset"],
                    hover_color=T["bg_hover"],
                    border_width=1,
                    border_color=T["border"],
                    text_color=T["text_primary"] if is_user else T["text_secondary"],
                    command=lambda p=pkg, n=name: _launch(p, n),
                ).pack(fill="x", pady=2)

        def _set_filter(f_key: str) -> None:
            filter_state[0] = f_key
            for k, b in filter_btns.items():
                if k == f_key:
                    b.configure(fg_color=T["accent"], hover_color=T["accent_hover"], text_color="#FFFFFF")
                else:
                    b.configure(fg_color="transparent", hover_color=T["bg_raised"], text_color=T["text_secondary"])
            _render_list()

        for col, (fk, fl) in enumerate((("all", "Semua"), ("user", "Pengguna"), ("sys", "Sistem"))):
            fb = ctk.CTkButton(
                filter_bar,
                text=fl,
                height=26,
                corner_radius=6,
                font=self._font(11, "bold"),
                fg_color=T["accent"] if fk == "all" else "transparent",
                hover_color=T["accent_hover"] if fk == "all" else T["bg_raised"],
                text_color="#FFFFFF" if fk == "all" else T["text_secondary"],
                command=lambda k=fk: _set_filter(k),
            )
            fb.grid(row=0, column=col, padx=2, pady=2, sticky="ew")
            filter_btns[fk] = fb

        def _load_apps(force: bool = False) -> None:
            if loading_apps[0]:
                return
            if self._cached_apps_by_hw.get(hw_key) and not force:
                _render_list()
                return
            loading_apps[0] = True
            status_lbl.configure(text="Mengambil daftar aplikasi dari HP...")
            live_ser = self._resolve_live_serial(hw_key, fallback_serial)

            def _task() -> None:
                try:
                    ok, apps, msg = self.manager.list_apps(live_ser)
                    if ok:
                        self._cached_apps_by_hw[hw_key] = apps
                    self._log_threadsafe(msg)
                    self._safe_after(0, lambda o=ok, m=msg: _render_list(error_msg="" if o else m))
                finally:
                    loading_apps[0] = False

            self._run_bg(_task)

        ctk.CTkButton(
            top,
            text="",
            image=get_icon("refresh", T["text_primary"], size=14),
            width=36,
            height=32,
            corner_radius=8,
            fg_color=T["bg_raised"],
            hover_color=T["bg_hover"],
            border_width=1,
            border_color=T["border"],
            command=lambda: _load_apps(force=True),
        ).grid(row=0, column=1)

        search_entry.bind("<KeyRelease>", _render_list)
        search_entry.focus_set()
        _load_apps(force=False)

    def _on_unlock_pin(self) -> None:
        if self._unlock_busy:
            return
        dev = self._get_mirror_device()
        if not dev or dev.state != "device":
            self._append_log("Pilih perangkat yang siap terlebih dahulu.")
            return

        if self.cfg.get("encrypted_pin"):
            self._unlock_busy = True
            self._run_bg(lambda: self._unlock_with_saved_pin(dev.serial))
            return

        self._open_pin_settings_dialog(unlock_after_save=dev.serial)

    def _prompt_old_pin_before_settings(self, encrypted_token: str, unlock_after_save: Optional[str]) -> None:
        """Verifikasi PIN lama (jika Windows Hello tidak tersedia) sebelum mengizinkan ubah/hapus PIN tersimpan."""
        dlg = self._create_app_dialog("Verifikasi PIN Lama", "364x216", modal=True)

        card = ctk.CTkFrame(dlg, fg_color=T["bg_surface"], corner_radius=12, border_width=1, border_color=T["border"])
        card.pack(fill="both", expand=True, padx=14, pady=14)

        ctk.CTkLabel(
            card,
            text="Masukkan PIN lama untuk verifikasi sesi",
            font=self._font(13, "bold"),
            text_color=T["text_primary"],
            anchor="w",
        ).pack(fill="x", padx=16, pady=(14, 2))
        err_lbl = ctk.CTkLabel(
            card,
            text="Wajib verifikasi sebelum mengubah atau menghapus PIN tersimpan.",
            font=self._font(11),
            text_color=T["text_muted"],
            anchor="w",
        )
        err_lbl.pack(fill="x", padx=16, pady=(0, 8))

        entry = ctk.CTkEntry(
            card,
            show="•",
            height=34,
            corner_radius=8,
            fg_color=T["bg_input"],
            border_color=T["border_strong"],
            font=self._font(13, mono=True),
        )
        entry.pack(fill="x", padx=16, pady=(0, 12))
        entry.focus_set()

        def _verify(_e=None) -> None:
            entered = entry.get().strip()
            if win_security.verify_pin_match(entered, encrypted_token):
                win_security.mark_session_verified()
                self._refresh_pin_status()
                dlg.destroy()
                self._open_pin_settings_dialog(unlock_after_save=unlock_after_save, _verified=True)
            else:
                err_lbl.configure(text="PIN lama tidak cocok. Coba lagi.", text_color=T["danger_text"])
                entry.delete(0, "end")

        entry.bind("<Return>", _verify)
        ctk.CTkButton(
            card,
            text="Verifikasi & Lanjutkan",
            height=34,
            corner_radius=8,
            font=self._font(12, "bold"),
            fg_color=T["accent"],
            hover_color=T["accent_hover"],
            text_color="#FFFFFF",
            command=_verify,
        ).pack(fill="x", padx=16, pady=(0, 12))

    def _open_pin_settings_dialog(self, unlock_after_save: Optional[str] = None, _verified: bool = False) -> None:
        existing_enc = self.cfg.get("encrypted_pin", "")
        # Cegah overwrite/hapus PIN & bypass sesi OTP tanpa verifikasi Windows Hello / PIN lama
        if existing_enc and not _verified and not win_security.is_session_verified():
            if self._unlock_busy:
                return
            self._unlock_busy = True

            def _gate() -> None:
                try:
                    ok_h, msg_h = win_security.try_windows_hello_only(
                        "Verifikasi identitas Windows Hello sebelum mengubah atau menghapus PIN tersimpan"
                    )
                    self._safe_after(0, self._refresh_pin_status)
                    if ok_h is True:
                        self._safe_after(0, lambda: self._open_pin_settings_dialog(unlock_after_save=unlock_after_save, _verified=True))
                    elif ok_h is False:
                        self._log_threadsafe(msg_h)
                    else:
                        self._safe_after(0, lambda: self._prompt_old_pin_before_settings(existing_enc, unlock_after_save))
                finally:
                    self._unlock_busy = False

            self._run_bg(_gate)
            return

        dlg = self._create_app_dialog("Atur PIN Sesi AirDeck", "364x230", modal=True)

        card = ctk.CTkFrame(dlg, fg_color=T["bg_surface"], corner_radius=12, border_width=1, border_color=T["border"])
        card.pack(fill="both", expand=True, padx=14, pady=14)

        ctk.CTkLabel(
            card,
            text="PIN atau Password Lockscreen HP",
            font=self._font(13, "bold"),
            text_color=T["text_primary"],
            anchor="w",
        ).pack(fill="x", padx=16, pady=(14, 2))

        ctk.CTkLabel(
            card,
            text="Disimpan terenkripsi dengan Windows DPAPI. Cukup verifikasi 1x per sesi sampai laptop dimatikan.",
            font=self._font(11),
            text_color=T["text_muted"],
            justify="left",
            wraplength=300,
            anchor="w",
        ).pack(fill="x", padx=16, pady=(0, 10))

        entry = ctk.CTkEntry(
            card,
            show="•",
            height=34,
            corner_radius=8,
            fg_color=T["bg_input"],
            border_color=T["border_strong"],
            font=self._font(13, mono=True),
        )
        entry.pack(fill="x", padx=16, pady=(0, 12))
        entry.focus_set()

        btn_row = ctk.CTkFrame(card, fg_color="transparent")
        btn_row.pack(fill="x", padx=16, pady=(0, 12))
        btn_row.grid_columnconfigure((0, 1), weight=1)

        def _submit(_event=None) -> None:
            pin_val = entry.get().strip()
            if not pin_val:
                dlg.destroy()
                return
            try:
                self.cfg["encrypted_pin"] = win_security.encrypt_secret(pin_val)
                save_config(self.cfg)
                win_security.mark_session_verified()
                self._refresh_pin_status()
                self._append_log("PIN tersimpan terenkripsi (DPAPI) dan sesi laptop aktif sampai dimatikan.")
            except Exception as exc:
                self._append_log(f"Gagal menyimpan PIN: {exc}")
                dlg.destroy()
                return
            dlg.destroy()
            if unlock_after_save:
                self._run_bg(lambda: self._perform_safe_pin_unlock(unlock_after_save, pin_val))

        def _clear_pin() -> None:
            self.cfg["encrypted_pin"] = ""
            save_config(self.cfg)
            win_security.clear_session_verified()
            self._refresh_pin_status()
            self._append_log("PIN tersimpan dihapus.")
            dlg.destroy()

        entry.bind("<Return>", _submit)
        ctk.CTkButton(
            btn_row,
            text="Simpan PIN",
            height=34,
            corner_radius=8,
            font=self._font(12, "bold"),
            fg_color=T["accent"],
            hover_color=T["accent_hover"],
            text_color="#FFFFFF",
            command=_submit,
        ).grid(row=0, column=0, padx=(0, 4), sticky="ew")

        ctk.CTkButton(
            btn_row,
            text="Hapus PIN",
            height=34,
            corner_radius=8,
            font=self._font(12),
            fg_color=T["bg_raised"],
            hover_color=T["danger_subtle"],
            border_width=1,
            border_color=T["border"],
            text_color=T["danger_text"],
            command=_clear_pin,
        ).grid(row=0, column=1, padx=(4, 0), sticky="ew")

    def _resize_embedded_scrcpy(self) -> None:
        if self._closing or not self._embedded_hwnd or self.mirror_host is None or not self.manager.video_ready:
            return
        try:
            w = self.mirror_host.winfo_width()
            h = self.mirror_host.winfo_height()
            if w > 10 and h > 10:
                SWP_NOZORDER = 0x0004
                SWP_NOACTIVATE = 0x0010
                SWP_FRAMECHANGED = 0x0020
                SWP_SHOWWINDOW = 0x0040
                ctypes.windll.user32.SetWindowPos(
                    self._embedded_hwnd,
                    0,
                    0,
                    0,
                    w,
                    h,
                    SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED | SWP_SHOWWINDOW,
                )
        except Exception:
            pass

    def _schedule_save_mirror_geometry(self) -> None:
        if self._auto_resizing_mirror:
            return
        if self._save_geo_after_id:
            try:
                self.after_cancel(self._save_geo_after_id)
            except Exception:
                pass
        self._save_geo_after_id = self.after(400, self._persist_mirror_geometry)

    def _persist_mirror_geometry(self) -> None:
        self._save_geo_after_id = None
        if self._auto_resizing_mirror or self.mini_remote is None or not self.mini_remote.winfo_exists():
            return
        try:
            if self.mini_remote.state() == "normal":
                scale = float(self.mini_remote._get_window_scaling() or 1.0)
                cur_w = round(self.mini_remote.winfo_width() / scale)
                cur_h = round(self.mini_remote.winfo_height() / scale)
                if self._mirror_orientation == "landscape":
                    self._landscape_mirror_size = (max(520, cur_w), max(410, cur_h))
                    if self._pre_landscape_geo is not None:
                        pw, ph, px, py = self._pre_landscape_geo
                        self.cfg["mirror_window_x"] = int(px)
                        self.cfg["mirror_window_y"] = int(py)
                        self.cfg["mirror_window_w"] = max(340, int(pw))
                        self.cfg["mirror_window_h"] = max(520, int(ph))
                        save_config(self.cfg)
                else:
                    pw = max(340, cur_w)
                    ph = max(520, cur_h)
                    self._portrait_mirror_size = (pw, ph)
                    self.cfg["mirror_window_x"] = self.mini_remote.winfo_x()
                    self.cfg["mirror_window_y"] = self.mini_remote.winfo_y()
                    self.cfg["mirror_window_w"] = pw
                    self.cfg["mirror_window_h"] = ph
                    save_config(self.cfg)
        except Exception:
            pass

    def _on_app_configure(self, event) -> None:
        if event.widget is not self or self._closing:
            return
        if self._save_app_geo_after_id:
            try:
                self.after_cancel(self._save_app_geo_after_id)
            except Exception:
                pass
        self._save_app_geo_after_id = self.after(400, self._persist_app_geometry)

    def _persist_app_geometry(self) -> None:
        self._save_app_geo_after_id = None
        if self._closing:
            return
        try:
            st = self.state()
            if st == "zoomed":
                self.cfg["app_window_zoomed"] = True
                save_config(self.cfg)
            elif st == "normal":
                scale = float(self._get_window_scaling() or 1.0)
                self.cfg["app_window_zoomed"] = False
                self.cfg["app_window_x"] = self.winfo_x()
                self.cfg["app_window_y"] = self.winfo_y()
                self.cfg["app_window_w"] = max(820, round(self.winfo_width() / scale))
                # Kurangi tambahan sementara dari panel Log Aktivitas agar tinggi tidak makin membengkak tiap restart
                base_h = round(self.winfo_height() / scale) - (self._log_height_delta if self._log_visible else 0)
                self.cfg["app_window_h"] = max(624, base_h)
                save_config(self.cfg)
        except Exception:
            pass

    def _on_close(self) -> None:
        if self._closing:
            return
        try:
            self._persist_app_geometry()
            self._persist_mirror_geometry()
            self._save_current_prefs()
        except Exception:
            pass
        self._closing = True
        self._user_stopped = True
        self._cancel_auto_retry()
        self._cancel_mirror_refits()
        self._stop_recording_timer()
        stopped_serial = self._active_serial if self.manager.is_scrcpy_running() else None
        stopped_hw = self._active_hw_id
        power_off = bool(self.poweroff_var.get()) if hasattr(self, "poweroff_var") else bool(self.cfg.get("power_off_on_close", True))
        # Lepas embedded_hwnd ke Desktop agar WM_CLOSE menutup rekaman MP4 dengan utuh tanpa deadlock main thread
        embedded = self._detach_embedded_scrcpy()

        if self.mini_remote is not None:
            try:
                if self.mini_remote.winfo_exists():
                    _set_window_app_user_model_id(self.mini_remote, None)
            except Exception:
                pass

        if self._tray_icon is not None:
            try:
                self._tray_icon.stop()
            except Exception:
                pass
            self._tray_icon = None

        def _cleanup_bg() -> None:
            try:
                with self._stop_op_lock:
                    if stopped_serial and power_off:
                        self.manager.sleep_screen(stopped_serial, timeout=3)
                    self.manager.stop_scrcpy(embedded_hwnd=embedded, keep_stealth_brightness=False)
                    self.manager._restore_saved_brightness(serial=stopped_serial or "", hw_id=stopped_hw, force=True)
            except Exception:
                pass

        t = threading.Thread(target=_cleanup_bg, daemon=True)
        t.start()
        t.join(timeout=5.0)

        if _u32_app is not None:
            for hicon in list(self._hicon_cache.values()):
                try:
                    _u32_app.DestroyIcon(ctypes.wintypes.HICON(hicon))
                except Exception:
                    pass
            self._hicon_cache.clear()
        try:
            self.destroy()
        except Exception:
            pass


if __name__ == "__main__":
    start_tray = "--tray" in sys.argv
    app = KloningHpApp(start_in_tray=start_tray)
    app.mainloop()
