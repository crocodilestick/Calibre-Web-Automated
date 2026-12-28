-- The first start after a download with more in it, and the CWA shelf in Bookshelf.
-- luajit koreader/tests/cwalook_spec.lua koreader/plugins/cwasync.koplugin
local plugin_dir = arg[1] or "koreader/plugins/cwasync.koplugin"
package.path = plugin_dir .. "/?.lua;" .. package.path

local function eq(got, want, what)
    if got ~= want then error((what or "") .. ": got " .. tostring(got) .. ", want " .. tostring(want), 2) end
end
local function mod(name, value) package.preload[name] = function() return value end end

-- A device: files are paths in a table, a folder is true.
local files, full = {}, false
os.rename = function(a, b) files[b], files[a] = files[a], nil; return true end -- luacheck: ignore
os.remove = function(a) files[a] = nil end -- luacheck: ignore
local function children(dir)
    local names = {}
    for path in pairs(files) do
        local name = path:match("^(.*)/[^/]+$") == dir and path:match("([^/]+)$")
        if name then table.insert(names, name) end
    end
    local i = 0
    return function() i = i + 1; return names[i] end
end
mod("libs/libkoreader-lfs", {
    attributes = function(path, what)
        path = path:gsub("[^/]+/%.%./", "")
        if files[path] == nil then return nil end
        if what == "mode" then return files[path] == true and "directory" or "file" end
        return type(files[path]) == "string" and #files[path] or 0
    end,
    dir = children,
})
mod("ffi/util", {
    template = function(s, a) return (s:gsub("%%1", tostring(a))) end,
    copyFile = function(from, to) files[to] = full and files[from]:sub(1, 1) or files[from] end,
})
mod("util", { readFromFile = function(path) return files[path] end, makePath = function(path) files[path] = true; return true end })
mod("datastorage", { getDataDir = function() return "/ko" end, getSettingsDir = function() return "/ko/settings" end })
mod("logger", { warn = function(...) error(table.concat({ ... }, " ")) end, err = function() end })
mod("gettext", setmetatable({}, { __call = function(_, s) return s end }))
local setup
mod("json", { decode = function() return setup end })
io.open = function(path) -- luacheck: ignore
    return path:find("setup.json", 1, true) and setup and { read = function() return "" end, close = function() end } or nil
end

local shown, task, restarts = nil, nil, 0
mod("cwasetup", { stop_cover_readers = function() end })
mod("ui/widget/confirmbox", { new = function(_, o) return o end })
local fonts_from
mod("cwadress", { fontsFrom = function(folder) fonts_from = folder end, ask = function(o) o.text = o.title .. "\n\n" .. o.text; require("ui/uimanager"):show(o) end })
mod("ui/widget/infomessage", { new = function(_, o) return o end })
mod("ui/uimanager", { show = function(_, w) shown = w end, scheduleIn = function(_, _, f) task = f end, nextTick = function(_, f) f() end, unschedule = function() task = nil end,
    broadcastEvent = function(_, event) eq(event, "Restart"); restarts = restarts + 1 end })
mod("ui/event", { new = function(_, name) return name end })
local restartable, kindle, colour_screen = true, false, true
mod("device", { screen = { isColorEnabled = function() return colour_screen end }, canRestart = function() return restartable end, home_dir = "/home", isKindle = function() return kindle end })
local stored = {}
mod("luasettings", { open = function(_, path)
    local data = stored[path] or {}
    return { data = data, saveSetting = function(_, k, v) data[k] = v end, readSetting = function(_, k) return data[k] end,
        isTrue = function(_, k) return data[k] == true end, flush = function() stored[path], files[path] = data, "saved" end }
end })
local reader = {}
G_reader_settings = { saveSetting = function(_, k, v) reader[k] = v end, readSetting = function(_, k) return reader[k] end,
    isTrue = function(_, k) return reader[k] == true end }

-- Bookshelf, as far as we use it.
local shelf_settings, tabs, source = {}, { { id = "all", source = { kind = "library" } }, { id = "recent", source = { kind = "recent" } } }, nil
shelf_settings.bookshelf_ui_font = "RobotoCondensed-Regular.ttf"
local regions = { title = { font_size = 32 }, author = { font_size = 99 } }
mod("lib/bookshelf_hero_regions", { FRESH_INSTALL = { title = { font_size = 32 }, author = { font_size = 26 }, tags = { disabled = false, max_rows = 1 } },
    snapshot = function(name) return regions[name] end, write = function(name, look) regions[name] = look end })
