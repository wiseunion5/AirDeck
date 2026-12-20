"""Generate custom high-res app icon (assets/airdeck.ico & assets/airdeck.png) for AirDeck."""

from pathlib import Path
from PIL import Image, ImageDraw

BASE_DIR = Path(__file__).resolve().parent
ASSETS_DIR = BASE_DIR / "assets"
ASSETS_DIR.mkdir(exist_ok=True)


def create_app_icon(dot_color=(16, 185, 129, 255)) -> Image.Image:
    size = 512
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Rounded square gradient background (deep navy -> electric indigo/cyan)
    for y in range(size):
        t = y / (size - 1)
        r = int(11 + t * (23 - 11))
        g = int(17 + t * (37 - 17))
        b = int(32 + t * (84 - 32))
        draw.line([(0, y), (size, y)], fill=(r, g, b, 255))

    mask = Image.new("L", (size, size), 0)
    mdraw = ImageDraw.Draw(mask)
    mdraw.rounded_rectangle([16, 16, size - 16, size - 16], radius=110, fill=255)
    img.putalpha(mask)

    draw = ImageDraw.Draw(img)
    # Subtle glowing outer border
    draw.rounded_rectangle([20, 20, size - 20, size - 20], radius=106, outline=(56, 189, 248, 130), width=8)

    # Back virtual phone silhouette (cyan glow)
    draw.rounded_rectangle([108, 92, 304, 396], radius=34, fill=(14, 116, 144, 150), outline=(56, 189, 248, 220), width=8)
    # Front physical phone silhouette (sleek obsidian + bright blue rim)
    draw.rounded_rectangle([204, 124, 404, 428], radius=34, fill=(15, 23, 42, 245), outline=(96, 165, 250, 255), width=10)
    # Inner screen highlight on front phone
    draw.rounded_rectangle([226, 162, 382, 386], radius=18, fill=(30, 58, 138, 210))
    # Top speaker pill
    draw.rounded_rectangle([276, 140, 332, 150], radius=5, fill=(148, 163, 184, 220))
    # Bottom home indicator
    draw.rounded_rectangle([272, 402, 336, 412], radius=5, fill=(148, 163, 184, 220))

    # Sync / Mirror wave badge in center
    draw.ellipse([172, 224, 244, 296], fill=(37, 99, 235, 255), outline=(255, 255, 255, 230), width=6)
    draw.polygon([(198, 244), (226, 260), (198, 276)], fill=(255, 255, 255, 255))

    # Live status dot (top-right corner)
    draw.ellipse([364, 62, 434, 132], fill=dot_color, outline=(15, 23, 42, 255), width=10)
    return img


if __name__ == "__main__":
    base_img = create_app_icon()
    png_path = ASSETS_DIR / "airdeck.png"
    ico_path = ASSETS_DIR / "airdeck.ico"
    base_img.save(png_path, format="PNG")
    base_img.save(
        ico_path,
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    print(f"ICON_CREATED: {ico_path}")
