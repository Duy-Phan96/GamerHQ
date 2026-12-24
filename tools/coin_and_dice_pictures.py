"""Draw the Coin & Dice pictures (data/coin_and_dice/*.webp). Developer tool, not used by the bot.

    python -m tools.coin_and_dice_pictures --browser /path/to/chromium

Needs a Chromium for rendering and Pillow for the WebP files; neither is a bot requirement.
"""
import argparse
import subprocess
import tempfile
from pathlib import Path

from services.coin_and_dice import PICTURES
from tools.monster_cards import INK, oval, path, tag

SIZE = 240
PIPS = {1: [(0, 0)], 2: [(-1, -1), (1, 1)], 3: [(-1, -1), (0, 0), (1, 1)],
        4: [(-1, -1), (1, -1), (-1, 1), (1, 1)], 5: [(-1, -1), (1, -1), (0, 0), (-1, 1), (1, 1)],
        6: [(-1, -1), (-1, 0), (-1, 1), (1, -1), (1, 0), (1, 1)]}
# (face, edge, pips, tilt); the second die differs, so both numbers are easy to tell apart.
DICE = {'a': ('#fdfbf5', '#cbc4b4', INK, -7), 'b': ('#e5484d', '#96262b', '#fff', 8)}


def coin(motif):
    ridges = ''.join(f'<rect x="117" y="13" width="6" height="12" fill="#b9780f" transform="rotate({turn} 120 114)"/>'
                     for turn in range(0, 360, 12))
    return (oval(120, 126, 104, 104, '#9a620b') + oval(120, 114, 104, 104, '#f4b42c') + ridges
            + oval(120, 114, 82, 82, '#ffd35c', 5) + path('M62,92 A64,64 0 0 1 98,55', line=9, stroke='#fff3c4') + motif)


def heads():
    """A player with a headset."""
    return coin(
        path('M72,118 A48,50 0 0 1 168,118', line=20) + path('M72,118 A48,50 0 0 1 168,118', line=9, stroke='#6558d6')
        + oval(120, 122, 41, 43, '#ffe9b0') + tag('ellipse', cx=105, cy=116, rx=5.5, ry=8, fill=INK)
        + tag('ellipse', cx=135, cy=116, rx=5.5, ry=8, fill=INK) + path('M103,136 Q120,153 137,136', line=6)
        + tag('rect', x=62, y=103, width=22, height=38, rx=10, fill='#6558d6', stroke=INK, stroke_width=6)
        + tag('rect', x=156, y=103, width=22, height=38, rx=10, fill='#6558d6', stroke=INK, stroke_width=6)
        + path('M73,144 Q76,172 104,170', line=6) + oval(110, 169, 8, 6, '#6558d6', 5))


def tails():
    """The number side."""
    return coin(path('M97,86 L128,62 V152 M100,154 H156', line=32) + path('M97,86 L128,62 V152 M100,154 H156', line=18, stroke='#e07b12'))


def die(value, look):
    face, edge, pip, tilt = DICE[look]
    dots = ''.join(tag('circle', cx=120 + x * 43, cy=108 + y * 43, r=15, fill=pip) for x, y in PIPS[value])
    return (f'<g transform="rotate({tilt} 120 120)">'
            + tag('rect', x=36, y=40, width=168, height=168, rx=34, fill=edge, stroke=INK, stroke_width=7)
            + tag('rect', x=36, y=24, width=168, height=168, rx=34, fill=face, stroke=INK, stroke_width=7) + dots + '</g>')


def main():
    from PIL import Image
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--browser', default='chromium')
    browser = parser.parse_args().browser
    drawings = {'heads': heads(), 'tails': tails()}
    drawings |= {f'{look}{value}': die(value, look) for look in DICE for value in PIPS}
    with tempfile.TemporaryDirectory() as folder:
        page, shot = Path(folder) / 'sheet.html', Path(folder) / 'sheet.png'
        page.write_text('<!doctype html><style>body{margin:0;font-size:0;white-space:nowrap}</style>' + ''.join(
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{SIZE}" height="{SIZE}">{drawing}</svg>'
            for drawing in drawings.values()), encoding='utf-8')
        subprocess.run([browser, '--headless', '--no-sandbox', '--hide-scrollbars', '--default-background-color=00000000',
                        f'--screenshot={shot}', f'--window-size={SIZE * len(drawings)},{SIZE}', page.as_uri()],
                       check=True, capture_output=True)
        with Image.open(shot) as sheet:
            sheet = sheet.convert('RGBA')
            parts = {key: sheet.crop((SIZE * i, 0, SIZE * (i + 1), SIZE)) for i, key in enumerate(drawings)}
    PICTURES.mkdir(parents=True, exist_ok=True)

    def save(image, name):
        image.save(PICTURES / f'{name}.webp', quality=90, method=6)
    for side in ('heads', 'tails'):
        save(parts[side], side)
    for first in PIPS:
        save(parts[f'a{first}'], f'die-{first}')
        for second in PIPS:
            pair = Image.new('RGBA', (SIZE * 2, SIZE))
            pair.paste(parts[f'a{first}'], (0, 0))
            pair.paste(parts[f'b{second}'], (SIZE, 0))
            save(pair, f'dice-{first}-{second}')


if __name__ == '__main__':
    main()