local deck = { "plant.svg", "Night Shelf/moon.svg", "Night Shelf/books.svg", "Night Shelf/lamp.svg" }
mod("lib/bookshelf_ornaments", { listAll = function() return {} end })
mod("lib/bookshelf_ornament_deck", { sync = function() end, names = function() return { unpack(deck) } end,
    swap = function(a, b)
        for i, name in ipairs(deck) do deck[i] = name == a and b or name == b and a or name end
    end })
mod("lib/bookshelf_settings_store", { read = function(k) return shelf_settings[k] end, save = function(k, v) shelf_settings[k] = v end, flush = function() end })
mod("lib/bookshelf_tab_model", { BUILTINS = function() return { { id = "genres", label = "Genres" } } end, load = function() return tabs end, save = function(t) tabs = t end,
    newTab = function(_, label) return { id = "custom_1", label = label, pending = true, source = { kind = "none" }, enabled = true } end })
local bookshelf = { SOURCE_API = 1, told = 0, registerSource = function(_, id, spec) eq(id, "cwa"); source = spec; return true end,
    sourceChanged = function(self) self.told = self.told + 1 end }

local installs, wifi = 0, false
mod("cwanightshelf", { install = function() installs = installs + 1 end })
local Look = require("cwalook")
local settling
local function start(settings, ui)
    shown, task = nil, nil
    local plugin = { path = "/ko/plugins/cwasync.koplugin", settings = settings, ui = ui, saved = 0, asked = 0 }
    function plugin:save() self.saved = self.saved + 1 end
    function plugin:pairWith(address) self.asked = self.asked + 1; self.address = address end
    function plugin:changesWifi() return wifi end
    Look:attach(plugin)
    if task then task() end
    if ui.zenos and task and not settling then task() end -- it looks twice
    return plugin
end

-- Copied from the source code, with no setup.json: nothing happens.
start({}, {}); eq(shown, nil); eq(task, nil); eq(Look:canApply(), false)

-- The plugin alone: the address is filled in and pairing is offered, once.
setup = { server = "http://cwa.lan/", parts = {} }
local plugin = start({}, {})
eq(plugin.settings.server, "http://cwa.lan/")
assert(shown.text:find("Pair with CWA?\n\nhttp://cwa.lan/", 1, true))
shown.ok_callback(); eq(plugin.asked, 1); eq(plugin.address, "http://cwa.lan/"); eq(shown.text:find("switch Wi-Fi on", 1, true), nil)
wifi = true; start({ look = {} }, {}); assert(shown.text:find("switch Wi-Fi on", 1, true)); wifi = false
start(plugin.settings, {}); eq(shown, nil, "offered once")
eq(start({ server = "http://other/" }, {}).settings.server, "http://other/", "an address in use stays")
start({ paired = "x", server = "http://other/" }, {}); eq(shown, nil, "already paired")
start({}, { document = {} }); eq(task, nil, "never over an open book")
-- CWA was opened on the computer it runs on: no address to fill in, JSON null included.
setup = { server = function() end, parts = {} }
eq(start({}, {}).settings.server, nil); eq(shown, nil)

-- Everything chosen.
setup = { server = "http://cwa.lan/", parts = { "zenos", "bookshelf", "look" } }
local E = "/ko/plugins/cwasync.koplugin/extras"
for _, path in ipairs({ E, E .. "/settings", E .. "/settings/bookends_presets", E .. "/fonts" }) do files[path] = true end
files[E .. "/settings/bookends_presets/night_shelf.lua"] = "ours"
files[E .. "/fonts/Serif.ttf"] = "font"
files["/ko/plugins/bookends.koplugin/main.lua"] = "code"
files["/ko/fonts"] = true
local zen = { saved = 0, config = { _meta = { quickstart_completed = false, reader_defaults_apply_on_next_open = true }, features = { other = true } } }
function zen:saveConfig() self.saved = self.saved + 1 end
local ui = { bookshelf = bookshelf, zenos = zen }
plugin = start({}, ui); eq(shown, nil, "ZenOS's guide goes first"); assert(task)
zen.config._meta.quickstart_completed = true
task(); assert(shown.text:find("CWA - Setup Wizard", 1, true)); eq(next(stored), nil, "nothing before the yes")
eq(files["/ko/fonts/Serif.ttf"], nil); eq(fonts_from, E .. "/fonts/", "the first questions wear the look")
shown.cancel_callback()
assert(plugin.settings.look.bookends_look); assert(shown.text:find("^Pair with CWA"), "pairing follows a no")
eq(restarts, 0)

