--[[--
Finishes on the device what the user ticked in CWA, under Settings > KOReader.

CWA's download can hold ZenOS, Bookshelf and Bookends beside this plugin, and the Night Shelf
look. extras/setup.json says what was chosen and where CWA is; extras/settings and extras/fonts
are the look's files, laid out as in KOReader's own folder; extras/greyscale has those that differ
on a black and white screen. Nothing is copied or changed before
the user says yes. Each thing to set up is asked about once, so a plugin added later is asked
about then; the menu can do it all again. Never with a book open: Bookends would write the
settings it has in memory over ours.

The names of settings below are those of Bookshelf 7.0.2, Bookends 6.0.1 and ZenOS 4.4.2.
--]]

local DataStorage = require("datastorage")
local Device = require("device")
local Event = require("ui/event")
local InfoMessage = require("ui/widget/infomessage")
local LuaSettings = require("luasettings")
local UIManager = require("ui/uimanager")
local ffiutil = require("ffi/util")
local json = require("json")
local lfs = require("libs/libkoreader-lfs")
local logger = require("logger")
local util = require("util")
local T = ffiutil.template
local _ = require("gettext")

local Dress = require("cwadress")

local CHECK_EVERY = 5 -- seconds between looks at whether ZenOS's own first steps are done
local SETTLE = 3 -- seconds from KOReader being ready to the first question, with ZenOS
local FIRST_WAIT, NEXT_WAIT = 20 * 60, 60 -- seconds; a guide that was cut off never counts as done
local STANDS = 10 -- seconds after which the start screen counts as drawn
local PRESET = "night_shelf.lua"
local KINDLE_BOOK = "Calibre-Web Automated.sh" -- starts KOReader from the Kindle's own library
local ZENOS_BOOK = "/mnt/us/documents/ZenReader.sh" -- ZenOS adds one that does the same
local SERIF, SANS = "InstrumentSerif-Regular.ttf", "SpaceGrotesk-Regular.ttf"
local ROOM_MADE = "cwa_room_made" -- in a book's own settings
local MARGIN = 52 -- the least room above and below the text that the preset's lines fit in

local Look = {
    plugin = nil, -- the running CWA plugin; KOReader makes a new one with every view
    setup = nil,
}

local function is_file(path) return lfs.attributes(path, "mode") == "file" end

--- What CWA put in the download: { server, parts = { zenos, bookshelf, look } }, or nil.
local function read_setup(folder)
    local file = folder and io.open(folder .. "/extras/setup.json", "r")
    if not file then return nil end
    local text = file:read("*a")
    file:close()
    local ok, found = pcall(json.decode, text)
    if not ok or type(found) ~= "table" then return nil end
    local setup = { server = type(found.server) == "string" and found.server or nil, parts = {} }
    for _i, part in ipairs(type(found.parts) == "table" and found.parts or {}) do
        if type(part) == "string" then setup.parts[part] = true end
    end
    return setup
end

--- The look changes how Bookshelf draws, and Bookshelf updates itself. If a new version fails on
--- that, KOReader would crash at every start. So a start is noted until the shelf has stood for a
--- while; after two that never got there, the look stays out until one of the two plugins changes.
function Look:install(bookshelf)
    if self.installed then return end
    self.installed = true
    local settings = self.plugin.settings
    local versions = tostring(bookshelf.version) .. " " .. tostring(self.plugin.version)
    local before = settings.look_start
    local tries = before and before.versions == versions and before.tries or 0
    if tries >= 2 then
        logger.warn("CWA: KOReader stopped twice while the Night Shelf look started, so it stays out", versions)
        self.left_out = true
        if not before.told then
            before.told = true
            self.plugin:save()
            UIManager:scheduleIn(STANDS, function()
                UIManager:show(InfoMessage:new{ text = _("KOReader stopped twice while the CWA look was starting, so the look is off for now. It comes back with the next update of Bookshelf or of the CWA plugin. To try it before that, set it up again under Tools > CWA.") })
            end)
        end
        return
    end
    settings.look_start = { versions = versions, tries = tries + 1 }
    self.plugin:save()
    require("cwanightshelf").install(bookshelf)
    UIManager:nextTick(function() UIManager:scheduleIn(STANDS, function() self:stands() end) end)
end

