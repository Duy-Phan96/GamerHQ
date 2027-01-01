"""Draw the Monster Hunt pictures (data/monsters/*.webp). Developer tool, not used by the bot.

All monsters are our own drawings, made from simple shapes below. To add one: add it to
``services/monster_hunt.MONSTERS``, draw it in ``DRAWINGS`` and run

    python -m tools.monster_cards --browser /path/to/chromium [key ...]

Needs a Chromium for rendering and Pillow for the WebP file; neither is a bot requirement.
"""
import argparse
import math
import random
import subprocess
import tempfile
from pathlib import Path

from services.monster_hunt import MONSTERS, PICTURES

WIDTH, HEIGHT = 800, 450
INK = '#1d1b2e'
# rank: (light, dark, badge)
COLOURS = {
    'F': ('#9fb3a5', '#4c5f57', '#6f8579'), 'E': ('#8fd6a0', '#2f6b4d', '#3f9464'),
    'D': ('#7fd8d0', '#1f6470', '#2c8f97'), 'C': ('#8dc3f5', '#27528f', '#3a7bcb'),
    'B': ('#a9a2f7', '#3d3590', '#6558d6'), 'A': ('#d79bf2', '#5f2a86', '#9a45c9'),
    'S': ('#f79ab9', '#8a1f4d', '#d43a74'), 'SS': ('#ffb27a', '#8f2c14', '#e3561f'),
    'SSS': ('#ffe08a', '#33205c', '#e0a013'),
}


# ---------------------------------------------------------------- shapes

def tag(name, **attributes):
    return f'<{name} ' + ' '.join(f'{k.replace("_", "-")}="{v}"' for k, v in attributes.items()) + '/>'


def oval(x, y, rx, ry, fill, line=6, **more):
    return tag('ellipse', cx=x, cy=y, rx=rx, ry=ry, fill=fill, stroke=INK, stroke_width=line, **more)


def path(d, fill='none', line=6, stroke=INK, **more):
    return tag('path', d=d, fill=fill, stroke=stroke, stroke_width=line, stroke_linejoin='round',
               stroke_linecap='round', **more)


def poly(points, fill, line=6):
    return path('M' + ' L'.join(f'{x},{y}' for x, y in points) + ' Z', fill, line)


def limb(d, fill, width):
    """A thick outlined tube along a path: tails, necks, arms, tentacles."""
    return path(d, line=width + 12) + path(d, line=width, stroke=fill)


def mirror(shape):
    """The same shape on both sides of the middle."""
    return shape + f'<g transform="translate({WIDTH},0) scale(-1,1)">{shape}</g>'


def eye(x, y, r=16, iris=INK, look=(0, 0), angry=False, white='#fff'):
    parts = oval(x, y, r, r, white, 5) + tag('circle', cx=x + look[0], cy=y + look[1], r=r * .55, fill=iris)
    parts += tag('circle', cx=x + look[0] - r * .2, cy=y + look[1] - r * .22, r=r * .17, fill='#fff')
    if angry:
        side = 1 if x < WIDTH / 2 else -1
        parts += path(f'M{x - side * r * 1.2},{y - r * 1.5} L{x + side * r * 1.1},{y - r * .75}', line=8)
    return parts


def eyes(y, gap=34, r=16, x=400, **more):
    return eye(x - gap, y, r, **more) + eye(x + gap, y, r, **more)


def slit(x, y, colour, w=24, h=9, tilt=14):
    side = 1 if x < WIDTH / 2 else -1
    return (f'<g transform="rotate({side * tilt} {x} {y})">' + tag('ellipse', cx=x, cy=y, rx=w * 1.5, ry=h * 2, fill=colour, opacity=.25)
            + tag('ellipse', cx=x, cy=y, rx=w, ry=h, fill=colour) + tag('ellipse', cx=x, cy=y, rx=w * .3, ry=h * .8, fill='#fff') + '</g>')


def smile(x, y, w=26, h=14, line=6):
    return path(f'M{x - w},{y} Q{x},{y + h * 2} {x + w},{y}', line=line)


def maw(x, y, w, h, teeth=5, fill='#5b1430'):
    """An open mouth with teeth along the top."""
    out = path(f'M{x - w},{y} Q{x},{y - h * .3} {x + w},{y} Q{x + w * .8},{y + h} {x},{y + h} Q{x - w * .8},{y + h} {x - w},{y} Z', fill)
    step = 2 * w * .86 / teeth
    for i in range(teeth):
        left = x - w * .86 + i * step
        out += poly([(left, y - 1), (left + step, y - 1), (left + step / 2, y + h * .42)], '#fff', 3)
    return out


def spikes(points, size, fill):
    """Triangles on (x, y, angle) points; angle 0 points up."""
    return ''.join(f'<g transform="translate({x},{y}) rotate({a})">' + poly([(-size * .45, 4), (size * .45, 4), (0, -size)], fill, 5) + '</g>'
                   for x, y, a in points)


def ring(x, y, rx, ry, count, start=-90, end=90):
    """Points along the upper edge of an oval, for spikes."""
    for i in range(count):
        angle = math.radians(start + (end - start) * i / max(1, count - 1))
        yield round(x + rx * math.sin(angle)), round(y - ry * math.cos(angle)), round(math.degrees(angle))


def wing(fill, inner, lift=0, span=1.0):
    """The left wing; mirror() adds the other one."""
    def p(x, y):
        return f'{400 - (400 - x) * span:.0f},{y - lift}'
    return (path(f'M{p(345, 250)} C{p(300, 130)} {p(210, 80)} {p(110, 90)} C{p(130, 130)} {p(125, 160)} {p(105, 200)} '
                 f'C{p(150, 190)} {p(170, 210)} {p(178, 250)} C{p(215, 225)} {p(245, 240)} {p(258, 285)} C{p(290, 260)} {p(320, 270)} {p(345, 300)} Z', fill)
            + path(f'M{p(335, 245)} C{p(280, 160)} {p(210, 115)} {p(130, 100)} M{p(325, 255)} C{p(270, 200)} {p(230, 200)} {p(182, 236)}', stroke=inner, line=6))


def bolt(x, y, s, fill='#ffe45c', turn=0):
    return f'<g transform="translate({x},{y}) rotate({turn}) scale({s})">' + poly([(6, -40), (-22, 6), (-3, 6), (-8, 40), (22, -10), (3, -10)], fill, 5) + '</g>'


def pixels(seed, colours, count=16, box=(210, 90, 590, 370), size=(8, 20)):
    rng = random.Random(seed)
    out = ''
    for _ in range(count):
        w = rng.randint(*size)
        out += tag('rect', x=rng.randint(box[0], box[2]), y=rng.randint(box[1], box[3]), width=w * rng.choice((1, 2)), height=w, fill=rng.choice(colours))
    return out


def flame(x, y, s, outer='#ff7a2f', inner='#ffd75a'):
    shape = 'M0,0 C-34,-8 -30,-46 -10,-62 C-10,-46 2,-44 4,-86 C30,-62 36,-12 0,0 Z'
    return f'<g transform="translate({x},{y}) scale({s})">' + path(shape, outer, 5) + f'<g transform="scale(.5)">{path(shape, inner, 0)}</g></g>'


def star(x, y, r, fill='#fff', opacity=1):
    return tag('path', d=f'M{x},{y - r} Q{x},{y} {x + r},{y} Q{x},{y} {x},{y + r} Q{x},{y} {x - r},{y} Q{x},{y} {x},{y - r}', fill=fill, opacity=opacity)


# ---------------------------------------------------------------- F

def lag_snail():
    spiral = 'M430,250 m0,0 c-4,-22 30,-24 32,2 c2,34 -50,38 -56,0 c-6,-50 66,-64 78,-6 c10,56 -62,84 -100,46'
    return (path('M250,350 C240,300 300,300 330,312 L540,318 C590,322 600,350 570,356 L280,358 C262,358 252,356 250,350 Z', '#d8c08a')
            + limb('M285,325 C270,290 268,270 275,235', '#d8c08a', 34) + limb('M268,232 L250,185', '#d8c08a', 6) + limb('M284,232 L296,182', '#d8c08a', 6)
            + eye(248, 178, 15, look=(-3, 2)) + eye(298, 175, 15, look=(-3, 2)) + smile(268, 262, 11, 6, 5)
            + oval(435, 255, 96, 90, '#7c9ad6') + path(spiral, line=9, stroke='#35508e')
            + ''.join(tag('circle', cx=560 + i * 34, cy=170 - i * 4, r=9, fill='#fff', opacity=1 - i * .28) for i in range(3)))


def crumb_goblin():
    rng = random.Random(4)
    crumbs = ''.join(oval(rng.randint(230, 570), rng.randint(345, 368), rng.randint(6, 12), rng.randint(4, 8), '#e0a860', 4) for _ in range(14))
    return (mirror(poly([(345, 200), (232, 158), (330, 250)], '#7fb069')) + limb('M350,310 L342,352', '#7fb069', 26) + limb('M450,310 L458,352', '#7fb069', 26)
            + oval(400, 300, 72, 54, '#8a5a3b') + oval(400, 222, 84, 68, '#7fb069') + eyes(212, 32, 21, look=(2, 4))
            + path('M362,254 Q400,286 438,254 Z', '#5b1430') + poly([(376, 256), (390, 257), (383, 270)], '#fff', 3) + poly([(410, 257), (424, 256), (417, 270)], '#fff', 3)
            + limb('M335,290 Q310,320 352,318', '#7fb069', 18) + limb('M465,290 Q490,320 448,318', '#7fb069', 18)
            + oval(400, 322, 48, 34, '#e8b46a') + ''.join(tag('circle', cx=x, cy=y, r=6, fill='#6b3d1f') for x, y in ((380, 314), (404, 328), (424, 312), (398, 306))) + crumbs)


