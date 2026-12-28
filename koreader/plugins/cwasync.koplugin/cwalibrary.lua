--[[--
The CWA library on the device: what to do, decided without touching a file, the screen
or the network, so it can be tested off the device. cwalibrarysync.lua does the doing.

Each CWA book is one file in the library folder. ``books[id]`` remembers it:
``{ name, version, state, size, mtime, md5 }``, where ``state`` is

* ``placeholder``  the small stand-in CWA made; opening it downloads the book
* ``downloaded``   the real book, fetched by this plugin
* ``hidden``       a placeholder the user deleted: it doesn't come back
* ``yours``        a file this plugin didn't write, or one changed since; never touched while it is there
* ``elsewhere``    a copy the user already had; ``name`` is its whole path

``name`` never changes, even if the title does: KOReader files history and collections
by path.
--]]

local Highlights = require("cwahighlights")

local L = {}

--- The file inside every placeholder (cps/progress_syncing/placeholder.py).
L.MARKER = "META-INF/cwa-placeholder.json"

--- Whether the end of a file is a placeholder's: a zip directory, which lists names as plain
-- text, or the end of a PDF with the name in a comment.
function L.is_placeholder_tail(tail)
    return tail ~= nil and tail:find(L.MARKER, 1, true) ~= nil
        and (tail:find("PK\5\6", 1, true) or tail:find("%%EOF", 1, true)) ~= nil
end

--- The CWA id in a file name the server made: "Title - Author [12].epub".
function L.id_from_name(name)
    return tonumber((name or ""):match("%[(%d+)%]%.[%w.]+$"))
end

--- What KOReader opens a file as, by its name: "epub" (KEPUB too), "pdf" or "cbz".
function L.ending(name)
    return (name:match("%.(%w+)$") or ""):lower()
end

--- File names come from the server; one that could leave the folder or hide is refused.
function L.safe_name(name)
    return type(name) == "string" and name ~= "" and #name <= 255 and not name:find("[/%z\1-\31]")
        and name:sub(1, 1) ~= "." and L.id_from_name(name) ~= nil
end

--- What a sync has to fetch.
-- ``index`` is the server's ``{ {id, version, status}, ... }``. ``size_of(name)`` is the
-- size of a file in the folder, nil when it isn't there. Updates ``books`` for what the
-- user did since the last sync, and returns the ids whose placeholder to fetch.
-- ``wanted[id]``: on the Send to device shelf. That brings back a placeholder the user
-- deleted, except of a book that was sent already.
function L.plan_sync(index, books, size_of, wanted)
    local expected, present = 0, 0
    for _, book in pairs(books) do
        if book.state == "placeholder" or book.state == "downloaded" then
            expected = expected + 1
            if size_of(book.name) then present = present + 1 end
        end
    end
    -- An emptied folder is a fresh start, not a wish to hide every book.
    local wiped = expected > 1 and present == 0
    local fetch = {}
    for _, row in ipairs(index) do
        local id, version = row[1], row[2]
        local book = books[id]
        if not book then
            table.insert(fetch, id)
        elseif book.state == "placeholder" then
            local size = size_of(book.name)
            if not size then
                if wiped or (wanted[id] and not book.sent) then table.insert(fetch, id) else book.state = "hidden" end
            elseif size ~= book.size then
                book.state = "yours" -- someone put another file there
            elseif book.version ~= version then
                table.insert(fetch, id)
            end
        elseif book.state == "downloaded" then
            if not size_of(book.name) then
                table.insert(fetch, id) -- deleted here: back to a placeholder
            else
                -- Never replaced by itself, that could move highlights; the user can ask for it.
                -- What follows the dot only counts for placeholders.
                book.newer = tostring(book.version):gsub("%..*", "") ~= version:gsub("%..*", "") and version or nil
            end
        elseif book.state == "hidden" then
            if wanted[id] and not book.sent then
                books[id] = nil
                table.insert(fetch, id)
            end
        elseif (book.state == "elsewhere" or book.state == "yours") and not size_of(book.name) then
            books[id] = nil
            table.insert(fetch, id)
        end
    end
    return fetch
end

--- Whether a downloaded file is still the one that was saved. Its checksum is compared too,
-- just before it is removed. FAT keeps times to two seconds and can shift them by whole
-- hours when the clocks change.
function L.unchanged(book, file)
    if file.size ~= book.size then return false end
    if not book.mtime or not file.mtime then return true end
    local off = math.abs(file.mtime - book.mtime) % 3600
    return off <= 2 or off >= 3598
