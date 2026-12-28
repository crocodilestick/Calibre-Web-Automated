-- The card shown while the plugin works (cwacard.lua), with KOReader's widgets stood in for.
-- luajit koreader/tests/cwacard_spec.lua koreader/plugins/cwasync.koplugin
package.path = (arg[1] or "koreader/plugins/cwasync.koplugin") .. "/?.lua;" .. package.path

local function eq(got, want, what)
    if got ~= want then error((what or "") .. ": got " .. tostring(got) .. ", want " .. tostring(want), 2) end
end
local function mod(name, value) package.preload[name] = function() return value end; return value end
local function class(base)
    base.__index = base
    function base:extend(o) setmetatable(o, self); o.__index = o; return o end
    function base:new(o) setmetatable(o, self); if o.init then o:init() end return o end
    return base
end

local warned, painted, dirty, timers, closed = {}, {}, {}, {}, {}
local colours -- the Night Shelf look, while it is on
local broken = false
mod("logger", { warn = function(...) table.insert(warned, table.concat({ ... }, " ")) end })
local words = setmetatable({ translation = {} }, { __call = function(_, s) return s end })
mod("gettext", words)
mod("ffi/blitbuffer", { COLOR_BLACK = "black", COLOR_WHITE = "white", COLOR_DARK_GRAY = "dark", COLOR_LIGHT_GRAY = "light" })
mod("ui/geometry", { new = function(_, o) return o end })
mod("device", { screen = { getWidth = function() return 600 end, getHeight = function() return 800 end, scaleBySize = function(_, n) return n end } })
local Device = require("device")
mod("ui/font", { getFace = function(_, name, size) if name:find("Grotesk") then return nil end return { name = name, size = size } end })
local Text = class{ free = function() end, paintTo = function(self) table.insert(painted, self.text .. "/" .. self.face.name .. "/" .. self.fgcolor) end,
    getSize = function(self) return { w = math.min(#self.text * 10, self.max_width or 1e9), h = self.face.size } end }
mod("ui/widget/textwidget", Text)
mod("ui/widget/widget", class{})
mod("ui/widget/container/centercontainer", { new = function(_, o) return o end })
mod("ui/widget/trapwidget", class{ init = function(self) self.invisible = true end, onShow = function() return true end,
    onCloseWidget = function() table.insert(dirty, "closed") end })
local flashes = false
mod("cwanightshelf", { colours = function() return colours end, flashes = function() return flashes end })
local bb = { paintRect = function(_, _, _, w, h, colour) table.insert(painted, w .. "x" .. h .. " " .. colour) end }
local top
mod("ui/uimanager", { show = function(_, w) top = w; w:onShow() end, close = function(_, w) table.insert(closed, w); w:onCloseWidget() end,
    forceRePaint = function() if broken then error("no paint") end top.frame:paintTo(bb, 10, 20) end,
    scheduleIn = function(_, _, f) timers[f] = true end, unschedule = function(_, f) timers[f] = nil end,
    nextTick = function(_, f) f() end, setDirty = function(_, _, region) local kind, at = region(); table.insert(dirty, kind .. at.y .. "+" .. at.h) end })
local given
mod("ui/trapper", { dismissableRunInSubprocess = function(_, task, widget) given = widget; return true, task() end })
local function all() local text = table.concat(painted, " | "); painted = {}; return text end

local Card = require("cwacard")
local function answers() return nil, "b", nil, 4 end

-- Quiet work: nothing on the screen, and every answer comes back, empty ones too.
eq(select("#", Card.run(answers)), 5); eq(given, nil); eq(top, nil)

-- A download, black on white.
local done = 0
local book = { label = "Downloading from CWA", title = "Dune", author = "Frank Herbert", progress = function() return done, 100, done .. " of 100" end }
local ok, a, b, _c, d = Card.run(function()
    eq(top.invisible, nil, "it catches the taps and is seen")
    local text = all(); assert(text:find("Dune/tfont/black", 1, true), text); assert(text:find("0 of 100/smallinfofont/dark", 1, true), text)
    assert(text:find("Tap to stop", 1, true)); assert(text:find("376x4 light", 1, true), text); assert(not text:find("x4 black", 1, true), text)
    local tick = next(timers); tick(); eq(#dirty, 0, "no news, nothing drawn")
    done = 50; tick(); eq(#dirty, 1); assert(dirty[1]:find("^ui%d+%+%d+$"), dirty[1])
    top.frame:paintTo(bb, 10, 20); text = all(); assert(text:find("188x4 black", 1, true), text); assert(text:find("50 of 100", 1, true))
    done = 130; tick(); top.frame:paintTo(bb, 10, 20); assert(all():find("376x4 black", 1, true), "never past the end")
    return answers()
end, book)
eq(ok, true); eq(a, nil); eq(b, "b"); eq(d, 4); eq(given, top); eq(closed[#closed], top); eq(next(timers), nil, "the clock stops")
eq(dirty[#dirty], "closed"); local n = #dirty; top:onCloseWidget(); eq(#dirty, n, "a tap closes it as well: once is enough")

-- Long titles take two lines; KOReader's font stands in for one that is gone.
colours = { ink = "green", paper = "cream", quiet = "grey", brass = "brass", track = "sand", own_fonts = true, Text = Text,
            rect = function(_, _, _, w, h, colour) table.insert(painted, w .. "x" .. h .. " " .. colour) end }
Card.run(answers, { title = "The Strange Case of Dr Jekyll and Mr Hyde and Other Tales", author = "Stevenson" })
local text = all(); assert(text:find("The Strange Case of Dr Jekyll and Mr/InstrumentSerif-Regular.ttf/green | Hyde and Other Tales/", 1, true), text)
assert(text:find("Stevenson/infofont/brass", 1, true), text); eq(next(timers), nil, "nothing to look at")
flashes = true; Card.run(answers, { title = "Emma" }); all(); assert(dirty[#dirty]:find("^full%d+%+%d+$"), "colour e-ink: " .. dirty[#dirty]); flashes = false
Card.run(answers, { title = ("x"):rep(90) }); all()
Card.run(answers, { title = "Adding", progress = Card.count(20, 57, "20 of 57") }); assert(all():find("20 of 57", 1, true))

-- A book that opens: nothing to stop, and it goes by itself.
local before = #closed; eq(Card.opening("Dune", "Frank Herbert"), true); eq(#closed, before, "it stays while the book is read in")
Card.opened(); eq(#closed, before + 1); eq(next(timers), nil); Card.opened(); eq(#closed, before + 1)
Card.opening("Dune", "Frank Herbert")
for _ = 1, 2 do local tick = next(timers); timers[tick] = nil; tick(); eq(#closed, before + 1, "KOReader may still be closing the last book") end
do local tick = next(timers); timers[tick] = nil; tick() end
eq(#closed, before + 2, "a book that never comes"); eq(next(timers), nil)
text = all(); assert(text:find("Opening/", 1, true), text); assert(not text:find("Tap to stop", 1, true)); eq(#warned, 0, warned[1])

-- If ours can't be drawn, KOReader's box says it.
broken = true; Card.run(answers, book); eq(given, "Downloading from CWA\nDune\n\nTap to stop"); eq(#warned, 1); eq(next(timers), nil)
eq(Card.opening("Dune"), false)
-- Leaving KOReader while the Kindle's own screens are stopped: the last picture says what comes.
local getenv, stopped, exits = os.getenv, nil, 0
os.getenv = function(name) if name == "STOP_FRAMEWORK" then return stopped end return getenv(name) end
Device.exit = function() exits = exits + 1 return "out" end
local plain_exit, UIManager = Device.exit, require("ui/uimanager")
Card.sayGoodbye(); Device.isKindle = function() return true end; Card.sayGoodbye(); eq(Device.exit, plain_exit, "the screens still run")
stopped = "yes"; Card.sayGoodbye(); Card.sayGoodbye(); all()
Device.screen.bb, Device.screen.refreshFull = bb, function(_, x, y, w, h) table.insert(painted, "full " .. x .. y .. " " .. w .. "x" .. h) end
UIManager._exit_code = 85; eq(Device:exit(), "out"); eq(all(), "", "KOReader starts again")
UIManager._exit_code = 0; eq(Device:exit(), "out"); text = all()
assert(text:find("^600x800 "), text); assert(text:find("Back to your Kindle", 1, true), text); assert(text:find("full 00 600x800$"), text); eq(exits, 2)
package.loaded["modules/global/patches/kindle_exit_message"] = function() end
eq(Device:exit(), "out"); eq(all(), "", "ZenOS paints its page, with our words"); eq(words.translation["Restoring Kindle GUI…"], "Back to your Kindle\nThis takes about a minute and a half.")
package.loaded["modules/global/patches/kindle_exit_message"] = nil
Device.screen.bb = nil; eq(Device:exit(), "out", "it always closes"); eq(exits, 4); all()

print("all card tests passed")
