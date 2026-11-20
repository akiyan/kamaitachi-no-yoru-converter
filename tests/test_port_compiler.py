import importlib.util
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
