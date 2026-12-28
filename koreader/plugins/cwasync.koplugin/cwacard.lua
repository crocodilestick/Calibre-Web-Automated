--[[--
The card on the screen while the CWA plugin works: what is being fetched, how far it is, and that
a tap stops it. In CWA's colours and fonts while the Night Shelf look is on, black on white
without it.
--]]

local Blitbuffer = require("ffi/blitbuffer")
local CenterContainer = require("ui/widget/container/centercontainer")
local Device = require("device")
local Font = require("ui/font")
local Geom = require("ui/geometry")
local TextWidget = require("ui/widget/textwidget")
local TrapWidget = require("ui/widget/trapwidget")
local Trapper = require("ui/trapper")
local UIManager = require("ui/uimanager")
local Widget = require("ui/widget/widget")
local logger = require("logger")
local _ = require("gettext")
local Screen = Device.screen

local SERIF, SANS = "InstrumentSerif-Regular.ttf", "SpaceGrotesk-Regular.ttf"
local EVERY = 1 -- seconds between two looks at how far it is

local function scaled(n) return Screen:scaleBySize(n) end

local function look()
    local ok, colours = pcall(function() return require("cwanightshelf").colours() end)
    if ok and colours then return colours end
    return { ink = Blitbuffer.COLOR_BLACK, quiet = Blitbuffer.COLOR_DARK_GRAY, brass = Blitbuffer.COLOR_BLACK,
             track = Blitbuffer.COLOR_LIGHT_GRAY, paper = Blitbuffer.COLOR_WHITE,
             Text = TextWidget, rect = function(bb, ...) bb:paintRect(...) end }
end

--- Two lines at most, the second cut off with an ellipsis.
local function wrapped(text, line, width)
    local first, rest = nil, text
    for start, stop in text:gmatch("()%s+()") do
        local try = line(text:sub(1, start - 1))
        local fits = try:getSize().w <= width
        try:free()
        if not fits then break end
        first, rest = text:sub(1, start - 1), text:sub(stop)
    end
    local whole = line(text)
    if not first or whole:getSize().w <= width then
        whole:free()
        return { line(text, width) }
    end
    whole:free()
    return { line(first, width), line(rest, width) }
end

-- The card itself: lines of text and a bar, each at its place.
local Face = Widget:extend{ what = nil }

function Face:init()
    local colours = look()
    self.colours = colours
    self.width = math.min(math.floor(Screen:getWidth() * 0.8), scaled(420))
    self.pad, self.edge = scaled(22), math.max(1, scaled(1))
    local inside = self.width - 2 * self.pad
    local function text(own, spare, size, ink)
        local face = colours.own_fonts and Font:getFace(own, size) or Font:getFace(spare, size)
        return function(words, width)
            return colours.Text:new{ text = words, face = face, fgcolor = ink, max_width = width }
        end
    end
    local small = text(SANS, "smallinfofont", 14, colours.quiet)
    self.small = small
    self.lines = {}
    local y = self.pad
    local function add(widget, gap)
        table.insert(self.lines, { widget = widget, x = self.pad, y = y })
        y = y + widget:getSize().h + (gap or 0)
    end
    local what = self.what
    if what.label then add(small(what.label, inside), scaled(8)) end
    for _i, line in ipairs(wrapped(what.title, text(SERIF, "tfont", 27, colours.ink), inside)) do add(line) end
    if what.author then
        y = y + scaled(4)
        add(text(SANS, "infofont", 17, colours.brass)(what.author, inside))
    end
    y = y + scaled(18)
    if what.progress then
        self.bar = { y = y, w = inside, h = scaled(4) }
        y = y + self.bar.h + scaled(10)
    end
    if not what.brief then
        local stop = small(_("Tap to stop"), inside)
        self.foot = y
        table.insert(self.lines, { widget = stop, x = self.width - self.pad - stop:getSize().w, y = y })
        self.room = inside - stop:getSize().w - scaled(12)
        y = y + stop:getSize().h
    end
    self.height = y + self.pad - (what.brief and scaled(18) or 0)
    self:look_again()
end

--- Ask how far it is. Returns whether that is worth drawing.
function Face:look_again()
    if not self.bar then return false end
    local done, total, words = self.what.progress()
    local filled = total and total > 0 and math.floor(self.bar.w * math.min(1, done / total)) or 0
    if filled == self.filled and words == self.words then return false end
    self.filled, self.words = filled, words
    if self.count then self.count:free() end
    self.count = words and self.room and self.small(words, self.room) or nil
    return true
end

function Face:getSize() return Geom:new{ w = self.width, h = self.height } end

function Face:paintTo(bb, x, y)
    self.dimen = Geom:new{ x = x, y = y, w = self.width, h = self.height }
    local rect, c, edge = self.colours.rect, self.colours, self.edge
    rect(bb, x, y, self.width, self.height, c.ink)
    rect(bb, x + edge, y + edge, self.width - 2 * edge, self.height - 2 * edge, c.paper)
    for _i, line in ipairs(self.lines) do line.widget:paintTo(bb, x + line.x, y + line.y) end
    if self.bar then
        rect(bb, x + self.pad, y + self.bar.y, self.bar.w, self.bar.h, c.track)
        if self.filled > 0 then rect(bb, x + self.pad, y + self.bar.y, self.filled, self.bar.h, c.brass) end
    end
    if self.count then self.count:paintTo(bb, x + self.pad, y + self.foot) end
