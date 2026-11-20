#!/usr/bin/env python3
"""Small, deterministic SNES DSP voice renderer.

This is an offline portability aid, not a replacement for the SPC700 sequence
driver. It implements the DSP stages absent from a plain BRR decode: 14-bit
pitch stepping, the hardware Gaussian table, signed volume, and echo FIR.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable


SAMPLE_RATE = 32000

# Exact 512-entry S-DSP Gaussian table (also used by MesenCE DspInterpolation).
GAUSS = (
+    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
    1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 2, 2, 2, 2, 2,
    2, 2, 3, 3, 3, 3, 3, 4, 4, 4, 4, 4, 5, 5, 5, 5,
    6, 6, 6, 6, 7, 7, 7, 8, 8, 8, 9, 9, 9, 10, 10, 10,
    11, 11, 11, 12, 12, 13, 13, 14, 14, 15, 15, 15, 16, 16, 17, 17,
    18, 19, 19, 20, 20, 21, 21, 22, 23, 23, 24, 24, 25, 26, 27, 27,
    28, 29, 29, 30, 31, 32, 32, 33, 34, 35, 36, 36, 37, 38, 39, 40,
    41, 42, 43, 44, 45, 46, 47, 48, 49, 50, 51, 52, 53, 54, 55, 56,
    58, 59, 60, 61, 62, 64, 65, 66, 67, 69, 70, 71, 73, 74, 76, 77,
    78, 80, 81, 83, 84, 86, 87, 89, 90, 92, 94, 95, 97, 99, 100, 102,
    104, 106, 107, 109, 111, 113, 115, 117, 118, 120, 122, 124, 126, 128, 130, 132,
    134, 137, 139, 141, 143, 145, 147, 150, 152, 154, 156, 159, 161, 163, 166, 168,
    171, 173, 175, 178, 180, 183, 186, 188, 191, 193, 196, 199, 201, 204, 207, 210,
    212, 215, 218, 221, 224, 227, 230, 233, 236, 239, 242, 245, 248, 251, 254, 257,
    260, 263, 267, 270, 273, 276, 280, 283, 286, 290, 293, 297, 300, 304, 307, 311,
    314, 318, 321, 325, 328, 332, 336, 339, 343, 347, 351, 354, 358, 362, 366, 370,
    374, 378, 381, 385, 389, 393, 397, 401, 405, 410, 414, 418, 422, 426, 430, 434,
    439, 443, 447, 451, 456, 460, 464, 469, 473, 477, 482, 486, 491, 495, 499, 504,
    508, 513, 517, 522, 527, 531, 536, 540, 545, 550, 554, 559, 563, 568, 573, 577,
    582, 587, 592, 596, 601, 606, 611, 615, 620, 625, 630, 635, 640, 644, 649, 654,
    659, 664, 669, 674, 678, 683, 688, 693, 698, 703, 708, 713, 718, 723, 728, 732,
    737, 742, 747, 752, 757, 762, 767, 772, 777, 782, 787, 792, 797, 802, 806, 811,
    816, 821, 826, 831, 836, 841, 846, 851, 855, 860, 865, 870, 875, 880, 884, 889,
    894, 899, 904, 908, 913, 918, 923, 927, 932, 937, 941, 946, 951, 955, 960, 965,
    969, 974, 978, 983, 988, 992, 997, 1001, 1005, 1010, 1014, 1019, 1023, 1027, 1032, 1036,
    1040, 1045, 1049, 1053, 1057, 1061, 1066, 1070, 1074, 1078, 1082, 1086, 1090, 1094, 1098, 1102,
    1106, 1109, 1113, 1117, 1121, 1125, 1128, 1132, 1136, 1139, 1143, 1146, 1150, 1153, 1157, 1160,
    1164, 1167, 1170, 1174, 1177, 1180, 1183, 1186, 1190, 1193, 1196, 1199, 1202, 1205, 1207, 1210,
    1213, 1216, 1219, 1221, 1224, 1227, 1229, 1232, 1234, 1237, 1239, 1241, 1244, 1246, 1248, 1251,
    1253, 1255, 1257, 1259, 1261, 1263, 1265, 1267, 1269, 1270, 1272, 1274, 1275, 1277, 1279, 1280,
    1282, 1283, 1284, 1286, 1287, 1288, 1290, 1291, 1292, 1293, 1294, 1295, 1296, 1297, 1297, 1298,
    1299, 1300, 1300, 1301, 1302, 1302, 1303, 1303, 1303, 1304, 1304, 1304, 1304, 1304, 1305, 1305,
)


def clamp16(value: int) -> int:
    return max(-32768, min(32767, value))


def int16(value: int) -> int:
    value &= 0xFFFF
    return value - 0x10000 if value & 0x8000 else value


def signed8(value: int) -> int:
    value &= 0xFF
    return value - 0x100 if value & 0x80 else value


def gaussian_sample(s0: int, s1: int, s2: int, s3: int, offset: int) -> int:
    """Apply the S-DSP four-tap Gaussian operation for one fractional phase."""
    offset &= 0xFF
    first_three = int16(
        ((GAUSS[255 - offset] * s0) >> 11)
        + ((GAUSS[511 - offset] * s1) >> 11)
        + ((GAUSS[256 + offset] * s2) >> 11)
    )
    return clamp16(first_three + ((GAUSS[offset] * s3) >> 11)) & ~1


class PcmSource:
    """Random-access decoded BRR samples with optional loop semantics."""

    def __init__(self, samples: Iterable[int], loop_start: int | None = None):
        self.samples = tuple(samples)
        if not self.samples:
            raise ValueError("PCM source is empty")
        if loop_start is not None and not 0 <= loop_start < len(self.samples):
            raise ValueError("loop_start must address a decoded PCM sample")
        self.loop_start = loop_start

    def __getitem__(self, index: int) -> int:
        if index < 0:
            return 0
        if index < len(self.samples):
            return self.samples[index]
        if self.loop_start is None:
            return 0
        loop_len = len(self.samples) - self.loop_start
        return self.samples[self.loop_start + (index - self.loop_start) % loop_len]


def render_pitched(
    samples: Iterable[int],
    *,
    pitch: int = 0x1000,
    output_samples: int,
    loop_start: int | None = None,
) -> list[int]:
    """Resample decoded BRR PCM with the S-DSP pitch and Gaussian rules."""
    if not 0 <= pitch <= 0x3FFF:
        raise ValueError("pitch must be a 14-bit DSP PITCH value")
    if output_samples < 0:
        raise ValueError("output_samples must be non-negative")
    source = PcmSource(samples, loop_start)
    phase = 0
    output: list[int] = []
    for _ in range(output_samples):
        index = phase >> 12
        offset = (phase >> 4) & 0xFF
        output.append(gaussian_sample(
            source[index - 1], source[index], source[index + 1], source[index + 2],
            offset,
        ))
        phase += pitch
    return output


@dataclass(frozen=True)
class EchoConfig:
    """S-DSP global echo registers, expressed as raw 8-bit values."""

    evol_left: int = 0
    evol_right: int = 0
    feedback: int = 0
    delay: int = 0
    fir: tuple[int, ...] = (0, 0, 0, 0, 0, 0, 0, 0x7F)

    def __post_init__(self) -> None:
        if len(self.fir) != 8:
            raise ValueError("fir must contain FFC0 through FFC7")


def _calculate_fir(history: list[tuple[int, int]], newest: int, channel: int,
                   coeffs: tuple[int, ...]) -> int:
    # Hardware wraps the sum through FFC6 at signed 16-bit, then clamps FFC7.
    older = 0
    for index in range(7):
        sample = history[(newest + index + 1) & 7][channel]
        older += (sample * signed8(coeffs[index])) >> 6
    older = int16(older)
    recent = (history[newest][channel] * signed8(coeffs[7])) >> 6
    return clamp16(older + int16(recent)) & ~1


def mix_voice(
    mono: Iterable[int],
    *,
    voice_left: int = 0x7F,
    voice_right: int = 0x7F,
    master_left: int = 0x7F,
    master_right: int = 0x7F,
    echo_send: bool = False,
    echo: EchoConfig | None = None,
) -> list[tuple[int, int]]:
    """Apply voice volume/pan, optional FIR echo, and master/echo volume."""
    cfg = echo or EchoConfig()
    vl, vr = signed8(voice_left), signed8(voice_right)
    ml, mr = signed8(master_left), signed8(master_right)
    el, er = signed8(cfg.evol_left), signed8(cfg.evol_right)
    feedback = signed8(cfg.feedback)
    delay_samples = max(1, (cfg.delay & 0x0F) << 9)
    ring = [(0, 0) for _ in range(delay_samples)]
    history = [(0, 0) for _ in range(8)]
    history_pos = 0
    ring_pos = 0
    output: list[tuple[int, int]] = []

    for sample in mono:
        voice_l = clamp16((sample * vl) >> 7)
        voice_r = clamp16((sample * vr) >> 7)
        delayed = ring[ring_pos]
        history_pos = (history_pos + 1) & 7
        history[history_pos] = (int16(delayed[0]) >> 1, int16(delayed[1]) >> 1)
        echo_l = _calculate_fir(history, history_pos, 0, cfg.fir)
        echo_r = _calculate_fir(history, history_pos, 1, cfg.fir)
        out_l = clamp16(((voice_l * ml) >> 7) + ((echo_l * el) >> 7))
        out_r = clamp16(((voice_r * mr) >> 7) + ((echo_r * er) >> 7))
        output.append((out_l, out_r))
        send_l = voice_l if echo_send else 0
        send_r = voice_r if echo_send else 0
        write_l = clamp16(send_l + int16((echo_l * feedback) >> 7)) & ~1
        write_r = clamp16(send_r + int16((echo_r * feedback) >> 7)) & ~1
        ring[ring_pos] = (write_l, write_r)
        ring_pos = (ring_pos + 1) % delay_samples
    return output
