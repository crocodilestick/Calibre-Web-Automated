--[[--
Night mode on colour e-ink, which keeps far more of the last picture there than by day. While the
Night Shelf look is on, what changes much of the screen goes out as a flash: another page of a menu,
a window that comes or goes, each page of a book. KOReader sends most of it as a quiet refresh.

By day nothing changes. In memory only, like cwanightshelf.lua.
--]]

local ffi = require("ffi")
local logger = require("logger")

local Dark = {}

local STEP = 13 -- every so many pixels, across and down, one is looked at
local LARGE = 0.2 -- of the screen: smaller refreshes stay quiet
local CHANGED = 0.01 -- of a refresh: less is a clock on a page that stays
local APART = 0.2 -- of its height: a switch changes its own row only, another page changes rows all over
local ANOTHER = 40 -- of 255: a smaller difference is no other colour

local seen, width -- the pixels last sent to the panel

--- Note what a refresh sends to the panel: how large it is, how much of it is new, and how far
--- the first new line is from the last, as shares of one.
local function look(screen, x, y, w, h)
    local bb = screen.full_bb or screen.bb
    x, y, w, h = bb:getPhysicalRect(x, y, w, h)
    if not seen or width ~= bb.w then seen, width = {}, tonumber(bb.w) end
    local bytes, stride = ffi.cast("const uint8_t *", bb.data), tonumber(bb.stride)
    local size = math.floor(stride / tonumber(bb.pixel_stride))
    local green = size > 1 and 1 or 0
    local columns = math.ceil(width / STEP)
    local points, new, first, last = 0, 0, nil, nil
    for row = math.ceil(math.max(y, 0) / STEP), math.floor((math.min(y + h, tonumber(bb.h)) - 1) / STEP) do
        for column = math.ceil(math.max(x, 0) / STEP), math.floor((math.min(x + w, width) - 1) / STEP) do
            local at = row * columns + column + 1
            local now, before = bytes[row * STEP * stride + column * STEP * size + green], seen[at]
            points = points + 1
            if not before or math.abs(now - before) > ANOTHER then
                new, first, last = new + 1, first or row, row
            end
            seen[at] = now
        end
    end
    return w * h / (width * tonumber(bb.h)), points > 0 and new / points or 0,
        first and (last - first + 1) * STEP / h or 0
end

--- The windows from the top; notices don't count.
local function top_window(stack)
    for i = #stack, 1, -1 do
        if not stack[i].widget.toast then return stack[i].widget end
    end
end

--- KOReader's menu at the top of the screen, which is also ZenOS's bar and quick settings.
local function is_menu(window)
    local menu = window and window[1]
    return type(menu) == "table" and menu.tab_item_table ~= nil
end

--- Whether Bookshelf's page is what the screen shows, behind smaller windows at most. ``but``: a
--- window that is about to go.
local function shelf_shows(stack, but)
    for i = #stack, 1, -1 do
        local widget = stack[i].widget
        if widget.name == "bookshelf" then return true end
        if widget ~= but and widget.covers_fullscreen then return false end
    end
    return false
end

--- ``around(owner, name, make)`` puts make(original) in the place of a function. ``flashes()``: whether
--- the look is on and the user lets it flash. ``with_flash(colour, redraw, ...)`` runs what redraws
--- something with a flash of that part. ``is_waiting()``: a flash of the whole shelf is due anyway.
function Dark.install(around, flashes, with_flash, is_waiting)
    local UIManager, Screen = require("ui/uimanager"), require("device").screen
    local function on() return Screen.night_mode == true and flashes() end
    local function stack() return UIManager._window_stack or {} end

    -- A refresh never fails for our sake: without the comparison it stays as it was asked for.
    local blind
    local function compare(...)
        if blind then return 0, 0, 0 end
        local ok, share, new, apart = pcall(look, ...)
        if ok then return share, new, apart end
        blind = true
        logger.warn("CWA: the Night Shelf look can't see what changes in the dark", share)
        return 0, 0, 0
    end
    for _i, name in ipairs({ "refreshPartialImp", "refreshFlashUIImp" }) do
        around(Screen, name, function(original)
            return function(screen, x, y, w, h, dither)
                if on() then compare(screen, x, y, w, h) else seen = nil end
                return original(screen, x, y, w, h, dither)
            end
        end)
    end
    -- The panel's flash for colour is one made for white pages, and KOReader sends it on a dark page
    -- all the same. The flash made for dark pages goes first and clears the last picture. KOReader's
    -- menu has no colours to bring back: that flash is enough.
    around(Screen, "refreshFullImp", function(original)
        return function(screen, x, y, w, h, dither)
            if on() then
                compare(screen, x, y, w, h)
                if dither then original(screen, x, y, w, h, false) end
                if dither and is_menu(top_window(stack())) then return end
            else
                seen = nil
            end
            return original(screen, x, y, w, h, dither)
        end
    end)
    -- Not over the text of a book: selecting a passage refreshes the page again and again.
    around(Screen, "refreshUIImp", function(original)
        return function(screen, x, y, w, h, dither)
            if not on() then
                seen = nil
                return original(screen, x, y, w, h, dither)
            end
            local share, new, apart = compare(screen, x, y, w, h)
            local top = top_window(stack())
            if share >= LARGE and new >= CHANGED and apart >= APART and top and top.name ~= "ReaderUI" and not is_waiting() then
                return screen:refreshFullImp(x, y, w, h, dither or top.name == "bookshelf")
            end
            return original(screen, x, y, w, h, dither)
        end
    end)

    around(UIManager, "show", function(original)
        return function(manager, widget, ...)
            if widget and not widget.invisible and not widget.toast and on() then
                return with_flash(false, original, manager, widget, ...)
            end
            return original(manager, widget, ...)
        end
    end)
    around(UIManager, "close", function(original)
        return function(manager, widget, ...)
            if widget and not widget.invisible and widget.name ~= "bookshelf" and on() and not is_waiting() then
                return with_flash(shelf_shows(stack(), widget), original, manager, widget, ...)
            end
            return original(manager, widget, ...)
        end
    end)

    -- In a book, until the user sets a rate for the night under KOReader's "Full refresh rate".
    local function each_page()
        return flashes() and G_reader_settings:readSetting("night_full_refresh_count") == nil
    end
    around(UIManager, "getRefreshRate", function(original)
        return function(...)
            local day, night = original(...)
            return day, each_page() and 1 or night
        end
    end)
    around(UIManager, "ToggleNightMode", function(original)
        return function(manager, night, ...)
            original(manager, night, ...)
            if night and each_page() then manager.FULL_REFRESH_COUNT = 1 end
        end
    end)
    if Screen.night_mode == true and each_page() then UIManager.FULL_REFRESH_COUNT = 1 end
end

return Dark
