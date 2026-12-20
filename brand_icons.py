"""
Generator ikon taskbar otomatis berbasis merek & tipe HP Android untuk AirDeck.
Merender ikon Windows 11 squircle tajam (supersampling 512x512 -> multi-size .ico)
secara 100% offline dengan Pillow, tanpa memerlukan gambar eksternal atau internet.
"""

from __future__ import annotations

import math
import os
import re
import tempfile
import threading
import uuid
from pathlib import Path
from typing import Dict, Optional, Tuple

from PIL import Image, ImageDraw, ImageFont

ICON_CACHE_VERSION = "v1"
CACHE_DIR = Path(tempfile.gettempdir()) / f"airdeck_brand_icons_{ICON_CACHE_VERSION}"
_ICON_IO_LOCK = threading.Lock()

# Palet warna khas masing-masing merek: (warna_atas_kiri, warna_bawah_kanan, warna_teks, label_monogram)
BRAND_STYLES: Dict[str, Tuple[Tuple[int, int, int], Tuple[int, int, int], Tuple[int, int, int], str]] = {
    "samsung":  ((10, 31, 138),  (32, 92, 232),  (255, 255, 255), "S"),
    "xiaomi":   ((255, 105, 0),  (234, 67, 0),   (255, 255, 255), "mi"),
    "redmi":    ((225, 29, 72),  (249, 115, 22), (255, 255, 255), "R"),
    "poco":     ((250, 204, 21), (234, 179, 8),  (20, 20, 24),    "P"),
    "oppo":     ((5, 132, 82),   (16, 185, 129), (255, 255, 255), "O"),
    "realme":   ((253, 216, 53), (245, 158, 11), (20, 20, 24),    "R"),
    "vivo":     ((29, 78, 216),  (56, 189, 248), (255, 255, 255), "V"),
    "iqoo":     ((24, 24, 27),   (39, 39, 46),   (250, 204, 21),  "iQ"),
    "oneplus":  ((204, 18, 36),  (239, 68, 68),  (255, 255, 255), "1+"),
    "google":   ((248, 250, 252),(226, 232, 240),(30, 41, 59),    "G"),
    "rog":      ((20, 20, 26),   (153, 27, 27),  (255, 255, 255), "ROG"),
    "asus":     ((15, 23, 62),   (29, 78, 216),  (255, 255, 255), "A"),
    "infinix":  ((6, 78, 59),    (34, 197, 94),  (255, 255, 255), "X"),
    "tecno":    ((29, 78, 216),  (37, 99, 235),  (255, 255, 255), "T"),
    "itel":     ((225, 29, 72),  (244, 63, 94),  (255, 255, 255), "i"),
    "huawei":   ((185, 28, 28),  (239, 68, 68),  (255, 255, 255), "H"),
    "honor":    ((6, 182, 212),  (124, 58, 237), (255, 255, 255), "H"),
    "motorola": ((15, 41, 74),   (29, 78, 216),  (255, 255, 255), "M"),
    "nothing":  ((12, 12, 16),   (30, 30, 36),   (248, 250, 252), "N"),
    "sony":     ((12, 12, 16),   (45, 45, 56),   (255, 255, 255), "S"),
    "nokia":    ((12, 74, 110),  (2, 132, 199),  (255, 255, 255), "N"),
    "android":  ((21, 128, 61),  (34, 197, 94),  (255, 255, 255), "A"),
}

BRAND_DISPLAY_NAMES: Dict[str, str] = {
    "samsung": "Samsung",
    "xiaomi": "Xiaomi",
    "redmi": "Redmi",
    "poco": "POCO",
    "oppo": "OPPO",
    "realme": "Realme",
    "vivo": "vivo",
    "iqoo": "iQOO",
    "oneplus": "OnePlus",
    "google": "Google Pixel",
    "rog": "ASUS ROG",
    "asus": "ASUS",
    "infinix": "Infinix",
    "tecno": "TECNO",
    "itel": "itel",
    "huawei": "HUAWEI",
    "honor": "HONOR",
    "motorola": "Motorola",
    "nothing": "Nothing",
    "sony": "Sony",
    "nokia": "Nokia",
    "android": "Android",
}