--- The shelf stands, or KOReader closes in the ordinary way.
function Look:stands()
    local settings = self.plugin.settings
    if not self.installed or not settings.look_start or self.left_out then return end
    settings.look_start = nil
    self.plugin:save()
end

function Look:attach(plugin)
    self.plugin = plugin
    self.setup = read_setup(plugin.path)
    if plugin.ui.bookshelf then
        -- Bookshelf draws right after the plugins start. Over a book there is time: its modules are big.
        local function install() self:install(plugin.ui.bookshelf) end
        if plugin.ui.document then UIManager:scheduleIn(5, install) else install() end
    end
    if not self.setup then return end
    -- The first questions come before the look is on: its fonts are still in the download.
    if self.setup.parts.look and not (plugin.settings.look or {}).bookshelf_look then
        Dress.fontsFrom(plugin.path .. "/extras/fonts/")
    end
    if self.setup.server and not plugin.settings.server then
        plugin.settings.server = self.setup.server
        plugin:save()
    end
    if plugin.ui.document then return end
    -- Kept on the plugin: KOReader makes the next file browser before it closes the last one.
    self.wait = plugin.settings.zenos_guide and NEXT_WAIT or FIRST_WAIT
    plugin.look_task = function() self:start() end
    UIManager:scheduleIn(2, plugin.look_task)
end

--- ZenOS as it runs in this file browser, or nil.
function Look:zenos()
    local zen = self.plugin.ui.zenos or self.plugin.ui.zen_ui
    return type(zen) == "table" and type(zen.config) == "table" and type(zen.saveConfig) == "function" and zen or nil
end

