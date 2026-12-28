--[[--
CWA for KOReader: what KOReader's own sync can't do with Calibre-Web Automated.

* Pairing by QR code: the server makes this device a sync password and the plugin
  hands it to KOReader's Progress sync and OPDS catalog, which then do the progress
  syncing and the browsing. This plugin keeps no reading position of its own.
* Two-way highlights (cwahighlights.lua): highlights made here reach the web reader,
  Readest and other KOReader devices, and theirs appear here. Changes made offline
  are kept in the book's sidecar and sent at the next connection.
* The library (cwalibrarysync.lua): CWA's books as small placeholders that download when
  opened. Nothing is put on the device before "Sync library now" is tapped once.
* Reading times (cwatimes.lua): what KOReader's Reading statistics note goes to "My reading".
* Updates (cwaupdate.lua): a new version of this plugin comes from the server, over Wi-Fi.
* The set-up chosen in CWA (cwalook.lua): a download with Bookshelf, ZenOS or the Night Shelf
  look finishes itself here, after asking.
--]]

local Device = require("device")
local DocSettings = require("docsettings")
local Event = require("ui/event")
local InfoMessage = require("ui/widget/infomessage")
local InputDialog = require("ui/widget/inputdialog")
local NetworkMgr = require("ui/network/manager")
local UIManager = require("ui/uimanager")
local WidgetContainer = require("ui/widget/container/widgetcontainer")
local logger = require("logger")
local random = require("random")
local T = require("ffi/util").template
local _ = require("gettext")

local Client = require("cwaclient")
local Dress = require("cwadress")
local Highlights = require("cwahighlights")
local Setup = require("cwasetup")
local Times = require("cwatimes")
local Update = require("cwaupdate")

local LOST_AFTER = 3 -- unanswered pairing checks before saying so
local PUSH_BATCH = 200 -- highlights per request: CWA takes 500 at most, and has 20 seconds for them

if G_reader_settings:hasNot("device_id") then
    G_reader_settings:saveSetting("device_id", random.uuid())
end

local CWA = WidgetContainer:extend{
    name = "cwasync",
    version = "2.3.0",
    settings = nil,
    poll_task = nil,
    waiting = nil,
}

function CWA:init()
    self.settings = G_reader_settings:readSetting("cwasync", {})
    -- Plugin 1.x kept the account password here in plain text, for its own progress
    -- sync. Progress now goes through KOReader's Progress sync with a sync password,
    -- so only the address is kept.
    if self.settings.password ~= nil then
        self.settings = { server = self.settings.server, username = self.settings.username,
                          upgraded_from_1 = true }
        G_reader_settings:saveSetting("cwasync", self.settings)
    end
    if self.settings.paired then
        local ok, err = pcall(Setup.repair, self.ui)
        if not ok then logger.warn("CWA: could not check the Progress sync settings", err) end
        if not self.settings.sends_metadata then -- paired by a version that didn't turn it on
            ok, err = pcall(Setup.send_metadata, self.ui, self.settings.server)
            if ok then
                self.settings.sends_metadata = true
                self:save()
            else
                logger.warn("CWA: could not turn on the book details", err)
            end
        end
    end
    Times:attach(self)
    Update:attach(self)
    if not self.ui.document then self:whileOnline() end
    self.ui.menu:registerToMainMenu(self)
    local said, trouble = pcall(function() require("cwacard").sayGoodbye() end)
    if not said then logger.warn("CWA: no word on the way back to the Kindle", trouble) end
    local started, look = pcall(function()
        local Look = require("cwalook")
        Look:attach(self)
        return Look
    end)
    if started then self.look = look else logger.err("CWA: the look could not start", look) end
    -- It hooks into KOReader and ZenOS: if one of them changes, pairing and highlights go on.
    local ok, library = pcall(function()
        local Library = require("cwalibrarysync")
        Library:attach(self)
        return Library
    end)
    if not ok then
        logger.err("CWA: the library part could not start", library)
        return
    end
    self.library = library
    if not self.ui.document then
        self.library_task = function() library:autoSync() end
        UIManager:scheduleIn(5, self.library_task)
    end
