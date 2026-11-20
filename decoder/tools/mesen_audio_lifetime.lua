-- Lightweight lifetime probe for one real SPC sound-record playback.
-- Natural completion is the driver's own sound-slot release ($03BF+slot=0),
-- not a waveform-silence heuristic.

local output_path = assert(os.getenv("KAMAI_AUDIO_LIFETIME_OUT"))
local stop_frame = tonumber(os.getenv("KAMAI_AUDIO_LIFETIME_STOP")) or 1800
local sequence_id = tonumber(os.getenv("KAMAI_AUDIO_LIFETIME_SEQUENCE"))
local spc = emu.memType.spcRam
local frame = 0
local first_active = nil
local last_active = nil
local natural_end = nil
local slot = nil
local notes = 0
local ea_jumps = 0
local e0_branches = 0
local max_channels = 0

local function active_channels(sound_slot)
    local count = 0
    for x = 0, 0x12, 2 do
        if emu.read(0x02A3 + x, spc, false) == sound_slot then
            count = count + 1
        end
    end
    return count
end

local function find_slot()
    for candidate = 0, 7 do
        if emu.read(0x03BF + candidate, spc, false) ~= 0 and
           emu.read(0x03B7 + candidate, spc, false) == sequence_id then
            return candidate
        end
    end
    return nil
end

emu.addMemoryCallback(function()
    notes = notes + 1
end, emu.callbackType.exec, 0x1E01, 0x1E01,
    emu.cpuType.spc, emu.memType.spcMemory)

emu.addMemoryCallback(function()
    ea_jumps = ea_jumps + 1
end, emu.callbackType.exec, 0x1A48, 0x1A48,
    emu.cpuType.spc, emu.memType.spcMemory)

emu.addMemoryCallback(function()
    e0_branches = e0_branches + 1
end, emu.callbackType.exec, 0x195F, 0x195F,
    emu.cpuType.spc, emu.memType.spcMemory)

local function finish()
    local out = assert(io.open(output_path, "wb"))
    local still_active = false
    local channels = 0
    if slot ~= nil then
        channels = active_channels(slot)
        still_active = emu.read(0x03BF + slot, spc, false) ~= 0 or channels > 0
    end
    out:write("sequence_id,slot,first_active_frame,last_active_frame,natural_end_frame,still_active,active_channels,note_count,ea_jump_count,e0_branch_count,stop_frame\n")
    out:write(string.format("%d,%s,%s,%s,%s,%s,%d,%d,%d,%d,%d\n",
        sequence_id,
        slot == nil and "" or tostring(slot),
        first_active == nil and "" or tostring(first_active),
        last_active == nil and "" or tostring(last_active),
        natural_end == nil and "" or tostring(natural_end),
        still_active and "1" or "0", channels, notes, ea_jumps,
        e0_branches, stop_frame))
    out:close()
    emu.stop(0)
end

emu.addEventCallback(function()
    frame = frame + 1
    if slot == nil then
        slot = find_slot()
    end
    if slot ~= nil and natural_end == nil then
        local is_active = emu.read(0x03BF + slot, spc, false) ~= 0
        local channels = active_channels(slot)
        if channels > max_channels then max_channels = channels end
        if is_active or channels > 0 then
            if first_active == nil then first_active = frame end
            last_active = frame
        elseif first_active ~= nil then
            natural_end = frame
            finish()
            return
        end
    end
    if frame >= stop_frame then finish() end
end, emu.eventType.endFrame)
