-- Capture BRR samples at the moment the original driver writes DSP SRCN.
local output_dir = assert(os.getenv("KAMAI_BRR_OUT"))
local stop_frame = tonumber(os.getenv("KAMAI_BRR_STOP")) or 1800
local sequence_id = tonumber(os.getenv("KAMAI_BRR_SEQUENCE"))
local spc = emu.memType.spcRam
local dsp_address = 0
local dir_page = 0
local frame = 0
local event_index = 0
local seen = {}
local csv = assert(io.open(output_dir .. "/samples.csv", "wb"))
csv:write("sequence_id,frame,voice,srcn,dir_page,directory_address,start_address,loop_address,block_count,end_flag,loop_flag,brr_file\n")

local function read16(address)
    local lo = emu.read(address % 0x10000, spc, false)
    local hi = emu.read((address + 1) % 0x10000, spc, false)
    return lo + hi * 0x100
end

local function capture(voice, srcn)
    local directory_address = (dir_page * 0x100 + srcn * 4) % 0x10000
    local start_address = read16(directory_address)
    local loop_address = read16(directory_address + 2)
    local key = string.format("%02X:%02X:%04X:%04X", dir_page, srcn,
        start_address, loop_address)
    if seen[key] then return end
    seen[key] = true
    local chunks = {}
    local pointer = start_address
    local block_count = 0
    local end_flag = 0
    local loop_flag = 0
    while block_count < 2048 do
        local bytes = {}
        for i = 0, 8 do
            bytes[#bytes + 1] = emu.read((pointer + i) % 0x10000, spc, false)
        end
        chunks[#chunks + 1] = string.char(table.unpack(bytes))
        local header = bytes[1]
        block_count = block_count + 1
        pointer = (pointer + 9) % 0x10000
        if header % 2 == 1 then
            end_flag = 1
            loop_flag = math.floor(header / 2) % 2
            break
        end
    end
    local filename = string.format("event_%03d_srcn_%02X_%04X.brr",
        event_index, srcn, start_address)
    event_index = event_index + 1
    local out = assert(io.open(output_dir .. "/" .. filename, "wb"))
    out:write(table.concat(chunks))
    out:close()
    csv:write(string.format("%d,%d,%d,%d,%d,%d,%d,%d,%d,%d,%d,%s\n",
        sequence_id, frame, voice, srcn, dir_page, directory_address,
        start_address, loop_address, block_count, end_flag, loop_flag, filename))
    csv:flush()
end

emu.addMemoryCallback(function(_address, value)
    dsp_address = value % 0x80
end, emu.callbackType.write, 0xF2, 0xF2,
    emu.cpuType.spc, emu.memType.spcMemory)

emu.addMemoryCallback(function(_address, value)
    value = value % 0x100
    if dsp_address == 0x5D then
        dir_page = value
    elseif dsp_address <= 0x74 and dsp_address % 0x10 == 0x04 then
        capture(math.floor(dsp_address / 0x10), value)
    end
end, emu.callbackType.write, 0xF3, 0xF3,
    emu.cpuType.spc, emu.memType.spcMemory)

emu.addEventCallback(function()
    frame = frame + 1
    if frame >= stop_frame then
        csv:close()
        emu.stop(0)
    end
end, emu.eventType.endFrame)
