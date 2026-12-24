"""Read one Arabic grade symbol (أ ب ج د هـ, with + or -) from a photo cell, or refuse.

Tesseract cannot read single Arabic letters. Five letters are few enough to compare with
stored shapes: symbols.png has one row per letter, drawn in common fonts by tools/symbols.py.
"""
import math
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageFilter

LETTERS = "ABCDF"  # the rows of symbols.png: أ ب ج د هـ
SIZE = 20
_SCORE, _MARGIN = .8, .1  # no wrong answer in 960 cells whose fonts were left out of the shapes
_BOX = Image.Resampling.BOX


def clean(cell):
    """Full contrast at four times the size, or None for a blank cell."""
    low, high = cell.getextrema()
    if high - low < 70:
        return None
    cell = cell.point(lambda v: round((v-low) * 255 / (high-low)))
    return cell.resize((cell.width*4, cell.height*4), Image.Resampling.BICUBIC)


def shape(image):
    """The ink on a small square that keeps its proportions."""
    ink = image.point(lambda v: 255-v)
    ink = ink.crop(ink.point(lambda v: 255 * (v > 110)).getbbox())
    side = max(ink.size)
    square = Image.new("L", (side, side))
    square.paste(ink, ((side-ink.width)//2, (side-ink.height)//2))
    return square.resize((SIZE, SIZE), _BOX).filter(ImageFilter.GaussianBlur(.8))


def _vector(image):
    values = image.tobytes()
    mean = sum(values) / len(values)
    length = math.sqrt(sum((v-mean)**2 for v in values))
    return [(v-mean) / length for v in values] if length else None


@lru_cache(1)
def _shapes():
    with Image.open(Path(__file__).with_name("symbols.png")) as sheet:
        cells = [(letter, _vector(sheet.crop((x, y*SIZE, x+SIZE, (y+1)*SIZE))))
                 for y, letter in enumerate(LETTERS) for x in range(0, sheet.width, SIZE)]
    return [(letter, vector) for letter, vector in cells if vector]


def _runs(image, level):
    """Boxes of ink separated by an empty column."""
    ink = image.point(lambda v: 255 * (v < level))
    pixels, found, start = ink.tobytes(), [], None
    for x in range(ink.width+1):
        dark = x < ink.width and any(pixels[x::ink.width])
        if dark and start is None:
            start = x
        elif not dark and start is not None:
            _, top, _, bottom = ink.crop((start, 0, x, ink.height)).getbbox()
            found.append((start, top, x, bottom))
            start = None
    return found


def _sign(image, box, letter):
    width, height, tall = box[2]-box[0], box[3]-box[1], letter[3]-letter[1]
    if height <= .6*width and height <= .35*tall and width >= .15*tall:
        return "-"
    if .7 <= width/height <= 1.4 and height >= .2*tall:
        at = image.crop(box).resize((9, 9), _BOX).getpixel
        corners = [(x, y) for x in (0, 1, 7, 8) for y in (0, 1, 7, 8) if (x in (0, 8)) == (y in (0, 8))]
        if min(map(at, corners)) > 170 and max(map(at, ((4, 4), (4, 1), (4, 7), (1, 4), (7, 4)))) < 150:
            return "+"
    return None


def read_symbol(cell):
    """A Latin grade such as "D+", or None whenever the cell is not clear."""
    image = clean(cell)
    if image is None:
        return None
    # Faint ink that a strict level misses may be a sign: without it, أ- would become أ.
    firm, faint = _runs(image, 128), _runs(image, 205)
    if len(firm) != len(faint) or len(firm) not in (1, 2):
        return None
    sign, letter = "", 0
    if len(firm) == 2:
        signs = [(s, 1-i) for i in (0, 1) if (s := _sign(image, firm[i], firm[1-i]))
                 and s == _sign(image, faint[i], faint[1-i])]  # a thin + can lose its upright
        if len(signs) != 1:
            return None
        sign, letter = signs[0]
    glyph = image.crop(faint[letter])
    # Thin or blurred strokes must give the same letter when drawn darker.
    found = {_letter(glyph), _letter(glyph.point(lambda v: max(0, 2*v - 255)))}
    best = found.pop()
    return best + sign if best and not found else None


def _letter(glyph):
    vector = _vector(shape(glyph))
    if not vector:
        return None
    scores = dict.fromkeys(LETTERS, -1.0)
    for name, known in _shapes():
        scores[name] = max(scores[name], sum(a*b for a, b in zip(vector, known)))
    second, best = sorted(scores, key=scores.get)[-2:]
    return best if scores[best] >= _SCORE and scores[best]-scores[second] >= _MARGIN else None
