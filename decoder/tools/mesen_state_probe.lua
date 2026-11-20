-- Dump MesenCE's SNES state-table keys at a stable boot frame.
local frame = 0
local output = assert(os.getenv("KAMAI_STATE_PROBE_OUT"), "KAMAI_STATE_PROBE_OUT is required")

local function serialize(value, indent, seen)
    indent = indent or ""
    seen = seen or {}
    if type(value) ~= "table" then return tostring(value) end
    if seen[value] then return "<cycle>" end
    seen[value] = true
    local lines = {"{"}
    local keys = {}
    for key in pairs(value) do keys[#keys + 1] = key end
    table.sort(keys, function(a, b) return tostring(a) < tostring(b) end)
    for _, key in ipairs(keys) do
        lines[#lines + 1] = indent .. "  " .. tostring(key) .. " = " ..
            serialize(value[key], indent .. "  ", seen)
    end
    lines[#lines + 1] = indent .. "}"
    return table.concat(lines, "\n")
end

local function on_end_frame()
    frame = frame + 1
    if frame == 1500 then
        local file = assert(io.open(output, "wb"))
        file:write(serialize(emu.getState()))
        file:close()
        emu.stop(0)
    end
end

emu.addEventCallback(on_end_frame, emu.eventType.endFrame)
