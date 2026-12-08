"""Tạo assets/icon.png + assets/icon.ico từ assets/icon_source.png (ảnh gốc, có thể còn viền đen/góc bo).
Dùng: python scripts/make_icon.py   (cần Pillow). Muốn đổi icon: thay assets/icon_source.png rồi chạy lại."""
import pathlib

from PIL import Image, ImageDraw

ROOT = pathlib.Path(__file__).resolve().parent.parent
SRC = ROOT / "assets" / "icon_source.png"
CROP = (42, 8, 618, 584)      # vùng icon thật trong ảnh gốc (bỏ viền đen / góc bo của ảnh chụp)
SIZE, RADIUS = 512, 0.20      # RADIUS: bo góc theo tỉ lệ cạnh


def build():
    im = Image.open(SRC).convert("RGB").crop(CROP).resize((SIZE, SIZE), Image.LANCZOS)
    k = 4                                              # vẽ mask lớn gấp 4 rồi thu nhỏ để mép bo mượt
    mask = Image.new("L", (SIZE * k, SIZE * k), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, SIZE * k - 1, SIZE * k - 1), int(SIZE * k * RADIUS), fill=255)
    out = im.convert("RGBA")
    out.putalpha(mask.resize((SIZE, SIZE), Image.LANCZOS))
    out.save(ROOT / "assets" / "icon.png")
    out.save(ROOT / "assets" / "icon.ico", sizes=[(s, s) for s in (16, 24, 32, 48, 64, 128, 256)])
    print("OK: assets/icon.png + assets/icon.ico")


if __name__ == "__main__":
    build()
