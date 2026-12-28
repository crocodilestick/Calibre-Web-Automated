-- Waiting for a pairing code while the connection comes and goes.
-- luajit koreader/tests/cwapairing_spec.lua koreader/plugins/cwasync.koplugin
package.path = (arg[1] or "koreader/plugins/cwasync.koplugin") .. "/?.lua;" .. package.path

local function eq(got, want, what)
    if got ~= want then error((what or "") .. ": got " .. tostring(got) .. ", want " .. tostring(want), 2) end
end
local function mod(name, value) package.preload[name] = function() return value end end
local widget = { new = function(_, o) return o end }
widget.extend = widget.new
-- Everything main.lua only loads and this spec never calls.
table.insert(package.loaders, 2, function(name)
    if not package.preload[name] and (name:find("/", 1, true) or name:find("^cwa") or name == "device") then
        return function() return widget end
    end
end)
mod("docsettings", {}); mod("luasettings", {}); mod("datastorage", {}); mod("random", {})
G_reader_settings = { hasNot = function() return false end, readSetting = function() return {} end }
local shown, task, wifi_asked, answer = {}, nil, 0, { 202, {} }
local last
local restarted = 0
local connected = true
mod("gettext", setmetatable({}, { __call = function(_, s) return s end }))
mod("logger", { warn = function() end, err = function() end, info = function() end })
mod("ffi/util", { template = function(s) return s end })
mod("ui/uimanager", { show = function(_, w) last = w; table.insert(shown, w.text or w.title) end, close = function() end,
    scheduleIn = function(_, _, f) task = f end, unschedule = function() end,
    restartKOReader = function() restarted = restarted + 1 end })
mod("device", { canRestart = function() return true end, model = "Kobo", screen = { getWidth = function() return 1 end } })
mod("cwadress", { ask = function(o) o.text = o.title .. "\n\n" .. o.text; require("ui/uimanager"):show(o) end,
    code = function(o) eq(o.address, "u"); eq(o.code, "ABCD"); return o end })
mod("ui/network/manager", { isConnected = function() return connected end,
    runWhenConnected = function(_, go) if connected then go() else wifi_asked = wifi_asked + 1 end end })
mod("cwaclient", { normalise_server = function(url) return url end, error_message = function() return "no" end, post = function() return answer[1], answer[2] end })

local auto, wifi_setting = false, true
local stopped, metadata, sends, looks = 0, 0, {}, 0
mod("cwatimes", { attach = function() end, soon = function(_, s) table.insert(sends, s) end, isOn = function() return true end })
mod("cwaupdate", { attach = function() end, auto = function() looks = looks + 1 end })
mod("cwasetup", { stop_cover_readers = function() stopped = stopped + 1 end, progress_sync = function() end, repair = function() end,
    send_metadata = function(_, server) eq(server, "http://h"); metadata = metadata + 1 end, opds_catalog = function() end,
    auto_progress = function() return auto, wifi_setting end, turn_on_auto_progress = function() auto = true end })

