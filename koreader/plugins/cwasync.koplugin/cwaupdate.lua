--[[--
Keeps this plugin up to date from the CWA server it is paired with, so that a new version needs no
cable. CWA lists the files of its own copy with their checksums; what differs is fetched into a
folder beside the plugin's, the rest is copied there, and only a complete and checked folder takes
the plugin's place. Nothing is replaced before the user says so.

Other people's plugins from CWA's download (Bookshelf, Bookends, ZenOS) have updaters of their own.
--]]

local InfoMessage = require("ui/widget/infomessage")
local NetworkMgr = require("ui/network/manager")
local Trapper = require("ui/trapper")
local UIManager = require("ui/uimanager")
local Device = require("device")
local ffiutil = require("ffi/util")
local json = require("json")
local lfs = require("libs/libkoreader-lfs")
local logger = require("logger")
local sha256 = require("ffi/sha2").sha256
local util = require("util")
local T = ffiutil.template
local _ = require("gettext")

local Card = require("cwacard")
local Client = require("cwaclient")
local Dress = require("cwadress")
local Job = require("cwajob")
local Setup = require("cwasetup")

local API = "/api/sync/v1/plugin"
local EVERY = 24 * 60 * 60 -- seconds between two looks for an update
local SETUP = "extras/setup.json" -- this device's own: never fetched

local Update = { plugin = nil }

