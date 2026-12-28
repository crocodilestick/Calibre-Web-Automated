--[[--
Two-way highlight sync with CWA's sync API (/api/sync/v1), in KOReader's own terms.

Pure logic, no UI and no network, so it can be tested off the device:

* ``plan_pull`` turns the server's changes into what to add, change and remove here.
* ``plan_push`` turns local changes into batch ops: highlights CWA has not seen,
  ones edited since the last sync, and ones deleted here.
* ``record`` stores what the server answered.

Per-book state lives in the book's sidecar under ``cwasync``:
``{ book_id, cursor, map = { [key] = { id, synced } } }``. ``key`` names a local
highlight by its creation time and start (``datetime|pos0``), which KOReader never
changes; ``synced`` is the local change time (UTC epoch) last sent or received.
Because the state survives closing the book, anything not yet sent (made offline, or
the request failed) is found and sent at the next sync: that is the offline queue.
--]]

local H = {}

local LOCAL_FORMAT = "%Y-%m-%d %H:%M:%S"

-- Epoch seconds for a UTC calendar time (days-from-civil), with no time zone involved.
local function timegm(y, mo, d, h, mi, s)
    y = mo <= 2 and y - 1 or y
    local era = math.floor(y / 400)
    local yoe = y - era * 400
    local doy = math.floor((153 * (mo + (mo > 2 and -3 or 9)) + 2) / 5) + d - 1
    local doe = yoe * 365 + math.floor(yoe / 4) - math.floor(yoe / 100) + doy
    return ((era * 146097 + doe - 719468) * 24 + h) * 3600 + mi * 60 + s
end

--- "2026-12-22 08:49:48" (device time, as KOReader writes it) to a UTC epoch.
function H.local_to_epoch(text)
    if type(text) ~= "string" then return nil end
    local y, mo, d, h, mi, s = text:match("^(%d+)-(%d+)-(%d+) (%d+):(%d+):(%d+)")
    if not y then return nil end
    return os.time{ year = tonumber(y), month = tonumber(mo), day = tonumber(d),
                    hour = tonumber(h), min = tonumber(mi), sec = tonumber(s) }
end

--- "2026-12-22T07:49:48Z" or with +00:00 / fraction to a UTC epoch.
function H.iso_to_epoch(text)
    if type(text) ~= "string" then return nil end
    local y, mo, d, h, mi, s = text:match("^(%d+)-(%d+)-(%d+)T(%d+):(%d+):(%d+)")
    if not y then return nil end
    return timegm(tonumber(y), tonumber(mo), tonumber(d), tonumber(h), tonumber(mi), tonumber(s))
end

function H.epoch_to_iso(t)
    return t and os.date("!%Y-%m-%dT%H:%M:%SZ", t) or nil
end

function H.epoch_to_local(t)
    return os.date(LOCAL_FORMAT, t)
end

function H.key(item)
    return tostring(item.datetime) .. "|" .. tostring(item.pos0)
end

-- When the highlight last changed here, as a UTC epoch.
local function changed_at(item)
    return H.local_to_epoch(item.datetime_updated or item.datetime) or 0
end

--- What a note, colour or style edit changes. KOReader leaves datetime_updated alone when
-- only a note's text is edited, so this catches what the timestamp misses.
function H.sig(item)
    return table.concat({ item.note or "", item.color or "", item.drawer or "" }, "|")
end

-- The server sends null for "not deleted"; only a timestamp means deleted.
local function is_set(value)
    return type(value) == "string" and value ~= ""
end

local function is_highlight(item)
    return item.drawer ~= nil and type(item.pos0) == "string" and type(item.pos1) == "string"
end

-- KOReader's highlight styles and colours against the web reader's (foliate-js) names.
local STYLE_OUT = { lighten = "highlight", underscore = "underline", strikeout = "strikethrough", invert = "highlight" }
local STYLE_IN = { highlight = "lighten", underline = "underscore", squiggly = "underscore", strikethrough = "strikeout" }
local COLOR_OUT = { purple = "violet" }
local COLOR_IN = { violet = "purple" }

function H.style_out(drawer) return STYLE_OUT[drawer] or drawer or "" end
function H.style_in(style) return STYLE_IN[style] or (style ~= "" and style) or "lighten" end
function H.color_out(color) return COLOR_OUT[color] or color or "" end
function H.color_in(color) return COLOR_IN[color] or (color ~= "" and color) or "yellow" end

local function fields(item)
    return {
        kind = "highlight",
        pos0 = item.pos0,
        pos1 = item.pos1,
        text = item.text or "",
        note = item.note or "",
        color = H.color_out(item.color),
        style = H.style_out(item.drawer),
        chapter = item.chapter or "",
    }
end

function H.new_state()
    return { map = {} }
end

