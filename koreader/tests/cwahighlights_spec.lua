-- Unit tests for cwasync.koplugin/cwahighlights.lua, with the highlights KOReader made
-- on a Kobo (tests/fixtures/positions/alice-pg11.koreader-annotations.json).
-- Run with TZ=Europe/Berlin: luajit koreader/tests/cwahighlights_spec.lua koreader/plugins/cwasync.koplugin
package.path = arg[1] .. "/?.lua;" .. package.path
local H = require("cwahighlights")

local function eq(a, b, msg) if a ~= b then error((msg or "") .. ": " .. tostring(a) .. " ~= " .. tostring(b), 2) end end
local function copy(t) local o = {} for k, v in pairs(t) do o[k] = type(v) == "table" and copy(v) or v end return o end

local DEVICE = {
    { chapter = "CHAPTER III", color = "yellow", datetime = "2026-12-22 08:49:48", drawer = "lighten",
      page = "/body/DocFragment[5]/body/div/p[36]/text()[1].1", pos0 = "/body/DocFragment[5]/body/div/p[36]/text()[1].1",
      pos1 = "/body/DocFragment[5]/body/div/p[36]/text()[2].18", text = "“I had not!” cried the Mouse," },
    { chapter = "CHAPTER III", color = "yellow", datetime = "2026-12-22 08:50:24", datetime_updated = "2026-12-22 08:52:00",
      drawer = "lighten", note = "cwa note", page = "/body/DocFragment[5]/body/div/p[37]/text().1",
      pos0 = "/body/DocFragment[5]/body/div/p[37]/text().1", pos1 = "/body/DocFragment[5]/body/div/p[37]/text().29",
      text = "“A knot!” said Alice, always" },
    { chapter = "CHAPTER III", color = "yellow", datetime = "2026-12-22 08:52:53", drawer = "lighten",
      page = "/body/DocFragment[5]/body/div/p[37]/text().108", pos0 = "/body/DocFragment[5]/body/div/p[37]/text().108",
      pos1 = "/body/DocFragment[5]/body/div/p[38]/text().27", text = "help to undo it!”\n“I shall do nothing of the" },
    { datetime = "2026-12-22 09:00:00", page = "/body/DocFragment[6]/body/div/p[2]/text().4" }, -- a page bookmark
}

-- Times: device-local (CET in December) to UTC and back.
eq(H.epoch_to_iso(H.local_to_epoch("2026-12-22 08:49:48")), "2026-12-22T07:49:48Z", "local to UTC")
eq(H.iso_to_epoch("2026-12-22T07:49:48Z"), H.local_to_epoch("2026-12-22 08:49:48"), "UTC to local")
eq(H.iso_to_epoch("2026-12-22T07:49:48.123456+00:00"), H.local_to_epoch("2026-12-22 08:49:48"), "fraction")
eq(H.epoch_to_local(H.iso_to_epoch("2026-07-01T10:00:00Z")), "2026-07-01 12:00:00", "summer time")