end

--- What goes on by itself while Wi-Fi is on, a little apart from the highlights and the library.
function CWA:whileOnline()
    Times:soon(self.ui.document and 20 or 5)
    if not self.ui.document then
        self.update_task = self.update_task or function() Update:auto() end
        UIManager:unschedule(self.update_task)
        UIManager:scheduleIn(30, self.update_task)
    end
end

function CWA:save()
    G_reader_settings:saveSetting("cwasync", self.settings)
    G_reader_settings:flush()
end

-- Kobo and Kindle builds name a model by its codename (Kobo_monza); the user can rename
-- the device on the approval page.
function CWA:deviceName()
    local model = Device.friendly_name or Device.model or ""
    model = model:gsub("_", " ")
    if model == "" then return "KOReader" end
    return T("KOReader (%1)", model)
end

function CWA:addToMainMenu(menu_items)
    menu_items.cwa_pairing = {
        text = _("CWA"),
        sorting_hint = "tools",
        sub_item_table_func = function()
            local items = {
                {
                    text_func = function()
                        if self.settings.paired then
                            return T(_("Paired as %1"), self.settings.username or "?")
                        end
                        return _("Not paired")
                    end,
                    enabled = false,
                },
                {
                    text = self.settings.paired and _("Pair again") or _("Pair with CWA"),
                    callback = function() self:askServer() end,
                },
                {
                    text = _("Sync highlights now"),
                    enabled_func = function() return self.settings.paired ~= nil and self:canSyncHighlights() end,
                    callback = function()
                        NetworkMgr:runWhenOnline(function() self:syncHighlights(true) end)
                    end,
                },
                {
                    text = _("Sync highlights automatically"),
                    checked_func = function() return self.settings.highlights ~= false end,
                    callback = function()
                        self.settings.highlights = self.settings.highlights == false
                        self:save()
                    end,
                },
                {
                    text = _("Reading times"),
                    sub_item_table = {
                        {
                            text = _("Send reading times now"),
                            enabled_func = function() return self.settings.paired ~= nil end,
                            callback = function() Times:now() end,
                        },
                        {
                            text = _("Send reading times automatically"),
                            help_text = _("What KOReader's Reading statistics note goes to My reading in CWA after each book. Only you see it there."),
                            checked_func = function() return Times:isOn() end,
                            callback = function()
                                self.settings.reading_times = self.settings.reading_times == false
                                self:save()
                            end,
                        },
                    },
                },
                {
                    text = _("Look for a plugin update"),
                    enabled_func = function() return self.settings.paired ~= nil end,
                    callback = function() Update:now() end,
                },
                {
                    text = _("Server address"),
                    enabled_func = function() return self.settings.server ~= nil end,
                    callback = function()
                        UIManager:show(InfoMessage:new{ text = self.settings.server or "" })
                    end,
                },
                {
                    text = _("Forget this server"),
                    enabled_func = function() return self.settings.server ~= nil end,
                    callback = function() self:forget() end,
                },
            }
            if self.library then table.insert(items, 3, self.library:menu()) end
            if self.look and self.look:canApply() then table.insert(items, self.look:menu()) end
            return items
        end,
    }
end

function CWA:askServer()
    local dialog
    dialog = InputDialog:new{
        title = _("CWA server address"),
        description = _("The address you open CWA at, such as 192.168.1.20:8083."),
        input = self.settings.server or "",
        hint = "books.example.com",
        buttons = {{
            { text = _("Cancel"), id = "close", callback = function() UIManager:close(dialog) end },
            { text = _("Pair"), is_enter_default = true, callback = function()
                local server = Client.normalise_server(dialog:getInputText())
                UIManager:close(dialog)
                if server then self:startPairing(server) end
            end },
        }},
    }
    UIManager:show(dialog)
    dialog:onShowKeyboard()
