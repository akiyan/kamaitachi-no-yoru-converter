-- Minimal MesenCE test-runner probe for the Kamaitachi presentation lab.
-- Captures one frame without any keyboard/controller interaction.
local frames = 0
emu.log("presentation smoke script loaded")

local function on_end_frame()
    frames = frames + 1
    if frames == 2 then
        local path = os.getenv("KAMAI_PRESENTATION_SMOKE_PNG") or "/tmp/kamai_presentation_smoke.png"
        local png = emu.takeScreenshot()
        local file = assert(io.open(path, "wb"))
        file:write(png)
        file:close()
        emu.log("captured " .. #png .. " PNG bytes at frame " .. frames)
        emu.stop(0)
    end
end

emu.addEventCallback(on_end_frame, emu.eventType.endFrame)