end

--- The part that changes, on the screen.
function Face:moving()
    local at = self.dimen
    return Geom:new{ x = at.x, y = at.y + self.bar.y, w = at.w, h = at.h - self.bar.y }
end

-- KOReader's own widget catches the taps; ours only looks different.
local Trap = TrapWidget:extend{ what = nil }

function Trap:init()
    TrapWidget.init(self)
    self.invisible = nil
    self.frame = Face:new{ what = self.what }
    self[1] = CenterContainer:new{ dimen = Geom:new{ x = 0, y = 0, w = Screen:getWidth(), h = Screen:getHeight() }, self.frame }
    if self.frame.bar then
        self.tick = function()
            if self.frame.dimen and self.frame:look_again() then
                UIManager:setDirty(self, function() return "ui", self.frame:moving() end)
            end
            UIManager:scheduleIn(EVERY, self.tick)
        end
    end
end

function Trap:onShow()
    if self.tick then UIManager:scheduleIn(EVERY, self.tick) end
    return TrapWidget.onShow(self)
end

function Trap:onCloseWidget()
    -- A tap closes the card, and so does the work that ends with it.
    if self.gone then return end
    self.gone = true
    if self.tick then UIManager:unschedule(self.tick) end
    if not self.frame.dimen then return end
    TrapWidget.onCloseWidget(self)
    -- Colour e-ink keeps the card's shadow otherwise. KOReader joins the two.
    if require("cwanightshelf").flashes() then UIManager:setDirty(nil, function() return "full", self.frame.dimen, true end) end
end

local Card = {}

local function show(what)
    local card
    local ok, err = pcall(function()
        card = Trap:new{ what = what }
        UIManager:show(card)
        UIManager:forceRePaint()
    end)
    if ok then return card end
    logger.warn("CWA: could not draw the card", err)
    if card then pcall(UIManager.close, UIManager, card) end
end

--- KOReader's own box, for when ours can't be drawn.
local function plain(what)
    local text = what.title
    if what.label then text = what.label .. "\n" .. text end
    return text .. "\n\n" .. _("Tap to stop")
end

local function close_after(card, ...)
    if card then UIManager:close(card) end
    return ...
end

--- Run a task in a subprocess, as Trapper does, with a card on the screen meanwhile.
-- ``what``: nil for nothing on the screen, or { title, label, author, progress }.
-- ``progress()`` gives how much is done, how much there is, and that in words.
function Card.run(task, what)
    if not what then return Trapper:dismissableRunInSubprocess(task) end
    local card = show(what)
    return close_after(card, Trapper:dismissableRunInSubprocess(task, card or plain(what)))
end

--- A number of so many, for work done in batches.
function Card.count(done, total, words)
    return function() return done, total, words end
end

local waiting -- the card of a book that is opening
local looks_left -- how often the clock still finds it there

--- The book is there, or it never came: take its card away.
function Card.opened()
    local card = waiting
    waiting = nil
    UIManager:unschedule(Card.tick)
    if card then UIManager:close(card) end
end

--- For a book that never comes. KOReader stands still while it closes the last book and reads in the
--- next, and in between it catches up on the clock: one tick may be long due by then, not three.
function Card.tick()
    looks_left = looks_left - 1
    if looks_left == 0 then return Card.opened() end
    UIManager:scheduleIn(1, Card.tick)
end

--- A book is about to open: the card stays until it has.
function Card.opening(title, author)
    Card.opened()
    waiting = show{ label = _("Opening"), title = title, author = author, brief = true }
    if waiting then
        looks_left = 3
        UIManager:scheduleIn(1, Card.tick)
    end
    return waiting ~= nil
end

--- The Kindle's own screens can be stopped while KOReader runs, as by CWA's book in the Kindle's
--- library, and take over a minute to come back. Until then the last picture stays, so it says that.
--- ZenOS paints a page of its own over ours after that, so there its words say it.
function Card.sayGoodbye()
    if Card.says_goodbye or not (Device.isKindle and Device:isKindle()) or os.getenv("STOP_FRAMEWORK") ~= "yes" then return end
    Card.says_goodbye = true
    local exit = Device.exit
    function Device.exit(...)
        if (UIManager._exit_code or 0) == 0 then -- else KOReader starts again, or the Kindle does
            local ok, err = pcall(function()
                local title, wait = _("Back to your Kindle"), _("This takes about a minute and a half.")
                if package.loaded["modules/global/patches/kindle_exit_message"] and type(_) == "table" and _.translation then
                    _.translation["Restoring Kindle GUI…"] = title .. "\n" .. wait
                    return
                end
                local face = Face:new{ what = { label = _("KOReader is closed"), title = title, author = wait, brief = true } }
                local bb, w, h = Screen.bb, Screen:getWidth(), Screen:getHeight()
                face.colours.rect(bb, 0, 0, w, h, face.colours.paper)
                face:paintTo(bb, math.floor((w - face.width) / 2), math.floor((h - face.height) / 2))
                Screen:refreshFull(0, 0, w, h)
            end)
            if not ok then logger.warn("CWA: could not draw the way back to the Kindle", err) end
        end
        return exit(...)
    end
end

return Card
