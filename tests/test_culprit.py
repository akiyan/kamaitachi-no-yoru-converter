"""The source's check of the culprit's name (culprit.c) on synthetic tables."""
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = r'''
#include <assert.h>
#include "culprit.h"
#define E 0xFFFF
static const unsigned short drop[] = {0x50, E};
static const unsigned short suffixes[] = {0x60, 0x61, E, 0x62, E, E};
/* person 0: a name the grid cannot type, then two; person 1: seven places; person 2. */
static const unsigned short names[] = {0x80, 0x81, E, 0x10, 0x11, E, 0x12, E, 0x39,
                                       0x20, 0x21, 0x22, 0x23, 0x24, 0x25, 0x26, E, 0x39, 0x30, E, E};
static const unsigned char results[] = {9, 1, 2, 3};
static const CulpritCheck check = {drop, suffixes, names, 0x39, results};
static unsigned short branch(unsigned short a, unsigned short b, unsigned short c,
                             unsigned short d, unsigned short e, unsigned short f)
{
    const unsigned short name[CULPRIT_NAME_MAX] = {a, b, c, d, e, f};
    return culprit_branch(&check, name);
}
int main(void)
{
    assert(branch(0x10, 0x11, E, E, E, E) == 1);
    assert(branch(0x12, E, E, E, E, E) == 1);
    assert(branch(0x30, E, E, E, E, E) == 3);
    assert(branch(0x20, 0x21, 0x22, 0x23, 0x24, 0x25) == 2);     /* six places match a longer name */
    assert(branch(0x10, 0x11, 0x12, E, E, E) == 9);              /* the end mark has to match */
    assert(branch(E, E, E, E, E, E) == 9);
    assert(branch(0x10, 0x11, 0x60, 0x61, E, E) == 1);           /* an honorific ends the name */
    assert(branch(0x30, 0x62, 0x10, E, E, E) == 3);              /* with whatever follows it */
    assert(branch(0x60, 0x61, E, E, E, E) == 9);                 /* not in the first place */
    assert(branch(0x30, E, 0x24, 0x25, 0x26, 0x60) == 3);        /* one past the sixth place does not count */
    assert(branch(0x10, 0x50, 0x11, E, E, E) == 1);              /* the placeholder is dropped */
    assert(branch(0x50, 0x50, 0x30, E, E, E) == 3);
    return 0;
}
'''


class CulpritCheck(unittest.TestCase):
    def test_branch_follows_the_source_steps(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / 'test.c').write_text(SOURCE)
            src = ROOT / 'targets/md/engine/src'
            subprocess.run(['cc', '-std=c99', '-Wall', '-Werror', '-I', str(src), str(tmp / 'test.c'),
                            str(src / 'culprit.c'), '-o', str(tmp / 'test')], check=True)
            subprocess.run([str(tmp / 'test')], check=True)


if __name__ == '__main__':
    unittest.main()
