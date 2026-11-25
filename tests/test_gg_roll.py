from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'converter/common'), str(ROOT / 'converter/gg')]
import gg_roll  # noqa: E402

# A roll: a first picture after 100 frames, 400 frames of it, then a figure and the second picture.
TOKENS = [('credits',), ('sync', 10), ('bg_out', 127, True, '$0A:0001'), ('bg', 1, 100, True, '$0A:0002'),
          ('sync', 40), ('bg_out', 100, True, '$0A:0003'), ('figure', 5, True), ('bg', 2, 100, True, '$0A:0004'),
          ('sync', 20), ('figure', 5, False), ('sync', 20)]
SCENE = [dict(maximum=10), dict(steps=[(0, 0)], maximum=20, load=13), dict(maximum=19), dict(steps=[]),
         dict(steps=[(1, 0)], maximum=18, load=28), dict(steps=[(2, 0)])]


class TimelineTest(unittest.TestCase):
    def test_fades_loads_and_waits(self):
        self.assertEqual(gg_roll.fade_frames(True, 100, 20), 20 * 1024 // 201 + 1)
        self.assertEqual(gg_roll.fade_frames(False, 100, 19), -(-19 * 1024 // 201))
        syncs, blocks = gg_roll.timeline(TOKENS, 0, SCENE)
        first = 13 + gg_roll.fade_frames(True, 100, 20)
        second = 4 + gg_roll.fade_frames(False, 100, 19) + 28 + gg_roll.fade_frames(True, 100, 18)
        self.assertEqual(blocks, [dict(issued=100, length=first, done=100 + first),
                                  dict(issued=100 + first + 400, length=second, done=100 + first + 400 + second)])
        self.assertEqual(syncs, [(1, 100), (4, 100 + first + 400), (8, blocks[1]['done'] + 200),
                                 (10, blocks[1]['done'] + 400)])

    def test_measured_delays_hold_a_fade_back(self):
        # The second fade-out measured 2,000 frames after the last input: 2,000 - 1 - 499 from the roll's start.
        _, blocks = gg_roll.timeline(TOKENS, 0, SCENE, {5: 2000})
        late = 2000 - 1 - gg_roll.ROLL_FROM_INPUT
        self.assertEqual(blocks[1]['done'], late + blocks[1]['length'] - 4)
        self.assertEqual(gg_roll.timeline(TOKENS, 0, SCENE, {5: 2000}, measured=False)[1][1]['done'],
                         gg_roll.timeline(TOKENS, 0, SCENE)[1][1]['done'])


class ScheduleTest(unittest.TestCase):
    def test_changes_stay_unless_they_take_in_a_page(self):
        blocks = [dict(issued=100, done=300, length=200), dict(issued=900, done=1200, length=300)]
        self.assertEqual(gg_roll.schedule(blocks, [600, 1600]), [100, 900])

    def test_a_change_moves_the_least_to_clear_a_page(self):
        # A page at 1,150 inside the change 900-1,200: done 30 frames before it (-80), not after it (+280).
        blocks = [dict(issued=900, done=1200, length=300)]
        self.assertEqual(gg_roll.schedule(blocks, [1150]), [1150 - gg_roll.LEAD - 300])
        # A page at 940: starting 30 frames after it (+70) is nearer than ending before it (-290).
        self.assertEqual(gg_roll.schedule(blocks, [940]), [940 + gg_roll.HOLD])
        # Ending before the page at 880 (-350) is farther than starting after the one at 1,150 (+280); between
        # them there is no room.
        blocks = [dict(issued=0, done=500, length=500), dict(issued=900, done=1200, length=300)]
        self.assertEqual(gg_roll.schedule(blocks, [880, 1150]), [0, 1150 + gg_roll.HOLD])

    def test_waits_follow_the_changes(self):
        pages = [700]                                           # inside the second change (615-836): it moves
        _, natural = gg_roll.timeline(TOKENS, 0, SCENE)
        new = gg_roll.schedule(natural, pages)
        waits = gg_roll.waits(TOKENS, 0, SCENE, pages)
        self.assertEqual(waits[1], new[0])
        self.assertEqual(waits[4], new[1])
        moved = new[1] - natural[1]['issued']
        self.assertEqual(waits[8], natural[1]['done'] + 200 + moved)
        self.assertEqual(waits[10], natural[1]['done'] + 400 + moved)


if __name__ == '__main__':
    unittest.main()