-- First push: three creates, the bookmark left alone.
local annotations = copy(DEVICE)
local state = H.new_state()
local ops, keys = H.plan_push(annotations, state, "koreader:dev1", "KOReader")
eq(#ops, 3, "creates")
eq(ops[1].op, "create"); eq(ops[1].style, "highlight"); eq(ops[1].color, "yellow")
eq(ops[1].created, "2026-12-22T07:49:48Z"); eq(ops[2].note, "cwa note")
eq(ops[1].client_id, "koreader:dev1:" .. H.key(annotations[1]))
local results = {}
for i = 1, 3 do results[i] = { status = "created", annotation = { id = 100 + i } } end
H.record(state, annotations, ops, keys, results)
eq(state.map[H.key(annotations[2])].id, 102, "recorded")
eq(#H.plan_push(annotations, state, "koreader:dev1", "KOReader"), 0, "nothing new")

-- A note edited here: one update.
annotations[1].note = "edited"; annotations[1].datetime_updated = "2026-12-22 10:00:00"
ops, keys = H.plan_push(annotations, state, "koreader:dev1", "KOReader")
eq(#ops, 1); eq(ops[1].op, "update"); eq(ops[1].id, 101); eq(ops[1].note, "edited"); eq(ops[1].pos0, nil)
H.record(state, annotations, ops, keys, { { status = "updated", annotation = { id = 101 } } })
eq(#H.plan_push(annotations, state, "koreader:dev1", "KOReader"), 0, "update recorded")

-- Only the note's text edited: KOReader keeps datetime_updated, the signature catches it.
annotations[1].note = "edited again"
ops, keys = H.plan_push(annotations, state, "koreader:dev1", "KOReader")
eq(#ops, 1, "text-only note edit"); eq(ops[1].note, "edited again")
H.record(state, annotations, ops, keys, { { status = "updated", annotation = { id = 101 } } })
eq(#H.plan_push(annotations, state, "koreader:dev1", "KOReader"), 0, "text edit recorded")

-- json.null (a function in KOReader's decoder) for "not deleted" must not delete anything.
local null = function() end
local kept = H.plan_pull(annotations, state, { { id = 101, kind = "highlight", pos0 = annotations[1].pos0,
    pos1 = annotations[1].pos1, text = annotations[1].text, note = null, chapter = null, deleted = null,
    updated = "2000-01-01T00:00:00Z" } })
eq(#kept.remove, 0, "null deleted keeps it"); eq(state.map[H.key(annotations[1])].id, 101)

-- Deleted here (also works for a book closed offline: the map remembers it).
local removed = table.remove(annotations, 3)
ops, keys = H.plan_push(annotations, state, "koreader:dev1", "KOReader")
eq(#ops, 1); eq(ops[1].op, "delete"); eq(ops[1].id, 103)
H.record(state, annotations, ops, keys, { { status = "not_found" } })
eq(state.map[H.key(removed)], nil, "already gone counts as deleted")

-- Pull: a web reader highlight, a server-side delete, an edit made elsewhere later.
local plan = H.plan_pull(annotations, state, {
    { id = 200, kind = "highlight", pos0 = "/body/DocFragment[7]/body/div/p[4]/text().0",
      pos1 = "/body/DocFragment[7]/body/div/p[4]/text().12", text = "from the web", note = "",
      color = "violet", style = "underline", chapter = "CHAPTER V",
      created = "2026-12-22T11:00:00Z", updated = "2026-12-22T11:00:00Z" },
    { id = 102, kind = "highlight", deleted = "2026-12-22T11:05:00Z", updated = "2026-12-22T11:05:00Z" },
    { id = 101, kind = "highlight", pos0 = annotations[1].pos0, pos1 = annotations[1].pos1, text = annotations[1].text,
      note = "edited on the web", color = "green", style = "highlight", updated = "2026-12-22T12:00:00Z" },
    { id = 300, kind = "highlight", pos0 = nil, pos1 = nil, text = "a Kobo highlight CWA could not place" },
})
eq(#plan.add, 1, "one to add"); eq(plan.add[1].drawer, "underscore"); eq(plan.add[1].color, "purple")
eq(plan.add[1].datetime, "2026-12-22 12:00:00"); eq(plan.add[1].page, plan.add[1].pos0)
eq(#plan.remove, 1); eq(plan.remove[1], H.key(annotations[2]))
eq(plan.change[H.key(annotations[1])].note, "edited on the web", "newer remote edit wins")
eq(state.map[H.key(plan.add[1])].id, 200)

-- Apply as the plugin would; then nothing goes back up.
table.remove(annotations, 2)
annotations[1].note = "edited on the web"; annotations[1].color = "green"
table.insert(annotations, plan.add[1])
eq(#H.plan_push(annotations, state, "koreader:dev1", "KOReader"), 0, "pulled changes are not echoed")

-- A local edit newer than the remote one is kept and sent.
annotations[1].note = "mine, later"; annotations[1].datetime_updated = "2026-12-22 14:00:00" -- 13:00Z
plan = H.plan_pull(annotations, state, {
    { id = 101, kind = "highlight", pos0 = annotations[1].pos0, pos1 = annotations[1].pos1, text = annotations[1].text,
      note = "remote, earlier", updated = "2026-12-22T12:30:00Z" } })
eq(next(plan.change), nil, "older remote edit loses")
ops = H.plan_push(annotations, state, "koreader:dev1", "KOReader")
eq(#ops, 1); eq(ops[1].note, "mine, later")

-- Same words highlighted elsewhere before this device's create reached CWA: matched, not doubled.
local fresh = copy(DEVICE)
local state2 = H.new_state()
plan = H.plan_pull(fresh, state2, { { id = 101, kind = "highlight", pos0 = fresh[1].pos0, pos1 = fresh[1].pos1,
                                      text = "x", note = "", updated = "2026-12-22T07:49:48Z" } })
eq(#plan.add, 0, "matched by place"); eq(state2.map[H.key(fresh[1])].id, 101)
eq(#H.plan_push(fresh, state2, "koreader:dev2", "KOReader"), 2, "only the other two are new")

-- A Kobo highlight: comes down like any other, but edits and deletes here stay here.
local mine = copy(DEVICE)
local state3 = H.new_state()
local kobo = { id = 300, kind = "highlight", source = "kobo", pos0 = "/body/DocFragment[5]/body/div/p[9]/text().0",
               pos1 = "/body/DocFragment[5]/body/div/p[9]/text().22", text = "I'll soon make you dry", note = "",
               color = "yellow", style = "", created = "2026-12-22T09:00:00Z", updated = "2026-12-22T09:00:00Z" }
plan = H.plan_pull(mine, state3, { kobo })
eq(#plan.add, 1, "kobo added"); eq(plan.add[1].drawer, "lighten")
table.insert(mine, plan.add[1])
local ops3 = H.plan_push(mine, state3, "koreader:dev3", "KOReader")
eq(#ops3, 3, "only this device's own three go up")
for _, op in ipairs(ops3) do assert(op.pos0 ~= kobo.pos0, "kobo highlight not sent back") end
plan.add[1].note = "my note on the Kobo's highlight"
eq(#H.plan_push(mine, state3, "koreader:dev3", "KOReader"), 3, "local edit of a kobo highlight not sent")
local kobo_key = H.key(plan.add[1])
table.remove(mine)
ops3 = H.plan_push(mine, state3, "koreader:dev3", "KOReader")
eq(#ops3, 3, "local delete not sent"); eq(state3.map[kobo_key], nil, "forgotten here")

print("all highlight tests passed")