def detect_brand_key(manufacturer: str = "", brand: str = "", model: str = "", marketname: str = "") -> str:
    """Identifikasi kunci merek standar dari properti ADB Android."""
    mfr = (manufacturer or "").strip().lower()
    brd = (brand or "").strip().lower()
    mdl = (model or "").strip().lower()
    mkt = (marketname or "").strip().lower()
    joined = f"{mfr} {brd} {mdl} {mkt}"

    # Cek sub-merek lebih dulu sebelum induknya
    if "poco" in joined:
        return "poco"
    if "redmi" in joined:
        return "redmi"
    if "iqoo" in joined:
        return "iqoo"
    if re.search(r"\brog\b", joined):
        return "rog"
    if "realme" in joined or re.search(r"\brmx\d+", mdl):
        return "realme"
    if "oneplus" in joined or "one plus" in joined:
        return "oneplus"
    if "samsung" in joined or mdl.startswith("sm-") or mdl.startswith("sm_") or "galaxy" in joined:
        return "samsung"
    if "xiaomi" in joined or brd in ("mi", "xiaomi"):
        return "xiaomi"
    if "oppo" in joined or re.search(r"\bcph\d+", mdl):
        return "oppo"
    if "vivo" in joined:
        return "vivo"
    if "google" in joined or "pixel" in joined:
        return "google"
    if "asus" in joined or "zenfone" in joined:
        return "asus"
    if "infinix" in joined or re.search(r"\bx6\d{3}", mdl):
        return "infinix"
    if "tecno" in joined:
        return "tecno"
    if re.search(r"\bitel\b", joined):
        return "itel"
    if "honor" in joined:
        return "honor"
    if "huawei" in joined:
        return "huawei"
    if "motorola" in joined or "moto" in joined:
        return "motorola"
    if "nothing" in joined:
        return "nothing"
    if "sony" in joined or "xperia" in joined:
        return "sony"
    if "nokia" in joined or "hmd" in joined:
        return "nokia"
    return "android"


def format_friendly_device_name(
    brand_key: str,
    model: str = "",
    marketname: str = "",
    serial: str = "",
) -> str:
    """Susun nama perangkat ramah pengguna untuk judul jendela HP mirror."""
    mkt = (marketname or "").strip()
    mdl = (model or "").strip().replace("_", " ")
    brand_label = BRAND_DISPLAY_NAMES.get(brand_key, "Android")

    if mkt:
        if brand_label.lower() in mkt.lower():
            return mkt
        if brand_key == "rog" and "rog" in mkt.lower():
            return f"ASUS {mkt}"
        if brand_key == "google" and "pixel" in mkt.lower():
            return f"Google {mkt}"
        return f"{brand_label} {mkt}"

    if brand_key == "samsung" and mdl:
        # SM-A225F -> Samsung Galaxy A22 | SM-S918B -> Samsung Galaxy S23 (pola umum SM-A/M/F/S/N/Z)
        m_series = re.match(r"^SM[-\s]?([AMF])(\d{2})\d[A-Z0-9]*$", mdl, flags=re.I)
        if m_series:
            return f"Samsung Galaxy {m_series.group(1).upper()}{m_series.group(2)}"
        m_flag = re.match(r"^SM[-\s]?([SFNZ])(\d{2,3})[A-Z0-9]*$", mdl, flags=re.I)
        if m_flag:
            return f"Samsung {mdl.upper()}"
        return f"Samsung {mdl}"

    if mdl:
        if brand_label.lower() in mdl.lower():
            return mdl
        if brand_key == "rog" and "rog" in mdl.lower():
            return f"ASUS {mdl}"
        if brand_key == "google" and "pixel" in mdl.lower():
            return f"Google {mdl}"
        return f"{brand_label} {mdl}"

    return f"{brand_label} ({serial})" if serial else brand_label


def _load_bold_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    win_fonts = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    candidates = [
        win_fonts / "segoeuib.ttf",
        win_fonts / "bahnschrift.ttf",
        win_fonts / "arialbd.ttf",
        win_fonts / "calibrib.ttf",
    ]
    for path in candidates:
        if path.exists():
            try:
                return ImageFont.truetype(str(path), size)
            except Exception:
                pass
    return ImageFont.load_default()