--- Whether version ``a`` is higher than ``b``: 1, 0 or -1.
function Update.compare(a, b)
    local function parts(version)
        local out = {}
        for number in tostring(version):gmatch("%d+") do table.insert(out, tonumber(number)) end
        return out
    end
    local left, right = parts(a), parts(b)
    for i = 1, math.max(#left, #right) do
        local x, y = left[i] or 0, right[i] or 0
        if x ~= y then return x > y and 1 or -1 end
    end
    return 0
end

--- A place inside the plugin's folder and nowhere else.
function Update.safe_place(name)
    if type(name) ~= "string" or name == "" or name == SETUP or #name > 200 or name:find("[%c\\:]") or name:sub(-1) == "/" then
        return false
    end
    for part in (name .. "/"):gmatch("([^/]*)/") do
        if part == "" or part:sub(1, 1) == "." then return false end
    end
    return true
end

function Update.valid(list)
    if type(list) ~= "table" or type(list.version) ~= "string" or type(list.build) ~= "string" or type(list.files) ~= "table" then
        return false
    end
    local main = false
    for _i, entry in ipairs(list.files) do
        if type(entry) ~= "table" or not Update.safe_place(entry.name) or type(entry.sha256) ~= "string" then return false end
        main = main or entry.name == "main.lua"
    end
    return main
end

function Update:attach(plugin)
    self.plugin = plugin
    UIManager:scheduleIn(15, function() self:tidy() end)
end

--- The plugin's folder and two beside it: the new one while it is put together, the last one until
-- the new one runs. KOReader only loads folders ending in ".koplugin".
function Update:folders()
    local folder = self.plugin.path:gsub("/+$", "")
    local base = folder:gsub("%.koplugin$", "")
    return folder, base .. ".new", base .. ".old"
end

--- Remove what an update left: this version runs.
function Update:tidy()
    if self.busy then return end
    local _folder, new, old = self:folders()
    for _i, path in ipairs({ new, old }) do
        if lfs.attributes(path, "mode") == "directory" then ffiutil.purgeDir(path) end
    end
end

--- What CWA wrote about this device into the download: { server, parts, build }.
function Update:setup()
    local text = util.readFromFile(self.plugin.path .. "/" .. SETUP, "rb")
    local ok, found = pcall(json.decode, text or "")
    return ok and type(found) == "table" and found or {}
end

--- "?look=1" when the download had the look's files, which come along in the plugin's folder.
local function query(setup)
    for _i, part in ipairs(type(setup.parts) == "table" and setup.parts or {}) do
        if part == "look" then return "?look=1" end
    end
    return ""
end

--- Whether CWA's copy is one to offer: a higher version, or this one put together anew.
function Update:isNews(list)
    local order = Update.compare(list.version, self.plugin.version)
    if order ~= 0 then return order > 0 end
    local build = self:setup().build
    return build ~= nil and build ~= list.build
end

--- Ask the server in the background; ``done(list or nil, code, why)``.
function Update:look(done)
    local plugin = self.plugin
    local server, auth, path = plugin.settings.server, plugin:auth(), API .. query(self:setup())
    if not server or not auth then return false end
    return Job.run("update", function()
        local code, body = Client.get(server, path, auth)
        return { code = code, body = type(body) == "table" and body or nil, why = type(body) == "string" and body or nil }
    end, function(answer)
        local list = answer and answer.code == 200 and Update.valid(answer.body) and answer.body or nil
        done(list, answer and answer.code, answer and (answer.why or Client.error_message(answer.code, answer.body)))
    end)
end

--- Once a day in the file browser, while Wi-Fi is on anyway. Each version is offered once; after
-- "Not now" it is under Tools > CWA.
function Update:auto()
    local plugin = self.plugin
    local settings = plugin.settings
    if not settings.paired or settings.first_sync or plugin.ui.document or not NetworkMgr:isConnected() then return end
    local waited = os.time() - (settings.update_looked or 0)
    if waited >= 0 and waited < EVERY then return end
    self:look(function(list)
        plugin = self.plugin
        settings = plugin.settings
        settings.update_looked = os.time()
        plugin:save()
        -- With a book open the question can wait until tomorrow.
        if list and list.build ~= settings.update_offered and self:isNews(list) and not plugin.ui.document then
            settings.update_offered = list.build
            plugin:save()
            self:ask(list)
        end
    end)
end

local function tell(text, timeout)
    UIManager:show(InfoMessage:new{ text = text, timeout = timeout })
end

--- "Look for a plugin update".
function Update:now()
    NetworkMgr:runWhenConnected(function()
        local started = self:look(function(list, code, why)
            if list and self:isNews(list) then return self:ask(list) end
            if list then return tell(T(_("The CWA plugin is up to date (%1)."), self.plugin.version), 5) end
            if code == 200 then return tell(_("CWA's answer arrived incomplete. Try again.")) end
            if code == 404 then return tell(_("This CWA server can't update the plugin over Wi-Fi yet. Update CWA.")) end
            tell(T(_("Could not look for an update: %1"), why or _("CWA doesn't answer.")))
        end)
        if started then tell(_("Looking for an update…"), 1) end
    end)
end

function Update:ask(list)
    local text = Update.compare(list.version, self.plugin.version) == 0
        and _("Your CWA server has a newer copy of the plugin.")
        or T(_("Your CWA server has version %1. This device has %2."), list.version, self.plugin.version)
    Dress.ask{
        title = _("Update the CWA plugin?"),
        text = text .. "\n\n" .. _("KOReader restarts afterwards. Your settings and books stay."),
        ok_text = _("Update"),
        cancel_text = _("Not now"),
        ok_callback = function() self:run(list) end,
    }
end

local function read(path) return util.readFromFile(path, "rb") end

--- In the subprocess: put the new folder together. Returns nil, or what went wrong.
function Update.gather(server, auth, list, look, folder, new)
    for _i, entry in ipairs(list.files) do
        local from, to = folder .. "/" .. entry.name, new .. "/" .. entry.name
        local made, why = util.makePath(to:match("^(.*)/"))
        if not made then return tostring(why) end
        local own = lfs.attributes(from, "mode") == "file" and read(from)
        if own and sha256(own) == entry.sha256 then
            local failed = ffiutil.copyFile(from, to)
            if failed then return tostring(failed) end
        else
            local code, body = Client.download(server, API .. "/file" .. (look == "" and "?" or look .. "&")
                                               .. "name=" .. Client.escape(entry.name), auth, to)
            if code ~= 200 then return code and Client.error_message(code, body) or tostring(body) end
        end
        if sha256(read(to) or "") ~= entry.sha256 then return T(_("%1 arrived damaged."), entry.name) end
        if entry.name:match("%.lua$") then
            local fine, wrong = loadfile(to)
            if not fine then return tostring(wrong) end
        end
    end
end

function Update:run(list)
    if self.busy then return end
    local plugin = self.plugin
    local server, auth = plugin.settings.server, plugin:auth()
    if not server or not auth then return tell(_("Pair with CWA first.")) end
    local folder, new, old = self:folders()
    local setup = self:setup()
    NetworkMgr:runWhenConnected(function()
        Trapper:wrap(function()
            self.busy = true
            if lfs.attributes(new, "mode") then ffiutil.purgeDir(new) end
            local done, problem = Card.run(function()
                return Update.gather(server, auth, list, query(setup), folder, new)
            end, { title = _("Updating the CWA plugin") })
            if done and not problem then problem = self:swap(list, setup, folder, new, old) end
            self.busy = false
            if not done or problem then
                if lfs.attributes(new, "mode") then ffiutil.purgeDir(new) end
                if problem then
                    logger.warn("CWA: the plugin was not updated:", problem)
                    tell(T(_("The plugin was not updated, the one you have goes on:\n%1"), problem))
                end
                return
            end
            logger.info("CWA: plugin updated to", list.version, list.build)
            if Device:canRestart() then
                Setup.stop_cover_readers()
                UIManager:restartKOReader()
            else
                tell(_("Updated. Close KOReader and open it again."))
            end
        end)
    end)
end

--- The new folder takes the plugin's place. Returns nil, or what went wrong with the old one back.
function Update:swap(list, setup, folder, new, old)
    -- A subprocess that was killed looks like one that had nothing to complain about.
    for _i, entry in ipairs(list.files) do
        if lfs.attributes(new .. "/" .. entry.name, "size") ~= entry.size then return _("The download broke off.") end
    end
    setup.build = list.build
    local made, why = util.makePath(new .. "/extras")
    if not made then return tostring(why) end
    local file, failed = io.open(new .. "/" .. SETUP, "wb")
    if not file then return tostring(failed) end
    local text = json.encode(setup)
    local written = file:write(text)
    local closed = file:close()
    if not written or not closed or read(new .. "/" .. SETUP) ~= text then return _("Is the storage full?") end
    if lfs.attributes(old, "mode") then ffiutil.purgeDir(old) end
    local moved, reason = os.rename(folder, old)
    if not moved then return tostring(reason) end
    moved, reason = os.rename(new, folder)
    if not moved then
        os.rename(old, folder)
        return tostring(reason)
    end
end

return Update
