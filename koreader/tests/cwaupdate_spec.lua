-- The plugin's own update, with real files: a whole new folder or the old one untouched.
-- luajit koreader/tests/cwaupdate_spec.lua koreader/plugins/cwasync.koplugin
package.path = (arg[1] or "koreader/plugins/cwasync.koplugin") .. "/?.lua;" .. package.path
local ROOT = (os.getenv("CWASYNC_SPEC_DIR") or "/tmp") .. "/update-spec-" .. os.time()
local HERE = ROOT .. "/plugins/cwasync.koplugin"
local function eq(got, want, what)
    if got ~= want then error((what or "") .. ": got " .. tostring(got) .. ", want " .. tostring(want), 2) end
end
local function sh(cmd) local p = io.popen(cmd) local t = p:read("*a") p:close() return (t:gsub("\n$", "")) end
local function read(path) local f = io.open(path, "rb") if not f then return nil end local t = f:read("*a") f:close() return t end
local function write(path, text) sh("mkdir -p \"$(dirname '" .. path .. "')\"") local f = assert(io.open(path, "wb")) f:write(text) f:close() end
local function mod(name, value) package.preload[name] = function() return value end end
local function hash(text) write(ROOT .. "/hash", text) return sh("sha256sum '" .. ROOT .. "/hash'"):match("^%x+") end

local shown, asked, later, restarted, job = {}, nil, {}, 0, nil
local connected, tapped = true, false
mod("gettext", setmetatable({}, { __call = function(_, s) return s end }))
mod("logger", { warn = function() end, info = function() end })
mod("ui/widget/infomessage", { new = function(_, o) return o end })
mod("ui/network/manager", { isConnected = function() return connected end, runWhenConnected = function(_, go) go() end })
mod("ui/trapper", { wrap = function(_, go) go() end })
mod("ui/uimanager", { show = function(_, w) table.insert(shown, w.text) end, scheduleIn = function(_, _, f) table.insert(later, f) end,
    restartKOReader = function() restarted = restarted + 1 end })
mod("device", { canRestart = function() return true end })
mod("json", { decode = function(text) return loadstring("return " .. text)() end,
    encode = function(t) return string.format("{ server = %q, parts = { %q }, build = %q }", t.server, t.parts[1], t.build) end })
mod("ffi/sha2", { sha256 = hash })
mod("util", { readFromFile = read, makePath = function(p) sh("mkdir -p '" .. p .. "'") return true end })
mod("libs/libkoreader-lfs", { attributes = function(path, key)
    local kind, size = sh("stat -c '%F|%s' '" .. path .. "' 2>/dev/null"):match("(.*)|(%d+)")
    return kind and ({ mode = kind == "directory" and "directory" or "file", size = tonumber(size) })[key] end })
mod("ffi/util", { template = function(s, ...) local a = { ... } return (s:gsub("%%(%d)", function(n) return tostring(a[tonumber(n)]) end)) end,
    copyFile = function(from, to) write(to, read(from)) end, purgeDir = function(p) assert(p:find(ROOT, 1, true) == 1); sh("rm -r '" .. p .. "'") end })
mod("cwacard", { run = function(task) if tapped then return false end return true, task() end })
mod("cwadress", { ask = function(o) asked = o end })
mod("cwasetup", { stop_cover_readers = function() end })
mod("cwajob", { run = function(name, task, done) eq(name, "update"); job = function() done(task()) end return true end })

-- A CWA server
local files, list, code, fetched, broken = {}, nil, 200, {}, nil
mod("cwaclient", { escape = function(s) return s end, error_message = function(c) return "Server answered " .. tostring(c) end,
    get = function(server, path, auth) eq(server .. path, "http://h/api/sync/v1/plugin?look=1"); eq(auth.userkey, "k") return code, code == 200 and list or nil end,
    download = function(_, path, _, to)
        local name = path:match("^/api/sync/v1/plugin/file%?look=1&name=(.*)$")
        table.insert(fetched, name)
        if broken then return broken(name, to) end
        write(to, files[name]) return 200 end })