def cable_worm():
    body = 'M210,345 C260,250 310,250 340,320 C370,380 430,370 440,290 C448,230 470,190 520,190'
    return (limb(body, '#e57f84', 44) + path(body, line=8, stroke='#f7b9bb', stroke_dasharray='2 26')
            + oval(530, 190, 54, 48, '#e57f84') + eyes(180, 19, 15, x=536, look=(3, 1)) + smile(540, 208, 14, 7, 5)
            + limb('M578,176 L606,166', '#c9ced8', 8) + limb('M582,200 L612,198', '#c9ced8', 8)
            + tag('rect', x=172, y=330, width=42, height=34, rx=8, fill='#3c4052', stroke=INK, stroke_width=6))


# ---------------------------------------------------------------- E

def tilt_toad():
    return ('<g transform="rotate(-9 400 330)">' + mirror(oval(305, 330, 58, 34, '#c4574a')) + oval(400, 285, 125, 84, '#df6b57')
            + oval(400, 322, 84, 44, '#f4c79a') + mirror(oval(340, 205, 34, 34, '#df6b57')) + eyes(203, 60, 23, angry=True)
            + path('M325,275 Q400,240 475,275', line=8) + mirror(tag('circle', cx=300, cy=265, r=9, fill='#a83d35') + tag('circle', cx=322, cy=240, r=6, fill='#a83d35')) + '</g>'
            + mirror(path('M262,165 q-20,-16 -4,-34 q18,-16 0,-36', stroke='#fff', line=8, opacity=.85)))


def spam_bat():
    letter = lambda x, y, t: (f'<g transform="translate({x},{y}) rotate({t})">' + tag('rect', x=-30, y=-20, width=60, height=40, rx=4, fill='#fff', stroke=INK, stroke_width=5)
                              + path('M-30,-18 L0,6 L30,-18', line=5) + '</g>')
    return (mirror(wing('#5d4a86', '#8b76bd', lift=10, span=.95)) + mirror(poly([(352, 178), (340, 100), (392, 158)], '#7a64ab'))
            + oval(400, 225, 72, 72, '#7a64ab') + eyes(212, 27, 20, iris='#b3202c') + smile(400, 248, 24, 10)
            + poly([(384, 257), (396, 260), (389, 274)], '#fff', 3) + poly([(404, 260), (416, 257), (411, 274)], '#fff', 3)
            + mirror(limb('M378,295 L374,318', '#7a64ab', 10)) + letter(400, 340, -6) + letter(215, 335, 16) + letter(590, 330, -14))


def popup_imp():
    window = (tag('rect', x=270, y=200, width=260, height=160, rx=12, fill='#f4f6ff', stroke=INK, stroke_width=7) + path('M270,212 q0,-12 12,-12 h236 q12,0 12,12 v24 h-260 Z', '#5c7cfa')
              + path('M500,208 l18,18 m0,-18 l-18,18', stroke='#fff', line=5) + tag('rect', x=330, y=312, width=140, height=30, rx=15, fill='#ff6b6b', stroke=INK, stroke_width=5)
              + ''.join(tag('rect', x=300, y=y, width=w, height=10, rx=5, fill='#c3cbe6') for y, w in ((256, 200), (278, 150))))
    return (limb('M520,330 C590,330 600,260 570,236', '#d6455d', 12) + poly([(556, 244), (592, 238), (566, 206)], '#d6455d') + window
            + mirror(poly([(352, 118), (330, 62), (380, 100)], '#ffd166')) + oval(400, 160, 74, 62, '#e8566f') + eyes(152, 28, 18, look=(0, 5), angry=True) + maw(400, 182, 30, 22, 4)
            + mirror(oval(318, 206, 20, 14, '#e8566f')))


# ---------------------------------------------------------------- D

def queue_crab():
    claw = (limb('M300,285 C240,280 215,240 222,205', '#e2703a', 22) + path('M222,215 C165,205 165,130 215,115 C205,140 215,150 226,152 C232,140 246,126 262,128 C280,165 262,215 222,215 Z', '#e2703a'))
    legs = ''.join(limb(f'M{310 + i * 10},{318 + i * 6} L{246 + i * 26},{332 + i * 9} L{238 + i * 26},{362}', '#c25a2a', 10) for i in range(3))
    sign = tag('rect', x=338, y=122, width=124, height=62, rx=8, fill='#fff', stroke=INK, stroke_width=6) + f'<text x="400" y="166" font-size="38" font-weight="800" text-anchor="middle" font-family="DejaVu Sans, sans-serif" fill="{INK}">#99</text>'
    return mirror(legs + claw) + limb('M400,250 L400,186', '#8a5a3b', 10) + sign + oval(400, 300, 118, 66, '#f0854c') + mirror(limb('M368,250 L362,226', '#f0854c', 8)) + eyes(220, 40, 19) + smile(400, 304, 30, 10) + mirror(tag('circle', cx=330, cy=288, r=9, fill='#c25a2a'))


def cooldown_golem():
    return (mirror(limb('M306,240 C250,250 240,300 252,330', '#7f8fa3', 46) + oval(252, 334, 34, 28, '#93a4b8') + tag('rect', x=318, y=318, width=58, height=46, rx=12, fill='#7f8fa3', stroke=INK, stroke_width=6))
            + path('M300,210 L340,150 L460,150 L500,210 L488,320 L312,320 Z', '#93a4b8') + path('M345,85 L455,85 L468,155 L332,155 Z', '#a9b8ca')
            + slit(372, 122, '#5ce1ff', 15, 7, 0) + slit(428, 122, '#5ce1ff', 15, 7, 0)
            + oval(400, 236, 52, 52, '#eaf6ff') + path('M400,236 L400,198 A38,38 0 1 1 367,255 Z', '#5ce1ff', 0) + path('M400,236 L400,200 M400,236 L424,250', line=7)
            + path('M318,190 l20,16 l-10,18 M482,280 l-22,-8 l4,-20', line=5) + mirror(poly([(338, 84), (352, 52), (366, 84)], '#d6f4ff', 5) + poly([(372, 84), (382, 60), (394, 84)], '#d6f4ff', 5)))


def rubberband_eel():
    body = 'M190,300 C230,200 290,200 320,280 C350,360 410,350 430,260 C445,190 490,165 545,185'
    ghost = f'<g opacity=".28" transform="translate(-46,18)">{path(body, line=48, stroke="#fff")}</g>'
    return (ghost + limb(body, '#31b7a8', 46) + path(body, stroke='#aef3d6', line=10, transform='translate(0,12)')
            + spikes(((262, 208, -10), (232, 240, -40), (440, 215, -45)), 30, '#ffe45c') + oval(556, 188, 62, 46, '#31b7a8') + eye(562, 174, 17, look=(4, 0))
            + path('M560,206 Q590,214 612,198', line=6) + poly([(578, 208), (590, 208), (585, 222)], '#fff', 3) + bolt(330, 140, .9, turn=12) + bolt(500, 330, .8, turn=-18) + bolt(640, 110, .7))


# ---------------------------------------------------------------- C

def glitch_fox():
    fox = (path('M470,320 C560,340 600,270 560,200 C545,250 520,260 480,262 Z', '#ff8c42') + path('M560,200 C572,222 574,240 566,262 L540,240 Z', '#fff')
           + oval(400, 305, 88, 58, '#ff8c42') + mirror(limb('M362,335 L358,356', '#5a3022', 20)) + mirror(poly([(330, 170), (312, 78), (392, 140)], '#ff8c42') + poly([(337, 150), (328, 108), (366, 138)], '#5a3022', 0))
           + path('M310,180 Q400,90 490,180 Q470,240 400,272 Q330,240 310,180 Z', '#ff8c42') + path('M318,200 Q360,196 400,272 Q440,196 482,200 Q466,244 400,272 Q334,244 318,200 Z', '#fff', 0)
           + slit(362, 186, '#22e6ff', 17, 9) + slit(438, 186, '#ff3fb4', 17, 9) + oval(400, 262, 12, 9, INK, 0))
    shift = lambda dx, colour: f'<g opacity=".55" transform="translate({dx},0)">' + path('M310,180 Q400,90 490,180 Q470,240 400,272 Q330,240 310,180 Z M560,200 C600,270 560,340 470,320', colour, 0) + mirror(poly([(330, 170), (312, 78), (392, 140)], colour, 0)) + '</g>'
    return shift(-20, '#22e6ff') + shift(20, '#ff3fb4') + fox + pixels(8, ['#22e6ff', '#ff3fb4', '#fff'], 22, (230, 90, 560, 350), (6, 13))


def camper_spider():
    legs = ''.join(limb(f'M330,{255 + i * 14} L{236 - i * 4 + i * i * 6},{190 + i * 42} L{196 + i * 24},{330 + i * 11}', '#4b4a5e', 12) for i in range(4))
    tent = path('M292,240 L400,96 L508,240 Z', '#5f8f4e') + path('M400,96 L372,240 L428,240 Z', '#2e4a2a') + path('M400,96 L400,70 L432,80 L400,90', '#ffd166', 5)
    return mirror(legs) + tent + oval(400, 285, 92, 68, '#64627c') + eye(368, 268, 19, iris='#d43a3a') + eye(432, 268, 19, iris='#d43a3a') + eye(338, 250, 10, iris='#d43a3a') + eye(462, 250, 10, iris='#d43a3a') + eye(388, 238, 9, iris='#d43a3a') + eye(412, 238, 9, iris='#d43a3a') + mirror(poly([(376, 314), (392, 312), (386, 340)], '#fff', 5))


def rage_boar():
    return (spikes(ring(400, 265, 134, 92, 9, -75, 75), 44, '#5c2b2b') + mirror(limb('M330,330 L326,356', '#6d3333', 34)) + oval(400, 265, 140, 98, '#a04545')
            + mirror(poly([(318, 190), (282, 128), (352, 165)], '#a04545')) + eyes(232, 58, 19, iris='#d61f1f', angry=True)
            + oval(400, 292, 58, 40, '#e39a92') + mirror(oval(380, 290, 9, 13, '#6d3333', 0)) + mirror(path('M346,318 Q306,316 306,262 Q326,292 356,296 Z', '#fff8e6'))
            + mirror(''.join(tag('circle', cx=250 - i * 26, cy=300 - i * 14, r=18 - i * 4, fill='#fff', opacity=.8 - i * .2) for i in range(3))))


# ---------------------------------------------------------------- B

