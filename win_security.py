"""
Keamanan Windows lokal untuk AirDeck:
1. Enkripsi PIN/password HP dengan Windows DPAPI (CryptProtectData / CryptUnprotectData).
2. Status verifikasi per-sesi boot laptop dengan Windows Registry REG_OPTION_VOLATILE
   (tersimpan di RAM saja — otomatis hilang saat laptop dimatikan/restart).
3. Verifikasi biometrik Windows Hello via WinRT UserConsentVerifier, atau
   validasi ketat via LogonUserW / fallback verifikasi PIN terenkripsi DPAPI.
"""

from __future__ import annotations

import base64
import ctypes
import ctypes.wintypes
import hmac
import subprocess
from typing import Optional, Tuple

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# Windows DPAPI
class _DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ("cbData", ctypes.wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_char)),
    ]


_crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
_credui = ctypes.WinDLL("credui", use_last_error=True)
_ole32 = ctypes.WinDLL("ole32", use_last_error=True)

_crypt32.CryptProtectData.argtypes = [
    ctypes.POINTER(_DATA_BLOB),
    ctypes.wintypes.LPCWSTR,
    ctypes.POINTER(_DATA_BLOB),
    ctypes.c_void_p,
    ctypes.c_void_p,
    ctypes.wintypes.DWORD,
    ctypes.POINTER(_DATA_BLOB),
]
_crypt32.CryptProtectData.restype = ctypes.wintypes.BOOL

_crypt32.CryptUnprotectData.argtypes = [
    ctypes.POINTER(_DATA_BLOB),
    ctypes.POINTER(ctypes.wintypes.LPWSTR),
    ctypes.POINTER(_DATA_BLOB),
    ctypes.c_void_p,
    ctypes.c_void_p,
    ctypes.wintypes.DWORD,
    ctypes.POINTER(_DATA_BLOB),
]
_crypt32.CryptUnprotectData.restype = ctypes.wintypes.BOOL

_kernel32.LocalFree.argtypes = [ctypes.c_void_p]
_kernel32.LocalFree.restype = ctypes.c_void_p
_kernel32.CloseHandle.argtypes = [ctypes.wintypes.HANDLE]
_kernel32.CloseHandle.restype = ctypes.wintypes.BOOL

_advapi32.RegCreateKeyExW.argtypes = [
    ctypes.wintypes.HKEY,
    ctypes.wintypes.LPCWSTR,
    ctypes.wintypes.DWORD,
    ctypes.wintypes.LPWSTR,
    ctypes.wintypes.DWORD,
    ctypes.wintypes.DWORD,
    ctypes.c_void_p,
    ctypes.POINTER(ctypes.wintypes.HKEY),
    ctypes.POINTER(ctypes.wintypes.DWORD),
]
_advapi32.RegCreateKeyExW.restype = ctypes.c_long

_advapi32.RegSetValueExW.argtypes = [
    ctypes.wintypes.HKEY,
    ctypes.wintypes.LPCWSTR,
    ctypes.wintypes.DWORD,
    ctypes.wintypes.DWORD,
    ctypes.c_void_p,
    ctypes.wintypes.DWORD,
]
_advapi32.RegSetValueExW.restype = ctypes.c_long

_advapi32.RegOpenKeyExW.argtypes = [
    ctypes.wintypes.HKEY,
    ctypes.wintypes.LPCWSTR,
    ctypes.wintypes.DWORD,
    ctypes.wintypes.DWORD,
    ctypes.POINTER(ctypes.wintypes.HKEY),
]
_advapi32.RegOpenKeyExW.restype = ctypes.c_long

_advapi32.RegQueryValueExW.argtypes = [
    ctypes.wintypes.HKEY,
    ctypes.wintypes.LPCWSTR,
    ctypes.c_void_p,
    ctypes.POINTER(ctypes.wintypes.DWORD),
    ctypes.c_void_p,
    ctypes.POINTER(ctypes.wintypes.DWORD),
]
_advapi32.RegQueryValueExW.restype = ctypes.c_long

_advapi32.RegCloseKey.argtypes = [ctypes.wintypes.HKEY]
_advapi32.RegCloseKey.restype = ctypes.c_long

_advapi32.RegDeleteKeyW.argtypes = [ctypes.wintypes.HKEY, ctypes.wintypes.LPCWSTR]
_advapi32.RegDeleteKeyW.restype = ctypes.c_long

