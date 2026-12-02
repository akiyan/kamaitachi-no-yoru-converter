"""The source's check of the culprit's name (culprit.c) on synthetic tables."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'converter/common'))
import profile_source  # noqa: E402

E = 0xFFFF
# The tables of SOURCE below, as profile_source.culprit() returns them.
CHECK = dict(drop=[0x50], suffixes=[[0x60, 0x61], [0x62]], separator=0x39,
             people=[[[0x80, 0x81], [0x10, 0x11], [0x12]], [[0x20, 0x21, 0x22, 0x23, 0x24, 0x25, 0x26]], [[0x30]]],
             results=[[9, 1, 2, 3]])
# (typed name, branch): the cases of SOURCE.
CASES = [((0x10, 0x11, E, E, E, E), 1), ((0x12, E, E, E, E, E), 1), ((0x30, E, E, E, E, E), 3),
         ((0x20, 0x21, 0x22, 0x23, 0x24, 0x25), 2), ((0x10, 0x11, 0x12, E, E, E), 9), ((E,) * 6, 9),
         ((0x10, 0x11, 0x60, 0x61, E, E), 1), ((0x30, 0x62, 0x10, E, E, E), 3), ((0x60, 0x61, E, E, E, E), 9),
         ((0x30, E, 0x24, 0x25, 0x26, 0x60), 3), ((0x10, 0x50, 0x11, E, E, E), 1), ((0x50, 0x50, 0x30, E, E, E), 3)]
# (typed name, the name the check leaves in the slot): the matched group's first name, which can be one
# the grid cannot type, or the name as typed when none matched - with the dropped places and the
# honorific still in it, because the source keeps that copy before it works on the name.
STORED = [((0x10, 0x11, E, E, E, E), [0x80, 0x81, E, E, E, E]),
          ((0x12, E, E, E, E, E), [0x80, 0x81, E, E, E, E]),
          ((0x10, 0x50, 0x11, E, E, E), [0x80, 0x81, E, E, E, E]),
          ((0x10, 0x11, 0x60, 0x61, E, E), [0x80, 0x81, E, E, E, E]),
          ((0x20, 0x21, 0x22, 0x23, 0x24, 0x25), [0x20, 0x21, 0x22, 0x23, 0x24, 0x25]),
          ((0x30, E, E, E, E, E), [0x30, E, E, E, E, E]),
          ((0x10, 0x11, 0x12, E, E, E), [0x10, 0x11, 0x12, E, E, E]),
          ((0x60, 0x61, 0x50, E, E, E), [0x60, 0x61, 0x50, E, E, E])]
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
static unsigned short stored[CULPRIT_NAME_MAX];
static unsigned short slot(unsigned short a, unsigned short b, unsigned short c,
                           unsigned short d, unsigned short e, unsigned short f)
{
    const unsigned short name[CULPRIT_NAME_MAX] = {a, b, c, d, e, f};
    return culprit_check(&check, name, stored);
}
static void same(const unsigned short *want)
{
    for (int i = 0; i < CULPRIT_NAME_MAX; i++) assert(stored[i] == want[i]);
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
    /* The name the check leaves in the list's name slot ($9726/$976A). */
    {
        const unsigned short first[] = {0x80, 0x81, E, E, E, E};      /* person 0's first name */
        const unsigned short six[] = {0x20, 0x21, 0x22, 0x23, 0x24, 0x25};
        const unsigned short typed[] = {0x10, 0x11, 0x12, E, E, E};
        const unsigned short kept[] = {0x60, 0x61, 0x50, E, E, E};
        assert(slot(0x10, 0x11, E, E, E, E) == 1); same(first);
        assert(slot(0x12, E, E, E, E, E) == 1); same(first);
        assert(slot(0x10, 0x50, 0x11, E, E, E) == 1); same(first);    /* the dropped place is not in it */
        assert(slot(0x10, 0x11, 0x60, 0x61, E, E) == 1); same(first); /* nor the honorific */
        assert(slot(0x20, 0x21, 0x22, 0x23, 0x24, 0x25) == 2); same(six);  /* no end mark in six places */
        assert(slot(0x10, 0x11, 0x12, E, E, E) == 9); same(typed);    /* no match: the name as typed */
        assert(slot(0x60, 0x61, 0x50, E, E, E) == 9); same(kept);     /* as typed, before the work on it */
    }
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

    def test_python_check_takes_the_same_branches(self):
        for typed, branch in CASES:
            self.assertEqual(profile_source.culprit_branch(CHECK, 0, typed), branch, typed)

    def test_python_check_stores_the_same_name(self):
        for typed, stored in STORED:
            self.assertEqual(profile_source.culprit_check(CHECK, 0, typed)[1], stored, typed)


if __name__ == '__main__':
    unittest.main()
