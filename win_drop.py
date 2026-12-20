"""
Dukungan Drag-and-Drop berkas native Windows (WM_DROPFILES) untuk jendela CustomTkinter/Tk
menggunakan ComCtl32 SetWindowSubclass (aman dari crash saat destroy & rantai subclass)
tanpa dependensi eksternal tambahan.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import sys
import tkinter as tk
from typing import Callable, Dict, List

WM_DROPFILES = 0x0233
WM_COPYDATA = 0x004A
WM_COPYGLOBALDATA = 0x0049
WM_NCDESTROY = 0x0082
GA_ROOT = 2
MSGFLT_ALLOW = 1
_SUBCLASS_ID = 0x41445250  # 'ADRP'

_LRESULT = ctypes.c_ssize_t
_UINT_PTR = ctypes.c_size_t
_DWORD_PTR = ctypes.c_size_t

_SUBCLASSPROC = ctypes.WINFUNCTYPE(
    _LRESULT,
    wt.HWND,
    wt.UINT,
    wt.WPARAM,
    wt.LPARAM,
    _UINT_PTR,
    _DWORD_PTR,
)

# Simpan referensi kuat agar GC Python tidak mengumpulkan callback selama HWND hidup
_ACTIVE_HOOKS: Dict[int, tuple] = {}

if sys.platform == "win32":
    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    _comctl32 = ctypes.WinDLL("comctl32", use_last_error=True)

    _user32.GetAncestor.argtypes = [wt.HWND, wt.UINT]
    _user32.GetAncestor.restype = wt.HWND
    _user32.GetParent.argtypes = [wt.HWND]
    _user32.GetParent.restype = wt.HWND
    if hasattr(_user32, "ChangeWindowMessageFilterEx"):
        _user32.ChangeWindowMessageFilterEx.argtypes = [wt.HWND, wt.UINT, wt.DWORD, ctypes.c_void_p]
        _user32.ChangeWindowMessageFilterEx.restype = wt.BOOL

    _shell32.DragAcceptFiles.argtypes = [wt.HWND, wt.BOOL]
    _shell32.DragAcceptFiles.restype = None
    _shell32.DragQueryFileW.argtypes = [wt.HANDLE, wt.UINT, wt.LPWSTR, wt.UINT]
    _shell32.DragQueryFileW.restype = wt.UINT
    _shell32.DragFinish.argtypes = [wt.HANDLE]
    _shell32.DragFinish.restype = None

    _comctl32.SetWindowSubclass.argtypes = [wt.HWND, _SUBCLASSPROC, _UINT_PTR, _DWORD_PTR]
    _comctl32.SetWindowSubclass.restype = wt.BOOL
    _comctl32.DefSubclassProc.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
    _comctl32.DefSubclassProc.restype = _LRESULT
    _comctl32.RemoveWindowSubclass.argtypes = [wt.HWND, _SUBCLASSPROC, _UINT_PTR]
    _comctl32.RemoveWindowSubclass.restype = wt.BOOL
else:
    _user32 = _shell32 = _comctl32 = None  # type: ignore[assignment]


def _get_root_hwnd(win: tk.Misc) -> int:
    try:
        wid = int(win.winfo_id())
        if not wid:
            return 0
        root = _user32.GetAncestor(wid, GA_ROOT)
        if root:
            return int(root)
        parent = _user32.GetParent(wid)
        return int(parent or wid)
    except Exception:
        return 0


def attach_file_drop(win: tk.Misc, on_files: Callable[[List[str]], None]) -> bool:
    """Aktifkan drag-and-drop file dari Windows Explorer ke jendela Tk/CTk."""
    if sys.platform != "win32":
        return False
    try:
        win.update_idletasks()
        hwnd = _get_root_hwnd(win)
        if not hwnd:
            return False
        if hwnd in _ACTIVE_HOOKS:
            return True

        cb_holder: List[object] = []

        def _subclass_proc(
            h: int,
            msg: int,
            wparam: int,
            lparam: int,
            _uid: int,
            _ref: int,
        ) -> int:
            if msg == WM_DROPFILES:
                hdrop = wt.HANDLE(wparam)
                try:
                    count = _shell32.DragQueryFileW(hdrop, 0xFFFFFFFF, None, 0)
                    paths: List[str] = []
                    for idx in range(count):
                        length = _shell32.DragQueryFileW(hdrop, idx, None, 0)
                        if length > 0:
                            buf = ctypes.create_unicode_buffer(length + 1)
                            _shell32.DragQueryFileW(hdrop, idx, buf, length + 1)
                            if buf.value:
                                paths.append(buf.value)
                    if paths:
                        try:
                            if win.winfo_exists():
                                win.after(0, lambda p=paths: on_files(p))
                        except Exception:
                            pass
                finally:
                    _shell32.DragFinish(hdrop)
                return 0

            if msg == WM_NCDESTROY:
                hook = _ACTIVE_HOOKS.get(h)
                try:
                    _shell32.DragAcceptFiles(h, False)
                    if hook is not None:
                        _comctl32.RemoveWindowSubclass(h, hook[0], _SUBCLASS_ID)
                except Exception:
                    pass
                res = _comctl32.DefSubclassProc(h, msg, wparam, lparam)
                # Baru hapus referensi kuat SETELAH DefSubclassProc selesai (bebas use-after-free)
                _ACTIVE_HOOKS.pop(h, None)
                return res

            return _comctl32.DefSubclassProc(h, msg, wparam, lparam)

        cb = _SUBCLASSPROC(_subclass_proc)
        cb_holder.append(cb)
        if not _comctl32.SetWindowSubclass(hwnd, cb, _SUBCLASS_ID, 0):
            return False

        # Izinkan drop lintas level privilege (UIPI) bila AirDeck dijalankan sebagai Administrator
        if hasattr(_user32, "ChangeWindowMessageFilterEx"):
            for m in (WM_DROPFILES, WM_COPYDATA, WM_COPYGLOBALDATA):
                try:
                    _user32.ChangeWindowMessageFilterEx(hwnd, m, MSGFLT_ALLOW, None)
                except Exception:
                    pass

        _shell32.DragAcceptFiles(hwnd, True)
        _ACTIVE_HOOKS[hwnd] = (cb, win)
        return True
    except Exception:
        return False
