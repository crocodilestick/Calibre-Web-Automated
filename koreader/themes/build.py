"""Draw the Night Shelf look for KOReader's Bookshelf and Bookends plugins.

Draws the wallpapers, the plank and the page's paper, and makes the version for black and white
screens in "Greyscale", laid out as here. A device with such a screen gets those files on top:

    python koreader/themes/build.py

The ornaments (.svg), colours.json, theme.json and night_shelf.lua are edited by hand.
cps/koreader_bundle.py puts it all in the download.
Needs Pillow and numpy.
"""

import json
import re
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, PngImagePlugin

PACK = Path(__file__).parent / "Night Shelf"
THEME = PACK / "theme"
PAGE = Path(__file__).parent / "Night Shelf reading page"

GREYSCALE = Path(__file__).parent / "Greyscale"

# Bookends repeats an image that is at most half the screen each way.
PAPER_TILE = 240

# Kobo Libra Colour and Paperwhite are close to this shape; Bookshelf stretches the rest.
SCREEN = (1264, 1680)

# Bookshelf splits a plank image into three equal bands: above the plank, the plank,
# below it. The books stand in front of the plank band, near its lower edge.
BAND = 120
# The plank band is a top, which cwanightshelf.lua flattens to a line, and from here on a front.
FRONT = BAND * 8 // 10
PLANK_WIDTH = 1400
END_WIDTH = 290
END_MARGIN = 70  # empty pixels outside the plank's end


def flat(path, size, colour):
    """One colour: any pattern leaves ghosts on e-ink."""
    Image.new("RGB", size, colour).quantize(2).save(path, optimize=True)


def board(wood, lip):
    """The whole plank, before it is cut in three: flat, with a light edge and no shadow, which
    e-ink shows as dots."""
    plank = np.zeros((3 * BAND, PLANK_WIDTH, 4))
    plank[BAND : 2 * BAND, :, :3] = wood
    plank[BAND : BAND + FRONT, :, :3] = lip
    plank[BAND : 2 * BAND, :, 3] = 255
    return plank


def planks(name, plank, theme=THEME):
    """A plank's three pieces. Bookshelf lists one with a name of its own as another plank."""

    def save(file, pixels, note=None):
        info = PngImagePlugin.PngInfo()
        if note:
            info.add_text("bookshelf", note)
        image = Image.fromarray(pixels.clip(0, 255).astype("uint8"), "RGBA")
        image.save(theme / file, optimize=True, pnginfo=info)

    save(f"{name}.middle.png", plank[:, END_WIDTH:-END_WIDTH])

    # An end: empty margin, a rounded corner, then a fade into the middle piece, which Bookshelf
    # bevels by as much as the front is high. The front's 24 rows are shown almost as high and
    # a sixth as wide as drawn here, so the corners are drawn as ellipses.
    end = plank[:, :END_WIDTH].copy()
    x = np.arange(END_WIDTH)
    end[..., 3] *= np.where(x < END_MARGIN, 0, np.clip((END_WIDTH - 15 - x) / 65, 0, 1))
    corner = Image.new("L", (END_WIDTH, 3 * BAND), 0)
    draw = ImageDraw.Draw(corner)
    top, foot, wide, high = BAND + FRONT, 2 * BAND - 1, 20, 4
    draw.rectangle((END_MARGIN + wide, BAND, END_WIDTH, foot), fill=255)
    draw.rectangle((END_MARGIN, top + high, END_WIDTH, foot - high), fill=255)
    draw.ellipse((END_MARGIN, top, END_MARGIN + 2 * wide, top + 2 * high), fill=255)
    draw.ellipse((END_MARGIN, foot - 2 * high, END_MARGIN + 2 * wide, foot), fill=255)
    end[..., 3] *= np.asarray(corner) / 255
    note = f"plank_end={END_MARGIN}"
    save(f"{name}.left.png", end, note)
    save(f"{name}.right.png", end[:, ::-1], note)