def crash_wolf():
    crack = 'M400,92 L386,128 L412,150 L392,182'
    return (spikes(ring(400, 205, 98, 96, 11, -125, 125), 58, '#39406b') + path('M262,360 Q270,230 400,226 Q530,230 538,360 Z', '#4a5488') + mirror(poly([(322, 160), (296, 48), (386, 118)], '#5d69a6') + poly([(328, 132), (316, 84), (358, 120)], '#c98bb0', 0))
            + path('M300,178 Q318,104 400,100 Q482,104 500,178 L446,250 L426,304 L374,304 L354,250 Z', '#5d69a6') + path('M354,236 Q400,206 446,236 L426,300 L374,300 Z', '#c8d0f2', 5)
            + slit(350, 186, '#ff4d5e', 22, 9) + slit(450, 186, '#ff4d5e', 22, 9) + oval(400, 240, 20, 14, INK, 0) + maw(400, 270, 34, 40, 5) + path(crack, stroke='#ffe45c', line=7) + pixels(3, ['#ff4d5e', '#ffe45c'], 9, (230, 100, 560, 320), (6, 10)))


def overheat_salamander():
    return (limb('M500,320 C620,340 640,250 590,200', '#e8502e', 34) + flame(588, 206, 1.05) + ''.join(flame(x, y, s) for x, y, s in ((330, 208, .8), (400, 190, 1.05), (470, 208, .8)))
            + mirror(limb('M330,310 L288,352', '#e8502e', 26)) + oval(400, 290, 130, 70, '#f2683c') + oval(400, 322, 84, 34, '#ffd28a') + oval(400, 235, 98, 62, '#f2683c')
            + mirror(oval(334, 205, 28, 28, '#f2683c')) + eyes(204, 64, 19, iris='#8a1c00') + path('M334,250 Q400,290 466,250', line=7)
            + mirror(tag('circle', cx=300, cy=290, r=10, fill='#ffb13d') + tag('circle', cx=322, cy=268, r=6, fill='#ffb13d'))
            + mirror(path('M250,190 q-14,-16 0,-32 q14,-16 0,-32', stroke='#fff', line=7, opacity=.7)))


def grind_ogre():
    return (limb('M530,250 L620,110', '#8a5a3b', 26) + oval(630, 100, 48, 42, '#6b7280') + spikes(((590, 72, -50), (632, 58, 0), (674, 78, 50), (680, 118, 100)), 24, '#c9ced8')
            + mirror(limb('M340,330 L336,350', '#4f8a7a', 46)) + path('M268,350 Q250,220 330,196 L470,196 Q550,220 532,350 Z', '#5ea390') + path('M290,300 L510,300 L520,350 L280,350 Z', '#7a4a2b')
            + limb('M290,230 C230,270 240,320 262,330', '#5ea390', 44) + limb('M510,230 C560,250 560,240 548,232', '#5ea390', 40)
            + mirror(poly([(326, 150), (268, 128), (326, 184)], '#5ea390')) + oval(400, 160, 82, 72, '#6fb8a4') + path('M330,136 Q400,108 470,136', line=12) + eyes(147, 30, 14, look=(2, 1))
            + path('M352,194 Q400,180 448,194', line=7) + poly([(362, 192), (380, 187), (372, 172)], '#fff8e6', 5) + poly([(420, 187), (438, 192), (428, 172)], '#fff8e6', 5) + poly([(384, 90), (416, 90), (400, 52)], '#ffd166', 5))


# ---------------------------------------------------------------- A

def firewall_wyvern():
    bricks = ''.join(tag('rect', x=342 + (row % 2) * 14 + col * 40, y=232 + row * 22, width=36, height=18, rx=3, fill='#c0392b' if (row + col) % 2 else '#e0563f', stroke=INK, stroke_width=3) for row in range(5) for col in range(3))
    return (mirror(wing('#b03a48', '#ffb347', lift=22, span=1.12)) + limb('M455,330 C560,370 620,340 640,290', '#8e2a4a', 26) + poly([(622, 300), (662, 300), (646, 256)], '#ffb347')
            + mirror(limb('M362,330 L346,356', '#8e2a4a', 24)) + path('M330,225 L470,225 L462,345 Q400,365 338,345 Z', '#8e2a4a') + bricks
            + mirror(poly([(350, 110), (300, 48), (376, 86)], '#ffd9a0')) + path('M330,150 Q340,82 400,80 Q460,82 470,150 L440,212 L360,212 Z', '#a83458') + slit(364, 142, '#ffd75a', 19, 8) + slit(436, 142, '#ffd75a', 19, 8)
            + mirror(tag('circle', cx=386, cy=182, r=5, fill=INK)) + path('M360,204 L440,204', line=6) + flame(400, 268, .7))


def blackout_owl():
    return (''.join(star(x, y, r, '#fff', .8) for x, y, r in ((190, 90, 14), (620, 80, 18), (650, 220, 10), (160, 230, 10)))
            + mirror(path('M310,190 C220,200 200,300 236,356 C260,340 270,346 280,356 C296,340 310,344 330,350 Z', '#2a2550')) + path('M400,92 C520,92 530,220 510,300 Q480,366 400,366 Q320,366 290,300 C270,220 280,92 400,92 Z', '#3b3470')
            + mirror(poly([(318, 150), (290, 58), (384, 104)], '#3b3470')) + ''.join(path(f'M{x},{y} q14,18 28,0', line=5, stroke='#8b80d9') for x, y in ((358, 282), (386, 282), (414, 282), (372, 306), (400, 306), (386, 330)))
            + mirror(oval(352, 188, 50, 50, '#ffe27a') + oval(352, 188, 26, 26, INK, 0) + tag('circle', cx=343, cy=178, r=8, fill='#fff')) + poly([(384, 212), (416, 212), (400, 246)], '#ff9d42') + bolt(400, 130, .62)
            + mirror(limb('M372,362 L368,372', '#ff9d42', 10)))


def desync_hydra():
    def head(x, y, colour, iris):
        return oval(x, y, 52, 40, colour) + eye(x - 18, y - 10, 12, iris) + eye(x + 18, y - 10, 12, iris) + maw(x, y + 12, 26, 18, 4) + poly([(x - 30, y - 30), (x - 38, y - 62), (x - 14, y - 38)], '#ffe9a8', 4) + poly([(x + 30, y - 30), (x + 38, y - 62), (x + 14, y - 38)], '#ffe9a8', 4)
    return (limb('M400,310 C330,280 240,280 230,190', '#8d5bd0', 40) + limb('M400,310 C470,280 560,280 570,190', '#4fb3a5', 40) + limb('M400,310 C390,250 410,200 400,130', '#d0559b', 42)
            + oval(400, 325, 120, 46, '#8a4a9a') + mirror(limb('M330,340 L316,360', '#8a4a9a', 26)) + head(228, 176, '#a874e8', INK) + head(572, 176, '#66cbbd', INK) + head(400, 116, '#e874b4', INK)
            + ''.join(path(f'M{x},{y} h34 m8,0 h10', stroke='#fff', line=6, opacity=.8) for x, y in ((150, 120), (610, 120), (300, 70), (460, 60))))


# ---------------------------------------------------------------- S

def bluescreen_kraken():
    arms = ''.join(limb(d, '#2f6fe0', w) for d, w in (('M330,270 C240,280 200,240 150,290 C120,330 170,350 180,320', 30), ('M345,300 C290,350 240,320 210,370', 26), ('M325,235 C250,220 240,160 180,160 C140,164 150,200 172,194', 26)))
    dots = ''.join(tag('circle', cx=x, cy=y, r=6, fill='#bfe0ff') for x, y in ((290, 276), (255, 262), (215, 262), (178, 276), (262, 212), (232, 182), (300, 326), (262, 336)))
    return (mirror(arms + dots) + path('M400,50 C520,50 520,190 480,300 Q400,350 320,300 C280,190 280,50 400,50 Z', '#3f86ff') + tag('rect', x=322, y=128, width=156, height=104, rx=14, fill='#0b2fa8', stroke=INK, stroke_width=6)
            + f'<text x="400" y="204" font-size="70" font-weight="700" text-anchor="middle" font-family="DejaVu Sans, sans-serif" fill="#fff">:(</text>' + maw(400, 256, 42, 34, 6) + mirror(limb('M380,310 C370,340 380,360 350,372', '#2f6fe0', 24)))


def server_titan():
    lights = lambda x, y, c: tag('circle', cx=x, cy=y, r=5, fill=c)
    rack = ''.join(tag('rect', x=316, y=172 + i * 34, width=168, height=28, rx=5, fill='#23263b', stroke=INK, stroke_width=4) + lights(334, 186 + i * 34, '#5cff9d') + lights(350, 186 + i * 34, ('#ff5c7a', '#ffd75a', '#5cff9d', '#ff5c7a', '#ffd75a')[i]) + path(f'M372,{186 + i * 34} h94', stroke='#5a6089', line=5) for i in range(5))
    return (mirror(limb('M300,200 C220,210 210,270 226,312', '#6d7597', 50) + oval(228, 322, 42, 34, '#8b93b8') + tag('rect', x=316, y=340, width=66, height=34, rx=8, fill='#6d7597', stroke=INK, stroke_width=6) + oval(290, 182, 46, 34, '#8b93b8'))
            + tag('rect', x=296, y=156, width=208, height=196, rx=16, fill='#4b5278', stroke=INK, stroke_width=7) + rack + tag('rect', x=336, y=52, width=128, height=96, rx=18, fill='#8b93b8', stroke=INK, stroke_width=7)
            + tag('rect', x=350, y=80, width=100, height=34, rx=10, fill='#1a1c2e', stroke=INK, stroke_width=4) + slit(376, 97, '#ff3b6b', 14, 7, 10) + slit(424, 97, '#ff3b6b', 14, 7, 10) + path('M366,132 h68', line=6)
            + mirror(limb('M344,56 L326,20', '#8b93b8', 8) + oval(324, 16, 9, 9, '#ff3b6b', 4)) + mirror(bolt(226, 262, .5)))


