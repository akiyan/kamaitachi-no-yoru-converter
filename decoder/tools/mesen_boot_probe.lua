-- Capture deterministic boot frames for selecting a presentation-lab baseline.
local capture_frames = {
    30, 60, 120, 180, 240, 360, 480, 600, 720, 900, 1200, 1500,
    1620, 1740, 1860, 1980, 2100, 2220, 2340, 2460, 2580, 2700,
    2820, 2940, 3060, 3180, 3300, 3420, 3540, 3660
}
local capture_set = {}
for _, value in ipairs(capture_frames) do capture_set[value] = true end

local frame = 0
local output_dir = assert(os.getenv("KAMAI_BOOT_PROBE_DIR"), "KAMAI_BOOT_PROBE_DIR is required")
local auto_input = os.getenv("KAMAI_BOOT_AUTO_INPUT") == "1"

local function write_binary(path, data)
    local file = assert(io.open(path, "wb"))
    file:write(data)
    file:close()
end

local function on_end_frame()
    frame = frame + 1
    if capture_set[frame] then
        local path = string.format("%s/frame_%04d.png", output_dir, frame)
        write_binary(path, emu.takeScreenshot())
    end
    if frame >= capture_frames[#capture_frames] then
        emu.stop(0)
    end
end

local function on_input_polled()
    if not auto_input then return end
    -- Two-poll A pulses, spaced far enough apart to cross fades and menus.
    local phase = (frame - 1500) % 90
    local pressed = frame >= 1500 and frame <= 3500 and phase < 2
    emu.setInput({ a = pressed, start = pressed }, 0)
end

emu.addEventCallback(on_input_polled, emu.eventType.inputPolled)
emu.addEventCallback(on_end_frame, emu.eventType.endFrame)
