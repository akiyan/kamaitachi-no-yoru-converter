//! MSX2 cartridge player with the same raw ABI as the MD/GG bridge: one cartridge
//! per WebAssembly instance. The host fills the ROM and FM-PAC SRAM before boot,
//! then consumes each output before calling step again (memory may grow).
//!
//! The machine is msx-rust's MSX2 with its bundled C-BIOS, plus an FM-PAC whose
//! 64 KiB ROM holds only the "PAC2OPLL" ID the game looks for (as in the
//! converter's openMSX checks). No commercial BIOS or FM-PAC ROM is involved.
use msx_core::{Machine, Mapper, Mix, Model};
use std::{cell::RefCell, mem};

/// The FM-PAC's SRAM that survives power-off (8190 bytes; 5FFEh/5FFFh unlock it).
pub const SRAM: usize = 8190;
/// Output sample rate of the core (mono; duplicated to two channels).
pub const RATE: u32 = 44100;
/// Chip balance of the converter's reference (openMSX 22, C-BIOS MSX2 and its
/// FM-PAC at volume 13000): measured on the title song, the FM-PAC is 19 dB
/// louder against the PSG than in msx-rust's own mix (the PSG matches). The
/// whole mix is raised as far as the loudest song allows: the playlist's 36
/// songs peak at 0.479 in their first 150 s at unity, 0.86 with GAIN. See
/// web/msx-emulator/README.md.
pub const MIX: Mix = Mix {
    psg: GAIN,
    scc: GAIN,
    msx_music: GAIN * FM,
    fm_pac: GAIN * FM,
};
const FM: f32 = 8.9;
const GAIN: f32 = 1.8;

pub fn fm_pac_rom() -> Vec<u8> {
    let mut rom = vec![0; 65536];
    rom[0x18..0x20].copy_from_slice(b"PAC2OPLL");
    rom
}

/// The keys the host's buttons press, in its bit order (up, down, left, right,
/// A, B, start): the cursor keys, SPACE, ESC and RETURN (row, bit). Both the game
/// (BIOS GTSTCK/GTTRIG/SNSMAT) and the playlist (SNSMAT) read the keyboard.
const KEYS: [(usize, u8); 7] = [(8, 5), (8, 6), (8, 4), (8, 7), (8, 0), (7, 2), (7, 7)];

pub fn press(machine: &mut Machine, bits: u32) {
    for (i, &(row, bit)) in KEYS.iter().enumerate() {
        machine.hardware.key(row, bit, bits & (1 << i) != 0);
    }
}

/// An MSX2 with the FM-PAC (and its SRAM, when a full save is given) and the
/// ASCII16-X cartridge, powered on.
pub fn power_on(rom: Vec<u8>, save: &[u8]) -> Result<Machine, String> {
    let mut machine = Machine::default();
    machine.set_model(Model::Msx2);
    machine.set_mix(MIX);
    machine.install_fm_pac(fm_pac_rom())?;
    if save.len() == SRAM {
        machine.restore_fm_pac_sram(save)?;
    }
    machine.load_cartridge_owned(rom, Mapper::Ascii16X)?;
    Ok(machine)
}

#[derive(Default)]
struct Console {
    machine: Option<Machine>,
    rom: Vec<u8>,
    save: Vec<u8>,
    audio: Vec<f32>,
}
thread_local! { static CONSOLE: RefCell<Console> = RefCell::default(); }

#[unsafe(no_mangle)]
pub extern "C" fn prepare(rom_size: usize, save_size: usize) -> *mut u8 {
    CONSOLE.with_borrow_mut(|c| {
        c.rom.resize(rom_size, 0);
        c.save.resize(save_size, 0);
        c.rom.as_mut_ptr()
    })
}

#[unsafe(no_mangle)]
pub extern "C" fn boot(_system: u32) {
    CONSOLE.with_borrow_mut(|c| {
        let machine = power_on(mem::take(&mut c.rom), &c.save).unwrap();
        // Report the battery's own bytes from now on (FFh when none was given).
        c.save.clear();
        c.save.extend_from_slice(machine.fm_pac_sram());
        c.machine = Some(machine);
    });
}

#[unsafe(no_mangle)]
pub extern "C" fn step(bits: u32) -> usize {
    CONSOLE.with_borrow_mut(|c| {
        let machine = c.machine.as_mut().unwrap();
        press(machine, bits);
        machine.frame();
        c.audio.clear();
        c.audio
            .extend(machine.hardware.psg.samples.iter().flat_map(|&s| [s, s]));
        let sram = machine.fm_pac_sram();
        if sram == c.save.as_slice() {
            return 0;
        }
        c.save.copy_from_slice(sram);
        c.save.len()
    })
}

#[unsafe(no_mangle)]
pub extern "C" fn sram() -> *mut u8 {
    CONSOLE.with_borrow_mut(|c| c.save.as_mut_ptr())
}
#[unsafe(no_mangle)]
pub extern "C" fn width() -> u32 {
    CONSOLE.with_borrow(|c| c.machine.as_ref().map_or(0, |m| m.hardware.vdp.width() as u32))
}
#[unsafe(no_mangle)]
pub extern "C" fn height() -> u32 {
    CONSOLE.with_borrow(|c| c.machine.as_ref().map_or(0, |m| m.hardware.vdp.height() as u32))
}
#[unsafe(no_mangle)]
pub extern "C" fn pixels() -> *const u8 {
    CONSOLE.with_borrow(|c| {
        c.machine
            .as_ref()
            .map_or(std::ptr::null(), |m| m.hardware.vdp.pixels.as_ptr())
    })
}
#[unsafe(no_mangle)]
pub extern "C" fn audio() -> *const f32 {
    CONSOLE.with_borrow(|c| c.audio.as_ptr())
}
#[unsafe(no_mangle)]
pub extern "C" fn samples() -> usize {
    CONSOLE.with_borrow(|c| c.audio.len() / 2)
}
#[unsafe(no_mangle)]
pub extern "C" fn rate() -> u32 {
    RATE
}
