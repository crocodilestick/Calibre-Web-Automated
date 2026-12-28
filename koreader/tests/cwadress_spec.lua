-- CWA's look for KOReader's windows, on stand-ins for the kinds of windows.
-- luajit koreader/tests/cwadress_spec.lua koreader/plugins/cwasync.koplugin
package.path = (arg[1] or "koreader/plugins/cwasync.koplugin") .. "/?.lua;" .. package.path

local function eq(got, want, what)
    if got ~= want then error((what or "") .. ": got " .. tostring(got) .. ", want " .. tostring(want), 2) end
end
local function mod(name, value) package.preload[name] = function() return value end; return value end

local warned, on, colour, inverse, tints, whites = {}, true, true, 0, {}, 0
mod("logger", { warn = function(_, name, why) table.insert(warned, tostring(name) .. " " .. tostring(why)) end })
mod("libs/libkoreader-lfs", { currentdir = function() return "/ko" end,
    attributes = function(path) return path:find("^%./fonts/%.%./plugins/x/") and "file" or nil end })
local bb = { getInverse = function() return inverse end, paintRect = function() whites = whites + 1 end }
function bb:multiplyRectRGB(...) table.insert(tints, "x" .. table.concat({ ... }, " ")) end
function bb:blendRectRGB32(...) table.insert(tints, "+" .. table.concat({ ... }, " ")) end
local screen = { bb = bb, night_mode = false, isColorEnabled = function() return colour end,
    getWidth = function() return 1000 end, getHeight = function() return 1400 end }
mod("device", { screen = screen })
mod("ffi/blitbuffer", { COLOR_WHITE = "white", ColorRGB32 = function(r, g, b, a)
    local name = ("%02x%02x%02x%02x"):format(r, g, b, a)
    return setmetatable({ invert = function() return "not " .. name end }, { __tostring = function() return name end, __concat = function(x, y) return tostring(x) .. tostring(y) end })
end })
local concat = table.concat
table.concat = function(list, sep) -- luacheck: ignore
    local out = {}
    for i, v in ipairs(list) do out[i] = tostring(v) end
    return concat(out, sep)
end
mod("util", { arrayReferences = function(list, item) return list[1] == item end })
local Size = mod("ui/size", { radius = { window = 7, button = 7 }, border = { default = 1, window = 2 }, padding = { large = 10 } })
local Space = setmetatable({}, { __index = function() return 7 end })
package.loaded["lib/bookshelf_space"] = { radius = Space }
local Font = mod("ui/font", { sizemap = { x_smalltfont = 20, infofont = 24, cfont = 24, infont = 22 } })
function Font:getFace(name, size) return { orig_font = name, orig_size = size or self.sizemap[name or "cfont"] } end
local get_face = Font.getFace
local Button = mod("ui/widget/button", { text_font_bold = true })
local TitleBar = { subtitle_face = { orig_font = "sub", orig_size = 18 } }
package.loaded["ui/widget/titlebar"] = TitleBar
local Icon = mod("ui/widget/iconwidget", {})
function Icon:init() self.file = self.file or "KOReader's" end

-- A window: it builds a frame, text and an icon as KOReader's do.
local function kind(field, extra)
    local class = extra or {}
    class.__index = class
    class.title_face = { orig_font = "x_smalltfont", orig_size = 20 }
    class.face = { orig_font = "infofont", orig_size = 24 }
    function class:new(o) o = setmetatable(o, self); o:init(); return o end
    function class:init()
        if self.broken then error("broken") end
        self.seen = { face = self.face.orig_font, size = self.face.orig_size, code = Font:getFace("infont").orig_font, plain = Font:getFace("cfont", 9).orig_font,
            radius = Size.radius.window, shelf = Space.window, bold = Button.text_font_bold,
            title = self.title_face, bar = TitleBar.subtitle_face.orig_font }
        self.icon_widget = { icon = "notice-info" }; Icon.init(self.icon_widget)
        local frame = { bordersize = 2, radius = 7, getSize = function() return { w = 300, h = 200 } end }
        if field then self[field] = frame else self.movable = { frame } end
    end
    function class:paintTo(_, x, y)
        local frame = field and self[field] or self.movable[1]
        frame.dimen = { x = x, y = y, w = 1, h = 1 }
    end
    return class
