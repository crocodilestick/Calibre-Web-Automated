-- Tests for how Bookshelf and ZenOS live together (cwazenos.lua):
-- luajit cwazenos_spec.lua ../plugins/cwasync.koplugin
package.path = (arg[1] or ".") .. "/?.lua;" .. package.path

local function eq(a, b, what)
    if a ~= b then error((what or "not equal") .. ": " .. tostring(a) .. " ~= " .. tostring(b), 2) end
end
local function mod(name, value) package.loaded[name] = value; return value end

local warned, ticks = {}, {}
mod("logger", { warn = function(...) table.insert(warned, table.concat({ ... }, " ")) end })
local UIManager = mod("ui/uimanager", { nextTick = function(_, f) table.insert(ticks, f) end })
function UIManager:close(widget)
    for i, window in ipairs(self._window_stack) do
        if window.widget == widget then return table.remove(self._window_stack, i) end
    end
end
local function windows(...)
    UIManager._window_stack = {}
    for _, widget in ipairs({ ... }) do table.insert(UIManager._window_stack, { widget = widget }) end
end
local function open()
    local names = {}
    for _, window in ipairs(UIManager._window_stack) do table.insert(names, window.widget.name) end
    return table.concat(names, " ")
end
local FileManager = mod("apps/filemanager/filemanager", {})
local settings = { start_with = "bookshelf" }
G_reader_settings = { readSetting = function(_, name) return settings[name] end }

local Zen = require("cwazenos")
Zen.keepBookshelf(); eq(Zen.kept, nil, "without ZenOS")

-- ZenOS's own functions.
local went
local utils = mod("common/utils", { closeWidgetsAbove = function(anchor)
    local stack = UIManager._window_stack
    while #stack > 0 and stack[#stack].widget ~= anchor do table.remove(stack) end
end })
local library = mod("common/library_navigation", { showFromReader = function(_, _, opts) went = opts or "zen"; return "zen" end,
    openDefault = function(_, _, close_menu) close_menu(); went = "zen's home" end })
Zen.keepBookshelf(); eq(Zen.kept, true)
local once = utils.closeWidgetsAbove; Zen.keepBookshelf(); eq(utils.closeWidgetsAbove, once)

local fm = { name = "files" }
FileManager.instance = fm
local shelf = { name = "shelf", _redrawForSource = function() end, _opened_book = true }
local card, home, menu = { name = "card", what = { brief = true } }, { name = "home" }, { name = "menu" }

-- Into a book: the shelf it was opened from and the card stay, below and above it.
fm.tearing_down = true
windows(fm, home, shelf, menu, card); utils.closeWidgetsAbove(fm); eq(open(), "files shelf card")
shelf._opened_book = false
windows(fm, shelf, home, card); utils.closeWidgetsAbove(fm); eq(open(), "files card", "a book opened in ZenOS")
-- Everywhere else ZenOS does as it likes; KOReader could not end with a window left.
shelf._opened_book, fm.tearing_down = true, nil
windows(fm, shelf, card); utils.closeWidgetsAbove(fm); eq(open(), "files")
windows(fm, shelf, home, menu); utils.closeWidgetsAbove(home); eq(open(), "files shelf home")

-- Out of a book.
local shown = 0
local bookshelf = { onSetBookshelf = function(_, on) eq(on, true); shown = shown + 1 end }
local reader = { name = "reader", document = {}, bookshelf = bookshelf }
windows(shelf, reader, menu)
eq(library.showFromReader(reader, {}, { force_default = true }), true); eq(shown, 1); eq(open(), "shelf reader"); eq(reader.tearing_down, nil)
eq(library.showFromReader(reader, {}), true); eq(shown, 2); eq(went, nil)
library.showFromReader(reader, {}, { target_tab = "books" }); eq(went.target_tab, "books", "a page of ZenOS's was asked for")
windows(reader); eq(library.showFromReader(reader, {}), "zen", "the book was opened in ZenOS"); eq(shown, 2)

-- ZenOS's Home button.
local function press(ui)
    went, ticks = nil, {}
    library.openDefault(ui, {}, function() UIManager:close(menu) end)
    for _, tick in ipairs(ticks) do tick() end
end
fm.bookshelf = bookshelf
windows(fm, home, menu); press(fm); eq(shown, 3, "back to the shelf"); eq(went, nil); eq(open(), "files home")
windows(fm, shelf, menu); press(fm); eq(shown, 3); eq(went, "zen's home", "on the shelf it leads to ZenOS"); eq(open(), "files shelf")
settings.start_with = "last"; windows(fm, home, menu); press(fm); eq(shown, 3); eq(went, "zen's home", "who starts elsewhere")
eq(#warned, 0, warned[1])
print("all ZenOS tests passed")