def midnight_reaper():
    return (oval(590, 100, 54, 54, '#fff3c4', 0) + limb('M560,360 L520,110', '#6b4a2e', 12) + path('M524,112 C470,50 380,40 320,86 C400,78 460,100 520,138 Z', '#dfe5f2')
            + path('M250,372 C270,220 300,110 400,96 C500,110 530,220 550,372 L510,350 L480,376 L440,352 L400,378 L360,352 L320,376 L290,350 Z', '#33244f') + path('M326,206 C330,140 360,122 400,122 C440,122 470,140 474,206 C460,262 430,280 400,280 C370,280 340,262 326,206 Z', '#120c22')
            + slit(368, 196, '#ff5c9a', 22, 10) + slit(432, 196, '#ff5c9a', 22, 10) + path('M368,240 l10,9 l10,-9 l12,9 l12,-9 l10,9 l10,-9', stroke='#ff5c9a', line=5)
            + limb('M470,270 Q520,280 536,240', '#4a3670', 34) + oval(538, 234, 18, 16, '#f1ead8') + tag('circle', cx=400, cy=310, r=24, fill='#ffd75a', stroke=INK, stroke_width=5) + path('M400,310 v-15 M400,310 h0', line=5))


# ---------------------------------------------------------------- SS

def dragon_head(main, light, horn, glow):
    return (mirror(path('M340,150 C290,130 268,90 276,40 C310,80 340,90 376,104 Z', horn) + poly([(322, 190), (270, 176), (322, 226)], main))
            + path('M322,180 Q322,100 400,96 Q478,100 478,180 L446,256 Q400,284 354,256 Z', main) + path('M362,214 Q400,196 438,214 L432,256 Q400,274 368,256 Z', light, 5)
            + slit(358, 178, glow, 22, 9) + slit(442, 178, glow, 22, 9) + mirror(tag('circle', cx=386, cy=226, r=5, fill=INK)) + path('M370,250 Q400,262 430,250', line=5)
            + mirror(poly([(374, 252), (386, 256), (379, 270)], '#fff', 3)))


def zero_day_dragon():
    return (mirror(wing('#7a1f2b', '#ff9a4d', lift=30, span=1.28)) + limb('M450,340 C590,380 670,320 640,240', '#a82a2a', 30) + spikes(((650, 236, -10),), 40, '#ffb347')
            + mirror(limb('M340,330 L312,366', '#a82a2a', 36)) + path('M310,360 Q300,240 400,236 Q500,240 490,360 Q400,390 310,360 Z', '#c93a30')
            + ''.join(path(f'M{352 + i * 4},{292 + i * 22} Q400,{308 + i * 22} {448 - i * 4},{292 + i * 22}', stroke='#ffb347', line=9) for i in range(4))
            + dragon_head('#d9473a', '#ff8a5c', '#ffe2b0', '#fff06a') + f'<text x="400" y="150" font-size="34" font-weight="800" text-anchor="middle" font-family="DejaVu Sans, sans-serif" fill="#fff06a">0</text>' + mirror(flame(210, 372, .7)))


def packet_leviathan():
    wave = lambda y, c, o: path(f'M0,{y} q50,-34 100,0 t100,0 t100,0 t100,0 t100,0 t100,0 t100,0 t100,0 V450 H0 Z', c, 0, opacity=o)
    body = 'M130,390 C150,230 250,230 270,330 M270,400 C300,190 470,420 500,390 M480,390 C520,300 560,240 500,170'
    packet = lambda x, y, t: f'<g transform="translate({x},{y}) rotate({t})">' + tag('rect', x=-22, y=-22, width=44, height=44, rx=5, fill='#e8b46a', stroke=INK, stroke_width=5) + path('M-22,-6 H22 M0,-22 V-6', line=4) + '</g>'
    return (wave(330, '#1b4f7a', .9) + limb('M130,400 C140,220 260,220 280,400', '#1f8fa6', 54) + limb('M330,410 C350,270 420,270 440,410', '#1f8fa6', 50) + spikes(((160, 262, -35), (207, 236, 0), (254, 264, 35), (384, 268, 0)), 36, '#ffb27a')
            + limb('M520,410 C500,330 590,300 560,200', '#1f8fa6', 62) + spikes(((604, 250, 80), (596, 310, 100)), 34, '#ffb27a')
            + path('M600,150 C590,80 480,80 440,140 L390,176 Q400,200 440,196 L400,222 Q430,250 510,234 Q600,230 600,150 Z', '#27a9c2') + path('M392,178 Q430,200 520,192', line=6)
            + ''.join(poly([(x, y), (x + 14, y + 1), (x + 6, y + 18)], '#fff', 3) for x, y in ((410, 189), (438, 193), (466, 194))) + slit(500, 142, '#ffe45c', 18, 9, -10) + spikes(((520, 98, -10), (560, 104, 20), (592, 130, 50)), 44, '#ffb27a')
            + packet(330, 120, -14) + packet(250, 170, 18) + packet(365, 215, 8) + wave(372, '#2673a8', .95) + wave(408, '#3b93cc', .95))


def error_sphinx():
    return (mirror(wing('#c97a2b', '#ffe2a0', lift=6, span=1.15)) + path('M250,372 L264,318 Q400,270 536,318 L550,372 Z', '#d79a4a') + mirror(tag('rect', x=286, y=336, width=74, height=36, rx=14, fill='#e8b46a', stroke=INK, stroke_width=6))
            + path('M296,300 L320,120 Q400,56 480,120 L504,300 L446,284 L354,284 Z', '#2c5fb8') + ''.join(path(f'M{306 + i},{y} L{346 - i // 2},{y - 6} M{494 - i},{y} L{454 + i // 2},{y - 6}', stroke='#ffd75a', line=10) for i, y in ((0, 270), (3, 240), (6, 210), (9, 180)))
            + path('M344,150 Q400,110 456,150 L450,240 Q400,286 350,240 Z', '#eebc7a') + slit(374, 188, '#ff3f3f', 17, 8, 8) + slit(426, 188, '#ff3f3f', 17, 8, 8) + path('M380,240 Q400,232 420,240', line=6) + path('M400,196 L392,220 L406,221', line=5)
            + poly([(400, 74), (366, 128), (434, 128)], '#ffd75a') + path('M400,92 V108 M400,118 v1', line=8) + tag('rect', x=386, y=262, width=28, height=44, rx=8, fill='#2c5fb8', stroke=INK, stroke_width=5)
            + f'<text x="400" y="360" font-size="30" font-weight="800" text-anchor="middle" font-family="DejaVu Sans, sans-serif" fill="{INK}">404</text>')


# ---------------------------------------------------------------- SSS

def aura(colour, count=18, r1=150, r2=330):
    return ''.join(path(f'M{400 + r1 * math.cos(a):.0f},{220 + r1 * .7 * math.sin(a):.0f} L{400 + r2 * math.cos(a):.0f},{220 + r2 * .7 * math.sin(a):.0f}', stroke=colour, line=10, opacity=.22) for a in (2 * math.pi * i / count for i in range(count)))


def last_update():
    return (aura('#ffd75a') + mirror(limb('M320,240 C230,220 200,160 150,190', '#59d0ff', 22) + spikes(((150, 192, -100), (152, 176, -60), (160, 206, -140)), 32, '#d6f4ff'))
            + path('M290,150 L400,70 L510,150 L510,290 L400,372 L290,290 Z', '#3a4a9f') + path('M322,166 L400,110 L478,166 L478,274 L400,332 L322,274 Z', '#121a48') + path('M400,150 A72,72 0 1 1 331,202', stroke='#59d0ff', line=20) + poly([(398, 122), (398, 180), (356, 150)], '#59d0ff', 4)
            + slit(374, 214, '#ffd75a', 19, 9) + slit(426, 214, '#ffd75a', 19, 9) + path('M372,250 l9,-8 l9,8 l10,-8 l10,8 l9,-8 l9,8', stroke='#ffd75a', line=5)
            + mirror(poly([(296, 140), (258, 60), (340, 110)], '#ffd75a')) + spikes(((400, 72, 0),), 46, '#ffd75a'))


def infinity_loop():
    loop = 'M400,220 C330,110 190,110 180,220 C190,330 330,330 400,220 C470,110 610,110 620,220 C610,330 490,320 430,258'
    return (aura('#b58cff', 20) + limb(loop, '#7a45e0', 58) + path(loop, stroke='#ffd75a', line=8, stroke_dasharray='4 30') + path('M620,226 C612,250 606,268 590,284', stroke='#c3a0ff', line=10)
            + '<g transform="rotate(38 410 235)">' + oval(400, 228, 74, 50, '#8f5cf2') + eye(376, 208, 16, iris='#d61f5a') + eye(424, 208, 16, iris='#d61f5a') + maw(400, 234, 44, 30, 6) + spikes(((352, 192, -40), (400, 180, 0), (448, 192, 40)), 40, '#ffd75a') + '</g>'
            + ''.join(star(x, y, r, '#ffe9a8') for x, y, r in ((400, 70, 20), (130, 110, 14), (670, 120, 16), (650, 350, 12), (150, 350, 12), (400, 372, 14))))


def unpatched_one():
    return (aura('#ff5c9a', 22) + mirror(wing('#1b1030', '#ff5c9a', lift=34, span=1.3)) + mirror(limb('M330,300 C250,330 220,300 180,350', '#2b1a4a', 26) + spikes(((178, 356, -140), (172, 344, -100)), 30, '#ffd75a'))
            + path('M270,380 C280,240 300,120 400,104 C500,120 520,240 530,380 Z', '#2b1a4a') + mirror(path('M340,140 C270,120 250,70 262,18 C300,66 340,72 380,104 Z', '#ffd75a'))
            + ''.join(f'<g transform="translate({x},{y}) rotate({t})">' + tag('rect', x=-30, y=-20, width=60, height=40, rx=4, fill=c, stroke=INK, stroke_width=4) + path('M-30,-20 l-8,-8 M30,-20 l8,-8 M-30,20 l-8,8 M30,20 l8,8', stroke='#fff', line=4) + '</g>' for x, y, t, c in ((336, 330, -12, '#5f8f4e'), (462, 336, 14, '#c0392b'), (400, 290, 4, '#3a7bcb')))
            + eye(400, 178, 36, iris='#ff2f6e', white='#ffe9a8') + slit(338, 190, '#ff5c9a', 16, 8) + slit(462, 190, '#ff5c9a', 16, 8) + maw(400, 226, 60, 42, 8) + ''.join(star(x, y, r, '#ff9ac0') for x, y, r in ((400, 62, 18), (300, 90, 10), (505, 92, 10))))


