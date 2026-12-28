--[[--
Work in the background, with nothing on the screen and nothing a tap can stop. For what a tap may
stop there is cwacard.lua.
--]]

local JSON = require("json")
local UIManager = require("ui/uimanager")
local ffiutil = require("ffi/util")
local logger = require("logger")

local EVERY = 1 -- seconds between two looks at whether it is done
local LONGEST = 10 * 60 -- seconds before it is stopped

local Job = { running = {} }

--- Run ``task`` in a subprocess, one of each name at a time, then ``done`` here with the table it
-- returned, or nil if it broke off. Returns whether it started.
function Job.run(name, task, done)
    if Job.running[name] then return false end
    local pid, fd = ffiutil.runInSubProcess(function(_pid, write_fd)
        local ok, result = pcall(task)
        if not ok then logger.warn("CWA:", name, "broke off", result) end
        ffiutil.writeToFD(write_fd, ok and JSON.encode(result) or "", true)
    end, true)
    if not pid then
        logger.warn("CWA: could not start", name, fd)
        return false
    end
    Job.running[name] = pid
    local looks = 0
    local function look()
        looks = looks + 1
        if not ffiutil.isSubProcessDone(pid) then
            if looks == LONGEST then ffiutil.terminateSubProcess(pid) end
            UIManager:scheduleIn(EVERY, look)
            return
        end
        Job.running[name] = nil
        local ok, result = pcall(JSON.decode, ffiutil.readAllFromFD(fd), JSON.decode.simple)
        done(ok and type(result) == "table" and result or nil)
    end
    UIManager:scheduleIn(EVERY, look)
    return true
end

--- Before KOReader restarts: the next one has no use for them, and a small Kindle no room.
function Job.stop()
    for _name, pid in pairs(Job.running) do ffiutil.terminateSubProcess(pid) end
end

return Job
