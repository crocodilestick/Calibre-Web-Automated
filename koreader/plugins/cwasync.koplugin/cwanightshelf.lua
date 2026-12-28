--[[--
The parts of the Night Shelf look that a Bookshelf theme can't set: spines without page edges,
printed like CWA's, books that start at the left, a plank they stand on, flat covers on a plank
of their own, plain tabs with a line under them, CWA's colours and icons, and a top panel laid out
like the web app's.

Bookshelf keeps its drawing code in modules, so ours goes around a few of their functions, in
memory only: its files stay as they are, and its updater works. Each change is made for itself,
applies while the Night Shelf theme is on, and is left out when its function is gone or fails,
which leaves Bookshelf's own drawing. The names are those of Bookshelf 7.0.2.
--]]

local bit = require("bit")
local Size = require("ui/size")
local logger = require("logger")
local _ = require("gettext")

local SERIF, SANS = "InstrumentSerif-Regular.ttf", "SpaceGrotesk-Regular.ttf"
local THEME = "Night Shelf"

local Night = {}

local function lib(name) return require("lib/bookshelf_" .. name) end

--- Whether the look is on; asked for with every drawing, so a change of theme counts at once.
local function is_on()
    return lib("settings_store").read("library_theme") == THEME
end

--- Put make(original) in the place of a function, if there is one. KOReader wraps a plugin's own
--- event handlers in a table that can be called.
local function around(owner, name, make)
    local original = owner[name]
    local wrapped = type(original) == "table" and getmetatable(original)
    if type(original) ~= "function" and not (wrapped and wrapped.__call) then error("no " .. name, 0) end
    owner[name] = make(original)
end

--- Do something extra; when it fails, say so once and don't try again.
local failed = {}
local function extra(name, fn)
    if failed[name] then return end
    local ok, err = pcall(fn)
    if not ok then
        failed[name] = true
        logger.warn("CWA: the Night Shelf look goes without its", name, err)
    end
end

local changes = {}

--- Black and white screens go for clear letters: a white page, black ink and few greys. Most of
--- it is in the files under koreader/themes/Greyscale.
local function is_grey() return not require("device").screen:isColorEnabled() end

--- Colour e-ink keeps a coloured shadow of what was there before, and Bookshelf's quiet refresh
--- leaves it. Its "Ghostbusters" setting flashes what changes, in the panel's own way for colour.
local function flashes_colour()
    if not is_on() then return false end
    local Ghost = lib("anti_ghost")
    return Ghost.colourFlash() and Ghost.busting()
end

--- Run what redraws a part of the shelf, with a flash of that part where the screen needs it.
--- `colour`: the panel's flash for colour, not the one in greys.
local function flashing(colour, redraw, ...)
    local UIManager = require("ui/uimanager")
    local set_dirty = UIManager.setDirty
    local dark = require("device").screen.night_mode == true
    local weak = { ui = true, flashui = dark, partial = dark }
    local function stronger(mode, region, dither)
        if not weak[mode] or region and region.w == 0 then return mode, region, dither end
        return "full", region, colour or dither -- dithered: that is how KOReader asks for the colour flash
    end
    UIManager.setDirty = function(manager, widget, mode, ...)
        if type(mode) == "function" then
            return set_dirty(manager, widget, function() return stronger(mode()) end)
        end
        return set_dirty(manager, widget, stronger(mode, ...))
    end
    local result = { pcall(redraw, ...) }
    UIManager.setDirty = set_dirty
    if not result[1] then error(result[2], 0) end
    return unpack(result, 2, table.maxn(result))
end

local function with_flash(redraw, ...)
    if not flashes_colour() then return redraw(...) end
    return flashing(true, redraw, ...)
end

--- Flash the whole screen once, together with what is waiting to be shown: KOReader makes one
--- refresh of those that overlap, in the strongest way asked for.
local function flash_screen()
    require("ui/uimanager"):setDirty(nil, "full", nil, true)
end

--- The way back from a book: Bookshelf shows the shelf as it was, then the closed book's new
--- numbers, then the books in their new order, all quietly. One flash follows the last of them.
local back = { read = true, waiting = false } -- a page of text was on the screen; its flash is due
local function flash_after_book()
    if not back.waiting then return end
    back.waiting = false
    require("ui/uimanager"):unschedule(flash_after_book)
    if flashes_colour() then flash_screen() end
end

--- Whether a window of ours flashes where it was when it closes.
function Night.flashes()
    local ok, yes = pcall(flashes_colour)
    return ok and yes or false
end

--- The web app's quiet ink, for what stands beside the main thing. Bookshelf wants a night colour
--- as its negative.
local function quiet_ink()
    local Progress = lib("cover_progress")
    if is_grey() then return Progress.resolvePicked({ hex = "#333333" }) end -- both looks: the negative of a light grey
    return Progress.resolvePicked({ hex = Progress.theme() and "#624D57" or "#44574F" })
end

--- The look's colours and ways to paint with them, for a card of our own; nil while it is off.
function Night.colours()
    if not is_on() then return nil end
    local Progress, bars = lib("cover_progress"), lib("cover_progress").resolvedColors()
    local function pick(day, night_negative, grey)
        if is_grey() then return Progress.resolvePicked({ hex = grey }) end
        return Progress.resolvePicked({ hex = Progress.theme() and night_negative or day })
    end
    return { ink = pick("#13241F", "#121B30", "#000000"), paper = pick("#FFFFFF", "#F1E5E8", "#FFFFFF"), quiet = quiet_ink(),
             brass = bars.fill, track = bars.track, own_fonts = true,
             Text = lib("colour_text"), rect = lib("color").paintRect }
end

local function colour_texts(widget, ink)
    if widget.text then widget.fgcolor = ink end
    for _i, child in ipairs(widget) do
        if type(child) == "table" then colour_texts(child, ink) end
    end
end

--- Put make() in the place of the widget that shows this text.
local function swap_text(widget, text, make)
    for i, child in ipairs(widget) do
        if type(child) == "table" then
            if child.text == text then
                widget[i] = make()
                return true
            end
            if swap_text(child, text, make) then return true end
        end
    end
end

--- One of our icons, in a colour.
local ICONS = debug.getinfo(1, "S").source:match("^@(.*/)") .. "icons/"
local function icon_of(name, width, height, ink)
    local icon = require("ui/widget/iconwidget"):new{ file = ICONS .. name .. ".svg", width = width, height = height, alpha = true }
    return lib("wallpaper").tintIcon(ink, icon)
end