end

--- What ZenOS and Bookshelf list a book by, from the server's details, in the form KOReader stores it.
function L.book_info(book)
    local function text(value) return type(value) == "string" and value ~= "" and value or nil end
    local function lines(list) return type(list) == "table" and text(table.concat(list, "\n")) or nil end
    return { title = text(book.title), authors = lines(book.authors), tags = lines(book.tags), series = text(book.series),
             series_index = text(book.series) and tonumber(book.series_index) or nil }
end

--- What has to go because it left the user's CWA list.
-- ``file_of(name)`` gives ``{ size, mtime }`` or nil. Records without a file of ours are
-- dropped here; changed downloads become the user's. Returns the ids of placeholders and
-- of downloads to remove, and whether that is so many that the user must be asked.
function L.plan_cleanup(index, books, file_of)
    local listed = {}
    for _, row in ipairs(index) do listed[row[1]] = true end
    local plan = { placeholders = {}, downloads = {}, ask = false }
    local present, forget = 0, {}
    for id, book in pairs(books) do
        local ours = book.state == "placeholder" or book.state == "downloaded"
        local file = ours and file_of(book.name) or nil
        if file then present = present + 1 end
        if not listed[id] then
            if not file then
                table.insert(forget, id)
            elseif book.state == "placeholder" then
                table.insert(plan.placeholders, id)
            elseif L.unchanged(book, file) then
                table.insert(plan.downloads, id)
            else
                book.state = "yours"
            end
        end
    end
    for _, id in ipairs(forget) do books[id] = nil end
    table.sort(plan.placeholders)
    table.sort(plan.downloads)
    plan.total = #plan.placeholders + #plan.downloads
    plan.ask = plan.total > 0 and (#index == 0 or (plan.total > 20 and plan.total > present / 4))
    return plan
end

--- Whether a sidecar holds highlights CWA doesn't have: "unsent" when a sync can still send
-- them, "never" for highlights in PDFs and comics, which CWA can't take.
function L.unsent_highlights(data)
    local annotations = data.annotations or {}
    for _, item in ipairs(annotations) do
        if item.drawer and type(item.pos0) ~= "string" then return "never" end
    end
    local map = {}
    for key, known in pairs(data.cwasync and data.cwasync.map or {}) do map[key] = known end
    local ops = Highlights.plan_push(annotations, { map = map }, "", "")
    return #ops > 0 and "unsent" or nil
end

--- The index is only acted on when it is whole.
function L.valid_index(body)
    if type(body) ~= "table" or type(body.books) ~= "table" or body.count ~= #body.books then return false end
    for _, row in ipairs(body.books) do
        if type(row) ~= "table" or type(row[1]) ~= "number" or type(row[2]) ~= "string" then return false end
    end
    return true
end

--- KOReader's status in CWA's words; nil for "on hold", which CWA doesn't have.
function L.device_status(summary)
    local status = summary and summary.status
    if status == "abandoned" then return nil end
    return status == "complete" and "finished" or status == "reading" and "reading" or "unread"
end

--- What to do about one book's read status: "send" ours to CWA, "write" CWA's here, or nil.
-- ``book.status`` and ``book.here`` are CWA's and ours as they were after the last sync. A
-- missing sidecar is no answer ("unread"), so deleting a download can't undo "finished" in CWA.
function L.status_step(server, device, book)
    if device == nil or device == server then return nil end
    if device == "unread" then return "write" end
    local server_changed = server ~= (book.status or "unread")
    if device ~= (book.here or "unread") and not (server_changed and server == "finished") then return "send" end
    if server_changed and server ~= "unread" then return "write" end
    return nil
end

--- Put a percentage from CWA in a placeholder's sidecar. Returns true when that changed it.
-- One that belongs to an earlier download keeps the place it has.
function L.show_progress(data, percentage)
    if not percentage or data.partial_md5_checksum then return nil end
    local part = math.max(0, math.min(1, percentage / 100))
    if math.abs((data.percent_finished or 0) - part) < 0.01 then return nil end
    data.percent_finished = part
    return true
end

--- Which collections to change so they follow the user's shelves.
-- ``known[shelf id]`` is ``{ name, books = { [id] = true } }``: the collection we made and what
-- we put in it, or ``{ off = true }`` once the user removed or renamed it. ``path_of(id)``
-- gives a book's file on this device. ``has(name)`` says whether a collection exists. The
-- user's own collections, and what they add to or take from ours, stay as they are.
-- Updates ``known``; returns steps ``{ op, name, new_name | path }`` to do in order.
function L.plan_collections(shelves, known, path_of, has)
    local steps, listed, made, gone = {}, {}, {}, {}
    local function taken(name) return (has(name) or made[name]) and not gone[name] end
    local function free_name(name)
        for _, try in ipairs({ name, name .. " (CWA)" }) do
            if try ~= "" and not taken(try) then return try end
        end
    end
    for id, ours in pairs(known) do
        if ours.name and not has(ours.name) then known[id] = { off = true } end
    end
    for _, shelf in ipairs(shelves) do
        listed[shelf.id] = true
        local ours = known[shelf.id]
        local wanted, any = {}, false
        for _, id in ipairs(shelf.books) do
            if path_of(id) then wanted[id], any = true, true end
        end
        if not ours and any then
            local name = free_name(shelf.name)
            if name then
                ours = { name = name, shelf = shelf.name, books = {} }
                known[shelf.id] = ours
                made[name] = true
                table.insert(steps, { "create", name })
            end
        end
        if ours and ours.name then
            if ours.shelf ~= shelf.name then
                local name = free_name(shelf.name)
                if name then
                    table.insert(steps, { "rename", ours.name, name })
                    gone[ours.name], made[name], gone[name] = true, true, nil
                    ours.name = name
                end
                ours.shelf = shelf.name
            end
            for _, id in ipairs(shelf.books) do
                if wanted[id] and not ours.books[id] then table.insert(steps, { "add", ours.name, path_of(id) }) end
            end
            for id in pairs(ours.books) do
                if not wanted[id] and path_of(id) then table.insert(steps, { "remove", ours.name, path_of(id) }) end
            end
            ours.books = wanted
        end
    end
    for id, ours in pairs(known) do
        if not listed[id] then
            for book_id in pairs(ours.books or {}) do
                if path_of(book_id) then table.insert(steps, { "remove", ours.name, path_of(book_id) }) end
            end
            if ours.name then table.insert(steps, { "drop", ours.name }) end
            known[id] = nil
        end
    end
    return steps
end

function L.batches(ids, size)
    local out = {}
    for i, id in ipairs(ids) do
        if (i - 1) % size == 0 then table.insert(out, {}) end
        table.insert(out[#out], id)
    end
    return out
end

-- Facts about one file, wrong once another file has its name.
local FILE_KEYS = { "partial_md5_checksum", "doc_props", "doc_pages", "stats" }

--- The book's sidecar settings after the real file took the placeholder's place.
-- ``o``: ``book_id``, ``placeholder_md5``, ``md5``, ``paged``, ``dom_version`` and ``place``
-- (the server's ``{progress, percentage}``). A sidecar from an earlier download keeps its
-- place and highlights; one made by opening the placeholder keeps only the book's status.
-- Returns the settings and whether they are worth writing.
function L.sidecar_after_swap(data, o)
    local existed = false
    for key in pairs(data) do
        if key ~= "doc_path" then existed = true end
    end
    local known = data.partial_md5_checksum
    local from_placeholder = known == nil or known == o.placeholder_md5
    if from_placeholder then
        data = { doc_path = data.doc_path, summary = data.summary }
    else
        for _, key in ipairs(FILE_KEYS) do data[key] = nil end
    end
    local placed = false
    local progress = o.place and o.place.progress
    if from_placeholder and type(progress) == "string" then
        if o.paged then
            data.last_page = tonumber(progress)
            placed = data.last_page ~= nil
        elseif progress:sub(1, 5) == "/body" and o.dom_version then
            -- Without the version KOReader takes the book for one read years ago and
            -- builds it the old way, where places differ.
            data.last_xpointer, data.cre_dom_version = progress, o.dom_version
            placed = true
        end
        if placed and type(o.place.percentage) == "number" then
            data.percent_finished = o.place.percentage / 100
        end
    end
    data.partial_md5_checksum = o.md5
    data.cwasync = data.cwasync or { map = {} }
    data.cwasync.book_id = o.book_id
    return data, existed or placed
end

--- Kobo's own software imports hidden folders unless this setting names them.
function L.kobo_skips_hidden(conf)
    local value = (conf or ""):match("ExcludeSyncFolders%s*=%s*([^\r\n]*)")
    return value ~= nil and value:find("\\.", 1, true) ~= nil
end

return L
