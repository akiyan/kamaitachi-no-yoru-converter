import importlib.util
import re
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
import sys
sys.path.insert(0, str(ROOT / "targets/md/engine/scripts"))
spec = importlib.util.spec_from_file_location("compile_port", ROOT / "targets/md/engine/scripts/compile_port.py")
compiler = importlib.util.module_from_spec(spec)
spec.loader.exec_module(compiler)


class PortCompiler(unittest.TestCase):
    def text(self, address, bit_buffer, text):
        return dict(op="text", text=text, glyph_codes=[100] * len(text),
                    source_ready_cursor=dict(bank=5, address=address, bit_buffer=bit_buffer))

    def source(self, events):
        return dict(format="kamaitachi-sfc-scenario-ir", version=0,
                    nodes=[dict(id=compiler.NODES[0], events=events),
                           dict(id=compiler.NODES[1], events=[])])

    def test_inserted_page_does_not_change_existing_identity(self):
        event = self.text(0x9000, 2, "一")
        clear = dict(op="control", token=0x1025)
        original, _ = compiler.extract(self.source([event, clear]))
        inserted, _ = compiler.extract(self.source([self.text(0x8000, 1, "二"), clear, event, clear]))
        self.assertEqual(original[0]["key"], inserted[1]["key"])

    def test_bit_buffer_and_context_are_identity(self):
        cursor = dict(bank=5, address=0x9000, bit_buffer=2)
        self.assertNotEqual(compiler.key(cursor), compiler.key(dict(cursor, bit_buffer=3)))
        self.assertNotEqual(compiler.key(cursor), compiler.key(cursor, context=2))

    def test_duplicate_identity_fails(self):
        event = self.text(0x9000, 2, "一")
        clear = dict(op="control", token=0x1025)
        with self.assertRaisesRegex(ValueError, "duplicate resume"):
            compiler.extract(self.source([event, clear, event, clear]))

    def test_original_glyphs_are_retained(self):
        event = self.text(0x9000, 2, "一")
        pages, _ = compiler.extract(self.source([event]))
        self.assertEqual(pages[0]["source"][0]["glyph_codes"], event["glyph_codes"])

    def test_annotation_changes_do_not_change_display_runs(self):
        first, _ = compiler.extract(self.source([self.text(0x9000, 2, "一")]))
        second, _ = compiler.extract(self.source([self.text(0x9000, 2, "二")]))
        self.assertEqual(first[0]["runs"], second[0]["runs"])


class OptionalTables(unittest.TestCase):
    """Every effect whose tables are optional is guarded in main.c on one of those tables.

    `compile_port` writes an effect's tables only when its op is in the program
    (`if OPS['PORT_X'] in program[::2]`), while it defines `NVL_OP_PORT_X` for every op whatever the
    program holds. So `#ifdef NVL_OP_PORT_X` guards nothing, and code that reads such a table has to
    be guarded on a macro of the table itself. The television's static was guarded on its op alone,
    and the first play, which never turns a television on, stopped the build at
    `'PORT_STATIC_TILES' undeclared` (2026-12-07).
    """
    MAIN = ROOT / 'targets/md/engine/src/main.c'
    SOURCE = ROOT / 'targets/md/engine/scripts/compile_port.py'

    @staticmethod
    def plain(text):
        """The source without its comments, which name macros they do not read, line by line."""
        text = re.sub(r'/\*.*?\*/', lambda m: '\n' * m.group().count('\n'), text, flags=re.S)
        return re.sub(r'//[^\n]*', '', text)

    def families(self):
        """The ops whose tables the header holds only when the op is in the program."""
        return sorted(set(re.findall(r"if OPS\['([A-Z_0-9]+)'\] in program\[::2\]",
                                     self.SOURCE.read_text())))

    def test_optional_tables_are_guarded_on_themselves(self):
        text = self.plain(self.MAIN.read_text())
        own = set(re.findall(r'#\s*define\s+([A-Z0-9_]+)', text))
        for op in self.families():
            names = {name for name in re.findall(rf'\b{op}[A-Z0-9_]*\b', text)
                     if name not in own and name != f'NVL_OP_{op}'}
            if not names:
                continue                      # the effect's code reads no table of its own
            guards, bad = [], []
            for number, line in enumerate(text.splitlines(), 1):
                bare = line.strip()
                if bare.startswith('#if'):
                    guards.append(bare)
                elif bare.startswith('#el') and guards:
                    guards[-1] = bare         # the other side of the guard is not guarded by it
                elif bare.startswith('#endif') and guards:
                    guards.pop()
                elif any(re.search(rf'\b{name}\b', line) for name in names):
                    if not any(re.search(rf'\b{op}[A-Z0-9_]*\b', guard) for guard in guards):
                        bad.append(f'{self.MAIN.name}:{number}: {bare}')
            self.assertEqual([], bad, f'{op} reads its tables outside a guard of its own')


class KanjiGridRows(unittest.TestCase):
    """The name entry's kanji rows as an LZ4W block a tile row (compile_port.packed_rows, profile.c
    gridHalf): the word offsets lead to blocks that unpack to each row."""

    def test_each_row_unpacks_from_its_offset(self):
        import lz4w
        size = compiler.GRID_COLUMNS * 2 * compiler.TILE_BYTES
        rows = [bytes(((k * 7 + i // 32) % 5) * 0x11 for i in range(size)) for k in range(6)]
        data = compiler.packed_rows(b''.join(rows), size)
        self.assertLess(len(data), len(rows) * size // 2)
        for k, row in enumerate(rows):
            at = 2 * int.from_bytes(data[2 * k:2 * k + 2], 'big')
            self.assertEqual(lz4w.unpack(data[at:]), row)
