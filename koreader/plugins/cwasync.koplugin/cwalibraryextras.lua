--[[--
What a library sync does besides books: read status both ways, shelves as collections, and
the "Send to device" shelf, whose books download by themselves.

Called by cwalibrarysync.lua, which hands itself over as ``sync``. The decisions are in
cwalibrary.lua.
--]]

local DocSettings = require("docsettings")
local logger = require("logger")
local T = require("ffi/util").template
local _ = require("gettext")

local Card = require("cwacard")
local Client = require("cwaclient")
local Library = require("cwalibrary")
local Setup = require("cwasetup")
local Zen = require("cwazenos")

local API = "/api/sync/v1"
local OURS = { placeholder = true, downloaded = true }

local Extras = {}

--- The user's shelves, or nil and why. Asked before the index: the Send to device shelf has
-- to be in it.
function Extras.shelves(server, auth, card)
    local done, code, body = Card.run(function()
        return Client.get(server, API .. "/library/shelves", auth)
    end, card)
    if not done then return nil, "stopped" end
    if code ~= 200 or type(body) ~= "table" or type(body.shelves) ~= "table" then return nil, code or false, body end
    return body
end

--- The chosen books and those on the Send to device shelf.
function Extras.scope(scope, send)
    if scope == "all" or not send then return scope end
    local part = "shelf:" .. send
    if ("," .. scope .. ","):find("," .. part .. ",", 1, true) then return scope end
    return scope .. "," .. part
end

local function on_send_shelf(shelves)
    for _i, shelf in ipairs(shelves.shelves) do
        if shelf.id == shelves.send then return shelf.books end
    end
    return {}
end

--- The books on the Send to device shelf, as ``{ [id] = true }``.
function Extras.wanted(shelves)
    local wanted = {}
    for _i, id in ipairs(on_send_shelf(shelves)) do wanted[id] = true end
    return wanted
end

--- Download what is on the Send to device shelf, each book once. One the user deletes
-- afterwards stays a placeholder until it leaves the shelf. Returns how many, and what went wrong.
function Extras.sendToDevice(sync, server, auth, shelves, quiet)
    local on_shelf, order = Extras.wanted(shelves), on_send_shelf(shelves)
    local ok, err = pcall(Setup.stop_catalog_sync, sync.plugin.ui, server)
    if not ok then logger.warn("CWA library: could not look at the catalogs", err) end
    local books = sync:books()
    for id, book in pairs(books) do
        if not on_shelf[id] then book.sent = nil end
    end
    local count, failed = 0, nil
    for _i, id in ipairs(order) do
        local book = books[id]
        if book and book.state == "placeholder" and not book.sent then
            local problem = sync:download(server, auth, sync:path(book.name), book.name, quiet)
            if problem == "stopped" then return count, problem end
            if problem then
                -- One bad file shouldn't hold up the rest; a second one is likely the connection.
                if failed then return count, problem end
                failed = problem
            else
                books[id].sent = true
                sync.store:flush()
                count = count + 1
            end
        end
    end
    return count, failed
end

function Extras.collections(sync, shelves)
    local ReadCollection = require("readcollection")
    local books = sync:books()
    local known = sync.store:readSetting("collections", {})
    local steps = Library.plan_collections(shelves.shelves, known, function(id)
        local book = books[id]
        return book and book.state ~= "hidden" and sync:exists(book.name) and sync:path(book.name) or nil
    end, function(name) return ReadCollection.coll[name] ~= nil end)
    if #steps == 0 then return end
    for _i, step in ipairs(steps) do
        local op, name, arg = step[1], step[2], step[3]
        if op == "create" then
            ReadCollection:addCollection(name)
        elseif op == "rename" then
            ReadCollection:renameCollection(name, arg)
        elseif op == "add" then
            if not ReadCollection:isFileInCollection(arg, name) then ReadCollection:addItem(arg, name) end
        elseif op == "remove" then
            ReadCollection:removeItem(arg, name, true)
        elseif op == "drop" and next(ReadCollection.coll[name]) == nil then
            ReadCollection:removeCollection(name) -- still there when the user put books in it
        end
    end
    ReadCollection:write()
    sync.store:flush()
end

--- A placeholder came back for a book whose file was deleted: KOReader took the file out of
-- its collections then, which isn't the user taking it out of one.
function Extras.forgetInCollections(sync, id)
    for _shelf, ours in pairs(sync.store:readSetting("collections") or {}) do
        if ours.books then ours.books[id] = nil end
    end
end

--- Compare read status with CWA's, and put the progress made elsewhere on placeholders. In the
-- subprocess, as it looks for a sidecar per book.
-- Returns what went wrong, if anything; what was done until then is kept.
function Extras.statuses(sync, server, auth, index, card)
    local books, todo = sync:books(), {}
    local open_file = sync:openFile()
    for _i, row in ipairs(index) do
        local book = books[row[1]]
        if book and OURS[book.state] and sync:path(book.name) ~= open_file then
            table.insert(todo, { id = row[1], server = row[3] or "unread", path = sync:path(book.name),
                                 book = { status = book.status, here = book.here }, placeholder = book.state == "placeholder" })
        end
    end
    local done, results, problem_code, problem_body, reading = Card.run(function()
        local results = {}
        local reading_code, reading = Client.get(server, API .. "/library/reading", auth)
        if reading_code ~= 200 or type(reading) ~= "table" or type(reading.books) ~= "table" then
            return results, reading_code or false, reading
        end
        local percent = {}
        for _i, book in ipairs(reading.books) do percent[book.id] = tonumber(book.percentage) end
        for _i, item in ipairs(todo) do
            local settings = DocSettings:hasSidecarFile(item.path) and DocSettings:open(item.path) or nil
            local summary = settings and settings.data.summary
            local device = Library.device_status(summary)
            -- Opening a placeholder is not reading the book; marking it finished counts.
            if item.placeholder and device == "reading" and item.server ~= "finished" then device = nil end
            local step = Library.status_step(item.server, device, item.book)
            local status, written = item.server, nil
            if step == "send" then
                local code, body = Client.request("PUT", server, API .. "/books/" .. item.id .. "/status",
                                                  { status = device }, auth)
                if code ~= 200 and code ~= 404 then return results, code or false, body end
                status = device
            elseif step == "write" then
                settings = settings or DocSettings:open(item.path)
                summary = summary or {}
                summary.status = item.server == "finished" and "complete" or "reading"
                summary.modified = os.date("%Y-%m-%d")
                settings.data.summary = summary
                settings:flush()
                device, written = item.server, true
            end
            if item.placeholder and status == "reading" then
                settings = settings or DocSettings:open(item.path)
                written = Library.show_progress(settings.data, percent[item.id]) or written
                if written then settings:flush() end
            end
            if written or status ~= item.book.status or (device and device ~= item.book.here) then
                table.insert(results, { id = item.id, status = status, here = device, written = written })
            end
        end
        return results, nil, nil, reading.books
    end, card)
    for _i, got in ipairs(done and type(results) == "table" and results or {}) do
        local book = books[got.id]
        book.status, book.here = got.status, got.here or book.here
        if got.written then sync:forgetStatus(sync:path(book.name)) end
    end
    if done and type(reading) == "table" then sync.store:saveSetting("reading", reading) end
    sync.store:flush()
    Zen.tell("statusChanged")
    if not done then return "stopped" end
    if problem_code ~= nil then
        logger.warn("CWA library: read status not sent", problem_code)
        return T(_("Read status could not be synced: %1"),
                 problem_code and Client.error_message(problem_code, problem_body) or tostring(problem_body))
    end
end

return Extras
