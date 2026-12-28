-- The changes to Bookshelf's drawing, on a stand-in with the functions we go around.
-- luajit koreader/tests/cwanightshelf_spec.lua koreader/plugins/cwasync.koplugin
package.path = (arg[1] or "koreader/plugins/cwasync.koplugin") .. "/?.lua;" .. package.path

local function eq(got, want, what)
    if got ~= want then error((what or "") .. ": got " .. tostring(got) .. ", want " .. tostring(want), 2) end
end
local function mod(name, value) package.preload[name] = function() return value end; return value end
local function shelf_mod(name, value) return mod("lib/bookshelf_" .. name, value) end

local badge_style
local warned, theme, dark, edited, effect = {}, "Night Shelf", false, nil, true
mod("logger", { warn = function(_, name) table.insert(warned, name) end })
mod("ui/font", { getFace = function(_, name, size) return { name = name, orig_size = size } end })
mod("gettext", function(text) return text end)
local colour_screen, kaleido = true, nil -- colour e-ink
local chosen = {} -- settings of the user's own
mod("device", { screen = { scaleBySize = function(_, n) return n end, isColorEnabled = function() return colour_screen end } })
local darkness; mod("cwadark", { install = function(...) darkness = { ... } end })
local UI = mod("ui/uimanager", {})
mod("ui/geometry", { new = function(_, o) return o end })
-- Widgets: a letter is as wide as half its size.
local Text = { getSize = function(self) return { w = math.floor(#self.text * self.face.orig_size / 2), h = self.face.orig_size } end,
    isTruncated = function(self) return self:getSize().w > (self.max_width or 1e9) end, free = function() end }
Text.__index = Text
function Text:new(o) return setmetatable(o, self) end
mod("lib/bookshelf_colour_text", Text)
local function plain(_, o) return o end
for _i, name in ipairs({ "horizontalgroup", "horizontalspan", "verticalgroup", "verticalspan" }) do mod("ui/widget/" .. name, { new = plain }) end
package.loaded["ui/widget/verticalgroup"] = { new = function(_, o) o.paintTo = function(_, _, _, y) Block_at = y end; return o end }
local coming = true
mod("cwabookshelf", { coming = function() return coming end, seed = function(path) return path == "/dune.epub" and "7:Dune" or nil end })
mod("ui/size", { border = { default = 1, thin = 1, thick = 3 }, line = { medium = 2 } })
mod("ffi/blitbuffer", { ColorRGB32 = function(r, g, b) return r .. "," .. g .. "," .. b end })
shelf_mod("settings_store", { read = function(name) if name == "progress_badge_style" then return badge_style end if name ~= "library_theme" then assert(name == "anti_ghosting" or name == "shelf_full_refresh" or name:find("_animation$"), name); return chosen[name] end return theme end, nilOrTrue = function() return effect end, isTrue = function() return false end })
local Layout = shelf_mod("spine_layout", { topEdgeHeight = function() return 40 end,
    spineHeight = function(row) return row / 2 end, spineWidthDp = function(pages) return pages and 30 or 20 end })
local Fonts = shelf_mod("fonts", { getUIFontFace = function() return "Sans.ttf" end })
local Space = shelf_mod("space", { px = function(n) return n end, radius = setmetatable({}, { __index = function() return 7 end }) })
local Slot, seen = {}, nil
function Slot:_renderIntoAt()
    seen = { Fonts.getUIFontFace(), Space.px(3), room = self.lift_headroom }
    for i, text in ipairs(self.lines or { self.entry.title }) do
        seen.title = Text:new{ text = text, face = { orig_size = 20 }, max_width = 200, fgcolor = "white" }
    end
    seen.gap = Space.px(10)
    seen.author = Text:new{ text = self.entry.author, face = { orig_size = 16 }, max_width = 50, fgcolor = "white" }
    if self.broken then error("broken") end
    seen.skin = self.entry.look.binding_skin
    self._render_spine_rect = { x = 0, y = 0, w = 20, h = 100 }
end
function Slot:_renderKey() return "key" end
local Shelf = shelf_mod("spine_shelf", { shadowsEnabled = function() return true end, _SpineBookSlot = Slot,
    shownLook = function() return { r = 1, g = 2, b = 3, aspect = 0.7 } end,
    bookShape = function() return "shape" end, bookScale = function() return "scale" end, plankInset = function() return 7 end,
    plankFace = function() return 10 end, plankUnit = function() return 9 end,
    faceOutCover = function(row) local h = require("lib/bookshelf_spine_layout").spineHeight(row); return h, h / 1.5 end,
    rowWidget = function(opts) return opts.plan.entries[2].depth end,
    plankDesignWidget = function() return { paintTo = function(_, _, x, y) Plank_at = x .. "," .. y end } end,
    activePlankDesign = function() return Night_design end })
Shelf.faceOutSlot = function(_, row) return Shelf.faceOutCover(row) end
local Stack = shelf_mod("stack_display", { pickPalette = function(_, stops) return stops end })
local Cover = shelf_mod("spine_widget", { _noShadow = function() return false end,
    _wrapCoverInCard = function(self) self._cover_card = { fade_by = self.fade, border_color = "black", radius = 9 }; return "card" end })
-- A row of covers, as Bookshelf shares out its width and height; 28 of that is for the title.
local Row = shelf_mod("shelf_row", { new = function(opts)
    local wide = math.floor((opts.width - opts.gap * 3) / 4)
    local high = math.min(opts.height, math.floor(wide * 1.5 * 1.05))
    local row = { slot_w = wide, cover_h = high - 28, getSize = function() return { w = opts.width, h = high } end,
        paintTo = function(self, _, x, y) Row_at = x .. "," .. y .. "," .. self:getSize().h end }
    for i, title in ipairs(opts.items) do
        row[i] = { { {}, {}, { text = title, getSize = function() return { w = 40 } end, paintTo = function(_, _, x, y) Title_at = x .. "," .. y end } } }
    end
    return row
end })
local Colors = shelf_mod("spine_colors", { apply = function(entries) entries.coloured = true end,
    colorAt = function() return "own" end })
local Marks = shelf_mod("cover_progress", { decide = function(book) return book end, theme = function() return dark end, resolvedColors = function() return { fill = "brass", track = "sand" } end,
    resolvePicked = function(raw) return raw.hex end })
local Pack = shelf_mod("theme_pack", { partRead = function() return "own" end, partEdited = function(key) return key == edited end })
local painted = {}
shelf_mod("color", { rawInvertBegin = function() end, rawInvertEnd = function() end,
    paintRect = function(_, _, y, _, h, colour) table.insert(painted, colour .. y .. "+" .. h) end })
local Tokens = shelf_mod("tokens", { expand = function() return "Jane Austen" end,
    expanders = { book_time_left = function() return "01:52" end } })
local Hero = shelf_mod("hero_card", { _renderEmpty = function() return "box" end, _buildRightColumn = function(card, _, _, _, dimen)
    card.left = Tokens.expanders.book_time_left({ book_time_left_minutes = 112 })
    card._status_strip_widgets = { { { text = "10:07" } }, { paintTo = function() error("line painted") end }, {} }
    local bar = { colors = card.colors, fraction = 0.4, width = 100, height = 6, dimen = { w = 100, h = 6 } }
    local face = { orig_size = 10 }
    local progress = { Text:new{ text = "40%", face = face }, { width = 5 }, card.grey and { inner = bar } or bar,
        { width = 5 }, Text:new{ text = "2h", face = face } }
    if card.unread then progress = { text = "Unread" } end
    local shared = { w = dimen.w, h = dimen.h } -- by the two layers; what holds them has a copy
    return { height = dimen.h, asked = dimen.h, { dimen = { w = dimen.w, h = dimen.h }, _size = {},
        { dimen = shared, { card._status_strip_widgets[3], { text = "Emma", ink = "black" }, { text = "Jane Austen", ink = "black" } } }, { dimen = shared, { progress, bar = bar } } } }
end })
local Bar = shelf_mod("chip_bar", { _cornerSet = function() return "round" end,
    _snapCorners = function() return "snap" end, _cutCorners = function(_, x) table.insert(painted, "cut" .. x) end })
local function line() return { background = "black", dimen = { w = 1, h = 30 }, paintTo = function() table.insert(painted, "line") end } end
local function box(bw) return { bw = bw, out_t = 1, no_l = false, paintTo = function() table.insert(painted, "box" .. bw) end } end
function Bar:_buildChipRow()
    self.roof = self.chips and self.chips[1].selected
    local row = { line(), { box(1), { text = "CWA" } }, { box(3) }, { { text = "Recent" } }, { { text = "B" } }, { { text = "S" } } }
    function row:paintTo(bb) self[1]:paintTo(bb); self[2][1]:paintTo(bb); self[3][1]:paintTo(bb) end
    self[1] = { row, getSize = function() return { w = 200, h = 32 } end, paintTo = function(_, bb) table.insert(painted, "frame"); row:paintTo(bb) end }
end
function Bar:paintTo(bb, x, y) self[1]:paintTo(bb, x, y) end
function Bar:_gotoPage() require("ui/uimanager"):setDirty(self, function() return "ui", { h = 32 } end) end
local Wipe = shelf_mod("page_wipe", { resolveSteps = function() return 12 end, resolveWipeSteps = function() return 12 end })

local Button = mod("ui/widget/button", { text_font_bold = true })
local Icon = mod("ui/widget/iconwidget", { init = function(self) self.file = self.file or "own" end })
function Icon:new(o) self.init(o); return o end
shelf_mod("wallpaper", { tintIcon = function(ink, icon) icon.ink = ink; return icon end })
local Foot = shelf_mod("widget", { _spineColors = function(self) return self.colors end,
    _repaintSelectionHighlight = function(self) require("ui/uimanager"):setDirty(self, function() return "ui", { h = 200 } end) end,
    _redrawForSource = function(self)
        require("ui/uimanager"):setDirty(self, function() return "ui", { w = 0, h = 0 } end); require("ui/uimanager"):setDirty(self, "ui")
    end,
    _swapShelvesInPlace = function(self)
        self._wipe_dir, self._page_items = nil, self.coming or self._page_items
        require("ui/uimanager"):setDirty(nil, "ui", { h = 500 })
        self:_flashGapLater()
    end,
    _previewBook = function(self, book) self._preview_book = book; require("ui/uimanager"):setDirty(self, "ui", { h = 300 }) end,
    _dropLift = function(self) return self.lifted end,
    softRefresh = function(self) self._soft_refresh_shelves_fn = self.reorders; require("ui/uimanager"):setDirty(self, "ui", { h = 100 }) end,
    _rebuildRefreshBelowHero = function(self) require("ui/uimanager"):setDirty(self, function() return "full", { h = 600 } end) end,
    _flashGapLater = function() require("ui/uimanager"):setDirty(nil, "partial", { h = 9 }) end,
    _refreshSpineSlotInPlace = function(self, path)
        self.look = Shelf.shownLook({ filepath = path })
        if self.broken then error("broken") end
        return true
    end,
    _chromeInk = function() return "green" end,
    _buildPaginationFooter = function() return { Icon:new{ icon = "chevron.left" }, Icon:new{ icon = "close" }, bold = Button.text_font_bold } end,
    _wrapAsFooterButton = function(_, content) return content end,
    _buildMicroModuleIcon = function(self) return self:_wrapAsFooterButton({ getSize = function() return { w = 67, h = 67 } end }) end })
Foot._buildStartMenuIcon = Foot._buildMicroModuleIcon
local tipped = 0
-- A shelf without books, as Bookshelf builds it: the top panel, the tabs, then a grey card.
shelf_mod("transparent_text", { new = plain })
mod("ui/widget/container/centercontainer", { new = plain })
local Repo = shelf_mod("book_repository", { currentFilepath = function() return "/koreader/help/quickstart-en-v2026.07.1.html" end })
function Foot:_emptyShelfText() return "No books here yet \xC2\xB7 Pick a folder", self.home end
function Foot:_buildEmptyShelf()
    local column = { align = "center", resetLayout = function(own) own.laid_out = true end }
    for i, text in ipairs({ "No books here yet", "Pick a folder" }) do column[i] = { text = text, width = 900, free = function() end } end
    column[3] = { text = "Set home folder", callback = print, frame = { background = "white", color = "black" } }
    self._hero_parent = { {}, { width = 9 }, { {} }, { width = 9 }, { background = "grey", bordersize = 1, { column } } }
end
function Foot:_swapHeroInPlace() 
    self.swaps = (self.swaps or 0) + 1
    if self.draws then require("ui/uimanager"):setDirty(self, function() return "ui", { h = 400 } end) end
end
function Foot._paintOpeningEffect() tipped = tipped + 1 end
function Foot:_findSpineSlot(file) return file == "/dune.epub" and { book = { filepath = file, title = "Dune", author = "Frank Herbert" } } or nil end
function Shelf.paintOpeningTilt() tipped = tipped + 1; return 1, 2, 3, 4 end

local loaded = {}
local windows = mod("cwadress", { install = function(with_shelf) eq(with_shelf, true) end,
    whenLoaded = function(name, make) loaded[name:match("[^/]*$")] = make end,
    frame = function(window, frame, edge) window.cwa_frame, frame.bordersize = frame, edge end })
local Night = require("cwanightshelf")
local ghosting -- the user's own choice under Anti-ghosting
local Ghost = shelf_mod("anti_ghost", { mode = function() return ghosting or "off" end, colourFlash = function() return colour_screen and kaleido end })
function Ghost.busting() return Ghost.mode() == "ghostbusters" end
local Plugin = { _raiseInPlace = function() require("ui/uimanager"):setDirty("shelf", function() return "ui", { y = 0, h = 800 }, nil end); return true end,
    onShowingReader = setmetatable({}, { __call = function() return "opened" end }) } -- as KOReader wraps handlers
local Park = shelf_mod("reader_park", { unpark = function() return true end, isParked = function() return false end })
Plugin.__index = Plugin
local plugin = setmetatable({}, Plugin)
Night.install(plugin); Night.install(plugin)
eq(#warned, 0, warned[1]); eq(windows.is_on(), true)

-- A row's start: Bookshelf adds up the widths between colouring it and asking for the plank's size.
local entries = { { w = 20 }, { w = 30 } }
Colors.apply(entries, 1, 2)
eq(entries.coloured, true); assert(entries[2].w > 90000)
eq(Shelf.plankUnit(100), 9); eq(entries[2].w, 30); eq(entries[1].w, 20)
Colors.apply(entries, 1, 2); Colors.apply(entries, 1, 1); eq(entries[2].w, 30, "never left wide"); Shelf.plankUnit()
eq(entries[1].w, 20)

eq(Layout.topEdgeHeight(300), 0); eq(Shelf.plankInset(9), 0); eq(Shelf.plankFace(300), 17)
-- Bookshelf measures a book: its shape, its scale, its height, its width.
local function measure(book, same_size)
    eq(Shelf.bookShape({}, nil, same_size), "shape"); eq(Shelf.bookScale({}, book), "scale")
    return Layout.spineHeight(400), Layout.spineWidthDp(book.page_count)
end
local tall, wide = measure({ filepath = "/dune.epub" })
eq(tall >= 304 and tall <= 392, true); eq(wide, (30 + 4 * 0.6 + math.floor(3788615074 / 16) % 10) * 0.8)
eq(Layout.spineWidthDp(), 22, "the usual book"); eq(Layout.spineHeight(400), 200, "each book is measured once")
tall, wide = measure({ filepath = "/x/Other.epub", page_count = 1500 }); eq(math.floor(wide + 0.5), 51)
tall, wide = measure({ filepath = "/dune.epub" }, true); eq(tall, 200); eq(wide, 22, "all the same size stays")
local bands = 0
local slot = setmetatable({ entry = { title = "Emma", author = "Jane", look = { r = 1, g = 2, b = 3 } } }, { __index = Slot })
local bb = { paintRectRGB32 = function() bands = bands + 1 end }
slot:_renderIntoAt(bb, 0, 0, false)
eq(table.concat(seen, " "), "InstrumentSerif-Regular.ttf 9"); eq(bands, 2)
eq(seen.skin.shade, 0, "one flat colour"); eq(slot.entry.look.binding_skin, nil)
eq(slot:_renderKey(), "key|CWA|nil|Jane", "a spine is drawn again when its title is known"); eq(Shelf.shadowsEnabled(), false)
eq(seen.title.fgcolor, "237,228,207", "light ink on a dark cloth"); eq(seen.author.fgcolor, "237,228,207")
eq(seen.author.face.name, "SpaceGrotesk-Regular.ttf"); eq(seen.author.face.orig_size, 12); eq(seen.title.face.name, nil)
-- 200 of spine, 40 of title, 32 kept for the author (measured in the sans).
assert(seen.gap > 100 and seen.gap <= 200 - 40 - 24, seen.gap)
slot.lines = { "Emma and all of the others in the village", "Emma and all of", "the others in the village" }
slot:_renderIntoAt(bb, 0, 0, false); eq(seen.gap, 10, "a title in two lines keeps Bookshelf's gap")
slot.lines, slot.entry.look = nil, { r = 0xED, g = 0xE4, b = 0xCF }
slot:_renderIntoAt(bb, 0, 0, false); eq(seen.title.fgcolor, "26,20,10", "dark ink on a pale cloth")
-- As in spines.ts: these four take light ink.
for i, hex in ipairs(Night.PALETTE) do
    slot.entry.look = { r = tonumber(hex:sub(2, 3), 16), g = tonumber(hex:sub(4, 5), 16), b = tonumber(hex:sub(6, 7), 16) }
    slot:_renderIntoAt(bb, 0, 0, false)
    eq(seen.title.fgcolor, (i == 5 or i == 6 or i == 8 or i == 10) and "237,228,207" or "26,20,10", hex)
end
slot.entry.look = { r = 0xED, g = 0xE4, b = 0xCF }
slot:_renderIntoAt(bb, 0, 0, true); eq(seen.title.fgcolor, "229,235,245", "the negative, which night mode turns back")
slot.entry.look = { r = 1, g = 2, b = 3 }
eq(Text:new{ text = "x", fgcolor = "white" }.fgcolor, "white", "only spines")
eq(Night.hash("7:Dune"), 3788615074); eq(Night.hash("12:Les Mis\195\169rables \240\159\147\154"), 4059992052)
eq(table.concat({ Colors.colorAt({ mode = "random" }, 1, 1, "/dune.epub") }, ","), "47,93,80")
eq(Colors.colorAt({ mode = "series" }, 1, 1, "/dune.epub"), "own"); eq(Fonts.getUIFontFace(), "Sans.ttf"); eq(Space.px(3), 3)
do -- the one spine painted again when its book is closed
    local shelf = setmetatable({ colors = { mode = "random" } }, { __index = Foot })
    eq(shelf:_refreshSpineSlotInPlace("/dune.epub"), true)
    eq(shelf.look.r, 47); eq(shelf.look.b, 80); eq(shelf.look.aspect, 0.7)
    shelf.broken = true; eq(pcall(shelf._refreshSpineSlotInPlace, shelf, "/dune.epub"), false)
    eq(Shelf.shownLook({ filepath = "/dune.epub" }).r, 1, "elsewhere the cover's colour stays")
    shelf.broken, shelf.colors = nil, nil; shelf:_refreshSpineSlotInPlace("/dune.epub"); eq(shelf.look.r, 1, "a shelf in the covers' colours")
end
slot.broken = true; eq(pcall(slot._renderIntoAt, slot, bb, 0, 0, false), false)
eq(Fonts.getUIFontFace(), "Sans.ttf", "the serif stays on the spines after an error too")

local bar = setmetatable({ active = "cwa", width = 200, _chip_dimens = { cwa = { x = 50, y = 0, w = 40, h = 30 } } }, { __index = Bar })
bar:_buildChipRow(); bar:paintTo({}, 0, 100)
eq(table.concat(painted, " "), "box3 cut51 sand130+2"); eq(bar:_cornerSet(), nil)
-- The other tabs are quiet, and the button for the book being read is an icon without a roof.
bar.height, bar.chips = 60, { { action = true, key = "current", nerd_glyph = "B", selected = true }, { key = "cwa" }, { action = true, key = "search", nerd_glyph = "S" } }
bar:_buildChipRow()
local tabs = bar[1][1]
eq(bar.roof, false); eq(bar.chips[1].selected, true, "still on, for the next tap")
eq(tabs[2][2].fgcolor, nil); eq(tabs[4][1].fgcolor, dark and "#624D57" or "#44574F")
eq(tabs[5][1].file:match("[^/]*$"), "book.svg"); eq(tabs[5][1].ink, "brass"); eq(tabs[6][1].file:match("[^/]*$"), "search.svg"); eq(tabs[6][1].ink, tabs[4][1].fgcolor)
bar.chips[1].selected = false; bar:_buildChipRow(); eq(bar[1][1][5][1].ink, tabs[4][1].fgcolor)
eq(Pack.partRead("chip_bar_transparent"), true); eq(Pack.partRead("panel_blur"), "own")
edited = "chip_bar_transparent"; eq(Pack.partRead("chip_bar_transparent"), "own", "what the user chose stays"); edited = nil
painted = {}
bar._breadcrumb_zones = {}; eq(bar:_cornerSet(), "round")

local regions = { author = { template = "%authors_short" }, progress = {} }
for _i, grey in ipairs({ false, true }) do
    local card = { grey = grey }
    local column = Hero._buildRightColumn(card, {}, regions, {}, { w = 300, h = 200 })
    local layers = column[1]
    eq(layers[1][1][3].ink, "brass"); eq(layers[1][1][2].ink, "black")
    eq(column.height, 200); eq(layers.dimen.h, 200); eq(layers[2].dimen.h, 200, "the numbers stand at the foot")
    local stack, bar = layers[2][1][1], layers[2][1].bar
    eq((stack[1].inner or stack[1]), bar); eq(bar.width, 300); eq(bar.dimen.w, 300); eq(stack[2].width + bar.height <= 15, true)
    eq(stack[3][1].text, "40%"); eq(stack[3][3].text, "2h"); eq(stack[3][2].width, 300 - 15 - 10)
    card._status_strip_widgets[2].paintTo()
end
-- Over the wall the title moves up to the clock, and the numbers stand level with the cover's foot.
Text.getBaseline = function() return 7 end
regions.status, regions.title, regions.rating = {}, {}, { disabled = true }
local card = { has_wallpaper = true, _cover_spine = { height = 192 }, colors = { fill = "brass", bg = "sand", border = "ink" } }
local column = Hero._buildRightColumn(card, {}, regions, {}, { w = 300, h = 200 })
eq(column.asked, 200 - 12 + 14, "their room goes to the description"); eq(column.height, 200)
local top, below = column[1][1][1], column[1][2][1]
eq(top[1], card._status_strip_widgets[3]); eq(top[2].width, -10); eq(top[3].text, "Emma"); eq(top[4].width, -4); eq(top[5].text, "Jane Austen")
eq(below.bar.colors.border, false); eq(below.bar.colors.bg, "sand")
below[1]:paintTo({}, 0, 100); eq(Block_at, 100 + 10 - 7 - 4, "the letters end where the cover does")
-- The small print is quiet, the time is in words when the line is ours, the cover starts at the edge.
card = { _cover_spine = { height = 190, paintTo = function(_, _, x) card_x = x end } }
regions.progress.template = "%book_pct  %bar  [if:book_time_left]%book_time_left[/if]"
for _i = 1, 2 do column = Hero._buildRightColumn(card, {}, regions, {}, { w = 300, h = 200 }) end
eq(card.left, "1 h 52 min left"); eq(Tokens.expanders.book_time_left({ book_time_left_minutes = 112 }), "01:52", "only there")
eq(card._status_strip_widgets[1][1].fgcolor, dark and "#624D57" or "#44574F")
card._cover_spine:paintTo({}, 30, 0); eq(card_x, 26, "moved once"); card_x = nil
regions.progress.template = "%book_time_left"; Hero._buildRightColumn(card, {}, regions, {}, { w = 300, h = 200 }); eq(card.left, "01:52")
card = {}; column = Hero._buildRightColumn(card, {}, regions, {}, { w = 300, h = 200 })
eq(#column[1][1][1], 3, "on a plain page the title stays")
eq(Hero._buildRightColumn({ unread = true }, {}, regions, {}, { w = 300, h = 200 })[1][2][1][1].text, "Unread")

Night_design = { left = "/o/Night Shelf/theme/plank.left.png", middle = "/o/Night Shelf/theme/plank.middle.png", right = "/o/Night Shelf/theme/plank.right.png" }
eq(Shelf.activePlankDesign(), Night_design); dark = true
eq(Shelf.activePlankDesign().middle, "/o/Night Shelf/theme/plank.night.middle.png")
eq(Shelf.activePlankDesign(), Shelf.activePlankDesign(), "one table, as Bookshelf keeps its strips by it")
Night_design = { middle = "/assets/planks/oak/plank.middle.png" }; eq(Shelf.activePlankDesign(), Night_design)

-- Covers: flat, on the plank, as wide as their height asks for.
eq(Cover:_noShadow(), true); eq(Cover:_wrapCoverInCard(), "card"); eq(Cover._cover_card.border_color, "sand"); eq(Cover._cover_card.radius, 2)
local faded = setmetatable({ fade = 0.5 }, { __index = Cover }); faded:_wrapCoverInCard(); eq(faded._cover_card.border_color, "black")
eq(Shelf.rowWidget({ row = { first = 2, last = 2 }, plan = { entries = { {}, { face_out = true, depth = 9 } } } }), 0, "no pages on top")
local opts = { width = 1190, height = 413, gap = 47, n_slots = 4, show_titles = true, items = { "Emma" } }
local row = Row.new(opts)
eq(opts.width, 1190); eq(opts.height, 413); eq(opts.gap, 47); eq(opts.items[1], "Emma")
local shape = row.cover_h / row.slot_w; assert(shape > 1.42 and shape < 1.55, shape)
eq(row:getSize().h, 413); eq(row:getSize().w, 1190)
row:paintTo({}, 30, 600)
eq(Plank_at, "30," .. 600 + row.cover_h + 17 - 413, "its top is where the covers end"); assert(Row_at:find("^39,600,"), Row_at)
row[1][1][3]:paintTo({}, 200, 900); eq(Title_at, 200 - math.floor((row.slot_w - 40) / 2) .. ",917")
eq(Stack.pickPalette({}, 3), 1, "one colour, no gradient")
theme = "Other"; eq(Stack.pickPalette({}, 3), 3); eq(Row.new(opts).slot_w, 262); eq(Cover:_noShadow(), false); theme = "Night Shelf"
opts.no_badges = true; eq(Row.new(opts).slot_w, 262, "a small module's covers stay")
-- A book that shows its cover: as tall as its spine would be, and as wide as that asks for.
Shelf.bookShape({}, nil, false); Shelf.bookScale({}, { filepath = "/dune.epub" })
local spine = Layout.spineHeight(400); Layout.spineWidthDp(100)
local high, across = Shelf.faceOutCover(400); eq(high, spine); eq(across, spine / 1.5)
eq(Shelf.faceOutCover(400), 200, "once"); eq((Shelf.faceOutSlot({ filepath = "/dune.epub" }, 400)), spine, "drawn ahead at the same size")
eq(#warned, 0, warned[1])

-- The row at the foot.
local foot = Foot:_buildPaginationFooter()
local function drawn(icon) local file = io.open(icon.file); assert(file, icon.file); file:close(); return icon.file:match("[^/]*$") end
eq(drawn(foot[1]), "chevron.left.svg"); eq(foot[2].file, "own"); eq(foot.bold, false); eq(Button.text_font_bold, true)
eq(drawn(Foot:_buildStartMenuIcon()), "menu.svg"); eq(drawn(Foot:_buildMicroModuleIcon()), "modules.svg")
eq(Foot:_buildStartMenuIcon().ink, "#624D57"); eq(Foot:_buildStartMenuIcon().width, 67)
local other = { getSize = 1 }; eq(Foot:_wrapAsFooterButton(other), other, "the others stay"); eq(Icon:new{ icon = "chevron.left" }.file, "own")
eq(#warned, 0, warned[1])

-- Another tab chosen: the row flashes once, so the old one leaves no shadow.
local flashes = {}
bar._breadcrumb_zones = nil; bar:paintTo({}, 0, 100)
UI.nextTick = function(_, f) f() end; UI.setDirty = function(_, _, kind, row) table.insert(flashes, kind .. row.y .. "+" .. row.h) end
bar._chip_dimens.recent = { x = 90, y = 0, w = 40, h = 30 }
bar:paintTo({}, 0, 100); flashes = {}; bar.active = "recent"; bar:paintTo({}, 0, 100); bar:paintTo({}, 0, 100); eq(table.concat(flashes, " "), "flashui100+32")
bar.active = "cwa"; bar:paintTo({}, 0, 100); eq(#flashes, 2); eq(#warned, 0, warned[1])

-- A book that opens stays flat, and the card says which. One that CWA still has to send has the download's card.
local cards = {}
mod("cwacard", { opening = function(title, author) table.insert(cards, title .. "/" .. tostring(author)) end })
mod("cwalibrarysync", { placeholderName = function(_, file) return file == "/waiting [7].epub" and "waiting [7].epub" or nil end })
Foot:_paintOpeningEffect("/dune.epub"); Foot:_paintOpeningEffect("/a/Emma.epub"); Foot:_paintOpeningEffect("/waiting [7].epub")
Cover.last_tapped = { book = { filepath = "/persuasion.epub", title = "Persuasion" } }; Foot._paintOpeningEffect({}, "/persuasion.epub"); eq(Cover.last_tapped, nil)
eq(Shelf.paintOpeningTilt({ book = { filepath = "/x.epub", title = "X" } }), nil)
effect = false; Foot:_paintOpeningEffect("/dune.epub"); effect = true
Park.isParked, Park.parkedFile = function() return true end, function() return "/open.epub" end
Foot:_paintOpeningEffect("/open.epub") -- still open behind the shelf: there at once, without a card
eq(table.concat(cards, ", "), "Dune/Frank Herbert, Emma/nil, Persuasion/nil, X/nil"); eq(tipped, 0); eq(#warned, 0, warned[1])

-- The colours of a card: the look's own, as negatives at night.
dark = false; eq(Night.colours().ink, "#13241F"); eq(Night.colours().brass, "brass"); dark = true; eq(Night.colours().paper, "#F1E5E8"); dark = false

-- A black and white screen: clear greys, and one flash of the top panel for each new book.
colour_screen, flashes, slot.broken = false, {}, nil
eq(#Night.GREYS, #Night.PALETTE)
for i, hex in ipairs(Night.GREYS) do
    local grey = tonumber(hex:sub(2, 3), 16)
    eq(hex, ("#%02x%02x%02x"):format(grey, grey, grey)); eq(grey % 17, 0, "one of e-ink's own greys")
    slot.entry.look = { r = grey, g = grey, b = grey }
    slot:_renderIntoAt(bb, 0, 0, false); eq(seen.title.fgcolor, grey <= 0x55 and "255,255,255" or "0,0,0", hex)
    assert(grey <= 0x55 or grey >= 0xbb, "a middle grey is hard to read on, " .. i)
end
eq((Colors.colorAt({ mode = "random" }, 1, 1, "/dune.epub")), 0x11)
eq(Night.colours().ink, "#000000"); eq(Night.colours().paper, "#FFFFFF"); eq(Night.colours().quiet, "#333333")
Cover:_wrapCoverInCard(); eq(Cover._cover_card.border_color, "#333333")
local top_panel = setmetatable({ _hero_parent = { { dimen = { y = 0, h = 400 } } }, _preview_book = { filepath = "/a" } }, { __index = Foot })
top_panel:_swapHeroInPlace(); top_panel:_swapHeroInPlace(); eq(#flashes, 1); eq(flashes[1], "flashui0+400")
top_panel._preview_book = { filepath = "/b" }; colour_screen = true; top_panel:_swapHeroInPlace(); eq(#flashes, 1); eq(top_panel.swaps, 3)

-- A colour e-ink screen: what changes flashes in colour, as Bookshelf's Ghostbusters does elsewhere.
do
    local sent
    local UIManager = require("ui/uimanager")
    local before = UIManager.setDirty
    local function own(_, _, mode, region, dither)
        if type(mode) == "function" then mode, region, dither = mode() end
        table.insert(sent, mode .. (region and region.h or "all") .. (dither and "c" or ""))
    end
    UIManager.setDirty = own
    local timer
    UIManager.scheduleIn = function(_, _, f) timer = f end; UIManager.unschedule = function(_, f) if timer == f then timer = nil end end
    local function after(fn, ...) sent = {}; fn(...); eq(UIManager.setDirty, own); return table.concat(sent, " ") end
    colour_screen = true; eq(Ghost.mode(), "off", "a screen without colour e-ink")
    eq(after(plugin._raiseInPlace, plugin), "ui800")
    kaleido = true; eq(Ghost.mode(), "ghostbusters")
    -- Back from a book: quiet until the last change, then the whole screen once.
    local home = setmetatable({}, { __index = Foot })
    eq(after(plugin._raiseInPlace, plugin), "ui800"); eq(after(home.softRefresh, home), "ui100 fullallc"); eq(timer, nil)
    eq(after(plugin._raiseInPlace, plugin), "ui800", "raised again behind the shelf"); eq(after(home.softRefresh, home), "ui100")
    eq(plugin:onShowingReader(), "opened"); home.reorders = print
    after(plugin._raiseInPlace, plugin); eq(after(home.softRefresh, home), "ui100"); eq(after(home._swapShelvesInPlace, home), "ui500 fullallc", "in the new order")
    eq(Park.unpark(), true); after(plugin._raiseInPlace, plugin); eq(after(timer), "fullallc", "nothing followed"); eq(after(home.softRefresh, home), "ui100")
    plugin:onShowingReader()
    eq(after(Foot._repaintSelectionHighlight, top_panel), "full200c")
    eq(after(Foot._redrawForSource, top_panel), "ui0 fullallc", "nothing of no size")
    top_panel._preview_book, top_panel.draws = { filepath = "/c" }, true
    eq(after(top_panel._swapHeroInPlace, top_panel), "full400c"); eq(after(top_panel._swapHeroInPlace, top_panel), "ui400", "the same book again")
    eq(after(Bar._gotoPage, bar), "full32c", "more tabs")
    eq(after(home._previewBook, home, { filepath = "/a" }), "ui300 fullallc", "a chosen book"); eq(after(home._previewBook, home, { filepath = "/a" }), "ui300")
    eq(after(home._dropLift, home), ""); home.lifted = true; eq(after(home._dropLift, home), "fullallc"); eq(home:_dropLift(), true)
    -- Another page, another tab, books in another order: the whole screen once. The same books again: quiet.
    local shelf = setmetatable({ _wipe_dir = 1, _page_items = { { filepath = "/a" }, false, { label = "Dune" } } }, { __index = Foot })
    eq(after(shelf._swapShelvesInPlace, shelf), "ui500 fullallc")
    shelf.coming = { { filepath = "/a" }, false, { label = "Dune" } }; eq(after(shelf._swapShelvesInPlace, shelf), "ui500")
    shelf.coming = { { label = "Dune" }, false, { filepath = "/a" } }; eq(after(shelf._swapShelvesInPlace, shelf), "ui500 fullallc")
    eq(after(shelf._rebuildRefreshBelowHero, shelf), "full600 fullallc"); eq(Night.flashes(), true)
    eq(Wipe.resolveSteps(), nil, "in one go"); eq(Wipe.resolveWipeSteps(), nil); eq(Wipe.resolveSteps("start_menu_animation"), nil)
    -- In the dark (cwadark_spec.lua has the rest): colour for the shelf, the flash for dark pages elsewhere.
    local dark_flash = darkness[3]; eq(darkness[2](), true); eq(darkness[4](), false)
    after(plugin._raiseInPlace, plugin); eq(darkness[4](), true); after(timer)
    local function closes() UIManager:setDirty(nil, "flashui"); UIManager:setDirty(nil, function() return "partial", { h = 7 } end) end
    eq(after(dark_flash, true, closes), "flashuiall partial7", "by day"); require("device").screen.night_mode = true
    eq(after(dark_flash, true, closes), "fullallc full7c"); eq(after(dark_flash, false, closes), "fullall full7"); require("device").screen.night_mode = nil
    chosen.shelf_page_animation = "slow"; eq(Wipe.resolveSteps(), 12, "the user's choice"); chosen.shelf_page_animation = nil
    chosen.shelf_full_refresh = false; eq(Ghost.mode(), "off", "the user's choice"); chosen.shelf_full_refresh = nil
    ghosting, chosen.anti_ghosting = "auto", "auto"; eq(Ghost.mode(), "auto"); eq(after(plugin._raiseInPlace, plugin), "ui800")
    eq(after(shelf._swapShelvesInPlace, shelf), "ui500 partial9"); eq(Wipe.resolveSteps(), 12); eq(Night.flashes(), false)
    ghosting, chosen.anti_ghosting, kaleido = nil, nil, nil
    UIManager.setDirty = before
end

-- The first start: no guide on top, and a page that says the books are coming.
colour_screen, dark = true, false
eq(Repo.currentFilepath(), nil)
local empty = setmetatable({ home = true }, { __index = Foot })
local words, asks = empty:_emptyShelfText()
assert(words:find("on their way \xC2\xB7 They appear", 1, true), words); eq(asks, false)
coming = false; words, asks = empty:_emptyShelfText(); eq(words, "No books here yet \xC2\xB7 Pick a folder"); eq(asks, true); coming = true
empty.home = false; eq((empty:_emptyShelfText()), "No books here yet \xC2\xB7 Pick a folder", "only on Home"); empty.home = true
empty:_buildEmptyShelf()
local empty_card = empty._hero_parent[5]
eq(empty_card.background, nil); eq(empty_card.bordersize, 0)
local column = empty_card[1][1]
eq(column.laid_out, true); eq(column[1].face.name, "InstrumentSerif-Regular.ttf"); eq(column[1].fgcolor, "#13241F"); eq(column[1].width, 900)
eq(column[2].face.name, "SpaceGrotesk-Regular.ttf"); eq(column[2].fgcolor, "#44574F"); eq(column[3].frame.background, "#FFFFFF")
local welcome = Hero._renderEmpty({ width = 1000, height = 400 }); eq(welcome.dimen.h, 400); eq(welcome[1][1].text, "Welcome to your library")
eq(#warned, 0, warned[1])

-- Bookshelf's windows: square, a thin edge, and an X that closes.
eq(Space.radius.window, 0); eq(Space.radius.default, 7)
local Kit = { RADIUS = 7, titleFace = function() return "own" end }; loaded.bookshelf_popup_kit(Kit); eq(Kit.RADIUS, 0)
eq(Kit.titleFace().name, "InstrumentSerif-Regular.ttf")
local own_face = function(_, name) return name, true end
Fonts.getFace = own_face
local List = { _renderTitleBar = function(broken)
    if broken then error("broken") end
    local face, bold = Fonts:getFace("cfont", 22, { bold = true })
    return { face = face, bold = bold, small = Fonts:getFace("cfont", 14) }
end }
loaded.bookshelf_library_modal(List)
local head = List._renderTitleBar(); eq(head.face.name, "InstrumentSerif-Regular.ttf"); eq(head.bold, false); eq(head.small, "cfont")
eq(pcall(List._renderTitleBar, true), false); eq(Fonts.getFace, own_face)
local editor = { onPageKey = 1, onTapClose = 1, movable = { { bordersize = 2 } } }
local Editor = { editTab = function() require("ui/uimanager")._window_stack = { { widget = {} }, { widget = editor } } end }
loaded.bookshelf_chip_editor(Editor); Editor:editTab(); eq(editor.cwa_frame.bordersize, 1)
local Corner = { _buildPanel = function() return { bordersize = 2, padding = 4, shadow = 2 }, "rows" end, handleEvent = function() return "gesture" end,
    _close = function(self) self.closed = true end, _burger_region = "cross" }
loaded.bookshelf_start_menu(Corner)
local panel, rows = Corner:_buildPanel({}, 100); eq(rows, "rows"); eq(panel.bordersize + panel.padding, 6); eq(panel.shadow, 0); eq(Corner.cwa_frame, panel)
Corner:_buildPanel({}, 100, "folder"); eq(Corner.cwa_frame, panel)
local function touch(ges, where) return { handler = "onGesture", args = { { ges = ges, pos = { intersectWith = function(_, area) return area == where end } } } } end
eq(Corner:handleEvent(touch("tap", "elsewhere")), "gesture"); eq(Corner:handleEvent(touch("swipe", "cross")), "gesture"); eq(Corner.closed, nil)
eq(Corner:handleEvent(touch("tap", "cross")), true); eq(Corner.closed, true)
-- Marks on covers: the bar is enough, and a finished book has its mark inside.
local shows_bar = true
shelf_mod("cover_marks", { shown = function(mark, surface) eq(mark, "progress_bar"); eq(surface, "covers"); return shows_bar end })
local marked = Marks.decide({ glyph = "in_progress", bar = false, bar_pct = 0 }, "covers"); eq(marked.glyph, nil); eq(marked.bar, true)
shows_bar = false; eq(Marks.decide({ glyph = "in_progress" }, "covers").glyph, "in_progress", "without bars the bookmark stays")
eq(Marks.decide({ glyph = "complete_bookmark" }).glyph, "complete_tickbox")
badge_style = "bookmark"; eq(Marks.decide({ glyph = "complete_bookmark" }).glyph, "complete_bookmark", "chosen by the user"); badge_style = nil
-- A chosen spine has no room above its row, which the kept picture would cut off.
Slot.lift_headroom = 40; slot.broken = nil; slot:_renderIntoAt(bb, 0, 0, false); eq(seen.room, 0); eq(slot.lift_headroom, 40)
eq(#warned, 0, warned[1])

-- Another theme: all of it Bookshelf's own again.
theme, painted, bar._breadcrumb_zones = "Oak", {}, nil
eq((select(2, empty:_emptyShelfText())), true); empty:_buildEmptyShelf(); eq(empty._hero_parent[5].background, "grey"); eq(Hero._renderEmpty({}), "box")
assert(Repo.currentFilepath())
eq(Space.radius.window, 7); eq(Kit.RADIUS, 7); eq(Kit.titleFace(), "own"); eq(Marks.decide({ glyph = "complete_bookmark" }).glyph, "complete_bookmark"); eq(Corner:handleEvent(touch("tap", "cross")), "gesture")
eq(Night.colours(), nil); Foot:_paintOpeningEffect("/dune.epub"); eq((Shelf.paintOpeningTilt()), 1); eq(tipped, 2); eq(#cards, 4)
tall, wide = measure({ filepath = "/dune.epub" }); eq(tall, 200); eq(wide, 20)
Colors.apply(entries, 1, 2); eq(entries[2].w, 30)
eq(Layout.topEdgeHeight(300), 40); eq(Shelf.plankInset(9), 7); eq(Shelf.plankFace(300), 10); eq(bar:_cornerSet(), "round")
slot.broken = nil; bands = 0; slot:_renderIntoAt(bb, 0, 0, false); eq(seen[1], "Sans.ttf"); eq(bands, 0); eq(seen.skin, nil); eq(slot:_renderKey(), "key"); eq(Shelf.shadowsEnabled(), true)
 eq(seen.title.fgcolor, "white")
eq(Colors.colorAt({ mode = "random" }, 1, 1, "/dune.epub"), "own")
bar:_buildChipRow(); bar:paintTo({}, 0, 100); eq(table.concat(painted, " "), "frame line box1 box3")
eq(#warned, 0, warned[1])

-- A Bookshelf without a function we go around: that part is left out, the others stay.
theme, Night.installed, Shelf.plankInset, Hero._buildRightColumn = "Night Shelf", nil, nil, nil
Night.install(); table.sort(warned); eq(table.concat(warned, ", "), "flat shelf, top panel")
print("all night shelf tests passed")
