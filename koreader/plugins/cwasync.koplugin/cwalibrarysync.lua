--[[--
Keeps the CWA library on the device as small placeholder books, and swaps in the real
file when one is opened. cwalibrary.lua decides, this does it.

KOReader opens every book through ReaderUI:showReader, whoever asks (file browser,
history, collections, other plugins), so that is the one place to step in.

Requests and downloads run in a subprocess that a tap can stop. Files arrive under a
temporary name and are renamed into place, so there is never half a book.
--]]

local DataStorage = require("datastorage")
local Device = require("device")
local DocSettings = require("docsettings")
local Event = require("ui/event")
local InfoMessage = require("ui/widget/infomessage")
local LuaSettings = require("luasettings")
local NetworkMgr = require("ui/network/manager")
local Trapper = require("ui/trapper")
local UIManager = require("ui/uimanager")
local ffiutil = require("ffi/util")
local lfs = require("libs/libkoreader-lfs")
local logger = require("logger")
local util = require("util")
local T = ffiutil.template
local _ = require("gettext")

local Bookshelf = require("cwabookshelf")
local Card = require("cwacard")
local Client = require("cwaclient")
local Dress = require("cwadress")
local Extras = require("cwalibraryextras")
local Library = require("cwalibrary")
local Zen = require("cwazenos")

local API = "/api/sync/v1"
local BATCH = 20                 -- placeholders per subprocess: a stopped sync loses at most one batch
local AUTO_EVERY = 6 * 3600       -- seconds between automatic syncs
local ASK_ABOVE = 2000           -- books; more than this is better split by shelf
local ASK_FIRST = 100            -- the same for a first sync before anything was chosen
local KEEP_FREE = 200 * 1024 * 1024
local PART_PREFIX = ".cwa-part-"

local Sync = {
    plugin = nil, -- the running CWA plugin; KOReader makes a new one with every view
    store = nil,
    busy = false,
    kept = nil, -- { file, data }: a sidecar to put back, see onReaderReady
}

local function tell(text, timeout)
    UIManager:show(InfoMessage:new{ text = text, timeout = timeout })
end

--- A sentence with a number in it, in the right form for one.
local function count(one, many, n)
    return T(_.ngettext(one, many, n), n)
end

local function default_folder()
    -- A dot folder on Kobo, or its own software imports every placeholder. The Kindle
    -- only indexes "documents".
    if Device:isKobo() then return "/mnt/onboard/.cwa-library" end
    return (Device.home_dir or DataStorage:getFullDataDir()) .. "/cwa-library"
end

function Sync:attach(plugin)
    self.plugin = plugin
    if not self.store then
        self.store = LuaSettings:open(DataStorage:getSettingsDir() .. "/cwasync_library.lua")
    end
    self:hookOpen()
    -- Bookshelf draws right after the plugins start, and our books have to be on its first page.
    -- ZenOS starts after this plugin, and Bookshelf may.
    local early = plugin.ui.bookshelf ~= nil and not plugin.ui.document
    if early then Bookshelf.attach(self) end
    UIManager:nextTick(function()
        Zen.attach(self)
        if not early then Bookshelf.attach(self, true) end
    end)
    self:addUpdateButton(plugin.ui)
end

--- "Update this book" in every long-press window. The file browser, history, collections and
--- file search each keep their own list of extra buttons; adding the same id again does nothing.
function Sync:addUpdateButton(ui)
    local FileManager = require("apps/filemanager/filemanager")
    if not FileManager.addFileDialogButtons then return end
    local function row(file, is_file) return is_file and self:updateRow(file) or nil end
    for _i, name in ipairs({ "filemanager", "filemanagerhistory", "filemanagercollection", "filemanagerfilesearcher" }) do
        local ok, widget = pcall(require, "apps/filemanager/" .. name)
        if ok then FileManager.addFileDialogButtons(widget, "cwa_update", row) end
    end
    -- Another plugin may have given this file browser a list of its own.
    if ui.addFileDialogButtons then ui:addFileDialogButtons("cwa_update", row) end
end

function Sync:books()
    return self.store:readSetting("books", {})
end

function Sync:folder()
    return self.store:readSetting("folder") or default_folder()
end

--- A book's path; one found elsewhere on the device already has its whole path as its name.
function Sync:path(name)
    return name:sub(1, 1) == "/" and name or self:folder() .. "/" .. name
end

local function size_of(path)
    return lfs.attributes(path, "mode") == "file" and lfs.attributes(path, "size") or nil
end

local function file_facts(path)
    local size = size_of(path)
    return size and { size = size, mtime = lfs.attributes(path, "modification") } or nil
end

function Sync:exists(name)
    return size_of(self:path(name)) ~= nil
end

--- The file of the book that is open now, if any.
function Sync:openFile()
    local ReaderUI = require("apps/reader/readerui")
    return ReaderUI.instance and ReaderUI.instance.document and ReaderUI.instance.document.file
end

local function is_paged(path)
    local lower = path:lower()
    return lower:match("%.pdf$") ~= nil or lower:match("%.cbz$") ~= nil
end

local function is_placeholder_file(path)
    local file = io.open(path, "rb")
    if not file then return false end
    local size = file:seek("end")
    file:seek("set", math.max(0, size - 4096))
    local tail = file:read("*a")
    file:close()
    return Library.is_placeholder_tail(tail)
end

--- The file name when ``path`` is a placeholder in our folder.
function Sync:placeholderName(path)
    if type(path) ~= "string" then return nil end
    local dir, name = path:match("^(.*)/([^/]+)$")
    if not dir or not Library.id_from_name(name) then return nil end
    local folder = self:folder()
    if dir ~= folder and dir ~= ffiutil.realpath(folder) then return nil end
    return is_placeholder_file(path) and name or nil
end

local function free_space(path)
    local ok, usage = pcall(util.diskUsage, path)
    return ok and usage and tonumber(usage.available) or nil
end

local function megabytes(bytes)
    return math.max(1, math.ceil(bytes / 1024 / 1024))
end

local function tenths(bytes)
    return string.format("%.1f", bytes / 1024 / 1024)
end

