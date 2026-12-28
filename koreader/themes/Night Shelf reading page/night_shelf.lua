-- Night Shelf, a preset for KOReader's Bookends plugin.
--
-- KOReader draws night mode by turning the whole picture negative. The colours used
-- when night=on are therefore stored as their own negative: #1F4FB5 shows as brass,
-- #E0B04A. tests/unit/test_koreader_theme.py checks them.
return {
    name = "Night Shelf",
    description = "The Calibre-Web Automated look: title and clock above, time left, progress and a brass bar below. Follows night mode.",
    author = "Calibre-Web Automated",
    schema_version = 5,
    -- The pixel sizes below are for a 1264 x 1680 screen. Bookends scales them.
    px_scale = 2.107,
    px_screen = { w = 1264, h = 1680 },
    defaults = {
        font_size = 14,
        font_scale = 100,
        margin_top = 26,
        margin_bottom = 26,
        margin_left = 88,
        margin_right = 88,
        overlap_gap = 50,
    },
    positions = {
        tl = {
            lines = {
                "[if:night=on][c=#121B30]%title[/c][else][c=#13241F]%title[/c][/if]",
            },
            line_font_face = { "InstrumentSerif-Regular.ttf" },
            line_font_size = { 20 },
        },
        tc = { lines = {} },
        tr = {
            lines = {
                "[if:night=on][c=#624D57]%time_24h[/c][else][c=#44574F]%time_24h[/c][/if]",
            },
            line_font_face = { "SpaceGrotesk-Regular.ttf" },
            line_v_nudge = { 10 },
        },
        -- Everything below the text sits in this one corner: a bar in a line of its own
        -- can wait for night mode, and it only gets the full width with the others empty.
        bl = {
            lines = {
                "[if:night=on][c=#624D57][if:chap_time_left_h>0]%chap_time_left_h h %chap_time_left_m min left in chapter[else][if:chap_time_left_m>0]%chap_time_left_m min left in chapter[/if][/if][/c]%spacer[c=#1F4FB5][b]%book_pct[/b][/c][c=#624D57] · %page_num of %page_count[/c][/if]",
                "[if:night=off][c=#44574F][if:chap_time_left_h>0]%chap_time_left_h h %chap_time_left_m min left in chapter[else][if:chap_time_left_m>0]%chap_time_left_m min left in chapter[/if][/if][/c]%spacer[c=#8A5F12][b]%book_pct[/b][/c][c=#44574F] · %page_num of %page_count[/c][/if]",
                "[if:night=on]%bar[/if]",
                "[if:night=off]%bar[/if]",
            },
            line_font_face = {
                "SpaceGrotesk-Regular.ttf",
                "SpaceGrotesk-Regular.ttf",
                "SpaceGrotesk-Regular.ttf",
                "SpaceGrotesk-Regular.ttf",
            },
            line_font_size = { 14, 14, 10, 10 },
            line_bar_type = { [3] = "book", [4] = "book" },
            line_bar_style = { [3] = "solid", [4] = "solid" },
            line_bar_height = { [3] = 14, [4] = 14 },
            line_bar_chapter_ticks = { [3] = "level1", [4] = "level1" },
            line_bar_colors = {
                [3] = {
                    fill = { hex = "#1F4FB5" },
                    bg = { hex = "#D4BDC6" },
                    tick = { hex = "#F1E5E8" },
                    invert = { hex = "#F1E5E8" },
                },
                [4] = {
                    fill = { hex = "#8A5F12" },
                    bg = { hex = "#CCCCCC" },
                    tick = { hex = "#FFFFFF" },
                    invert = { hex = "#FFFFFF" },
                },
            },
        },
        bc = { lines = {} },
        br = { lines = {} },
    },
    progress_bars = {},
}