plugin = start({}, ui); shown.ok_callback()
eq(restarts, 1)
eq(files["/ko/settings/bookends_presets/night_shelf.lua"], "ours"); eq(files["/ko/fonts/Serif.ttf"], "font")
eq(shelf_settings.library_theme, "Night Shelf"); eq(reader.start_with, "bookshelf")
eq(shelf_settings.active_chip, "custom_1"); eq(reader.copt_t_page_margin, 52); eq(reader.copt_b_page_margin, 52)
eq(tabs[2].source.kind, "cwa"); eq(tabs[2].pending, nil); eq(#tabs, 3)
eq(shelf_settings.bookshelf_ui_font, "SpaceGrotesk-Regular.ttf"); eq(shelf_settings.chip_uppercase_labels, false)
eq(regions.title.font_face, "InstrumentSerif-Regular.ttf"); eq(regions.author.font_size, 99, "the user's line stays")
eq(regions.tags.disabled, true, "more room for the description"); eq(regions.tags.max_rows, 1)
eq(tabs[2].spine_colors, "random"); eq(table.concat(deck, " "), "plant.svg Night Shelf/lamp.svg Night Shelf/moon.svg Night Shelf/books.svg")
local bookends = stored["/ko/settings/bookends.lua"]
eq(bookends.active_preset_filename, "night_shelf.lua"); eq(bookends.stock_bar_disabled, true); eq(bookends.enabled, true)
eq(zen.config.features.reader_top_status_bar, false); eq(zen.config.features.other, true)
eq(zen.config._meta.reader_defaults_apply_on_next_open, false, "ZenOS would narrow the margins again")
eq(zen.config.reader_footer.status_bar_enabled, false); eq(zen.config.accent_color, "#8A5F12"); eq(zen.saved, 1); eq(zen.config.kobo.vivid_colors, true)
start(plugin.settings, ui); assert(shown.text:find("^Pair with CWA"), "pairing follows the restart")

-- Again from the menu: one shelf, and what the user changed stays.
shelf_settings.active_chip, reader.copt_t_page_margin = "all", 90
shelf_settings.bookshelf_ui_font, tabs[2].spine_colors = "Mine.ttf", "one"
files["/ko/settings/bookends_presets/night_shelf.lua"] = "theirs"
Look:menu().callback(); shown.ok_callback()
eq(files["/ko/settings/bookends_presets/night_shelf.lua"], "theirs"); eq(#tabs, 3)
eq(shelf_settings.bookshelf_ui_font, "Mine.ttf"); eq(tabs[2].spine_colors, "one")
eq(shelf_settings.active_chip, "all"); eq(reader.copt_t_page_margin, 90)

-- A black and white screen gets its own files on top; the colour page, as we made it, goes too.
do
    local page, G = "/ko/settings/bookends_presets/night_shelf.lua", E .. "/greyscale"
    colour_screen = false
    for _, path in ipairs({ G, G .. "/settings", G .. "/settings/bookends_presets", E .. "/settings/bookends_backgrounds" }) do files[path] = true end
    files[G .. "/settings/bookends_presets/night_shelf.lua"], files[E .. "/settings/bookends_backgrounds/Paper.png"] = "grey", "paper"
    Look:menu().callback(); shown.ok_callback(); eq(files[page], "theirs")
    files[page] = "ours"; Look:menu().callback(); shown.ok_callback(); eq(files[page], "grey")
    eq(files["/ko/settings/bookends_backgrounds/Paper.png"], "paper"); eq(bookends.page_bg_image, nil); eq(zen.config.accent_color, "#000000")
    colour_screen, files[page] = true, "theirs"
    Look:menu().callback(); shown.ok_callback(); eq(zen.config.accent_color, "#8A5F12")
    for path in pairs(files) do if path:sub(1, #G) == G then files[path] = nil end end
end

assert(installs > 0)

-- A look that brings KOReader down is left out after two starts, until something is updated.
do
    local kept, had = setup, installs; setup = nil
    local shelf, settings = { version = "8.0" }, {}
    local function boot() Look.installed, Look.left_out, installs = nil, nil, 0; return start(settings, { bookshelf = shelf }) end
    boot(); eq(installs, 1); eq(settings.look_start, nil, "it stood long enough")
    local function crash() -- the start that never gets to its tasks
        Look.installed, Look.left_out, installs, shown, task = nil, nil, 0, nil, nil
        Look:attach({ path = "/x", settings = settings, ui = { bookshelf = shelf }, save = function() end })
    end
    crash(); eq(installs, 1); crash(); eq(installs, 1); eq(settings.look_start.tries, 2)
    local logger = require("logger"); local warn, warned = logger.warn, 0; logger.warn = function() warned = warned + 1 end
    crash(); eq(installs, 0); eq(warned, 1); task(); assert(shown.text:find("^KOReader stopped twice")); Look:stands(); eq(settings.look_start.tries, 2, "stays out")
    crash(); eq(installs, 0); eq(task, nil, "said once"); logger.warn = warn
    shelf.version = "8.0.1"; boot(); eq(installs, 1, "another version"); eq(settings.look_start, nil)
    crash(); Look:stands(); eq(settings.look_start, nil, "closed in the ordinary way")
    crash(); shelf.version = "8.1"; crash(); eq(settings.look_start.tries, 1, "counted per version")
    setup, installs, Look.installed, Look.left_out = kept, had, true, nil
end

-- With a book open, Bookends would write its own settings over ours.
Look:attach({ path = plugin.path, settings = plugin.settings, ui = { bookshelf = bookshelf, document = {} } })
eq(Look:canApply(), false)

-- ZenOS's guide was cut off: it never counts as done, so the wait ends.
zen.config._meta.quickstart_completed = false
plugin = start({}, ui); eq(shown, nil)
local polls = 0
while not shown do polls = polls + 1; assert(polls < 300, "waits for ever"); task() end
assert(polls > 200, "time to finish the guide")
start({ zenos_guide = true }, ui); polls = 0
while not shown do polls = polls + 1; assert(polls < 15, "not that long again"); task() end
zen.config._meta.quickstart_completed, zen.config._meta.quickstart_menu_tour_pending = true, true
start({}, ui); eq(shown, nil, "the tour goes first too")
zen.config._meta.quickstart_menu_tour_pending = false

-- So does the page about the year in books, however long someone reads it.
do
    local UIManager = require("ui/uimanager")
    UIManager._window_stack = { { widget = {} }, { widget = { onZsDismiss = function() end } } }
    start({}, ui); for _ = 1, 300 do task(); eq(shown, nil, "nothing over ZenOS's page") end
    UIManager._window_stack = { { widget = {} } }; task(); assert(shown.text:find("CWA - Setup Wizard", 1, true))
    -- The page opens right after our first look.
    UIManager._window_stack, settling = nil, true; start({}, ui); settling = nil; eq(shown, nil)
    UIManager._window_stack = { { widget = { onZsDismiss = function() end } } }; task(); eq(shown, nil, "nor under it")
    UIManager._window_stack = nil; task(); assert(shown)
end

-- Bookends copied over later is asked about then; one that is switched off is not there.
reader.plugins_disabled = { bookends = true }
plugin = start({}, ui); eq(shown.text:find("Bookends", 1, true), nil); zen.config.features = {}
shown.ok_callback(); eq(zen.config.features.reader_top_status_bar, nil, "or no bar would be left")
reader.plugins_disabled = nil
reader.start_with, shelf_settings.library_theme, zen.config.accent_color = "history", "Mine", "mine"
start(plugin.settings, ui); assert(shown.text:find("Bookends as the only", 1, true))
eq(shown.text:find("Bookshelf", 1, true), nil, "only what is new"); eq(shown.text:find("ZenOS", 1, true), nil)
shown.ok_callback(); eq(zen.config.features.reader_top_status_bar, false)
eq(reader.start_with, "history", "and the rest stays as it is"); eq(shelf_settings.library_theme, "Mine"); eq(zen.config.accent_color, "mine")
Look:menu().callback(); assert(shown.text:find("Bookshelf as the start", 1, true), "the menu asks about everything")

-- A layout from before Bookends had preset files: it saves that itself first, if it finds no preset.
local preset, store = "/ko/settings/bookends_presets/night_shelf.lua", "/ko/settings/bookends.lua"
files[preset], stored[store] = nil, { enabled = true, pos_tl = { lines = { "mine" } } }
plugin = start({}, ui); assert(shown.text:find("open a book once", 1, true)); shown.ok_callback()
eq(files[preset], nil); eq(stored[store].active_preset_filename, nil); eq(files["/ko/fonts/Serif.ttf"], "font")
stored[store].preset_manager_migration_done, stored[store].active_preset_filename = true, "my_setup.lua"
start(plugin.settings, ui); assert(shown.text:find("Night Shelf reading page", 1, true)); shown.ok_callback()
eq(files[preset], "ours"); eq(stored[store].active_preset_filename, "night_shelf.lua")

for _, old in ipairs({ { pos_br = { format = "%t" } }, {} }) do
    stored[store] = old
    reader.bookends_pos_tc = next(old) == nil and { lines = { "mine" } } or nil
    start({}, ui); assert(shown.text:find("open a book once", 1, true), "an even older layout")
end
reader.bookends_pos_tc = nil

-- A full card leaves no half file behind, and says so.
files[preset], full, restarts = nil, true, 0
start({}, ui); shown.ok_callback(); assert(shown.text:find("Not everything", 1, true)); eq(restarts, 0)
eq(files[preset], nil); eq(files[preset .. ".part"], nil); full = false
restartable = false
start({}, ui); shown.ok_callback(); assert(shown.text:find("^All set")); eq(restarts, 0); restartable = true

-- Only the look, on a device with ZenOS alone; and ZenOS alone needs nothing from us.
stored, zen.config.features, files["/ko/plugins/bookends.koplugin/main.lua"] = {}, {}, nil
setup = { parts = { "zenos", "look" } }
start({}, { zenos = zen }); eq(shown.text:find("Bookshelf", 1, true), nil); assert(shown.text:find("ZenOS in the same colour", 1, true))
stored = {}; shown.ok_callback(); eq(next(stored), nil); eq(zen.config.features.reader_top_status_bar, nil)
setup = { parts = { "zenos" } }
start({}, { zenos = zen }); eq(shown, nil); eq(Look:canApply(), false)

-- A Kindle's own library gets a book that opens KOReader, once: it can be deleted.
local script, book = "/ko/plugins/cwasync.koplugin/kindle/Calibre-Web Automated.sh", "/mnt/us/documents/Calibre-Web Automated.sh"
files[script], files["/mnt/us/koreader/koreader.sh"], setup, kindle = "#!/bin/sh", "code", { parts = { "look" } }, true
plugin = start({}, {}); assert(shown.text:find("in the Kindle's library", 1, true)); eq(files[book], nil); shown.ok_callback(); eq(files[book], "#!/bin/sh")
files[book] = nil; start(plugin.settings, {}); eq(shown, nil, "asked once")
-- ZenOS adds one of its own, which goes, and ZenOS is told that it had been there.
do
    local theirs, saved = "/mnt/us/documents/ZenReader.sh", 0
    local with = { config = {}, saveConfig = function() saved = saved + 1 end }
    files[theirs] = "#!/bin/sh"; start({}, { zenos = with }); assert(shown.text:find("in place of ZenOS's", 1, true)); eq(files[theirs], "#!/bin/sh")
    shown.ok_callback(); eq(files[theirs], nil); eq(files[book], "#!/bin/sh"); eq(with.config._meta.kindle_launcher_added, true); assert(saved > 0)
    files[theirs] = "#!/bin/sh"; start({}, {}); eq(shown.text:find("ZenOS", 1, true), nil); shown.ok_callback(); eq(files[theirs], "#!/bin/sh", "without ZenOS it stays"); files[theirs] = nil
end
files["/mnt/us/koreader/koreader.sh"] = nil; start({}, {}); eq(shown, nil, "KOReader is somewhere else")
kindle = false

local kept_tabs
-- Bookshelf's genres are our tags, unless the user named the shelf.
kept_tabs = tabs
tabs = { { id = "genres", label = "Genres" } }; require("cwabookshelf").addShelf(false); eq(tabs[1].label, "Tags"); eq(#tabs, 2)
tabs[1].label = "Mine"; require("cwabookshelf").addShelf(false); eq(tabs[1].label, "Mine"); tabs = kept_tabs

-- Bookshelf's own shelves, built from locals of its own like the real ones.
local Repo, emptied, reread = {}, 0, 0
do
    local kept = { ["/home/a.epub"] = { title = "A", genres = { "Old" } }, ["/lib/Dune - Frank Herbert [7].epub"] = { title = "file", lang = "en" } }
    local walked = { { fp = "/home/a.epub", mtime = 1 } }
    local function cachedWalk() return walked end
    local function _lightMetaForFp(_, path) return kept[path] end
    function Repo.getSeriesGroups()
        local out = {}
        for _, c in ipairs(cachedWalk("/home", 3)) do table.insert(out, _lightMetaForFp({}, c.fp).series_name or "-") end
        return out
    end
    function Repo.books(root)
        local out = {}
        for _, c in ipairs(cachedWalk(root or "/home", 3)) do table.insert(out, _lightMetaForFp({}, c.fp)) end
        return out, cachedWalk(root or "/home", 3)
    end
    function Repo.invalidateWalkCache() emptied = emptied + 1 end
    function Repo.reloadLightMeta() reread = reread + 1 end
end
mod("lib/bookshelf_book_repository", Repo)
mod("lib/bookshelf_home_dir", { get = function() return "/home" end })

-- The shelf's books.
local plans = 0
mod("lib/bookshelf_spine_shelf", { dropPlanCache = function() plans = plans + 1 end })
local Shelf = require("cwabookshelf")
local books = { [7] = {} }
local sync = { plugin = { ui = {} }, books = function() return books end, folder = function() return "/lib" end,
    listed = function() return { { file = "/lib/Dune - Frank Herbert [7].epub",
        info = { title = "Dune", authors = "Frank Herbert\nBrian Herbert", series = "Dune", series_index = 1.5, tags = "Fiction, Historical\nSpace" } },
        { file = "/lib/Odd [8].pdf", info = {} } } end }
Shelf.attach(sync); eq(source, nil, "no Bookshelf"); Shelf.changed(); Shelf.forgetCover("/lib/x")
sync.plugin.ui.bookshelf = { SOURCE_API = 0, registerSource = bookshelf.registerSource }
Shelf.attach(sync); eq(source, nil, "too old")
sync.plugin.ui.bookshelf = bookshelf
Shelf.joined = false; Shelf.attach(sync); eq(bookshelf.told, 0, "before Bookshelf draws there is nothing to tell"); Shelf.instance = nil
for folder, walked in pairs({ ["/home/cwa-library"] = true, ["/home/.cwa-library"] = false, ["/homes/x"] = false }) do
    sync.folder = function() return folder end
    Shelf.joined = false; Shelf.attach(sync, true); eq(source.library, not walked, folder)
end
Shelf.joined = nil
sync.folder = function() return "/lib" end
Shelf.attach(sync); eq(source.available(), true)
-- Its own shelves have our books too, by the server's details, and it doesn't count them twice.
eq(Shelf.joined, true); eq(source.library, false); eq(table.concat(Repo.getSeriesGroups(), "|"), "-|Dune|-")
local all, walked = Repo.books(); eq(#all, 3); eq(all[2].title, "Dune"); eq(all[2].lang, "en"); eq(all[3].title, "Odd [8].pdf")
eq(all[1].genres[1], "Old"); eq(all[2].genres[1], "Fiction, Historical"); eq(all[2].genres[2], "Space")
eq(select(2, Repo.books())[2], walked[2], "made once"); eq(#(Repo.books("/other")), 1, "only at home")
sync.folder = function() return "/home/x" end; Shelf.attach(sync); eq(#Repo.getSeriesGroups(), 1, "it finds a visible folder itself")
sync.folder = function() return "/lib" end; Shelf.attach(sync); eq(#Repo.getSeriesGroups(), 3, "joined once"); local before = emptied
-- So Home is the CWA shelf: dressed the first time, left alone after that.
kept_tabs, deck = tabs, { "Night Shelf/moon.svg", "Night Shelf/lamp.svg" }
tabs = { { id = "recent", source = { kind = "recent" } }, { id = "all", source = { kind = "library" }, spine_face_out = { favorites = true, reading = true, recent = 5 } } }
eq(Shelf.addShelf(true), "all"); eq(#tabs, 2); eq(tabs[2].spine_colors, "random"); eq(tabs[2].spine_face_out, nil); eq(deck[1], "Night Shelf/lamp.svg")
tabs[2].spine_face_out = "all"; eq(Shelf.addShelf(true), nil); eq(tabs[2].spine_face_out, "all")
tabs[2].enabled = false; eq(Shelf.addShelf(true), "custom_1", "without Home, one of its own"); eq(tabs[2].source.kind, "cwa"); tabs = kept_tabs
local list = source.list()
eq(list[1].title, "Dune"); eq(list[1].author, "Frank Herbert"); eq(#list[1].authors, 2)
eq(list[1].series_num, "1.5"); eq(list[1].format, "EPUB")
eq(list[2].title, "Odd [8].pdf"); eq(list[2].author, nil); eq(list[2].series_num, nil)
assert(source.list()[1] ~= list[1], "Bookshelf writes on its records")
eq(source.owns({ filepath = "/lib/x.epub" }), true); eq(source.owns({ filepath = "/library/x.epub" }), false)
eq(source.cover(list[1]), nil, "without KOReader's covers")
sync.listed = function() return {} end
eq(bookshelf.told, 1, "Bookshelf may have drawn before us; told once, not with every view")
eq(#source.list(), 2); Shelf.changed(); eq(#source.list(), 0); eq(bookshelf.told, 2); eq(emptied, before + 1); assert(reread > 0, "KOReader's titles are read again"); eq(#Repo.getSeriesGroups(), 1)
local UIManager = require("ui/uimanager")
-- Bookshelf only redraws for a source's own shelf: Home, which has our books too, is redrawn by us.
local open, redrawn = nil, 0
local home = { _currentRegisteredSource = function() return open end, _redrawForSource = function() redrawn = redrawn + 1 end }
UIManager._window_stack = { { widget = {} }, { widget = home } }; Shelf.changed(); eq(redrawn, 1, "Home")
open = { kind = "cwa" }; Shelf.changed(); eq(redrawn, 1, "Bookshelf did it"); open = { kind = "kobo" }; Shelf.changed(); eq(redrawn, 2)
UIManager._window_stack = {}; bookshelf._widget = home; Shelf.changed(); eq(redrawn, 3, "behind a book")
home._closed = true; Shelf.changed(); eq(redrawn, 3); bookshelf._widget = nil; Shelf.changed(); eq(redrawn, 3)
-- A Kindle's home is the whole drive: manuals, logs and dictionaries stay out, books stay in.
local function kept_of(...)
    local out = {}
    for _, path in ipairs({ ... }) do table.insert(out, { fp = "/home/" .. path }) end
    local names = {}
    for _, f in ipairs(Shelf.withoutStrays(out)) do table.insert(names, f.fp:sub(7)) end
    return table.concat(names, "|")
end
eq(kept_of("a.html", "system/version.txt"), "a.html|system/version.txt", "only on a Kindle"); kindle = true
eq(kept_of("documents/dictionaries/Oxford.azw", "documents/KindleForge/index.html", "documents/x_crash_1.txt", "documents/My Clippings.txt", "Indexer_Dump_1.txt",
    "extensions/koreader/README.txt", "fonts/Readme.txt", "koreader/README.md", "koreader/help/quickstart-en-v2026.07.2.html", "system/version.txt",
    "textadept11/README.md", "textadept11/docs/quickref_excerpt.pdf"), "")
eq(kept_of("documents/Downloads/README.txt", "documents/Downloads/Emma.epub", "documents/Downloads/Austen/Persuasion.epub", "documents/readme.pdf"),
    "documents/Downloads/README.txt|documents/Downloads/Emma.epub|documents/Downloads/Austen/Persuasion.epub|documents/readme.pdf", "people keep books there")
local real = { "Emma.epub", "documents/Dune.azw3", "documents/A novel.txt", "koreader/news/Paper/today.epub", "cwa-library/Alice [1].pdf", "My books/x.pdf" }
eq(kept_of(unpack(real)), table.concat(real, "|"))
kindle = false
local dropped, forgot
mod("lib/bookshelf_scaled_cover_cache", { drop = function(_, path) dropped = path end })
Repo.forgetBook = function(path) forgot = path end
Shelf.forgetCover("/lib/x"); eq(dropped, "/lib/x"); eq(forgot, "/lib/x")
-- After a download the cover is read behind the open book, and the page is drawn again before it shows.
do
    local read, drawn, raised, busy = {}, 0, 0, false
    mod("bookinfomanager", { isExtractingInBackground = function() return busy end, extractInBackground = function(_, files)
        table.insert(read, files[1].filepath .. " " .. files[1].cover_specs.max_cover_w .. "x" .. files[1].cover_specs.max_cover_h) end })
    local screen = require("device").screen
    screen.getWidth, screen.getHeight = function() return 1000 end, function() return 1400 end
    local page = { _redrawForSource = function() end, _hero_current_memo = {}, _rebuild = function(self) drawn, self._tree_fresh = drawn + 1, true end }
    bookshelf._widget = page
    local Plugin = { _raiseInPlace = function() raised = raised + 1; return drawn end }
    Plugin.__index = Plugin; setmetatable(bookshelf, Plugin); Shelf.attach(sync); Shelf.attach(sync)
    Shelf.beforeShelf("/lib/x"); eq(drawn, 0, "nothing was downloaded")
    Shelf.downloaded("/lib/x"); Shelf.readCover("/lib/x"); eq(read[1], "/lib/x 500x700"); busy = true; Shelf.readCover("/lib/x"); eq(#read, 1, "one at a time")
    Shelf.beforeShelf("/lib/y"); eq(drawn, 0, "another book closes"); dropped = nil
    Shelf.beforeShelf("/lib/x"); eq(drawn, 1); eq(dropped, "/lib/x"); eq(page._hero_current_memo, nil); eq(page._tree_fresh, nil, "Bookshelf still renews the place")
    eq(bookshelf:_raiseInPlace(), 1); eq(drawn, 1, "once"); Shelf.downloaded("/lib/x"); eq(bookshelf:_raiseInPlace(), 2, "over a book that stays open, drawn first"); eq(raised, 2)
    bookshelf._widget = nil; Shelf.downloaded("/lib/x"); Shelf.beforeShelf(); eq(Shelf.fresh, nil)
end
books[7] = nil; eq(source.available(), false)
-- A book of its own margins gets room once, while our page is on.
local Book = { doc = {}, configurable = { t_page_margin = 15, b_page_margin = 90 }, set = {} }
local book_ui = { rolling = {}, document = { configurable = Book.configurable },
    typeset = { onSetPageTopAndBottomMargin = function(_, m) table.insert(Book.set, m[1] .. "/" .. m[2]) end },
    doc_settings = { isTrue = function(_, k) return Book.doc[k] == true end, saveSetting = function(_, k, v) Book.doc[k] = v end } }
Look.setup = { parts = { look = true } }
files["/ko/settings/bookends.lua"] = "x"; stored["/ko/settings/bookends.lua"] = { active_preset_filename = "mine.lua" }
Look:makeRoomIn(book_ui); eq(#Book.set, 0, "another page")
stored["/ko/settings/bookends.lua"] = { active_preset_filename = "night_shelf.lua" }
Look:makeRoomIn(book_ui); eq(Book.set[1], "52/90"); eq(Book.configurable.t_page_margin, 52)
Book.configurable.t_page_margin = 20; Look:makeRoomIn(book_ui); eq(#Book.set, 1, "chosen by the user since")

-- The first books are on their way from the pairing until they are here.
local known, wanted = {}, true
local waiting = { busy = false, books = function() return known end, isWanted = function() return wanted end,
    plugin = { settings = { first_sync = true, paired = 1 } } }
local before = Shelf.sync
Shelf.sync = waiting; eq(Shelf.coming(), true)
wanted = false; eq(Shelf.coming(), false); waiting.busy = true; eq(Shelf.coming(), true)
waiting.busy, wanted, waiting.plugin.settings.first_sync = false, true, nil; eq(Shelf.coming(), false)
Shelf.sync = nil; eq(Shelf.coming(), false); Shelf.sync = before
print("all look tests passed")