# ---------------------------------------------------------------- more variety for the common ranks (owner 2026-12-24)

def text(x, y, size, value, fill=INK):
    return f'<text x="{x}" y="{y}" font-size="{size}" font-weight="800" text-anchor="middle" font-family="DejaVu Sans, sans-serif" fill="{fill}">{value}</text>'


def box(x, y, w, h, fill, r=8, line=6):
    return tag('rect', x=x, y=y, width=w, height=h, rx=r, fill=fill, stroke=INK, stroke_width=line)


def pixel_blob():
    steps = 'M290,364 V290 H314 V242 H342 V212 H458 V242 H486 V290 H510 V364 Z'
    return (path(steps, '#6fd06f') + path('M356,240 v-12 h34', stroke='#c9f7c0', line=10) + box(344, 270, 30, 34, '#fff', 0, 5) + box(426, 270, 30, 34, '#fff', 0, 5)
            + box(356, 282, 14, 18, INK, 0, 0) + box(438, 282, 14, 18, INK, 0, 0) + path('M376,326 h48', line=8) + pixels(5, ['#6fd06f', '#a5ec9d'], 7, (300, 120, 480, 190), (9, 14)))


def lost_sock():
    return (path('M330,110 H452 V250 Q456,290 510,300 Q560,312 548,344 Q536,370 480,366 L370,358 Q322,350 326,290 Z', '#f4f1ea') + path('M328,132 H452 M328,158 H452', stroke='#e0563f', line=14)
            + path('M500,300 Q480,330 498,364', stroke='#e0563f', line=8) + eyes(218, 28, 19, x=390, look=(2, 3)) + smile(390, 262, 16, 8) + box(346, 290, 42, 36, '#7c9ad6', 4, 5) + path('M340,298 l12,0 M382,318 l12,0 M356,284 v12 M376,320 v12', line=4)
            + mirror(path('M286,170 q-16,-10 -10,-28', stroke='#fff', line=6, opacity=.6)))


def burnt_toast():
    return (mirror(limb('M362,330 L356,356', '#6b3d1f', 12) + limb('M318,260 Q286,270 280,240', '#6b3d1f', 12)) + path('M310,340 V210 C270,190 282,126 340,126 H460 C518,126 530,190 490,210 V340 Z', '#6b3d1f')
            + path('M330,322 V200 C304,184 312,148 346,148 H454 C488,148 496,184 470,200 V322 Z', '#c98b4d', 0) + tag('ellipse', cx=440, cy=290, rx=26, ry=20, fill='#4a2a18', opacity=.7) + tag('ellipse', cx=348, cy=172, rx=22, ry=14, fill='#4a2a18', opacity=.6)
            + eyes(220, 32, 18, angry=True) + path('M376,270 Q400,252 424,270', line=7) + ''.join(path(f'M{x},104 q-14,-16 0,-32 q14,-16 0,-30', stroke='#fff', line=7, opacity=.6) for x in (360, 400, 440)))


def dust_moth():
    return (mirror(path('M384,220 C330,110 230,100 210,160 C200,210 260,250 384,250 Z', '#cdbfae') + path('M384,250 C310,250 270,290 290,324 C320,350 370,320 390,280 Z', '#b3a18d') + oval(280, 176, 24, 24, '#8a7663') + oval(280, 176, 9, 9, '#fff', 0) + limb('M390,170 Q370,120 340,116', '#8a7663', 5))
            + oval(400, 270, 26, 66, '#e6dccf') + path('M377,262 h46 M378,286 h44 M384,308 h32', stroke='#8a7663', line=6) + oval(400, 196, 44, 40, '#e6dccf') + eyes(192, 19, 17, look=(0, 3)) + smile(400, 216, 9, 4, 5)
            + ''.join(tag('circle', cx=x, cy=y, r=r, fill='#fff', opacity=.6) for x, y, r in ((220, 270, 7), (250, 330, 9), (560, 290, 8), (590, 240, 6), (540, 340, 7), (320, 90, 6))))


def mute_mushroom():
    return (path('M350,240 Q340,330 326,362 H474 Q460,330 450,240 Z', '#f6e7cf') + path('M250,250 C250,150 320,96 400,96 C480,96 550,150 550,250 Q400,282 250,250 Z', '#b5578f') + ''.join(oval(x, y, r, r * .8, '#fff', 5) for x, y, r in ((320, 190, 22), (396, 142, 18), (484, 186, 24), (424, 218, 13)))
            + eyes(292, 24, 15, look=(0, 2)) + path('M380,334 H420 M388,325 v18 M400,325 v18 M412,325 v18', line=5)
            + '<g transform="translate(610,150)">' + oval(0, 0, 40, 40, '#fff') + box(-9, -24, 18, 30, INK, 9, 0) + path('M-16,2 q16,22 32,0 M0,14 v10', line=5) + path('M-24,-24 L24,24', stroke='#d43a3a', line=9) + '</g>')


def autocorrect_parrot():
    return (path('M360,300 L330,380 L370,362 L392,384 L410,300 Z', '#2f8f5b') + oval(400, 250, 78, 92, '#3fbf74') + path('M452,200 C510,230 510,300 450,330 C430,290 430,240 452,200 Z', '#e0563f') + oval(385, 282, 40, 48, '#ffe27a', 0)
            + oval(385, 160, 66, 60, '#3fbf74') + spikes(((370, 106, -20), (394, 102, 6), (418, 110, 28)), 34, '#e0563f') + oval(372, 150, 26, 26, '#fff') + eye(370, 150, 17) + path('M332,150 C286,150 286,200 318,206 C322,190 330,184 346,180 Z', '#ffb347')
            + limb('M378,340 L374,358', '#8a5a3b', 8) + limb('M414,340 L414,358', '#8a5a3b', 8) + limb('M260,366 L540,366', '#8a5a3b', 14)
            + path('M170,86 h120 q14,0 14,14 v44 q0,14 -14,14 h-14 l12,26 l-38,-26 h-80 q-14,0 -14,-14 v-44 q0,-14 14,-14 Z', '#fff') + text(230, 134, 34, 'DUCK') + path('M180,122 H280', stroke='#d43a3a', line=6))


def low_battery_bug():
    return (mirror(''.join(limb(f'M320,{y} L274,{y + 14} L262,{y + 46}', '#4a5568', 8) for y in (226, 264, 300)) + limb('M372,146 Q356,110 330,108', '#4a5568', 6) + oval(328, 108, 8, 8, '#ff5c5c', 4))
            + box(310, 190, 180, 150, '#3c4052', 26) + box(330, 210, 140, 110, '#1d1b2e', 12, 0) + box(340, 286, 120, 24, '#3c4052', 5, 0) + box(340, 286, 14, 24, '#ff5c5c', 4, 0) + text(400, 262, 34, '1 %', '#ff8a8a')
            + box(366, 336, 68, 20, '#9aa3b8', 6) + oval(400, 166, 62, 42, '#5b657d') + path('M355,150 Q400,120 445,150', stroke='#7d88a3', line=6) + eyes(164, 26, 16, look=(0, 5)) + path('M374,150 h-26 M426,150 h26', line=6) + smile(400, 188, 9, -4, 5))


def afk_sloth():
    return (limb('M150,96 L650,96', '#7a5230', 22) + limb('M330,250 C290,190 300,140 316,92', '#8f7355', 34) + limb('M470,250 C510,190 500,140 484,92', '#8f7355', 34) + mirror(path('M304,92 v-22 M318,90 v-24 M332,92 v-22', stroke='#fff8e6', line=7))
            + oval(400, 292, 92, 74, '#a58763') + oval(400, 306, 56, 48, '#d9c3a0', 0) + oval(400, 212, 78, 64, '#a58763') + oval(400, 218, 60, 46, '#f0e0c4', 0) + mirror(path('M346,206 Q360,186 386,206 L376,224 Q356,226 346,206 Z', '#6d5237', 0) + path('M358,210 q9,8 18,0', stroke='#fff', line=5))
            + oval(400, 224, 11, 8, INK, 0) + smile(400, 238, 14, 6, 5) + text(530, 180, 34, 'z', '#fff') + text(566, 146, 46, 'z', '#fff') + text(612, 100, 58, 'Z', '#fff'))


def loading_turtle():
    dots = ''.join(tag('circle', cx=round(400 + 44 * math.cos(a)), cy=round(232 + 44 * math.sin(a)), r=10, fill='#fff', opacity=round(.2 + .8 * i / 7, 2)) for i, a in enumerate(math.pi * i / 4 for i in range(8)))
    return (limb('M300,330 L290,356', '#8fcf7a', 34) + limb('M480,330 L490,356', '#8fcf7a', 34) + poly([(258, 316), (222, 340), (270, 344)], '#8fcf7a') + limb('M500,300 C550,300 560,260 566,236', '#8fcf7a', 40) + oval(580, 210, 50, 42, '#8fcf7a') + eye(592, 200, 16, look=(3, 1)) + smile(592, 226, 14, 6, 5)
            + path('M250,320 C250,190 320,134 400,134 C480,134 550,190 550,320 Z', '#2f7d6b') + path('M250,320 H550', line=14) + path('M288,318 C288,250 300,210 322,184 M512,318 C512,250 500,210 478,184', stroke='#4fae95', line=7) + oval(400, 232, 72, 72, '#1c5a4c', 5) + dots)