-- What to say when a request failed. Every one of these leaves the device as it was.
local function failure(code, body)
    if code == nil and tostring(body):find("timeout", 1, true) then
        return _("CWA doesn't answer. Try again in a moment.")
    end
    if code == nil then return T(_("Could not reach CWA: %1"), tostring(body)) end
    if code == 401 then return _("CWA no longer accepts this device. Pair it again.") end
    if code == 404 and not (type(body) == "table" and type(body.error) == "table") then
        return _("This CWA server can't keep the library on a device yet. Update CWA.")
    end
    return Client.error_message(code, body)
end

--- The server and account, or nil after saying what is missing.
--- The same from our own records, for callers that ask about every book they show.
function Sync:isPlaceholderPath(path)
    local dir, name = path:match("^(.*)/([^/]+)$")
    local book = dir == self:folder() and self:books()[Library.id_from_name(name)]
    return book and book.state == "placeholder" and book.name == name or false
end

--- Our books for Bookshelf, and for ZenOS's Authors and Series, which otherwise only know the books whose cover
-- KOReader has shown before: { { file, info }, ... }.
function Sync:listed()
    local out = {}
    for id, book in pairs(self:books()) do
        if book.info and (book.state == "placeholder" or book.state == "downloaded") and self:exists(book.name) then
            table.insert(out, { id = id, file = self:path(book.name), info = book.info })
        end
    end
    return out
end

--- What was read last anywhere, for ZenOS's Home: { { file, time }, ... }.
function Sync:readElsewhere()
    local books, out = self:books(), {}
    for _i, row in ipairs(self.store:readSetting("reading") or {}) do
        local book = books[row.id]
        if book and book.state ~= "hidden" then table.insert(out, { file = self:path(book.name), time = row.at }) end
    end
    return out
end

function Sync:account()
    local server, auth = self.plugin.settings.server, self.plugin:auth()
    if not server or not auth then
        tell(_("Pair with CWA first."))
        return nil
    end
    return server, auth
end

-- Sync -----------------------------------------------------------------------

function Sync:hashedSidecars()
    return G_reader_settings:readSetting("document_metadata_folder") == "hash"
end

--- The first sync comes by itself after pairing. Who chose Bookshelf or ZenOS in CWA wants the
--- books on it; anyone else is asked once.
function Sync:firstSync()
    local plugin, store = self.plugin, self.store
    if self:hashedSidecars() then -- syncNow says why there won't be a library
        self:firstDone()
        return self:syncNow()
    end
    if os.time() - (store:readSetting("tried") or 0) < AUTO_EVERY then return end -- Wi-Fi was off, say
    store:saveSetting("tried", os.time())
    local function go()
        if not self:warnKoboImport() then self:syncNow() end
    end
    if self:isWanted() then return go() end
    Dress.ask{
        title = _("Put your CWA library on this device?"),
        text = _("You see every book with its cover, and one downloads when you open it. You can also do this later under Tools > CWA."),
        ok_text = _("Yes"),
        cancel_text = _("Not now"),
        ok_callback = go,
        cancel_callback = function() self:firstDone() end,
    }
end

--- Whether the user already said, in CWA's download, that the books belong on the start screen.
function Sync:isWanted()
    local look = self.plugin.look
    return look ~= nil and look:showsBooks()
end

function Sync:firstDone()
    if self.plugin.settings.first_sync == nil then return end
    self.plugin.settings.first_sync = nil
    self.plugin:save()
end

--- Now and then, while the file browser is up and Wi-Fi is on anyway. Shows nothing while it
-- works; a tap goes through as usual and stops it until next time.
function Sync:autoSync()
    local store, plugin = self.store, self.plugin
    if store:readSetting("synced") then self:firstDone() end -- paired again: the library is here
    if plugin.settings.first_sync and plugin.settings.paired and not self.busy and not plugin.ui.document then
        return self:firstSync()
    end
    if self.busy or store:readSetting("auto") == false or not (store:readSetting("synced") or store:readSetting("begun"))
            or plugin.settings.paired == nil or plugin.ui.document or self:hashedSidecars()
            or os.time() - (store:readSetting("tried") or 0) < AUTO_EVERY
            or not NetworkMgr:isConnected() then
        return
    end
    local server, auth = plugin.settings.server, plugin:auth()
    if not server or not auth then return end
    store:saveSetting("tried", os.time())
    Trapper:wrap(function()
        self.busy = true
        local ok, message, changed = pcall(self.run, self, server, auth, true)
        self.busy = false
        if changed then
            self:refresh()
            tell(message, 3)
        else
            logger.info("CWA library: automatic sync:", ok, message)
        end
    end)
end

function Sync:syncNow()
    if self.busy then return end
    local server, auth = self:account()
    if not server then return end
    if self:hashedSidecars() then
        -- KOReader then remembers the placeholder's checksum until it restarts, and would
        -- keep the real book's highlights under it.
        tell(_("The CWA library doesn't work while KOReader keeps book metadata in the \"hashdocsettings\" folder. Change that under Document > Book metadata location."))
        return
    end
    NetworkMgr:runWhenConnected(function()
        Trapper:wrap(function()
            self.busy = true
            self.store:saveSetting("tried", os.time())
            local first, before = self.plugin.settings.first_sync, self.store:readSetting("synced")
            self:firstDone()
            local ok, message, _changed, clean = pcall(self.run, self, server, auth)
            if ok and not before and self.store:readSetting("synced") then
                -- Books copied here by hand would otherwise be on the device twice.
                local searched, words, found = pcall(self.runFind, self, server, auth)
                if searched and (found or 0) > 0 then message = message and message .. "\n\n" .. words or words end
                if not searched then logger.warn("CWA library: search failed", words) end
            end
            self.busy = false
            if not ok then
                logger.err("CWA library: sync failed", message)
                message = T(_("Library sync failed: %1"), tostring(message))
            end
            if ok and lfs.attributes(self:folder(), "mode") == "directory" then self:offerZen() end
            self:refresh()
            -- Nobody asked for the first one: its good news goes by itself.
            if message then tell(message, first and clean and 5 or nil) end
        end)
    end)
end

