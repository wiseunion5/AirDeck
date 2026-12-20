"""
Generator ikon vektor line-art (gaya Lucide 1.75px, 4x supersampled anti-aliased)
untuk seluruh antarmuka desktop AirDeck (CustomTkinter) tanpa dependensi eksternal.
"""

from __future__ import annotations

import math
import threading
from typing import Dict, Tuple

import customtkinter as ctk
from PIL import Image, ImageDraw

_ICON_CACHE: Dict[Tuple[str, str, int], ctk.CTkImage] = {}
_ICON_LOCK = threading.Lock()


def _hex_to_rgba(hex_color: str, alpha: int = 255) -> Tuple[int, int, int, int]:
    c = (hex_color or "").strip().lstrip("#")
    try:
        if len(c) == 3:
            c = "".join(ch * 2 for ch in c)
        if len(c) == 8:
            return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16), int(c[6:8], 16)
        if len(c) == 6:
            return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16), alpha
    except ValueError:
        pass
    return 156, 166, 186, alpha


def _line_cap(draw: ImageDraw.ImageDraw, pts, color, width: int) -> None:
    """Gambar polyline halus dengan ujung bulat (round cap + round join)."""
    if len(pts) < 2:
        return
    draw.line(pts, fill=color, width=width, joint="curve")
    r = width / 2.0
    for x, y in pts:
        draw.ellipse([x - r, y - r, x + r, y + r], fill=color)