_advapi32.LogonUserW.argtypes = [
    ctypes.wintypes.LPCWSTR,
    ctypes.wintypes.LPCWSTR,
    ctypes.wintypes.LPCWSTR,
    ctypes.wintypes.DWORD,
    ctypes.wintypes.DWORD,
    ctypes.POINTER(ctypes.wintypes.HANDLE),
]
_advapi32.LogonUserW.restype = ctypes.wintypes.BOOL

_ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
_ole32.CoTaskMemFree.restype = None

CRYPTPROTECT_UI_FORBIDDEN = 0x1


def _zero_buffer(ptr: object, length: int) -> None:
    try:
        if ptr and length > 0:
            ctypes.memset(ptr, 0, length)
    except Exception:
        pass


def encrypt_secret(plaintext: str) -> str:
    raw = plaintext.encode("utf-8")
    buf = ctypes.create_string_buffer(raw, len(raw))
    in_blob = _DATA_BLOB(len(raw), buf)
    out_blob = _DATA_BLOB()
    ok = _crypt32.CryptProtectData(
        ctypes.byref(in_blob),
        "KLONING_HP_PIN",
        None,
        None,
        None,
        CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(out_blob),
    )
    if not ok:
        raise RuntimeError("Gagal mengenkripsi PIN dengan Windows DPAPI.")
    try:
        encrypted = ctypes.string_at(out_blob.pbData, out_blob.cbData)
        return base64.b64encode(encrypted).decode("ascii")
    finally:
        _kernel32.LocalFree(out_blob.pbData)


def decrypt_secret(token_b64: str) -> Optional[str]:
    if not token_b64:
        return None
    try:
        raw = base64.b64decode(token_b64.encode("ascii"))
    except Exception:
        return None
    buf = ctypes.create_string_buffer(raw, len(raw))
    in_blob = _DATA_BLOB(len(raw), buf)
    out_blob = _DATA_BLOB()
    ok = _crypt32.CryptUnprotectData(
        ctypes.byref(in_blob),
        None,
        None,
        None,
        None,
        CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(out_blob),
    )
    if not ok:
        return None
    try:
        data = ctypes.string_at(out_blob.pbData, out_blob.cbData)
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None
    finally:
        _zero_buffer(out_blob.pbData, int(out_blob.cbData))
        _kernel32.LocalFree(out_blob.pbData)


# Volatile Registry Key (otomatis hilang saat laptop shutdown/restart)
HKEY_CURRENT_USER = ctypes.wintypes.HKEY(0x80000001)
REG_OPTION_NON_VOLATILE = 0x00000000
REG_OPTION_VOLATILE = 0x00000001
KEY_READ = 0x20019
KEY_WRITE = 0x20006
REG_DWORD = 4
_SESSION_PARENT = r"Software\KloningHP"
_SESSION_LEAF = "VolatileSession"
_SESSION_SUBKEY = r"Software\KloningHP\VolatileSession"


def mark_session_verified() -> bool:
    # Pastikan induk Software\KloningHP dibuat non-volatile agar subkey lain tidak gagal
    parent_key = ctypes.wintypes.HKEY()
    parent_disp = ctypes.wintypes.DWORD()
    rc_parent = _advapi32.RegCreateKeyExW(
        HKEY_CURRENT_USER,
        _SESSION_PARENT,
        0,
        None,
        REG_OPTION_NON_VOLATILE,
        KEY_WRITE,
        None,
        ctypes.byref(parent_key),
        ctypes.byref(parent_disp),
    )
    hkey = ctypes.wintypes.HKEY()
    disposition = ctypes.wintypes.DWORD()
    if rc_parent == 0:
        try:
            rc = _advapi32.RegCreateKeyExW(
                parent_key,
                _SESSION_LEAF,
                0,
                None,
                REG_OPTION_VOLATILE,
                KEY_WRITE,
                None,
                ctypes.byref(hkey),
                ctypes.byref(disposition),
            )
        finally:
            _advapi32.RegCloseKey(parent_key)
    else:
        rc = _advapi32.RegCreateKeyExW(
            HKEY_CURRENT_USER,
            _SESSION_SUBKEY,
            0,
            None,
            REG_OPTION_VOLATILE,
            KEY_WRITE,
            None,
            ctypes.byref(hkey),
            ctypes.byref(disposition),
        )
    if rc != 0:
        return False
    try:
        val = ctypes.wintypes.DWORD(1)
        rc2 = _advapi32.RegSetValueExW(
            hkey,
            "Verified",
            0,
            REG_DWORD,
            ctypes.byref(val),
            ctypes.sizeof(val),
        )
        return rc2 == 0
    finally:
        _advapi32.RegCloseKey(hkey)


