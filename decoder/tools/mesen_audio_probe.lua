-- Runtime audio trace for the unmodified ROM in MesenCE --testRunner.
-- Advances the opening automatically and records the scenario handlers, the
-- SPC mailbox handlers, selector RAM, sequence pointers, and DSP writes.

local output_dir = assert(os.getenv("KAMAI_AUDIO_PROBE_OUT"),
    "KAMAI_AUDIO_PROBE_OUT is required")
local stop_frame = tonumber(os.getenv("KAMAI_AUDIO_PROBE_STOP")) or 12000
local input_start = tonumber(os.getenv("KAMAI_AUDIO_PROBE_INPUT_START")) or 1500
local input_end = tonumber(os.getenv("KAMAI_AUDIO_PROBE_INPUT_END")) or 11000

local wram = emu.memType.snesWorkRam
local spc = emu.memType.spcRam
local frame = 0
local dsp_address = 0
local trace = assert(io.open(output_dir .. "/events.csv", "wb"))
trace:write("frame,domain,event,pc,a,x,y,arg0,arg1,arg2,detail\n")

local function hex2(value) return string.format("%02X", value % 0x100) end
local function hex4(value) return string.format("%04X", value % 0x10000) end

local function write_event(domain, event, cpu, arg0, arg1, arg2, detail)
    trace:write(string.format("%d,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s\n",
        frame, domain, event, hex4(cpu.pc), hex2(cpu.a), hex2(cpu.x),
        hex2(cpu.y), arg0 or "", arg1 or "", arg2 or "", detail or ""))
end

local scenario_handlers = {
    [0x00AF26] = "scenario_1041_play",
    [0x00AF44] = "scenario_1042_stop",
    [0x00AF62] = "scenario_1043_fade_in",
    [0x00AF85] = "scenario_1044_fade_out_stop",
    [0x00AFA8] = "scenario_104A_volume_pan",
    [0x00AFC0] = "scenario_1049_volume_pan_track",
    [0x00AFDD] = "scenario_1040_1047_control",
    [0x00B008] = "scenario_1048_play_control",
    [0x00B02B] = "scenario_1045_play_force_sync",
    [0x00B049] = "scenario_1046_marker",
    [0x00B590] = "cpu_command_04_play",
    [0x00B64E] = "cpu_command_08_control",
    [0x00B88B] = "cpu_enqueue_apu_05",
    [0x00EB80] = "control_lab_start",
    [0x00EB9F] = "control_lab_apply",
}

for address, name in pairs(scenario_handlers) do
    emu.addMemoryCallback(function()
        local cpu = emu.getCpuState(emu.cpuType.snes)
        write_event("SCPU", name, cpu,
            hex4(emu.read16(0x15D6, wram, false)),
            hex4(emu.read16(0x15D8, wram, false)),
            hex4(emu.read16(0x15DA, wram, false)), "")
        trace:flush()
    end, emu.callbackType.exec, address, address,
        emu.cpuType.snes, emu.memType.snesMemory)
end

local apu_handlers = {
    [0x0BD9] = "apu_mailbox_dispatch",
    [0x0D0A] = "apu_02_stop",
    [0x0D1E] = "apu_03_fade_in",
    [0x0D9E] = "apu_04_fade_out_stop",
    [0x0DC9] = "apu_05_control_program",
    [0x0E1E] = "apu_09_marker",
    [0x0E4E] = "apu_0C_play",
    [0x0ECA] = "apu_0D_volume_pan",
    [0x195F] = "sequence_E0_selector_branch",
    [0x1991] = "sequence_E0_result",
    [0x1A48] = "sequence_EA_jump",
    [0x1E01] = "note_trigger",
    [0x2400] = "control_opcode_05_selector",
}

for address, name in pairs(apu_handlers) do
    emu.addMemoryCallback(function()
        local cpu = emu.getCpuState(emu.cpuType.spc)
        local x = cpu.x % 0x100
        local group = emu.read(0x02A3 + x, spc, false)
        local detail = string.format(
            "selector=%s;ptr=%s;group=%s;voice=%s;mailbox=%s/%s/%s/%s",
            hex2(emu.read(0x03F7 + group, spc, false)),
            hex4(emu.read16(x, spc, false)),
            hex2(group),
            hex2(emu.read(0x037F + x, spc, false)),
            hex2(emu.read(0x00F4, spc, false)), hex2(emu.read(0x00F5, spc, false)),
            hex2(emu.read(0x00F6, spc, false)), hex2(emu.read(0x00F7, spc, false)))
        write_event("SPC", name, cpu, "", "", "", detail)
        trace:flush()
    end, emu.callbackType.exec, address, address,
        emu.cpuType.spc, emu.memType.spcMemory)
end

emu.addMemoryCallback(function(_address, value)
    dsp_address = value % 0x80
end, emu.callbackType.write, 0xF2, 0xF2,
    emu.cpuType.spc, emu.memType.spcMemory)

emu.addMemoryCallback(function(_address, value)
    local cpu = emu.getCpuState(emu.cpuType.spc)
    write_event("DSP", "write", cpu, hex2(dsp_address), hex2(value), "", "")
end, emu.callbackType.write, 0xF3, 0xF3,
    emu.cpuType.spc, emu.memType.spcMemory)

emu.addMemoryCallback(function(address, value)
    local cpu = emu.getCpuState(emu.cpuType.spc)
    write_event("SPC", "selector_write", cpu,
        hex4(address), hex2(value), "", "selector array $03F7+sound-group")
    trace:flush()
end, emu.callbackType.write, 0x03F7, 0x0406,
    emu.cpuType.spc, emu.memType.spcMemory)

local function on_input_polled()
    local phase = (frame - input_start) % 90
    local pressed = frame >= input_start and frame <= input_end and phase < 2
    emu.setInput({ a = pressed, start = pressed }, 0)
end

local function on_end_frame()
    frame = frame + 1
    if frame >= stop_frame then
        trace:close()
        emu.stop(0)
    end
end

emu.addEventCallback(on_input_polled, emu.eventType.inputPolled)
emu.addEventCallback(on_end_frame, emu.eventType.endFrame)
