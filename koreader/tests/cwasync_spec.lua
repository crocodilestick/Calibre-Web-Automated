SETTINGS_DIR = os.getenv("CWASYNC_SPEC_DIR") or "/tmp"
-- Unit tests for cwasync.koplugin pieces that need no device. Run: luajit koreader/tests/cwasync_spec.lua koreader/plugins/cwasync.koplugin
package.path = arg[1] .. "/?.lua;" .. package.path
local saved = {}
package.preload["datastorage"] = function() return { getSettingsDir = function() return SETTINGS_DIR end } end
package.preload["luasettings"] = function()
  local L = {}
  function L:open(path) local o = { path = path, file = path, data = saved[path] or {} }
    function o:readSetting(k, d) if self.data[k] == nil and d ~= nil then self.data[k] = d end return self.data[k] end
    function o:saveSetting(k, v) self.data[k] = v end
    function o:flush() saved[self.path] = self.data; self.flushed = true end
    function o:purge() saved[self.path] = nil end
    return o end
  return L end
local seamless = true
package.preload["device"] = function() return { hasSeamlessWifiToggle = function() return seamless end } end
local reader = { last_migration_date = 20260804 }
local reader_flushed = 0
G_reader_settings = { readSetting = function(_, k) return reader[k] end, saveSetting = function(_, k, v) reader[k] = v end,
                      flush = function() reader_flushed = reader_flushed + 1 end }
package.preload["logger"] = function() return { info = function() end, warn = function() end } end
package.preload["ffi/sha2"] = function() return { md5 = function(s) return "md5:" .. s end } end
for _, m in ipairs({"json","socket.http","ltn12","socket","socketutil"}) do package.preload[m] = function() return {} end end
local Client = require("cwaclient")
local Setup = require("cwasetup")
local function eq(a, b, msg) if a ~= b then error((msg or "") .. ": " .. tostring(a) .. " ~= " .. tostring(b), 2) end end
eq(Client.normalise_server(" books.example.com/ "), "http://books.example.com", "bare host")
eq(Client.normalise_server("https://b.example.com/kosync"), "https://b.example.com", "kosync")
eq(Client.normalise_server("http://192.168.1.10:5173/app/"), "http://192.168.1.10:5173", "app")
eq(Client.normalise_server("https://x.org/cwa/opds"), "https://x.org/cwa", "sub path")
eq(Client.normalise_server("   "), nil, "empty")
-- live plugins
local flushed = 0
local ui = { kosync = { settings = { auto_sync = true }, settings_obj = { flush = function() flushed = flushed + 1 end } },
             opds = { servers = { { title = "Project Gutenberg", url = "https://gutenberg.org/ebooks.opds/" } },
                      settings = { flush = function() flushed = flushed + 1 end }, loadSettings = function() end } }
