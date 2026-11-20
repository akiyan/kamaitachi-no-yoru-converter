"""Shared rendering for Kamaitachi scenario output (graph + main route).

Renders the decoded event stream as readable novel text with:
- line breaks at dialogue (「) and at paragraph LINE codes outside quotes,
  blank line at CLEAR (screen/scene break); NO fixed-width wrapping.
- control codes as half-width [NAME arg arg] tokens, showing their arguments
  (sound ids/volumes, pointer targets) so they can be identified later.
- glyph 0x0000 (indent space) rendered as a full-width space.

Effect names are structural names derived from Kamaitachi's own handlers (see
docs/scenario_effects_v000.md).  Arguments are preserved even where the exact
on-screen/audible presentation still needs an emulator trace.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from romlib import load_rom, lorom_to_file

_CM = json.load(open(Path(__file__).resolve().parent.parent /
                     "out/gfx/font/charmap/charmap_by_code.json"))

# $01:BBCB (file 0x00BBCB) = sound-id table, 2 bytes/entry, ids 0x00-0xF7. Entry
# high bit = sync flag: 1 = synchronous (text waits; e.g. id 0xC7 -> 80A9),
# 0 = asynchronous (plays while text prints; e.g. id 0x95 -> 007F). Low 15 bits =
# actual SPC sound number (identity up to 0x47, remapped above). $00:A9F7 tests
# this bit: sync ids are NOT tracked; async ids are registered in $0B9C/$0B9E as
# "still ringing". (Note: $15D7 is the high byte overlapping argument $15D6;
# INC $15D7 selects resource ID +$0100. It is not a sound blocking flag.)
_ROM = load_rom()
_BBCB = lorom_to_file(0x01BBCB)
_LIFETIME_PATH = (Path(__file__).resolve().parent.parent / "docs/scenario/disasm/"
                  "audio_lifetime_manifest_v000.json")
if _LIFETIME_PATH.exists():
    _LIFETIME_DATA = json.loads(_LIFETIME_PATH.read_text(encoding="utf-8"))
    _LIFETIME_LOGICAL = {
        int(row["logical_id"][1:], 16): row
        for row in _LIFETIME_DATA["logical_sound_profiles"]
    }
else:
    _LIFETIME_LOGICAL = {}


def sound_is_sync(sound_id):
    off = _BBCB + (sound_id & 0x7FFF) * 2
    return bool((_ROM[off + 1] >> 7) & 1)


def sound_lifetime_tag(sound_id):
    row = _LIFETIME_LOGICAL.get(sound_id)
    if not row:
        return ""
    if row["classification"] == "natural_end":
        return " LIFE=END@%.3fs" % row["lifetime_seconds"]
    if row["classification"] == "sustained_at_observation_limit":
        return " LIFE=SUSTAINED>=30s"
    return " LIFE=UNKNOWN"


# The only handler proven to be the ordinary tracked play path is 0x1041
# ($AF26 -> CPU sound command $04). 0x1034 is graphics resource release, not
# sound. 0x1046 sends sound command $0D, whose presentation name remains generic.
SOUND_PLAY = {0x1041}
SOUND_IDSYNC = {0x1041}

PUNC = {0x1058: "。", 0x1059: "」", 0x105A: "』", 0x105B: "、", 0x105C: "！",
        0x105D: "？", 0x1060: "「", 0x1061: "『"}
NAME = {0x101B: "透", 0x101C: "真理", 0x101D: "【名3】",
        0x101E: "【名4】", 0x101F: "【名5】"}

# Nothing is hidden: every non-body control code is shown inline (named below, or
# hex [Cxx] when its meaning is unconfirmed). These invisible marker codes have no
# on-screen effect, so they attach to the line they follow rather than forcing a
# break: 0x1002=SPDRESET (text-speed reset $15EF=0), 0x1016=NOP (RTS).
# $1015 is intentionally not quiet: it calls the palette-blue component
# handler without a new argument and therefore reuses current $15D6.
QUIET = {0x1002, 0x1016}

# token -> half-width control name. High-confidence (◎/○, from real disassembly)
# get names; low-confidence codes are intentionally absent -> rendered as hex [Cxx]
# via ctrl_name(). Full spec + per-code confidence: docs/scenario_control_codes.md.
CTRL = {
    # --- text flow / cursor / timing ---
    0x1000: "SYNCWAIT",   # 段落境界の効果同期待ち ($AC39) ◎
    0x1002: "SPDRESET",   # 表示速度リセット $15EF=0 ($AEC6) ◎
    0x100D: "KEYWAIT",    # ボタン入力待ち（要確認）
    0x100E: "LF",         # 改行 CR+LF ($AC02) ◎
    0x1015: "PAL_BLUE_REUSE", # $B405; no argument, reuses current $15D6 ◎
    0x1016: "NOP",        # 完全NOP ($B495=RTS) ◎
    0x1018: "PAGEBRK",    # エンジン合成のページ境界トークン ◎
    0x1019: "CURX",       # カーソルX設定 $15E6 ($AC63) ◎
    0x101A: "CURY",       # カーソルY設定 $15E7 ($AC70) ◎
    0x1020: "DELAY", 0x1021: "DELAY",   # フレーム待ち（byte0=0x17/0x18）○
    # --- branches ---
    0x100F: "JMP",        # 無条件JMP ◎
    0x1010: "CJMP", 0x1011: "CJMP", 0x1012: "CJMP", 0x1013: "CJMP",  # 条件JMP4種 ◎
    # --- graphics / background resource and transition paths ---
    0x1027: "BGTRANS", 0x1029: "BGTRANS_NEXT",
    0x1028: "BGTRANS_PARAM", 0x102A: "BGTRANS_BIT8",
    0x102B: "GFXPAIR_LOAD", 0x102D: "GFXPAIR_LOAD_100", 0x102F: "GFXPAIR_LOAD_200",
    0x102C: "GFXPAIR_FREE", 0x102E: "GFXPAIR_FREE_100", 0x1030: "GFXPAIR_FREE_200",
    0x1031: "GFX_LOAD", 0x1032: "GFX_LOAD_100", 0x1033: "GFX_LOAD_200",
    0x1034: "GFX_FREE", 0x1035: "GFX_FREE_100", 0x1036: "GFX_FREE_200",
    0x1037: "OVERLAY",
    # --- scenario audio paths ---
    0x1040: "SOUND_RANGE_SELECT_CURRENT", 0x1041: "SOUND_PLAY", 0x1042: "SOUND_STOP",
    0x1043: "SOUND_FADEIN", 0x1044: "SOUND_FADEOUT",
    0x1045: "SOUND_PLAY_FORCE_SYNC", 0x1046: "SOUND_MARKER_READ_CLEAR",
    0x1047: "SOUND_CONTROL_APPLY", 0x1048: "SOUND_PLAY_CONTROL",
    0x1049: "SOUND_VOLPAN_TRACK", 0x104A: "SOUND_VOLPAN",
    0x104D: "SNDCMD03", 0x104E: "SNDCMD01", 0x104F: "SNDCMD02",
    # --- other engine/visual state paths ---
    0x1024: "PAGEEXEC", 0x103A: "PRESENT", 0x103B: "ENGINE_SERVICE",
    0x103C: "PAL_BLUE", 0x103D: "PAL_GREEN", 0x103E: "PAL_RED",
    0x103F: "PAL_MORPH",
}

# $103B's value is a real dispatch ID, not an opaque state word.  Keep the ID
# in rendered output while adding a compact structural name.  Full callee and
# side-effect data lives in presentation_commands_v000.json.
ENGINE_SERVICE = {
    0x01: "VISQUEUE", 0x02: "UI_INIT", 0x03: "UI_OPEN_0", 0x04: "UI_OPEN_2",
    0x05: "EXT_DBD5", 0x07: "PRESENT_PENDING", 0x11: "BG2_ON",
    0x12: "BG2_OFF", 0x17: "STATE_READ_04", 0x18: "PROFILE_INIT",
    0x19: "PROFILE_COMMIT_0", 0x1A: "PROFILE_COMMIT_1", 0x1C: "PROFILE_RESULT",
    0x1F: "UI_RESULT_INC", 0x20: "QUERY_0", 0x21: "QUERY_1", 0x22: "QUERY_2",
    0x23: "CHOICE_ROWS", 0x24: "ROUTE_SYNC", 0x25: "SWITCH_LAUNCHER",
    0x26: "ASYNC_CLEANUP", 0x27: "CHOICE_CURSOR", 0x28: "STATE_BIT3_CLEAR",
    0x29: "STATE_BIT3_SET", 0x2A: "EXT_EA48", 0x2B: "EXT_EA67",
    0x2C: "BG2_STATE_SAVE", 0x2D: "BG2_STATE_RESTORE", 0x2E: "PROFILE_TEST",
}
PRESENTATION = {
    0x00: "FINISH_OR_CANCEL", 0x01: "PALETTE_LUMA", 0x02: "PALETTE_MAX_RGB",
    0x03: "PALETTE_COMPLEMENT", 0x08: "OVERLAY_ANIM_0C",
    0x09: "OVERLAY_ANIM_18", 0x0A: "GFX_TRANSFER", 0x0B: "OVERLAY_TRANSFER_0",
    0x0F: "UPLOAD_4E0C_BG1_ON", 0x10: "UPLOAD_4E0C", 0x11: "FLASH_WHITE",
    0x1F: "PALETTE_LUMA_START", 0x20: "PALETTE_MAX_RGB_START",
    0x05: "VERTICAL_SQUEEZE", 0x06: "VERTICAL_STRETCH", 0x07: "SCANLINE_SHUTTER",
    0x0C: "IRIS_CLOSE", 0x12: "GOLD_SILHOUETTE", 0x15: "WHITEOUT_SILHOUETTE",
    0x16: "WHITEOUT_FAST", 0x18: "VERTICAL_SLIT_CLOSE",
    0x1A: "PIXEL_DISSOLVE", 0x1C: "HORIZONTAL_SLIT_CLOSE",
    0x1D: "RED_NOISE_DISSOLVE", 0x1E: "FOUR_BLADE_IRIS",
    0x22: "BRIGHTNESS_FADE_OUT_FAST", 0x23: "WHITEOUT_IMMEDIATE",
    0x24: "OVERLAY_ANIM_OFF",
    0x25: "OVERLAY_ANIM_MODE1", 0x27: "GFX_TRANSFER",
    0x2A: "SCANLINE_TABLE_VARIANT1", 0x2C: "BG2_BLINK_LOOP",
    0x28: "CYAN_PALETTE_FLASH", 0x2E: "VERTICAL_SLIT_STEPPED",
    0x2F: "HORIZONTAL_LINE_COLLAPSE",
    0x31: "WHITE_FLASH_TABLE", 0x32: "NO_EFFECT", 0x33: "EFFECT_ADVANCE_24AA",
    0x35: "BG2_BLINK_21F", 0x37: "OVERLAY_TRANSFER_1",
    0x39: "EFFECT_ADVANCE_5D40", 0x3E: "NO_EFFECT",
    0x3A: "RED_DIAGONAL_WIPE", 0x3C: "WHITE_CYAN_FLASH",
    0x3D: "WHITE_LUMA_FLASH", 0x40: "WHITE_FLASH_RANDOM_LOOP",
    0x41: "PROFILE_START_MENU_3", 0x42: "RESUME_RESTART_MENU",
    0x43: "CHAPTER_RESTART_MENU", 0x44: "DELETE_BOOKMARK_MENU",
    0x45: "BRIGHTNESS_FADE_OUT_SLOW", 0x46: "PROFILE_START_MENU_3_ALT",
    0x47: "MOTION_TABLE_2", 0x48: "MOTION_TABLE_3", 0x49: "MOTION_TABLE_1",
    0x4A: "MOTION_TABLE_0", 0x4B: "SPARKLE_END_GLYPH",
    0x50: "MASK_BUFFER_2C00", 0x51: "MASK_BUFFER_3800",
    0x52: "PROFILE_START_MENU_2",
}


def gly(c):
    if c == 0x0000:
        return "　"
    return _CM.get("0x%04X" % c, "□")


def ctrl_name(token):
    return CTRL.get(token, "C%02X" % (token & 0xFFF))


def ptr_str(p):
    return "$%02X:%04X.%d" % (p.target_lorom >> 16, p.target_lorom & 0xFFFF, p.target_bit)


def fmt_ctrl(token, vals, ptrs):
    """[NAME arg arg] with hex value args and pointer targets."""
    values = vals or []
    if token == 0x103A and values and isinstance(values[0], int):
        parts = ["PRESENT_" + PRESENTATION.get(values[0], "EFFECT")]
    elif token == 0x103B and values and isinstance(values[0], int):
        parts = ["ENGINE_" + ENGINE_SERVICE.get(values[0], "SERVICE")]
    else:
        parts = [ctrl_name(token)]
    for v in values:
        if isinstance(v, tuple):
            continue
        parts.append("%04X" % v)
    for p in (ptrs or []):
        parts.append(ptr_str(p))
    return "[" + " ".join(parts) + "]"


class _Buf:
    def __init__(self):
        self.lines = []
        self.cur = ""
        self.in_quote = False
        self.quote_stack = []
        # Sentence-end line break is deferred until we see what follows. Synchronous
        # Synchronous sounds are queued to the current/next rendered line end because the script
        # can emit them before the line whose completed display they accompany.
        self.pending = False
        self.line_suffix = []

    def nl(self):
        line = self.cur + "".join(self.line_suffix)
        if self.cur.strip():
            self.lines.append(line)
        elif self.line_suffix:
            for i in range(len(self.lines) - 1, -1, -1):
                if self.lines[i] != "":
                    self.lines[i] += "".join(self.line_suffix)
                    break
            else:
                self.lines.append("".join(self.line_suffix))
        self.cur = ""
        self.line_suffix = []
        self.pending = False

    def resolve(self):
        if self.pending:
            self.nl()

    def blank(self):
        self.nl()
        if self.lines and self.lines[-1] != "":
            self.lines.append("")

    def text(self, s):
        self.cur += s

    def suffix(self, s):
        self.line_suffix.append(s)

    def has_visible_text(self):
        return bool(re.sub(r"\[[^\]]+\]", "", self.cur).strip())

    def text_continues_after_close_quote(self, s):
        return self.pending and self.cur.endswith(("」", "』")) and s.startswith("…")

    def result(self):
        self.nl()
        return "\n".join(self.lines).strip("\n")


def render_stream(items, choice_fn=None):
    """items: iterable of normalized tuples:
       ("text", [codes]) | ("ctrl", token, vals, ptrs)
       | ("choice", token, ptrs) | ("jmp", ptr)
    choice_fn(token, ptrs) -> list[str] for option lines (optional)."""
    b = _Buf()
    for it in items:
        kind = it[0]
        if kind == "text":
            s = "".join("　" if c == 0x0000 else _CM.get("0x%04X" % c, "□") for c in it[1])
            if b.text_continues_after_close_quote(s):
                b.pending = False
            else:
                b.resolve()
            b.text(s)
        elif kind == "ctrl":
            token, vals, ptrs = it[1], it[2], it[3]
            if token == 0x1060:              # 「 starts a dialogue line only at line head
                if b.pending or not b.cur:
                    b.resolve()
                b.text("「")
                b.in_quote = True
            elif token == 0x1059:            # 」 close dialogue
                b.text("」")
                b.in_quote = False
                b.pending = True
            elif token == 0x105A:            # 』 close
                b.text("』")
                if b.quote_stack:
                    b.quote_stack.pop()
                if not b.quote_stack:
                    b.in_quote = False
                    b.pending = True
            elif token == 0x1058:            # 。 sentence end (break only outside a quote)
                b.text("。")
                if not b.in_quote:
                    b.pending = True
            elif token == 0x1061:            # 『 starts quote line only at line head
                if b.pending or not b.cur:
                    b.resolve()
                b.text("『")
                b.in_quote = True
                b.quote_stack.append("『")
            elif token in PUNC:              # 、！？ : no break
                b.text(PUNC[token])
            elif token in NAME:
                b.resolve()
                b.text(NAME[token])
            elif token == 0x1000:            # paragraph-boundary effect sync/wait ($AC39):
                if not b.in_quote:           # reliably marks paragraph starts -> break
                    b.pending = True
            elif token == 0x100E:            # CR+LF: real forced newline ($AC02, cursor X->margin, Y+1)
                b.pending = True
            elif token == 0x1025:            # CLEAR: page clear + autosave (scene break)
                b.suffix("[CLEAR]")          # tag the page end, then blank-line separate
                b.blank()
            elif token in QUIET:             # invisible markers: attach to the line they
                lbl = fmt_ctrl(token, vals, ptrs)   # follow (a post-sentence marker like
                if b.pending:                # a quiet marker belongs to the finished sentence
                    b.suffix(lbl)
                else:
                    b.text(lbl)
            elif token in SOUND_PLAY:
                sid = next((v for v in (vals or []) if isinstance(v, int)), None)
                sync = token in SOUND_IDSYNC and sid is not None and sound_is_sync(sid)
                lbl = "[%s%s]" % ("SOUND_PLAY_SYNC" if sync else "SOUND_PLAY",
                                  "" if sid is None else
                                  " %04X%s" % (sid, sound_lifetime_tag(sid)))
                if sync:
                    if b.pending:
                        b.resolve()
                        b.suffix(lbl)
                    elif b.has_visible_text():
                        b.suffix(lbl)        # visible text already exists -> line-end effect
                    else:
                        # Only control codes precede it on this line, so keep
                        # the script position. These are audible at the head of
                        # the following text even when the sound table bit is set.
                        b.text(lbl.replace("SOUND_PLAY_SYNC", "SOUND_PLAY"))
                else:
                    b.resolve()              # async: belongs with the following content
                    b.text(lbl)
            else:
                b.resolve()
                b.text(fmt_ctrl(token, vals, ptrs))
        elif kind == "choice":
            token, ptrs = it[1], it[2]
            b.resolve()
            b.blank()
            b.lines.append("[CHOICE %04X %d択]" % (token, len(ptrs)))
            if choice_fn:
                for ln in choice_fn(token, ptrs):
                    b.lines.append("  " + ln)
            else:
                for i, p in enumerate(ptrs):
                    b.lines.append("  選択%d → %s" % (i, ptr_str(p)))
            b.lines.append("")
        elif kind == "jmp":
            b.resolve()
            b.text(fmt_ctrl(0x100F, None, [it[1]]))
    return b.result()


def events_to_items(events):
    """Convert sp.parse Event objects to normalized render items."""
    out = []
    for e in events:
        if e.kind == "text":
            out.append(("text", e.text_codes))
        elif 0x1050 <= e.token <= 0x1057:
            out.append(("choice", e.token, e.pointers))
        else:
            out.append(("ctrl", e.token, e.values, e.pointers))
    return out