local function publish(version, change)
    for name, text in pairs(change) do files[name] = text or nil end
    list = { version = version, files = {} }
    local all = ""
    for name, text in pairs(files) do table.insert(list.files, { name = name, size = #text, sha256 = hash(text) }) end
    table.sort(list.files, function(a, b) return a.name < b.name end)
    for _, f in ipairs(list.files) do all = all .. f.name .. f.sha256 end
    list.build = hash(all)
end
publish("2.3.0", { ["main.lua"] = "return 1", ["icons/a b.svg"] = "<svg/>", ["extras/fonts/x.ttf"] = "font", ["gone.lua"] = "return 2" })
for name, text in pairs(files) do write(HERE .. "/" .. name, text) end
write(HERE .. "/extras/setup.json", '{ server = "http://mine", parts = { "look" }, build = "' .. list.build .. '" }')

local Update = require("cwaupdate")
eq(Update.compare("2.10.0", "2.9.9"), 1); eq(Update.compare("2.3", "2.3.0"), 0); eq(Update.compare("2.2.9", "2.3.0"), -1)
for _, bad in ipairs({ "../x.lua", "/x.lua", "a//b", "a/../b", "a/", "", ".hidden", "a\\b", "extras/setup.json", "a\nb" }) do assert(not Update.safe_place(bad), bad) end
assert(Update.safe_place("kindle/Calibre-Web Automated.sh")); assert(not Update.valid({ version = "3", build = "x", files = { { name = "x.lua", sha256 = "1" } } }), "no main.lua")

local plugin = { path = HERE, version = "2.3.0", ui = {}, settings = { server = "http://h", paired = "x" }, saved = 0,
    auth = function() return { username = "reader", userkey = "k" } end, save = function(self) self.saved = self.saved + 1 end }
Update:attach(plugin)
local function look() asked, job = nil, nil; Update:now(); job() end
look(); eq(asked, nil); eq(shown[#shown], "The CWA plugin is up to date (2.3.0).")
code = 404; look(); assert(shown[#shown]:find("Update CWA", 1, true)); code = 200
local fine = list; list = { version = "9" }; look(); eq(asked, nil); assert(shown[#shown]:find("incomplete", 1, true)); list = fine

-- A new version: only what changed is fetched, what is gone goes, this device's own file stays
publish("2.4.0", { ["main.lua"] = "return 3", ["new/deep.lua"] = "return 4", ["gone.lua"] = false })
look(); assert(asked.text:find("version 2.4.0. This device has 2.3.0", 1, true), asked.text)
local function untouched(what)
    eq(read(HERE .. "/main.lua"), "return 1", what); eq(read(HERE .. "/gone.lua"), "return 2", what); eq(restarted, 0, what)
    eq(read(ROOT .. "/plugins/cwasync.new/main.lua"), nil, what)
end
tapped = true; local said = #shown; asked.ok_callback(); untouched("stopped by a tap"); eq(#shown, said, "says nothing"); tapped = false
broken = function() return nil, "timeout" end; asked.ok_callback(); untouched("no connection"); assert(shown[#shown]:find("timeout", 1, true))
broken = function(_, to) write(to, "return 0") return 200 end; asked.ok_callback(); untouched("another file"); assert(shown[#shown]:find("damaged", 1, true))
broken = nil; local rename = os.rename
os.rename = function(from, to) if from:find("%.new$") then return nil, "no" end return rename(from, to) end
asked.ok_callback(); untouched("could not take its place"); os.rename = rename
local Card = require("cwacard"); local run = Card.run
Card.run = function() return true end; asked.ok_callback(); untouched("the subprocess was killed"); Card.run = run
fetched = {}; asked.ok_callback()
eq(restarted, 1); eq(table.concat(fetched, ","), "main.lua,new/deep.lua"); eq(read(HERE .. "/main.lua"), "return 3"); eq(read(HERE .. "/gone.lua"), nil)
eq(read(HERE .. "/icons/a b.svg"), "<svg/>"); eq(Update:setup().server, "http://mine"); eq(Update:setup().build, list.build)
eq(read(ROOT .. "/plugins/cwasync.old/main.lua"), "return 1", "kept until the new one runs")

-- After the restart
plugin.version = "2.4.0"; Update:tidy(); eq(sh("ls '" .. ROOT .. "/plugins'"), "cwasync.koplugin"); look(); eq(asked, nil)
-- A file that isn't Lua never gets in
publish("2.5.0", { ["main.lua"] = "return return" }); look(); asked.ok_callback(); eq(read(HERE .. "/main.lua"), "return 3"); eq(restarted, 1)
-- The same version put together anew; an older server
publish("2.4.0", { ["main.lua"] = "return 5" }); look(); assert(asked.text:find("newer copy", 1, true))
publish("2.3.9", {}); look(); eq(asked, nil)

-- By itself: once a day, each build once, never over a book
local function auto() asked, job = nil, nil; Update:auto(); if job then job() end end
publish("2.6.0", {}); connected = false; auto(); eq(job, nil); connected = true
plugin.ui.document = {}; auto(); eq(job, nil); plugin.ui.document = nil
plugin.settings.first_sync = true; auto(); eq(job, nil, "the library comes first"); plugin.settings.first_sync = nil
said = #shown; auto(); assert(asked); auto(); eq(job, nil, "not again today"); plugin.settings.update_looked = 0; auto(); assert(job); eq(asked, nil, "asked already")
publish("2.6.1", { ["main.lua"] = "return 6" }); plugin.settings.update_looked = 0; auto(); assert(asked)
code = 503; plugin.settings.update_looked = 0; auto(); eq(asked, nil); eq(#shown, said, "quietly")
print("all update tests passed")
