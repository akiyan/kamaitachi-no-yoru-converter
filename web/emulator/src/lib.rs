//! One cartridge per WebAssembly instance. The host fills the input slices before
//! boot, then consumes each output before calling step again (memory may grow).
use bincode::{Decode, Encode};
use genesis_core::{GenesisButton as Md, GenesisEmulator, api::GenesisHardware};
use jgenesis_common::{frontend::*, input::Player};
use smsgg_config::SmsGgButton as Gg;
use smsgg_core::{SmsGgEmulator, SmsGgEmulatorConfig, SmsGgHardware};
use std::{cell::RefCell, convert::Infallible, mem};

#[derive(Default)]
struct Screen {
    pixels: Vec<Color>,
    width: u32,
    height: u32,
}

impl Renderer for Screen {
    type Err = Infallible;
    fn render_frame(
        &mut self,
        pixels: &[Color],
        size: FrameSize,
        _: FrameTiming,
        _: RenderFrameOptions,
    ) -> Result<(), Infallible> {
        self.width = size.width;
        self.height = size.height;
        self.pixels.clear();
        // Genesis uses alpha as a 32X priority flag (0/1). ImageData needs
        // opaque RGBA for both background and foreground, even on RGB canvases.
        let frame = &pixels[..(size.width * size.height) as usize];
        self.pixels
            .extend(frame.iter().map(|p| Color::rgb(p.r, p.g, p.b)));
        Ok(())
    }
}

#[derive(Default)]
struct Audio(Vec<f32>);
impl AudioOutput for Audio {
    type Err = Infallible;
    fn push_sample(&mut self, left: f64, right: f64) -> Result<(), Infallible> {
        self.0.extend([left as f32, right as f32]);
        Ok(())
    }
}

#[derive(Default)]
struct Battery {
    bytes: Vec<u8>,
    dirty: bool,
}
impl SaveWriter for Battery {
    type Err = &'static str;
    fn load_bytes(&mut self, ext: &str) -> Result<Vec<u8>, Self::Err> {
        if ext != "sav" || self.bytes.is_empty() {
            return Err("no SRAM");
        }
        Ok(self.bytes.clone())
    }
    fn persist_bytes(&mut self, ext: &str, bytes: &[u8]) -> Result<(), Self::Err> {
        if ext != "sav" {
            return Err("not SRAM");
        }
        self.bytes.clear();
        self.bytes.extend_from_slice(bytes);
        self.dirty = true;
        Ok(())
    }
    fn load_serialized<D: Decode<()>>(&mut self, _: &str) -> Result<D, Self::Err> {
        Err("unsupported")
    }
    fn persist_serialized<E: Encode>(&mut self, _: &str, _: E) -> Result<(), Self::Err> {
        Err("unsupported")
    }
}

enum Core {
    MegaDrive(Box<GenesisEmulator>),
    GameGear(Box<SmsGgEmulator>),
}
#[derive(Default)]
struct Console {
    core: Option<Core>,
    rom: Vec<u8>,
    battery: Battery,
    screen: Screen,
    audio: Audio,
}
thread_local! { static CONSOLE: RefCell<Console> = RefCell::default(); }

#[unsafe(no_mangle)]
pub extern "C" fn prepare(rom_size: usize, save_size: usize) -> *mut u8 {
    CONSOLE.with_borrow_mut(|c| {
        c.rom.resize(rom_size, 0);
        c.battery.bytes.resize(save_size, 0);
        c.rom.as_mut_ptr()
    })
}

