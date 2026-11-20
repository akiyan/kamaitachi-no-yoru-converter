-- Trace the real presentation worker after deterministic new-game startup.
-- No ROM bytes or game memory are modified other than controller input.

local output_dir = assert(os.getenv("KAMAI_SCENARIO_PROBE_DIR"),
    "KAMAI_SCENARIO_PROBE_DIR is required")
local final_frame = tonumber(os.getenv("KAMAI_SCENARIO_PROBE_FINAL")) or 3000
local trace_start = tonumber(os.getenv("KAMAI_SCENARIO_PROBE_START")) or 2100
local input_end = tonumber(os.getenv("KAMAI_SCENARIO_INPUT_END")) or 2500
local wram = emu.memType.snesWorkRam
local frame = 0
local driver_exec_total = 0
local driver_exec_previous = 0
local trace = assert(io.open(output_dir .. "/trace.csv", "wb"))
local events = assert(io.open(output_dir .. "/events.csv", "wb"))
trace:write("frame,cpu_pc,mailbox,worker_execs,worker_total,job_2e00,job_2e02,job_2e04,job_5610,job_5612,renderer_dirty,renderer_state,animation_mode,motion_variant\n")
events:write("frame,event,cpu_pc,value\n")

local function write_binary(path, data)
    local file = assert(io.open(path, "wb"))
    file:write(data)
    file:close()
end

local function hex16(address)
    return string.format("%04X", emu.read16(address, wram, false))
end

local function count_driver_exec()
    driver_exec_total = driver_exec_total + 1
    local cpu = emu.getCpuState(emu.cpuType.snes)
    events:write(string.format("%d,driver,%02X:%04X,%s\n", frame,
        cpu.k, cpu.pc, hex16(0x1C84)))
    events:flush()
end

local function count_scenario_presentation()
    local cpu = emu.getCpuState(emu.cpuType.snes)
    events:write(string.format("%d,scenario_103a,%02X:%04X,%s\n", frame,
        cpu.k, cpu.pc, hex16(0x15D6)))
    events:flush()
end


local function count_mailbox_store()
    local cpu = emu.getCpuState(emu.cpuType.snes)
    events:write(string.format("%d,mailbox_store,%02X:%04X,A=%04X X=%04X\n",
        frame, cpu.k, cpu.pc, cpu.a & 0xFFFF, cpu.x & 0xFFFF))
    events:flush()
end

local function observe_mailbox_write(address, value)
    local cpu = emu.getCpuState(emu.cpuType.snes)
    events:write(string.format("%d,mailbox_write,%02X:%04X,value=%04X\n",
        frame, cpu.k, cpu.pc, value & 0xFFFF))
    events:flush()
end

local function on_input_polled()
    -- The same deterministic pulse train used by mesen_boot_probe.lua, but
    -- stop before the observation window so the game settles at a text wait.
    local phase = (frame - 1500) % 90
    local pressed = frame >= 1500 and frame <= input_end and phase < 2
    emu.setInput({ a = pressed, start = pressed }, 0)
end

local function on_end_frame()
    frame = frame + 1
    if frame >= trace_start then
        local cpu = emu.getCpuState(emu.cpuType.snes)
        local per_frame = driver_exec_total - driver_exec_previous
        trace:write(string.format(
            "%d,%02X:%04X,%s,%d,%d,%s,%s,%s,%s,%s,%s,%s,%s,%s\n",
            frame, cpu.k, cpu.pc, hex16(0x1C84), per_frame,
            driver_exec_total, hex16(0x2E00), hex16(0x2E02),
            hex16(0x2E04), hex16(0x5610), hex16(0x5612),
            hex16(0x166E), hex16(0x1611), hex16(0x1CF2),
            hex16(0x5D42)))
        trace:flush()
        driver_exec_previous = driver_exec_total
    end
    if frame >= trace_start and frame % 60 == 0 then
        write_binary(string.format("%s/frame_%04d.png", output_dir, frame),
            emu.takeScreenshot())
    end
    if frame >= final_frame then
        trace:close()
        events:close()
        emu.stop(0)
    end
end

emu.addMemoryCallback(count_driver_exec, emu.callbackType.exec,
    0x03BB08, 0x03BB08, emu.cpuType.snes, emu.memType.snesMemory)
emu.addMemoryCallback(count_scenario_presentation, emu.callbackType.exec,
    0x00B20D, 0x00B20D, emu.cpuType.snes, emu.memType.snesMemory)
emu.addMemoryCallback(count_mailbox_store, emu.callbackType.exec,
    0x00ABCD, 0x00ABCD, emu.cpuType.snes, emu.memType.snesMemory)
emu.addMemoryCallback(count_mailbox_store, emu.callbackType.exec,
    0x00B210, 0x00B210, emu.cpuType.snes, emu.memType.snesMemory)
emu.addMemoryCallback(observe_mailbox_write, emu.callbackType.write,
    0x1C84, 0x1C85, emu.cpuType.snes, emu.memType.snesWorkRam)
emu.addEventCallback(on_input_polled, emu.eventType.inputPolled)
emu.addEventCallback(on_end_frame, emu.eventType.endFrame)