--- Batch ops for what changed here since the last sync.
-- ``client_prefix`` makes client ids unique to this device.
function H.plan_push(annotations, state, client_prefix, device)
    local ops, keys = {}, {}
    local present = {}
    for _, item in ipairs(annotations) do
        if is_highlight(item) then
            local key = H.key(item)
            present[key] = true
            local known = state.map[key]
            if known and known.sig == nil then
                known.sig = H.sig(item) -- kept by an older version: start comparing from now
            end
            if known and known.kobo then
                -- A Kobo highlight: CWA keeps the Kobo's copy, so edits here stay here.
            elseif not known then
                local op = fields(item)
                op.op = "create"
                op.client_id = client_prefix .. ":" .. key
                op.device = device
                op.created = H.epoch_to_iso(H.local_to_epoch(item.datetime))
                table.insert(ops, op)
                table.insert(keys, key)
            elseif known.id and (changed_at(item) > (known.synced or 0)
                    or (known.sig ~= nil and H.sig(item) ~= known.sig)) then
                local op = fields(item)
                op.op, op.id = "update", known.id
                op.pos0, op.pos1, op.kind = nil, nil, nil
                table.insert(ops, op)
                table.insert(keys, key)
            end
        end
    end
    for key, known in pairs(state.map) do
        if not present[key] and known.kobo then
            state.map[key] = nil -- removed here only; the Kobo still has it
        elseif not present[key] and known.id then
            table.insert(ops, { op = "delete", id = known.id })
            table.insert(keys, key)
        end
    end
    return ops, keys
end

--- Store the server's answer to ``plan_push``'s ops.
function H.record(state, annotations, ops, keys, results)
    local by_key = {}
    for _, item in ipairs(annotations) do
        if is_highlight(item) then by_key[H.key(item)] = item end
    end
    for i, op in ipairs(ops) do
        local result = results[i]
        local key = keys[i]
        if result then
            if op.op == "delete" and (result.status == "deleted" or result.status == "not_found") then
                state.map[key] = nil
            elseif result.annotation and result.annotation.id then
                local item = by_key[key]
                state.map[key] = { id = result.annotation.id, synced = item and changed_at(item) or os.time(),
                                   sig = item and H.sig(item) or nil }
            elseif result.status == "not_found" and op.op == "update" then
                -- Deleted elsewhere, edited here later: the newer change wins, so the next
                -- sync sends it again as a new highlight.
                state.map[key] = nil
            end
        end
    end
end

local function find_by_id(state, id)
    for key, known in pairs(state.map) do
        if known.id == id then return key end
    end
end

--- What to do here for the server's list (``?positions=xpointer``).
-- Returns ``{ add = {items}, remove = {keys}, change = {[key] = fields} }`` and updates
-- ``state.map`` for the items it adds, changes or matches.
function H.plan_pull(annotations, state, server_items)
    local plan = { add = {}, remove = {}, change = {} }
    local by_key, by_place = {}, {}
    for _, item in ipairs(annotations) do
        if is_highlight(item) then
            local key = H.key(item)
            by_key[key] = item
            by_place[item.pos0 .. "|" .. item.pos1] = key
        end
    end
    for _, s in ipairs(server_items) do
        local key = find_by_id(state, s.id)
        local updated = H.iso_to_epoch(s.updated) or 0
        local from_kobo = s.source == "kobo"
        if is_set(s.deleted) then
            if key and by_key[key] then table.insert(plan.remove, key) end
            if key then state.map[key] = nil end
        elseif s.kind == "highlight" and is_set(s.pos0) and is_set(s.pos1) then
            if not key then
                -- Made here and sent from another session, or the same words chosen elsewhere.
                key = by_place[s.pos0 .. "|" .. s.pos1]
                if key then
                    state.map[key] = { id = s.id, synced = changed_at(by_key[key]), sig = H.sig(by_key[key]),
                                       kobo = from_kobo or nil }
                end
            end
            if key and by_key[key] then
                local item = by_key[key]
                local known = state.map[key]
                local local_change = changed_at(item)
                local edited_here = local_change > (known.synced or 0)
                    or (known.sig ~= nil and H.sig(item) ~= known.sig)
                if updated > (known.synced or 0) and (not edited_here or updated >= local_change) then
                    local change = { note = is_set(s.note) and s.note or nil, color = H.color_in(s.color or ""),
                                     drawer = H.style_in(s.style or ""), text = s.text }
                    plan.change[key] = change
                    known.synced = math.max(updated, local_change)
                    known.sig = H.sig(change)
                end
            elseif key == nil then
                local created = H.iso_to_epoch(s.created) or updated
                local item = {
                    datetime = H.epoch_to_local(created),
                    pos0 = s.pos0, pos1 = s.pos1, page = s.pos0,
                    text = s.text or "", note = is_set(s.note) and s.note or nil,
                    color = H.color_in(s.color or ""),
                    drawer = H.style_in(s.style or ""),
                    chapter = is_set(s.chapter) and s.chapter or nil,
                }
                table.insert(plan.add, item)
                state.map[H.key(item)] = { id = s.id, synced = updated, sig = H.sig(item), kobo = from_kobo or nil }
            end
        end
    end
    return plan
end

return H
