-- Build a reusable savestate immediately before a naturally scheduled
-- presentation worker launch.  The game is advanced only with deterministic
-- controller pulses; no ROM or WRAM values are patched.

local output_path = assert(os.getenv("KAMAI_PRESENTATION_BASELINE_OUT"),
    "KAMAI_PRESENTATION_BASELINE_OUT is required")
local minimum_frame = tonumber(os.getenv("KAMAI_PRESENTATION_BASELINE_MIN")) or 9400
local input_end = tonumber(os.getenv("KAMAI_PRESENTATION_INPUT_END")) or 9500
local frame = 0
local saved = false

local function write_binary(path, data)
    local file = assert(io.open(path, "wb"))
    file:write(data)
    file:close()
end

local function on_input_polled()
    local phase = (frame - 1500) % 90
    local pressed = frame >= 1500 and frame <= input_end and phase < 2
    emu.setInput({ a = pressed, start = pressed }, 0)
end

local function on_stable_idle()
    if saved or frame < minimum_frame then return end
    saved = true
    local cpu = emu.getCpuState(emu.cpuType.snes)
    -- Save at the common idle loop shortly before the naturally occurring
    -- $45 presentation launch (~frame 9692).  This leaves enough whole-frame
    -- distance for a loaded script to observe the mailbox transition.
    write_binary(output_path, emu.createSavestate())
    write_binary(output_path .. ".png", emu.takeScreenshot())
    local metadata = assert(io.open(output_path .. ".txt", "wb"))
    metadata:write(string.format(
        "frame=%d\npc=$%02X:%04X\nmailbox_before=$%04X\nsource=deterministic real-ROM execution\n",
        frame, cpu.k, cpu.pc,
        emu.read16(0x1C84, emu.memType.snesWorkRam, false)))
    metadata:close()
    emu.stop(0)
end

local function on_end_frame()
    frame = frame + 1
    if frame >= 12000 and not saved then
        emu.log("No natural presentation launch reached")
        emu.stop(1)
    end
end

emu.addMemoryCallback(on_stable_idle, emu.callbackType.exec,
    0x00825D, 0x00825D, emu.cpuType.snes, emu.memType.snesMemory)
emu.addEventCallback(on_input_polled, emu.eventType.inputPolled)
emu.addEventCallback(on_end_frame, emu.eventType.endFrame)