def salty_cactus():
    needles = ''.join(path(f'M{x},{y} l-8,-7 M{x},{y} l8,-7', stroke='#eafbd8', line=4) for x, y in ((362, 160), (438, 170), (366, 300), (436, 306), (400, 130), (400, 290), (276, 210), (524, 190)))
    return (limb('M360,270 H280 V200', '#4fa35a', 42) + limb('M440,250 H524 V170', '#4fa35a', 42) + box(338, 94, 124, 240, '#5cb868', 60) + needles + path('M306,322 H494 L476,376 H324 Z', '#c9714a') + path('M298,312 H502 V336 H298 Z', '#e08a5f')
            + eyes(204, 27, 18, angry=True) + path('M374,256 Q400,238 426,256', line=7) + oval(400, 88, 22, 14, '#ff8fb8', 5)
            + '<g transform="translate(610,130) rotate(-140)">' + poly([(-22, 34), (22, 34), (16, -20), (-16, -20)], '#eaf6ff') + box(-18, -40, 36, 22, '#9aa3b8', 6, 5) + '</g>' + ''.join(tag('rect', x=x, y=y, width=8, height=8, fill='#fff') for x, y in ((570, 180), (548, 206), (582, 214), (560, 240), (596, 246), (540, 268))))


def open_mic_walrus():
    return (path('M290,366 C250,260 300,120 400,120 C500,120 550,260 510,366 Z', '#8d7f94') + mirror(path('M296,300 C240,310 226,350 250,368 L320,366 Z', '#786b80')) + eyes(188, 36, 15) + mirror(oval(372, 232, 42, 32, '#b9aabf') + ''.join(tag('circle', cx=x, cy=y, r=4, fill=INK) for x, y in ((356, 228), (370, 238), (352, 242)))) + oval(400, 208, 17, 12, INK, 0)
            + mirror(path('M356,258 L364,326 L382,262 Z', '#fff8e6')) + maw(400, 266, 16, 20, 2) + limb('M560,366 L520,276', '#3c4052', 10) + box(490, 214, 44, 66, '#c9ced8', 22) + path('M492,236 h40 M492,254 h40', line=4)
            + mirror(''.join(path(f'M{250 - i * 28},{170 - i * 14} q-{16 + i * 4},{36 + i * 12} 0,{72 + i * 26}', stroke='#fff', line=8, opacity=.8 - i * .2) for i in range(3))))


def captcha_robot():
    cells = ''.join(box(322 + c * 54, 190 + r * 46, 48, 40, ('#8fd6a0', '#7c9ad6', '#e8b46a')[(r * 2 + c) % 3], 4, 4) for r in range(3) for c in range(3))
    return (mirror(limb('M308,230 C250,240 250,290 262,312', '#5c7cfa', 24) + oval(264, 320, 22, 20, '#8fa6ff') + box(332, 340, 44, 30, '#5c7cfa', 6)) + box(304, 172, 192, 172, '#eef1ff', 14) + cells + path('M330,256 l14,14 l24,-30 M438,302 l14,14 l24,-30', stroke='#1f8a4c', line=8)
            + box(334, 66, 132, 92, '#8fa6ff', 20) + eye(370, 106, 17, look=(3, 0)) + eye(430, 106, 17, look=(3, 0)) + path('M376,138 h48', line=6) + limb('M400,64 V38', '#8fa6ff', 6) + oval(400, 32, 11, 11, '#ff6b6b', 5) + text(560, 120, 78, '?', '#fff'))


def backseat_raven():
    return (path('M440,300 L560,372 L470,366 L400,330 Z', '#2b2d42') + path('M320,250 C310,170 350,130 400,130 C470,130 520,200 500,300 C490,350 430,366 390,356 C340,344 324,300 320,250 Z', '#3b3e5c') + path('M430,200 C520,220 540,300 480,346 C440,310 420,260 430,200 Z', '#2b2d42')
            + limb('M396,356 L392,368', '#ffb347', 8) + limb('M430,356 L434,368', '#ffb347', 8) + oval(368, 150, 70, 62, '#3b3e5c') + eye(350, 140, 20, angry=True, look=(-4, 1)) + poly([(306, 142), (228, 166), (312, 184)], '#ffb347') + path('M240,166 L312,166', line=5) + spikes(((370, 92, -14), (394, 94, 10), (416, 104, 30)), 30, '#2b2d42')
            + path('M138,70 h150 q14,0 14,14 v36 q0,14 -14,14 h-40 l-2,26 l-26,-26 h-82 q-14,0 -14,-14 v-36 q0,-14 14,-14 Z', '#fff') + text(213, 114, 30, 'GO LEFT'))


def password_mummy():
    wraps = ''.join(path(f'M{x1},{y} Q400,{y + d} {x2},{y - 6}', stroke='#bfae8a', line=6) for x1, x2, y, d in ((326, 474, 96, 14), (318, 482, 126, -10), (322, 478, 214, 16), (300, 500, 250, -8), (296, 504, 282, 16), (304, 496, 314, -8), (314, 486, 344, 14)))
    return (limb('M310,250 C250,250 210,230 190,210', '#eadfc4', 40) + limb('M490,250 C550,250 590,230 610,210', '#eadfc4', 40) + path('M190,214 q-20,40 -6,80 M610,214 q24,30 8,70', stroke='#eadfc4', line=12) + path('M322,190 C300,60 500,60 478,190 L506,372 H294 Z', '#eadfc4') + wraps
            + path('M330,146 H470 V196 H330 Z', '#1d1b2e', 0) + slit(368, 171, '#7dff9b', 17, 9, 4) + slit(432, 171, '#7dff9b', 17, 9, 4) + box(338, 256, 124, 42, '#fff', 8) + ''.join(tag('circle', cx=x, cy=277, r=7, fill=INK) for x in (362, 381, 400, 419, 438))
            + box(376, 330, 48, 36, '#ffd75a', 6, 5) + path('M386,330 v-10 a14,14 0 0 1 28,0 v10', line=6))


def phishing_angler():
    return (path('M520,250 L620,170 L606,250 L626,330 Z', '#2c5f7a') + path('M400,130 L460,80 L486,160 Z', '#2c5f7a') + path('M200,250 C230,150 330,120 420,130 C500,140 550,200 550,250 C550,310 490,360 390,360 C300,360 220,330 200,250 Z', '#3f86a8')
            + path('M206,262 Q300,220 396,262 Q380,344 290,340 Q222,326 206,262 Z', '#0f2233') + ''.join(poly([(x, y), (x + 20, y - 4), (x + 8, y + 34)], '#fff', 4) for x, y in ((226, 256), (258, 246), (292, 242), (326, 246), (358, 254))) + ''.join(poly([(x, y), (x + 20, y + 2), (x + 10, y - 28)], '#fff', 4) for x, y in ((244, 324), (278, 334), (312, 336), (344, 326)))
            + eye(368, 194, 26, iris='#ffce3a', look=(-5, 0), angry=True) + path('M450,240 C500,230 506,290 456,300 C466,280 466,260 450,240 Z', '#2c5f7a') + limb('M350,140 C330,50 220,50 190,120', '#3f86a8', 8)
            + tag('circle', cx=186, cy=158, r=62, fill='#ffe98a', opacity=.35) + '<g transform="translate(186,160)">' + tag('rect', x=-34, y=-23, width=68, height=46, rx=5, fill='#fff', stroke=INK, stroke_width=5) + path('M-34,-20 L0,8 L34,-20', line=5) + '</g>' + path('M186,186 v26 q0,16 -16,16 q-14,0 -14,-14', stroke='#c9ced8', line=7))


def memory_leak_jelly():
    arms = ''.join(limb(f'M{x},260 q{d},40 0,70 q{-d},30 {d // 2},{e}', '#c77dff', 13) for x, d, e in ((310, -30, 30), (355, 24, 44), (400, -24, 34), (445, 24, 44), (490, 30, 30)))
    drops = ''.join(path(f'M{x},{y} q-13,20 0,28 q13,-8 0,-28 Z', '#8be9ff', 4) for x, y in ((250, 270), (560, 250), (584, 320), (226, 334), (532, 330)))
    return (arms + path('M260,256 C250,130 320,76 400,76 C480,76 550,130 540,256 Q520,282 496,258 Q472,286 448,260 Q424,288 400,262 Q376,288 352,260 Q328,286 304,258 Q280,282 260,256 Z', '#a45cf0') + path('M300,170 C310,120 350,106 380,102', stroke='#e6ccff', line=9)
            + box(352, 122, 96, 40, '#1f8a4c', 5, 5) + ''.join(box(x, 130, 14, 22, INK, 2, 0) for x in (362, 384, 406, 426)) + path('M360,162 v10 M376,162 v10 M392,162 v10 M408,162 v10 M424,162 v10 M440,162 v10', stroke='#ffd75a', line=5) + eyes(208, 40, 21, look=(0, 4), angry=True) + path('M380,246 q20,-14 40,0', line=6) + drops)


def spoiler_yeti():
    fur = ''.join(poly([(x, 352), (x + 34, 352), (x + 17, 380)], '#e8f3ff', 5) for x in range(284, 500, 34))
    return (mirror(limb('M310,240 C240,230 220,180 236,130', '#e8f3ff', 48) + oval(238, 116, 30, 28, '#8fb4d9')) + fur + path('M280,356 C270,200 300,86 400,86 C500,86 530,200 520,356 Z', '#e8f3ff') + spikes(ring(400, 180, 108, 92, 7, -60, 60), 30, '#e8f3ff') + path('M330,190 C330,130 470,130 470,190 C470,250 440,262 400,262 C360,262 330,250 330,190 Z', '#8fb4d9')
            + eyes(180, 28, 17, angry=True) + maw(400, 212, 36, 34, 5) + mirror(poly([(322, 122), (286, 70), (350, 96)], '#5c6b8a')) + '<g transform="rotate(-5 400 312)">' + box(286, 288, 228, 50, INK, 6) + text(400, 324, 31, 'THE END IS', '#fff') + '</g>' + path('M326,322 h0', line=0))


