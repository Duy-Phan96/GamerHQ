"""Draw data/support/welcome-gamerhq.webp. Developer tool, not used by the bot.

Needs Pillow, the Inter font and the GamerHQ logo (512 px, as on https://gamerhq.app/icon.png):
python tools/welcome_picture.py icon.png
"""
import sys
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

SIZE, SCALE = (1200, 400), 2
FONTS = Path('/usr/share/fonts/opentype/inter')
TARGET = Path(__file__).resolve().parents[1] / 'data' / 'support' / 'welcome-gamerhq.webp'
CYAN, BLUE, PURPLE, WINDOW = (34, 224, 255), (70, 110, 255), (190, 70, 255), (247, 197, 68)
# left edge, width, height of the houses at the bottom
HOUSES = ((384, 104, 70), (498, 92, 92), (600, 110, 64), (720, 96, 84), (826, 108, 72), (944, 92, 94))


def font(name, size):
    return ImageFont.truetype(str(FONTS / f'{name}.otf'), size * SCALE)


def scaled(points):
    return [(x * SCALE, y * SCALE) for x, y in points]


def gradient(size):
    """Cyan over blue to purple, from left to right like the headset in the logo."""
    row = Image.new('RGB', (size[0], 1))
    for x in range(size[0]):
        part = 2 * x / size[0]
        start, end = (CYAN, BLUE) if part < 1 else (BLUE, PURPLE)
        row.putpixel((x, 0), tuple(int(a + (b - a) * (part % 1)) for a, b in zip(start, end)))
    return row.resize(size)


def draw(logo):
    size = tuple(value * SCALE for value in SIZE)
    logo = logo.convert('RGB')
    # The background of the logo, so that its square does not show.
    picture, colours = Image.new('RGB', size, logo.getpixel((8, 8))), gradient(size)

    houses = ImageDraw.Draw(picture)
    roofs = Image.new('L', size)
    for left, width, height in HOUSES:
        top, middle = 372 - height, left + width / 2
        houses.polygon(scaled([(left, 372), (left, top + 30), (middle, top), (left + width, top + 30),
                               (left + width, 372)]), fill=(12, 24, 62))
        ImageDraw.Draw(roofs).line(scaled([(left, top + 30), (middle, top), (left + width, top + 30)]),
                                   fill=150, width=3 * SCALE, joint='curve')
        for number, x in enumerate((middle - 21, middle + 7)):
            lit = (left // 2 + number) % 3 != 0
            houses.rounded_rectangle([x * SCALE, (top + 38) * SCALE, (x + 14) * SCALE, (top + 52) * SCALE],
                                     3 * SCALE, fill=WINDOW if lit else (34, 56, 120))
    picture.paste(colours, (0, 0), roofs)

    lines = Image.new('L', size)
    pen = ImageDraw.Draw(lines)
    frame = [(60, 28), (1112, 28), (1172, 88), (1172, 312), (1112, 372), (60, 372), (28, 340), (28, 60), (60, 28)]
    pen.line(scaled(frame), fill=255, width=4 * SCALE, joint='curve')
    pen.line(scaled([(358, 84), (358, 316)]), fill=200, width=3 * SCALE)
    for x in (1010, 1034, 1058):
        pen.polygon(scaled([(x + 14, 48), (x + 28, 48), (x + 14, 70), (x, 70)]), fill=255)
    glow = lines.filter(ImageFilter.GaussianBlur(12 * SCALE)).point(lambda value: min(255, value * 2))
    picture.paste(colours, (0, 0), glow)
    picture.paste(colours, (0, 0), lines)

    edge = 264 * SCALE
    mark = logo.resize((edge, edge), Image.LANCZOS)
    spot = Image.new('RGB', size, (0, 0, 0))
    spot.paste(mark, (62 * SCALE, 68 * SCALE))
    picture = ImageChops.lighter(picture, spot)

    text = Image.new('L', size)
    ImageDraw.Draw(text).text((398 * SCALE, 128 * SCALE), 'GamerHQ', font=font('InterDisplay-BlackItalic', 128), fill=255)
    picture.paste(colours, (0, 0), text.filter(ImageFilter.GaussianBlur(14 * SCALE)).point(lambda value: value // 2))
    bright = Image.blend(colours, Image.new('RGB', size, 'white'), 0.18)
    picture.paste(bright, (0, 0), text)
    ImageDraw.Draw(picture).text((402 * SCALE, 70 * SCALE), 'Welcome to', font=font('InterDisplay-ExtraBoldItalic', 64), fill='white')
    return picture.resize(SIZE, Image.LANCZOS)


if __name__ == '__main__':
    draw(Image.open(sys.argv[1])).save(TARGET, 'WEBP', quality=90, method=6)
