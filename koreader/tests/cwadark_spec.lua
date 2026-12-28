-- Night mode on colour e-ink: which refreshes become a flash.
-- luajit koreader/tests/cwadark_spec.lua koreader/plugins/cwasync.koplugin
package.path = (arg[1] or "koreader/plugins/cwasync.koplugin") .. "/?.lua;" .. package.path
local ffi = require("ffi")
local function eq(got, want, what)
    if got ~= want then error((what or "") .. ": got " .. tostring(got) .. ", want " .. tostring(want), 2) end
end
local function mod(name, value) package.preload[name] = function() return value end; return value end

local sent, warned = {}, 0
mod("logger", { warn = function() warned = warned + 1 end })
local W, H = 400, 600
local pixels = ffi.new("uint8_t[?]", W * H * 4)
local bb = { w = W, h = H, pixel_stride = W, stride = W * 4, data = pixels, getPhysicalRect = function(_, ...) return ... end }
local function draw(value, x, y, w, h) for row = y, y + h - 1 do for col = x, x + w - 1 do pixels[(row * W + col) * 4 + 1] = value end end end
local function panel(kind) return function(_, _, _, _, h, dither) table.insert(sent, kind .. h .. (dither and "c" or "")) end end
local Screen = mod("device", { screen = { bb = bb, night_mode = false, refreshUIImp = panel("ui"), refreshFullImp = panel("full"),
    refreshPartialImp = panel("partial"), refreshFlashUIImp = panel("flashui") } }).screen
local UI = mod("ui/uimanager", { FULL_REFRESH_COUNT = 6, _window_stack = {} })
local rate
G_reader_settings = { readSetting = function(_, name) eq(name, "night_full_refresh_count") return rate end }
function UI:getRefreshRate() return 6, rate or 6 end
function UI:ToggleNightMode() self.FULL_REFRESH_COUNT = rate or 6 end
function UI:show(widget) table.insert(sent, "show " .. widget.name) end
function UI:close(widget) table.insert(sent, "close " .. widget.name) return "gone" end

local flashes, waiting = true, false
local function around(owner, name, make) owner[name] = make(assert(owner[name], name)) end
require("cwadark").install(around, function() return flashes end, function(colour, redraw, ...)
    table.insert(sent, colour and "colour:" or "grey:") return redraw(...)
end, function() return waiting end)

local function after(fn, ...) sent = {}; fn(...); return table.concat(sent, " ") end
local function ui(...) return after(Screen.refreshUIImp, Screen, ...) end
local shelf, menu, book = { name = "bookshelf", covers_fullscreen = true }, { name = "menu" }, { name = "ReaderUI", covers_fullscreen = true }
local function windows(...) UI._window_stack = {}; for i, w in ipairs({ ... }) do UI._window_stack[i] = { widget = w } end end

-- By day everything stays as it is asked for.
windows(shelf, menu); draw(200, 0, 0, W, H)
eq(ui(0, 0, W, H), "ui600"); eq(after(Screen.refreshFullImp, Screen, 0, 0, W, H, true), "full600c")
eq(after(UI.show, UI, menu), "show menu"); eq(after(UI.close, UI, menu), "close menu"); eq(UI.FULL_REFRESH_COUNT, 6); eq(select(2, UI:getRefreshRate()), 1)
-- In the dark: a menu's other page flashes, a switch on the same page doesn't.
Screen.night_mode = true; UI:ToggleNightMode(true); eq(UI.FULL_REFRESH_COUNT, 1)
eq(ui(0, 0, W, H), "full600", "nothing known yet"); eq(ui(0, 0, W, H), "ui600", "the same again")
draw(0, 340, 100, 30, 15); eq(ui(0, 0, W, H), "ui600", "a switch")
draw(0, 0, 100, W, 40); eq(ui(0, 0, W, H), "ui600", "and its whole row"); draw(200, 0, 100, W, 40); eq(ui(0, 0, W, H), "ui600")
for row = 0, 9 do draw(0, 20, 60 * row + 10, 200, 20) end; eq(ui(0, 0, W, H), "full600", "another page")
draw(90, 0, 0, W, 50); eq(ui(0, 0, W, 50), "ui50", "a small part"); eq(ui(0, 0, W, H), "ui600", "and known since")
draw(10, 0, 0, W, H); eq(after(Screen.refreshPartialImp, Screen, 0, 0, W, H), "partial600"); eq(ui(0, 0, W, H), "ui600", "shown already")
draw(80, 0, 0, W, H); eq(after(Screen.refreshFlashUIImp, Screen, 0, 0, W, H), "flashui600"); eq(ui(-5, -5, W + 50, H + 50), "ui650", "over the edge")
-- The shelf: the flash for dark pages first, then the colours. Not while its flash is due anyway.
draw(30, 0, 0, W, H); windows(shelf, { name = "notice", toast = true }); eq(ui(0, 0, W, H), "full600 full600c")
draw(130, 0, 0, W, H); waiting = true; eq(ui(0, 0, W, H), "ui600"); eq(after(UI.close, UI, menu), "close menu"); waiting = false
eq(after(Screen.refreshFullImp, Screen, 0, 0, W, H, true), "full600 full600c"); eq(after(Screen.refreshFullImp, Screen, 0, 0, W, H), "full600")
-- A book: selecting text stays quiet, a menu over it doesn't.
windows(shelf, book); draw(230, 0, 0, W, H); eq(ui(0, 0, W, H), "ui600"); eq(after(Screen.refreshFullImp, Screen, 0, 0, W, H, true), "full600 full600c", "a book opens")
windows(book, { name = "menu", { tab_item_table = {} } }, { name = "notice", toast = true }); eq(after(Screen.refreshFullImp, Screen, 0, 0, W, H, true), "full600", "KOReader's menu, ZenOS's bar")
windows(book, menu); draw(30, 0, 0, W, H); eq(ui(0, 0, W, H), "full600")
-- Windows that come and go.
eq(after(UI.show, UI, menu), "grey: show menu"); eq(after(UI.close, UI, menu), "grey: close menu", "over a book")
local page = { name = "page", covers_fullscreen = true }
windows(shelf, page); eq(after(UI.close, UI, page), "colour: close page"); eq(UI:close(page), "gone"); eq(after(UI.close, UI, shelf), "close bookshelf")
eq(after(UI.show, UI, { name = "x", toast = true }), "show x"); eq(after(UI.show, UI, { name = "x", invisible = true }), "show x")
-- The user's own choices.
rate = 4; UI:ToggleNightMode(true); eq(UI.FULL_REFRESH_COUNT, 4); eq(select(2, UI:getRefreshRate()), 4); rate = nil
flashes = false; draw(200, 0, 0, W, H); eq(ui(0, 0, W, H), "ui600"); eq(after(UI.show, UI, menu), "show menu"); UI:ToggleNightMode(true); eq(UI.FULL_REFRESH_COUNT, 6)
-- When the pixels can't be read, the refresh goes out as it was asked for.
flashes, Screen.bb = true, {}; eq(warned, 0); eq(ui(0, 0, W, H), "ui600"); eq(ui(0, 0, W, H), "ui600"); eq(warned, 1)
print("all dark tests passed")