def trojan_rhino():
    wood = '#b97a45'
    planks = ''.join(path(f'M{x},186 V318', stroke='#8a5a3b', line=5) for x in (400, 440, 480, 520))
    return (''.join(box(x, 316, 38, 40, '#8a5a3b', 5) + oval(x + 19, 360, 25, 25, '#d9a066') + oval(x + 19, 360, 6, 6, INK, 0) for x in (356, 500)) + path('M340,190 Q450,150 556,190 L566,320 H330 Z', wood) + planks + box(430, 222, 62, 66, '#1d1b2e', 5) + slit(448, 254, '#ff5c5c', 9, 6, 6) + slit(474, 254, '#ff5c5c', 9, 6, 6)
            + path('M370,176 L300,150 L214,212 L196,270 Q220,310 290,296 L372,290 Z', '#cf9158') + poly([(212, 218), (166, 118), (256, 184)], '#f1ead8') + poly([(266, 176), (258, 128), (294, 158)], '#f1ead8') + poly([(326, 160), (330, 104), (366, 170)], wood) + eye(290, 210, 17, iris='#d43a3a', angry=True) + path('M206,276 Q240,286 276,270', line=6) + tag('circle', cx=218, cy=244, r=6, fill=INK)
            + ''.join(tag('circle', cx=x, cy=y, r=5, fill='#5a3a22') for x, y in ((350, 206), (350, 304), (548, 206), (552, 304))) + limb('M560,200 Q600,210 596,260', '#8a5a3b', 8))


def paywall_gargoyle():
    return (mirror(wing('#5d6478', '#9aa3b8', lift=8, span=1.05)) + box(286, 338, 228, 36, '#7a8196', 4) + mirror(limb('M350,330 C310,320 316,290 340,280', '#8b93a8', 34) + poly([(352, 128), (312, 62), (386, 98)], '#c9ced8')) + path('M326,336 C320,230 350,210 400,210 C450,210 480,230 474,336 Z', '#8b93a8')
            + path('M326,160 C326,100 474,100 474,160 Q466,226 400,234 Q334,226 326,160 Z', '#9aa3b8') + slit(366, 158, '#ffd75a', 20, 9) + slit(434, 158, '#ffd75a', 20, 9) + path('M358,196 Q400,212 442,196', line=6) + poly([(370, 199), (386, 203), (378, 176)], '#fff', 4) + poly([(414, 203), (430, 199), (422, 176)], '#fff', 4)
            + oval(400, 288, 40, 40, '#ffd75a') + oval(400, 288, 28, 28, '#f2b92e', 4) + path('M388,286 v-8 a12,12 0 0 1 24,0 v8', line=6) + box(382, 284, 36, 24, INK, 4, 0) + path('M340,122 l16,12 l-6,14 M462,250 l-12,10 l8,14', line=4))


def subscription_vampire():
    return (path('M400,200 C300,190 230,270 216,372 L286,346 L330,376 L400,350 L470,376 L514,346 L584,372 C570,270 500,190 400,200 Z', '#3a1030') + mirror(path('M400,250 L310,150 L296,250 L356,340 Z', '#c0392b')) + path('M352,240 H448 L436,366 H364 Z', '#1d1b2e') + poly([(400, 252), (372, 238), (372, 268)], '#ffd75a', 5) + poly([(400, 252), (428, 238), (428, 268)], '#ffd75a', 5)
            + mirror(poly([(336, 150), (296, 112), (344, 190)], '#efe3ee')) + path('M334,130 C334,70 466,70 466,130 Q466,220 400,236 Q334,220 334,130 Z', '#efe3ee') + path('M330,146 C322,60 478,60 470,146 L446,112 L400,142 L354,112 Z', '#1d1b2e') + slit(370, 158, '#ff2f5e', 18, 9) + slit(430, 158, '#ff2f5e', 18, 9)
            + path('M370,196 Q400,210 430,196', line=6) + poly([(376, 199), (390, 203), (383, 222)], '#fff', 4) + poly([(410, 203), (424, 199), (417, 222)], '#fff', 4)
            + '<g transform="translate(610,130) rotate(10)">' + box(-52, -62, 104, 124, '#fff', 8) + box(-52, -62, 104, 30, '#d43a74', 8) + text(0, 22, 48, '30') + path('M-24,42 h48', stroke='#d43a74', line=7) + '</g>' + mirror(''.join(poly([(x, y), (x + 22, y - 8), (x + 34, y + 4), (x + 46, y - 8), (x + 68, y), (x + 34, y + 20)], '#1d1b2e', 0) for x, y in ((130, 210), (190, 260)))))


def legacy_mammoth():
    fur = ''.join(poly([(x, 318), (x + 36, 318), (x + 18, 352)], '#6b4226', 5) for x in range(236, 560, 36))
    disk = '<g transform="translate(400,104)">' + box(-34, -30, 68, 60, '#3a7bcb', 4, 5) + box(-18, -30, 36, 22, '#c9ced8', 2, 4) + box(-22, 2, 44, 26, '#fff', 2, 4) + '</g>'
    return (''.join(limb(f'M{x},320 V352', '#5a3520', 50) for x in (276, 350, 450, 524)) + fur + path('M220,320 C210,190 290,130 400,130 C510,130 590,190 580,320 Z', '#7d4f2e') + mirror(path('M318,170 C240,150 214,220 244,284 C280,290 316,260 330,220 Z', '#8f5d38')) + path('M322,190 C322,80 478,80 478,190 Q470,262 400,266 Q330,262 322,190 Z', '#8f5d38')
            + spikes(ring(400, 150, 66, 62, 5, -50, 50), 34, '#6b4226') + disk + limb('M400,240 C400,320 372,344 356,330', '#8f5d38', 36) + path('M384,270 h32 M382,294 h30', line=4) + mirror(path('M352,250 C300,330 220,340 180,270 C230,296 290,280 326,232 Z', '#fff8e6')) + slit(362, 196, '#7ff0ff', 19, 9) + slit(438, 196, '#7ff0ff', 19, 9)
            + ''.join(star(x, y, r, '#dff8ff', .9) for x, y, r in ((150, 130, 14), (650, 120, 16), (600, 70, 9), (210, 80, 9), (690, 250, 11), (110, 240, 11))))


def sticky_note():
    return (mirror(limb('M352,330 L346,360', '#d9b93c', 14) + limb('M300,250 Q258,262 252,300', '#d9b93c', 14))
            + '<g transform="rotate(-5 400 230)">' + path('M296,116 H504 V286 L452,336 H296 Z', '#ffe66b') + path('M504,286 L452,336 L456,290 Z', '#e0bf3f')
            + tag('rect', x=296, y=116, width=208, height=30, fill='#f0cf4a') + eyes(196, 40, 20, look=(5, -2)) + smile(400, 232, 24, 9)
            + path('M330,284 h92 M330,304 h64', line=5, stroke='#a8892a') + '</g>'
            + ''.join(text(x, y, s, 'z', '#fff') for x, y, s in ((548, 150, 40), (580, 112, 30), (604, 84, 22))))


def crumpled_can():
    return ('<g transform="rotate(11 400 250)">' + path('M320,130 L480,130 L470,190 L496,236 L462,280 L482,350 L318,350 L340,286 L306,240 L334,190 Z', '#d8495a')
            + path('M334,190 L402,212 L470,190 M340,286 L396,262 L462,280', line=5, stroke='#8f2436') + path('M322,316 H478 L482,350 H318 Z', '#c9ced8')
            + oval(400, 130, 80, 20, '#c9ced8') + oval(412, 128, 26, 8, '#8d94a5', 4) + limb('M400,126 Q424,92 450,104', '#e4e8f0', 7)
            + eye(366, 232, 21, look=(2, 4)) + eye(432, 236, 15, look=(2, 3)) + path('M372,304 Q400,288 428,306', line=7) + '</g>'
            + mirror(path('M232,330 q-22,-14 -40,0 M246,298 q-26,-20 -50,-6', stroke='#fff', line=7, opacity=.7)))


def double_click_mouse():
    return (limb('M400,150 C400,70 520,60 560,110 C590,146 640,120 660,84', '#5a6274', 12)
            + mirror(oval(318, 152, 46, 46, '#cfd6e4') + oval(318, 152, 26, 26, '#f2a9b8', 4) + oval(338, 354, 34, 16, '#f2a9b8'))
            + path('M296,250 C296,150 340,128 400,128 C460,128 504,150 504,250 C504,330 460,362 400,362 C340,362 296,330 296,250 Z', '#e8ecf5')
            + path('M400,130 V206 M298,214 Q400,238 502,214', line=6) + box(388, 146, 24, 44, '#5ce1ff', 12, 5)
            + eyes(262, 40, 19, look=(0, 3)) + oval(400, 290, 12, 9, '#f2a9b8', 5) + path('M380,312 Q390,324 400,312 Q410,324 420,312', line=6)
            + mirror(path('M340,292 L282,282 M340,304 L284,312', line=4))
            + ''.join(path(f'M{x},{y} l-18,-26 M{x + 22},{y - 8} l2,-32 M{x + 42},{y + 2} l20,-24', stroke='#fff', line=8) for x, y in ((196, 160), (180, 240))))


def notification_bee():
    stripes = path('M348,176 Q336,240 348,306', line=26) + path('M408,162 Q398,240 408,320', line=26) + path('M464,178 Q458,240 464,304', line=22)
    return (''.join(f'<g transform="rotate({a} 400 180)">' + oval(400, 108, 38, 72, '#e6f7ff', 5, opacity=.9) + '</g>' for a in (-28, 16))
            + poly([(520, 226), (520, 262), (572, 246)], '#3c4052') + oval(410, 242, 126, 84, '#ffc93c') + stripes + oval(306, 238, 66, 62, '#ffd95e')
            + limb('M282,184 Q262,140 232,140', INK, 3) + limb('M318,178 Q316,132 292,118', INK, 3) + eye(284, 228, 20, look=(-4, 0)) + eye(330, 228, 20, look=(-4, 0)) + smile(304, 262, 16, 8)
            + oval(498, 132, 40, 40, '#e8384f') + text(498, 146, 40, '9+', '#fff')
            + path('M196,206 q-22,22 0,46 M168,190 q-36,40 0,78', stroke='#fff', line=8, opacity=.85))


