--[[--
CWA's look for the windows that pop up in KOReader while Bookshelf's Night Shelf theme is on:
messages, questions, lists of buttons, notices, text entry, the dictionary and Bookshelf's own
windows. They get CWA's letters and icons, square corners, a thin edge and, on a colour screen
at night, CWA's dark green paper. By day the paper is white, as in KOReader: e-ink makes a muddy cream. KOReader's menus, lists and keyboard stay as they are.

KOReader builds each window in one go, so it finds our fonts and sizes while it builds one and its
own again right after. The paper is a tint over the finished window: its parts are all drawn
black on white. Nothing on disk changes, and a window that can't be dressed is KOReader's own.

CWA's own questions wear it from the first start on, before the theme is set: see Dress.own().
--]]

local Font = require("ui/font")
local Size = require("ui/size")
local lfs = require("libs/libkoreader-lfs")
local logger = require("logger")
local Screen = require("device").screen

local SERIF, SANS = "InstrumentSerif-Regular.ttf", "SpaceGrotesk-Regular.ttf"
-- KOReader's names for the letters of its windows. Those for code, symbols and keys stay.
local LETTERS = { cfont = true, ffont = true, smallffont = true, largeffont = true, infofont = true, smallinfofont = true, smallinfofontbold = true, x_smallinfofont = true, xx_smallinfofont = true }
local TITLES = { tfont = true, smalltfont = true, x_smalltfont = true } -- in the serif, a little larger: it is narrow
local ICONS = debug.getinfo(1, "S").source:match("^@(.*/)") .. "icons/"
local OUR_ICONS = { ["notice-info"] = true, ["notice-question"] = true, ["notice-warning"] = true }

local Dress = {
    is_on = function() return false end, -- whether the theme is on
    fonts = nil, -- where the fonts are before the look is set up
}

local failed = {}
local function try(name, fn, ...)
    if failed[name] then return nil end
    local ok, result = pcall(fn, ...)
    if ok then return result end
    failed[name] = true
    logger.warn("CWA: windows go without their", name, result)
end