--- Bookshelf looks at the shelf from above: page edges on top of the books, a deep board.
--- CWA looks straight at it.
changes["flat shelf"] = function()
    around(lib("spine_layout"), "topEdgeHeight", function(original)
        return function(...)
            if is_on() then return 0 end
            return original(...)
        end
    end)
    local Shelf = lib("spine_shelf")
    around(Shelf, "plankInset", function(original)
        return function(...)
            if is_on() then return 0 end
            return original(...)
        end
    end)
    around(Shelf, "plankFace", function(original)
        return function(height)
            local face = original(height)
            return is_on() and math.floor(face * 1.7) or face
        end
    end)
end

--- Bookshelf centres a row by the widths of its books. The last one counts as very wide while it
--- adds them up, which leaves no room to share out: the row starts at its margin.
changes["books from the left"] = function()
    local widened, width
    local function restore()
        if widened then widened.w, widened = width, nil end
    end
    around(lib("spine_shelf"), "plankUnit", function(original) -- the next thing it asks for
        return function(...)
            restore()
            return original(...)
        end
    end)
    around(lib("spine_colors"), "apply", function(original) -- the last thing before it adds up
        return function(entries, first, last, ...)
            restore()
            original(entries, first, last, ...)
            local entry = is_on() and entries[last]
            if entry and type(entry.w) == "number" then
                widened, width = entry, entry.w
                entry.w = width + 100000
            end
        end
    end)
end

-- Same list and order as SPINE_PALETTE in frontend/src/lib/spines.ts; a test checks.
Night.PALETTE = { "#c1543a", "#e0b04a", "#6c8fb8", "#ede4cf", "#2f5d50", "#8a3b4e", "#d08b5b", "#3c4a6b", "#a9b98a", "#5a4b7a" }
-- The same books on a black and white screen, in greys e-ink has: white letters
-- up to #555555, black on the others. Bookshelf draws an outline, so a white book shows on a white page.
Night.GREYS = { "#555555", "#dddddd", "#bbbbbb", "#ffffff", "#111111", "#333333", "#bbbbbb", "#222222", "#dddddd", "#444444" }

local function rgb(hex)
    return tonumber(hex:sub(2, 3), 16), tonumber(hex:sub(4, 5), 16), tonumber(hex:sub(6, 7), 16)
end

--- spines.ts's hash (FNV-1a), which goes by JavaScript's characters: UTF-16.
function Night.hash(text)
    local h = 2166136261
    local function add(unit)
        h = bit.bxor(h, unit) % 4294967296
        h = (h * 403 + (h % 256) * 16777216) % 4294967296 -- times 16777619, in parts a number holds
    end
    for char in text:gmatch("[%z\1-\127\194-\244][\128-\191]*") do
        local first = char:byte()
        local code = first < 128 and first or first < 224 and first - 192 or first < 240 and first - 224 or first - 240
        for i = 2, #char do code = code * 64 + char:byte(i) - 128 end
        if code < 65536 then
            add(code)
        else
            add(55296 + math.floor((code - 65536) / 1024))
            add(56320 + (code - 65536) % 1024)
        end
    end
    return h
end