def is_session_verified() -> bool:
    hkey = ctypes.wintypes.HKEY()
    rc = _advapi32.RegOpenKeyExW(
        HKEY_CURRENT_USER,
        _SESSION_SUBKEY,
        0,
        KEY_READ,
        ctypes.byref(hkey),
    )
    if rc != 0:
        return False
    try:
        val = ctypes.wintypes.DWORD(0)
        size = ctypes.wintypes.DWORD(ctypes.sizeof(val))
        reg_type = ctypes.wintypes.DWORD(0)
        rc2 = _advapi32.RegQueryValueExW(
            hkey,
            "Verified",
            None,
            ctypes.byref(reg_type),
            ctypes.byref(val),
            ctypes.byref(size),
        )
        return rc2 == 0 and reg_type.value == REG_DWORD and val.value == 1
    finally:
        _advapi32.RegCloseKey(hkey)


def clear_session_verified() -> None:
    _advapi32.RegDeleteKeyW(HKEY_CURRENT_USER, _SESSION_SUBKEY)


# Auto-start Windows (HKCU\Software\Microsoft\Windows\CurrentVersion\Run)
_RUN_SUBKEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
_RUN_APPROVED_SUBKEY = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"
_RUN_VALUE_NAME = "AirDeck"


def is_windows_autostart_enabled(expected_exe: Optional[str] = None) -> bool:
    import os
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_SUBKEY, 0, winreg.KEY_READ) as key:
            val, _ = winreg.QueryValueEx(key, _RUN_VALUE_NAME)
            val_str = str(val or "").strip()
            if not val_str:
                return False
            # Cek apakah Task Manager menonaktifkan entri StartupApproved
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_APPROVED_SUBKEY, 0, winreg.KEY_READ) as akey:
                    raw_flag, _ = winreg.QueryValueEx(akey, _RUN_VALUE_NAME)
                    if isinstance(raw_flag, (bytes, bytearray)) and len(raw_flag) > 0 and raw_flag[0] not in (2, 6):
                        return False
            except OSError:
                pass
            if expected_exe:
                norm_exp = os.path.normcase(os.path.normpath(expected_exe))
                if norm_exp not in os.path.normcase(val_str):
                    return False
            return True
    except OSError:
        return False


def set_windows_autostart(enabled: bool, command_line: str = "") -> Tuple[bool, str]:
    import winreg
    try:
        if enabled:
            clean_cmd = (command_line or "").strip()
            if not clean_cmd or "\r" in clean_cmd or "\n" in clean_cmd:
                return False, "Path aplikasi tidak valid."
            with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, _RUN_SUBKEY, 0, winreg.KEY_SET_VALUE) as key:
                winreg.SetValueEx(key, _RUN_VALUE_NAME, 0, winreg.REG_SZ, clean_cmd)
            return True, "Auto-start Windows diaktifkan (masuk System Tray saat menyala)."
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_SUBKEY, 0, winreg.KEY_SET_VALUE) as key:
                winreg.DeleteValue(key, _RUN_VALUE_NAME)
        except FileNotFoundError:
            pass
        return True, "Auto-start Windows dinonaktifkan."
    except OSError as exc:
        return False, f"Gagal mengubah auto-start Windows: {exc}"


# Windows Hello Verification
class _CREDUI_INFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", ctypes.wintypes.DWORD),
        ("hwndParent", ctypes.wintypes.HWND),
        ("pszMessageText", ctypes.wintypes.LPCWSTR),
        ("pszCaptionText", ctypes.wintypes.LPCWSTR),
        ("hbmBanner", ctypes.wintypes.HBITMAP),
    ]


