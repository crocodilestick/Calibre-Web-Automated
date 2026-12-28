--[[--
JSON and file downloads over HTTP(S) for CWA's sync API (/api/sync/v1).
Returns (status code, decoded body or nil). A network failure gives (nil, message).
--]]

local JSON = require("json")
local http = require("socket.http")
local ltn12 = require("ltn12")
local logger = require("logger")
local socket = require("socket")
local socketutil = require("socketutil")

local Client = {}

-- Seconds per network block and per whole request. Syncs run when a book opens or
-- closes, so an unreachable server must not hold the reader for long.
local BLOCK_TIMEOUT, TOTAL_TIMEOUT = 5, 20
-- CWA may write metadata into a book before it sends the first byte.
local DOWNLOAD_BLOCK_TIMEOUT = 60
-- Years of reading take CWA a while the first time.
local UPLOAD_BLOCK_TIMEOUT = 120
-- A server that is there takes a connection at once.
local CONNECT_TIMEOUT = 8

local function trim_slash(url)
    return (url:gsub("/+$", ""))
end

function Client.normalise_server(url)
    url = (url or ""):gsub("^%s+", ""):gsub("%s+$", "")
    if url == "" then return nil end
    if not url:match("^%a[%w+.-]*://") then
        url = "http://" .. url
    end
    -- People paste the KOReader sync address or a page of the web app.
    url = trim_slash(url):gsub("/kosync$", ""):gsub("/app$", ""):gsub("/opds$", "")
    return url
end

--- One JSON request. ``auth`` is ``{ username, userkey }``: KOReader's Progress sync
-- account, which CWA's sync API accepts as it does on /kosync.
function Client.request(method, server, path, payload, auth)
    local body = payload ~= nil and JSON.encode(payload) or nil
    local headers = { ["Accept"] = "application/json" }
    if body then
        headers["Content-Type"] = "application/json"
        headers["Content-Length"] = tostring(#body)
    end
    if auth then
        headers["x-auth-user"] = auth.username
        headers["x-auth-key"] = auth.userkey
    end
    local sink = {}
    socketutil:set_timeout(BLOCK_TIMEOUT, TOTAL_TIMEOUT)
    local ok, code, _, status = pcall(function()
        return socket.skip(1, http.request{
            url = trim_slash(server) .. path,
            method = method,
            headers = headers,
            source = body and ltn12.source.string(body) or nil,
            sink = ltn12.sink.table(sink),
        })
    end)
    socketutil:reset_timeout()
    if not ok then
        logger.warn("CWA: request failed", method, path, code)
        return nil, tostring(code)
    end
    if type(code) ~= "number" then
        logger.warn("CWA: no HTTP status", path, code, status)
        return nil, tostring(status or code)
    end
    local decoded
    local text = table.concat(sink)
    if text ~= "" then
        local parsed_ok, value = pcall(JSON.decode, text, JSON.decode.simple)
        if parsed_ok and type(value) == "table" then decoded = value end
    end
    return code, decoded
end

function Client.post(server, path, payload, auth)
    return Client.request("POST", server, path, payload or {}, auth)
end

function Client.get(server, path, auth)
    return Client.request("GET", server, path, nil, auth)
end

--- Whether the server takes a connection. An e-reader's Wi-Fi can be dead while the system still
-- calls it connected, and a download would wait a minute to find out.
function Client.reachable(server)
    if http.PROXY then return true end -- the proxy is the one to ask, and http does that
    local ok, connected, err = pcall(function()
        local url = require("socket.url").parse(server)
        local connection = socket.tcp()
        connection:settimeout(CONNECT_TIMEOUT)
        local done, why = connection:connect(url.host, tonumber(url.port) or (url.scheme == "https" and 443 or 80))
        connection:close()
        return done, why
    end)
    if ok and not connected then logger.warn("CWA: no connection to the server", err) end
    return not ok or connected ~= nil
end

--- Save an answer's body to ``path``. Returns the status code, plus the decoded error for
-- anything but 200, or (nil, message). ``path`` is only left behind for a complete 200.
-- For subprocesses: no limit on the whole transfer, only on how long the server is silent.
function Client.download(server, path, auth, dest)
    local file, open_error = io.open(dest, "wb")
    if not file then return nil, tostring(open_error) end
    local size = 0
    local write_error
    socketutil:set_timeout(DOWNLOAD_BLOCK_TIMEOUT, -1)
    local ok, code, headers, status = pcall(function()
        return socket.skip(1, http.request{
            url = trim_slash(server) .. path,
            method = "GET",
            headers = { ["x-auth-user"] = auth.username, ["x-auth-key"] = auth.userkey },
            sink = function(chunk)
                if chunk then
                    local written, err = file:write(chunk)
                    if not written then
                        write_error = err
                        return nil, err
                    end
                    size = size + #chunk
                end
                return 1
            end,
        })
    end)
    socketutil:reset_timeout()
    local flushed, flush_error = file:flush()
    if flushed then pcall(function() require("ffi/util").fsyncOpenedFile(file) end) end
    file:close()
    local failed
    if not ok then
        failed = code
    elseif write_error or not flushed then
        failed = write_error or flush_error
    elseif type(code) ~= "number" then
        failed = status or code
    elseif code == 200 then
        local expected = tonumber(headers and headers["content-length"])
        if size > 0 and (not expected or expected == size) then return 200 end
        failed = "the file arrived incomplete"
    end
    local body
    if not failed then
        local answer = io.open(dest, "rb")
        local text = answer and answer:read(65536) or ""
        if answer then answer:close() end
        local parsed_ok, value = pcall(JSON.decode, text, JSON.decode.simple)
        if parsed_ok and type(value) == "table" then body = value end
    end
    os.remove(dest)
    if failed then
        logger.warn("CWA: download failed", path, failed)
        return nil, tostring(failed)
    end
    return code, body
end

--- Send the file at ``path`` whole. Returns the status code, or (nil, message). For subprocesses, as
-- Client.download: CWA reads the file before it answers.
function Client.upload(server, path, auth, source)
    local size = require("libs/libkoreader-lfs").attributes(source, "size")
    local file, open_error = io.open(source, "rb")
    if not file then return nil, tostring(open_error) end
    socketutil:set_timeout(UPLOAD_BLOCK_TIMEOUT, -1)
    local ok, code, _headers, status = pcall(function()
        return socket.skip(1, http.request{
            url = trim_slash(server) .. path,
            method = "PUT",
            headers = { ["x-auth-user"] = auth.username, ["x-auth-key"] = auth.userkey,
                        ["Content-Type"] = "application/octet-stream", ["Content-Length"] = tostring(size) },
            source = ltn12.source.file(file),
            sink = ltn12.sink.null(),
        })
    end)
    socketutil:reset_timeout()
    if ok and type(code) == "number" then return code end
    logger.warn("CWA: upload failed", path, code)
    return nil, tostring(ok and status or code)
end

--- Percent-encode a query value.
function Client.escape(value)
    return (tostring(value):gsub("[^%w%-%._~]", function(c) return string.format("%%%02X", c:byte()) end))
end

function Client.error_message(code, body)
    if body and type(body.error) == "table" and body.error.message then
        return body.error.message
    end
    if code == 404 then
        return "This server does not offer pairing. Update CWA to 5.0 or newer."
    end
    return "Server answered " .. tostring(code)
end

return Client