end

--- Pair from the first start of a set-up download: the user said yes to all of it there, so
--- nothing more is asked here.
function CWA:pairWith(address)
    local server = Client.normalise_server(address)
    if not server then return self:askServer() end
    self.hands_off = true
    self:startPairing(server)
end

--- Whether letting the reading place sync by itself changes KOReader's Wi-Fi setting.
function CWA:changesWifi()
    local on, wifi = Setup.auto_progress(self.ui)
    return not on and wifi
end

function CWA:startPairing(server)
    NetworkMgr:runWhenConnected(function()
        local code, body = Client.post(server, "/api/sync/v1/pair/start", {
            device = self:deviceName(),
            device_id = G_reader_settings:readSetting("device_id"),
        })
        if code ~= 201 or not body or not body.poll_token then
            UIManager:show(InfoMessage:new{
                text = T(_("Could not start pairing with %1:\n%2"), server,
                         code and Client.error_message(code, body) or tostring(body)),
                -- The address may have been right for the computer only.
                dismiss_callback = self.hands_off and function() self:askServer() end or nil,
            })
            return
        end
        self.settings.server = server
        self:save()
        self:showCode(server, body)
    end)
end

function CWA:stopWaiting()
    self.waiting = nil
    if self.poll_task then
        UIManager:unschedule(self.poll_task)
        self.poll_task = nil
    end
    if self.code_dialog then
        UIManager:close(self.code_dialog)
        self.code_dialog = nil
    end
end

function CWA:showCode(server, pairing)
    self:stopWaiting()
    self.waiting = pairing
    self.code_dialog = Dress.code{
        title = _("Scan this with a phone that is signed in to CWA"),
        address = pairing.approve_url,
        code = pairing.code,
        note = _("Or open the address and approve this code. This screen goes on by itself."),
        buttons = {{ { text = _("Cancel"), callback = function() self:stopWaiting() end } }},
    }
    UIManager:show(self.code_dialog)
    local deadline = os.time() + (pairing.expires_in or 600)
    local interval = math.max(2, pairing.interval or 3)
    local misses = 0
    self.poll_task = function()
        if self.waiting ~= pairing then return end
        if os.time() > deadline then
            self:stopWaiting()
            UIManager:show(InfoMessage:new{ text = _("The pairing code expired. Start pairing again.") })
            return
        end
        local code, body = Client.post(server, "/api/sync/v1/pair/poll", { poll_token = pairing.poll_token })
        if self.waiting ~= pairing then return end
        if code == 200 and body and body.sync_password then
            self:stopWaiting()
            self:finish(server, body)
        elseif code == 410 then
            self:stopWaiting()
            UIManager:show(InfoMessage:new{ text = _("Pairing was refused or expired.") })
        else
            -- 202 while waiting; a dropped request just tries again, but say so once when
            -- it keeps failing. KOReader then offers to turn Wi-Fi back on.
            misses = code and 0 or misses + 1
            if misses == LOST_AFTER then
                UIManager:show(InfoMessage:new{
                    text = _("CWA can't be reached. Check the Wi-Fi: pairing goes on by itself once it is back."), timeout = 10 })
                if not NetworkMgr:isConnected() then NetworkMgr:runWhenConnected(function() end) end
            end
            UIManager:scheduleIn(interval, self.poll_task)
        end
    end
    UIManager:scheduleIn(interval, self.poll_task)
end

