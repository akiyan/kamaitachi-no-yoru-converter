from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class SaveStore(unittest.TestCase):
    def test_interrupted_writes_and_compatibility(self):
        with tempfile.TemporaryDirectory() as temporary:
            binary = Path(temporary) / "save-store-test"
            subprocess.run(["cc", "-std=c99", "-O2", "-Wall", "-Wextra", "-Werror",
                            "-fsanitize=undefined,address", "-I", str(ROOT / "targets/md/engine/src"),
                            str(ROOT / "targets/md/engine/src/save_store.c"),
                            str(ROOT / "tests/save_store_test.c"), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)