def ping_hedgehog():
    back = spikes(ring(420, 300, 134, 118, 11, -78, 84), 58, '#8a5a3b') + spikes(ring(424, 304, 106, 90, 9, -66, 80), 50, '#b0784d')
    bars = ''.join(box(560 + i * 30, 176 - i * 24, 20, 24 + i * 24, '#e8384f' if i == 0 else '#ffffff', 4, 5) for i in range(4))
    return (back + path('M300,350 C290,240 380,190 440,196 C530,206 566,280 550,350 Z', '#8a5a3b')
            + path('M206,318 C250,300 262,236 330,236 C392,236 404,300 396,352 L270,352 C240,350 214,340 206,318 Z', '#f1cfa0')
            + oval(208, 314, 17, 15, INK) + eye(306, 284, 20, look=(-5, 2), angry=True) + path('M246,334 Q276,340 300,326', line=6) + oval(372, 244, 22, 24, '#d9a36b')
            + ''.join(oval(x, 360, 28, 13, '#d9a36b') for x in (310, 390, 500)) + bars)


def loot_chest():
    teeth = ''.join(poly([(282 + i * 34, 214), (314 + i * 34, 214), (298 + i * 34, 244)], '#fff', 4) for i in range(7))
    low = ''.join(poly([(290 + i * 36, 284), (320 + i * 36, 284), (305 + i * 36, 256)], '#fff', 4) for i in range(6))
    return (path('M270,206 H530 L520,290 H280 Z', '#5b1430') + path('M352,290 C356,240 444,240 448,290 Z', '#ef6f8a') + teeth + low
            + path('M256,212 C256,110 320,86 400,86 C480,86 544,110 544,212 Z', '#a8672f') + path('M256,212 H544 V188 H256 Z', '#ffcf4a')
            + mirror(path('M306,186 V108', line=22) + path('M306,186 V110', stroke='#ffcf4a', line=11)) + eyes(146, 46, 23, angry=True, white='#fff7c9', iris='#b3202e', look=(0, 3))
            + box(262, 284, 276, 82, '#a8672f', 8) + box(262, 284, 276, 20, '#ffcf4a', 4) + mirror(box(294, 284, 24, 82, '#ffcf4a', 3, 5)) + oval(400, 316, 20, 22, '#ffcf4a') + oval(400, 316, 6, 9, INK, 0)
            + ''.join(oval(x, y, 15, 9, '#ffe27a', 5) for x, y in ((212, 356), (236, 342), (586, 358), (614, 350), (178, 364))) + star(602, 130, 18) + star(196, 170, 14))


def alarm_rooster():
    return (''.join(limb(d, c, 26) for d, c in (('M500,280 C580,270 610,200 580,130', '#2f7f8f'), ('M500,290 C610,300 650,240 640,176', '#3fae8f'), ('M500,304 C600,340 660,310 672,256', '#e0583f')))
            + mirror(limb('M362,336 L356,364', '#f0a63c', 12)) + oval(410, 268, 122, 90, '#f3ead8') + path('M306,250 C300,170 316,120 356,112 C404,104 424,160 420,220 Z', '#f3ead8', 6)
            + path('M318,122 C300,84 330,66 344,92 C344,56 382,56 380,92 C400,70 424,94 398,126 Z', '#e03c4a') + poly([(312, 152), (250, 138), (262, 164), (308, 176)], '#f0a63c') + poly([(308, 178), (258, 182), (312, 198)], '#d98a24')
            + path('M314,196 C290,214 300,246 318,236 C332,226 330,204 326,194 Z', '#e03c4a', 5) + eye(352, 150, 20, look=(-4, 1), angry=True)
            + oval(424, 276, 62, 62, '#e03c4a') + oval(424, 276, 46, 46, '#fff', 5) + path('M424,276 V244 M424,276 L446,288', line=7)
            + path('M226,110 l-34,-20 M218,150 l-44,-2 M226,190 l-36,16', stroke='#fff', line=9))


def newbie_shark():
    return (path('M560,250 C610,220 640,170 664,150 C656,210 656,270 676,330 C640,310 604,290 560,286 Z', '#5b86b8')
            + poly([(396, 190), (470, 78), (506, 206)], '#5b86b8') + path('M170,262 C240,170 440,150 580,256 C470,372 250,366 170,262 Z', '#6f9ccd')
            + path('M178,272 C260,330 440,330 548,280 C450,366 262,360 178,272 Z', '#eef5fb', 5) + path('M196,280 C240,316 300,316 330,284 Z', '#5b1430')
            + ''.join(poly([(208 + i * 22, 282), (230 + i * 22, 283), (219 + i * 22, 300)], '#fff', 3) for i in range(5))
            + path('M430,300 C430,350 400,372 372,376 C376,344 380,320 392,300 Z', '#5b86b8') + eye(286, 230, 19, look=(-4, 0), angry=True) + path('M430,222 q-14,26 0,52 M454,222 q-14,26 0,52', line=5)
            + path('M262,190 C262,140 350,130 366,176 Z', '#ffcf4a') + oval(312, 188, 72, 11, '#ffcf4a', 5) + limb('M314,146 q0,-22 18,-26', '#ffcf4a', 5) + oval(340, 118, 13, 8, '#e03c4a', 4)
            + '<g transform="rotate(-6 494 236)">' + box(462, 214, 76, 36, '#fff', 6, 5) + text(500, 241, 24, 'NEW', '#e03c4a') + '</g>')


DRAWINGS = {
    'sticky-note': sticky_note, 'crumpled-can': crumpled_can, 'double-click-mouse': double_click_mouse,
    'notification-bee': notification_bee, 'ping-hedgehog': ping_hedgehog, 'loot-chest': loot_chest,
    'alarm-rooster': alarm_rooster, 'newbie-shark': newbie_shark,
    'lag-snail': lag_snail, 'crumb-goblin': crumb_goblin, 'cable-worm': cable_worm,
    'tilt-toad': tilt_toad, 'spam-bat': spam_bat, 'popup-imp': popup_imp,
    'queue-crab': queue_crab, 'cooldown-golem': cooldown_golem, 'rubberband-eel': rubberband_eel,
    'glitch-fox': glitch_fox, 'camper-spider': camper_spider, 'rage-boar': rage_boar,
    'crash-wolf': crash_wolf, 'overheat-salamander': overheat_salamander, 'grind-ogre': grind_ogre,
    'firewall-wyvern': firewall_wyvern, 'blackout-owl': blackout_owl, 'desync-hydra': desync_hydra,
    'bluescreen-kraken': bluescreen_kraken, 'server-titan': server_titan, 'midnight-reaper': midnight_reaper,
    'zero-day-dragon': zero_day_dragon, 'packet-leviathan': packet_leviathan, 'error-sphinx': error_sphinx,
    'last-update': last_update, 'infinity-loop': infinity_loop, 'unpatched-one': unpatched_one,
    'pixel-blob': pixel_blob,
    'lost-sock': lost_sock,
    'burnt-toast': burnt_toast,
    'dust-moth': dust_moth,
    'mute-mushroom': mute_mushroom,
    'autocorrect-parrot': autocorrect_parrot,
    'low-battery-bug': low_battery_bug,
    'afk-sloth': afk_sloth,
    'loading-turtle': loading_turtle,
    'salty-cactus': salty_cactus,
    'open-mic-walrus': open_mic_walrus,
    'captcha-robot': captcha_robot,
    'backseat-raven': backseat_raven,
    'password-mummy': password_mummy,
    'phishing-angler': phishing_angler,
    'memory-leak-jelly': memory_leak_jelly,
    'spoiler-yeti': spoiler_yeti,
    'trojan-rhino': trojan_rhino,
    'paywall-gargoyle': paywall_gargoyle,
    'subscription-vampire': subscription_vampire,
    'legacy-mammoth': legacy_mammoth,
}


# ---------------------------------------------------------------- card

def card(monster):
    light, dark, badge = COLOURS[monster.rank]
    rng = random.Random(monster.key)
    dots = ''.join(tag('circle', cx=rng.randint(0, WIDTH), cy=rng.randint(0, 330), r=rng.randint(3, 9), fill='#fff', opacity=.14) for _ in range(26))
    width = 58 + 34 * len(monster.rank)
    label = (tag('rect', x=26, y=24, width=width, height=74, rx=18, fill=badge, stroke='#fff', stroke_width=5)
             + f'<text x="{26 + width / 2}" y="79" font-size="50" font-weight="800" text-anchor="middle" font-family="DejaVu Sans, sans-serif" fill="#fff">{monster.rank}</text>')
    plate = 70 + 21 * len(monster.name)
    name = (tag('rect', x=400 - plate / 2, y=390, width=plate, height=50, rx=25, fill=INK, stroke=badge, stroke_width=4)
            + text(400, 427, 33, monster.name, '#fff'))
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{HEIGHT}" viewBox="0 0 {WIDTH} {HEIGHT}">'
            f'<defs><radialGradient id="sky" cx=".5" cy=".42" r=".75"><stop offset="0" stop-color="{light}"/><stop offset="1" stop-color="{dark}"/></radialGradient></defs>'
            f'<rect width="{WIDTH}" height="{HEIGHT}" fill="url(#sky)"/>{dots}'
            f'<path d="M0,372 Q200,342 400,352 T800,366 V450 H0 Z" fill="{dark}" opacity=".75"/>'
            f'<ellipse cx="400" cy="378" rx="210" ry="20" fill="{INK}" opacity=".3"/>'
            f'{DRAWINGS[monster.key]()}{label}{name}</svg>')


def render(monster, browser):
    from PIL import Image
    with tempfile.TemporaryDirectory() as folder:
        page, shot = Path(folder) / 'card.html', Path(folder) / 'card.png'
        page.write_text(f'<!doctype html><style>body{{margin:0}}svg{{display:block}}</style>{card(monster)}', encoding='utf-8')
        subprocess.run([browser, '--headless', '--no-sandbox', '--hide-scrollbars', f'--screenshot={shot}',
                        f'--window-size={WIDTH},{HEIGHT}', page.as_uri()], check=True, capture_output=True)
        with Image.open(shot) as image:
            image.convert('RGB').save(PICTURES / f'{monster.key}.webp', quality=88, method=6)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--browser', default='chromium')
    parser.add_argument('keys', nargs='*', help='only these monsters')
    arguments = parser.parse_args()
    PICTURES.mkdir(parents=True, exist_ok=True)
    for monster in MONSTERS:
        if not arguments.keys or monster.key in arguments.keys:
            render(monster, arguments.browser)


if __name__ == '__main__':
    main()
