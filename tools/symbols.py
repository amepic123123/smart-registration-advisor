"""Draw symbols.png for symbol_reader.py. Usage: python3 tools/symbols.py FONT.ttf [FONT.ttf ...]"""
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from symbol_reader import SIZE, clean, shape  # noqa: E402

ROWS = (("أ",), ("ب",), ("ج",), ("د",), ("ه", "هـ"))


def draw(text, font, size):
    cell = Image.new("L", (400, 104), 255)
    ImageDraw.Draw(cell).text((200, 52), text, font=ImageFont.truetype(font, size*4), fill=30, anchor="mm")
    return cell.resize((100, 26), Image.Resampling.BOX)


if __name__ == "__main__":
    fonts = sys.argv[1:] or sys.exit(__doc__)
    sheet = Image.new("L", (SIZE * len(fonts) * 4, SIZE * len(ROWS)))
    for y, forms in enumerate(ROWS):
        cells = [draw(form, font, size) for form in forms for font in fonts for size in (13, 20)]
        for x, cell in enumerate(cells):
            sheet.paste(shape(clean(cell)), (x*SIZE, y*SIZE))
    sheet.save(ROOT / "symbols.png", optimize=True)