local CWA = require("main")
local function poll(times) for _ = 1, times do task() end end
CWA:showCode("http://h", { approve_url = "u", code = "ABCD", poll_token = "t" })
poll(3); eq(#shown, 1, "only the code while waiting")
connected, answer = false, { nil, "timeout" }
poll(2); eq(#shown, 1, "a dropped request or two stays quiet")
poll(5); eq(#shown, 2, "said once"); assert(shown[2]:find("can't be reached", 1, true)); eq(wifi_asked, 1)
connected, answer = true, { 202, {} }
poll(1); answer = { nil, "timeout" }
poll(3); eq(#shown, 3, "a new outage is told again"); eq(wifi_asked, 1, "Wi-Fi is on, so nothing to turn on")
answer = { 410, {} }
poll(1); eq(CWA.waiting, nil)
-- Paired: the place only syncs by itself once KOReader may do so, so that is asked first.
CWA.settings, CWA.save = {}, function() end
CWA:finish("http://h", { username = "reader" })
assert(last.text:find("place in sync?", 1, true)); assert(last.text:find("switch Wi-Fi on", 1, true))
last.cancel_callback(); assert(last.text:find("^Paired as")); eq(auto, false)
wifi_setting = false
CWA:finish("http://h", { username = "reader" }); eq(last.text:find("switch Wi-Fi on", 1, true), nil)
last.ok_callback(); assert(last.text:find("^Paired as")); eq(auto, true)
CWA:finish("http://h", { username = "reader" }); assert(last.text:find("^Paired as"), "not asked when it is on")
eq(CWA.settings.first_sync, true); eq(metadata, 3); eq(CWA.settings.sends_metadata, true)
local begun = 0
CWA.library = { autoSync = function() begun = begun + 1 end }; last.cancel_callback(); eq(begun, 1, "without the restart the library starts now"); CWA.library = nil
-- From the set-up question: all was said there.
auto, wifi_setting, connected = false, true, true; eq(CWA:changesWifi(), true)
local count = #shown
answer = { 201, { approve_url = "u", code = "ABCD", poll_token = "t" } }; CWA:pairWith("http://h"); eq(#shown, count + 1)
answer = { 200, { username = "reader", sync_password = "s" } }; poll(1)
eq(#shown, count + 1); eq(auto, true); eq(restarted, 1); eq(stopped, 1, "no cover reader left behind")
answer = { 500, {} }; CWA:pairWith("http://h"); local asked = 0
CWA.askServer = function() asked = asked + 1 end; last.dismiss_callback(); eq(asked, 1, "another address")
-- A library that can't start leaves the rest of the plugin alone.
local library = { attach = function() error("KOReader changed") end, menu = function() return { text = "library" } end }
package.loaded["cwalibrarysync"] = library
local function start()
    local plugin = setmetatable({ ui = { menu = { registerToMainMenu = function() end }, document = {} } }, { __index = CWA })
    plugin:init()
    local menu = {}
    plugin:addToMainMenu(menu)
    return plugin, menu.cwa_pairing.sub_item_table_func()
end
local plugin, items = start(); eq(plugin.library, nil); eq(#items, 8); eq(#items[5].sub_item_table, 2); eq(#sends, 0, "a book is open")
library.attach = function() end
plugin, items = start(); eq(plugin.library, library); eq(items[3].text, "library")
-- What goes on by itself: in the file browser at once, and whenever Wi-Fi comes back
do
    local later = {}
    require("ui/uimanager").scheduleIn = function(_, seconds, f) later[seconds] = f end
    local asked_for = G_reader_settings.readSetting
    G_reader_settings.readSetting = function(_, key) return key == "cwasync" and { paired = "x", server = "http://h" } or {} end
    metadata = 0; plugin.init = nil; plugin.ui.document, plugin.library = nil, nil; plugin:init()
    eq(metadata, 1, "a device paired earlier gets it too"); plugin:init(); eq(metadata, 2)
    plugin.settings.sends_metadata = true; G_reader_settings.readSetting = function(_, key) return key == "cwasync" and plugin.settings or {} end
    plugin:init(); eq(metadata, 2, "once: turned off afterwards, it stays off")
    eq(sends[#sends], 5); later[30](); eq(looks, 1)
    require("ui/uimanager").nextTick = function() end; plugin.ui.document = {}; plugin.settings.paired = nil; plugin:onNetworkConnected(); eq(sends[#sends], 20)
    plugin.library = nil; plugin:onCloseDocument(); eq(sends[#sends], 3); G_reader_settings.readSetting = asked_for
end
-- More highlights than CWA takes in one request
local H = dofile((arg[1] or "koreader/plugins/cwasync.koplugin") .. "/cwahighlights.lua")
for name, f in pairs(H) do require("cwahighlights")[name] = f end
require("cwasetup").account = function() end
local sizes, fails, many, state = {}, false, {}, H.new_state()
require("cwaclient").post = function(_, _, payload)
    if fails and #sizes == 1 then return nil, "timeout" end
    table.insert(sizes, #payload.ops)
    local results = {}
    for i, op in ipairs(payload.ops) do results[i] = { status = "created", annotation = { id = tonumber(op.pos0:match("%d+")) } } end
    return 200, { results = results }
end
for i = 1, 450 do many[i] = { datetime = "2026-12-24 10:00:00", drawer = "lighten", pos0 = "/body/" .. i, pos1 = "/body/" .. i } end
fails = true; eq(plugin:push("http://h", 1, many, state), false, "broken off")
sizes, fails = {}, false; eq(plugin:push("http://h", 1, many, state), true); eq(table.concat(sizes, ","), "200,50", "goes on from there")
eq(state.map["2026-12-24 10:00:00|/body/450"].id, 450); sizes = {}; plugin:push("http://h", 1, many, state); eq(#sizes, 0)
print("all pairing tests passed")
