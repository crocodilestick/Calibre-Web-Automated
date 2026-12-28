-- When reading times are sent, and what is remembered about it.
-- luajit koreader/tests/cwatimes_spec.lua koreader/plugins/cwasync.koplugin
package.path = (arg[1] or "koreader/plugins/cwasync.koplugin") .. "/?.lua;" .. package.path
local ROOT = (os.getenv("CWASYNC_SPEC_DIR") or "/tmp") .. "/times-spec-" .. os.time()
os.execute("mkdir -p '" .. ROOT .. "'")
local function eq(got, want, what)
    if got ~= want then error((what or "") .. ": got " .. tostring(got) .. ", want " .. tostring(want), 2) end
end
local function mod(name, value) package.preload[name] = function() return value end end
local function read(path) local f = io.open(path, "rb") if not f then return nil end local t = f:read("*a") f:close() return t end
local function write(path, text) local f = assert(io.open(path, "wb")) f:write(text) f:close() end

local FILE = ROOT .. "/statistics.sqlite3"
local shown, scheduled, connected, reader = {}, {}, true, { statistics = { is_enabled = true } }
local mtime, clock = 1, 1000000
os.time = function() return clock end
G_reader_settings = { readSetting = function(_, key) return reader[key] end }
mod("gettext", setmetatable({}, { __call = function(_, s) return s end }))
mod("logger", { warn = function() end, info = function() end })
mod("datastorage", { getSettingsDir = function() return ROOT end })
mod("ui/widget/infomessage", { new = function(_, o) return o end })
mod("ui/network/manager", { isConnected = function() return connected end, runWhenConnected = function(_, go) go() end })
mod("ui/uimanager", { show = function(_, w) table.insert(shown, w.text) end, unschedule = function(_, f) scheduled[f] = nil end,
    scheduleIn = function(_, seconds, f) scheduled[f] = seconds end })
mod("json", { encode = function(t) return t end, decode = setmetatable({ simple = {} }, { __call = function(_, t) return t end }) })
mod("libs/libkoreader-lfs", { attributes = function(path, key)
    local text = read(path)
    return text and ({ mode = "file", size = #text, modification = mtime })[key] end })
-- KOReader's subprocess: what the task returned is there at the second look.
local finished, results, killed, copy_error = false, nil, nil, nil
mod("ffi/util", { template = function(s, a) return (s:gsub("%%1", tostring(a))) end,
    copyFile = function(from, to) if copy_error then return copy_error end write(to, read(from)) end,
    runInSubProcess = function(task, with_pipe) eq(with_pipe, true); finished = false; task(1, "fd"); return 77, "fd" end,
    writeToFD = function(fd, data, close) eq(fd, "fd"); eq(close, true); results = data end,
    isSubProcessDone = function(pid) eq(pid, 77); local was = finished; finished = true; return was end,
    readAllFromFD = function(fd) eq(fd, "fd"); return results end,
    terminateSubProcess = function(pid) killed = pid end })
local uploads, answer = {}, { 204 }
mod("cwaclient", { upload = function(server, path, auth, source)
    table.insert(uploads, server .. path .. " " .. auth.username .. " " .. read(source)); return answer[1], answer[2] end })

local Times, Job = require("cwatimes"), require("cwajob")
local saves, account = 0, { username = "reader", userkey = "k" }
local plugin = { ui = {}, settings = { server = "http://h", paired = "x" }, auth = function() return account end, save = function() saves = saves + 1 end }
Times:attach(plugin)
--- Let everything that is due happen.
local function settle()
    for _ = 1, 20 do
        local due = scheduled; scheduled = {}
        if not next(due) then return end
        for f in pairs(due) do f() end
    end
end
local function closing() Times:soon(3); settle() end

closing(); eq(#uploads, 0, "no statistics yet"); Times:now(); eq(shown[1], "KOReader hasn't noted any reading times yet.")
write(FILE, "pages"); closing(); eq(#uploads, 1)
eq(uploads[1], "http://h/kosync/statistics/KOReader/statistics.sqlite3 reader pages"); eq(read(FILE .. ".cwa"), nil, "no copy left"); eq(read(FILE), "pages")
eq(plugin.settings.times_sent.stamp, "1:5"); eq(#shown, 1, "quietly")
closing(); eq(#uploads, 1, "nothing new")
mtime = 2; Times:soon(3); Times:soon(5); settle(); eq(#uploads, 2, "once for two reasons to look")

-- Not sent
local function silent(what) mtime = mtime + 1; closing(); eq(#uploads, 2, what) end
connected = false; silent("no Wi-Fi"); connected = true
plugin.settings.reading_times = false; silent("turned off"); eq(Times:isOn(), false); plugin.settings.reading_times = nil
reader.statistics.is_enabled = false; silent("KOReader keeps none"); Times:now(); assert(shown[2]:find("are off", 1, true)); reader.statistics = nil
reader.plugins_disabled = { statistics = true }; silent("plugin off"); reader.plugins_disabled = nil
plugin.settings.paired = nil; silent("not paired"); plugin.settings.paired = "x"
plugin.ui.document = {}; silent("a book stays open"); clock = clock + 1801; closing(); eq(#uploads, 3); plugin.ui.document = nil
copy_error = "full"; mtime = mtime + 1; closing(); eq(#uploads, 3); Times:now(); eq(shown[3], "Could not send your reading times: full"); copy_error = nil

-- Lost on the way: again at the next chance. Refused: not before six hours are over.
local before = plugin.settings.times_sent.stamp
answer = { nil, "timeout" }; closing(); eq(#uploads, 4); eq(plugin.settings.times_sent.stamp, before); closing(); eq(#uploads, 5)
answer = { 502 }; closing(); closing(); eq(#uploads, 7, "a server that restarts")
answer = { 413 }; closing(); closing(); eq(#uploads, 8); Times:now(); settle(); eq(#uploads, 9, "but when asked"); assert(shown[#shown]:find("too large", 1, true))
answer = { 204 }; clock = clock + 6 * 3600; closing(); eq(#uploads, 10); eq(plugin.settings.times_sent.refused, nil)
Times:now(); settle(); eq(shown[#shown], "Reading times sent. They are under My reading in CWA.")

-- Paired with another account while the last send was on its way
mtime = mtime + 1; plugin.settings.times_sent = nil; Times:soon(1)
for f in pairs(scheduled) do scheduled = {}; f() end
account = { username = "other", userkey = "k2" }; settle(); eq(plugin.settings.times_sent, nil); closing(); assert(plugin.settings.times_sent.stamp)

-- One at a time, and never without end
mtime = mtime + 1; require("ffi/util").isSubProcessDone = function() return killed ~= nil end
Times:soon(1); for f in pairs(scheduled) do scheduled = {}; f() end
eq(Job.running.times, 77); eq(Times:send(), false)
for _ = 1, 700 do local due = scheduled; scheduled = {}; for f in pairs(due) do f() end end
eq(killed, 77); eq(Job.running.times, nil); eq(next(scheduled), nil)
print("all reading time tests passed")