Setup.progress_sync(ui, "http://h:1", "/kosync", "reader", "pw")
eq(ui.kosync.settings.custom_server, "http://h:1/kosync"); eq(ui.kosync.settings.userkey, "md5:pw"); eq(ui.kosync.settings.auto_sync, true)
eq(ui.kosync.updated, true)
Setup.opds_catalog(ui, "http://h:1", "/opds", "reader", "pw")
eq(#ui.opds.servers, 2); eq(ui.opds.servers[1].title, "CWA"); eq(ui.opds.servers[1].password, "pw"); eq(ui.opds.servers[2].title, "Project Gutenberg")
Setup.opds_catalog(ui, "http://h:1", "/opds", "reader", "pw2")
eq(#ui.opds.servers, 2, "no duplicate"); eq(ui.opds.servers[1].password, "pw2")
eq(flushed, 3)
-- A book's details go along only while Progress sync goes to this server
Setup.send_metadata(ui, "http://other"); eq(ui.kosync.settings.send_metadata, nil); Setup.send_metadata(ui, "http://h"); eq(ui.kosync.settings.send_metadata, nil)
Setup.send_metadata(ui, "http://h:1"); eq(ui.kosync.settings.send_metadata, true); eq(flushed, 4); Setup.send_metadata(ui, "http://h:1"); eq(flushed, 4)
-- The library and KOReader's catalog must not both fetch the Send to device shelf
table.insert(ui.opds.servers, { title = "Mine", url = "http://h:1/opds/send-to-device", sync = true, username = "reader" })
ui.opds.servers[2].sync = true; Setup.stop_catalog_sync(ui, "http://h:1")
eq(ui.opds.servers[3].sync, nil); eq(ui.opds.servers[3].username, "reader"); eq(ui.opds.servers[2].sync, true, "others go on"); eq(flushed, 5)
Setup.stop_catalog_sync(ui, "http://h:1"); eq(flushed, 5)
-- KOReader 2025.10 has the two names of the OPDS plugin the other way round
local old_flushed = 0
local old = { opds = { servers = {}, settings = { sync_dir = "/x" }, opds_settings = { flush = function() old_flushed = old_flushed + 1 end } } }
Setup.opds_catalog(old, "http://h:1", "/opds", "reader", "pw")
eq(old.opds.servers[1].title, "CWA"); eq(old_flushed, 1); eq(old.opds.updated, true)
old.opds.opds_settings = nil; Setup.opds_catalog(old, "http://h:1", "/opds", "reader", "pw3"); eq(old.opds.servers[1].password, "pw3", "saved when KOReader next does")
-- automatic Progress sync: KOReader wants to be allowed to turn Wi-Fi on first
local on, wifi = Setup.auto_progress({ kosync = { settings = { auto_sync = true } } }); eq(on, false); eq(wifi, true)
local quiet = { kosync = { settings = { auto_sync = false } } }
Setup.turn_on_auto_progress(quiet); eq(quiet.kosync.settings.auto_sync, true); eq(quiet.kosync.updated, true)
eq(reader.wifi_enable_action, "turn_on"); on, wifi = Setup.auto_progress(quiet); eq(on, true); eq(wifi, false)
seamless, reader = false, { last_migration_date = 20260804 }
on, wifi = Setup.auto_progress({ kosync = { settings = {} } }); eq(on, false); eq(wifi, false)
Setup.turn_on_auto_progress({ kosync = { settings = {} } }); eq(reader.wifi_enable_action, nil, "left alone where it isn't needed")
reader_flushed = 0
-- files, no live plugins
Setup.progress_sync({}, "https://s", nil, "u", "p")
local kosync_file = SETTINGS_DIR .. "/kosync.lua"
eq(saved[kosync_file].settings.custom_server, "https://s/kosync"); eq(saved[kosync_file].settings.sync_forward, 1, "or a fetched place is ignored")
eq(Setup.account({}).username, "u"); eq(reader.kosync, nil)
saved[kosync_file].settings.sync_forward = nil; Setup.repair({}); eq(saved[kosync_file].settings.sync_forward, 1); eq(Setup.account({}).userkey, "md5:p")
-- before KOReader 2026.07 the account lives among KOReader's own settings
reader, saved[kosync_file] = { last_migration_date = 20260406, kosync = { username = "old", auto_sync = true, sync_forward = 2 } }, nil
Setup.progress_sync({}, "https://s", nil, "u", "p")
eq(saved[kosync_file], nil); eq(reader.kosync.custom_server, "https://s/kosync"); eq(reader.kosync.auto_sync, true); eq(reader.kosync.sync_forward, 2)
eq(reader_flushed, 1); eq(Setup.account({}).username, "u")
reader.kosync = nil; eq(Setup.account({}), nil); Setup.progress_sync({}, "https://s", nil, "u", "p"); eq(Setup.account({}).userkey, "md5:p")
-- an account that earlier pairing left in the file nobody reads
reader.kosync = { username = "old", userkey = "k", custom_server = "http://old", auto_sync = true }
saved[kosync_file] = { settings = { custom_server = "https://s/kosync", username = "u2", userkey = "k2" } }
Setup.repair({}); eq(reader.kosync.username, "u2"); eq(reader.kosync.custom_server, "https://s/kosync"); eq(reader.kosync.auto_sync, true)
eq(saved[kosync_file], nil); Setup.progress_sync({}, "https://n", nil, "u3", "p"); Setup.repair({}); eq(reader.kosync.username, "u3", "mended only once")
Setup.opds_catalog(nil, "https://s", nil, "u", "p")
eq(saved[SETTINGS_DIR .. "/opds.lua"].servers[1].url, "https://s/opds")
-- Decoding: KOReader's json gives a truthy json.null unless decode.simple is asked for.
local JSON = require("json")
local NULL = function() end
JSON.decode = setmetatable({ simple = {} }, { __call = function(self, text, opts)
  local v = NULL; if opts == self.simple then v = nil end
  return { annotations = { { id = 1, deleted = v } } } end })
JSON.encode = function() return "{}" end
local ltn12, socket, http, su = require("ltn12"), require("socket"), require("socket.http"), require("socketutil")
ltn12.sink = { table = function(t) return t end }; ltn12.source = { string = function() end }
socket.skip = function(n, ...) return select(n + 1, ...) end
su.set_timeout = function() end; su.reset_timeout = function() end
http.request = function(req) table.insert(req.sink, '{"annotations":[{"id":1,"deleted":null}]}') return 1, 200, {}, "OK" end
local code, body = Client.get("http://h", "/x", nil)
eq(code, 200); eq(body.annotations[1].deleted, nil, "null decodes to nil")
print("all lua tests passed")
