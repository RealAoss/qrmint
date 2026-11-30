"""Draw the app icon and write qrmint.ico, qrmint.icns and qrmint.png.

Needs Pillow (only to regenerate the icons; the app does not use it):
    pip install pillow && python packaging/make_icon.py
"""
import os

from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
INDIGO, WHITE, MINT = (79, 70, 229, 255), (255, 255, 255, 255), (110, 231, 183, 255)

# a stylised 7 x 7 grid of data modules between the three finder patterns
DOTS = ["0101100", "1011010", "0110111", "1101001", "0010110", "1011101", "0110010"]


def draw(size: int = 1024) -> Image.Image:
    s = size / 1024
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([64 * s, 64 * s, 960 * s, 960 * s], radius=220 * s, fill=INDIGO)

    def finder(x, y):
        d.rounded_rectangle([x * s, y * s, (x + 250) * s, (y + 250) * s], radius=48 * s, fill=WHITE)
        d.rounded_rectangle([(x + 40) * s, (y + 40) * s, (x + 210) * s, (y + 210) * s], radius=26 * s, fill=INDIGO)
        d.rounded_rectangle([(x + 80) * s, (y + 80) * s, (x + 170) * s, (y + 170) * s], radius=16 * s, fill=WHITE)

    finder(180, 180)
    finder(594, 180)
    finder(180, 594)
    m = 40  # module size
    for r, row in enumerate(DOTS):
        for c, bit in enumerate(row):
            if bit == "1":
                x, y = 560 + c * m, 560 + r * m
                d.rounded_rectangle([x * s, y * s, (x + m - 6) * s, (y + m - 6) * s], radius=8 * s,
                                    fill=MINT)
    return img


if __name__ == "__main__":
    big = draw(1024)
    big.save(os.path.join(HERE, "qrmint.png"))
    big.save(os.path.join(HERE, "qrmint.ico"), sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    big.save(os.path.join(HERE, "qrmint.icns"))
    print("icons written")
