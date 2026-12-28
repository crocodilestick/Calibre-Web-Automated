--[[--
Hands a paired account to KOReader's own plugins: Progress sync (kosync) and the
OPDS catalog list. Writes through the running plugin when there is one, so its
next flush keeps the new values, and to its settings file otherwise.
--]]

local DataStorage = require("datastorage")
local Device = require("device")
local LuaSettings = require("luasettings")
local logger = require("logger")
local md5 = require("ffi/sha2").md5

local Setup = {}

local CATALOG_TITLE = "CWA"

-- Progress sync keeps its settings in settings/kosync.lua since KOReader 2026.07, and among
-- KOReader's own before that. KOReader notes the date up to which it has moved such things.
local function in_own_file()
    return (tonumber(G_reader_settings:readSetting("last_migration_date")) or 0) >= 20260623
end

local function own_file()
    return LuaSettings:open(DataStorage:getSettingsDir() .. "/kosync.lua")
end

-- Progress sync only fills in its defaults when it has no settings at all. Without these it
-- fetches a place from another device and then ignores it.
local DEFAULTS = { sync_forward = 1, sync_backward = 3, checksum_method = 0 } -- ask, never, by content

local function complete(settings)
    local missing = false
    for key, value in pairs(DEFAULTS) do
        if settings[key] == nil then settings[key], missing = value, true end
    end
    return missing
end

-- KOReader only runs Progress sync while a book is open, so without one its settings are
-- changed where it will read them.
local function kosync_settings(ui)
    local live = ui and ui.kosync
    if live and live.settings then
        return live.settings, function()
            live.updated = true
            if live.settings_obj then live.settings_obj:flush() else G_reader_settings:flush() end
        end
    end
    if in_own_file() then
        local file = own_file()
        local settings = file:readSetting("settings", {})
        return settings, function()
            file:saveSetting("settings", settings)
            file:flush()
        end
    end
    local settings = G_reader_settings:readSetting("kosync") or {}
    return settings, function()
        G_reader_settings:saveSetting("kosync", settings)
        G_reader_settings:flush()
    end
end

--- The Progress sync account as { username, userkey }, or nil without one.
function Setup.account(ui)
    local settings = kosync_settings(ui)
    if settings.username and settings.userkey then
        return { username = settings.username, userkey = settings.userkey }
    end
end

--- Mend what pairing without an open book left behind in earlier versions of this plugin: an
-- account in settings/kosync.lua that a KOReader before 2026.07 never read, and missing defaults.
function Setup.repair(ui)
    local settings, save = kosync_settings(ui)
    local lost, file = nil, nil
    if not in_own_file() then
        file = own_file()
        lost = file:readSetting("settings")
        if lost and lost.username and lost.userkey and lost.custom_server then
            settings.custom_server, settings.username, settings.userkey = lost.custom_server, lost.username, lost.userkey
        end
    end
    if complete(settings) or lost then
        save()
        logger.info("CWA: Progress sync settings mended")
    end
    if lost then
        os.remove(file.file .. ".old") -- or KOReader would read that instead
        file:purge()
    end
end

function Setup.progress_sync(ui, server, kosync_path, username, password)
    local settings, save = kosync_settings(ui)
    settings.custom_server = server .. (kosync_path or "/kosync")
    settings.username = username
    settings.userkey = md5(password)
    complete(settings)
    save()
    logger.info("CWA: Progress sync set up for", username)
end

--- Since 2026.07 Progress sync can send a book's title, author and file name along. CWA needs them to
-- recognise a copy that didn't come from it. Off by default; before 2026.07 nothing reads this.
-- Only while Progress sync goes to this server.
function Setup.send_metadata(ui, server)
    local settings, save = kosync_settings(ui)
    if settings.send_metadata == true or not server or not settings.custom_server
            or settings.custom_server:sub(1, #server + 1) ~= server .. "/" then
        return
    end
    settings.send_metadata = true
    save()
end

-- KOReader refuses automatic Progress sync on these devices unless it may turn Wi-Fi on.
local function needs_wifi_action()
    return Device:hasSeamlessWifiToggle() and G_reader_settings:readSetting("wifi_enable_action") ~= "turn_on"
end

--- Whether KOReader sends and fetches the reading place by itself; second value: whether
-- turning that on also changes KOReader's "Action when Wi-Fi is off".
function Setup.auto_progress(ui)
    local settings = kosync_settings(ui)
    local wifi = needs_wifi_action()
    return settings.auto_sync == true and not wifi, wifi
end

function Setup.turn_on_auto_progress(ui)
    if needs_wifi_action() then G_reader_settings:saveSetting("wifi_enable_action", "turn_on") end
    local settings, save = kosync_settings(ui)
    settings.auto_sync = true
    save()
end

local function opds_servers(ui)
    local live = ui and ui.opds
    if live then
        if live.loadSettings then live:loadSettings() end
        if live.servers then
            return live.servers, function()
                live.updated = true
                -- The settings file: live.settings since KOReader 2026, live.opds_settings
                -- before that, when live.settings was a plain table.
                for _, name in ipairs({ "settings", "opds_settings" }) do
                    local file = live[name]
                    if type(file) == "table" and type(file.flush) == "function" then
                        file:flush()
                        break
                    end
                end
            end
        end
    end
    local file = LuaSettings:open(DataStorage:getSettingsDir() .. "/opds.lua")
    local servers = file:readSetting("servers")
    if servers == nil then
        -- KOReader has never saved its catalog list. Its built-in catalogs live in the
        -- OPDS plugin, which normally runs and takes the branch above; here CWA's
        -- catalog becomes the only entry rather than guessing at that list.
        servers = {}
    end
    return servers, function()
        file:saveSetting("servers", servers)
        file:flush()
    end
end

function Setup.opds_catalog(ui, server, opds_path, username, password)
    local servers, save = opds_servers(ui)
    local url = server .. (opds_path or "/opds")
    local entry
    for _, s in ipairs(servers) do
        if s.url == url or (s.title == CATALOG_TITLE and s.url and s.url:find(server, 1, true) == 1) then
            entry = s
            break
        end
    end
    if not entry then
        entry = { title = CATALOG_TITLE }
        table.insert(servers, 1, entry)
    end
    entry.url = url
    entry.username = username
    entry.password = password
    save()
    logger.info("CWA: OPDS catalog set up at", url)
end

--- The library downloads the Send to device shelf, so KOReader's catalog of it has to stop doing the
-- same, or each book comes twice. The catalog itself stays.
function Setup.stop_catalog_sync(ui, server)
    local servers, save = opds_servers(ui)
    local changed = false
    for _, entry in ipairs(servers) do
        if entry.sync and type(entry.url) == "string" and entry.url:gsub("/+$", "") == server .. "/opds/send-to-device" then
            entry.sync, changed = nil, true
        end
    end
    if changed then
        save()
        logger.info("CWA: the Send to device catalog no longer syncs by itself")
    end
end

--- KOReader reads covers in a copy of itself, which a restart leaves running: the next KOReader
--- starts another, and a small Kindle runs out of memory. Called before we restart it.
function Setup.stop_cover_readers()
    pcall(function() package.loaded["bookinfomanager"]:terminateBackgroundJobs() end)
    pcall(function() require("cwajob").stop() end)
end

return Setup
