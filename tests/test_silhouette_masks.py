import sys
import unittest
from pathlib import Path
import numpy as np
sys.path[:0] = [str(Path(__file__).resolve().parents[1] / 'converter/common'), str(Path(__file__).resolve().parents[1] / 'converter/md')]
from build_route_silhouettes import cells, control


class Masks(unittest.TestCase):
    def test_placement_clipping_and_row_roundtrip(self):
        alpha=np.zeros((256,256),dtype=np.uint8)
        alpha[0,0]=255;alpha[17:40,51:98]=255;alpha[223,255]=1;alpha[224:,0]=255
        encoded=cells(alpha)
        decoded=np.zeros((224,256),dtype=bool)
        self.assertEqual([c for c,_ in encoded],sorted(set(c for c,_ in encoded)))
        for cell,rows in encoded:
            for r,row in enumerate(rows):
                for p in range(8):
                    decoded[(cell//32)*8+r,(cell%32)*8+p]=bool((row>>(7-p))&1)
        # Every other pixel of a figure is burned, as one checkerboard over the screen.
        checker=np.indices((224,256)).sum(0)%2==0
        np.testing.assert_array_equal(decoded,(alpha[:224]!=0)&checker)
        self.assertTrue(decoded[0,0] and decoded[223,255])

    def test_control_pages_and_pair_transition_parameter(self):
        self.assertEqual(control(0x102D,[80,7]),(263,True))
        self.assertEqual(control(0x1030,[80,7]),(519,False))
        self.assertEqual(control(0x1033,[7]),(519,True))
        self.assertEqual(control(0x1035,[7]),(263,False))
