--[[--
The CWA library inside ZenOS (github.com/xZenLabs/zen-os), when that is installed.

As one of ZenOS's "book sources" (its common/book_sources.lua) we give it our books' authors and
series, how to open a placeholder, so it isn't marked as being read before it has downloaded, and
what was read last on other devices, for its Home page. Its Library tab and file search only look
in the home folder. Ours is outside it, so it takes the home folder's place while that has no books.
--]]

local logger = require("logger")

local Zen = {}

local function module(name)
    local ok, found = pcall(require, name)
    return ok and type(found) == "table" and found or nil
end

--- Bookshelf's page among the open windows, and whether it is the one on top.
local function shelf_window(stack)
    for i = #stack, 1, -1 do
        local widget = stack[i].widget
        if type(widget) == "table" and widget._redrawForSource then return widget, i == #stack end
    end
end

--- Someone who starts with Bookshelf comes back to it. ZenOS closes everything above the file
--- browser when a book opens: Bookshelf's page, which has to wait below the book, and the card that
--- says what opens. Its Home button then leads to its own pages.
function Zen.keepBookshelf()
    if Zen.kept then return end
    local utils, library = module("common/utils"), module("common/library_navigation")
    if not utils or not library or type(utils.closeWidgetsAbove) ~= "function"
        or type(library.showFromReader) ~= "function" or type(library.openDefault) ~= "function" then return end
    Zen.kept = true
    local FileManager, UIManager = require("apps/filemanager/filemanager"), require("ui/uimanager")

    local close_above = utils.closeWidgetsAbove
    function utils.closeWidgetsAbove(anchor, ...)
        local stack = UIManager._window_stack
        -- Only on the way into a book: KOReader ends when no window is left.
        if not stack or not anchor or anchor ~= FileManager.instance or not anchor.tearing_down then
            return close_above(anchor, ...)
        end
        local close = {}
        for i = #stack, 1, -1 do
            local widget = stack[i].widget
            if widget == anchor then break end
            local opened_here = widget._redrawForSource and widget._opened_book
            local card = type(widget.what) == "table" and widget.what.brief
            if not opened_here and not card then table.insert(close, widget) end
        end
        for _i, widget in ipairs(close) do UIManager:close(widget) end
    end

    -- Out of a book, without a page of ZenOS's asked for: to where it was opened.
    local from_reader = library.showFromReader
    function library.showFromReader(ui, zen, opts, ...)
        local to = opts or {}
        local elsewhere = to.open_home or to.target_tab or to.target_folder or to.target_tag or to.after_close
        if not elsewhere and ui and ui.document and ui.bookshelf and ui.bookshelf.onSetBookshelf
            and shelf_window(UIManager._window_stack or {}) then
            local before = ui.tearing_down
            ui.tearing_down = true -- as ZenOS does it: its windows close without drawing the book again
            pcall(close_above, ui.dialog or ui)
            ui.tearing_down = before
            ui.bookshelf:onSetBookshelf(true)
            return true
        end
        return from_reader(ui, zen, opts, ...)
    end

    -- ZenOS's Home button outside a book. On Bookshelf itself it stays the way to ZenOS's pages.
    local open_default = library.openDefault
    function library.openDefault(ui, zen, close_menu, ...)
        local bookshelf = ui and not ui.document and ui.bookshelf
        if not bookshelf or not bookshelf.onSetBookshelf or G_reader_settings:readSetting("start_with") ~= "bookshelf" then
            return open_default(ui, zen, close_menu, ...)
        end
        local rest = { n = select("#", ...), ... }
        UIManager:nextTick(function()
            close_menu()
            local _widget, on_top = shelf_window(UIManager._window_stack or {})
            if on_top then return open_default(ui, zen, function() end, unpack(rest, 1, rest.n)) end
            bookshelf:onSetBookshelf(true)
        end)
    end
end

--- Bookshelf and Bookends take the menu off the screen while one of their pickers is open, then show
--- the same one again. ZenOS shows their menu on its own settings page, which counts as closed from
--- then on: it would stay on the screen, out of date, and its X would do nothing.
function Zen.reviveSettings()
    if Zen.revives then return end
    Zen.revives = true
    local UIManager = require("ui/uimanager")
    local show = UIManager.show
    function UIManager.show(manager, page, ...)
        if type(page) == "table" and page.name == "zen_settings" and page._closed == true then
            page._closed, page._resume_recorded, page._deferred_settings_applies_flushed = false, nil, nil
            rawset(_G, "__ZEN_UI_SETTINGS_PAGE", page)
            -- ZenOS closes its settings when it goes to another page, and knows this one no longer.
            local settings = package.loaded["modules/settings/zen_settings_page"]
            if type(settings) == "table" and type(settings.closeActive) == "function" and not Zen.close_active then
                Zen.close_active = settings.closeActive
                function settings.closeActive(...)
                    local result = Zen.close_active(...)
                    if Zen.revived and not Zen.revived._closed then Zen.revived:closeMenu() end
                    Zen.revived = nil
                    return result
                end
            end
            Zen.revived = page
        end
        return show(manager, page, ...)
    end
end

--- Whether there is a book in this folder or below it.
local function has_books(dir, depth)
    local lfs, registry = require("libs/libkoreader-lfs"), require("document/documentregistry")
    local ok, iter, handle = pcall(lfs.dir, dir)
    if not ok then return false end
    local below = {}
    for name in iter, handle do
        if name:sub(1, 1) ~= "." and not name:match("%.sdr$") then
            local path = dir .. "/" .. name
            local mode = lfs.attributes(path, "mode")
            if mode == "file" and registry:hasProvider(path) then return true end
            if mode == "directory" then table.insert(below, path) end
        end
    end
    if depth > 0 then
        for _i, path in ipairs(below) do
            if has_books(path, depth - 1) then return true end
        end
    end
    return false