end
local Info = mod("ui/widget/infomessage", kind())
local Confirm = mod("ui/widget/confirmbox", kind())
function Confirm:addWidget(widget) self.added = widget; self:init() end
function Confirm:getAddedWidgetAvailableWidth() return 600 end
local Buttons = mod("ui/widget/buttondialog", kind())
local Dict = mod("ui/widget/dictquicklookup", kind("dict_frame", { update = function(self) self.face_now = Font:getFace("cfont").orig_font end }))
for name, field in pairs({ multiconfirmbox = false, notification = "frame", trapwidget = "frame", inputdialog = "dialog_frame", textviewer = "frame" }) do
    mod("ui/widget/" .. name, kind(field or nil))
end
local loads = 0
package.preload["lib/bookshelf_page_dialog"] = function() loads = loads + 1; return kind("frame") end
package.preload["lib/bookshelf_library_modal"] = function() return kind("frame") end
mod("ui/widget/textboxwidget", { new = function(_, o) return o end })
mod("ui/widget/container/framecontainer", { new = function(_, o) return o end })
mod("ui/widget/qrwidget", { new = function(_, o) o.image = "qr"; return o end })
local shown
local repaints = 0
local UIManager = mod("ui/uimanager", { _window_stack = {}, show = function(_, w) shown = w end, widgetRepaint = function() repaints = repaints + 1 end })