#[unsafe(no_mangle)]
pub extern "C" fn boot(gg: bool) {
    CONSOLE.with_borrow_mut(|c| {
        let rom = Some(mem::take(&mut c.rom));
        c.core = Some(if gg {
            let config = SmsGgEmulatorConfig {
                sms_timing_mode: TimingMode::Ntsc,
                sms_model: Default::default(),
                forced_psg_version: None,
                sms_aspect_ratio: Default::default(),
                gg_aspect_ratio: Default::default(),
                remove_sprite_limit: false,
                forced_region: None,
                sms_crop_vertical_border: false,
                sms_crop_left_border: false,
                gg_frame_blending: false,
                gg_use_sms_resolution: false,
                psg_channels_enabled: [true; 4],
                fm_sound_unit_enabled: false,
                z80_divider: smsgg_core::NATIVE_Z80_DIVIDER.try_into().unwrap(),
                allow_opposing_joypad_directions: false,
                cheat_codes: vec![],
            };
            let mut emu =
                SmsGgEmulator::create(rom, None, SmsGgHardware::GameGear, config, &mut c.battery);
            emu.update_audio_output_frequency(48000);
            Core::GameGear(Box::new(emu))
        } else {
            let mut emu = GenesisEmulator::create(
                GenesisHardware::Standalone,
                rom,
                None,
                None,
                genesis_config::GenesisEmulatorConfig::default(),
                &mut c.battery,
            )
            .unwrap();
            emu.update_audio_output_frequency(48000);
            Core::MegaDrive(Box::new(emu))
        });
    });
}

fn frame<E: EmulatorTrait>(
    emu: &mut E,
    screen: &mut Screen,
    audio: &mut Audio,
    battery: &mut Battery,
    bits: u32,
    keys: &[E::Button],
) {
    let mut inputs = E::Inputs::default();
    for (i, &key) in keys.iter().enumerate() {
        inputs.set_field(key, Player::One, bits & (1 << i) != 0);
    }
    let mut poller = ConstantInputPoller(&inputs);
    audio.0.clear();
    battery.dirty = false;
    while emu.tick(screen, audio, &mut poller, battery).unwrap() != TickEffect::FrameRendered {}
}

#[unsafe(no_mangle)]
pub extern "C" fn step(bits: u32) -> usize {
    CONSOLE.with_borrow_mut(|c| {
        match c.core.as_mut().unwrap() {
            Core::MegaDrive(emu) => frame(
                &mut **emu,
                &mut c.screen,
                &mut c.audio,
                &mut c.battery,
                bits,
                &[
                    Md::Up,
                    Md::Down,
                    Md::Left,
                    Md::Right,
                    Md::A,
                    Md::B,
                    Md::Start,
                    Md::C,
                ],
            ),
            Core::GameGear(emu) => frame(
                &mut **emu,
                &mut c.screen,
                &mut c.audio,
                &mut c.battery,
                bits,
                &[
                    Gg::Up,
                    Gg::Down,
                    Gg::Left,
                    Gg::Right,
                    Gg::Button1,
                    Gg::Button2,
                    Gg::Pause,
                ],
            ),
        }
        if c.battery.dirty {
            c.battery.bytes.len()
        } else {
            0
        }
    })
}

#[unsafe(no_mangle)]
pub extern "C" fn sram() -> *mut u8 {
    CONSOLE.with_borrow_mut(|c| c.battery.bytes.as_mut_ptr())
}
#[unsafe(no_mangle)]
pub extern "C" fn width() -> u32 {
    CONSOLE.with_borrow(|c| c.screen.width)
}
#[unsafe(no_mangle)]
pub extern "C" fn height() -> u32 {
    CONSOLE.with_borrow(|c| c.screen.height)
}
#[unsafe(no_mangle)]
pub extern "C" fn pixels() -> *const Color {
    CONSOLE.with_borrow(|c| c.screen.pixels.as_ptr())
}
#[unsafe(no_mangle)]
pub extern "C" fn audio() -> *const f32 {
    CONSOLE.with_borrow(|c| c.audio.0.as_ptr())
}
#[unsafe(no_mangle)]
pub extern "C" fn samples() -> usize {
    CONSOLE.with_borrow(|c| c.audio.0.len() / 2)
}