# E-ink shows 16 greys, #000000, #111111 and so on; it mixes dots for any other, which looks muddy.
# So black and white screens get a white page, black letters and few greys. First the names in
# colours.json, by day and by night.
GREY_NAMES = {
    ("#FFFFFF", "#000000"): ["page", "menu bar", "panel", "module card", "selected shelf text",
                             "badge text", "folder label"],
    ("#000000", "#FFFFFF"): ["text", "panel text", "selected shelf", "selection", "progress bar",
                             "rating stars", "favourite star", "favourite heart", "bookmark",
                             "badge background", "folder text"],
    ("#555555", "#AAAAAA"): ["finished bookmark", "module border"],
    ("#CCCCCC", "#444444"): ["progress track"],
    ("#333333", "#CCCCCC"): ["plank"],
}  # fmt: skip
# The reading page writes its night colours as their negative, so both looks have the same here.
GREY_PAGE = {
    "#13241F": "#000000", "#121B30": "#000000",  # the title
    "#44574F": "#333333", "#624D57": "#333333",  # small print
    "#8A5F12": "#000000", "#1F4FB5": "#000000",  # brass
    "#CCCCCC": "#CCCCCC", "#D4BDC6": "#CCCCCC",  # the bar's track
    "#FFFFFF": "#FFFFFF", "#F1E5E8": "#FFFFFF",  # paper
}  # fmt: skip


def grey_ornament(colour):
    """Greys that show on white and on black."""
    r, g, b = (int(colour[i : i + 2], 16) for i in (1, 3, 5))
    light = 0.299 * r + 0.587 * g + 0.114 * b
    return next(
        grey
        for top, grey in ((30, "#333333"), (105, "#555555"), (150, "#888888"), (256, "#BBBBBB"))
        if light < top
    )


def greyscale():
    pack, page = GREYSCALE / PACK.name, GREYSCALE / PAGE.name
    (pack / "theme").mkdir(parents=True, exist_ok=True)
    page.mkdir(exist_ok=True)
    looks = {
        look: {name: pair[i] for pair, names in GREY_NAMES.items() for name in names}
        for i, look in enumerate(("day", "night"))
    }
    (pack / "theme" / "colours.json").write_text(json.dumps(looks, indent="\t") + "\n")
    flat(pack / "theme" / "wallpaper.png", SCREEN, "#ffffff")
    flat(pack / "theme" / "wallpaper.dark.png", SCREEN, "#000000")
    planks("plank", board((51,) * 3, (51,) * 3), pack / "theme")
    planks("plank.night", board((204,) * 3, (204,) * 3), pack / "theme")
    for svg in sorted(PACK.glob("*.svg")):
        grey = re.sub(r"#[0-9a-fA-F]{6}\b", lambda m: grey_ornament(m[0]), svg.read_text())
        (pack / svg.name).write_text(grey)
    preset = (PAGE / "night_shelf.lua").read_text()
    head, body = preset.split("return {", 1)
    body = re.sub(r"#[0-9A-F]{6}", lambda m: GREY_PAGE[m[0]], body)
    note = "-- The Night Shelf reading page for black and white screens, made by koreader/themes/build.py.\n"
    (page / "night_shelf.lua").write_text(note + "return {" + body)


if __name__ == "__main__":
    flat(THEME / "wallpaper.png", SCREEN, "#ffffff")  # colour e-ink makes a muddy cream
    flat(THEME / "wallpaper.dark.png", SCREEN, "#0e1a17")
    planks("plank", board((138, 100, 64), (185, 140, 92)))
    planks("plank.night", board((74, 52, 35), (122, 87, 52)))
    flat(PAGE / "Night Shelf.png", (PAPER_TILE, PAPER_TILE), "#ffffff")
    flat(PAGE / "Night Shelf.dark.png", (PAPER_TILE, PAPER_TILE), "#0e1a17")
    greyscale()
