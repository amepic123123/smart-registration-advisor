import unittest
from pathlib import Path

from PIL import Image, ImageDraw

from symbol_reader import LETTERS, SIZE, read_symbol


def cell(letter, sign="", column=8):
    """A photo cell made from a stored shape, with an optional sign on its left."""
    with Image.open(Path(__file__).parent.parent / "symbols.png") as sheet:
        y = LETTERS.index(letter) * SIZE
        glyph = sheet.convert("L").crop((column*SIZE, y, (column+1)*SIZE, y+SIZE)).point(lambda v: 255-v)
    image = Image.new("L", (100, 26), 255)
    image.paste(glyph, (50, 3))
    draw = ImageDraw.Draw(image)
    if sign:
        draw.line((35, 13, 43, 13), fill=30, width=2)
    if sign == "+":
        draw.line((39, 9, 39, 17), fill=30, width=2)
    return image


class SymbolTests(unittest.TestCase):
    def test_letters_and_signs(self):
        for letter in LETTERS:
            for sign in ("", "+", "-"):
                with self.subTest(letter + sign):
                    self.assertEqual(read_symbol(cell(letter, sign)), letter + sign)

    def test_unclear_cells_are_refused(self):
        faint = cell("A")
        ImageDraw.Draw(faint).line((35, 13, 43, 13), fill=170, width=1)  # a sign that is almost lost
        many = cell("B", "+")
        ImageDraw.Draw(many).rectangle((10, 5, 20, 15), fill=30)
        box = Image.new("L", (100, 26), 255)
        ImageDraw.Draw(box).rectangle((40, 5, 60, 20), fill=30)
        for name, image in (("blank", Image.new("L", (100, 26), 255)), ("faint sign", faint), ("three parts", many), ("box", box)):
            with self.subTest(name):
                self.assertIsNone(read_symbol(image))