function CWA:finish(server, paired)
    local ok, err = pcall(function()
        Setup.progress_sync(self.ui, server, paired.kosync_path, paired.username, paired.sync_password)
        Setup.send_metadata(self.ui, server)
        Setup.opds_catalog(self.ui, server, paired.opds_path, paired.username, paired.sync_password)
    end)
    if not ok then
        logger.err("CWA: could not save the paired account", err)
        UIManager:show(InfoMessage:new{ text = T(_("Paired, but the settings could not be saved:\n%1"), tostring(err)) })
        return
    end
    self.settings.username = paired.username
    self.settings.paired = os.date("!%Y-%m-%dT%H:%M:%SZ")
    self.settings.upgraded_from_1 = nil
    self.settings.sends_metadata = true
    self.settings.times_sent = nil -- CWA keeps them for each pairing
    self.settings.first_sync = true -- the library comes by itself, see cwalibrarysync.lua
    self:save()
    if not self.hands_off then return self:offerAutoProgress(paired.username) end
    Setup.turn_on_auto_progress(self.ui)
    if Device:canRestart() then
        Setup.stop_cover_readers()
        UIManager:restartKOReader()
    else
        UIManager:show(InfoMessage:new{ text = _("Paired. Close KOReader and open it again: your books then come by themselves.") })
    end
end

--- KOReader's Progress sync only works by hand until this is on.
function CWA:offerAutoProgress(username)
    local on, wifi = Setup.auto_progress(self.ui)
    if on then return self:offerRestart(username) end
    local text = _("KOReader fetches your place when you open a book and sends it when you close it.")
    if wifi then
        text = text .. "\n\n" .. _("It will also switch Wi-Fi on without asking.")
    end
    Dress.ask{
        title = _("Keep your reading place in sync?"),
        text = text,
        ok_text = _("Turn on"),
        cancel_text = _("Not now"),
        ok_callback = function()
            Setup.turn_on_auto_progress(self.ui)
            self:offerRestart(username)
        end,
        cancel_callback = function() self:offerRestart(username) end,
    }
end

function CWA:offerRestart(username)
    Dress.ask{
        title = T(_("Paired as %1"), username),
        text = _("Your highlights and reading times now sync by themselves. Restart KOReader to finish?"),
        ok_text = _("Restart"),
        cancel_text = _("Later"),
        ok_callback = function()
            Setup.stop_cover_readers()
            UIManager:restartKOReader()
        end,
        cancel_callback = function() if self.library then self.library:autoSync() end end,
    }
end

function CWA:forget()
    Dress.ask{
        title = _("Forget this server?"),
        text = _("Your reading place keeps syncing until you revoke this device in CWA, under Settings > KOReader."),
        ok_text = _("Forget"),
        ok_callback = function()
            self:stopWaiting()
            -- What was asked once stays answered.
            self.settings = { look = self.settings.look, pairing_offered = self.settings.pairing_offered,
                              zenos_guide = self.settings.zenos_guide, reading_times = self.settings.reading_times }
            self:save()
        end,
    }
end

function CWA:onReaderReady()
    require("cwacard").opened()
    if self.library and self.library:onReaderReady(self.ui) then
        self.placeholder_open = true -- its highlights are the real book's: leave them alone
        return
    end
    if self.look then -- after ZenOS, which sets margins of its own once a book is open
        UIManager:scheduleIn(1, function()
            if self.ui.document then self.look:makeRoomIn(self.ui) end
        end)
    end
    if self.settings.upgraded_from_1 and not self.shown_upgrade_note then
        self.shown_upgrade_note = true
        Dress.ask{
            title = _("Pair with CWA again"),
            text = _("The new CWA plugin leaves your reading place to KOReader's own Progress sync. Pairing once sets it up."),
            ok_text = _("Pair now"),
            cancel_text = _("Later"),
            ok_callback = function() self:askServer() end,
        }
    end
    if self:autoHighlights() and NetworkMgr:isOnline() then
        UIManager:nextTick(function() self:syncHighlights(false) end)
    end
end

-- Highlight sync -------------------------------------------------------------

function CWA:autoHighlights()
    return self.settings.paired ~= nil and self.settings.highlights ~= false and self:canSyncHighlights()
end