_credui.CredUIPromptForWindowsCredentialsW.argtypes = [
    ctypes.POINTER(_CREDUI_INFO),
    ctypes.wintypes.DWORD,
    ctypes.POINTER(ctypes.wintypes.ULONG),
    ctypes.c_void_p,
    ctypes.wintypes.ULONG,
    ctypes.POINTER(ctypes.c_void_p),
    ctypes.POINTER(ctypes.wintypes.ULONG),
    ctypes.POINTER(ctypes.wintypes.BOOL),
    ctypes.wintypes.DWORD,
]
_credui.CredUIPromptForWindowsCredentialsW.restype = ctypes.wintypes.DWORD

_credui.CredUnPackAuthenticationBufferW.argtypes = [
    ctypes.wintypes.DWORD,
    ctypes.c_void_p,
    ctypes.wintypes.DWORD,
    ctypes.wintypes.LPWSTR,
    ctypes.POINTER(ctypes.wintypes.DWORD),
    ctypes.wintypes.LPWSTR,
    ctypes.POINTER(ctypes.wintypes.DWORD),
    ctypes.wintypes.LPWSTR,
    ctypes.POINTER(ctypes.wintypes.DWORD),
]
_credui.CredUnPackAuthenticationBufferW.restype = ctypes.wintypes.BOOL


def _verify_winrt_hello(prompt_text: str) -> Tuple[Optional[bool], str]:
    """
    Coba WinRT UserConsentVerifier (dialog sidik jari Windows Hello langsung).
    Return (True/False, msg) jika tersedia, atau (None, reason) jika perlu fallback.
    """
    safe_text = prompt_text.replace("'", "''").replace("\u2019", "''").replace("\r", " ").replace("\n", " ")
    ps_script = f"""
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Security.Credentials.UI.UserConsentVerifier, Windows.Security.Credentials.UI, ContentType=WindowsRuntime]
$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {{ $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' }})[0]
function Await($WinRtTask, $ResultType) {{
    $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)
    $netTask = $asTask.Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    $netTask.Result
}}
$avail = Await ([Windows.Security.Credentials.UI.UserConsentVerifier]::CheckAvailabilityAsync()) ([Windows.Security.Credentials.UI.UserConsentVerifierAvailability])
if ($avail -ne 'Available') {{
    Write-Output "UNAVAILABLE:$avail"
    exit 0
}}
$res = Await ([Windows.Security.Credentials.UI.UserConsentVerifier]::RequestVerificationAsync('{safe_text}')) ([Windows.Security.Credentials.UI.UserConsentVerificationResult])
Write-Output "RESULT:$res"
"""
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps_script],
            capture_output=True,
            text=True,
            timeout=90,
            creationflags=CREATE_NO_WINDOW,
            encoding="utf-8",
            errors="replace",
        )
        lines = [ln.strip() for ln in (proc.stdout or "").splitlines() if ln.strip()]
        result_line = next((ln for ln in reversed(lines) if ln.startswith("RESULT:")), "")
        if result_line == "RESULT:Verified":
            return True, "Sidik jari / Windows Hello terverifikasi."
        if result_line.startswith("RESULT:"):
            reason = result_line.split(":", 1)[1].strip()
            if reason == "Canceled":
                return False, "Verifikasi Windows Hello dibatalkan."
            # DeviceBusy / DeviceNotPresent / DisabledByPolicy / NotConfiguredForUser -> jatuh ke fallback PIN AirDeck
            return None, f"Windows Hello tidak dapat digunakan saat ini ({reason})."
        return None, (lines[-1] if lines else "Windows Hello WinRT tidak tersedia.")
    except Exception as exc:
        return None, str(exc)


