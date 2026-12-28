"""The Night Shelf look follows the rules of KOReader's Bookshelf and Bookends plugins.

Bookshelf skips a wrong colour name or file without a message on screen, so a typo
would only show as a missing part on the device.
"""

import json
import re
from pathlib import Path

import pytest

Image = pytest.importorskip("PIL.Image")

THEMES = Path(__file__).parents[2] / "koreader" / "themes"
PACK = THEMES / "Night Shelf"
THEME = PACK / "theme"
COLOURS = json.loads((THEME / "colours.json").read_text())

# COLOUR_NAMES in Bookshelf 7.0.2, lib/bookshelf_theme_pack.lua
KNOWN = {
    "text", "progress bar", "progress track", "bookmark", "finished bookmark",
    "favourite star", "favourite heart", "rating stars", "badge text", "badge background",
    "menu bar", "module card", "module border", "panel", "panel text", "cover border",
    "selection", "cover shadow", "plank", "folder label", "folder text", "selected shelf",
    "selected shelf text", "page",
}  # fmt: skip


def luminance(colour):
    parts = [int(colour[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = (
        p / 12.92 if p <= 0.04045 else ((p + 0.055) / 1.055) ** 2.4 for p in parts
    )
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


@pytest.mark.parametrize("look", ["day", "night"])
def test_colours_are_known_and_readable(look):
    colours = COLOURS[look]
    assert set(colours) <= KNOWN
    assert all(re.fullmatch(r"#[0-9A-F]{6}", value) for value in colours.values())
    for ink, ground in [
        ("text", "page"),
        ("panel text", "panel"),
        ("text", "menu bar"),
        ("selected shelf text", "selected shelf"),
        ("badge text", "badge background"),
        ("folder text", "folder label"),
    ]:
        low, high = sorted((luminance(colours[ink]), luminance(colours[ground])))
        assert (high + 0.05) / (low + 0.05) >= 4.5, f"{look}: {ink} on {ground}"


def test_both_looks_set_the_same_colours():
    assert set(COLOURS["day"]) == set(COLOURS["night"])


@pytest.mark.parametrize("plank", ["plank", "plank.night"])
def test_plank_pieces_share_a_height_of_three_bands(plank):
    pieces = {
        name: Image.open(THEME / f"{plank}.{name}.png")
        for name in ("left", "middle", "right")
    }
    assert len({piece.height for piece in pieces.values()}) == 1
    assert pieces["middle"].height % 3 == 0
    for name in ("left", "right"):
        assert pieces[name].text == {"bookshelf": "plank_end=70"}
    # Flat: nothing below the board, where a shadow would turn into dots on e-ink.
    band = pieces["middle"].height // 3
    below = pieces["middle"].crop((0, 2 * band, pieces["middle"].width, 3 * band))
    assert below.convert("RGBA").getchannel("A").getextrema() == (0, 0)


def test_ornaments_have_a_size_and_only_plain_shapes():
    ornaments = list(PACK.glob("*.svg"))
    hero = json.loads((THEME / "theme.json").read_text())["hero"]
    assert hero in {path.stem for path in ornaments}
    for path in ornaments:
        svg = path.read_text()
        assert re.search(r'viewBox="0 0 \d+ 106"', svg), path.name
        assert not re.search(r"<(text|filter|mask|image)\b", svg), path.name


def test_wallpapers_cover_day_and_night():
    for name in ("wallpaper.png", "wallpaper.dark.png"):
        assert Image.open(THEME / name).size == (1264, 1680)


PAGE = THEMES / "Night Shelf reading page"
PRESET = (PAGE / "night_shelf.lua").read_text()
PAPER = {"on": "#0E1A17", "off": "#FFFFFF"}


def shown(colour, night):
    """The colour on screen: night mode turns the picture negative."""
    return f"#{0xFFFFFF - int(colour[1:], 16):06X}" if night == "on" else colour


@pytest.mark.parametrize("night", ["on", "off"])
def test_reading_page_text_is_readable(night):
    if night == "on":
        spans = re.findall(r'\[if:night=on\](.*?)(?:\[else\]\[c=#|\[/if\]",)', PRESET)
    else:
        spans = re.findall(r'\[if:night=off\](.*?)\[/if\]",', PRESET)
        spans += re.findall(r"\[else\](\[c=#.*?)\[/if\]", PRESET)
    colours = {
        shown(found, night)
        for span in spans
        for found in re.findall(r"\[c=(#[0-9A-F]{6})\]", span)
    }
    assert colours == (
        {"#EDE4CF", "#9DB2A8", "#E0B04A"}
        if night == "on"
        else {"#13241F", "#44574F", "#8A5F12"}
    )
    for ink in colours:
        low, high = sorted((luminance(ink), luminance(PAPER[night])))
        assert (high + 0.05) / (low + 0.05) >= 4.5, f"night={night}: {ink}"


@pytest.mark.parametrize("line, night", [(3, "on"), (4, "off")])
def test_reading_page_bar_colours(line, night):
    block = PRESET.split("line_bar_colors")[1].split(f"[{line}] = {{")[1]
    bar = {
        name: shown(colour, night)
        for name, colour in re.findall(r'(\w+) = \{ hex = "(#[0-9A-F]{6})"', block)[:4]
    }
    assert bar["fill"] == {"on": "#E0B04A", "off": "#8A5F12"}[night]
    assert bar["tick"] == bar["invert"] == PAPER[night]


def test_reading_page_tags_are_closed():
    """Bookends prints a line with an unclosed tag as plain text."""
    for line in re.findall(r'"(\[if:.*)",', PRESET):
        assert line.count("[if:") == line.count("[/if]")
        assert line.count("[c=") == line.count("[/c]")
        assert line.count("[b]") == line.count("[/b]")


def test_paper_is_small_enough_to_repeat():
    """Bookends stretches an image larger than half the screen; a Kindle is 1236 wide."""
    for name in ("Night Shelf.png", "Night Shelf.dark.png"):
        width, height = Image.open(PAGE / name).size
        assert max(width, height) <= 618


def test_the_preset_finds_its_fonts():
    from cps.koreader_bundle import look_files

    places = {place for place, _source in look_files()}
    for font in re.findall(r'"([\w-]+\.ttf)"', PRESET):
        assert f"fonts/{font}" in places


def test_the_margins_leave_room_for_the_lines():
    """Pixels on the preset's screen: measured on a Kobo, the title needs 57 and the lines below 75."""
    look = THEMES.parent / "plugins" / "cwasync.koplugin" / "cwalook.lua"
    margin = int(re.search(r"local MARGIN = (\d+)", look.read_text())[1])
    scale = float(re.search(r"px_scale = ([\d.]+)", PRESET)[1])
    top, bottom = (
        int(re.search(rf"margin_{side} = (\d+)", PRESET)[1])
        for side in ("top", "bottom")
    )
    assert margin * scale > max(top + 57, bottom + 75) + 6


GREYSCALE = THEMES / "Greyscale"


def test_greyscale_files_replace_ones_of_the_look():
    files = [
        path.relative_to(GREYSCALE) for path in GREYSCALE.rglob("*") if path.is_file()
    ]
    assert files and all((THEMES / path).is_file() for path in files)
    assert {path.name for path in files if path.suffix == ".svg"} == {
        path.name for path in PACK.glob("*.svg")
    }


def test_greyscale_colours_are_clear_and_never_mixed_from_dots():
    looks = json.loads((GREYSCALE / "Night Shelf/theme/colours.json").read_text())
    for look, page, text in (
        ("day", "#FFFFFF", "#000000"),
        ("night", "#000000", "#FFFFFF"),
    ):
        assert set(looks[look]) == set(COLOURS[look])
        assert (looks[look]["page"], looks[look]["text"]) == (page, text)
    texts = [
        path.read_text()
        for path in GREYSCALE.rglob("*")
        if path.suffix in (".svg", ".json", ".lua")
    ]
    for r, g, b in re.findall(
        r"#([0-9A-Fa-f]{2})([0-9A-Fa-f]{2})([0-9A-Fa-f]{2})\b", " ".join(texts)
    ):
        assert r == g == b and int(r, 16) % 17 == 0


def test_the_download_has_both_versions():
    from cps.koreader_bundle import look_files

    places = {place for place, _source in look_files()}
    grey = {
        place.removeprefix("greyscale/")
        for place in places
        if place.startswith("greyscale/")
    }
    assert "settings/bookends_presets/night_shelf.lua" in grey
    assert "settings/bookshelf/ornaments/Night Shelf/theme/colours.json" in grey
    assert grey <= places


def test_the_kindle_book_has_a_cover_and_starts_koreader():
    import base64
    import io

    script = (THEMES.parent / "plugins/cwasync.koplugin/kindle/Calibre-Web Automated.sh").read_text()
    lines = script.splitlines()
    assert lines[0] == "#!/bin/sh"
    assert lines[1] == "# Name: Calibre-Web Automated"
    icon = next(line for line in lines if line.startswith("# Icon: "))
    kind, data = icon.removeprefix("# Icon: data:image/").split(";base64,")
    image = Image.open(io.BytesIO(base64.b64decode(data)))
    assert (kind, image.format, image.size) == ("png", "PNG", (310, 496))
    assert "\n/mnt/us/koreader/koreader.sh --kual --framework_stop\n" in script