local Dress = require("cwadress")
-- Before the look: a question of ours is KOReader's own, with its title above the text.
Dress.ask{ title = "Pair?", text = "It syncs.", ok_text = "Pair" }
eq(shown.text, "Pair?\n\nIt syncs."); eq(shown.ok_text, "Pair"); eq(shown.seen.radius, 7); eq(shown.cwa_frame, nil)
local code = Dress.code{ title = "Scan", address = "http://h", code = "ABCD", note = "or", buttons = {} }
eq(#code._added_widgets, 4); eq(code._added_widgets[3].face.orig_font, "infofont"); eq(code.cwa_frame, nil)

-- A download with the look, not set up yet: only our own windows wear it, with the fonts it brought.
for _i, folder in ipairs({ "/ko/plugins/x/", "plugins/x/", "./plugins/x/" }) do Dress.fontsFrom(folder); eq(Dress.fonts, "../plugins/x/") end
Dress.ask{ title = "Pair?", text = "It syncs." }
eq(shown.text, "Pair?"); eq(shown.face.orig_font, "../plugins/x/InstrumentSerif-Regular.ttf"); eq(shown.added.text, "It syncs.")
eq(shown.added.face.orig_font, "../plugins/x/SpaceGrotesk-Regular.ttf"); eq(shown.cwa_frame.radius, 0)
code = Dress.code{ title = "Scan", address = "http://h", code = "ABCD", note = "or", buttons = {} }
eq(code._added_widgets[1][1].image, "qr"); eq(code._added_widgets[1].padding >= code._added_widgets[1][1].width * 4 / 25, true, "white around it"); eq(code._added_widgets[3].face.orig_font, "../plugins/x/InstrumentSerif-Regular.ttf"); eq(code.seen.radius, 0)
eq(Info:new{}.cwa_frame, nil, "KOReader's stay"); Dress.fonts = nil

-- The theme is on.
Dress.is_on = function() return on end
Dress.install(true); Dress.install(true)
for _i, name in ipairs({ "infomessage", "dictquicklookup", "iconwidget" }) do require("ui/widget/" .. name) end
eq(loads, 0, "Bookshelf's windows are not loaded for this")
local info = Info:new{}
eq(info.seen.face, "SpaceGrotesk-Regular.ttf"); eq(info.seen.size, 24); eq(info.seen.code, "infont", "code keeps its letters")
eq(info.seen.plain, "SpaceGrotesk-Regular.ttf"); eq(info.seen.radius, 0); eq(info.seen.shelf, 0); eq(info.seen.bold, false)
eq(info.seen.title.orig_font, "InstrumentSerif-Regular.ttf"); eq(info.seen.title.orig_size, 24); eq(info.seen.bar, "SpaceGrotesk-Regular.ttf")
eq(info.icon_widget.file:match("[^/]*$"), "notice-info.svg"); io.open(info.icon_widget.file):close()
eq(info.movable[1].radius, 0); eq(info.movable[1].bordersize, 1)
-- KOReader has its own back, after an error too.
local function own() eq(Font.getFace, get_face); eq(Size.radius.window, 7); eq(Space.window, 7); eq(Button.text_font_bold, true); eq(TitleBar.subtitle_face.orig_font, "sub") end
own(); eq(pcall(Info.new, Info, { broken = true }), false); own()
local icon = { icon = "notice-info" }; Icon.init(icon); eq(icon.file, "KOReader's")
eq(Info:new{ face = { orig_font = "mine", orig_size = 9 } }.seen.face, "mine", "a face someone chose stays")
eq(Info:new{ monospace_font = true }.seen.face, "infofont")

-- Paper on a colour screen at night, over the whole frame; none on a black and white one, nor on a see-through window.
info:paintTo(bb, 10, 20); eq(#tints, 0, "white by day")
screen.night_mode = true; info:paintTo(bb, 10, 20); eq(tints[1], "x10 20 300 200 f1e5e8ff")
inverse = 1; info:paintTo(bb, 10, 20); eq(tints[2], "+10 20 300 200 not 64baa424"); inverse = 0
colour = false; info:paintTo(bb, 10, 20); colour = true
info.movable.alpha = 0.5; info:paintTo(bb, 10, 20); info.movable.alpha = nil; eq(#tints, 2)
-- A tapped button is drawn again on the window: white first, then the button, then the paper.
info:paintTo(bb, 10, 20); tints = {}
local tapped = { getSize = function() return { w = 50, h = 30 } end }
UIManager:widgetRepaint(tapped, 20, 30); eq(repaints, 1); eq(#tints, 0)
UIManager._window_stack = { { widget = info } }
UIManager:widgetRepaint(tapped, 20, 30); eq(tints[1], "x20 30 50 30 f1e5e8ff"); eq(whites, 1); eq(repaints, 2)
UIManager:widgetRepaint(tapped, 700, 30); eq(#tints, 1, "elsewhere"); eq(repaints, 3)
local scroller = { tapped, dimen = { x = 15, y = 25, w = 100, h = 90 } }
tapped.show_parent = { cropping_widget = scroller }
UIManager:widgetRepaint(tapped, 20, 30); eq(tints[2], "x15 25 100 90 f1e5e8ff", "a list that scrolls draws itself")

-- The dictionary, also when it turns to another entry; both it and the menu over a text are ZenOS's when that runs.
local dict = Dict:new{}; dict:update(); eq(dict.face_now, "SpaceGrotesk-Regular.ttf")
package.loaded["apps/reader/readerui"] = { instance = { zenos = {} } }
eq(Dict:new{}.cwa_frame, nil); eq(Buttons:new{ anchor = 1 }.cwa_frame, nil); assert(Buttons:new{}.cwa_frame)
package.loaded["apps/reader/readerui"] = nil; assert(Buttons:new{ anchor = 1 }.cwa_frame)
eq(require("ui/widget/inputdialog"):new{ fullscreen = true }.cwa_frame, nil)
eq(require("ui/widget/trapwidget"):new{ what = {} }.cwa_frame, nil, "our card")
-- Bookshelf's own, when it first loads one.
local page = require("lib/bookshelf_page_dialog"):new{}
eq(loads, 1); eq(page.seen.shelf, 0); eq(page.frame.radius, 0); eq(page.frame.bordersize, 2, "it counts with its edge")
eq(require("lib/bookshelf_page_dialog"), package.loaded["lib/bookshelf_page_dialog"])

-- A list of buttons has its title in the serif, a long text there stays in the sans.
Buttons.info_face = { orig_font = "infofont", orig_size = 24 }
eq(Buttons:new{ title = "Arrange: Home" }.info_face.orig_font, "InstrumentSerif-Regular.ttf"); eq(Buttons:new{ title = ("long "):rep(20) }.info_face.orig_font, "SpaceGrotesk-Regular.ttf")
-- A window without a kind.
tints = {}
local loose, frame = {}, { bordersize = 2, radius = 7, paintTo = function() end, getSize = function() return { w = 40, h = 30 } end }
Dress.frame(loose, frame, 1); frame:paintTo(bb, 5, 6); eq(tints[1], "x5 6 40 30 f1e5e8ff"); eq(frame.radius, 0); eq(loose.cwa_frame, frame)

screen.night_mode = false
on = false; local plain = Info:new{}; eq(plain.seen.face, "infofont"); eq(plain.cwa_frame, nil); eq(plain.icon_widget.file, "KOReader's")
eq(#warned, 0, warned[1])
print("all window tests passed")
