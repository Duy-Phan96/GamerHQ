"""Draw data/support/welcome-gamerhq.webp. Developer tool, not used by the bot.

The street of the website at night: most windows are dark, the house of the new member is lit.
Needs Pillow, the Inter font and the GamerHQ logo (512 px, as on https://gamerhq.app/icon.png):
python tools/welcome_picture.py icon.png
"""
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

SIZE, SCALE = (1200, 420), 2
FONTS = Path('/usr/share/fonts/opentype/inter')
TARGET = Path(__file__).resolve().parents[1] / 'data' / 'support' / 'welcome-gamerhq.webp'
# The colours of https://gamerhq.app
SKY, BACK, FRONT, DARK, LIGHT = (26, 49, 90), (33, 63, 111), (12, 29, 54), (39, 71, 128), (247, 197, 68)
ROOF_LEFT, ROOF_RIGHT = (92, 190, 240), (168, 132, 238)
BEHIND = ((-40, 150, 150), (130, 130, 190), (300, 150, 140), (478, 140, 120), (640, 160, 200), (820, 140, 160),
          (980, 150, 210), (1120, 140, 150))
STREET = ((-30, 170, 110), (152, 150, 132), (314, 180, 100), (506, 150, 122), (668, 92, 84), (1090, 190, 116))
HOME = (770, 300, 250)


def font(name, size):
    return ImageFont.truetype(str(FONTS / f'{name}.otf'), size * SCALE)


def scaled(points):
    return [(x * SCALE, y * SCALE) for x, y in points]


def outline(left, width, height):
    """Left eave, ridge and right eave of a house that stands on the lower edge."""
    top = SIZE[1] - height
    return (left, top + width * 0.36), (left + width / 2, top), (left + width, top + width * 0.36)


def house(pen, left, width, height, fill):
    eave, ridge, end = outline(left, width, height)
    pen.polygon(scaled([(left, SIZE[1]), eave, ridge, end, (left + width, SIZE[1])]), fill=fill)


def roof(pen, left, width, height, thick=5):
    part = min(max((left + width / 2) / SIZE[0], 0), 1)
    colour = tuple(int(a + (b - a) * part) for a, b in zip(ROOF_LEFT, ROOF_RIGHT))
    points = scaled(outline(left, width, height))
    pen.line(points, fill=colour, width=thick * SCALE, joint='curve')
    for x, y in (points[0], points[2]):
        radius = thick * SCALE / 2
        pen.ellipse([x - radius, y - radius, x + radius, y + radius], fill=colour)


def window(pen, x, y, edge, fill):
    pen.rounded_rectangle([x * SCALE, y * SCALE, (x + edge) * SCALE, (y + edge) * SCALE], edge * SCALE // 5, fill=fill)


def draw(logo):
    size = tuple(value * SCALE for value in SIZE)
    picture = Image.new('RGB', size, SKY)
    pen = ImageDraw.Draw(picture)
    for left, width, height in BEHIND:
        house(pen, left, width, height, BACK)
    for left, width, height in STREET:
        house(pen, left, width, height, FRONT)
        roof(pen, left, width, height)
        y = SIZE[1] - height + width * 0.36 + 12
        for x in (left + width * 0.28 - 11, left + width * 0.72 - 11):
            window(pen, x, y, 22, DARK)

    left, width, height = HOME
    middle, bottom = left + width / 2, SIZE[1]
    panes = [(middle + x, bottom - 138 + y) for y in (0, 52) for x in (-50, 2)]
    # The light from the window falls on sky and street.
    glow = Image.new('L', size)
    ImageDraw.Draw(glow).ellipse(scaled([(middle - 230, bottom - 290), (middle + 230, bottom + 110)]), fill=120)
    picture.paste(LIGHT, (0, 0), glow.filter(ImageFilter.GaussianBlur(70 * SCALE)))
    pen = ImageDraw.Draw(picture)
    house(pen, left, width, height, FRONT)
    roof(pen, left, width, height, 9)
    near = Image.new('L', size)
    for x, y in panes:
        window(ImageDraw.Draw(near), x, y, 48, 255)
    picture.paste(LIGHT, (0, 0), near.filter(ImageFilter.GaussianBlur(16 * SCALE)))
    pen = ImageDraw.Draw(picture)
    for x, y in panes:
        window(pen, x, y, 48, LIGHT)

    edge = 104 * SCALE
    mark = Image.new('L', (edge, edge))
    ImageDraw.Draw(mark).ellipse([0, 0, edge - 1, edge - 1], fill=255)
    picture.paste(logo.convert('RGB').resize((edge, edge), Image.LANCZOS), (64 * SCALE, 118 * SCALE), mark)
    pen.text((62 * SCALE, 72 * SCALE), 'Welcome to', font=font('InterDisplay-SemiBold', 50), fill='white', anchor='lm')
    pen.text((190 * SCALE, 168 * SCALE), 'GamerHQ', font=font('InterDisplay-Bold', 108), fill='white', anchor='lm')
    return picture.resize(SIZE, Image.LANCZOS)


if __name__ == '__main__':
    draw(Image.open(sys.argv[1])).save(TARGET, 'WEBP', quality=90, method=6)
