# Night Shelf for KOReader

The CWA 5.0 look on an e-reader, in two parts. Each works without the other. They hold pictures, colours and fonts, and no code of their own.

| Part | Plugin it needs | What it changes |
| --- | --- | --- |
| `Night Shelf` | [Bookshelf](https://github.com/AndyHazz/bookshelf.koplugin) (KOReader 2025.08 or newer) | The library: wallpaper, walnut plank, five ornaments, colours |
| `Night Shelf reading page` | [Bookends](https://github.com/AndyHazz/bookends.koplugin) 6 | The page while you read: title, clock, time left, progress bar, paper |

## Install

In CWA, open Settings > KOReader, tick **The CWA look** under the plugin and press Download. `cps/koreader_bundle.py` puts these files inside the CWA plugin, and its `cwalook.lua` copies them into place and switches them on after asking.

By hand, into KOReader's own folder (on a Kobo: `.adds/koreader`):

| From here | To |
| --- | --- |
| `Night Shelf/` | `settings/bookshelf/ornaments/Night Shelf/` |
| `Night Shelf reading page/night_shelf.lua` | `settings/bookends_presets/` |
| `Night Shelf reading page/*.png` | `settings/bookends_backgrounds/` |
| `cps/fonts/*` | `fonts/` |

Then choose **Night Shelf** in Bookshelf's Theme library, in Bookends' preset library and under Bookends settings > Page background. The paper shows in EPUBs and other books without fixed pages.

A theme pack can't change how books and tabs are drawn. `cwanightshelf.lua` in the CWA plugin does that while this theme is on, around Bookshelf 7.0.2's own functions: no page edges, gradients or soft shadows, books from the left, a plank they stand on, plain tabs, spines as wide and ragged as CWA's, serif titles and sans authors on spines in the colours CWA gives the same books, a darker plank at night (`plank.night.*`, which Bookshelf also lists as a second plank), and a top panel with the author in brass and the numbers under the progress bar. A part that no longer fits a newer Bookshelf is left out, and KOReader's log names it. Check them all when raising the version.

It can't set fonts either, so `cwalook.lua` also changes Bookshelf's own settings: Space Grotesk, tabs without capitals, no bookmark on spines, and the top panel's lines. `cwabookshelf.lua` gives the CWA shelf coloured spines and puts the lamp first. Settings the user changed stay.

The library follows Bookshelf's light or dark setting. The reading page and its paper follow KOReader's night mode.

The time left in the chapter needs KOReader's Statistics plugin and stays empty until it knows your speed. If KOReader's own status bar is on, turn it off, or the two overlap.

## Change it

- `Night Shelf/*.svg`: the ornaments. The bottom six units stay empty, so they stand level with the books.
- `Night Shelf/theme/colours.json`: the colours, taken from `frontend/src/app.css`.
- `Night Shelf reading page/night_shelf.lua`: the Bookends preset. Colours for night mode are stored as their negative, because KOReader inverts the whole screen.
- `build.py`: draws the wallpapers, the plank and the paper. Wallpaper and paper are one flat colour: any pattern leaves ghosts on e-ink.