def _create_gradient_squircle(
    size: int,
    c1: Tuple[int, int, int],
    c2: Tuple[int, int, int],
    margin: int = 18,
    radius: int = 112,
) -> Image.Image:
    """Buat dasar squircle gradien diagonal halus bergaya Fluent Windows 11."""
    # Buat gradien cepat lewat gambar kecil lalu resize BILINEAR (sangat cepat & halus)
    grad_small = Image.new("RGB", (64, 64))
    px = grad_small.load()
    for y in range(64):
        for x in range(64):
            t = (x * 0.55 + y * 0.45) / 63.0
            r = int(c1[0] + (c2[0] - c1[0]) * t)
            g = int(c1[1] + (c2[1] - c1[1]) * t)
            b = int(c1[2] + (c2[2] - c1[2]) * t)
            px[x, y] = (r, g, b)
    grad = grad_small.resize((size, size), Image.Resampling.BILINEAR).convert("RGBA")

    # Mask squircle rounded rectangle
    mask = Image.new("L", (size, size), 0)
    mdraw = ImageDraw.Draw(mask)
    mdraw.rounded_rectangle(
        [margin, margin, size - margin, size - margin],
        radius=radius,
        fill=255,
    )

    out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    out.paste(grad, (0, 0), mask)

    # Kilau lembut tipis di pinggir atas agar terlihat tajam di taskbar gelap maupun terang
    overlay = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    odraw = ImageDraw.Draw(overlay)
    odraw.rounded_rectangle(
        [margin + 2, margin + 2, size - margin - 2, size - margin - 2],
        radius=radius - 2,
        outline=(255, 255, 255, 48),
        width=6,
    )
    return Image.alpha_composite(out, overlay)


def _draw_four_point_star(draw: ImageDraw.ImageDraw, cx: float, cy: float, r_outer: float, r_inner: float, fill) -> None:
    pts = []
    for i in range(8):
        ang = math.radians(i * 45 - 90)
        r = r_outer if i % 2 == 0 else r_inner
        pts.append((cx + r * math.cos(ang), cy + r * math.sin(ang)))
    draw.polygon(pts, fill=fill)


def _draw_centered_text(
    img: Image.Image,
    text: str,
    fill: Tuple[int, int, int],
    font_size: int,
    dy: int = 0,
    dx: int = 0,
) -> None:
    draw = ImageDraw.Draw(img)
    font = _load_bold_font(font_size)
    bbox = draw.textbbox((0, 0), text, font=font)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    x = (img.width - tw) / 2 - bbox[0] + dx
    y = (img.height - th) / 2 - bbox[1] + dy
    draw.text((x, y), text, font=font, fill=fill + (255,))


