-- Tests for the library on the device: the decisions (cwalibrary.lua), downloads (cwaclient.lua) and the
-- file work (cwalibrarysync.lua) with KOReader's screen, network and subprocess stood in for.
-- Run: luajit koreader/tests/cwalibrary_spec.lua koreader/plugins/cwasync.koplugin
package.path = arg[1] .. "/?.lua;" .. package.path
local ROOT = (os.getenv("CWASYNC_SPEC_DIR") or "/tmp") .. "/library-spec-" .. os.time()
os.execute("rm -rf '" .. ROOT .. "' && mkdir -p '" .. ROOT .. "'")

local function eq(a, b, msg)
  if a ~= b then error((msg or "") .. ": " .. tostring(a) .. " ~= " .. tostring(b), 2) end
end
local function read(path) local f = io.open(path, "rb") if not f then return nil end local t = f:read("*a") f:close() return t end
local function write(path, text) local f = assert(io.open(path, "wb")) f:write(text) f:close() end
local function sh(cmd) local p = io.popen(cmd) local t = p:read("*a") p:close() return (t:gsub("\n$", "")) end

local L = require("cwalibrary")
local function placeholder(tag) return "PK\3\4" .. tag .. ("x"):rep(100) .. L.MARKER .. "PK\5\6" .. ("\0"):rep(18) end

-- Names and markers
assert(L.is_placeholder_tail(placeholder("a"))); assert(not L.is_placeholder_tail("PK\5\6")); assert(not L.is_placeholder_tail(L.MARKER))
assert(L.is_placeholder_tail("%" .. L.MARKER .. " {}\nxref\nstartxref\n9\n%%EOF\n")); assert(not L.is_placeholder_tail("startxref\n9\n%%EOF\n"))
eq(L.id_from_name("Dune - Frank Herbert [12].epub"), 12); eq(L.id_from_name("A [1] B [34].kepub.epub"), 34)
eq(L.id_from_name("Dune.epub"), nil); eq(L.id_from_name(nil), nil)
assert(L.safe_name("Dune [1].epub"))
for _, bad in ipairs({ "../x [1].epub", "a/b [1].epub", ".x [1].epub", "x.epub", "", "a\nb [1].epub", ("x"):rep(300) .. " [1].epub" }) do
  assert(not L.safe_name(bad), bad)
end
assert(not L.safe_name(nil))

-- What a sync fetches
local function plan(index, books, files)
  local ids = L.plan_sync(index, books, function(name) return files[name] end, {})
  return table.concat(ids, ",")
end
local function ph(name, version) return { name = name, version = version or "v1", state = "placeholder", size = 10 } end
eq(plan({ { 1, "v1" }, { 2, "v1" } }, {}, {}), "1,2", "first sync")
eq(plan({ { 1, "v1" }, { 2, "v2" } }, { ph("a"), ph("b") }, { a = 10, b = 10 }), "2", "a changed book only")
local books = { ph("a"), ph("b") }
eq(plan({ { 1, "v2" }, { 2, "v1" } }, books, { b = 10 }), "", "a deleted placeholder stays away")
eq(books[1].state, "hidden"); eq(plan({ { 1, "v3" } }, books, { b = 10 }), "", "for good")
eq(plan({ { 1, "v1" }, { 2, "v1" } }, { ph("a"), ph("b") }, {}), "1,2", "an emptied folder starts again")
books = { { name = "a", version = "v1", state = "downloaded", size = 99 }, ph("b") }
eq(plan({ { 1, "v2" }, { 2, "v1" } }, books, { a = 99, b = 10 }), "", "a download is never replaced")
eq(books[1].newer, "v2", "but can be updated"); plan({ { 1, "v1" } }, books, { a = 99, b = 10 }); eq(books[1].newer, nil)
local two = { { name = "a", version = "v1.1", state = "downloaded", size = 99 }, ph("b", "v1.1") }
eq(plan({ { 1, "v1.2" }, { 2, "v1.2" } }, two, { a = 99, b = 10 }), "2", "new-looking placeholders"); eq(two[1].newer, nil, "are no new book")
plan({ { 1, "v2.2" }, { 2, "v1.1" } }, two, { a = 99, b = 10 }); eq(two[1].newer, "v2.2")
eq(plan({ { 1, "v2" }, { 2, "v1" } }, books, { b = 10 }), "1", "a deleted download comes back as a placeholder")
books = { ph("a") }
eq(plan({ { 1, "v2" } }, books, { a = 5000 }), "", "someone else's file"); eq(books[1].state, "yours")
eq(plan({ { 1, "v2" } }, books, {}), "1", "their file is gone: a placeholder again")
eq(L.ending("A [1].kepub.epub"), "epub"); eq(L.ending("A [1].PDF"), "pdf"); eq(L.ending("A"), "")

assert(L.valid_index({ count = 1, books = { { 1, "v", "unread" } } })); assert(L.valid_index({ count = 0, books = {} }))
for _, bad in ipairs({ {}, { books = {} }, { count = 2, books = { { 1, "v" } } }, { count = 1, books = { { "1", "v" } } }, { count = 1, books = { 1 } } }) do
  assert(not L.valid_index(bad))