def _draw_icon(name: str, color_hex: str, size: int = 16) -> Image.Image:
    """Render ikon pada kanvas 24x24 unit dengan 4x supersampling agar super tajam di HiDPI."""
    scale = 4
    px = size * scale
    img = Image.new("RGBA", (px, px), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    col = _hex_to_rgba(color_hex)

    # Konversi koordinat 24x24 ke piksel supersampled
    u = px / 24.0
    sw = max(2, int(round(1.85 * u)))

    def p(x: float, y: float) -> Tuple[float, float]:
        return (x * u, y * u)

    def box(x1: float, y1: float, x2: float, y2: float):
        return [x1 * u, y1 * u, x2 * u, y2 * u]

    if name == "refresh":
        d.arc(box(4, 4, 20, 20), start=35, end=325, fill=col, width=sw)
        _line_cap(d, [p(19.5, 4.5), p(19.5, 9.5), p(14.5, 9.5)], col, sw)

    elif name == "tray":
        _line_cap(d, [p(12, 4), p(12, 15)], col, sw)
        _line_cap(d, [p(8, 11), p(12, 15), p(16, 11)], col, sw)
        _line_cap(d, [p(4, 15), p(4, 19), p(20, 19), p(20, 15)], col, sw)

    elif name == "wifi":
        d.arc(box(2, 6, 22, 24), start=225, end=315, fill=col, width=sw)
        d.arc(box(5.5, 10, 18.5, 22), start=225, end=315, fill=col, width=sw)
        d.arc(box(9, 14, 15, 20), start=225, end=315, fill=col, width=sw)
        d.ellipse(box(10.8, 17.8, 13.2, 20.2), fill=col)

    elif name == "usb":
        _line_cap(d, [p(12, 3), p(12, 18)], col, sw)
        _line_cap(d, [p(9.5, 5.5), p(12, 3), p(14.5, 5.5)], col, sw)
        _line_cap(d, [p(12, 14), p(7, 11), p(7, 8.5)], col, sw)
        _line_cap(d, [p(12, 13), p(17, 10), p(17, 8)], col, sw)
        d.ellipse(box(5.6, 6.4, 8.4, 9.2), fill=col)
        d.rectangle(box(15.6, 6.2, 18.4, 9.0), fill=col)
        d.ellipse(box(10.2, 17.6, 13.8, 21.2), fill=col)

    elif name == "globe":
        d.ellipse(box(3, 3, 21, 21), outline=col, width=sw)
        d.ellipse(box(8, 3, 16, 21), outline=col, width=sw)
        _line_cap(d, [p(3.5, 12), p(20.5, 12)], col, sw)

    elif name == "smartphone":
        d.rounded_rectangle(box(6, 2.5, 18, 21.5), radius=2.6 * u, outline=col, width=sw)
        _line_cap(d, [p(10.5, 18.2), p(13.5, 18.2)], col, sw)

    elif name == "battery":
        d.rounded_rectangle(box(2.5, 7, 19, 17), radius=2.2 * u, outline=col, width=sw)
        _line_cap(d, [p(21.2, 10), p(21.2, 14)], col, sw)
        d.rounded_rectangle(box(5.2, 9.6, 14.5, 14.4), radius=1.0 * u, fill=col)

    elif name == "zap":
        d.polygon([p(13.5, 2.5), p(5.5, 13.5), p(11.5, 13.5), p(10.5, 21.5), p(18.5, 10.5), p(12.5, 10.5)], fill=col)

    elif name == "folder":
        d.rounded_rectangle(box(3, 6.5, 21, 19.5), radius=2.2 * u, outline=col, width=sw)
        _line_cap(d, [p(3.5, 6.5), p(3.5, 5), p(9.5, 5), p(11.5, 7)], col, sw)

    elif name == "file":
        _line_cap(d, [p(6, 3), p(14, 3), p(18, 7), p(18, 21), p(6, 21), p(6, 3)], col, sw)
        _line_cap(d, [p(14, 3), p(14, 7), p(18, 7)], col, sw)

    elif name == "package":
        _line_cap(d, [p(12, 3), p(20, 7.2), p(20, 16.8), p(12, 21), p(4, 16.8), p(4, 7.2), p(12, 3)], col, sw)
        _line_cap(d, [p(4.2, 7.3), p(12, 11.6), p(19.8, 7.3)], col, sw)
        _line_cap(d, [p(12, 11.6), p(12, 20.8)], col, sw)

    elif name == "link":
        _line_cap(d, [p(9.5, 14.5), p(14.5, 9.5)], col, sw)
        d.arc(box(3, 9, 13, 19), start=45, end=225, fill=col, width=sw)
        d.arc(box(11, 5, 21, 15), start=225, end=45, fill=col, width=sw)

    elif name == "key":
        d.ellipse(box(3.5, 8.5, 11, 16), outline=col, width=sw)
        _line_cap(d, [p(11, 12.2), p(20.5, 12.2)], col, sw)
        _line_cap(d, [p(17.5, 12.2), p(17.5, 15.5)], col, sw)
        _line_cap(d, [p(20.5, 12.2), p(20.5, 15.0)], col, sw)

    elif name == "unlock":
        d.rounded_rectangle(box(4.5, 11, 19.5, 20.5), radius=2.2 * u, outline=col, width=sw)
        d.arc(box(7.5, 3.5, 16.5, 12.5), start=180, end=330, fill=col, width=sw)
        _line_cap(d, [p(7.5, 8), p(7.5, 11)], col, sw)

    elif name == "wrench":
        _line_cap(d, [p(14.5, 9.5), p(5.5, 18.5)], col, sw)
        d.arc(box(12, 3.5, 20.5, 12), start=30, end=260, fill=col, width=sw)

    elif name == "play":
        d.polygon([p(6.5, 4.5), p(19.5, 12), p(6.5, 19.5)], fill=col)

    elif name == "stop":
        d.rounded_rectangle(box(5.5, 5.5, 18.5, 18.5), radius=2.0 * u, fill=col)

    elif name == "clipboard":
        d.rounded_rectangle(box(5, 5, 19, 21), radius=2.0 * u, outline=col, width=sw)
        d.rounded_rectangle(box(8.5, 3, 15.5, 6.5), radius=1.2 * u, outline=col, width=sw)

    elif name == "grid":
        for gx, gy in ((4, 4), (13.5, 4), (4, 13.5), (13.5, 13.5)):
            d.rounded_rectangle(box(gx, gy, gx + 6.5, gy + 6.5), radius=1.5 * u, outline=col, width=sw)

    elif name == "bell":
        d.arc(box(6, 4, 18, 16), start=180, end=360, fill=col, width=sw)
        _line_cap(d, [p(6, 10), p(6, 15.5), p(4, 17.5), p(20, 17.5), p(18, 15.5), p(18, 10)], col, sw)
        _line_cap(d, [p(10.5, 20.2), p(13.5, 20.2)], col, sw)

    elif name == "sliders":
        for y, cx in ((6, 9), (12, 15), (18, 10)):
            _line_cap(d, [p(4, y), p(20, y)], col, sw)
            d.ellipse(box(cx - 2.2, y - 2.2, cx + 2.2, y + 2.2), fill=col)

    elif name == "home":
        d.ellipse(box(5, 5, 19, 19), outline=col, width=sw)

    elif name == "back":
        _line_cap(d, [p(15, 5), p(8, 12), p(15, 19)], col, sw)

    elif name == "recents":
        d.rounded_rectangle(box(5, 5, 19, 19), radius=2.5 * u, outline=col, width=sw)

    elif name == "chevron_up":
        _line_cap(d, [p(6, 15), p(12, 9), p(18, 15)], col, sw)

    elif name == "chevron_down":
        _line_cap(d, [p(6, 9), p(12, 15), p(18, 9)], col, sw)

    elif name == "chevron_right":
        _line_cap(d, [p(9, 6), p(15, 12), p(9, 18)], col, sw)

    elif name == "volume_up":
        _line_cap(d, [p(3.5, 9.5), p(7, 9.5), p(11.5, 5.5), p(11.5, 18.5), p(7, 14.5), p(3.5, 14.5), p(3.5, 9.5)], col, sw)
        _line_cap(d, [p(15, 12), p(20.5, 12)], col, sw)
        _line_cap(d, [p(17.75, 9.25), p(17.75, 14.75)], col, sw)

    elif name == "volume_down":
        _line_cap(d, [p(3.5, 9.5), p(7, 9.5), p(11.5, 5.5), p(11.5, 18.5), p(7, 14.5), p(3.5, 14.5), p(3.5, 9.5)], col, sw)
        _line_cap(d, [p(15, 12), p(20.5, 12)], col, sw)

    elif name == "volume_mute":
        _line_cap(d, [p(3.5, 9.5), p(7, 9.5), p(11.5, 5.5), p(11.5, 18.5), p(7, 14.5), p(3.5, 14.5), p(3.5, 9.5)], col, sw)
        _line_cap(d, [p(15.5, 9.5), p(20.5, 14.5)], col, sw)
        _line_cap(d, [p(20.5, 9.5), p(15.5, 14.5)], col, sw)

    elif name == "rotate":
        d.arc(box(4.5, 4.5, 19.5, 19.5), start=45, end=310, fill=col, width=sw)
        _line_cap(d, [p(16, 4.5), p(20, 4.5), p(20, 8.5)], col, sw)

    elif name == "sun":
        d.ellipse(box(8, 8, 16, 16), outline=col, width=sw)
        for deg in range(0, 360, 45):
            rad = math.radians(deg)
            x1 = 12 + 6.5 * math.cos(rad)
            y1 = 12 + 6.5 * math.sin(rad)
            x2 = 12 + 9.0 * math.cos(rad)
            y2 = 12 + 9.0 * math.sin(rad)
            _line_cap(d, [p(x1, y1), p(x2, y2)], col, sw)

    elif name == "moon":
        # Bulan sabit bersih (polyline tertutup anti-aliased)
        outer_pts = []
        for deg in range(55, 296, 10):
            rad = math.radians(deg)
            outer_pts.append(p(12.2 + 7.4 * math.cos(rad), 12.2 + 7.4 * math.sin(rad)))
        inner_pts = []
        for deg in range(255, 94, -12):
            rad = math.radians(deg)
            inner_pts.append(p(15.8 + 5.8 * math.cos(rad), 9.6 + 5.8 * math.sin(rad)))
        pts = outer_pts + inner_pts + [outer_pts[0]]
        _line_cap(d, pts, col, sw)

    elif name == "camera":
        d.rounded_rectangle(box(3, 7, 21, 19), radius=2.2 * u, outline=col, width=sw)
        _line_cap(d, [p(8, 7), p(9.5, 4.5), p(14.5, 4.5), p(16, 7)], col, sw)
        d.ellipse(box(9, 10, 15, 16), outline=col, width=sw)

    elif name == "record":
        d.ellipse(box(4.5, 4.5, 19.5, 19.5), outline=col, width=sw)
        d.ellipse(box(8.5, 8.5, 15.5, 15.5), fill=col)

    elif name == "search":
        d.ellipse(box(4, 4, 16.5, 16.5), outline=col, width=sw)
        _line_cap(d, [p(15, 15), p(20, 20)], col, sw)

    elif name == "upload":
        _line_cap(d, [p(12, 16), p(12, 5)], col, sw)
        _line_cap(d, [p(7.5, 9.5), p(12, 5), p(16.5, 9.5)], col, sw)
        _line_cap(d, [p(4, 16), p(4, 20), p(20, 20), p(20, 16)], col, sw)

    elif name == "download":
        _line_cap(d, [p(12, 4), p(12, 15)], col, sw)
        _line_cap(d, [p(7.5, 10.5), p(12, 15), p(16.5, 10.5)], col, sw)
        _line_cap(d, [p(4, 16), p(4, 20), p(20, 20), p(20, 16)], col, sw)

    elif name == "arrow_up":
        _line_cap(d, [p(12, 19), p(12, 5)], col, sw)
        _line_cap(d, [p(6.5, 10.5), p(12, 5), p(17.5, 10.5)], col, sw)

    elif name == "plus":
        _line_cap(d, [p(12, 5), p(12, 19)], col, sw)
        _line_cap(d, [p(5, 12), p(19, 12)], col, sw)

    elif name == "x":
        _line_cap(d, [p(6, 6), p(18, 18)], col, sw)
        _line_cap(d, [p(18, 6), p(6, 18)], col, sw)

    elif name == "terminal":
        _line_cap(d, [p(5, 7), p(10, 12), p(5, 17)], col, sw)
        _line_cap(d, [p(12, 17), p(19, 17)], col, sw)

    elif name == "radar":
        d.ellipse(box(4, 4, 20, 20), outline=col, width=sw)
        d.ellipse(box(8.5, 8.5, 15.5, 15.5), outline=col, width=sw)
        _line_cap(d, [p(12, 12), p(17.5, 6.5)], col, sw)

    elif name == "unplug":
        _line_cap(d, [p(5, 19), p(10, 14)], col, sw)
        _line_cap(d, [p(14, 10), p(19, 5)], col, sw)
        _line_cap(d, [p(8, 12), p(12, 16)], col, sw)
        _line_cap(d, [p(12, 8), p(16, 12)], col, sw)

    elif name == "dot":
        d.ellipse(box(7, 7, 17, 17), fill=col)

    elif name == "edit":
        _line_cap(d, [p(4, 20), p(8.5, 19), p(19, 8.5), p(15.5, 5), p(5, 15.5), p(4, 20)], col, sw)
        _line_cap(d, [p(13.5, 7), p(17, 10.5)], col, sw)

    elif name == "trash":
        _line_cap(d, [p(4, 6.5), p(20, 6.5)], col, sw)
        _line_cap(d, [p(9, 6.5), p(9, 4.2), p(15, 4.2), p(15, 6.5)], col, sw)
        _line_cap(d, [p(6.5, 6.5), p(7.5, 19.5), p(16.5, 19.5), p(17.5, 6.5)], col, sw)
        _line_cap(d, [p(10.2, 10.5), p(10.5, 16)], col, sw)
        _line_cap(d, [p(13.8, 10.5), p(13.5, 16)], col, sw)

    elif name == "folder_plus":
        d.rounded_rectangle(box(3, 6.5, 21, 19.5), radius=2.2 * u, outline=col, width=sw)
        _line_cap(d, [p(3.5, 6.5), p(3.5, 5), p(9.5, 5), p(11.5, 7)], col, sw)
        _line_cap(d, [p(12, 10.2), p(12, 16.2)], col, sw)
        _line_cap(d, [p(9, 13.2), p(15, 13.2)], col, sw)

    elif name == "check":
        _line_cap(d, [p(5, 12.5), p(10, 17.5), p(19.5, 7)], col, sw)

    else:
        # Fallback aman bila nama ikon tidak dikenal
        d.ellipse(box(7, 7, 17, 17), outline=col, width=sw)

    # Pertahankan resolusi 4x supersampled agar CTkImage hanya downscale 1x dan tetap tajam hingga 300% DPI
    return img


def get_icon(name: str, color: str = "#9CA6BA", size: int = 16) -> ctk.CTkImage:
    """Ambil CTkImage ikon vektor yang di-cache agar ringan dan tajam di semua DPI."""
    key = (name, (color or "#9CA6BA").lower(), size)
    with _ICON_LOCK:
        cached = _ICON_CACHE.get(key)
        if cached is not None:
            return cached
        pil_img = _draw_icon(name, color, size=size)
        ctk_img = ctk.CTkImage(light_image=pil_img, dark_image=pil_img, size=(size, size))
        _ICON_CACHE[key] = ctk_img
        return ctk_img