def _draw_brand_emblem(img: Image.Image, brand_key: str, fg: Tuple[int, int, int], label: str) -> Image.Image:
    S = img.width  # 512
    draw = ImageDraw.Draw(img)
    fg_a = fg + (255,)

    if brand_key == "samsung":
        # Elips miring khas Samsung + monogram S tegas + bintang kecil Galaxy
        oval_layer = Image.new("RGBA", (S, S), (0, 0, 0, 0))
        od = ImageDraw.Draw(oval_layer)
        od.ellipse([66, 138, S - 66, S - 138], outline=(255, 255, 255, 115), width=18)
        oval_layer = oval_layer.rotate(12, resample=Image.Resampling.BICUBIC, center=(S / 2, S / 2))
        img = Image.alpha_composite(img, oval_layer)
        draw = ImageDraw.Draw(img)
        _draw_centered_text(img, "S", fg, font_size=260, dy=-6)
        _draw_four_point_star(draw, S * 0.74, S * 0.25, r_outer=36, r_inner=11, fill=(147, 197, 253, 255))
        return img

    if brand_key == "xiaomi":
        # Monogram geometris autentik "mi" (m sudut kanan atas membulat + garis tengah + i)
        # Batang kiri & atas-kanan huruf "m"
        w_stroke = 38
        top = 152
        bot = 362
        left_m = 104
        right_m = 316
        # Garis kiri m
        draw.rounded_rectangle([left_m, top, left_m + w_stroke, bot], radius=6, fill=fg_a)
        # Garis atas m (lurus kiri, lengkung kanan)
        draw.rounded_rectangle([left_m, top, right_m, top + w_stroke], radius=16, fill=fg_a)
        # Garis kanan m (membulat di kanan atas)
        draw.pieslice([right_m - 88, top, right_m, top + 88], 270, 360, fill=fg_a)
        draw.rectangle([right_m - w_stroke, top + 40, right_m, bot], fill=fg_a)
        # Batang tengah m
        mid_x = (left_m + right_m - w_stroke) // 2
        draw.rounded_rectangle([mid_x, top + 66, mid_x + w_stroke, bot], radius=6, fill=fg_a)
        # Huruf "i" di kanan
        ix = 360
        draw.rounded_rectangle([ix, top, ix + w_stroke, bot], radius=6, fill=fg_a)
        return img

    if brand_key == "oppo":
        # Cincin oval lebar khas OPPO
        draw.rounded_rectangle([96, 154, S - 96, S - 154], radius=102, outline=fg_a, width=42)
        return img

    if brand_key == "google":
        # Logo Google "G" 4-warna autentik
        box = [110, 110, S - 110, S - 110]
        w_arc = 52
        # Biru (kanan-bawah ke kanan)
        draw.arc(box, start=-10, end=52, fill=(66, 133, 244, 255), width=w_arc)
        # Hijau (bawah ke kiri-bawah)
        draw.arc(box, start=48, end=155, fill=(52, 168, 83, 255), width=w_arc)
        # Kuning (kiri)
        draw.arc(box, start=150, end=215, fill=(251, 188, 5, 255), width=w_arc)
        # Merah (atas)
        draw.arc(box, start=210, end=318, fill=(234, 67, 53, 255), width=w_arc)
        # Palang horizontal biru G
        draw.rectangle([258, 232, S - 110, 282], fill=(66, 133, 244, 255))
        return img

    if brand_key == "oneplus":
        # Bingkai kotak dengan sudut kanan atas terbuka untuk simbol '+' dan angka '1' di tengah
        l, t, r, b = 114, 130, 382, 398
        st = 26
        # Garis kiri, bawah, dan sebagian atas + kanan
        draw.rectangle([l, t, l + st, b], fill=fg_a)
        draw.rectangle([l, b - st, r, b], fill=fg_a)
        draw.rectangle([l, t, r - 66, t + st], fill=fg_a)
        draw.rectangle([r - st, t + 66, r, b], fill=fg_a)
        # Simbol '+' di pojok kanan atas
        px, py = r - 14, t + 14
        draw.rectangle([px - 44, py - 12, px + 44, py + 12], fill=fg_a)
        draw.rectangle([px - 12, py - 44, px + 12, py + 44], fill=fg_a)
        # Angka '1' di tengah bingkai
        _draw_centered_text(img, "1", fg, font_size=185, dx=-8, dy=10)
        return img

    if brand_key == "nothing":
        # Matriks titik (dot-matrix) khas Nothing membentuk huruf 'N' + titik aksen merah
        grid_n = [
            (0, 0), (0, 1), (0, 2), (0, 3), (0, 4),
            (1, 1), (2, 2), (3, 3),
            (4, 0), (4, 1), (4, 2), (4, 3), (4, 4),
        ]
        step = 56
        ox = (S - 4 * step) / 2
        oy = (S - 4 * step) / 2
        rad = 19
        for gx, gy in grid_n:
            cx, cy = ox + gx * step, oy + gy * step
            col = (239, 68, 68, 255) if (gx == 4 and gy == 0) else fg_a
            draw.ellipse([cx - rad, cy - rad, cx + rad, cy + rad], fill=col)
        return img

    if brand_key == "vivo":
        # Chevron geometris V tajam khas vivo
        pts = [
            (120, 146), (186, 146), (256, 314), (326, 146), (392, 146),
            (286, 380), (226, 380),
        ]
        draw.polygon(pts, fill=fg_a)
        return img

    if brand_key == "infinix":
        # Geometris X dinamis khas Infinix
        draw.line([(132, 134), (380, 378)], fill=fg_a, width=48)
        draw.line([(380, 134), (132, 378)], fill=fg_a, width=48)
        # Aksen sudut tajam
        draw.ellipse([108, 110, 156, 158], fill=fg_a)
        draw.ellipse([356, 110, 404, 158], fill=fg_a)
        draw.ellipse([108, 354, 156, 402], fill=fg_a)
        draw.ellipse([356, 354, 404, 402], fill=fg_a)
        return img

    if brand_key == "android":
        # Kepala robot Android (Bugdroid) autentik vektor
        # Antena kiri & kanan
        draw.line([(186, 198), (148, 132)], fill=fg_a, width=22)
        draw.line([(326, 198), (364, 132)], fill=fg_a, width=22)
        draw.ellipse([137, 121, 159, 143], fill=fg_a)
        draw.ellipse([353, 121, 375, 143], fill=fg_a)
        # Kubah kepala setengah lingkaran
        draw.pieslice([104, 174, 408, 478], start=180, end=360, fill=fg_a)
        draw.rounded_rectangle([104, 318, 408, 342], radius=10, fill=fg_a)
        # Mata (warna latar hijau agar kontras bersih)
        eye_col = (21, 128, 61, 255)
        draw.ellipse([178, 246, 214, 282], fill=eye_col)
        draw.ellipse([298, 246, 334, 282], fill=eye_col)
        return img

    # Merek lain (Redmi, POCO, Realme, iQOO, ROG, ASUS, TECNO, itel, Huawei, Honor, Motorola, Sony, Nokia)
    if len(label) >= 3:
        fsize = 148
    elif len(label) == 2:
        fsize = 205
    else:
        fsize = 270
    _draw_centered_text(img, label, fg, font_size=fsize, dy=-6)
    return img