end
assert(not L.valid_index(nil)); eq(#L.batches({ 1, 2, 3, 4, 5 }, 2), 3); eq(#L.batches({}, 2), 0)

-- The sidecar after the swap
local XP = "/body/DocFragment[5]/body/p[2]/text().0"
local base = { book_id = 7, placeholder_md5 = "ph", md5 = "real", dom_version = 20260101, place = { progress = XP, percentage = 40 } }
local function after(data, change)
  local o = {} for k, v in pairs(base) do o[k] = v end for k, v in pairs(change or {}) do o[k] = v end
  return L.sidecar_after_swap(data, o)
end
local data, worth = after({ doc_path = "p" })
eq(worth, true); eq(data.last_xpointer, XP); eq(data.cre_dom_version, 20260101); eq(data.percent_finished, 0.4)
eq(data.partial_md5_checksum, "real"); eq(data.cwasync.book_id, 7); eq(data.doc_path, "p")
data, worth = after({ doc_path = "p" }, { place = false }); eq(worth, false, "an untouched book gets no sidecar"); eq(data.last_xpointer, nil)
data = after({ partial_md5_checksum = "ph", last_xpointer = "/body/old", doc_pages = 2, percent_finished = 1, summary = { status = "complete" } }, { place = false })
eq(data.last_xpointer, nil, "the placeholder's place goes"); eq(data.percent_finished, nil); eq(data.doc_pages, nil); eq(data.summary.status, "complete")
data = after({ last_xpointer = "/body/old", doc_pages = 2 }); eq(data.last_xpointer, XP, "no checksum: opened as a placeholder")
data = after({ partial_md5_checksum = "earlier", last_xpointer = "/body/mine", doc_pages = 300, annotations = { 1 }, cwasync = { map = { k = 1 } } })
eq(data.last_xpointer, "/body/mine", "an earlier download keeps its place"); eq(#data.annotations, 1); eq(data.cwasync.map.k, 1)
eq(data.partial_md5_checksum, "real"); eq(data.doc_pages, nil)
data = after({}, { paged = true, place = { progress = "12", percentage = 50 } }); eq(data.last_page, 12); eq(data.last_xpointer, nil)
data, worth = after({}, { dom_version = false }); eq(worth, false, "no place without a DOM version"); eq(data.last_xpointer, nil)
data, worth = after({}, { place = { progress = "nonsense" } }); eq(worth, false)

-- Read status, decided
local function step(server, device, status, here) return L.status_step(server, device, { status = status, here = here }) end
eq(L.device_status(nil), "unread"); eq(L.device_status({ status = "complete" }), "finished"); eq(L.device_status({ status = "abandoned" }), nil)
eq(step("unread", "unread"), nil); eq(step("finished", "unread"), "write"); eq(step("unread", "reading"), "send")
eq(step("finished", "reading"), "write", "opening a finished book doesn't undo it"); eq(step("reading", "finished"), "send")
eq(step("reading", "finished", "finished", "finished"), "write", "reading again, elsewhere")
eq(step("finished", "reading", "finished", "finished"), "send", "reading again, here")
eq(step("finished", "unread", "finished", "finished"), "write", "a deleted sidecar is no answer")
eq(step("unread", "finished", "finished", "finished"), nil, "KOReader can't show unread"); eq(step("unread", "finished", "unread", "finished"), nil)
eq(step("finished", nil), nil, "on hold stays here")

local progress = {}
eq(L.show_progress(progress, 40), true); eq(progress.percent_finished, 0.4); eq(L.show_progress(progress, 40.4), nil); eq(L.show_progress(progress, nil), nil)
eq(L.show_progress({ partial_md5_checksum = "real" }, 40), nil, "an earlier download keeps its own")

-- Collections, decided
local colls = { favorites = true, Mine = true }
local function collections(shelves, known, on_device)
  local out = {}
  for _, st in ipairs(L.plan_collections(shelves, known, function(id) return on_device[id] and "/b" .. id end, function(n) return colls[n] == true end)) do
    table.insert(out, table.concat(st, " "))
    if st[1] == "create" then colls[st[2]] = true elseif st[1] == "rename" then colls[st[2]] = nil colls[st[3]] = true elseif st[1] == "drop" then colls[st[2]] = nil end
  end
  return table.concat(out, "; ")
end
local known, here = {}, { true, true, true }
local function shelf(id, name, ...) return { id = id, name = name, books = { ... } } end
eq(collections({ shelf(1, "SF", 1, 2, 9), shelf(2, "Mine", 3), shelf(3, "Empty", 9) }, known, here),
  "create SF; add SF /b1; add SF /b2; create Mine (CWA); add Mine (CWA) /b3")
eq(collections({ shelf(1, "SF", 1, 2, 9), shelf(2, "Mine", 3) }, known, here), "", "nothing new; a book taken out here stays out")
eq(collections({ shelf(1, "SF", 2, 3), shelf(2, "Mine", 3) }, known, here), "add SF /b3; remove SF /b1")
eq(collections({ shelf(1, "Space", 2, 3), shelf(2, "Mine", 3) }, known, here), "rename SF Space")
colls["Mine (CWA)"] = nil
eq(collections({ shelf(1, "Space", 2, 3), shelf(2, "Mine", 3) }, known, here), "", "a collection deleted here stays away")
eq(collections({ shelf(2, "Mine", 3) }, known, here):sub(1, 7), "remove "); eq(colls.Space, nil); eq(known[1], nil); assert(colls.Mine)

assert(L.kobo_skips_hidden("[FeatureSettings]\nExcludeSyncFolders=(\\\\.(?!kobo|adobe).+|x)\n"))
assert(not L.kobo_skips_hidden("[FeatureSettings]\nExcludeSyncFolders=(calibre)\n")); assert(not L.kobo_skips_hidden(""))

-- KOReader, as far as the file work needs it
asked, answers = {}, {}
local shown, events, sidecars, opened, saved = {}, {}, {}, {}, {}
local stopped_by_user, last_subprocess = false, nil
local function mod(name, value) package.preload[name] = function() return value end end
mod("gettext", setmetatable({ ngettext = function(one, many, n) return n == 1 and one or many end }, { __call = function(_, s) return s end }))
mod("logger", { info = function() end, warn = function() end, err = function(...) print(...) end })
mod("datastorage", { getSettingsDir = function() return ROOT end, getFullDataDir = function() return ROOT end })
mod("device", { isKobo = function() return false end, home_dir = ROOT })
mod("luasettings", { open = function(_, path)
  local o = { data = saved[path] or {} } saved[path] = o.data
  function o:readSetting(k, d) if self.data[k] == nil and d ~= nil then self.data[k] = d end return self.data[k] end
  function o:saveSetting(k, v) self.data[k] = v end
  function o:isTrue(k) return self.data[k] == true end
  function o:flush() end
  return o end })
mod("docsettings", { hasSidecarFile = function(_, path) return sidecars[path] ~= nil end, open = function(_, path)
  return { data = sidecars[path] or { doc_path = path }, flush = function(self) sidecars[path] = self.data end } end,
  findCustomCoverFile = function(_, path) return read(path .. ".sdr/cover.jpg") and path .. ".sdr/cover.jpg" or nil end,
  findCustomMetadataFile = function(_, path) return read(path .. ".sdr/custom.lua") and path .. ".sdr/custom.lua" or nil end,
  flushCustomCover = function(_, path, image) sh("mkdir -p '" .. path .. ".sdr'"); write(path .. ".sdr/cover.jpg", read(image)) return true end,
  openSettingsFile = function() local o = { data = {} }
    function o:saveSetting(k, v) self.data[k] = v end
    function o:flushCustomMetadata(path) sh("mkdir -p '" .. path .. ".sdr'")
      write(path .. ".sdr/custom.lua", tostring(self.data.custom_props.authors) .. "|" .. tostring(self.data.custom_props.title)) assert(self.data.doc_props) end
    return o end })
mod("ui/event", { new = function(_, name, value) return { name = name, value = value } end })
mod("ui/widget/confirmbox", { new = function(_, o) return o end })
mod("ffi/sha2", { md5 = function(s) return s end })
mod("cwadress", { ask = function(o) o.text = o.title .. "\n\n" .. o.text; require("ui/uimanager"):show(o) end })
mod("ui/widget/infomessage", { new = function(_, o) return o end })
mod("ui/widget/booklist", { resetBookInfoCache = function() end })
mod("ui/network/manager", { isConnected = function() return true end, runWhenConnected = function(_, f) f() end })
local top_dialog, closed
mod("ui/uimanager", { getTopmostVisibleWidget = function() return top_dialog end, close = function(_, w) closed = w end, show = function(_, w) last_widget = w; table.insert(shown, w.text) end, nextTick = function(_, f) f() end,
  broadcastEvent = function(_, e) table.insert(events, e.name .. ":" .. tostring(e.value)) end, getElapsedTimeSinceBoot = function() return 123 end })
mod("ui/trapper", { wrap = function(_, f) return coroutine.resume(coroutine.create(function()
    local ok, err = xpcall(f, debug.traceback) if not ok then print(err) os.exit(1) end end)) end,
  confirm = function(_, text) table.insert(asked, text) return table.remove(answers, 1) end })
local opening
mod("cwacard", { count = function(done, total, words) return function() return done, total, words end end, opening = function(...) opening = table.concat({ ... }, "|") end,
  run = function(task, what) last_subprocess = what if stopped_by_user then return false end return true, task() end })
mod("ffi/util", { template = function(s, ...) local a = { ... } return (s:gsub("%%(%d)", function(n) return tostring(a[tonumber(n)]) end)) end,
  realpath = function(p) return p end })
mod("util", { makePath = function(p) return os.execute("mkdir -p '" .. p .. "'") ~= nil end, diskUsage = function() return { available = FREE } end,
  partialMD5 = function(p) local t = read(p) return t and "md5:" .. t:sub(1, 20) end })
local lfs = { attributes = function(p, k)
    local t = sh("stat -c '%F|%s|%Y' '" .. p .. "' 2>/dev/null")
    local kind, size, time = t:match("(.*)|(%d+)|(%d+)")
    if not kind then return nil end
    return ({ mode = kind:find("directory") and "directory" or "file", size = tonumber(size), modification = tonumber(time) })[k] end,
  dir = function(p) return sh("ls -A '" .. p .. "'"):gmatch("[^\n]+") end }
lfs.symlinkattributes = lfs.attributes
mod("libs/libkoreader-lfs", lfs)
mod("document/credocument", { engineInit = function() return { getLatestDomVersion = function() return 20260101 end } end })
local FileManager = { instance = { onRefresh = function() end } }
-- As in KOReader: each kind of list reads the extra buttons off its own widget.
function FileManager:addFileDialogButtons(id, f)
  self.added = self.added or { index = {} }
  if not self.added.index[id] then table.insert(self.added, f); self.added.index[id] = #self.added end end
local History, Collections, Searcher = {}, {}, {}
mod("apps/filemanager/filemanagerhistory", History); mod("apps/filemanager/filemanagercollection", Collections); mod("apps/filemanager/filemanagerfilesearcher", Searcher)
mod("apps/filemanager/filemanager", FileManager)
local ReaderUI = { showReader = function(_, file, provider) table.insert(opened, file .. "|" .. tostring(provider)) end,
  showFileManager = function() FileManager.instance = { onRefresh = function() end } end }
mod("apps/reader/readerui", ReaderUI)
ReadCollection = { coll = { favorites = {} } }
function ReadCollection:addCollection(name) self.coll[name] = {} end
function ReadCollection:removeCollection(name) self.coll[name] = nil end
function ReadCollection:renameCollection(name, to) self.coll[to], self.coll[name] = self.coll[name], nil end
function ReadCollection:isFileInCollection(f, name) return self.coll[name][f] ~= nil end
function ReadCollection:addItem(f, name) self.coll[name][f] = true end
function ReadCollection:removeItem(f, name) for n, c in pairs(self.coll) do if not name or n == name then c[f] = nil end end end
function ReadCollection:write() end
mod("readcollection", ReadCollection)
G_reader_settings = { readSetting = function(_, k) return k == "document_metadata_folder" and LOCATION or nil end }
FREE = 10 * 1024 * 1024 * 1024

-- A CWA server
local server = { books = {}, fail = {}, shelves = {}, put = {} }
mod("cwaclient", {
  reachable = function() return not server.gone end,
  request = function(method, _, path, payload)
    if server.fail.status then return unpack(server.fail.status) end
    local id = tonumber(path:match("/books/(%d+)/status$")) assert(method == "PUT")
    server.books[id].status = payload.status table.insert(server.put, id .. " " .. payload.status) return 200, payload end,
  escape = function(s) return s end,
  error_message = function(code, body) return body and body.error and body.error.message or "Server answered " .. tostring(code) end,
  get = function(_, path)
    if path:find("/library/reading", 1, true) then return 200, { books = server.reading or {} } end
    if path:find("/library/shelves", 1, true) then
      if server.fail.shelves then return unpack(server.fail.shelves) end
      return 200, { shelves = server.shelves, send = server.send }
    end
    server.asked = path
    if server.fail.index and path:find("/library", 1, true) then return unpack(server.fail.index) end
    if path:find("/place", 1, true) then return 200, { progress = XP, percentage = 40 } end
    local rows = {}
    for id, b in pairs(server.books) do table.insert(rows, { id, b.version, b.status or "unread" }) end
    table.sort(rows, function(a, b) return a[1] < b[1] end)
    return 200, { books = rows, count = #rows + (server.short or 0), skipped = 0 } end,
  post = function(_, path, payload)
    if path:find("/match", 1, true) then
      for id, b in pairs(server.books) do if payload.hash == "md5:" .. (b.text or "?") then return 200, { book_id = id } end end
      return 404, { error = {} }
    end
    local out = {}
    for _, id in ipairs(payload.ids) do local b = server.books[id]
      if b then table.insert(out, { id = id, version = b.version, file_name = b.name, size = 1000, title = b.title, authors = b.authors, tags = b.tags, series = b.series, series_index = b.series_index }) end end
    return 200, { books = out, missing = {} } end,
  download = function(_, path, _, dest)
    local id = tonumber(path:match("/books/(%d+)/"))
    local kind, ending = path:match("([^/?]+)%??([^/]*)$")
    if server.fail[kind] and (not server.fail.id or server.fail.id == id) then return unpack(server.fail[kind]) end
    if kind == "cover" then
      if not server.books[id].cover then return 404 end
      write(dest, server.books[id].cover) return 200
    end
    if kind == "file" and server.books[id].ending and "ending=" .. server.books[id].ending ~= ending then return 409, { error = { message = "format" } } end
    write(dest, kind == "file" and (server.books[id].file or "the real book " .. id) or placeholder(server.books[id].version))
    return 200 end })

local Sync = require("cwalibrarysync")
local flushed = 0
local plugin = { settings = { server = "http://h", paired = "x" }, user = "reader", ui = {},
  auth = function(self) return { username = self.user, userkey = "k" } end, flushPending = function() flushed = flushed + 1 end,
  queued = {}, pending = function(self, f, on) self.queued[f] = on end }
Sync:attach(plugin)
local folder = ROOT .. "/cwa-library"
local function file(name) return folder .. "/" .. name end
local function last() return shown[#shown] end

server.books = { [1] = { version = "a1", name = "Dune [1].epub" }, [2] = { version = "b1", name = "Emma [2].pdf" } }
Sync:syncNow()
eq(last(), "2 CWA books added or updated."); eq(read(file("Dune [1].epub")), placeholder("a1")); eq(Sync:books()[2].state, "placeholder")
Sync:syncNow(); eq(last(), "The CWA library is up to date.")

-- A retitled book: a new placeholder under the first name
server.books[1] = { version = "a2", name = "Dune (revised) [1].epub" }
Sync:syncNow(); eq(read(file("Dune [1].epub")), placeholder("a2")); eq(read(file("Dune (revised) [1].epub")), nil)

-- Anything wrong with the list changes nothing
server.short = 1; Sync:syncNow(); assert(last():find("incomplete")); server.short = nil
server.fail.index = { 503, { error = { message = "Your library's rules can't be applied." } } }
Sync:syncNow(); eq(last(), "Your library's rules can't be applied."); server.fail.index = { 404 }
Sync:syncNow(); assert(last():find("Update CWA")); server.fail.index = nil

-- Tap to download
events = {}
ReaderUI:showReader(file("Dune [1].epub"), "crengine", true)
eq(last_subprocess.label, "Downloading from CWA"); eq(last_subprocess.title, "Dune"); eq(opening:match("^[^|]*"), "Dune", "then the card says it opens")
do local card = Sync:downloadCard("Emma - Jane Austen [2].epub", { book_size = 3 * 1024 * 1024, info = nil }, file("half"))
  eq(card.title, "Emma - Jane Austen"); write(file("half"), ("x"):rep(1024 * 1536)); local done, total, words = card.progress()
  eq(done, 1024 * 1536); eq(total, 3 * 1024 * 1024); eq(words, "1.5 of 3.0 MB"); os.remove(file("half")); eq(select(3, card.progress()), "0.0 of 3.0 MB")
  card = Sync:downloadCard("E [2].epub", { info = { title = "Emma", authors = "A\nB" } }, file("half")); eq(card.title, "Emma"); eq(card.author, "A, B"); eq(select(3, card.progress()), "0 KB")
  card = Sync:downloadCard("E [2].epub", { book_size = 300 * 1024 }, file("half")); write(file("half"), ("x"):rep(1024 * 100)); eq(select(3, card.progress()), "100 of 300 KB"); os.remove(file("half")) end
eq(read(file("Dune [1].epub")), "the real book 1"); eq(opened[1], file("Dune [1].epub") .. "|crengine")
eq(sidecars[file("Dune [1].epub")].last_xpointer, XP); eq(Sync:books()[1].state, "downloaded"); eq(Sync:books()[1].md5, "md5:the real book 1")
eq(events[1], "InvalidateMetadataCache:" .. file("Dune [1].epub")); eq(read(file(".cwa-part-1")), nil)
ReaderUI:showReader(file("Dune [1].epub")); eq(#opened, 2, "a real book opens straight away"); eq(#shown, 6, "and quietly")
ReaderUI:showReader("/elsewhere/My own [1].epub"); eq(#opened, 3)

-- Failures leave the placeholder, and a screen to look at
FileManager.instance = nil
server.fail.file = { nil, "timeout" }
ReaderUI:showReader(file("Emma [2].pdf"))
assert(last():find("doesn't answer")); assert(FileManager.instance, "file browser shown"); eq(#opened, 3)
eq(read(file("Emma [2].pdf")), placeholder("b1"))
server.fail.file = { 404, nil }; ReaderUI:showReader(file("Emma [2].pdf")); assert(last():find("no file"))
server.fail.file = { 404, { error = {} } }; ReaderUI:showReader(file("Emma [2].pdf")); eq(last(), "This book is no longer in your CWA library.")
server.fail.file = nil; server.gone = true; ReaderUI:showReader(file("Emma [2].pdf")); assert(last():find("CWA can't be reached", 1, true)); server.gone = nil
stopped_by_user = true
local before = #shown; ReaderUI:showReader(file("Emma [2].pdf")); eq(#shown, before, "stopping says nothing"); stopped_by_user = false
FREE = 1000; ReaderUI:showReader(file("Emma [2].pdf")); assert(last():find("Not enough space")); FREE = 10 * 1024 * 1024 * 1024
eq(read(file("Emma [2].pdf")), placeholder("b1")); eq(Sync:books()[2].state, "placeholder"); eq(Sync.busy, false)

-- An interrupted sync keeps what arrived and goes on from there
for id = 3, 30 do server.books[id] = { version = "c", name = "Book [" .. id .. "].epub" } end
server.fail.placeholder, server.fail.id = { nil, "closed" }, 25
Sync:syncNow(); assert(last():find("closed") and last():find("22 books were added"), last())
server.fail.placeholder, server.fail.id = nil, nil
write(file(".cwa-part-99"), "left over")
Sync:syncNow(); eq(last(), "6 CWA books added or updated."); eq(read(file(".cwa-part-99")), nil)

-- Files that aren't ours
write(file("Mine [31].epub"), "my own copy"); server.books[31] = { version = "d", name = "Mine [31].epub" }
server.books[32] = { version = "d", name = "../../escape [32].epub" }
Sync:syncNow(); eq(read(file("Mine [31].epub")), "my own copy"); eq(Sync:books()[31].state, "yours"); eq(Sync:books()[32], nil)
eq(read(ROOT .. "/../escape [32].epub"), nil)
server.books[32] = nil

-- A lost settings file: placeholders are taken up again, a downloaded book is left alone
Sync.store.data.books = nil
Sync:syncNow(); eq(read(file("Dune [1].epub")), "the real book 1"); eq(Sync:books()[1].state, "yours"); eq(Sync:books()[2].state, "placeholder")

LOCATION = "hash"; Sync:syncNow(); assert(last():find("hashdocsettings")); LOCATION = nil

-- A placeholder KOReader opened by itself at start
local switched, kosync, deleted = nil, {}, nil
local ui = { document = { file = file("Emma [2].pdf") }, kosync = kosync, switchDocument = function(_, f) switched = f end,
  doc_settings = { delSetting = function(_, k) deleted = k end, readSetting = function() return "md5:" .. placeholder("b1"):sub(1, 20) end } }
eq(Sync:onReaderReady(ui), true); eq(switched, file("Emma [2].pdf")); eq(kosync.push_timestamp, 123); eq(deleted, "partial_md5_checksum"); eq(Sync.kept, nil)
-- The same after a deleted download: its place and highlights outlive the placeholder being open
ui.doc_settings.readSetting = function() return "md5:the real book 2" end
sidecars[file("Emma [2].pdf")] = { partial_md5_checksum = "md5:the real book 2", last_page = 9, annotations = { { note = "mine" } } }
Sync:onReaderReady(ui); sidecars[file("Emma [2].pdf")] = { last_page = 1 } -- what closing it writes
server.fail.file = { nil, "timeout" }; ReaderUI:showReader(file("Emma [2].pdf")); server.fail.file = nil
eq(sidecars[file("Emma [2].pdf")].last_page, 9, "back even when the download fails")
ReaderUI:showReader(file("Emma [2].pdf")); eq(sidecars[file("Emma [2].pdf")].last_page, 9); eq(#sidecars[file("Emma [2].pdf")].annotations, 1)
ui.document.file = file("Dune [1].epub"); eq(Sync:onReaderReady(ui), false)

-- Choosing books
eq(Sync.store.data.scope, nil); Sync:toggleScope("shelf:3"); Sync:toggleScope("magic:4"); eq(Sync.store.data.scope, "magic:4,shelf:3")
Sync:toggleScope("shelf:3"); Sync:toggleScope("magic:4"); eq(Sync.store.data.scope, "all", "never nothing")

-- Clean-up, decided
local function cleanup(index, books, files)
  local p = L.plan_cleanup(index, books, function(name) return files[name] end)
  return table.concat(p.placeholders, ",") .. "/" .. table.concat(p.downloads, ","), p.ask
end
local function dl(name) return { name = name, state = "downloaded", size = 10, mtime = 1000 } end
local at = { size = 10, mtime = 1000 }
local set = { ph("a"), dl("b"), dl("c"), dl("d"), { name = "e", state = "hidden" }, { name = "f", state = "yours" }, ph("g") }
local what, ask = cleanup({ { 7 } }, set, { a = at, b = at, c = { size = 11, mtime = 1000 }, d = { size = 10, mtime = 4601 }, f = at, g = at })
eq(what, "1/2,4"); eq(ask, false); eq(set[3].state, "yours", "changed here"); eq(set[5], nil); eq(set[6], nil); eq(set[7].name, "g")
_, ask = cleanup({}, { ph("a") }, { a = at }); eq(ask, true, "an empty list always asks")
assert(not L.unchanged(dl("x"), { size = 10, mtime = 1500 })); assert(L.unchanged(dl("x"), { size = 10, mtime = 1002 }))
local many, there = {}, {}
for i = 1, 100 do many[i] = ph("n" .. i) there["n" .. i] = at end
local function first(n) local t = {} for i = 1, n do t[i] = { i } end return t end
local function copy(t) local c = {} for k, v in pairs(t) do c[k] = v end return c end
_, ask = cleanup(first(70), copy(many), there); eq(ask, true); _, ask = cleanup(first(80), copy(many), there); eq(ask, false)
local mark = { datetime = "2026-12-24 10:00:00", drawer = "lighten", pos0 = "/a", pos1 = "/b" }
eq(L.unsent_highlights({}), nil); eq(L.unsent_highlights({ annotations = { mark } }), "unsent")
eq(L.unsent_highlights({ annotations = { mark }, cwasync = { map = { ["2026-12-24 10:00:00|/a"] = { id = 1, synced = os.time() + 10 ^ 8 } } } }), nil)
eq(L.unsent_highlights({ annotations = { { drawer = "lighten", pos0 = { x = 1 }, pos1 = {} } } }), "never")
eq(L.unsent_highlights({ annotations = { { page = 3 } } }), nil, "a bookmark stays in the sidecar")

-- Clean-up, done
os.execute("rm -rf '" .. folder .. "'"); Sync.store.data = {}; saved = {}; sidecars = {}; server.books = {}
for id = 1, 8 do server.books[id] = { version = "v", name = "B [" .. id .. "].epub" } end
Sync:syncNow()
for id = 2, 6 do ReaderUI:showReader(file("B [" .. id .. "].epub")) end
sidecars[file("B [3].epub")].annotations = { mark }
sidecars[file("B [4].epub")].annotations = { { drawer = "lighten", pos0 = {}, pos1 = {} } }
write(file("B [5].epub"), "the real book 5 edited")
ReaderUI.instance = { document = { file = file("B [6].epub") } }
for id = 1, 6 do server.books[id] = nil end
plugin.queued = { [file("B [2].epub")] = true, [file("B [3].epub")] = true }
Sync:syncNow()
eq(plugin.queued[file("B [2].epub")], nil); eq(plugin.queued[file("B [3].epub")], true, "still to send")
eq(read(file("B [1].epub")), nil); eq(read(file("B [2].epub")), nil); assert(sidecars[file("B [2].epub")], "the sidecar stays")
assert(read(file("B [3].epub")) and read(file("B [4].epub")) and read(file("B [5].epub")) and read(file("B [6].epub")))
eq(Sync:books()[3].state, "downloaded", "waits for its highlights"); eq(Sync:books()[4].state, "yours"); eq(Sync:books()[5].state, "yours")
assert(last():find("^2 books removed")); assert(last():find("2 books that left")); assert(last():find("1 book left")); eq(flushed, 1); eq(#asked, 0)
ReaderUI.instance = nil; sidecars[file("B [3].epub")].annotations = nil
Sync:syncNow(); eq(read(file("B [3].epub")), nil); eq(read(file("B [6].epub")), nil); assert(read(file("B [4].epub")))

-- Everything gone: only after a yes, and never by itself
server.books = {}
answers = { false }; Sync:syncNow(); eq(#asked, 1); assert(not asked[1]:find("downloaded"), "only placeholders")
local real = Sync:books()[7]; real.state, real.size, real.mtime = "downloaded", lfs.attributes(file("B [7].epub"), "size"), lfs.attributes(file("B [7].epub"), "modification")
answers = { false }; Sync:syncNow(); assert(asked[2]:find("1 of them is a downloaded book", 1, true)); real.state = "placeholder"; asked = { asked[1] }
assert(read(file("B [7].epub"))); assert(last():find("still here"))
Sync.store.data.tried = nil; Sync:autoSync(); eq(#asked, 1); assert(read(file("B [7].epub")))
answers = { true }; Sync:syncNow(); eq(read(file("B [7].epub")), nil); eq(read(file("B [8].epub")), nil)

-- Automatic: at most every few hours, not while reading, silent unless something changed
server.books = { [9] = { version = "v", name = "B [9].epub" } }
local quiet = #shown
Sync:autoSync(); eq(#shown, quiet, "too soon")
Sync.store.data.tried = 0; plugin.ui.document = {}; Sync:autoSync(); eq(#shown, quiet, "reading"); plugin.ui.document = nil
Sync.store.data.auto = false; Sync:autoSync(); eq(#shown, quiet, "switched off"); Sync.store.data.auto = nil
last_subprocess = "?"; Sync:autoSync(); eq(#shown, quiet + 1); assert(read(file("B [9].epub"))); eq(last_subprocess, nil, "nothing on the screen")
Sync.store.data.tried = 0; Sync:autoSync(); eq(#shown, quiet + 1)

-- Deleted placeholders come back when asked
os.remove(file("B [9].epub")); server.books[10] = { version = "v", name = "B [10].epub" }; Sync:syncNow()
write(file("B [9].epub"), "x"); os.remove(file("B [9].epub"))
Sync:books()[9].state = "hidden"; Sync:syncNow(); eq(read(file("B [9].epub")), nil); eq(#Sync:hiddenBooks(), 1)
Sync:bringBack(); assert(read(file("B [9].epub"))); eq(#Sync:hiddenBooks(), 0)

-- Books already on the device
write(ROOT .. "/own copy.epub", "copy of ten"); server.books[10].text = "copy of ten"
Sync:findBooks(); eq(last(), "1 CWA book was already on this device, so it needs no placeholder.")
eq(read(file("B [10].epub")), nil); eq(Sync:books()[10].state, "elsewhere"); Sync:syncNow(); eq(read(file("B [10].epub")), nil)
os.remove(ROOT .. "/own copy.epub"); Sync:syncNow(); assert(read(file("B [10].epub")), "its placeholder is back")

-- The very first sync looks for them by itself, and says so only when it found some
write(ROOT .. "/own copy.epub", "copy of ten"); Sync.store.data.synced = nil; Sync:syncNow()
assert(last():find("1 CWA book was already on this device", 1, true), last()); eq(Sync:books()[10].state, "elsewhere"); eq(read(file("B [10].epub")), nil)
os.remove(ROOT .. "/own copy.epub"); Sync.store.data.synced = nil; Sync:syncNow(); assert(not last():find("other CWA books", 1, true), last())
write(ROOT .. "/own copy.epub", "copy of ten"); Sync:syncNow(); eq(Sync:books()[10].state, "placeholder", "later ones only when asked"); os.remove(ROOT .. "/own copy.epub")

-- ... also when the downloaded one was deleted
ReaderUI:showReader(file("B [10].epub")); os.remove(file("B [10].epub")); write(ROOT .. "/own copy.epub", "copy of ten")
Sync:findBooks(); eq(Sync:books()[10].state, "elsewhere"); os.remove(ROOT .. "/own copy.epub"); Sync:syncNow()

-- A new address, another account, another server
ReaderUI:showReader(file("B [9].epub"))
plugin.settings.server = "http://new"; answers, asked = { true }, {}
Sync:syncNow(); eq(#asked, 1); eq(Sync.store.data.account, "http://new|reader"); eq(Sync:books()[9].state, "downloaded")
plugin.user = "guest"; answers, asked = { false }, {}
Sync:syncNow(); eq(#asked, 1); eq(Sync.store.data.account, "http://new|reader", "cancelled"); assert(read(file("B [10].epub")))
answers = { true }; server.books = { [9] = { version = "v", name = "B [9].epub" } }
Sync:syncNow(); eq(read(file("B [10].epub")), nil); eq(read(file("B [9].epub")), "the real book 9"); eq(Sync:books()[9].state, "yours")
plugin.settings.server = "http://other"; plugin.user = "guest2"; answers = { true }
server.books = { [9] = { version = "v", name = "Different [9].epub" } }
Sync:syncNow(); eq(read(file("Different [9].epub")), placeholder("v")); eq(read(file("B [9].epub")), "the real book 9")
Sync:syncNow(); eq(Sync:books()[9].name, "Different [9].epub"); eq(Sync.busy, false)

-- Read status, both ways
os.execute("rm -rf '" .. folder .. "'"); Sync.store.data = {}; saved = {}; sidecars = {}; server.books = {}
plugin.settings.server, plugin.user = "http://h", "reader"
for id = 1, 5 do server.books[id] = { version = "v", name = "S [" .. id .. "].epub" } end
server.books[1].status = "finished"
Sync:syncNow(); eq(sidecars[file("S [1].epub")].summary.status, "complete"); eq(sidecars[file("S [2].epub")], nil); eq(#server.put, 0)
ReaderUI:showReader(file("S [1].epub")); eq(sidecars[file("S [1].epub")].summary.status, "complete", "kept by the download")
ReaderUI:showReader(file("S [2].epub")); sidecars[file("S [2].epub")].summary = { status = "complete" }
ReaderUI:showReader(file("S [3].epub")); sidecars[file("S [3].epub")].summary = { status = "abandoned" }
sidecars[file("S [4].epub")] = { summary = { status = "reading" } } -- a placeholder that was only opened
sidecars[file("S [5].epub")] = { summary = { status = "complete" } } -- one marked finished in the file browser
ReaderUI.instance = { document = { file = file("S [2].epub") } }; Sync:syncNow(); eq(table.concat(server.put, ","), "5 finished", "not the open book")
ReaderUI.instance = nil; server.fail.status = { nil, "timeout" }; Sync:syncNow(); assert(last():find("Read status could not be synced")); server.fail.status = nil
Sync:syncNow(); eq(table.concat(server.put, ","), "5 finished,2 finished"); Sync:syncNow(); eq(#server.put, 2)
server.books[2].status = "reading"; Sync:syncNow(); eq(sidecars[file("S [2].epub")].summary.status, "reading")
os.remove(file("S [1].epub")); sidecars[file("S [1].epub")] = nil; Sync:syncNow()
eq(server.books[1].status, "finished", "deleting a download undoes nothing"); eq(sidecars[file("S [1].epub")].summary.status, "complete")

-- The Send to device shelf and collections
server.shelves = { { id = 7, name = "To go", books = { 3, 4, 99 } } }; server.send = 7
Sync:syncNow(); assert(last():find("^1 book downloaded")); eq(read(file("S [4].epub")), "the real book 4")
assert(ReadCollection.coll["To go"][file("S [4].epub")] and ReadCollection.coll["To go"][file("S [3].epub")]); eq(ReadCollection.coll["To go"][file("S [5].epub")], nil)
os.remove(file("S [4].epub")); ReadCollection.coll["To go"][file("S [4].epub")] = nil -- as KOReader's own delete does
Sync:syncNow(); eq(read(file("S [4].epub")), placeholder("v"), "deleted here: not sent again"); assert(ReadCollection.coll["To go"][file("S [4].epub")], "and still in its collection")
server.shelves[1].books = { 3 }; Sync:syncNow(); eq(ReadCollection.coll["To go"][file("S [4].epub")], nil)
server.shelves[1].books = { 3, 4 }; Sync:syncNow(); eq(read(file("S [4].epub")), "the real book 4", "put on the shelf again")
-- Deleted twice: gone, until it is put on the shelf again
os.remove(file("S [4].epub")); Sync:syncNow(); os.remove(file("S [4].epub")); Sync:syncNow(); Sync:syncNow(); eq(read(file("S [4].epub")), nil); eq(#Sync:hiddenBooks(), 1)
server.shelves[1].books = { 3 }; Sync:syncNow(); eq(#Sync:hiddenBooks(), 1)
server.shelves[1].books = { 3, 4 }; Sync:syncNow(); eq(read(file("S [4].epub")), "the real book 4", "wanted again")
-- A placeholder deleted and its book put on the shelf since the last sync: that one sync brings it
server.shelves[1].books = { 3 }; Sync:syncNow(); os.remove(file("S [4].epub")); Sync:syncNow(); eq(read(file("S [4].epub")), placeholder("v"))
os.remove(file("S [4].epub")); server.shelves[1].books = { 3, 4 }; Sync:syncNow(); eq(read(file("S [4].epub")), "the real book 4", "at the first sync")
Sync.store.data.scope = "library:2"; Sync:syncNow(); assert(server.asked:find("library:2,shelf:7", 1, true))
Sync.store.data.send = false; Sync:syncNow(); assert(not server.asked:find("shelf:7", 1, true))
server.shelves[1].books = { 1, 5 }; server.fail.file, server.fail.id = { 404, nil }, 1; Sync.store.data.send = nil
Sync:syncNow(); assert(last():find("no file for this book", 1, true)); eq(read(file("S [5].epub")), "the real book 5", "one bad file doesn't stop the rest")
server.fail.file, server.fail.id = nil, nil
server.fail.shelves = { 503, { error = { message = "rules" } } }; server.books[5] = nil; Sync:syncNow()
eq(last(), "rules"); assert(read(file("S [5].epub")), "no shelves, no changes"); server.fail.shelves = nil

-- "Update this book"
os.execute("rm -rf '" .. folder .. "'"); Sync.store.data = {}; saved = {}; sidecars = {}; server.shelves = {}; server.send = nil
server.books = { [1] = { version = "v1", name = "U [1].epub" }, [2] = { version = "v1", name = "U [2].epub" } }
Sync:syncNow(); ReaderUI:showReader(file("U [1].epub"))
eq(Sync:updateRow(file("U [1].epub")), nil); server.books[1].version, server.books[1].file = "v2", "a better book 1"
Sync:syncNow(); eq(last(), "1 downloaded book was edited in CWA. \"Update changed books\" fetches it again."); eq(read(file("U [1].epub")), "the real book 1", "not by itself"); eq(#Sync:updateMenu(), 1)
eq(Sync:updateRow(file("U [2].epub")), nil); eq(Sync:updateRow("/elsewhere/U [1].epub"), nil)
local browser = setmetatable({ added = { index = {} } }, { __index = FileManager }) -- another plugin gave it a list
Sync:addUpdateButton(browser); Sync:addUpdateButton(browser)
for _, widget in ipairs({ FileManager, History, Collections, Searcher, browser }) do
  eq(#widget.added, 1); eq(widget.added[1](file("U [1].epub"), true)[1].text, "Update this book from CWA")
  eq(widget.added[1](file("U [2].epub"), true), nil); eq(widget.added[1](file("U [1].epub"), false), nil) end
local card = sidecars[file("U [1].epub")]; card.last_xpointer, card.annotations, card.doc_pages = "/body/mine", { mark }, 300
local row = Sync:updateRow(file("U [1].epub"))[1]; top_dialog = { buttons = {} }
answers, asked = { false }, {}; row.callback(); eq(closed, top_dialog); eq(#asked, 1); eq(read(file("U [1].epub")), "the real book 1", "cancelled")
answers = { true }; row.callback(); assert(last():find("haven't reached CWA", 1, true)); eq(read(file("U [1].epub")), "the real book 1")
card.cwasync.map = { ["2026-12-24 10:00:00|/a"] = { id = 1, synced = os.time() + 10 ^ 8 } }
server.fail.file = { nil, "timeout" }; answers = { true }; row.callback(); eq(read(file("U [1].epub")), "the real book 1", "a broken download changes nothing"); server.fail.file = nil
ReaderUI.instance = { document = { file = file("U [1].epub") } }; row.callback(); assert(last():find("Close the book")); ReaderUI.instance = nil
answers = { true }; row.callback(); eq(read(file("U [1].epub")), "a better book 1"); assert(last():find("up to date now"))
card = sidecars[file("U [1].epub")]; eq(card.last_xpointer, "/body/mine"); eq(#card.annotations, 1); eq(card.doc_pages, nil); eq(card.partial_md5_checksum, "md5:a better book 1")
eq(#Sync:updateMenu(), 0); Sync:syncNow(); eq(#Sync:updateMenu(), 0, "and stays up to date")
server.books[1].version = "v3"; Sync:syncNow(); write(file("U [1].epub"), "a butter book 1"); row.callback(); assert(last():find("changed on this device")); eq(read(file("U [1].epub")), "a butter book 1")

-- Another format in CWA: KOReader goes by the ending, so the placeholder gets the new one
server.books[6] = { version = "v1", name = "F [6].pdf", ending = "pdf" }; server.books[7] = { version = "v1", name = "G [7].cbz", ending = "cbz" }
Sync:syncNow(); ReaderUI:showReader(file("G [7].cbz")); eq(read(file("G [7].cbz")), "the real book 7")
server.books[6].ending, server.books[7].ending = "epub", "epub"
ReaderUI:showReader(file("F [6].pdf")); eq(last(), "format"); assert(read(file("F [6].pdf")):find(L.MARKER, 1, true), "before the next sync")
server.books[6].version, server.books[6].name = "v2", "F [6].epub"; server.books[7].version, server.books[7].name = "v2", "G [7].epub"
Sync:syncNow(); eq(read(file("F [6].pdf")), nil); eq(read(file("F [6].epub")), placeholder("v2")); eq(Sync:books()[6].name, "F [6].epub")
ReaderUI:showReader(file("F [6].epub")); eq(read(file("F [6].epub")), "the real book 6")
answers = { true }; Sync:update(file("G [7].cbz")); eq(last(), "format"); eq(read(file("G [7].cbz")), "the real book 7", "a download is left alone")
os.remove(file("G [7].cbz")); Sync:syncNow(); eq(read(file("G [7].cbz")), nil); eq(read(file("G [7].epub")), placeholder("v2"))
server.books[6], server.books[7] = nil, nil; os.remove(file("F [6].epub")); os.remove(file("G [7].epub")); Sync:syncNow(); answers, asked = {}, {}

-- A first sync of a big library asks, unless the user already chose what to put here
local kept_data, kept_books, big = Sync.store.data, server.books, ROOT .. "/big"
Sync.store.data, server.books, asked, answers = { folder = big }, {}, {}, { false }
for id = 101, 210 do server.books[id] = { version = "v", name = "Big [" .. id .. "].epub" } end
Sync:syncNow(); eq(#asked, 1); assert(asked[1]:find("110 books would go on this device")); eq(read(big .. "/Big [101].epub"), nil)
Sync.store.data.scope = "all"; Sync:syncNow(); eq(#asked, 1); assert(read(big .. "/Big [101].epub"))
Sync.store.data, server.books, asked, answers = kept_data, kept_books, {}, {}

-- Progress made elsewhere, on a placeholder
server.put = {}
server.books[2].status, server.reading = "reading", { { id = 2, percentage = 40, at = 1766500000 }, { id = 1, at = 1766400000 }, { id = 77, at = 1 } }
Sync:syncNow(); eq(sidecars[file("U [2].epub")].percent_finished, 0.4); eq(sidecars[file("U [2].epub")].summary.status, "reading")
server.reading[1].percentage = 60; Sync:syncNow(); eq(sidecars[file("U [2].epub")].percent_finished, 0.6); eq(table.concat(server.put, ","), "", "nothing sent back")

-- ZenOS
assert(#Sync:menu().sub_item_table > 0); local without = #Sync:menu().sub_item_table
local source, told = nil, {}
mod("common/book_sources", { register = function(id, s) source = s return id == "cwa" end,
  changed = function(paths) table.insert(told, "changed " .. tostring(paths and paths[1])) end, statusChanged = function() table.insert(told, "status") end })
local zen_home, moved_to = ROOT .. "/own", nil; sh("mkdir -p '" .. zen_home .. "/sub'")
mod("document/documentregistry", { hasProvider = function(_, f) return f:match("%.epub$") ~= nil or f:match("%.pdf$") ~= nil end })
mod("common/paths", { getHomeDir = function() return zen_home end })
local zen_saved = 0
plugin.ui.zenos = { config = {}, saveConfig = function() zen_saved = zen_saved + 1 end }
server.books[3] = { version = "v1", name = "U [3].epub", title = "Third", authors = { "Ann", "Bob" }, tags = { "Fiction, Historical", "War" }, series = "Threes", series_index = 1.5 }
server.books[4] = { version = "v1", name = "U [4].epub", title = "Fourth", authors = {}, series = "" }; Sync:syncNow()
local info = Sync:books()[3].info; eq(info.title, "Third"); eq(info.authors, "Ann\nBob"); eq(info.tags, "Fiction, Historical\nWar"); eq(info.series_index, 1.5)
info = Sync:books()[4].info; eq(info.authors, nil); eq(info.tags, nil); eq(info.series, nil)
Sync:attach(plugin); eq(#source.books(), 0, "outside ZenOS's home folder until wanted"); eq(#Sync:menu().sub_item_table, without + 1)
eq(source.owns(file("U [2].epub")), true); eq(source.owns(file("U [1].epub")), false); eq(source.owns("/x/U [2].epub"), false); eq(source.owns("nonsense"), false)
local history = source.history(); eq(#history, 2); eq(history[1].file, file("U [2].epub")); eq(history[1].time, 1766500000)
eq(source.open(file("U [1].epub")), false, "a real book opens as usual")
local before = #opened; eq(source.open(file("U [2].epub")), true); eq(#opened, before + 1); eq(read(file("U [2].epub")), "the real book 2")
assert(table.concat(told, ","):find("changed " .. file("U [2].epub"), 1, true))
answers, asked, told = { true }, {}, {}
Sync:syncNow(); eq(#asked, 1); eq(plugin.ui.zenos.config.additional_home_dirs[1], folder); eq(zen_saved, 1); eq(told[1], "status"); eq(#source.books(), #Sync:listed())
local third; for _, b in ipairs(source.books()) do if b.file == file("U [3].epub") then third = b end end; eq(third.info.series, "Threes")
os.remove(file("U [3].epub")); eq(source.books(), source.books(), "cached"); local n = #source.books(); source.invalidate(); eq(#source.books(), n - 1)
Sync:syncNow(); eq(#asked, 1, "asked once")
local entry = Sync:menu().sub_item_table[without + 1]; eq(entry.checked_func(), true); entry.callback(); eq(entry.checked_func(), false); eq(#plugin.ui.zenos.config.additional_home_dirs, 0)

-- Its Library tab: our folder stands in for a home folder without books.
do
  local paths = package.loaded["common/paths"]
  eq(paths.getHomeDir(), zen_home, "not wanted in ZenOS"); entry.callback(); eq(paths.getHomeDir(), folder)
  plugin.ui.file_chooser = { path = zen_home, changeToPath = function(_, p) moved_to = p end }
  Sync:attach(plugin); eq(moved_to, folder, "off the empty page"); eq(paths.getHomeDir(), folder); eq(entry.checked_func(), true)
  local windows, kept = require("ui/uimanager"), require("ui/uimanager")._window_stack; moved_to = nil
  windows._window_stack = { { widget = { _redrawForSource = function() end } } }; Sync:attach(plugin); windows._window_stack = kept
  eq(moved_to, nil, "Bookshelf's page would follow"); eq(paths.getHomeDir(), folder)
  write(zen_home .. "/notes.xyz", "x"); Sync:attach(plugin); eq(paths.getHomeDir(), folder, "not a book")
  moved_to = nil; write(zen_home .. "/sub/Own.epub", "x"); Sync:attach(plugin); eq(paths.getHomeDir(), zen_home, "a book of their own"); eq(moved_to, nil)
  os.remove(zen_home .. "/sub/Own.epub"); Sync:attach(plugin); eq(paths.getHomeDir(), folder)
  local zen = plugin.ui.zenos; plugin.ui.zenos = nil; eq(paths.getHomeDir(), folder, "a new view that is still starting"); plugin.ui.zenos = zen
  zen_home = ROOT .. "/gone"; eq(paths.getHomeDir(), folder, "a home folder that isn't there"); zen_home = ROOT .. "/own"
  local own_folder = Sync.folder; Sync.folder = function() return ROOT .. "/own/.cwa-library" end; sh("mkdir -p '" .. ROOT .. "/own/.cwa-library'")
  write(ROOT .. "/own/.cwa-library/A [1].epub", "x"); plugin.ui.file_chooser.path = "/x"
  local Zen = require("cwazenos"); Zen.show(plugin.ui, Sync:folder(), true); Sync:attach(plugin)
  eq(paths.getHomeDir(), ROOT .. "/own/.cwa-library", "below the home folder, but hidden")
  Zen.show(plugin.ui, Sync:folder(), false); eq(Zen.shows(plugin.ui, ROOT .. "/own/sub"), nil); Sync.folder = own_folder; Sync:attach(plugin)
  plugin.ui.file_chooser = nil; entry.callback(); eq(paths.getHomeDir(), zen_home)
end
-- ZenOS's settings page, taken away for one of Bookshelf's pickers and shown again.
do
  local UIManager, settings = require("ui/uimanager"), {}; package.loaded["modules/settings/zen_settings_page"] = settings
  local active; settings.closeActive = function() if active then active:closeMenu() end return true end
  local page = { name = "zen_settings", _closed = false }
  function page:closeMenu() if self._closed then return true end self._closed = true; self.closes = (self.closes or 0) + 1 end
  UIManager:show(page); eq(rawget(_G, "__ZEN_UI_SETTINGS_PAGE"), nil, "a new page is ZenOS's business")
  page:closeMenu(); UIManager:show(page); eq(page._closed, false); eq(rawget(_G, "__ZEN_UI_SETTINGS_PAGE"), page)
  page:closeMenu(); eq(page.closes, 2, "its X works again")
  UIManager:show(page); eq(settings.closeActive(), true); eq(page._closed, true, "gone when ZenOS leaves its settings")
  local other = { name = "other", _closed = true }; UIManager:show(other); eq(other._closed, true)
  _G.__ZEN_UI_SETTINGS_PAGE, package.loaded["modules/settings/zen_settings_page"] = nil, nil
end
entry.callback(); eq(entry.checked_func(), true); zen_home = ROOT -- chosen, then the home folder moved above it
eq(#Sync:menu().sub_item_table, without, "nothing to choose in the home folder"); source.invalidate(); assert(#source.books() > 0)
local went; FileManager.instance = { onRefresh = function() end, file_chooser = { changeToPath = function(_, p) went = "stock " .. p end } }
Sync:showFolder(); eq(went, "stock " .. folder); _G.__ZEN_UI_NAVBAR_OPEN_FOLDER = function(p) went = "zen " .. p return true end
Sync:showFolder(); eq(went, "zen " .. folder); _G.__ZEN_UI_NAVBAR_OPEN_FOLDER = nil
-- A PDF comes as it is stored: CWA's cover and details stand beside it, unless the user has their own.
do
  local kept, books_then = Sync.store.data, server.books
  Sync.store.data = {}
  local pdf = file("Alice [31].pdf"); local cover, details = pdf .. ".sdr/cover.jpg", pdf .. ".sdr/custom.lua"
  server.books = { [31] = { version = "v", name = "Alice [31].pdf", title = "Alice", authors = { "Lewis Carroll" }, cover = "cover one" },
                   [32] = { version = "v", name = "E [32].epub", title = "E", cover = "cover" } }
  Sync:syncNow(); eq(read(cover), nil, "the placeholder shows its own, with the badge")
  ReaderUI:showReader(pdf); eq(read(cover), "cover one"); eq(read(details), "Lewis Carroll|Alice")
  ReaderUI:showReader(file("E [32].epub")); eq(read(file("E [32].epub") .. ".sdr/cover.jpg"), nil, "CWA writes it into an EPUB")
  assert(not sh("ls -A '" .. folder .. "'"):find("part"), "nothing left over")
  local book = Sync:books()[31]
  write(ROOT .. "/new.jpg", "cover two"); Sync:keepDetails(pdf, book, ROOT .. "/new.jpg"); eq(read(cover), "cover two")
  write(cover, "the user's"); write(details, "the user's too"); Sync:keepDetails(pdf, book, ROOT .. "/new.jpg")
  Sync:dropDetails(pdf, book); eq(read(cover), "the user's"); eq(read(details), "the user's too")
  os.remove(cover); os.remove(details); Sync:keepDetails(pdf, book, ROOT .. "/new.jpg"); Sync:dropDetails(pdf, book); eq(read(cover), nil); eq(read(details), nil)
  os.remove(pdf); os.remove(file("E [32].epub")); sh("rm -rf '" .. pdf .. ".sdr'")
  Sync.store.data, server.books = kept, books_then
end
-- The first one, after pairing: by itself when the user chose a start screen with books, else after a yes.
do
  local kept, books_then, was = Sync.store.data, server.books, #shown
  local saves, wants = 0, true
  plugin.save = function() saves = saves + 1 end
  plugin.look = { showsBooks = function() return wants end }
  local function fresh() Sync.store.data = {}; plugin.settings.first_sync = true end
  fresh(); server.books = { [21] = { version = "v", name = "F [21].epub" } }
  plugin.ui.document = {}; Sync:autoSync(); eq(#shown, was, "reading"); plugin.ui.document = nil
  Sync:autoSync(); assert(last():find("^1 CWA book added")); eq(last_widget.timeout, 5, "goes by itself"); eq(plugin.settings.first_sync, nil); eq(saves, 1)
  assert(Sync.store.data.synced); eq(Sync.store.data.begun, nil)
  fresh(); wants = false; Sync:autoSync(); assert(last_widget.text:find("^Put your CWA library")); eq(plugin.settings.first_sync, true)
  local now = #shown; Sync:autoSync(); eq(#shown, now, "not asked again right away")
  last_widget.cancel_callback(); eq(plugin.settings.first_sync, nil); Sync.store.data.tried = 0; Sync:autoSync(); eq(#shown, now, "a no stays a no")
  fresh(); Sync:autoSync(); last_widget.ok_callback(); assert(Sync.store.data.synced)
  plugin.settings.first_sync = true; Sync.store.data.tried = 0; Sync:autoSync(); eq(plugin.settings.first_sync, nil, "paired again")
  -- Kobo's own software would list the books: a no is a no there too.
  fresh(); local device = require("device"); local not_kobo = device.isKobo; device.isKobo = function() return true end
  wants = true; Sync:autoSync(); assert(last_widget.text:find("^Sync anyway?")); last_widget.cancel_callback(); eq(plugin.settings.first_sync, nil)
  Sync.store.data.tried = 0; now = #shown; Sync:autoSync(); eq(#shown, now); device.isKobo = not_kobo
  -- Metadata by checksum: said once, and nothing is on its way any more.
  fresh(); LOCATION = "hash"; Sync:autoSync(); assert(last():find("hashdocsettings")); eq(plugin.settings.first_sync, nil)
  now = #shown; Sync:autoSync(); eq(#shown, now); LOCATION = nil
  -- Broken off halfway: the automatic one carries on.
  fresh(); wants = true; server.fail.index = nil; server.fail.placeholder = { nil, "timeout" }; server.books[22] = { version = "v", name = "F [22].epub" }
  Sync:autoSync(); eq(Sync.store.data.synced, nil); assert(Sync.store.data.begun); server.fail.placeholder = nil
  Sync.store.data.tried = 0; Sync:autoSync(); assert(Sync.store.data.synced); assert(read(file("F [22].epub")))
  os.remove(file("F [21].epub")); os.remove(file("F [22].epub"))
  Sync.store.data, server.books, plugin.look, plugin.save = kept, books_then, nil, nil
end


-- The real client's downloads
package.loaded["cwaclient"], package.preload["cwaclient"] = nil, nil
local answer
mod("json", { decode = setmetatable({ simple = {} }, { __call = function() return { error = { message = "no" } } end }) })
local link = { answer = 1 }
mod("socket.url", { parse = function(url) local scheme, host, port = url:match("^(%a+)://([^:/]+):?(%d*)") return { scheme = scheme, host = host, port = port } end })
mod("ltn12", {}); mod("socket", { tcp = function() return { settimeout = function(_, s) link.limit = s end, close = function() link.closed = true end,
  connect = function(_, host, port) link.to = host .. ":" .. port return link.answer, not link.answer and "timeout" or nil end } end, skip = function(n, ...) return select(n + 1, ...) end })
mod("socketutil", { set_timeout = function() end, reset_timeout = function() end })
mod("socket.http", { request = function(req)
  for _, chunk in ipairs(answer.chunks) do assert(req.sink(chunk)) end
  req.sink(nil) return 1, answer.code, answer.headers, "status" end })
local Client = require("cwaclient")
local dest = ROOT .. "/download"
eq(Client.reachable("http://h:5173/cwa"), true); eq(link.to, "h:5173"); assert(link.closed); assert(link.limit <= 10)
eq(Client.reachable("https://h/cwa"), true); eq(link.to, "h:443")
link.answer = nil; eq(Client.reachable("http://h"), false); eq(link.to, "h:80")
require("socket.http").PROXY = "http://p:1"; eq(Client.reachable("http://h"), true, "the proxy's job"); require("socket.http").PROXY = nil
local function get(a) answer = a return Client.download("http://h", "/x", { username = "u", userkey = "k" }, dest) end
eq(get({ code = 200, chunks = { "ab", "cd" }, headers = { ["content-length"] = "4" } }), 200); eq(read(dest), "abcd")
eq(get({ code = 200, chunks = { "ab" }, headers = { ["content-length"] = "4" } }), nil, "cut short"); eq(read(dest), nil)
eq(get({ code = 200, chunks = {}, headers = {} }), nil, "empty"); eq(get({ code = 200, chunks = { "ab" }, headers = {} }), 200, "chunked")
local code, body = get({ code = 403, chunks = { "{}" }, headers = {} }); eq(code, 403); eq(body.error.message, "no"); eq(read(dest), nil)
eq(get({ code = "timeout", chunks = { "a" } }), nil)
eq(Client.download("http://h", "/x", { username = "u", userkey = "k" }, ROOT .. "/none/x"), nil)

os.execute("rm -rf '" .. ROOT .. "'")
print("all library tests passed")