--- Bookshelf's own cloths are dark, for its white lettering; ours has two inks.
changes["CWA's colours"] = function()
    around(lib("spine_colors"), "colorAt", function(original)
        return function(spec, i, n, path)
            if spec.mode ~= "random" or not is_on() then return original(spec, i, n, path) end
            local seed = require("cwabookshelf").seed(path) or tostring(path)
            local cloths = is_grey() and Night.GREYS or Night.PALETTE
            return rgb(cloths[Night.hash(seed) % #cloths + 1])
        end
    end)
end

--- When a book is closed, Bookshelf paints its spine again by itself, in its cover's colour whatever
--- the shelf's colours are.
changes["same colour after reading"] = function()
    local Shelf, spec = lib("spine_shelf"), nil
    around(Shelf, "shownLook", function(original)
        return function(book, ...)
            local look = original(book, ...)
            if not spec or not look or not book.filepath then return look end
            local own = {}
            for name, value in pairs(look) do own[name] = value end
            own.r, own.g, own.b = lib("spine_colors").colorAt(spec, 1, 1, book.filepath)
            return own
        end
    end)
    around(lib("widget"), "_refreshSpineSlotInPlace", function(original)
        return function(widget, ...)
            local colors = is_on() and widget:_spineColors()
            spec = colors and colors.mode == "random" and colors or nil
            local ok, done = pcall(original, widget, ...)
            spec = nil
            if not ok then error(done, 0) end
            return done
        end
    end)
end

--- Bookshelf rounds its spines with a gradient and puts soft shadows between them, which e-ink
--- shows as noise. Ours are one flat colour.
changes["flat cloth"] = function()
    local Shelf = lib("spine_shelf")
    around(Shelf._SpineBookSlot, "_renderIntoAt", function(original)
        return function(slot, ...)
            local entry = slot.entry
            local look = entry.look
            if not look or not is_on() then return original(slot, ...) end
            local flat, room = {}, rawget(slot, "lift_headroom")
            for name, value in pairs(look) do flat[name] = value end
            flat.binding_skin = { shade = 0 } -- how much of the gradient a paperback keeps: none
            -- A chosen book rises above its row, but the picture Bookshelf keeps of it ends there and
            -- cuts off the head of a tall one, as ours are. Without that room it gets a little shorter.
            entry.look, slot.lift_headroom = flat, 0
            local ok, err = pcall(original, slot, ...)
            entry.look, slot.lift_headroom = look, room
            if not ok then error(err, 0) end
        end
    end)
    -- Bookshelf keeps drawn spines: another theme's must not turn up in ours, nor ours there, nor
    -- one with the file name of a book whose title is known by now.
    around(Shelf._SpineBookSlot, "_renderKey", function(original)
        return function(slot, ...)
            local key, entry = original(slot, ...), slot.entry or {}
            return is_on() and table.concat({ key, "CWA", tostring(entry.label), tostring(entry.author) }, "|") or key
        end
    end)
    around(Shelf, "shadowsEnabled", function(original)
        return function(...) return not is_on() and original(...) end
    end)
end

--- How big spines.ts draws a book, against its tallest: width, height, both of 240.
function Night.size(seed, pages)
    local h = Night.hash(seed)
    local width
    if pages and pages > 0 then
        width = 24 + 40 * math.log(1 + 2 * math.min(pages / 1500, 1)) / math.log(3)
    else
        local _title, letters = (seed:match("^%d+:(.*)$") or seed:match("([^/]*)$")):gsub("[^\128-\191]", "")
        width = 30 + math.min(letters, 30) * 0.6 + math.floor(h / 16) % 10
    end
    return width, 128 + math.floor(h / 256) % 112
end

--- Bookshelf's spines are thin, and as tall as their covers. Ours are as wide as in CWA, with
--- room for a long title, and ragged, though less so: a short spine cuts its title.
changes["wide spines"] = function()
    local Shelf, Layout = lib("spine_shelf"), lib("spine_layout")
    local same, width, height -- of the book being measured: bookShape, bookScale, then its height and width
    local stood -- its height again, for a book that shows its cover
    local function size_of(book)
        local seed = require("cwabookshelf").seed(book.filepath) or book.filepath
        return Night.size(seed, tonumber(book.page_count))
    end
    around(Shelf, "bookShape", function(original)
        return function(look, pages, same_size, ...)
            same = same_size
            return original(look, pages, same_size, ...)
        end
    end)
    around(Shelf, "bookScale", function(original)
        return function(sizes, book, ...)
            width, height = nil, nil
            if is_on() and not same and book and book.filepath then width, height = size_of(book) end
            stood = height
            return original(sizes, book, ...)
        end
    end)
    around(Layout, "spineHeight", function(original)
        return function(row, ...)
            if not height then return original(row, ...) end
            local tall = 0.76 + 0.22 * (height - 128) / 111
            height = nil
            return math.max(1, math.floor(row * tall))
        end
    end)
    -- A cover's width comes from its height, so that has to be the same one.
    around(Shelf, "faceOutCover", function(original)
        return function(...)
            height, stood = stood, nil
            local tall, wide = original(...)
            height = nil
            return tall, wide
        end
    end)
    around(Shelf, "faceOutSlot", function(original) -- the same for covers drawn ahead
        return function(book, row, same_size, ...)
            stood = nil
            if is_on() and not same_size and book and book.filepath then
                local _wide, tall = size_of(book)
                stood = tall
            end
            return original(book, row, same_size, ...)
        end
    end)
    around(Layout, "spineWidthDp", function(original)
        return function(pages, ...)
            local dp = width
            width = nil
            if dp then return dp * 0.8 end
            local usual = original(pages, ...)
            -- Without pages it asks for the usual book, which sets the size of the titles.
            return not pages and is_on() and usual * 1.1 or usual
        end
    end)
end

--- A series of two or three books leaves gaps in its tile. Bookshelf fills them with a gradient
--- of the covers' colours; ours is the strongest of them alone.
changes["flat gaps"] = function()
    around(lib("stack_display"), "pickPalette", function(original)
        return function(hist, stops, ...) return original(hist, is_on() and 1 or stops, ...) end
    end)
end

--- Covers lie flat on the wall: no shadow, a quiet edge in place of the black frame, and no
--- block of pages on top of one that stands among spines.
changes["flat covers"] = function()
    local Cover = lib("spine_widget")
    around(Cover, "_noShadow", function(original)
        return function(...) return is_on() or original(...) end
    end)
    around(Cover, "_wrapCoverInCard", function(original)
        return function(cover, ...)
            local widget = original(cover, ...)
            local card = is_on() and cover._cover_card
            if card and not card.fade_by then
                card.border_color = is_grey() and quiet_ink() or lib("cover_progress").resolvedColors().track
                card.radius = math.min(card.radius, lib("space").px(2))
            end
            return widget
        end
    end)
    around(lib("spine_shelf"), "rowWidget", function(original)
        return function(opts, ...)
            if is_on() and opts.row then
                for i = opts.row.first, opts.row.last do
                    local entry = opts.plan.entries[i]
                    if entry and entry.face_out then entry.depth = 0 end
                end
            end
            return original(opts, ...)
        end
    end)
end

--- The bar at the foot of a cover says how far a book is, so it needs no bookmark hanging over the
--- plank as well, and a finished one has its mark on the cover. What the user chose stays.
changes["marks on covers"] = function()
    around(lib("cover_progress"), "decide", function(original)
        return function(book, surface, ...)
            local marks = original(book, surface, ...)
            if type(marks) ~= "table" or not is_on() then return marks end
            if marks.glyph == "in_progress" and lib("cover_marks").shown("progress_bar", surface) then
                marks.glyph, marks.bar = nil, true -- an empty bar for a book opened without a known place
            end
            if marks.glyph == "complete_bookmark" and lib("settings_store").read("progress_badge_style") == nil then
                marks.glyph = "complete_tickbox"
            end
            return marks
        end
    end)
end

--- Paint a widget somewhere else than its parent does: x, y = place(widget, x, y).
local function painted_at(widget, place)
    local paint = widget.paintTo
    widget.paintTo = function(self, bb, x, y) return paint(self, bb, place(self, x, y)) end
end

--- Rows of covers stand on the plank too, with their titles under it, from the left.
changes["covers on the plank"] = function()
    local Shelf, Geom = lib("spine_shelf"), require("ui/geometry")
    around(lib("shelf_row"), "new", function(original)
        return function(opts, ...)
            local width, height, slots = opts.width, opts.height, opts.n_slots or 4
            -- Rows without badges are those of a small module.
            local plank = width and height and slots > 1 and not opts.no_badges and is_on()
                and Shelf.plankDesignWidget(width, height)
            if not plank then return original(opts, ...) end

            local face, margin = Shelf.plankFace(height), Shelf.plankUnit(height)
            local items, gap = opts.items, opts.gap
            opts.width, opts.height, opts.items = width - 2 * margin, height - face, {}
            local ok, row = pcall(original, opts, ...) -- an empty row, to measure
            opts.items = items
            if ok then
                -- What is left for a cover may be too low for its width: make it narrower, by the gaps.
                local fit = math.floor(row.cover_h / 1.5)
                if fit < row.slot_w and not lib("settings_store").isTrue("true_cover_aspect") then
                    opts.gap = math.floor((opts.width - slots * fit) / (slots - 1))
                end
                ok, row = pcall(original, opts, ...)
            end
            opts.width, opts.height, opts.gap = width, height, gap
            if not ok then error(row, 0) end

            for _i, slot in ipairs(row) do
                local stack = opts.show_titles and slot[1]
                local title = stack and #stack > 1 and stack[#stack]
                if title and (title.text or title[1] and title[1].text) then -- bare, or on a plate
                    painted_at(title, function(self, x, y)
                        return x - math.floor((row.slot_w - self:getSize().w) / 2), y + face
                    end)
                end
            end
            local own_size, paint, painting = row.getSize, row.paintTo, false
            function row:getSize()
                if painting then return own_size(self) end
                return Geom:new{ w = width, h = height }
            end
            function row:paintTo(bb, x, y)
                -- The plank hangs at the foot of a row of spines, which is as high as this one.
                plank:paintTo(bb, x, y + self.cover_h + face - height)
                painting = true
                local painted, err = pcall(paint, self, bb, x + margin, y)
                painting = false
                if not painted then error(err, 0) end
            end
            return row
        end
    end)
end

--- Serif titles in dark or light ink, the author in the sans at the foot, a thin band at both ends.
changes["printed spines"] = function()
    local Slot, Fonts, Space, Text = lib("spine_shelf")._SpineBookSlot, lib("fonts"), lib("space"), lib("colour_text")
    local Blitbuffer, Font, Screen = require("ffi/blitbuffer"), require("ui/font"), require("device").screen
    local drawing -- the spine being drawn: { ink, author, title = its widget }

    local function author_face(face)
        return Font:getFace(SANS, math.max(7, math.floor((face.orig_size or 12) * 0.75)))
    end

    around(Slot, "_renderIntoAt", function(original)
        return function(slot, bb, x, y, night)
            if not is_on() then return original(slot, bb, x, y, night) end
            local look = slot.entry.look
            local dark = look and look.r * 0.299 + look.g * 0.587 + look.b * 0.114 > 100
            local ink = { rgb(is_grey() and (dark and "#000000" or "#ffffff") or dark and "#1a140a" or "#ede4cf") }
            local function colour(r, g, b)
                if night then r, g, b = 255 - r, 255 - g, 255 - b end
                return Blitbuffer.ColorRGB32(r, g, b, 0xFF)
            end
            drawing = { ink = colour(ink[1], ink[2], ink[3]), author = slot.show_author ~= false and slot.entry.author or nil }
            local ok, err = pcall(original, slot, bb, x, y, night)
            drawing = nil
            if not ok then error(err, 0) end
            if slot._tilt or not look or look.flat_ramp then return end
            extra("bands on spines", function()
                local spine = slot._render_spine_rect
                local function mix(cloth, letter)
                    local half = (cloth + letter) / 2
                    return is_grey() and math.floor(half / 17) * 17 or math.floor(half)
                end
                local band = colour(mix(look.r, ink[1]), mix(look.g, ink[2]), mix(look.b, ink[3]))
                local inset, off = math.floor(spine.w * 0.15), Space.px(5)
                local height = math.max(1, Space.px(1))
                for _i, top in ipairs({ spine.y + off, spine.y + spine.h - off - height }) do
                    bb:paintRectRGB32(spine.x + inset, top, spine.w - 2 * inset, height, band)
                end
            end)
        end
    end)
    around(Fonts, "getUIFontFace", function(original)
        return function(...)
            local face = original(...)
            return drawing and face and SERIF or face
        end
    end)
    around(Text, "new", function(original)
        return function(class, o)
            if not drawing or not o or not o.text then return original(class, o) end
            o.fgcolor = drawing.ink
            local is_author = drawing.title and o.text == drawing.author
            if is_author then o.face = author_face(o.face) or o.face end
            local widget = original(class, o)
            if o.max_width and not is_author then
                -- A long title comes back in two lines on a wide spine.
                drawing.split = drawing.text and drawing.text:find(o.text, 1, true) ~= nil
                if not drawing.split then drawing.text = o.text end
                drawing.title = widget
            end
            return widget
        end
    end)
    around(Space, "px", function(original)
        --- What is left of the spine between the title and its author.
        local function between()
            local title = drawing.title
            if drawing.split or title.isTruncated and title:isTruncated() then return 0 end
            local face = Font:getFace(SANS, math.max(6, (title.face.orig_size or 12) - 3)) -- as Bookshelf has it
            local author = Text:new{ text = drawing.author, face = face, padding = 0 }
            local width = author:getSize().w
            author:free()
            -- Bookshelf leaves out an author with less room than this.
            return title.max_width - title:getSize().w - math.max(width + 2, Screen:scaleBySize(28) + 1)
        end
        return function(n, ...)
            if drawing and n == 3 then return original(9, ...) end -- the lettering's margin: room for the bands
            local size = original(n, ...)
            if drawing and n == 10 and drawing.title and drawing.author then -- the gap before the author
                extra("author at the foot", function() size = math.max(size, between()) end)
            end
            return size
        end
    end)
end

--- The same wood in the dark: the pack holds a darker plank, which Bookshelf lists as a second one.
changes["plank at night"] = function()
    local designs = {}
    around(lib("spine_shelf"), "activePlankDesign", function(original)
        return function(...)
            local design = original(...)
            if not design or not is_on() or not lib("cover_progress").theme() then return design end
            local folder = design.middle and design.middle:match("^(.*/Night Shelf/theme/plank%.)middle%.png$")
            if not folder then return design end
            if not designs[folder] then
                designs[folder] = {}
                for name, value in pairs(design) do designs[folder][name] = value end
                for _i, part in ipairs({ "left", "middle", "right" }) do
                    designs[folder][part] = folder .. "night." .. part .. ".png"
                end
            end
            return designs[folder]
        end
    end)
end

--- The box around the chosen tab.
local function is_box(widget)
    return type(widget) == "table" and widget.out_t and widget.no_l ~= nil and widget.bw == Size.border.thin
end

--- The names of the tabs that aren't chosen, in the quiet ink. True when the chosen one is in here.
local function quiet_tabs(widget, ink)
    local chosen = false
    for _i, child in ipairs(widget) do
        if is_box(child) then return true end
    end
    local others = {}
    for _i, child in ipairs(widget) do
        if type(child) == "table" then
            if quiet_tabs(child, ink) then chosen = true else table.insert(others, child) end
        end
    end
    if chosen then
        for _i, child in ipairs(others) do colour_texts(child, ink) end
    end
    return chosen
end

--- Leave out a tab bar's lines: those between the tabs and the box around the chosen one. The
--- thick ring that shows a tap stays.
local function without_lines(widget)
    for _i, child in ipairs(widget) do
        if type(child) == "table" then
            local line = child.background and #child == 0 and child.dimen
                and (child.dimen.w == Size.border.thin or child.dimen.h == Size.border.thin)
            if line or is_box(child) then child.paintTo = function() end else without_lines(child) end
        end
    end
end

--- E-ink keeps a shadow of the filled tab after another one is chosen, which looks like a
--- background. The row alone flashes once then, after the page has been drawn. On a colour screen
--- Bookshelf flashes it with the shelf.
local shown_tab
local function clean_tabs(bar, x, y)
    local before = shown_tab
    shown_tab = bar.active
    if before == nil or before == bar.active or flashes_colour() then return end
    local UIManager = require("ui/uimanager")
    local row = require("ui/geometry"):new{ x = x, y = y, w = bar.width, h = bar[1]:getSize().h }
    UIManager:nextTick(function() UIManager:setDirty(nil, "flashui", row) end)
end

--- Tabs without boxes, on the wall itself: the chosen one filled, with round shoulders, on one
--- line. The button for the book being read has no roof and no fill: it is brass when it is on.
changes["plain tabs"] = function()
    local Bar, Color = lib("chip_bar"), lib("color")
    local function tabs_only(bar) return is_on() and not bar._breadcrumb_zones end
    around(Bar, "_buildChipRow", function(original)
        return function(bar, ...)
            if not is_on() then return original(bar, ...) end
            local pressed = {}
            for _i, chip in ipairs(bar.chips or {}) do
                if chip.action and chip.selected then
                    pressed[chip], chip.selected = true, false
                end
            end
            local ok, err = pcall(original, bar, ...)
            for chip in pairs(pressed) do chip.selected = true end
            if not ok then error(err, 0) end
            extra("quiet tabs", function()
                local ink = quiet_ink()
                if not quiet_tabs(bar[1], ink) then colour_texts(bar[1], ink) end
                for _i, chip in ipairs(bar.chips or {}) do
                    local name = chip.action and chip.nerd_glyph and ({ current = "book", search = "search" })[chip.key]
                    if name then
                        local size = math.floor(bar.height * 0.55)
                        local colour = pressed[chip] and lib("cover_progress").resolvedColors().fill or ink
                        swap_text(bar[1], chip.nerd_glyph, function() return icon_of(name, size, size, colour) end)
                    end
                end
            end)
            extra("plain tabs", function()
                local frame, border = bar[1], Size.border.thin
                without_lines(frame)
                frame.paintTo = function(self, bb, x, y)
                    self.dimen = self.dimen or self:getSize()
                    self.dimen.x, self.dimen.y = x, y
                    self[1]:paintTo(bb, x + border, y + border)
                end
            end)
        end
    end)
    around(Bar, "_cornerSet", function(original)
        return function(bar)
            if tabs_only(bar) then return nil end
            return original(bar)
        end
    end)
    around(Bar, "paintTo", function(original)
        return function(bar, bb, x, y)
            local tab = tabs_only(bar) and bar._chip_dimens and bar._chip_dimens[bar.active]
            local snap, tx, ty
            local which, radius = { tl = true, tr = true }, lib("space").px(4)
            if tab then
                tx, ty = x + tab.x + Size.border.thin, y + tab.y + Size.border.thin
                extra("round tab", function()
                    local raw = Color.rawInvertBegin(bb)
                    snap = Bar._snapCorners(bb, tx, ty, tab.w, tab.h, radius, which)
                    Color.rawInvertEnd(bb, raw)
                end)
            end
            original(bar, bb, x, y)
            if snap then
                extra("round tab", function()
                    local raw = Color.rawInvertBegin(bb)
                    Bar._cutCorners(bb, tx, ty, tab.w, tab.h, radius, 0, nil, snap, which)
                    Color.rawInvertEnd(bb, raw)
                end)
            end
            if tabs_only(bar) and bar._chip_dimens then
                extra("line under the tabs", function()
                    local height = Size.line.medium
                    Color.paintRect(bb, x, y + bar[1]:getSize().h - height, bar.width, height,
                        lib("cover_progress").resolvedColors().track)
                end)
                extra("clean tabs", function() clean_tabs(bar, x, y) end)
            end
        end
    end)
end

--- No ground behind the tabs, unless the user gave them one.
changes["tabs on the wall"] = function()
    local Pack = lib("theme_pack")
    around(Pack, "partRead", function(original)
        return function(key, ...)
            if key == "chip_bar_transparent" and is_on() and not Pack.partEdited(key) then return true end
            return original(key, ...)
        end
    end)
end

--- The widget that shows this text, in a tree of widgets.
local function find_text(widget, text)
    if widget.text == text then return widget end
    for _i, child in ipairs(widget) do
        local found = type(child) == "table" and find_text(child, text)
        if found then return found end
    end
end

--- Put the bar of the progress line on a row of its own, with the numbers under it. room: how
--- much higher the line may get. foot: where the numbers stand, from the bottom of the lines.
local function stack_progress(lines, width, room, foot)
    local HorizontalGroup, HorizontalSpan = require("ui/widget/horizontalgroup"), require("ui/widget/horizontalspan")
    local VerticalGroup, VerticalSpan = require("ui/widget/verticalgroup"), require("ui/widget/verticalspan")
    local line, before, after, shown = lines[#lines], nil, nil, nil
    for _i, part in ipairs(line or {}) do
        if (part.inner or part).fraction then shown = part -- in greys the bar is in a mask
        elseif not (part.text or part[1]) then -- a gap
        elseif shown then after = part
        else before = part end
    end
    local bar = shown and (shown.inner or shown)
    if not bar or not (before or after) then return end
    local gap = math.floor(room / 3)
    bar.width, bar.height = width, math.min(bar.height, room - gap)
    bar.dimen.w, bar.dimen.h = bar.width, bar.height
    if bar == shown and bar.colors and bar.colors.bg then -- a track with a colour needs no outline
        bar.colors = { fill = bar.colors.fill, bg = bar.colors.bg, border = false, border_thickness = 0 }
    end
    local free = width - (before and before:getSize().w or 0) - (after and after:getSize().w or 0)
    local numbers = HorizontalGroup:new{ align = "center" }
    if before then table.insert(numbers, before) end
    table.insert(numbers, HorizontalSpan:new{ width = math.max(0, free) })
    if after then table.insert(numbers, after) end
    local block = VerticalGroup:new{ align = "left", shown, VerticalSpan:new{ width = gap }, numbers }
    lines[#lines] = block
    local text = before or after
    text = text.getBaseline and text or text[1]
    if foot and text and text.getBaseline then
        local down = text:getSize().h - text:getBaseline() - foot
        -- A cover that ends much higher leaves the numbers at the foot of the panel.
        if math.abs(down) <= room then painted_at(block, function(_self, x, y) return x, y + down end) end
    end
    if lines.resetLayout then lines:resetLayout() end
end

--- Bring the title up to the clock, and the author to the title: their lines are drawn with much
--- air above the letters. strip: the widgets of the clock's row.
local function close_up(lines, strip, to_clock, to_title)
    local VerticalSpan = require("ui/widget/verticalspan")
    for i, line in ipairs(lines) do
        if line == strip[#strip] then
            table.insert(lines, i + 1, VerticalSpan:new{ width = -to_clock })
            table.insert(lines, i + 3, VerticalSpan:new{ width = -to_title }) -- the title is between them
            if lines.resetLayout then lines:resetLayout() end
            return
        end
    end
    error("no clock", 0)
end

--- "1 h 52 min left", where Bookshelf has "01:52".
local TIME_LEFT = "[if:book_time_left]%book_time_left[/if]" -- as cwalook.lua sets it
local in_panel = false
changes["time left"] = function()
    around(lib("tokens").expanders, "book_time_left", function(original)
        return function(book, ...)
            local minutes = in_panel and book and tonumber(book.book_time_left_minutes)
            if not minutes or minutes < 1 then return original(book, ...) end
            minutes = math.floor(minutes)
            local hours = math.floor(minutes / 60)
            return (hours > 0 and hours .. " h " or "") .. minutes % 60 .. " min left"
        end
    end)
end

--- The author in brass, the small print in the quiet ink, no line under the clock, the title close to it, and the numbers under
--- the progress bar, level with the foot of the cover, which starts where the tabs and planks do.
changes["top panel"] = function()
    around(lib("hero_card"), "_buildRightColumn", function(original)
        return function(card, book, regions, state, dimen, ...)
            if not is_on() then return original(card, book, regions, state, dimen, ...) end
            -- The panel shares out its height while it is built, so the room for the row is kept back.
            local room = not failed["progress bar"] and not regions.progress.disabled and lib("space").px(12) or 0
            -- What the title and the author give up goes to the description. Only over the wall:
            -- on a plain page each text has a ground of its own, which would cover the line above.
            local to_clock, to_title = 0, 0
            if card.has_wallpaper and not failed["title"] and not regions.status.disabled and not regions.title.disabled
                and not regions.author.disabled and (not regions.rating or regions.rating.disabled)
                and not lib("settings_store").isTrue("hardcover_hero_rating") then
                to_clock, to_title = lib("space").px(10), lib("space").px(4)
            end
            in_panel = (regions.progress.template or ""):sub(-#TIME_LEFT) == TIME_LEFT
            local ok, column = pcall(original, card, book, regions, state,
                require("ui/geometry"):new{ w = dimen.w, h = dimen.h - room + to_clock + to_title }, ...)
            in_panel = false
            if not ok then error(column, 0) end
            local layers = column[1]
            if room > 0 or to_clock > 0 then
                extra("top panel's height", function()
                    column.height, layers.dimen.h, layers._size = dimen.h, dimen.h, nil
                    layers[1].dimen.h, layers[2].dimen.h = dimen.h, dimen.h
                end)
            end
            if to_clock > 0 then
                extra("title", function() close_up(layers[1][1], card._status_strip_widgets or {}, to_clock, to_title) end)
            end
            if room > 0 then
                extra("progress bar", function()
                    -- The cover hangs a little below the panel's top; the numbers end where it does.
                    local cover = card._cover_spine
                    local foot = cover and cover.height and dimen.h - lib("space").px(4) - cover.height
                    stack_progress(layers[2][1], dimen.w, room, foot)
                end)
            end
            extra("quiet small print", function()
                local ink, strip = quiet_ink(), card._status_strip_widgets
                if strip and strip[1] then colour_texts(strip[1], ink) end
                if not regions.progress.disabled then colour_texts(layers[2][1], ink) end
            end)
            extra("cover at the edge", function()
                local cover = card._cover_spine
                if not cover or cover.cwa_moved then return end
                cover.cwa_moved = true
                local shadow = lib("space").px(4) -- the room Bookshelf keeps for one
                painted_at(cover, function(_self, x, y) return x - shadow, y end)
            end)
            extra("line under the clock", function()
                local strip = card._status_strip_widgets
                if strip and strip[2] then strip[2].paintTo = function() end end
            end)
            if not regions.author.disabled then
                extra("author in brass", function()
                    local line = find_text(column, lib("tokens").expand(regions.author.template, book, state))
                    local brass = lib("cover_progress").resolvedColors().fill
                    -- Over a wallpaper the colour is kept apart, as ink, until it is painted.
                    if line and type(line.ink) ~= "nil" then line.ink = brass end
                end)
            end
            return column
        end
    end)
end

--- What stands on the shelves, in order. Bookshelf makes new tables for the same books.
local function on_shelves(shelf)
    local names = { tostring(shelf.page) }
    for _i, item in ipairs(shelf._page_items or {}) do
        local name = type(item) == "table" and (item.filepath or item.path or item.title or item.label or item.key)
        table.insert(names, tostring(name))
    end
    return table.concat(names, "\n")
end

--- Another page or tab puts something else in nearly every place, so the whole screen flashes once.
--- Bookshelf's own flash of a page leaves out the edges and can go out in greys, and its
--- animations go strip by strip. They wait until the user picks one.
changes["clean pages"] = function()
    local Widget, Wipe = lib("widget"), lib("page_wipe")
    around(Widget, "_swapShelvesInPlace", function(original)
        return function(shelf, ...)
            if not flashes_colour() then return original(shelf, ...) end
            local turned, before = shelf._wipe_dir ~= nil, on_shelves(shelf)
            original(shelf, ...)
            if back.waiting then flash_after_book() elseif turned or on_shelves(shelf) ~= before then flash_screen() end
        end
    end)
    around(Widget, "_rebuildRefreshBelowHero", function(original)
        return function(...)
            original(...)
            if flashes_colour() then flash_screen() end
        end
    end)
    -- A chosen book changes the top panel, its spine and the last one's: one flash is quicker than two.
    around(Widget, "_previewBook", function(original)
        return function(shelf, ...)
            local before = shelf._preview_book and shelf._preview_book.filepath
            original(shelf, ...)
            local now = shelf._preview_book and shelf._preview_book.filepath
            if now ~= before and flashes_colour() then flash_screen() end
        end
    end)
    around(Widget, "_dropLift", function(original)
        return function(...)
            local dropped = original(...)
            if dropped and flashes_colour() then flash_screen() end
            return dropped
        end
    end)
    around(Widget, "softRefresh", function(original)
        return function(shelf, ...)
            original(shelf, ...)
            if not shelf._soft_refresh_shelves_fn then flash_after_book() end -- else the new order is still to come
        end
    end)
    around(Widget, "_flashGapLater", function(original)
        return function(...)
            if not flashes_colour() then return original(...) end -- else the whole screen has it
        end
    end)
    for _i, name in ipairs({ "resolveSteps", "resolveWipeSteps" }) do
        around(Wipe, name, function(original)
            return function(key, ...)
                if flashes_colour() and lib("settings_store").read(key or "shelf_page_animation") == nil then return nil end
                return original(key, ...)
            end
        end)
    end
end

--- Flashes on a colour screen, unless the user chose otherwise under Bookshelf's "Anti-ghosting".
--- Bookshelf has none by itself for a book that is chosen, the way back from a page of text and
--- books that arrived.
changes["clean colour screen"] = function()
    around(lib("anti_ghost"), "mode", function(original)
        return function(...)
            local mode, Store = original(...), lib("settings_store")
            if mode == "off" and is_on() and Store.read("anti_ghosting") == nil and Store.read("shelf_full_refresh") == nil
                and lib("anti_ghost").colourFlash() then return "ghostbusters" end
            return mode
        end
    end)
    for _i, name in ipairs({ "_repaintSelectionHighlight", "_redrawForSource" }) do
        around(lib("widget"), name, function(original)
            return function(...) return with_flash(original, ...) end
        end)
    end
    around(lib("chip_bar"), "_gotoPage", function(original) -- more tabs than fit in the row
        return function(...) return with_flash(original, ...) end
    end)
end

changes["clean dark screen"] = function()
    require("cwadark").install(around, Night.flashes, flashing, function() return back.waiting end)
end

--- The last book's cover and title leave a shadow too. The panel flashes once when it shows
--- another book.
changes["clean top panel"] = function()
    local shown
    around(lib("widget"), "_swapHeroInPlace", function(original)
        return function(shelf, ...)
            local old, book = shelf._hero_parent and shelf._hero_parent[1], shelf._preview_book
            local area, file = old and old.dimen, book and book.filepath
            local other = file ~= shown and not shelf._expanded
            if other and not back.waiting and flashes_colour() then
                shown = file
                return with_flash(original, shelf, ...)
            end
            local result = original(shelf, ...)
            if area and other and is_on() and is_grey() then
                -- KOReader joins this with Bookshelf's own refresh of the same place.
                require("ui/uimanager"):setDirty(nil, "flashui", area)
            end
            shown = file
            return result
        end
    end)
end

--- The web app's icons in the row at the foot, and its page numbers in the plain weight.
changes["icons at the foot"] = function()
    local Widget, Icon, Button = lib("widget"), require("ui/widget/iconwidget"), require("ui/widget/button")
    local paging, corner = false, nil -- the part being built; corner: the name of its icon
    around(Icon, "init", function(original)
        return function(icon, ...)
            if paging and type(icon.icon) == "string" and icon.icon:find("^chevron%.") then
                icon.file = ICONS .. icon.icon .. ".svg"
            end
            return original(icon, ...)
        end
    end)
    around(Widget, "_buildPaginationFooter", function(original)
        return function(...)
            if not is_on() then return original(...) end
            local bold = Button.text_font_bold
            paging, Button.text_font_bold = true, false
            local ok, row = pcall(original, ...)
            paging, Button.text_font_bold = false, bold
            if not ok then error(row, 0) end
            extra("quiet page numbers", function()
                for _i, button in ipairs(row) do
                    local label = button.label_widget
                    if label and label.text then label.fgcolor = quiet_ink() end
                end
            end)
            return row
        end
    end)
    around(Widget, "_chromeInk", function(original)
        return function(...)
            if is_on() then return quiet_ink() end
            return original(...)
        end
    end)
    around(Widget, "_wrapAsFooterButton", function(original)
        return function(shelf, content, ...)
            local name = corner
            corner = nil
            if name then
                extra("icons in the corners", function()
                    local size = content:getSize()
                    content = icon_of(name, size.w, size.h, shelf:_chromeInk())
                end)
            end
            return original(shelf, content, ...)
        end
    end)
    for build, name in pairs({ _buildStartMenuIcon = "menu", _buildMicroModuleIcon = "modules" }) do
        around(Widget, build, function(original)
            return function(...)
                corner = is_on() and name or nil
                return original(...)
            end
        end)
    end
end

--- Bookshelf shows a book that opens tipped off the shelf, with its page edges. Ours stays flat, and
--- a card says what opens. A book CWA still has to send gets its own card with the download.
changes["flat opening"] = function()
    local Widget, Cover, Shelf = lib("widget"), lib("spine_widget"), lib("spine_shelf")
    local function open_flat(file, book)
        if require("cwalibrarysync"):placeholderName(file) then return end
        local found, Park = pcall(lib, "reader_park") -- the last book is still open behind the shelf
        if found and Park.isParked() and Park.parkedFile() == file then return end
        local title = book and book.title or file:match("([^/]+)%.%w+$") or file
        require("cwacard").opening(title, book and type(book.author) == "string" and book.author or nil)
    end
    around(Widget, "_paintOpeningEffect", function(original)
        return function(shelf, file, ...)
            if not is_on() then return original(shelf, file, ...) end
            local tapped = Cover.last_tapped
            Cover.last_tapped = nil -- the original does so too, or it shows up at the next book
            if not file or not lib("settings_store").nilOrTrue("open_cover_effect") then return end
            local slot = tapped and tapped.book and tapped.book.filepath == file and tapped
                or shelf._findSpineSlot and shelf:_findSpineSlot(file)
            open_flat(file, slot and slot.book)
        end
    end)
    -- Bookshelf's small modules tip a spine themselves.
    around(Shelf, "paintOpeningTilt", function(original)
        return function(slot, ...)
            if not is_on() then return original(slot, ...) end
            if slot and slot.book then open_flat(slot.book.filepath, slot.book) end
        end
    end)
end

--- KOReader opens its own guide at the very first start. That is no book anyone is reading, so
--- the top panel stays free until there is one.
changes["no guide on top"] = function()
    around(lib("book_repository"), "currentFilepath", function(original)
        return function(...)
            local file = original(...)
            if file and is_on() and file:find("/help/quickstart%-[^/]*$") then return nil end
            return file
        end
    end)
end

--- Text on the page itself, in the look's letters.
local function page_text(text, letters, size, width, ink)
    return lib("transparent_text"):new{
        text = text, face = require("ui/font"):getFace(letters, size), fgcolor = ink, width = width, alignment = "center",
    }
end

--- The top panel without a book: a line on the page in place of a box.
changes["empty top panel"] = function()
    around(lib("hero_card"), "_renderEmpty", function(original)
        return function(card, ...)
            local widget
            if is_on() then
                extra("words in the empty top panel", function()
                    local Geom, colours = require("ui/geometry"), Night.colours()
                    local width = math.floor(card.width * 0.9)
                    widget = require("ui/widget/container/centercontainer"):new{
                        dimen = Geom:new{ w = card.width, h = card.height },
                        require("ui/widget/verticalgroup"):new{
                            align = "center",
                            page_text(_("Welcome to your library"), SERIF, 32, width, colours.ink),
                            page_text(_("Tap a book to start reading."), SANS, 16, width, colours.quiet),
                        },
                    }
                end)
            end
            return widget or original(card, ...)
        end
    end)
end

--- The card in place of the shelves: the last part of the page that has a column of its own.
local function empty_card(page)
    for i = #page, 1, -1 do
        local card = page[i]
        local column = type(card) == "table" and card.background and card[1] and card[1][1]
        if column and column.align == "center" then return card, column end
    end
end

--- A shelf without books: words on the page, no grey box. While the first books are coming it
--- says so, where Bookshelf would ask for a folder.
changes["empty shelf"] = function()
    local Widget = lib("widget")
    around(Widget, "_emptyShelfText", function(original)
        return function(shelf, ...)
            local text, asks_folder = original(shelf, ...)
            if asks_folder and is_on() and require("cwabookshelf").coming() then
                return _("Your CWA books are on their way") .. " \xC2\xB7 "
                    .. _("They appear here by themselves, as soon as this device is online."), false
            end
            return text, asks_folder
        end
    end)
    around(Widget, "_buildEmptyShelf", function(original)
        return function(shelf, ...)
            original(shelf, ...)
            if not is_on() then return end
            extra("empty shelf's words", function()
                local card, column = empty_card(shelf._hero_parent)
                if not card then return end
                local colours, first = Night.colours(), true
                for i, child in ipairs(column) do
                    if child.callback then -- the button for the folder
                        child.frame.background, child.frame.color = colours.paper, colours.quiet
                    elseif child.text then
                        column[i] = page_text(child.text, first and SERIF or SANS, first and 28 or 16, child.width,
                            first and colours.ink or colours.quiet)
                        first = false
                        child:free()
                    end
                end
                column:resetLayout()
                card.background, card.bordersize = nil, 0
            end)
        end
    end)
end

--- Square corners on Bookshelf's windows, cards and buttons. It asks for them each time it draws.
local function square_corners(Dress)
    local radii = getmetatable(lib("space").radius)
    around(radii, "__index", function(original)
        return function(sizes, name)
            if (name == "window" or name == "button") and is_on() then return 0 end
            return original(sizes, name)
        end
    end)
    Dress.whenLoaded("lib/bookshelf_popup_kit", function(Kit)
        Kit.RADIUS = nil
        setmetatable(Kit, { __index = function(_kit, name)
            if name == "RADIUS" then return lib("space").radius.button end
        end })
        around(Kit, "titleFace", function(original)
            return function(...)
                return is_on() and require("ui/font"):getFace(SERIF, 26) or original(...)
            end
        end)
    end)
end

--- The title of Bookshelf's lists of themes, fonts and pictures, which picks its letters itself.
local function list_title(Dress)
    Dress.whenLoaded("lib/bookshelf_library_modal", function(List)
        around(List, "_renderTitleBar", function(original)
            return function(...)
                if not is_on() then return original(...) end
                local Fonts = lib("fonts")
                local own = Fonts.getFace
                Fonts.getFace = function(fonts, name, size, options, ...)
                    if name == "cfont" and options and options.bold then
                        return require("ui/font"):getFace(SERIF, 26), false
                    end
                    return own(fonts, name, size, options, ...)
                end
                local ok, bar = pcall(original, ...)
                Fonts.getFace = own
                if not ok then error(bar, 0) end
                return bar
            end
        end)
    end)
end

--- The window that edits a shelf is built inside one function, so it is dressed once it is shown.
local function shelf_editor(Dress)
    Dress.whenLoaded("lib/bookshelf_chip_editor", function(Editor)
        around(Editor, "editTab", function(original)
            return function(...)
                original(...)
                if not is_on() then return end
                extra("shelf editor", function()
                    for _i, shown in ipairs(require("ui/uimanager")._window_stack) do
                        local window = shown.widget
                        if window.onPageKey and window.onTapClose and window.movable and not window.cwa_frame then
                            Dress.frame(window, window.movable[1], Size.border.default)
                        end
                    end
                end)
            end
        end)
    end)
end

--- The menu in the bottom left corner: a thin edge, and its X closes it. Bookshelf hands a tap there
--- to KOReader's gesture for that corner first, which switches the light.
local function corner_menu(Dress)
    Dress.whenLoaded("lib/bookshelf_start_menu", function(Menu)
        around(Menu, "_buildPanel", function(original)
            return function(menu, entries, width, folder, ...)
                local frame, rows = original(menu, entries, width, folder, ...)
                if is_on() then
                    extra("corner menu's edge", function()
                        local edge = Size.border.default
                        frame.padding, frame.shadow = frame.padding + frame.bordersize - edge, 0 -- as large as before
                        local whole = menu.cwa_frame
                        Dress.frame(menu, frame, edge)
                        if folder then menu.cwa_frame = whole end -- it opens beside the menu itself
                    end)
                end
                return frame, rows
            end
        end)
        around(Menu, "handleEvent", function(original)
            return function(menu, event)
                local tap = event.handler == "onGesture" and event.args and event.args[1]
                local cross = menu._burger_region
                if tap and tap.ges == "tap" and tap.pos and cross and is_on() and tap.pos:intersectWith(cross) then
                    menu:_close()
                    return true
                end
                return original(menu, event)
            end
        end)
    end)
end

--- Once per start of KOReader; Bookshelf's modules stay loaded.
--- `bookshelf`: the plugin as it runs in this view.
function Night.install(bookshelf)
    if Night.installed then return end
    Night.installed = true
    extra("clean way back from a book", function()
        if not bookshelf then return end
        local Plugin = getmetatable(bookshelf)
        around(Plugin, "_raiseInPlace", function(original)
            return function(...)
                -- Bookshelf raises its page once more when it really closes a book it kept open.
                if back.read and flashes_colour() then
                    back.read, back.waiting = false, true
                    require("ui/uimanager"):scheduleIn(3, flash_after_book) -- in case nothing follows
                end
                return original(...)
            end
        end)
        local function reading(original)
            return function(...)
                back.read, back.waiting = true, false
                return original(...)
            end
        end
        around(Plugin, "onShowingReader", reading)
        around(lib("reader_park"), "unpark", reading)
    end)
    for name, change in pairs(changes) do extra(name, change) end
    extra("windows", function()
        local Dress = require("cwadress")
        Dress.is_on = is_on
        Dress.install(true)
        extra("square corners", function() square_corners(Dress) end)
        extra("shelf editor", function() shelf_editor(Dress) end)
        extra("title of the lists", function() list_title(Dress) end)
        extra("corner menu", function() corner_menu(Dress) end)
    end)
end

return Night
