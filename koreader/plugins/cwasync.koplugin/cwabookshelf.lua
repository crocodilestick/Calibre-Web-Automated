--[[--
The CWA library as a shelf in Bookshelf (github.com/AndyHazz/bookshelf.koplugin), when that is
installed. Bookshelf skips hidden folders, and on a Kobo ours is one, so it is told about the
books through its interface for other plugins (its SOURCE_API.md).

The books are real files, placeholders or downloads: Bookshelf reads their progress and covers
itself, and opening one goes through KOReader like any other, so a placeholder downloads.
--]]

local Device = require("device")
local UIManager = require("ui/uimanager")
local lfs = require("libs/libkoreader-lfs")
local logger = require("logger")
local _ = require("gettext")

local ID = "cwa" -- saved with the user's shelves: never change it

local Bookshelf = {}

local function lines_of(text)
    local out = {}
    for line in (text or ""):gmatch("[^\n]+") do table.insert(out, line) end
    return out
end

local function describe(path, info)
    local authors, tags = lines_of(info.authors), lines_of(info.tags)
    local series_num = info.series and info.series_index
    return {
        filepath = path,
        title = info.title or path:match("([^/]+)$"),
        author = authors[1],
        authors = authors,
        series_name = info.series,
        series_num = series_num and string.format("%.14g", series_num) or nil,
        genres = #tags > 0 and tags or nil,
        format = (path:match("%.(%w+)$") or ""):upper(),
    }
end

local function record(path, info)
    local out = describe(path, info)
    out.added_time = lfs.attributes(path, "modification")
    return out
end