-- Reflowable books only: in PDFs and other paged documents highlights are page boxes.
function CWA:canSyncHighlights()
    return not self.placeholder_open and self.ui.rolling ~= nil and self.ui.annotation ~= nil and self.ui.doc_settings ~= nil
end

--- The Progress sync account (username + MD5 key): CWA's sync API accepts it too.
function CWA:auth()
    return Setup.account(self.ui)
end

function CWA:clientPrefix()
    return "koreader:" .. tostring(G_reader_settings:readSetting("device_id"))
end

function CWA:pending(file, on)
    local pending = G_reader_settings:readSetting("cwasync_pending", {})
    pending[file] = on or nil
    G_reader_settings:saveSetting("cwasync_pending", pending)
end

function CWA:findBook(state, interactive)
    if state.book_id then return state.book_id end
    local doc_settings = self.ui.doc_settings
    local props = self.ui.doc_props or {}
    local file = self.ui.document.file or ""
    local code, body = Client.post(self.settings.server, "/api/sync/v1/match", {
        hash = doc_settings:readSetting("partial_md5_checksum"),
        title = props.title,
        authors = props.authors,
        filename = file:match("([^/]+)$"),
    }, self:auth())
    if code == 200 and body and body.book_id then
        state.book_id = body.book_id
        return state.book_id
    end
    if interactive then
        UIManager:show(InfoMessage:new{
            text = code == 404 and _("This book isn't in your CWA library, so its highlights stay on this device.")
                   or T(_("Could not reach CWA: %1"), code and Client.error_message(code, body) or tostring(body)),
        })
    end
end

function CWA:applyPull(plan, state)
    local annotation = self.ui.annotation
    local index_of = {}
    for i, item in ipairs(annotation.annotations) do index_of[Highlights.key(item)] = i end
    self.applying = true
    local removes = {}
    for _, key in ipairs(plan.remove) do
        if index_of[key] then table.insert(removes, index_of[key]) end
    end
    table.sort(removes, function(a, b) return a > b end)
    for _, index in ipairs(removes) do
        self.ui.bookmark:removeItemByIndex(index)
    end
    for key, change in pairs(plan.change) do
        for _, item in ipairs(annotation.annotations) do
            if Highlights.key(item) == key then
                item.note, item.color, item.drawer = change.note, change.color, change.drawer
                if change.text and change.text ~= "" then item.text = change.text end
                break
            end
        end
    end
    local document = self.ui.document
    for _, item in ipairs(plan.add) do
        if not document.isXPointerInDocument or document:isXPointerInDocument(item.pos0) then
            local index = annotation:addItem(item)
            self.ui:handleEvent(Event:new("AnnotationsModified",
                { item, nb_highlights_added = 1, index_modified = index }))
        else
            -- Not placeable in this copy of the book: forget it, or the next push would
            -- read its absence as a delete made here.
            state.map[Highlights.key(item)] = nil
        end
    end
    self.applying = nil
    if #plan.add + #removes > 0 or next(plan.change) then
        UIManager:setDirty(self.ui.dialog, "ui")
    end
end