--- One sync. Runs inside Trapper:wrap; returns the text to show at the end and whether any
-- file changed. ``quiet``: nothing on the screen, and nothing that needs an answer.
function Sync:run(server, auth, quiet)
    local store, folder = self.store, self:folder()
    if not self:sameAccount(server, auth, quiet) then return end
    local made, err = util.makePath(folder)
    if not made then return T(_("Could not make the folder %1: %2"), folder, tostring(err)) end
    self:tidyFolder()

    local card = not quiet and { title = _("Reading your CWA library") } or nil
    local shelves, why, answer = Extras.shelves(server, auth, card)
    if not shelves then
        if why == "stopped" then return _("Library sync stopped.") end
        return failure(why or nil, answer)
    end
    local sending = store:readSetting("send") ~= false
    local scope = Extras.scope(store:readSetting("scope") or "all", sending and shelves.send)
    local done, code, body = Card.run(function()
        return Client.get(server, API .. "/library?scope=" .. Client.escape(scope), auth)
    end, card)
    if not done then return _("Library sync stopped.") end
    if code ~= 200 then return failure(code, body) end
    if not Library.valid_index(body) then return _("CWA's book list arrived incomplete. Nothing was changed.") end

    local books = self:books()
    local removed, notes = self:cleanUp(body.books, quiet)
    local fetch = Library.plan_sync(body.books, books, function(name) return size_of(self:path(name)) end,
                                    sending and Extras.wanted(shelves) or {})
    store:flush()
    local chosen = store:readSetting("scope") or store:readSetting("synced") or self:isWanted()
    local limit = math.max(chosen and ASK_ABOVE or ASK_FIRST, tonumber(store:readSetting("begun")) or 0)
    if quiet and #fetch > limit then return "too many books to add without asking", removed > 0 end
    if #fetch > limit and not Trapper:confirm(
            T(_("%1 books would go on this device, about %2 MB of covers. Choosing shelves under \"Books on this device\" makes it quicker.\n\nGo on with all of them?"),
              #fetch, megabytes(#fetch * 40 * 1024)), _("Cancel"), _("Go on")) then
        return nil, removed > 0
    end
    -- Broken off from here on, the next automatic sync carries on, with as many books as this one.
    if not quiet and not store:readSetting("synced") then store:saveSetting("begun", #fetch) end

    local added = 0
    for _i, ids in ipairs(Library.batches(fetch, BATCH)) do
        local free = free_space(folder)
        if free and free < KEEP_FREE then
            return count("The device is almost full, so the sync stopped after 1 book.",
                "The device is almost full, so the sync stopped after %1 books.", added), true
        end
        local finished, results, problem = Card.run(function()
            return self:fetchBatch(server, auth, ids)
        end, not quiet and { title = _("Adding your CWA books"),
                             progress = Card.count(added, #fetch, T(_("%1 of %2"), added, #fetch)) } or nil)
        if finished and type(results) == "table" then
            for _j, got in ipairs(results) do
                if self:place(got) then added = added + 1 end
            end
            store:flush()
        end
        if not finished then
            return count("Stopped after 1 book. Carry on with \"Sync library now\" under CWA > CWA library on this device, or it goes on by itself in a few hours.",
                "Stopped after %1 books. Carry on with \"Sync library now\" under CWA > CWA library on this device, or it goes on by itself in a few hours.", added), added + removed > 0
        elseif type(results) ~= "table" or problem then
            return T(_("%1\n\n%2 books were added. Carry on with \"Sync library now\" under CWA > CWA library on this device, or it goes on by itself in a few hours."),
                     problem or _("The download broke off."), added), added + removed > 0
        end
    end
    store:saveSetting("synced", os.time())
    store:saveSetting("begun", nil)
    store:flush()
    local sent, problem = 0, nil
    if sending then sent, problem = Extras.sendToDevice(self, server, auth, shelves, quiet) end
    if store:readSetting("collections_on") ~= false then Extras.collections(self, shelves) end
    if not problem then
        problem = Extras.statuses(self, server, auth, body.books,
                                  not quiet and { title = _("Comparing read status") } or nil)
    end
    if problem and problem ~= "stopped" then table.insert(notes, problem) end
    text = {}
    if sent > 0 then table.insert(text, count("1 book downloaded from your Send to device shelf.",
                "%1 books downloaded from your Send to device shelf.", sent)) end
    if added > 0 then table.insert(text, count("1 CWA book added or updated.",
                "%1 CWA books added or updated.", added)) end
    if removed > 0 then table.insert(text, count("1 book removed that left your CWA library.",
                "%1 books removed that left your CWA library.", removed)) end
    local changed = #self:outdatedBooks()
    if changed > 0 then
        table.insert(text, count("1 downloaded book was edited in CWA. \"Update changed books\" fetches it again.",
                "%1 downloaded books were edited in CWA. \"Update changed books\" fetches them again.", changed))
    end
    if #text == 0 then table.insert(text, _("The CWA library is up to date.")) end
    for _i, note in ipairs(notes) do table.insert(text, note) end
    if (tonumber(body.skipped) or 0) > 0 then
        table.insert(text, count("1 book has no format this device can take (EPUB, KEPUB, PDF or CBZ).",
                "%1 books have no format this device can take (EPUB, KEPUB, PDF or CBZ).", body.skipped))
    end
    return table.concat(text, "\n\n"), added + removed + sent > 0, #notes == 0 and (tonumber(body.skipped) or 0) == 0
end

--- Remove one of our files, and what KOReader lists it in. Its sidecar stays: the place and
-- highlights are there again if the book comes back.
function Sync:removeFile(path)
    local ok, err = os.remove(path)
    if not ok then
        logger.warn("CWA library: could not remove", path, err)
        return false
    end
    self:forgetCover(path)
    pcall(function() require("readhistory"):fileDeleted(path) end)
    pcall(function() require("readcollection"):removeItem(path) end)
    return true
end

--- Remove books that left the user's list. Returns how many, and lines to show about the rest.
function Sync:cleanUp(index, quiet)
    local books, notes = self:books(), {}
    local plan = Library.plan_cleanup(index, books, function(name) return file_facts(self:path(name)) end)
    if plan.total == 0 then return 0, notes end
    local question = { count("1 book on this device is no longer in your CWA library, or not in the shelves you chose. Remove it?",
                "%1 books on this device are no longer in your CWA library, or not in the shelves you chose. Remove them?", plan.total) }
    if #plan.downloads > 0 then
        table.insert(question, count("1 of them is a downloaded book.",
                "%1 of them are downloaded books.", #plan.downloads))
    end
    table.insert(question, _("Your reading places and highlights are kept."))
    if plan.ask and (quiet or not Trapper:confirm(table.concat(question, "\n\n"), _("Keep them"), _("Remove"))) then
        return 0, { count("1 book that left your CWA library is still here.",
                "%1 books that left your CWA library are still here.", plan.total) }
    end
    local removed, waiting, kept = 0, 0, 0
    for _i, id in ipairs(plan.placeholders) do
        local path = self:path(books[id].name)
        if not is_placeholder_file(path) then
            books[id].state = "yours"
        elseif self:removeFile(path) then
            books[id] = nil
            removed = removed + 1
        end
    end
    if #plan.downloads > 0 then self.plugin:flushPending() end
    local open_file = self:openFile()
    for _i, id in ipairs(plan.downloads) do
        local book = books[id]
        local path = self:path(book.name)
        local unsent = Library.unsent_highlights(DocSettings:open(path).data)
        if path == open_file or unsent == "unsent" then
            waiting = waiting + 1 -- looked at again at the next sync
        elseif unsent or util.partialMD5(path) ~= book.md5 then
            book.state = "yours"
            kept = kept + 1
        elseif self:removeFile(path) then
            self.plugin:pending(path, nil) -- nothing left to send, checked above
            pcall(self.dropDetails, self, path, book)
            books[id] = nil
            removed = removed + 1
        end
    end
    if waiting > 0 then
        table.insert(notes, count("1 book that left your CWA library stays until it is closed and its highlights are sent.",
                "%1 books that left your CWA library stay until they are closed and their highlights are sent.", waiting))
    end
    if kept > 0 then
        table.insert(notes, count("1 book left your CWA library but was changed or highlighted here, so it stays as your own.",
                "%1 books left your CWA library but were changed or highlighted here, so they stay as your own.", kept))
    end
    return removed, notes
end

--- Whether the library here is this account's. Another account takes it over once the user
-- agrees: placeholders go, downloads stay as the user's own files.
function Sync:sameAccount(server, auth, quiet)
    local store = self.store
    local account = server .. "|" .. auth.username
    local before = store:readSetting("account", account)
    if before == account then return true end
    if quiet then return false end
    local other_server = before:sub(1, #server + 1) ~= server .. "|"
    if other_server and before:sub(-#auth.username - 1) == "|" .. auth.username and Trapper:confirm(
            T(_("This device was paired with %1 before. Is %2 the same CWA at a new address?"),
              before:sub(1, -#auth.username - 2), server), _("No"), _("Yes")) then
        store:saveSetting("account", account)
        return true
    end
    if not Trapper:confirm(
            _("The CWA library on this device belongs to another account. Replace it with this one?\n\nBooks you downloaded stay as your own files."),
            _("Cancel"), _("Replace")) then
        return false
    end
    -- On another server the number in a file's name means another book.
    local foreign = store:readSetting("foreign", {})
    local mine = {}
    for id, book in pairs(self:books()) do
        local path = self:path(book.name)
        if book.state == "placeholder" and is_placeholder_file(path) then
            self:removeFile(path)
        elseif book.state ~= "hidden" and size_of(path) then
            if other_server then
                foreign[book.name] = true
            else
                if book.state ~= "elsewhere" then book.state = "yours" end
                mine[id] = book
            end
        end
    end
    store:saveSetting("books", mine)
    store:saveSetting("scope", nil)
    store:saveSetting("scopes", nil)
    store:saveSetting("collections", nil) -- they stay, as the user's own
    store:saveSetting("account", account)
    store:flush()
    return true
end

--- In the subprocess: details and placeholder files for a few books.
-- Returns what arrived and, when something went wrong, why.
function Sync:fetchBatch(server, auth, ids)
    local code, body = Client.post(server, API .. "/library/books", { ids = ids }, auth)
    if code ~= 200 or type(body) ~= "table" or type(body.books) ~= "table" then
        return {}, failure(code, body)
    end
    local results = {}
    for _i, book in ipairs(body.books) do
        local part = self:path(PART_PREFIX .. tostring(book.id))
        local got, why = Client.download(server, API .. "/books/" .. tostring(book.id) .. "/placeholder", auth, part)
        if got == 200 then
            table.insert(results, { id = book.id, version = book.version, name = book.file_name,
                                    book_size = book.size, part = part, info = Library.book_info(book) })
        elseif got ~= 404 then -- 404: it left the library a moment ago
            return results, failure(got, why)
        end
    end
    return results
end

--- Put a fetched placeholder under its name, unless something that isn't ours is there.
function Sync:place(got)
    local books = self:books()
    local book = books[got.id]
    local name = book and book.name or got.name
    -- The name stays, unless the book has another format now: KOReader goes by the ending, and
    -- would take an EPUB for a comic or a PDF.
    local old
    if book and type(got.name) == "string" and Library.ending(name) ~= Library.ending(got.name) then
        name, old = got.name, self:path(name)
    end
    if not Library.safe_name(name) or Library.id_from_name(name) ~= got.id or not is_placeholder_file(got.part) then
        logger.warn("CWA library: refused the placeholder of book", got.id, name)
        os.remove(got.part)
        return false
    end
    local path = self:path(name)
    if lfs.attributes(path, "mode") and not is_placeholder_file(path) then
        os.remove(got.part)
        books[got.id] = { name = name, version = got.version, state = "yours" }
        if old and is_placeholder_file(old) then self:removeFile(old) end
        return false
    end
    if not size_of(path) then Extras.forgetInCollections(self, got.id) end
    pcall(self.dropDetails, self, path, book)
    local ok, err = os.rename(got.part, path)
    if not ok then error(err) end
    if old and is_placeholder_file(old) then self:removeFile(old) end
    book = book or {}
    books[got.id] = { name = name, version = got.version, state = "placeholder", size = size_of(path),
                      book_size = got.book_size, info = got.info, sent = book.sent, status = book.status, here = book.here }
    self:forgetCover(path)
    return true
end

--- Look through the folder before a sync: remove what an interrupted one left (only names
-- we make), and take up files whose record was lost, so a retitled book isn't added twice.
function Sync:tidyFolder()
    local folder, books = self:folder(), self:books()
    local foreign = self.store:readSetting("foreign") or {}
    local names = {}
    for name in lfs.dir(folder) do table.insert(names, name) end
    for _i, name in ipairs(names) do
        local id = Library.id_from_name(name)
        if name:sub(1, #PART_PREFIX) == PART_PREFIX then
            os.remove(folder .. "/" .. name)
        elseif id and not books[id] and not foreign[name] and size_of(folder .. "/" .. name) then
            local ours = is_placeholder_file(folder .. "/" .. name)
            books[id] = { name = name, state = ours and "placeholder" or "yours", size = size_of(folder .. "/" .. name) }
        end
    end
end

--- KOReader never notices that a file changed: without this the badge stays on the cover.
function Sync:forgetCover(path)
    UIManager:broadcastEvent(Event:new("InvalidateMetadataCache", path))
    Bookshelf.forgetCover(path)
    self:forgetStatus(path)
end

function Sync:forgetStatus(path)
    Zen.tell("changed", { path })
    local ok, BookList = pcall(require, "ui/widget/booklist")
    if ok and BookList.resetBookInfoCache then BookList.resetBookInfoCache(path) end
end

function Sync:refresh()
    local FileManager = require("apps/filemanager/filemanager")
    if FileManager.instance then FileManager.instance:onRefresh() end
    Bookshelf.changed()
end

-- Opening a placeholder ------------------------------------------------------

function Sync:hookOpen()
    local ReaderUI = require("apps/reader/readerui")
    if ReaderUI.cwa_library_hook then return end
    ReaderUI.cwa_library_hook = true
    local show_reader = ReaderUI.showReader
    function ReaderUI.showReader(reader, file, ...)
        local name = self:placeholderName(file)
        if not name then return show_reader(reader, file, ...) end
        self:open(file, name, ...)
    end
end

--- Put back the sidecar of a book whose placeholder KOReader opened by itself.
function Sync:restoreSidecar(file)
    local kept = self.kept
    self.kept = nil
    if not kept or kept.file ~= file then return end
    local settings = DocSettings:open(file)
    settings.data = kept.data
    settings:flush()
end

--- A book's title and author as people write them; without details, the name of its file.
local function names(name, info)
    local title = info and info.title or name:gsub("%s*%[%d+%]%.[%w.]+$", "")
    return title, info and info.authors and info.authors:gsub("\n", ", ") or nil
end

function Sync:open(file, name, ...)
    self:restoreSidecar(file)
    local ReaderUI = require("apps/reader/readerui")
    local FileManager = require("apps/filemanager/filemanager")
    if not ReaderUI.instance and not FileManager.instance then
        -- The last book is closed already: without this a download that fails, or a Wi-Fi
        -- prompt that is cancelled, would leave an empty screen.
        ReaderUI:showFileManager(file)
    end
    if self.busy then return end
    local server, auth = self:account()
    if not server then return end
    local args = { n = select("#", ...), ... }
    NetworkMgr:runWhenConnected(function()
        Trapper:wrap(function()
            self.busy = true
            local ok, problem = pcall(self.download, self, server, auth, file, name)
            self.busy = false
            if not ok then
                logger.err("CWA library: download failed", problem)
                problem = T(_("The download failed: %1"), tostring(problem))
            end
            if problem then
                if problem ~= "stopped" then tell(problem) end
                return
            end
            Bookshelf.downloaded(file)
            -- Outside this coroutine: opening a book starts its own.
            UIManager:nextTick(function()
                -- Asked to open it without KOReader's own message.
                if args[2] then Card.opening(names(name, (self:books()[Library.id_from_name(name)] or {}).info)) end
                ReaderUI:showReader(file, unpack(args, 1, args.n))
            end)
        end)
    end)
end

-- Updating a download --------------------------------------------------------

--- The downloaded book at this path that has changed in CWA since, as id and record.
function Sync:outdated(file)
    local dir, name = file:match("^(.*)/([^/]+)$")
    local id = dir and Library.id_from_name(name)
    local book = id and dir == self:folder() and self:books()[id]
    if book and book.name == name and book.state == "downloaded" and book.newer then return id, book end
end

function Sync:updateRow(file)
    if not self:outdated(file) then return nil end
    return { {
        text = _("Update this book from CWA"),
        callback = function()
            -- The file browser, history, collections and ZenOS each keep their dialog
            -- somewhere else, but it is always the window on top.
            local dialog = UIManager:getTopmostVisibleWidget()
            if dialog and dialog.buttons then UIManager:close(dialog) end
            self:update(file)
        end,
    } }
end

--- Fetch a download again because the book changed in CWA. Its place and highlights stay.
function Sync:update(file)
    if self.busy then return end
    local server, auth = self:account()
    if not server then return end
    NetworkMgr:runWhenConnected(function()
        Trapper:wrap(function()
            self.busy = true
            local ok, message = pcall(self.runUpdate, self, server, auth, file)
            self.busy = false
            if not ok then
                logger.err("CWA library: update failed", message)
                message = T(_("The update failed: %1"), tostring(message))
            end
            self:refresh()
            if message and message ~= "stopped" then tell(message) end
        end)
    end)
end

function Sync:runUpdate(server, auth, file)
    local _id, book = self:outdated(file)
    if not book then return _("This book is up to date.") end
    if file == self:openFile() then return _("Close the book first.") end
    local facts = file_facts(file)
    if not facts or not Library.unchanged(book, facts) or util.partialMD5(file) ~= book.md5 then
        return _("This file was changed on this device, so it isn't replaced.")
    end
    if not Trapper:confirm(T(_("Download %1 again?\n\nYour place and highlights are kept. If the text itself changed, they can end up in a slightly different spot."),
                             book.name), _("Cancel"), _("Update")) then
        return "stopped"
    end
    self.plugin:flushPending()
    if Library.unsent_highlights(DocSettings:open(file).data) == "unsent" then
        return _("Some highlights in this book haven't reached CWA yet. Open it once with Wi-Fi on, then update it.")
    end
    return self:download(server, auth, file, book.name, false, book.md5) or T(_("%1 is up to date now."), book.name)
end

function Sync:outdatedBooks()
    local files = {}
    for _id, book in pairs(self:books()) do
        if book.state == "downloaded" and book.newer then table.insert(files, self:path(book.name)) end
    end
    table.sort(files)
    return files
end

function Sync:updateMenu()
    local items = {}
    for _i, file in ipairs(self:outdatedBooks()) do
        table.insert(items, { text = file:match("([^/]+)$"), callback = function() self:update(file) end })
    end
    return items
end

--- What stands on the screen during a download. The file grows on the disk, which tells how far it is.
function Sync:downloadCard(name, book, part)
    local title, author = names(name, book.info)
    local total = tonumber(book.book_size) or 0
    return { label = _("Downloading from CWA"), title = title, author = author, progress = function()
        local size = size_of(part) or 0
        -- CWA writes the details into the file on its way, so it can end up a little larger.
        if math.max(size, total) < 1024 * 1024 then
            if total <= size then return size, size, T(_("%1 KB"), math.ceil(size / 1024)) end
            return size, total, T(_("%1 of %2 KB"), math.ceil(size / 1024), math.ceil(total / 1024))
        end
        if total <= size then return size, size, T(_("%1 MB"), tenths(size)) end
        return size, total, T(_("%1 of %2 MB"), tenths(size), tenths(total))
    end }
end

--- Fetch the real book over its placeholder, or over the download with checksum ``replaces``.
-- Returns nil, or why it didn't work.
function Sync:download(server, auth, file, name, quiet, replaces)
    local id = Library.id_from_name(name)
    local books = self:books()
    local book = books[id] or {}
    local free, need = free_space(self:folder()), (tonumber(book.book_size) or 0) * 1.1 + 20 * 1024 * 1024
    if free and free < need then
        return T(_("Not enough space for this book: it needs %1 MB and %2 MB are free."), megabytes(need), megabytes(free))
    end
    local part = self:path(PART_PREFIX .. id)
    local cover = part .. ".jpg"
    local base = API .. "/books/" .. id
    local done, code, why, place, has_cover = Card.run(function()
        if not Client.reachable(server) then return "unreachable" end
        local got, reason = Client.download(server, base .. "/file?ending=" .. Library.ending(name), auth, part)
        if got ~= 200 then return got or false, reason end
        local place_code, body = Client.get(server, base .. "/place", auth)
        local cover_code = is_paged(file) and Client.download(server, base .. "/cover", auth, cover)
        return got, nil, place_code == 200 and body or nil, cover_code == 200
    end, not quiet and self:downloadCard(name, book, part) or nil)
    if not done or code ~= 200 then
        os.remove(part)
        if not done then return "stopped" end
        if code == "unreachable" then
            return _("CWA can't be reached. Check the Wi-Fi. If it says it is connected, restart this device.")
        end
        if code == 404 then
            return type(why) == "table" and why.error and _("This book is no longer in your CWA library.")
                or _("CWA has no file for this book. It may be missing from the server's disk.")
        end
        return failure(code or nil, why)
    end
    local before, md5 = util.partialMD5(file), util.partialMD5(part)
    if replaces and before ~= replaces or not replaces and not self:placeholderName(file) then
        os.remove(part)
        return _("Another file took this book's place, so nothing was changed.")
    end
    local ok, err = os.rename(part, file)
    if not ok then
        os.remove(part)
        return T(_("Could not save the book: %1"), tostring(err))
    end
    books[id] = { name = name, version = book.newer or book.version, state = "downloaded", book_size = book.book_size, info = book.info,
                  size = size_of(file), mtime = lfs.attributes(file, "modification"), md5 = md5,
                  sent = book.sent, status = book.status, here = book.here, cover = book.cover, details = book.details }
    if is_paged(file) then
        local kept, trouble = pcall(self.keepDetails, self, file, books[id], has_cover and cover or nil)
        if not kept then logger.warn("CWA library: could not keep CWA's cover for", file, trouble) end
        os.remove(cover)
    end
    self.store:flush()
    local settled, problem = pcall(self.settle, self, file, id, not replaces and before or nil, md5, place)
    if not settled then logger.warn("CWA library: could not set the place in", file, problem) end
    self:forgetCover(file)
end

--- PDFs and comics come as they are stored, and KOReader would show the first page and the
--- title and author someone once put in the file. It keeps a cover and details of the user's own
--- beside a book: CWA's go there, unless the user changed them.
function Sync:keepDetails(file, book, cover)
    local found = DocSettings:findCustomCoverFile(file)
    if cover and (not found or util.partialMD5(found) == book.cover) then
        if found then os.remove(found) end
        DocSettings:flushCustomCover(file, cover)
        book.cover = util.partialMD5(cover)
    end
    found = DocSettings:findCustomMetadataFile(file)
    local info = book.info
    if info and (not found or util.partialMD5(found) == book.details) then
        local own = DocSettings.openSettingsFile()
        own:saveSetting("doc_props", {}) -- KOReader reads the file's own later
        own:saveSetting("custom_props", { title = info.title, authors = info.authors, keywords = info.tags,
                                          series = info.series, series_index = info.series_index })
        own:flushCustomMetadata(file)
        found = DocSettings:findCustomMetadataFile(file)
        book.details = found and util.partialMD5(found)
    end
end

--- The placeholder has a cover of its own, with the download badge.
function Sync:dropDetails(file, book)
    if not book or not (book.cover or book.details) then return end
    local cover, details = DocSettings:findCustomCoverFile(file), DocSettings:findCustomMetadataFile(file)
    if cover and util.partialMD5(cover) == book.cover then os.remove(cover) end
    if details and util.partialMD5(details) == book.details then os.remove(details) end
end

--- Write the reading place, and forget what KOReader noted about the placeholder.
function Sync:settle(file, id, placeholder_md5, md5, place)
    local paged = is_paged(file)
    local dom_version
    if not paged then
        local ok, version = pcall(function()
            return require("document/credocument"):engineInit().getLatestDomVersion()
        end)
        dom_version = ok and version or nil
    end
    local settings = DocSettings:open(file)
    local data, worth_saving = Library.sidecar_after_swap(settings.data, {
        book_id = id, placeholder_md5 = placeholder_md5, md5 = md5, place = place, paged = paged,
        dom_version = dom_version })
    if worth_saving then
        settings.data = data
        settings:flush()
    end
end

--- A placeholder opened without the hook: KOReader reopens the last book at start before
-- plugins load. Returns true when it was one.
function Sync:onReaderReady(ui)
    local file = ui.document and ui.document.file
    if not self:placeholderName(file) then
        if file and file == Bookshelf.fresh then -- once the first page is there
            UIManager:scheduleIn(5, function()
                if Bookshelf.fresh == file and ui.document and ui.document.file == file then Bookshelf.readCover(file) end
            end)
        end
        return false
    end
    -- A deleted download left its place and highlights in the sidecar, and closing the
    -- placeholder would write over them. The file still has them as they were.
    local md5 = ui.doc_settings:readSetting("partial_md5_checksum")
    if md5 and md5 ~= util.partialMD5(file) then
        self.kept = { file = file, data = DocSettings:open(file).data }
    end
    -- Its two pages must not become the book's progress. Progress sync skips a push made
    -- right after the last one; without a checksum nothing else can name the book.
    if ui.kosync then ui.kosync.push_timestamp = UIManager:getElapsedTimeSinceBoot() end
    ui.doc_settings:delSetting("partial_md5_checksum")
    UIManager:nextTick(function() ui:switchDocument(file) end)
    return true
end

-- Menu -----------------------------------------------------------------------

function Sync:showFolder()
    if lfs.attributes(self:folder(), "mode") ~= "directory" then
        tell(_("Sync the library first."))
        return
    end
    local FileManager = require("apps/filemanager/filemanager")
    if FileManager.instance then
        if Zen.openFolder(self:folder()) then return end
        FileManager.instance.file_chooser:changeToPath(self:folder())
    else
        self.plugin.ui:onClose()
        FileManager:showFiles(self:folder())
    end
end

local function split(scope)
    local set = {}
    for part in (scope or "all"):gmatch("[^,]+") do set[part] = true end
    return set
end

function Sync:toggleScope(scope)
    local set = split(self.store:readSetting("scope"))
    if scope == "all" then
        set = { all = true }
    else
        set.all = nil
        set[scope] = not set[scope] or nil
        if not next(set) then set.all = true end
    end
    local parts = {}
    for part in pairs(set) do table.insert(parts, part) end
    table.sort(parts)
    self.store:saveSetting("scope", table.concat(parts, ","))
    self.store:flush()
end

function Sync:scopeMenu()
    local server, auth = self.plugin.settings.server, self.plugin:auth()
    if server and auth and NetworkMgr:isConnected() then
        local code, body = Client.get(server, API .. "/library/scopes", auth)
        if code == 200 and type(body) == "table" then self.store:saveSetting("scopes", body) end
    end
    local scopes = self.store:readSetting("scopes") or {}
    local function entry(text, scope)
        return {
            text = text,
            checked_func = function() return split(self.store:readSetting("scope"))[scope] == true end,
            callback = function() self:toggleScope(scope) end,
        }
    end
    local items = { entry(_("My whole library"), "all") }
    for _i, group in ipairs({ { "libraries", _("Library: %1") }, { "shelves", _("Shelf: %1") },
                              { "magic_shelves", _("Magic shelf: %1") } }) do
        for _j, row in ipairs(scopes[group[1]] or {}) do
            table.insert(items, entry(T(group[2], row.name), row.scope))
        end
    end
    -- A choice that is gone in CWA stops the sync, so it has to be possible to take it off.
    local known = {}
    for _i, group in ipairs({ "libraries", "shelves", "magic_shelves" }) do
        for _j, row in ipairs(scopes[group] or {}) do known[row.scope] = true end
    end
    for scope in pairs(split(self.store:readSetting("scope"))) do
        if scope ~= "all" and not known[scope] then
            table.insert(items, entry(T(_("No longer in CWA (%1)"), scope), scope))
        end
    end
    return items
end

--- Placeholders the user deleted, by id.
function Sync:hiddenBooks()
    local ids = {}
    for id, book in pairs(self:books()) do
        if book.state == "hidden" then table.insert(ids, id) end
    end
    return ids
end

function Sync:bringBack()
    for _i, id in ipairs(self:hiddenBooks()) do self:books()[id] = nil end
    self:syncNow()
end

--- Look for CWA books the user already has on the device, by checksum, so they need no
-- placeholder. Such a file is only ever read. The first sync does this by itself; here it is asked for.
function Sync:findBooks()
    if self.busy then return end
    local server, auth = self:account()
    if not server then return end
    NetworkMgr:runWhenConnected(function()
        Trapper:wrap(function()
            self.busy = true
            local ok, message = pcall(self.runFind, self, server, auth)
            self.busy = false
            if not ok then
                logger.err("CWA library: search failed", message)
                message = T(_("The search failed: %1"), tostring(message))
            end
            self:refresh()
            tell(message)
        end)
    end)
end

--- Returns what to say, and how many were found.
function Sync:runFind(server, auth)
    local books, folder = self:books(), self:folder()
    local known = {}
    for _id, book in pairs(books) do known[self:path(book.name)] = true end
    local root = Device.home_dir or DataStorage:getFullDataDir()
    local paths = {}
    local function scan(dir)
        local ok, iter, handle = pcall(lfs.dir, dir)
        if not ok then return end
        for name in iter, handle do
            local path = dir .. "/" .. name
            if name:sub(1, 1) ~= "." and path ~= folder then
                local mode = lfs.symlinkattributes(path, "mode")
                if mode == "directory" and not name:match("%.sdr$") then
                    scan(path)
                elseif mode == "file" and not known[path]
                        and (name:lower():match("%.epub$") or name:lower():match("%.pdf$") or name:lower():match("%.cbz$")) then
                    table.insert(paths, path)
                end
            end
        end
    end
    scan(root)
    table.sort(paths)
    local found, looked = 0, 0
    for _i, batch in ipairs(Library.batches(paths, BATCH)) do
        local done, hits, problem = Card.run(function()
            local hits = {}
            for _j, path in ipairs(batch) do
                local code, body = Client.post(server, API .. "/match", { hash = util.partialMD5(path) }, auth)
                if code == 200 and type(body) == "table" and type(body.book_id) == "number" then
                    table.insert(hits, { id = body.book_id, path = path })
                elseif code ~= 404 then
                    return hits, failure(code, body)
                end
            end
            return hits
        end, { title = _("Looking for CWA books"),
               progress = Card.count(looked, #paths, T(_("%1 of %2 files"), looked, #paths)) })
        for _j, hit in ipairs(type(hits) == "table" and hits or {}) do
            local book = books[hit.id]
            local path = book and self:path(book.name)
            if not book or book.state == "placeholder" or book.state == "hidden" or not size_of(path) then
                if path and is_placeholder_file(path) then self:removeFile(path) end
                Extras.forgetInCollections(self, hit.id) -- its new path goes in at the next sync
                books[hit.id] = { name = hit.path, state = "elsewhere", status = book and book.status, here = book and book.here }
                found = found + 1
            end
        end
        self.store:flush()
        looked = looked + #batch
        if not done then return T(_("Stopped. %1 CWA books found so far."), found), found end
        if problem or type(hits) ~= "table" then
            return T(_("%1\n\n%2 CWA books found so far."), problem or _("The search broke off."), found), found
        end
    end
    if found == 0 then return _("No other CWA books found on this device."), 0 end
    return count("1 CWA book was already on this device, so it needs no placeholder.",
                "%1 CWA books were already on this device, so they need no placeholder.", found), found
end

function Sync:warnKoboImport()
    if not Device:isKobo() or self.store:isTrue("import_checked") then return false end
    local file = io.open("/mnt/onboard/.kobo/Kobo/Kobo eReader.conf", "r")
    local conf = file and file:read("*a") or ""
    if file then file:close() end
    if Library.kobo_skips_hidden(conf) then
        self.store:saveSetting("import_checked", true)
        return false
    end
    Dress.ask{
        title = _("Sync anyway?"),
        text = _("Kobo's own home screen may list these books too, because its ExcludeSyncFolders setting doesn't skip hidden folders."),
        ok_text = _("Sync"),
        ok_callback = function()
            self.store:saveSetting("import_checked", true)
            self:syncNow()
        end,
        cancel_callback = function() self:firstDone() end,
    }
    return true
end

--- A menu entry for a setting that is on unless turned off.
function Sync:switch(key, text, help_text)
    return {
        text = text,
        help_text = help_text,
        checked_func = function() return self.store:readSetting(key) ~= false end,
        callback = function()
            self.store:saveSetting(key, self.store:readSetting(key) == false)
            self.store:flush()
        end,
    }
end

--- Ask once whether ZenOS should list these books among its own. Its Library tab only shows the
-- home folder, so this is for the lists it builds from every home folder.
function Sync:offerZen()
    local ui, folder = self.plugin.ui, self:folder()
    if self.store:isTrue("zen_asked") or Zen.shows(ui, folder) ~= false then return end
    self.store:saveSetting("zen_asked", true)
    if self:isWanted() or Trapper:confirm(_("Show your CWA books in ZenOS's Authors and Series too?"), _("No"), _("Yes")) then
        Zen.show(ui, folder, true)
    end
end

function Sync:menu()
    local menu = self:menuItems()
    if Zen.shows(self.plugin.ui, self:folder()) ~= nil then
        table.insert(menu.sub_item_table, {
            text = _("Show in ZenOS's Authors and Series"),
            checked_func = function() return Zen.shows(self.plugin.ui, self:folder()) end,
            callback = function()
                local ui, folder = self.plugin.ui, self:folder()
                Zen.show(ui, folder, not Zen.shows(ui, folder))
            end,
        })
    end
    return menu
end

function Sync:menuItems()
    return {
        text = _("CWA library on this device"),
        sub_item_table = {
            {
                text = _("Sync library now"),
                enabled_func = function() return self.plugin.settings.paired ~= nil and not self.busy end,
                callback = function()
                    if not self:warnKoboImport() then self:syncNow() end
                end,
            },
            {
                text = _("Open the library folder"),
                callback = function() self:showFolder() end,
            },
            {
                text = _("Books on this device"),
                enabled_func = function() return self.plugin.settings.paired ~= nil end,
                sub_item_table_func = function() return self:scopeMenu() end,
            },
            self:switch("collections_on", _("Shelves as collections"),
                _("Your CWA shelves become KOReader collections. Collections you made yourself are never changed.")),
            self:switch("send", _("Download the \"Send to device\" shelf"),
                _("Books you put on that shelf in CWA download by themselves at the next sync.")),
            self:switch("auto", _("Sync the library automatically"),
                _("A few times a day, while Wi-Fi is on and no book is open.")),
            {
                text_func = function() return T(_("Update changed books (%1)"), #self:outdatedBooks()) end,
                help_text = _("Books you downloaded that were edited in CWA since. They are only replaced when you ask for it."),
                enabled_func = function() return self.plugin.settings.paired ~= nil and #self:outdatedBooks() > 0 end,
                sub_item_table_func = function() return self:updateMenu() end,
            },
            {
                text = _("Find CWA books already on this device"),
                enabled_func = function() return self.plugin.settings.paired ~= nil and not self.busy end,
                callback = function() self:findBooks() end,
            },
            {
                text_func = function() return T(_("Bring back deleted books (%1)"), #self:hiddenBooks()) end,
                enabled_func = function() return self.plugin.settings.paired ~= nil and #self:hiddenBooks() > 0 end,
                callback = function() self:bringBack() end,
            },
        },
    }
end

return Sync