def _verify_credui_logon(prompt_text: str, hwnd_parent: int = 0) -> Tuple[Optional[bool], str]:
    """
    Minta kredensial Windows via CredUIPromptForWindowsCredentialsW lalu VALIDASI
    secara kriptografis menggunakan CredUnPackAuthenticationBufferW + LogonUserW.
    Return (True, msg) jika valid, (False, msg) jika ditolak/dibatalkan, (None, reason) jika fallback PIN diperlukan.
    """
    info = _CREDUI_INFO()
    info.cbSize = ctypes.sizeof(_CREDUI_INFO)
    info.hwndParent = ctypes.wintypes.HWND(hwnd_parent or 0)
    info.pszCaptionText = "AirDeck — Verifikasi Identitas Windows"
    info.pszMessageText = prompt_text
    info.hbmBanner = None

    auth_pkg = ctypes.wintypes.ULONG(0)
    out_buf = ctypes.c_void_p()
    out_size = ctypes.wintypes.ULONG(0)
    save_flag = ctypes.wintypes.BOOL(False)

    # CREDUIWIN_GENERIC | CREDUIWIN_ENUMERATE_CURRENT_USER
    flags = 0x00000001 | 0x00000200
    rc = _credui.CredUIPromptForWindowsCredentialsW(
        ctypes.byref(info),
        0,
        ctypes.byref(auth_pkg),
        None,
        0,
        ctypes.byref(out_buf),
        ctypes.byref(out_size),
        ctypes.byref(save_flag),
        flags,
    )
    if rc == 1223:  # ERROR_CANCELLED
        return False, "Verifikasi dibatalkan."
    if rc != 0 or not out_buf.value:
        return None, f"Dialog Windows Security tidak tersedia (kode {rc})."

    pwd_buf = ctypes.create_unicode_buffer(256)
    try:
        user_buf = ctypes.create_unicode_buffer(256)
        user_len = ctypes.wintypes.DWORD(256)
        dom_buf = ctypes.create_unicode_buffer(256)
        dom_len = ctypes.wintypes.DWORD(256)
        pwd_len = ctypes.wintypes.DWORD(256)

        unpacked = _credui.CredUnPackAuthenticationBufferW(
            0,
            out_buf,
            out_size.value,
            user_buf,
            ctypes.byref(user_len),
            dom_buf,
            ctypes.byref(dom_len),
            pwd_buf,
            ctypes.byref(pwd_len),
        )
        if not unpacked:
            return None, "Format kredensial tidak dapat divalidasi lokal."

        username = user_buf.value
        domain = dom_buf.value or "."
        if "\\" in username:
            domain, username = username.split("\\", 1)
        password = pwd_buf.value

        token = ctypes.wintypes.HANDLE()
        LOGON32_LOGON_INTERACTIVE = 2
        LOGON32_PROVIDER_DEFAULT = 0
        ok_logon = _advapi32.LogonUserW(
            username,
            domain,
            password,
            LOGON32_LOGON_INTERACTIVE,
            LOGON32_PROVIDER_DEFAULT,
            ctypes.byref(token),
        )
        if ok_logon:
            _kernel32.CloseHandle(token)
            return True, "Password Windows terverifikasi."
        return False, "Password Windows salah. Verifikasi ditolak."
    finally:
        _zero_buffer(ctypes.addressof(pwd_buf), ctypes.sizeof(pwd_buf))
        _zero_buffer(out_buf.value, int(out_size.value))
        _ole32.CoTaskMemFree(out_buf)


def verify_pin_match(entered_pin: str, encrypted_token: str) -> bool:
    saved = decrypt_secret(encrypted_token)
    if not saved or not entered_pin:
        return False
    return hmac.compare_digest(entered_pin.strip(), saved.strip())


def try_windows_hello_only(prompt_text: str = "Verifikasi sidik jari / Windows Hello (1x sampai laptop mati)") -> Tuple[Optional[bool], str]:
    """Coba verifikasi WinRT Windows Hello saja; return None jika Windows Hello belum aktif di PC."""
    if is_session_verified():
        return True, "Sudah terverifikasi di sesi laptop ini."
    winrt_ok, winrt_msg = _verify_winrt_hello(prompt_text)
    if winrt_ok is True:
        mark_session_verified()
    return winrt_ok, winrt_msg


def verify_user_once_per_boot(prompt_text: str = "Verifikasi sidik jari / PIN Windows untuk membuka kunci HP (1x sampai laptop mati)", hwnd_parent: int = 0) -> Tuple[bool, str]:
    if is_session_verified():
        return True, "Sudah terverifikasi di sesi laptop ini."

    winrt_ok, winrt_msg = _verify_winrt_hello(prompt_text)
    if winrt_ok is True:
        mark_session_verified()
        return True, winrt_msg
    if winrt_ok is False:
        return False, winrt_msg

    # Validasi kriptografis via LogonUserW
    cred_ok, cred_msg = _verify_credui_logon(prompt_text, hwnd_parent=hwnd_parent)
    if cred_ok is True:
        mark_session_verified()
        return True, cred_msg
    if cred_ok is False:
        return False, cred_msg
    return False, cred_msg