--- Use the fonts in this folder until they are in KOReader's own. KOReader looks for a font from
--- its "fonts" folder on, so the way there has to start in that one.
function Dress.fontsFrom(folder)
    local here = (lfs.currentdir() or "") .. "/"
    if folder:sub(1, #here) == here then folder = folder:sub(#here + 1) end
    Dress.fonts = folder:sub(1, 1) == "/" and folder or "../" .. folder:gsub("^%./", "")
end

--- One of our fonts, also from the download when it isn't in KOReader's folder yet.
local function font_file(name)
    local path = Dress.fonts and Dress.fonts .. name
    if path and lfs.attributes(path:sub(1, 1) == "/" and path or "./fonts/" .. path, "mode") == "file" then return path end
    return name
end

-- While a window is built ----------------------------------------------------

local building = false

--- Put our values in for the time it takes to run fn.
local function with_ours(fn, ...)
    if building then return fn(...) end
    local put = {}
    local function set(owner, name, value)
        if type(owner) ~= "table" then return end
        table.insert(put, { owner, name, rawget(owner, name) })
        rawset(owner, name, value)
    end
    local get_face = Font.getFace
    set(Font, "getFace", function(self, name, size, ...)
        local kind, face = name or "cfont", nil
        if TITLES[kind] then
            face = get_face(self, font_file(SERIF), math.floor((size or self.sizemap[kind]) * 1.2), ...)
        elseif LETTERS[kind] then
            face = get_face(self, font_file(SANS), size or self.sizemap[kind], ...)
        end
        return face or get_face(self, name, size, ...)
    end)
    local TitleBar = package.loaded["ui/widget/titlebar"]
    for name, letters in pairs({ title_face_not_fullscreen = "x_smalltfont", title_face_fullscreen = "smalltfont",
                                 subtitle_face = "xx_smallinfofont", info_text_face = "x_smallinfofont" }) do
        local face = TitleBar and TitleBar[name]
        if face then set(TitleBar, name, Font:getFace(letters, face.orig_size)) end
    end
    set(Size.radius, "window", 0)
    set(Size.radius, "button", 0)
    local Space = package.loaded["lib/bookshelf_space"]
    if Space then
        set(Space.radius, "window", 0)
        set(Space.radius, "button", 0)
    end
    set(require("ui/widget/button"), "text_font_bold", false)
    building = true
    local result = { pcall(fn, ...) }
    building = false
    for i = #put, 1, -1 do rawset(put[i][1], put[i][2], put[i][3]) end
    if not result[1] then error(result[2], 0) end
    return unpack(result, 2, table.maxn(result))
end

--- KOReader picks the faces of a window's kind when it starts: give this one ours.
local function own_faces(window)
    for _i, name in ipairs({ "face", "title_face", "info_face", "input_face", "description_face" }) do
        local face = window[name]
        if rawget(window, name) == nil and type(face) == "table" and face.orig_size and not window.monospace_font then
            -- A list of buttons writes its title in the letters of a message.
            local heads = name == "title_face" or name == "info_face" and type(window.title) == "string" and #window.title <= 60
            window[name] = Font:getFace(heads and "x_smalltfont" or "infofont", face.orig_size)
        end
    end
end

-- The paper ------------------------------------------------------------------

local function has_paper() return Screen:isColorEnabled() and (Screen.night_mode or Screen.bb:getInverse() == 1) end

local function paint_paper(bb, x, y, w, h)
    local Blitbuffer = require("ffi/blitbuffer")
    if bb:getInverse() == 1 then
        -- Night mode by KOReader itself: black turns to a very dark green, white stays white.
        bb:blendRectRGB32(x, y, w, h, Blitbuffer.ColorRGB32(0x64, 0xBA, 0xA4, 0x24):invert())
    else -- the screen turns the picture negative
        bb:multiplyRectRGB(x, y, w, h, Blitbuffer.ColorRGB32(0xF1, 0xE5, 0xE8, 0xFF))
    end
end

--- Where a dressed window is on the screen; nil for one you can look through.
local function area_of(window)
    local frame = window.cwa_frame
    if not frame or not frame.dimen or window.invisible or window.movable and window.movable.alpha then return nil end
    local size = frame:getSize()
    return frame.dimen.x, frame.dimen.y, math.max(size.w, frame.width or 0), math.max(size.h, frame.height or 0)
end

--- A button shows its tap by drawing itself again, white, on the finished window.
local function keep_paper(UIManager)
    local repaint = UIManager.widgetRepaint
    UIManager.widgetRepaint = function(manager, widget, x, y)
        local stack = manager._window_stack or {}
        local window = stack[#stack] and stack[#stack].widget
        local wx, wy, ww, wh
        if widget and window and window.cwa_frame and has_paper() then wx, wy, ww, wh = area_of(window) end
        if not wx then return repaint(manager, widget, x, y) end
        local crop = widget.show_parent and widget.show_parent.cropping_widget
        if crop and not require("util").arrayReferences(crop, widget) then crop = nil end
        local size = crop and crop.dimen or widget:getSize()
        local at_x, at_y = crop and crop.dimen.x or x, crop and crop.dimen.y or y
        local w, h = math.max(size.w, widget.width or 0), math.max(size.h, widget.height or 0)
        if at_x < wx or at_y < wy or at_x + w > wx + ww or at_y + h > wy + wh then return repaint(manager, widget, x, y) end
        Screen.bb:paintRect(at_x, at_y, w, h, require("ffi/blitbuffer").COLOR_WHITE)
        repaint(manager, widget, x, y)
        try("paper under a tapped button", paint_paper, Screen.bb, at_x, at_y, w, h)
    end
end

-- The kinds of windows -------------------------------------------------------

--- ZenOS has a look of its own for the dictionary and the menu over selected text.
local function zen_reads()
    local reader = package.loaded["apps/reader/readerui"]
    local ui = reader and reader.instance
    return ui ~= nil and (ui.zenos or ui.zen_ui) ~= nil
end

-- frame: the field that holds the window's frame. edge: whether its edge gets thinner.
-- skip(window): leave this one alone. also: other functions that build parts of it.
local KINDS = {
    { "ui/widget/infomessage", edge = true },
    { "ui/widget/confirmbox", edge = true },
    { "ui/widget/multiconfirmbox", edge = true },
    { "ui/widget/buttondialog", edge = true, skip = function(window) return window.anchor and zen_reads() end },
    { "ui/widget/notification", frame = "frame", edge = true },
    { "ui/widget/trapwidget", frame = "frame", skip = function(window) return window.what end }, -- our card draws itself
    { "ui/widget/inputdialog", frame = "dialog_frame", edge = true, skip = function(window) return window.fullscreen end },
    { "ui/widget/textviewer", frame = "frame", edge = true },
    { "ui/widget/dictquicklookup", frame = "dict_frame", edge = true, skip = zen_reads, also = { "update" } },
    { "lib/bookshelf_reviews_modal", frame = "frame", shelf = true, also = { "_assemble" } },
    { "lib/bookshelf_page_dialog", frame = "frame", shelf = true, also = { "refresh" } },
    { "lib/bookshelf_library_modal", frame = "frame", shelf = true, also = { "refresh" } },
}

local function dress(class, kind)
    local function wants(window)
        if window.cwa_own then return true end
        return Dress.is_on() and not (kind.skip and kind.skip(window))
    end
    local function finish(window)
        local frame = kind.frame and window[kind.frame] or not kind.frame and window.movable and window.movable[1]
        if type(frame) ~= "table" then return end
        frame.radius = 0
        if kind.edge and frame.bordersize and frame.bordersize > 0 then frame.bordersize = Size.border.default end
        window.cwa_frame = frame
    end
    local init, paint = class.init, class.paintTo
    class.init = function(window, ...)
        if not try("kind", wants, window) then return init(window, ...) end
        return with_ours(function(...)
            try("letters", own_faces, window)
            local result = init(window, ...)
            try("edge", finish, window)
            return result
        end, ...)
    end
    for _i, name in ipairs(kind.also or {}) do
        local build = class[name]
        if type(build) == "function" then
            class[name] = function(window, ...)
                if not window.cwa_frame and not building then return build(window, ...) end
                return with_ours(function(...)
                    local result = build(window, ...)
                    try("edge", finish, window)
                    return result
                end, ...)
            end
        end
    end
    class.paintTo = function(window, bb, x, y)
        local result = paint(window, bb, x, y)
        if window.cwa_frame and has_paper() then
            try("paper", function()
                local wx, wy, w, h = area_of(window)
                if wx then paint_paper(bb, wx, wy, w, h) end
            end)
        end
        return result
    end
end

--- Dress a kind now, or when KOReader or Bookshelf first loads it: some are big and seldom used.
local function when_loaded(name, make)
    if package.loaded[name] then return make(package.loaded[name]) end
    local before = package.preload[name]
    package.preload[name] = function()
        package.preload[name], package.loaded[name] = before, nil
        local class = require(name)
        try(name, make, class)
        return class
    end
end

Dress.whenLoaded = when_loaded

--- A window Bookshelf builds without a kind of its own: its frame gets our edge and paper.
function Dress.frame(window, frame, edge)
    frame.radius = 0
    if edge then frame.bordersize = edge end
    window.cwa_frame = frame
    local paint = frame.paintTo
    frame.paintTo = function(own, bb, x, y)
        paint(own, bb, x, y)
        if has_paper() then
            local size = own:getSize()
            try("paper", paint_paper, bb, x, y, size.w, size.h)
        end
    end
end

--- KOReader's kinds first; Bookshelf's once its look starts. Each kind is dressed once.
function Dress.install(with_shelf)
    if not Dress.installed then
        Dress.installed = true
        when_loaded("ui/widget/iconwidget", function(Icon)
            local init = Icon.init
            Icon.init = function(icon, ...)
                if building and OUR_ICONS[icon.icon] and not icon.file and not icon.image then
                    icon.file = ICONS .. icon.icon .. ".svg"
                end
                return init(icon, ...)
            end
        end)
        try("paper under a tapped button", keep_paper, require("ui/uimanager"))
    end
    for _i, kind in ipairs(KINDS) do
        if not kind.done and (with_shelf or not kind.shelf) then
            kind.done = true
            try(kind[1], when_loaded, kind[1], function(class) dress(class, kind) end)
        end
    end
end

-- CWA's own windows ----------------------------------------------------------

--- Whether our windows can be dressed: the theme is on, or the download brought its fonts.
local function can_dress() return Dress.fonts ~= nil or Dress.is_on() end

--- Lines of text for a window of ours, in its letters.
local function words(text, size, width, serif, align)
    return require("ui/widget/textboxwidget"):new{ text = text, width = width, alignment = align or "left",
        face = Font:getFace(font_file(serif and SERIF or SANS), size), not_focusable = true }
end

--- A question or message of ours: options as KOReader's ConfirmBox has them, with a title too.
function Dress.ask(options)
    local ConfirmBox = require("ui/widget/confirmbox")
    local title, text = options.title, options.text
    options.title = nil
    local box = can_dress() and try("title", function()
        Dress.install()
        local dressed = {}
        for name, value in pairs(options) do dressed[name] = value end
        dressed.cwa_own, dressed.text, dressed.face = true, title, Font:getFace(font_file(SERIF), 28)
        local made = ConfirmBox:new(dressed)
        -- KOReader leaves no room between the text and the right edge.
        if text then made:addWidget(words(text, 18, made:getAddedWidgetAvailableWidth() - 2 * Size.padding.large)) end
        return made
    end)
    if not box then
        options.text = text and title .. "\n\n" .. text or title
        box = ConfirmBox:new(options)
    end
    require("ui/uimanager"):show(box)
    return box
end

--- The code to pair with: what to do, the QR code, the address and the code in large.
function Dress.code(options)
    local ButtonDialog = require("ui/widget/buttondialog")
    local QRWidget = require("ui/widget/qrwidget")
    local dressed = can_dress()
    if dressed then Dress.install() end
    local short = math.min(Screen:getWidth(), Screen:getHeight())
    local width = math.floor(short * 0.8)
    local inside = width - 4 * Size.padding.large
    local side = math.floor(short * 0.4)
    local function line(text, size, serif)
        if dressed then return words(text, size, inside, serif, "center") end
        return require("ui/widget/textboxwidget"):new{ text = text, width = inside, alignment = "center",
            face = Font:getFace("infofont", size), not_focusable = true }
    end
    local parts = {}
    local ok, qr = pcall(function() return QRWidget:new{ text = options.address, width = side, height = side, not_focusable = true } end)
    if ok and qr and qr.image then
        -- A camera needs four of the code's squares of white around it; our address makes 25 or more.
        table.insert(parts, require("ui/widget/container/framecontainer"):new{ bordersize = 0, margin = 0, padding = math.ceil(side * 4 / 25),
            background = require("ffi/blitbuffer").COLOR_WHITE, not_focusable = true, qr })
    end
    table.insert(parts, line(options.address, 16))
    table.insert(parts, line(options.code, 34, true))
    table.insert(parts, line(options.note, 16))
    return ButtonDialog:new{
        cwa_own = dressed or nil,
        width = width,
        title = options.title,
        title_align = "center",
        dismissable = false,
        _added_widgets = parts,
        buttons = options.buttons,
    }
end

return Dress
