--[[--
Sends KOReader's reading times to CWA, where they fill "My reading".

KOReader's Reading statistics keep every page turned in one database, statistics.sqlite3. Its own
cloud sync can hand that to CWA too (/kosync/statistics), but only after a WebDAV address, a folder
and a profile were set up by hand, and it takes one cloud storage at most. So this sends a copy of
the file to the same place, and leaves the cloud sync and whatever the user keeps in it alone. It
goes one way: nothing here ever writes to KOReader's statistics.

CWA keeps one file for each device and takes from it what it doesn't have yet, so sending the
whole history again costs nothing but the transfer.
--]]

local DataStorage = require("datastorage")
local InfoMessage = require("ui/widget/infomessage")
local NetworkMgr = require("ui/network/manager")
local UIManager = require("ui/uimanager")
local ffiutil = require("ffi/util")
local lfs = require("libs/libkoreader-lfs")
local logger = require("logger")
local T = ffiutil.template
local _ = require("gettext")

local Client = require("cwaclient")
local Job = require("cwajob")

local PATH = "/kosync/statistics/KOReader/statistics.sqlite3"
local OPEN_EVERY = 30 * 60 -- seconds between two sends while a book stays open
local REFUSED_WAIT = 6 * 60 * 60 -- seconds before trying again what the server refused

local Times = { plugin = nil }

function Times:attach(plugin)
    self.plugin = plugin
end

local function file()
    return DataStorage:getSettingsDir() .. "/statistics.sqlite3"
end

--- Changes whenever KOReader writes to the file, or nil without one.
local function stamp()
    local path = file()
    if lfs.attributes(path, "mode") ~= "file" then return nil end
    return lfs.attributes(path, "modification") .. ":" .. lfs.attributes(path, "size")
end

--- Whether KOReader writes reading times down. Who turned that off wants none sent either.
local function kept()
    local off = G_reader_settings:readSetting("plugins_disabled")
    if type(off) == "table" and off.statistics then return false end
    local settings = G_reader_settings:readSetting("statistics")
    return type(settings) ~= "table" or settings.is_enabled ~= false
end

function Times:isOn()
    return self.plugin.settings.reading_times ~= false
end

--- Look a little later whether there is something to send: KOReader's statistics write down the last
-- pages when a book closes, and may do so after this plugin heard of it.
function Times:soon(seconds)
    if not self.task then self.task = function() self:auto() end end
    UIManager:unschedule(self.task)
    UIManager:scheduleIn(seconds, self.task)
end

--- Send what is new, if Wi-Fi is on anyway. Shows nothing.
function Times:auto()
    local plugin = self.plugin
    local settings = plugin.settings
    if not settings.paired or not self:isOn() or not kept() or not NetworkMgr:isConnected() then return end
    local last, now = settings.times_sent or {}, stamp()
    if not now or now == last.stamp then return end
    local waited = os.time() - (last.tried or 0)
    if waited >= 0 and waited < (last.refused and REFUSED_WAIT or plugin.ui.document and OPEN_EVERY or 0) then return end
    self:send()
end

local function tell(text, timeout)
    UIManager:show(InfoMessage:new{ text = text, timeout = timeout })
end

--- "Send reading times now".
function Times:now()
    if not kept() then
        return tell(_("KOReader's reading statistics are off. Turn them on under Tools > Reading statistics > Settings."))
    end
    if not stamp() then return tell(_("KOReader hasn't noted any reading times yet.")) end
    NetworkMgr:runWhenConnected(function()
        local started = self:send(function(sent, why)
            if sent then return tell(_("Reading times sent. They are under My reading in CWA."), 5) end
            tell(T(_("Could not send your reading times: %1"), why))
        end)
        if started then tell(_("Sending your reading times…"), 2) end
    end)
end

local function reason(answer)
    if not answer then return _("The transfer broke off.") end
    if not answer.code then return tostring(answer.why) end
    if answer.code == 401 then return _("CWA no longer accepts this device. Pair it again.") end
    if answer.code == 403 then return _("KOReader sync is turned off on this server.") end
    if answer.code == 404 or answer.code == 405 then return _("This CWA server doesn't take reading times yet. Update CWA.") end
    if answer.code == 413 then return _("The file is too large for the server, or for a proxy in front of it.") end
    return "Server answered " .. tostring(answer.code)
end

function Times:send(tell_result)
    local plugin = self.plugin
    local server, auth, now = plugin.settings.server, plugin:auth(), stamp()
    if Job.running.times then return false end
    if not server or not auth then
        if tell_result then tell_result(false, _("Pair with CWA first.")) end
        return false
    end
    -- A copy, made here and not in the background: KOReader can't write to the file meanwhile.
    local copy = file() .. ".cwa"
    local failed = ffiutil.copyFile(file(), copy)
    if failed then
        os.remove(copy)
        logger.warn("CWA: could not copy the reading times", failed)
        if tell_result then tell_result(false, tostring(failed)) end
        return false
    end
    local started = Job.run("times", function()
        local code, why = Client.upload(server, PATH, auth, copy)
        return { code = code, why = why }
    end, function(answer)
        os.remove(copy)
        local code = answer and answer.code
        local sent = code ~= nil and code >= 200 and code < 300
        plugin = self.plugin -- KOReader may have made a new one, and the user paired it with another account
        if plugin.settings.server == server and (plugin:auth() or {}).userkey == auth.userkey then
            local last = plugin.settings.times_sent or {}
            plugin.settings.times_sent = { stamp = sent and now or last.stamp, tried = os.time(),
                                           refused = code ~= nil and code >= 400 and code < 500 or nil }
            plugin:save()
        end
        if not sent then logger.warn("CWA: reading times not sent:", reason(answer)) end
        if tell_result then tell_result(sent, not sent and reason(answer) or nil) end
    end)
    if not started then os.remove(copy) end
    return started
end

return Times
