"""Draw data/support/electricity-offer.webp. Developer tool, not used by the bot.

Needs Pillow and the Inter font: python tools/electricity_picture.py
"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

SIZE, SCALE = (1200, 420), 2
FONTS = Path('/usr/share/fonts/opentype/inter')
TARGET = Path(__file__).resolve().parents[1] / 'data' / 'support' / 'electricity-offer.webp'
BOLT = [(0.62, 0.0), (0.12, 0.56), (0.46, 0.56), (0.34, 1.0), (0.88, 0.40), (0.53, 0.40)]


def font(name, size):
    return ImageFont.truetype(str(FONTS / f'{name}.otf'), size * SCALE)


def draw():
    width, height = (value * SCALE for value in SIZE)
    picture = Image.new('RGB', (width, height))
    pen = ImageDraw.Draw(picture)
    for y in range(height):
        part = y / height
        pen.line([(0, y), (width, y)], fill=(int(24 + 16 * part), int(20 + 8 * part), int(56 + 44 * part)))
    left, top, bolt_width, bolt_height = 900 * SCALE, 50 * SCALE, 230 * SCALE, 320 * SCALE
    bolt = [(left + x * bolt_width, top + y * bolt_height) for x, y in BOLT]
    glow = Image.new('RGBA', (width, height), (0, 0, 0, 0))
    ImageDraw.Draw(glow).polygon(bolt, fill=(255, 190, 40, 210))
    picture.paste(glow.filter(ImageFilter.GaussianBlur(38 * SCALE)), (0, 0), glow.filter(ImageFilter.GaussianBlur(38 * SCALE)))
    pen = ImageDraw.Draw(picture)
    pen.polygon(bolt, fill=(255, 205, 64))
    x = 64 * SCALE
    pen.rounded_rectangle([x, 62 * SCALE, x + 176 * SCALE, 104 * SCALE], 21 * SCALE, fill=(255, 205, 64))
    pen.text((x + 88 * SCALE, 83 * SCALE), 'GERMANY', font=font('Inter-Bold', 22), fill=(30, 24, 62), anchor='mm')
    pen.rounded_rectangle([x + 192 * SCALE, 62 * SCALE, x + 500 * SCALE, 104 * SCALE], 21 * SCALE, fill=(74, 222, 128))
    pen.text((x + 346 * SCALE, 83 * SCALE), '+ 10 € GIFT VOUCHER', font=font('Inter-Bold', 22), fill=(16, 44, 30), anchor='mm')
    pen.text((x, 130 * SCALE), 'Up to 5 better', font=font('Inter-ExtraBold', 82), fill='white')
    pen.text((x, 222 * SCALE), 'electricity offers', font=font('Inter-ExtraBold', 82), fill='white')
    pen.text((x, 336 * SCALE), 'Send us your contract. You decide.', font=font('Inter-SemiBold', 32), fill=(206, 200, 240))
    return picture.resize(SIZE, Image.LANCZOS)


if __name__ == '__main__':
    draw().save(TARGET, 'WEBP', quality=88, method=6)