--- Whether Bookshelf finds the folder by itself: visible and below its home folder.
local function is_walked(folder)
    local home = G_reader_settings:readSetting("home_dir") or Device.home_dir
    return home ~= nil and (folder .. "/"):sub(1, #home + 1) == home .. "/" and not folder:sub(#home + 1):find("/.", 1, true)
end

local function our_books()
    if not Bookshelf.listed then Bookshelf.listed = Bookshelf.sync:listed() end
    return Bookshelf.listed
end

--- What CWA says about one of our books; nil for others.
function Bookshelf.info(path)
    if not Bookshelf.infos then
        if not Bookshelf.sync then return nil end
        Bookshelf.infos = {}
        for _i, book in ipairs(our_books()) do Bookshelf.infos[book.file] = book.info end
    end
    return Bookshelf.infos[path]
end

--- A Kindle's home folder is its whole drive, so Bookshelf finds manuals, logs and dictionaries
--- too. KOReader can even hang on a dictionary's cover. These, below the drive, are no books:
local NOT_BOOKS = { "^documents/dictionaries/", "^documents/My Clippings%.txt$", "_crash_[^/]*%.txt$", "^extensions/",
                    "^fonts/", "^system/", "^koreader/help/", "%.html?$", "%.xhtml$", "%.md$" }

function Bookshelf.withoutStrays(files)
    local drive = Device.home_dir and Device.home_dir:gsub("/+$", "") .. "/"
    if not drive or not Device:isKindle() then return files end
    local programs = {} -- a folder with a readme, never where the Kindle keeps books
    local function below(path) return path:sub(1, #drive) == drive and path:sub(#drive + 1) or nil end
    for _i, file in ipairs(files) do
        local folder = (below(file.fp) or ""):match("^(.+/)[Rr][Ee][Aa][Dd][Mm][Ee]%.%w+$")
        if folder and not folder:find("^documents/") and folder ~= "koreader/" then programs[folder] = true end
    end
    local function is_book(path)
        for _i, pattern in ipairs(NOT_BOOKS) do
            if path:lower():find(pattern:lower()) then return false end
        end
        if path:lower():find("%.txt$") and not path:find("^documents/") then return false end
        for folder in pairs(programs) do
            if path:sub(1, #folder) == folder then return false end
        end
        return true
    end
    local out = {}
    for _i, file in ipairs(files) do
        local path = below(file.fp)
        if not path or is_book(path) then table.insert(out, file) end
    end
    return out
end

local DETAILS = { "title", "author", "authors", "series_name", "series_num", "genres" }

--- Put our books on all of Bookshelf's own shelves: Home, series, authors, genres, the search.
--- Those are built from the folders it walks, never from a source, so its list of files gets
--- ours too, with the server's details. Its functions for that are locals: they are reached
--- through one that uses them. When a version of Bookshelf has them no longer, this fails before
--- it changes anything, and the books have a shelf of their own instead.
function Bookshelf.join(Repo)
    if type(Repo.getSeriesGroups) ~= "function" then error("no getSeriesGroups", 0) end
    local at, own = {}, {}
    for i = 1, 255 do
        local name, value = debug.getupvalue(Repo.getSeriesGroups, i)
        if not name then break end
        at[name], own[name] = i, value
    end
    local walk, details = own.cachedWalk, own._lightMetaForFp
    if type(walk) ~= "function" or type(details) ~= "function" then error("no list of files", 0) end
    local HomeDir = require("lib/bookshelf_home_dir")

    local ours, rows -- our books, and what the walk would have found for them
    debug.setupvalue(Repo.getSeriesGroups, at.cachedWalk, function(root, ...)
        local found = Bookshelf.withoutStrays(walk(root, ...) or {})
        if not Bookshelf.hidden or root ~= (HomeDir.get() or "/") then return found end
        if ours ~= our_books() then
            ours, rows = our_books(), {}
            for i, book in ipairs(ours) do
                local facts = lfs.attributes(book.file) or {}
                rows[i] = { fp = book.file, mtime = facts.modification, size = facts.size }
            end
        end
        local all = {}
        for _i, file in ipairs(found) do table.insert(all, file) end
        for _i, file in ipairs(rows) do table.insert(all, file) end
        return all
    end)
    debug.setupvalue(Repo.getSeriesGroups, at._lightMetaForFp, function(cache, path, ...)
        local known, info = details(cache, path, ...), Bookshelf.info(path)
        if not info then return known end
        local book = describe(path, info)
        if not known then return book end
        for _i, name in ipairs(DETAILS) do
            if book[name] ~= nil then known[name] = book[name] end
        end
        return known
    end)
end

--- Bookshelf keeps its lists until a folder changes, and it doesn't look at ours. Its titles come
--- from a copy of KOReader's, renewed two seconds after a new list was drawn: a book read in since
--- the start would show its file name. It keeps drawn spines and a page's plan too, by file only.
local function regroup()
    pcall(function()
        local Repo = require("lib/bookshelf_book_repository")
        if Repo.reloadLightMeta then Repo.reloadLightMeta() end
        Repo.invalidateWalkCache()
    end)
    pcall(function() require("lib/bookshelf_spine_shelf").dropPlanCache() end)
end

--- The shelf on the screen, or the one Bookshelf keeps behind a book.
local function shelf_widget()
    for _i, window in ipairs(UIManager._window_stack or {}) do
        if type(window.widget) == "table" and window.widget._redrawForSource then return window.widget end
    end
    return Bookshelf.instance._widget
end

--- Bookshelf redraws for news from a source only while that source's own shelf is open. Our
--- books are on Home and the others too, which would stay as they were, empty after pairing.
local function redraw()
    if Bookshelf.redrawing or not Bookshelf.joined then return end
    Bookshelf.redrawing = true
    UIManager:nextTick(function()
        Bookshelf.redrawing = false
        local ok, err = pcall(function()
            local widget = shelf_widget()
            if not widget or widget._closed then return end
            local open = widget:_currentRegisteredSource()
            if not open or open.kind ~= ID then widget:_redrawForSource() end
        end)
        if not ok then logger.warn("CWA library: Bookshelf shows the changes a little later", err) end
    end)
end

--- Behind a book that was just downloaded, Bookshelf still has the page with the placeholder's cover.
--- Back from a book it renews the text beside the large cover, never the cover. So the real one is
--- read during the reading, in a process of its own, and the page is drawn again before it shows.
function Bookshelf.readCover(path)
    if not Bookshelf.instance then return end
    local ok, err = pcall(function()
        local covers = require("bookinfomanager")
        if covers:isExtractingInBackground() then return end
        local Screen = require("device").screen
        covers:extractInBackground({ { filepath = path, cover_specs = {
            max_cover_w = math.floor(Screen:getWidth() / 2), max_cover_h = math.floor(Screen:getHeight() / 2) } } })
    end)
    if not ok then logger.warn("CWA library: could not read the cover of", path, err) end
end

function Bookshelf.downloaded(path)
    Bookshelf.fresh = path
    -- KOReader forgot the placeholder with a statement it leaves open, and until that is collected its
    -- database takes back what the process reading the cover writes.
    collectgarbage()
    collectgarbage()
end

--- The way back to the shelf. ``path``: the book that closes, if known.
function Bookshelf.beforeShelf(path)
    local fresh = Bookshelf.fresh
    if not fresh or path and path ~= fresh or not Bookshelf.instance then return end
    Bookshelf.fresh = nil
    Bookshelf.forgetCover(fresh)
    local ok, err = pcall(function()
        local widget = shelf_widget()
        if not widget or widget._closed then return end
        widget._hero_current_memo = nil
        widget:_rebuild()
        widget._tree_fresh = nil -- the place in the book is still to come
    end)
    if not ok then logger.warn("CWA library: Bookshelf shows the cover a little later", err) end
end

--- Bookshelf can put its page over a book that stays open, and then no book closes.
local function hook_raise(bookshelf)
    local Plugin = getmetatable(bookshelf)
    if not Plugin or Plugin.cwa_raise or type(Plugin._raiseInPlace) ~= "function" then return end
    Plugin.cwa_raise = true
    local raise = Plugin._raiseInPlace
    function Plugin._raiseInPlace(...)
        Bookshelf.beforeShelf()
        return raise(...)
    end
end

--- Tell Bookshelf about our books. Called with every new view; registering again is fine.
--- `drawn`: its shelf may be on the screen already, without them.
function Bookshelf.attach(sync, drawn)
    local bookshelf = sync.plugin.ui.bookshelf
    if not bookshelf or type(bookshelf.registerSource) ~= "function" or (bookshelf.SOURCE_API or 0) < 1 then return end
    Bookshelf.sync, Bookshelf.hidden = sync, not is_walked(sync:folder())
    if Bookshelf.joined == nil then
        local err
        Bookshelf.joined, err = pcall(function() Bookshelf.join(require("lib/bookshelf_book_repository")) end)
        if not Bookshelf.joined then logger.warn("CWA library: the books only get a shelf of their own in Bookshelf", err) end
    end
    local ok, registered, why = pcall(bookshelf.registerSource, bookshelf, ID, {
        api = 1,
        library = Bookshelf.hidden and not Bookshelf.joined, -- in its search and counts, unless they are already
        label = function() return _("CWA library") end,
        shelf_name = function() return "CWA" end,
        available = function() return next(sync:books()) ~= nil end,
        list = function()
            -- Bookshelf writes on the records it gets, so it gets new ones each time.
            local out = {}
            for i, book in ipairs(our_books()) do out[i] = record(book.file, book.info) end
            return out
        end,
        -- KOReader's kept cover. Bookshelf fetches missing ones for the books on screen.
        cover = function(book)
            local found, covers = pcall(require, "bookinfomanager")
            local info = found and covers:getBookInfo(book.filepath, true)
            if info and info.cover_bb then return info.cover_bb, info.cover_w, info.cover_h end
        end,
        owns = function(book)
            return type(book.filepath) == "string" and book.filepath:sub(1, #sync:folder() + 1) == sync:folder() .. "/"
        end,
        invalidate = function() Bookshelf.listed, Bookshelf.seeds, Bookshelf.infos = nil, nil, nil end,
    })
    if not ok or not registered then
        logger.warn("CWA library: Bookshelf did not take the shelf", ok and why or registered)
        return
    end
    local first = Bookshelf.instance == nil
    Bookshelf.instance = bookshelf
    hook_raise(bookshelf)
    if first and drawn then Bookshelf.changed() end
end

--- The file behind a book was replaced. Bookshelf keeps covers of its own, on disk too, and
--- would show the placeholder's for good when another plugin opened the book.
function Bookshelf.forgetCover(path)
    if not Bookshelf.instance then return end
    local ok, err = pcall(function()
        require("lib/bookshelf_scaled_cover_cache"):drop(path)
        local Repo = require("lib/bookshelf_book_repository")
        Repo.forgetBook(path)
        -- With that go its notes that this book needs no cover, and the drawn spine.
        if Repo.invalidateProgressCache then Repo.invalidateProgressCache(path) end
    end)
    if not ok then logger.warn("CWA library: Bookshelf keeps the old cover of", path, err) end
end

--- What CWA's web app picks a book's colour by, so it has the same one here; nil for other books.
function Bookshelf.seed(path)
    if not Bookshelf.seeds then
        if not Bookshelf.sync then return nil end
        Bookshelf.seeds = {}
        for _i, book in ipairs(Bookshelf.sync:listed()) do
            Bookshelf.seeds[book.file] = string.format("%s:%s", book.id, book.info.title or "")
        end
    end
    return Bookshelf.seeds[path]
end

--- Whether the first books are still to come: the device is paired, or they are being fetched.
function Bookshelf.coming()
    local sync = Bookshelf.sync
    if not sync or next(sync:books()) ~= nil and not sync.busy then return false end
    local settings = sync.plugin.settings
    return sync.busy or (settings.first_sync and settings.paired and sync:isWanted()) or false
end

--- Books were added, removed or replaced.
function Bookshelf.changed()
    Bookshelf.listed, Bookshelf.seeds, Bookshelf.infos = nil, nil, nil
    if not Bookshelf.instance then return end
    regroup()
    pcall(Bookshelf.instance.sourceChanged, Bookshelf.instance, ID)
    redraw()
end

--- Dress a shelf like CWA's: two rows of coloured spines, the lamp, then the moon. What the
--- user chose for the shelf stays.
function Bookshelf.dress(tab)
    if tab.spine_colors == nil then tab.spine_colors = "random" end
    if tab.spine_rows == nil then tab.spine_rows = 2 end
    if tab.ornament_frequency == nil then tab.ornament_frequency = 2 end
end

--- Bookshelf deals the ornaments in an order of its own for each shelf.
function Bookshelf.dealOrnaments(id)
    local Deck = require("lib/bookshelf_ornament_deck")
    Deck.sync(require("lib/bookshelf_ornaments").listAll(), id)
    local front = 0
    for _i, piece in ipairs({ "Night Shelf/lamp.svg", "Night Shelf/moon.svg" }) do
        local slot = 0
        for _j, name in ipairs(Deck.names(id)) do
            if name:find("^Night Shelf/") then
                slot = slot + 1
                if slot == front + 1 then
                    if name ~= piece then Deck.swap(name, piece, id) end
                    break
                end
            end
        end
        front = front + 1
    end
end

function Bookshelf.tryOrnaments(id)
    local ok, err = pcall(Bookshelf.dealOrnaments, id)
    if not ok then logger.warn("CWA library: the ornaments stay in Bookshelf's order", err) end
end

--- What Bookshelf calls genres are CWA's tags. A name the user gave the shelf stays.
local function call_them_tags(Tabs, tabs)
    local usual
    for _i, tab in ipairs(Tabs.BUILTINS and Tabs.BUILTINS() or {}) do
        if tab.id == "genres" then usual = tab.label end
    end
    for _i, tab in ipairs(tabs) do
        if tab.id == "genres" and tab.label == usual then tab.label = _("Tags") end
    end
end

--- Bookshelf's Home as it comes shows the covers of some books among the spines.
local function plain_home(tab)
    local out = tab.spine_face_out
    if type(out) == "table" and out.favorites and out.reading and out.recent == 5 then tab.spine_face_out = nil end
end

--- Dress the shelf that has the user's CWA books: Bookshelf's Home, which has every book on the
--- device. Without one, or when our books can't be on it, they get a shelf of their own, second
--- in the row. Returns the id of the shelf to open on, or nil when that is the user's choice.
function Bookshelf.addShelf(dressed)
    local Tabs = require("lib/bookshelf_tab_model")
    local tabs = Tabs.load()
    call_them_tags(Tabs, tabs)
    local home, own
    for _i, tab in ipairs(tabs) do
        local kind = tab.source and tab.source.kind
        if kind == ID then own = tab
        elseif kind == "library" and tab.enabled ~= false and Bookshelf.joined and not home then home = tab end
    end
    local shelf = home or own
    if shelf then
        local new = shelf.spine_colors == nil
        if dressed then
            if new then plain_home(shelf) end
            Bookshelf.dress(shelf)
        end
        Tabs.save(tabs)
        if not new then return end
        if dressed then Bookshelf.tryOrnaments(shelf.id) end
        return shelf.id
    end
    local tab = Tabs.newTab(tabs, "CWA")
    tab.pending = nil
    tab.source = { kind = ID }
    tab.view_mode = "spines"
    if dressed then Bookshelf.dress(tab) end
    table.insert(tabs, math.min(2, #tabs + 1), tab)
    Tabs.save(tabs)
    if dressed then Bookshelf.tryOrnaments(tab.id) end
    return tab.id
end

return Bookshelf