def render_brand_icon_image(brand_key: str, size: int = 512) -> Image.Image:
    key = brand_key if brand_key in BRAND_STYLES else "android"
    c1, c2, fg, label = BRAND_STYLES[key]
    base = _create_gradient_squircle(512, c1, c2)
    base = _draw_brand_emblem(base, key, fg, label)
    if size != 512:
        return base.resize((size, size), Image.Resampling.LANCZOS)
    return base


def get_brand_icon_paths(brand_key: str) -> Tuple[Path, Path]:
    """Kembalikan (ico_path, png_path) untuk merek tertentu; generate atomik + thread-safe ke cache lokal."""
    key = brand_key if brand_key in BRAND_STYLES else "android"
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    ico_path = CACHE_DIR / f"airdeck_phone_{key}.ico"
    png_path = CACHE_DIR / f"airdeck_phone_{key}.png"

    def _valid(p: Path) -> bool:
        try:
            return p.is_file() and p.stat().st_size > 0
        except OSError:
            return False

    if _valid(ico_path) and _valid(png_path):
        return ico_path, png_path

    with _ICON_IO_LOCK:
        if _valid(ico_path) and _valid(png_path):
            return ico_path, png_path
        master = render_brand_icon_image(key, size=512)
        tag = uuid.uuid4().hex[:8]
        tmp_png = CACHE_DIR / f".airdeck_phone_{key}_{tag}.png.tmp"
        tmp_ico = CACHE_DIR / f".airdeck_phone_{key}_{tag}.ico.tmp"
        try:
            master.resize((128, 128), Image.Resampling.LANCZOS).save(tmp_png, format="PNG")
            master.save(
                tmp_ico,
                format="ICO",
                sizes=[(256, 256), (64, 64), (48, 48), (32, 32), (24, 24), (16, 16)],
            )
            os.replace(tmp_png, png_path)
            os.replace(tmp_ico, ico_path)
        finally:
            for tmp in (tmp_png, tmp_ico):
                try:
                    if tmp.exists():
                        tmp.unlink()
                except OSError:
                    pass
    return ico_path, png_path