end

--- ZenOS's Library tab says "No books found" as long as the home folder is empty, though our books
--- are there. Until it has a book of its own, ZenOS gets our folder as the home folder. KOReader's
--- setting stays as it is.
function Zen.fillLibrary(sync)
    local paths = module("common/paths")
    if not paths or type(paths.getHomeDir) ~= "function" then return end
    if not Zen.home then
        Zen.home = paths.getHomeDir
        function paths.getHomeDir(...)
            local home = Zen.home(...)
            if Zen.stand_in and Zen.stand_in.home == home then return Zen.stand_in.folder or home end
            -- Without ZenOS's settings, as in a view that is still starting, there is no answer yet.
            local ui, folder = Zen.sync.plugin.ui, Zen.sync:folder()
            if Zen.shows(ui, folder) == nil then return home end
            local ok, ours = pcall(function()
                return Zen.shows(ui, folder) and has_books(folder, 0) and not has_books(home, 5)
            end)
            Zen.stand_in = { home = home, folder = ok and ours and folder or nil }
            return Zen.stand_in.folder or home
        end
    end
    Zen.sync, Zen.stand_in = sync, nil
    -- The file browser may be on the empty folder already. Not below Bookshelf's page, which would
    -- follow it into our folder; the Library tab goes to the right one by itself.
    if shelf_window(require("ui/uimanager")._window_stack or {}) then return end
    local chooser = not sync.plugin.ui.document and sync.plugin.ui.file_chooser
    if chooser and chooser.path and chooser.path == Zen.home() and paths.getHomeDir() ~= chooser.path then
        chooser:changeToPath(paths.getHomeDir())
    end
end

function Zen.tryFillLibrary(sync)
    local ok, err = pcall(Zen.fillLibrary, sync)
    if not ok then logger.warn("CWA library: ZenOS's Library tab stays on the home folder", err) end
end

--- Tell ZenOS about our books. Called with every new view; the first time that ZenOS is there counts.
function Zen.attach(sync)
    local kept, err = pcall(Zen.keepBookshelf)
    if not kept then logger.warn("CWA library: ZenOS leads away from Bookshelf", err) end
    if Zen.sources then return Zen.tryFillLibrary(sync) end
    local sources = module("common/book_sources")
    if not sources or type(sources.register) ~= "function" then return end
    local ok, registered = pcall(sources.register, "cwa", {
        books = function()
            if not Zen.listed then
                Zen.listed = Zen.shows(sync.plugin.ui, sync:folder()) ~= false and sync:listed() or {}
            end
            return Zen.listed
        end,
        invalidate = function() Zen.listed = nil end,
        owns = function(path) return sync:isPlaceholderPath(path) end,
        open = function(path)
            local name = sync:placeholderName(path)
            if not name then return false end
            sync:open(path, name)
            return true
        end,
        history = function() return sync:readElsewhere() end,
    })
    Zen.reviveSettings()
    if ok and registered then
        Zen.sources = sources
        Zen.tryFillLibrary(sync)
    else
        logger.warn("CWA library: ZenOS did not take the book source", registered)
    end
end

--- "changed" with the files whose cover or book changed, or "statusChanged".
function Zen.tell(what, paths)
    if what == "changed" then Zen.listed, Zen.stand_in = nil, nil end
    if Zen.sources and type(Zen.sources[what]) == "function" then pcall(Zen.sources[what], paths) end
end

local function plugin(ui)
    local zen = ui and (ui.zenos or ui.zen_ui)
    return Zen.sources and type(zen) == "table" and type(zen.config) == "table"
        and type(zen.saveConfig) == "function" and zen or nil
end

--- Whether ZenOS lists this folder's books among its own. nil when there is nothing to choose:
-- without ZenOS, or when the folder is below its home folder, where all but hidden folders count.
function Zen.shows(ui, folder)
    local zen, paths = plugin(ui), module("common/paths")
    if not zen or not paths or type(paths.getHomeDir) ~= "function" then return nil end
    local home = (Zen.home or paths.getHomeDir)()
    if home and (folder .. "/"):sub(1, #home + 1) == home .. "/" and not folder:sub(#home + 1):find("/.", 1, true) then return nil end
    for _i, dir in ipairs(zen.config.additional_home_dirs or {}) do
        if dir == folder then return true end
    end
    return false
end

--- Show a folder in the file browser below ZenOS's tabs. False without ZenOS.
function Zen.openFolder(folder)
    local open = Zen.sources and rawget(_G, "__ZEN_UI_NAVBAR_OPEN_FOLDER")
    if type(open) ~= "function" then return false end
    local ok, opened = pcall(open, folder)
    return ok and opened == true
end

--- Add the folder to ZenOS's additional home folders, or take it out.
function Zen.show(ui, folder, on)
    local zen = plugin(ui)
    if not zen then return end
    local dirs = {}
    for _i, dir in ipairs(zen.config.additional_home_dirs or {}) do
        if dir ~= folder then table.insert(dirs, dir) end
    end
    if on then table.insert(dirs, folder) end
    zen.config.additional_home_dirs = dirs
    zen:saveConfig()
    Zen.tell("changed")
end

return Zen
