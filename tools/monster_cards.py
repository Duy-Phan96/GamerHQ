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
            + tag('rect', x=270, y=384, width=260, height=24, rx=12, fill='#121a48', stroke=INK, stroke_width=6) + tag('rect', x=276, y=390, width=246, height=12, rx=6, fill='#59d0ff')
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


DRAWINGS = {
    'lag-snail': lag_snail, 'crumb-goblin': crumb_goblin, 'cable-worm': cable_worm,
    'tilt-toad': tilt_toad, 'spam-bat': spam_bat, 'popup-imp': popup_imp,
    'queue-crab': queue_crab, 'cooldown-golem': cooldown_golem, 'rubberband-eel': rubberband_eel,
    'glitch-fox': glitch_fox, 'camper-spider': camper_spider, 'rage-boar': rage_boar,
    'crash-wolf': crash_wolf, 'overheat-salamander': overheat_salamander, 'grind-ogre': grind_ogre,
    'firewall-wyvern': firewall_wyvern, 'blackout-owl': blackout_owl, 'desync-hydra': desync_hydra,
    'bluescreen-kraken': bluescreen_kraken, 'server-titan': server_titan, 'midnight-reaper': midnight_reaper,
    'zero-day-dragon': zero_day_dragon, 'packet-leviathan': packet_leviathan, 'error-sphinx': error_sphinx,
    'last-update': last_update, 'infinity-loop': infinity_loop, 'unpatched-one': unpatched_one,
}


# ---------------------------------------------------------------- card

def card(monster):
    light, dark, badge = COLOURS[monster.rank]
    rng = random.Random(monster.key)
    dots = ''.join(tag('circle', cx=rng.randint(0, WIDTH), cy=rng.randint(0, 330), r=rng.randint(3, 9), fill='#fff', opacity=.14) for _ in range(26))
    width = 58 + 34 * len(monster.rank)
    label = (tag('rect', x=26, y=24, width=width, height=74, rx=18, fill=badge, stroke='#fff', stroke_width=5)
             + f'<text x="{26 + width / 2}" y="79" font-size="50" font-weight="800" text-anchor="middle" font-family="DejaVu Sans, sans-serif" fill="#fff">{monster.rank}</text>')
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{HEIGHT}" viewBox="0 0 {WIDTH} {HEIGHT}">'
            f'<defs><radialGradient id="sky" cx=".5" cy=".42" r=".75"><stop offset="0" stop-color="{light}"/><stop offset="1" stop-color="{dark}"/></radialGradient></defs>'
            f'<rect width="{WIDTH}" height="{HEIGHT}" fill="url(#sky)"/>{dots}'
            f'<path d="M0,372 Q200,342 400,352 T800,366 V450 H0 Z" fill="{dark}" opacity=".75"/>'
            f'<ellipse cx="400" cy="378" rx="210" ry="20" fill="{INK}" opacity=".3"/>'
            f'{DRAWINGS[monster.key]()}{label}</svg>')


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