function CWA:push(server, book_id, annotations, state)
    local ops, keys = Highlights.plan_push(annotations, state, self:clientPrefix(), "KOReader")
    for first = 1, #ops, PUSH_BATCH do
        local some, some_keys = {}, {}
        for i = first, math.min(first + PUSH_BATCH - 1, #ops) do
            table.insert(some, ops[i])
            table.insert(some_keys, keys[i])
        end
        local code, body = Client.post(server, "/api/sync/v1/books/" .. book_id .. "/annotations/batch",
                                       { ops = some }, self:auth())
        if code ~= 200 or not body or type(body.results) ~= "table" then
            logger.warn("CWA: highlight push failed", code)
            return false, code, body
        end
        Highlights.record(state, annotations, some, some_keys, body.results)
    end
    return true
end

function CWA:syncHighlights(interactive)
    if self.syncing or not self:canSyncHighlights() then return end
    if not self.settings.server or not self:auth() then
        if interactive then UIManager:show(InfoMessage:new{ text = _("Pair with CWA first.") }) end
        return
    end
    self.syncing = true
    local ok, err = pcall(function()
        local doc_settings = self.ui.doc_settings
        local file = self.ui.document.file
        local state = doc_settings:readSetting("cwasync") or Highlights.new_state()
        state.map = state.map or {}
        local book_id = self:findBook(state, interactive)
        if not book_id then return end
        local path = "/api/sync/v1/books/" .. book_id .. "/annotations?positions=xpointer"
        if state.cursor then path = path .. "&since=" .. Client.escape(state.cursor) end
        local code, body = Client.get(self.settings.server, path, self:auth())
        if code ~= 200 or not body or type(body.annotations) ~= "table" then
            self:pending(file, true)
            if interactive then
                UIManager:show(InfoMessage:new{
                    text = T(_("Could not sync highlights: %1"), code and Client.error_message(code, body) or tostring(body)),
                })
            end
            return
        end
        self:applyPull(Highlights.plan_pull(self.ui.annotation.annotations, state, body.annotations), state)
        state.cursor = body.now
        local pushed = self:push(self.settings.server, book_id, self.ui.annotation.annotations, state)
        doc_settings:saveSetting("cwasync", state)
        self:pending(file, not pushed)
        if interactive then
            UIManager:show(InfoMessage:new{ text = pushed and _("Highlights synced.") or _("Highlights will be sent at the next connection."), timeout = 3 })
        end
    end)
    self.syncing = nil
    if not ok then
        logger.err("CWA: highlight sync failed", err)
        if interactive then UIManager:show(InfoMessage:new{ text = T(_("Highlight sync failed: %1"), tostring(err)) }) end
    end
end

--- Send what books closed while offline still hold (the offline queue).
function CWA:flushPending()
    local pending = G_reader_settings:readSetting("cwasync_pending")
    if not pending or not next(pending) or not self.settings.server or not self:auth() then return end
    local open_file = self.ui.document and self.ui.document.file
    for file in pairs(pending) do
        if file ~= open_file then
            local ok, err = pcall(function()
                local doc_settings = DocSettings:open(file)
                local state = doc_settings:readSetting("cwasync")
                local annotations = doc_settings:readSetting("annotations") or {}
                if not state or not state.book_id then
                    self:pending(file, nil)
                    return
                end
                state.map = state.map or {}
                if self:push(self.settings.server, state.book_id, annotations, state) then
                    doc_settings:saveSetting("cwasync", state)
                    doc_settings:flush()
                    self:pending(file, nil)
                end
            end)
            if not ok then logger.warn("CWA: could not send queued highlights for", file, err) end
        end
    end
end

function CWA:onAnnotationsModified()
    if not self.applying and self:canSyncHighlights() and self.ui.document then
        self:pending(self.ui.document.file, true)
    end
end

function CWA:onCloseDocument()
    if self.library and self.ui.document and not self.ui.tearing_down then
        require("cwabookshelf").beforeShelf(self.ui.document.file)
    end
    if self:autoHighlights() and NetworkMgr:isOnline() then
        self:syncHighlights(false)
    end
    Times:soon(3)
end

function CWA:onNetworkConnected()
    self:whileOnline()
    if self.library then
        UIManager:nextTick(function() self.library:autoSync() end)
    end
    if self.settings.paired == nil or self.settings.highlights == false then return end
    UIManager:nextTick(function()
        if self:canSyncHighlights() then self:syncHighlights(false) end
        self:flushPending()
    end)
end

function CWA:onCloseWidget()
    self:stopWaiting()
    if self.library_task then UIManager:unschedule(self.library_task) end
    if self.look_task then UIManager:unschedule(self.look_task) end
    if self.update_task then UIManager:unschedule(self.update_task) end
    if self.look then self.look:stands() end
end

return CWA