--- Whether one of Bookends' corners holds anything; it had a single "format" before "lines".
local function has_text(corner)
    return type(corner) == "table" and ((corner.lines and #corner.lines > 0) or (corner.format or "") ~= "")
end

--- Bookends only runs while a book is open, so look for its folder beside ours, and whether it
--- is switched on. nil without it. "old" while its settings are from before version 4, which had
--- no preset files: it keeps such a layout as "My setup" when it first opens a book, but only if
--- it finds no presets, so ours has to wait.
function Look:bookends()
    if not is_file(self.plugin.path .. "/../bookends.koplugin/main.lua") then return nil end
    local off = G_reader_settings:readSetting("plugins_disabled")
    if type(off) == "table" and off.bookends then return nil end
    local path = self:bookendsFile()
    local settings = is_file(path) and LuaSettings:open(path)
    if settings and settings:isTrue("preset_manager_migration_done") then return "ready" end
    -- The oldest versions kept the layout in KOReader's own settings.
    for _i, corner in ipairs({ "tl", "tc", "tr", "bl", "bc", "br" }) do
        if has_text(settings and settings:readSetting("pos_" .. corner))
                or has_text(G_reader_settings:readSetting("bookends_pos_" .. corner)) then
            return "old"
        end
    end
    return "ready"
end

function Look:bookendsFile()
    return DataStorage:getSettingsDir() .. "/bookends.lua"
end

--- What there is to set up on this device: { name = what the question says }, and the names in order.
function Look:steps()
    local text, order = {}, {}
    local function add(name, line)
        text[name] = line
        table.insert(order, name)
    end
    if not self.setup or self.plugin.ui.document then return text, order end
    local parts, bookends = self.setup.parts, self:bookends() == "ready"
    if self.plugin.ui.bookshelf then
        if parts.bookshelf then add("bookshelf", _("Bookshelf as the start screen, with your CWA books")) end
        if parts.look then add("bookshelf_look", _("The Night Shelf look, with a shelf of book spines")) end
    end
    if bookends and (parts.bookshelf or parts.look) then
        add("bookends", _("Bookends as the only status bar in books"))
        if parts.look then add("bookends_look", _("The Night Shelf reading page")) end
    end
    if parts.look and self:zenos() then add("zenos_look", _("ZenOS in the same colour")) end
    if (parts.bookshelf or parts.look) and Device:isKindle() and is_file("/mnt/us/koreader/koreader.sh") then
        add("kindle_book", self:zenos() and is_file(ZENOS_BOOK)
            and _("A CWA book in the Kindle's library that opens KOReader, in place of ZenOS's")
            or _("A CWA book in the Kindle's library that opens KOReader"))
    end
    return text, order
end

function Look:canApply()
    return next((self:steps())) ~= nil
end

--- A page of ZenOS's over the whole screen, such as its year in books: it comes by itself at the
--- first start, and each December. Questions wait until it is closed.
local function zenos_page_open()
    for _i, window in ipairs(UIManager._window_stack or {}) do
        if type(window.widget) == "table" and window.widget.onZsDismiss then return true end
    end
    return false
end

--- ZenOS shows its own guide at its first start, then a tour, and both can write the settings we change.
function Look:zenosIsBusy()
    local zen = self:zenos()
    local meta = zen and zen.config._meta
    if type(meta) ~= "table" or (meta.quickstart_completed ~= false and meta.quickstart_menu_tour_pending ~= true) then
        return false
    end
    if not self.plugin.settings.zenos_guide then
        self.plugin.settings.zenos_guide = true
        self.plugin:save()
    end
    self.wait = self.wait - CHECK_EVERY
    return self.wait > 0
end

--- One question at a time: the look, then, after the restart, pairing.
function Look:start()
    UIManager:unschedule(self.plugin.look_task) -- "Not now" in the menu can come during a wait
    -- All that was planned for the start comes at once when KOReader is ready, and ZenOS's page can be
    -- the last of it. It would slide in under a question, so look again a little later.
    if self:zenos() and not self.plugin.look_settled then
        self.plugin.look_settled = true
        UIManager:scheduleIn(SETTLE, self.plugin.look_task)
        return
    end
    if zenos_page_open() or self:zenosIsBusy() then
        UIManager:scheduleIn(CHECK_EVERY, self.plugin.look_task)
        return
    end
    local settings = self.plugin.settings
    local asked = settings.look or {}
    for name in pairs(self:steps()) do
        if not asked[name] then return self:ask(asked) end
    end
    if not settings.paired and self.setup.server and not settings.pairing_offered then
        settings.pairing_offered = true
        self.plugin:save()
        local text = T(_("%1\n\nYour books, reading place, highlights and reading times then sync by themselves. KOReader restarts once more."), self.setup.server)
        if self.plugin:changesWifi() then
            text = text .. "\n\n" .. _("KOReader will also switch Wi-Fi on without asking.")
        end
        Dress.ask{
            title = _("Pair with CWA?"),
            text = text,
            ok_text = _("Pair"),
            cancel_text = _("Not now"),
            ok_callback = function() self.plugin:pairWith(self.setup.server) end,
        }
    end
end

--- `asked`: what was asked about before, to leave out here and in the work. The menu asks about
--- everything again.
function Look:ask(asked)
    local text, order = self:steps()
    local lines = {}
    for _i, name in ipairs(order) do
        if not (asked and asked[name]) then table.insert(lines, "• " .. text[name]) end
    end
    local after = _("KOReader restarts. You can change all of this later.")
    if self:bookends() == "old" then
        after = _("To keep your own Bookends layout, open a book once. The next start then asks about the reading page.")
                .. "\n\n" .. after
    end
    Dress.ask{
        title = _("CWA - Setup Wizard"),
        text = _("This sets up:") .. "\n" .. table.concat(lines, "\n") .. "\n\n" .. after,
        ok_text = _("Set up"),
        cancel_text = _("Not now"),
        ok_callback = function() self:run(asked) end,
        cancel_callback = function()
            self:done()
            self:start()
        end,
    }
end

--- Remember what was asked about, so it isn't asked again.
function Look:done()
    local asked = self.plugin.settings.look or {}
    for name in pairs(self:steps()) do asked[name] = true end
    self.plugin.settings.look = asked
    self.plugin:save()
end

function Look:run(asked)
    local ok, err = pcall(function() self:apply(asked or {}) end)
    self:done()
    if not ok then
        logger.err("CWA: could not set up the look", err)
        UIManager:show(InfoMessage:new{ text = T(_("Not everything could be set up:\n%1\n\nTry again under Tools > CWA."), tostring(err)) })
    elseif Device:canRestart() then
        require("cwasetup").stop_cover_readers()
        UIManager:broadcastEvent(Event:new("Restart"))
    else
        UIManager:show(InfoMessage:new{ text = _("All set. Close KOReader and open it again to see it.") })
    end
end

--- Under another name first: a full card can cut a file short.
local function copy_file(source, target)
    local part = target .. ".part"
    local failed = ffiutil.copyFile(source, part)
    if not failed and lfs.attributes(part, "size") ~= lfs.attributes(source, "size") then
        failed = T(_("%1 could not be copied. Is the storage full?"), target)
    end
    if not failed then
        local moved, why = os.rename(part, target)
        failed = not moved and why or nil
    end
    if failed then
        os.remove(part)
        error(failed, 0)
    end
end

--- Copy a folder's files into place, without those for which skip(target) is true.
local function copy_into(from, to, skip)
    if lfs.attributes(from, "mode") ~= "directory" then return end
    local made, why = util.makePath(to)
    if not made then error(why, 0) end
    for name in lfs.dir(from) do
        if name ~= "." and name ~= ".." then
            local source, target = from .. "/" .. name, to .. "/" .. name
            if lfs.attributes(source, "mode") == "directory" then
                copy_into(source, target, skip)
            elseif not skip(target) then
                copy_file(source, target)
            end
        end
    end
end

function Look:apply(asked)
    local parts, zen, bookends = self.setup.parts, self:zenos(), self:bookends()
    local ready = bookends == "ready" and not (asked.bookends and (asked.bookends_look or not parts.look))
    if parts.look then
        self.plugin.settings.look_start = nil
        local extras, data = self.plugin.path .. "/extras", DataStorage:getDataDir()
        local grey, preset = not Device.screen:isColorEnabled(), "/settings/bookends_presets/" .. PRESET
        -- The user edits the preset by changing the page in Bookends, so an existing one stays, but
        -- for the colour version as we made it on a black and white screen.
        local function skip(target)
            return target:sub(-#PRESET) == PRESET and (bookends == "old" or is_file(target)
                and not (grey and util.readFromFile(target, "rb") == util.readFromFile(extras .. preset, "rb")))
        end
        if grey then copy_into(extras .. "/greyscale/settings", DataStorage:getSettingsDir(), skip) end
        copy_into(extras .. "/settings", DataStorage:getSettingsDir(), function(target)
            local own = grey and extras .. "/greyscale/settings" .. target:sub(#DataStorage:getSettingsDir() + 1)
            return own and is_file(own) or skip(target)
        end)
        copy_into(extras .. "/fonts", data .. "/fonts", skip)
    end
    if self.plugin.ui.bookshelf then self:applyBookshelf(asked) end
    if ready then
        local settings = LuaSettings:open(self:bookendsFile())
        settings:saveSetting("enabled", true)
        settings:saveSetting("stock_bar_disabled", true) -- KOReader's own bar
        if parts.look then
            settings:saveSetting("active_preset_filename", PRESET)
            settings:saveSetting("manual_active_preset_filename", PRESET)
            -- A black and white screen has the page's white already.
            settings:saveSetting("page_bg_image", Device.screen:isColorEnabled() and "Night Shelf.png" or nil)
        end
        settings:flush()
        if parts.look then self:makeRoom() end
    end
    if zen then
        local config = zen.config
        if ready then -- ZenOS's bars would cover it
            config.features = config.features or {}
            config.features.reader_top_status_bar = false
            config.reader_footer = config.reader_footer or {}
            config.reader_footer.status_bar_enabled = false
            -- ZenOS would put its narrow margins into the next book. New ones have its other defaults.
            if parts.look and config._meta then config._meta.reader_defaults_apply_on_next_open = false end
        end
        if parts.look and not asked.zenos_look then
            local colour = Device.screen:isColorEnabled()
            config.accent_color = colour and "#8A5F12" or "#000000"
            config.accent_night_enabled = true
            config.accent_night_color = colour and "#E0B04A" or "#FFFFFF"
            if colour then -- its "Vivid colors", which is on by itself on a Kindle but not on a Kobo
                config.kobo = config.kobo or {}
                config.kobo.vivid_colors = true
            end
        end
        zen:saveConfig()
    end
    if self:steps().kindle_book and not asked.kindle_book then -- once: a user who deletes it has it gone
        copy_file(self.plugin.path .. "/kindle/" .. KINDLE_BOOK, "/mnt/us/documents/" .. KINDLE_BOOK)
        if zen and is_file(ZENOS_BOOK) then -- ZenOS doesn't bring it back once it has added it
            zen.config._meta = zen.config._meta or {}
            zen.config._meta.kindle_launcher_added = true
            zen:saveConfig()
            os.remove(ZENOS_BOOK)
        end
    end
end

--- KOReader's margins for books that have none of their own yet; wider ones stay.
function Look:makeRoom()
    for _i, name in ipairs({ "copt_t_page_margin", "copt_b_page_margin" }) do
        local now = tonumber(G_reader_settings:readSetting(name)) or 0
        if now < MARGIN then G_reader_settings:saveSetting(name, MARGIN) end
    end
end

--- A book with narrower margins of its own gets room for the lines, once: narrower ones chosen
--- after that stay.
function Look:makeRoomIn(ui)
    if not self.setup or not self.setup.parts.look or not ui.rolling or not ui.typeset or not ui.doc_settings then return end
    if ui.doc_settings:isTrue(ROOM_MADE) or not is_file(self:bookendsFile()) then return end
    if LuaSettings:open(self:bookendsFile()):readSetting("active_preset_filename") ~= PRESET then return end
    ui.doc_settings:saveSetting(ROOM_MADE, true)
    local now = ui.document.configurable
    local top, bottom = tonumber(now.t_page_margin) or 0, tonumber(now.b_page_margin) or 0
    if top >= MARGIN and bottom >= MARGIN then return end
    now.t_page_margin, now.b_page_margin = math.max(top, MARGIN), math.max(bottom, MARGIN)
    ui.typeset:onSetPageTopAndBottomMargin({ now.t_page_margin, now.b_page_margin })
end

--- A theme pack has no say in Bookshelf's lettering, so its settings are changed, unless the
--- user already did. The spines get their serif from cwanightshelf.lua.
function Look:letterBookshelf(Store)
    local function same(now, fresh)
        for key, value in pairs(now) do
            if value ~= fresh[key] then return false end
        end
        return true
    end
    local function set(name, value, untouched)
        local now = Store.read(name)
        if now == nil or now == untouched then Store.save(name, value) end
    end
    set("bookshelf_ui_font", SANS, "RobotoCondensed-Regular.ttf")
    set("chip_uppercase_labels", false)
    set("progress_bookmark_spines", false)
    set("spine_font_scale", 130)
    local Regions = require("lib/bookshelf_hero_regions")
    local clock = G_reader_settings:isTrue("twelve_hour_clock") and "%time_12h" or "%time_24h"
    for name, look in pairs({
        status = { template = clock .. " %spacer [if:batt]%batt[/if]", font_face = SANS, font_size = 14 },
        title = { template = "%title", font_face = SERIF, font_size = 40, line_height = 0.05 },
        author = { template = "%authors_short", font_face = SANS, font_size = 18 },
        description = { template = "%description", font_face = SANS, font_size = 15 },
        progress = { template = "%book_pct  %bar  [if:book_time_left]%book_time_left[/if]", font_face = SANS, font_size = 14, bar_style = "rounded" },
    }) do
        look.bold, look.uppercase, look.alignment = false, false, "left"
        if same(Regions.snapshot(name) or {}, Regions.FRESH_INSTALL[name] or {}) then Regions.write(name, look) end
    end
    -- The row of tags leaves the description a single line. The Tags shelf has them too.
    if same(Regions.snapshot("tags") or {}, Regions.FRESH_INSTALL.tags or {}) then
        local tags = {}
        for key, value in pairs(Regions.FRESH_INSTALL.tags or {}) do tags[key] = value end
        tags.disabled = true
        Regions.write("tags", tags)
    end
end

function Look:applyBookshelf(asked)
    local parts, Store = self.setup.parts, require("lib/bookshelf_settings_store")
    if parts.look and not asked.bookshelf_look then
        Store.save("library_theme", "Night Shelf")
        self:letterBookshelf(Store)
    end
    if parts.bookshelf and not asked.bookshelf then
        G_reader_settings:saveSetting("start_with", "bookshelf")
        local shelf = require("cwabookshelf").addShelf(parts.look)
        if shelf then Store.save("active_chip", shelf) end -- open on it the first time
    end
    Store.flush()
end

--- Whether the user chose a start screen that shows books, in CWA's download.
function Look:showsBooks()
    local parts = self.setup and self.setup.parts
    return parts ~= nil and (parts.bookshelf or parts.zenos) == true
end

function Look:menu()
    return {
        text = _("Set up the look again"),
        callback = function() self:ask() end,
    }
end

return Look
