-- Real-ROM presentation-command laboratory for MesenCE --testRunner.
-- Deterministic controller input advances the unmodified game to its first
-- natural nonzero presentation launch.  At the real worker entry, immediately
-- before LDA $1C84, only the command ID is replaced.  The scheduler, stack,
-- PPU state, background, and all handler execution remain genuine.

local command_id = assert(tonumber(os.getenv("KAMAI_PRESENTATION_ID")),
    "KAMAI_PRESENTATION_ID is required")
local output_dir = assert(os.getenv("KAMAI_PRESENTATION_OUT"),
    "KAMAI_PRESENTATION_OUT is required")
local post_frames = tonumber(os.getenv("KAMAI_PRESENTATION_POST_FRAMES")) or 180
local trigger_min_frame = tonumber(os.getenv("KAMAI_PRESENTATION_TRIGGER_MIN")) or 9000
local input_end = tonumber(os.getenv("KAMAI_PRESENTATION_INPUT_END")) or 9500

local wram = emu.memType.snesWorkRam
local vram = emu.memType.snesVideoRam
local cgram = emu.memType.snesCgRam
local oam = emu.memType.snesSpriteRam
local prg = emu.memType.snesPrgRom
local frame = 0
local injected = false
local trigger_frame = nil
local original_command = nil
local driver_exec_count = 0
local handler_exec_count = 0
local table_offset = 0x1BB53 + command_id * 2
local handler = emu.read16(table_offset, prg, false)
local trace = assert(io.open(output_dir .. "/trace.csv", "wb"))
trace:write("frame,relative,cpu_pc,mailbox,inidisp,bgmode,mosaic,tm,ts,cgwsel,cgadsub,renderer_dirty,renderer_state,animation_mode,motion_variant\n")

local function write_binary(path, data)
    local file = assert(io.open(path, "wb"))
    file:write(data)
    file:close()
end

local function dump_memory(memory_type, size)
    local chunks = {}
    local chunk = {}
    for address = 0, size - 1 do
        chunk[#chunk + 1] = string.char(emu.read(address, memory_type, false))
        if #chunk == 4096 then
            chunks[#chunks + 1] = table.concat(chunk)
            chunk = {}
        end
    end
    if #chunk > 0 then chunks[#chunks + 1] = table.concat(chunk) end
    return table.concat(chunks)
end

local function hex16(address)
    return string.format("%04X", emu.read16(address, wram, false))
end

local function capture(tag)
    write_binary(output_dir .. "/" .. tag .. "_wram.bin", dump_memory(wram, 0x20000))
    write_binary(output_dir .. "/" .. tag .. "_vram.bin", dump_memory(vram, 0x10000))
    write_binary(output_dir .. "/" .. tag .. "_cgram.bin", dump_memory(cgram, 0x0200))
    write_binary(output_dir .. "/" .. tag .. "_oam.bin", dump_memory(oam, emu.getMemorySize(oam)))
end

local function on_input_polled()
    local phase = (frame - 1500) % 90
    local pressed = not injected and frame >= 1500 and frame <= input_end and phase < 2
    emu.setInput({ a = pressed, start = pressed }, 0)
end

local function on_driver_exec()
    local mailbox = emu.read16(0x1C84, wram, false)
    if not injected and frame >= trigger_min_frame and mailbox < 0x0053 then
        injected = true
        trigger_frame = frame
        original_command = mailbox
        capture("before")
        local baseline_png = emu.takeScreenshot()
        write_binary(output_dir .. "/frame_-0002.png", baseline_png)
        write_binary(output_dir .. "/frame_-0001.png", baseline_png)
        emu.write16(0x1C84, command_id, wram)
    end
    if injected then driver_exec_count = driver_exec_count + 1 end
end

local function on_handler_exec()
    if injected then handler_exec_count = handler_exec_count + 1 end
end

local function on_end_frame()
    frame = frame + 1
    if injected then
        local relative = frame - trigger_frame - 1
        write_binary(string.format("%s/frame_%+05d.png", output_dir, relative),
            emu.takeScreenshot())
        write_binary(string.format("%s/cgram_%+05d.bin", output_dir, relative),
            dump_memory(cgram, 0x0200))
        local cpu = emu.getCpuState(emu.cpuType.snes)
        trace:write(string.format(
            "%d,%d,%02X:%04X,%s,%02X,%02X,%02X,%02X,%02X,%02X,%02X,%s,%s,%s,%s\n",
            frame, relative, cpu.k, cpu.pc, hex16(0x1C84),
            emu.read(0x0353, wram, false), emu.read(0x0354, wram, false),
            emu.read(0x0363, wram, false), emu.read(0x0377, wram, false),
            emu.read(0x0378, wram, false), emu.read(0x0383, wram, false),
            emu.read(0x0384, wram, false), hex16(0x166E), hex16(0x1611),
            hex16(0x1CF2), hex16(0x5D42)))
        trace:flush()
        if relative >= post_frames then
            capture("after")
            local handler_offset = 0x18000 + (handler & 0x7FFF)
            local evidence = assert(io.open(output_dir .. "/execution.txt", "wb"))
            evidence:write(string.format(
                "trigger_frame=%d\noriginal_command=$%04X\ninjected_command=$%04X\ndriver_file_offset=0x1BB08 exec_count=%d\nhandler=$03:%04X file_offset=0x%05X exec_count=%d\n",
                trigger_frame, original_command, command_id, driver_exec_count,
                handler, handler_offset, handler_exec_count))
            evidence:close()
            trace:close()
            emu.stop(0)
        end
    elseif frame >= 12000 then
        trace:close()
        emu.stop(1)
    end
end

emu.addMemoryCallback(on_driver_exec, emu.callbackType.exec,
    0x03BB08, 0x03BB08, emu.cpuType.snes, emu.memType.snesMemory)
emu.addMemoryCallback(on_handler_exec, emu.callbackType.exec,
    0x030000 + handler, 0x030000 + handler,
    emu.cpuType.snes, emu.memType.snesMemory)
emu.addEventCallback(on_input_polled, emu.eventType.inputPolled)
emu.addEventCallback(on_end_frame, emu.eventType.endFrame)
