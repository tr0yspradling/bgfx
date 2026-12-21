"""Synthetic display-code controls for the 1° ENV-04 motion check."""
import csv
import json
from pathlib import Path
import tempfile
import unittest

import numpy as np

from turn_analysis import analyze


class TurnAnalysis(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dest = Path(temp.name)
        self.path = self.dest / 'turn.bgra'
        self.wrap = self.path.with_suffix('.wrap')
        self.frames = np.full((360, 128, 192, 4), 255, np.uint8)
        y, x = np.mgrid[:128, :192]
        for angle, frame in enumerate(self.frames):
            # Smooth but variable-speed shading plus a narrow bright moving reflection.
            phase = np.radians(angle) + .104*x + .22*y
            light = 96 + 20*np.sin(phase) + 135*np.exp(700*(np.cos(phase)-1))
            frame[:, :, :3] = light[:, :, None]

    def run_clip(self):
        self.frames.tofile(self.path)
        return analyze(self.path, self.dest, 'studio', 192, 128)

    def test_quarter_degree_turn(self):
        # Evaluate each substep before conversion to 8 bits. Interpolating
        # previously rounded frames leaves some small regions frozen.
        y,x=np.mgrid[:128,:192]
        frame=self.frames[0].copy()
        with self.path.open('wb') as stream:
            for i in range(1440):
                phase=np.radians(i*.25)+.104*x+.22*y
                frame[:,:,:3]=(96+60*np.sin(phase))[:,:,None]
                frame.tofile(stream)
        info=analyze(self.path,self.dest,'outdoor',192,128,count=1440)
        self.assertEqual(info['frames'],1440)
        self.assertEqual(info['delta_deg'],.25)
        with (self.dest/'outdoor-motion.csv').open() as src:
            first=next(csv.DictReader(src))
        self.assertEqual(float(first['from_deg']),359.75)
        self.assertEqual(float(first['to_deg']),0.)

    def test_turn(self):
        self.frames[0].tofile(self.wrap)
        report = self.run_clip()
        self.assertTrue(report['wrap_checked'])
        self.assertEqual(len(report['regions']), 6)
        self.assertEqual(report['failures'], [])
        self.assertEqual(json.loads((self.dest/'studio-motion.json').read_text()), report)
        with (self.dest/'studio-motion.csv').open() as stream:
            self.assertEqual(len(list(csv.DictReader(stream))), 360*6)

    def test_frozen_frame_despite_label(self):
        self.frames[200] = self.frames[199]
        self.frames[200, :8] = 255
        with self.assertRaisesRegex(ValueError, 'frozen'):
            self.run_clip()

    def test_frozen_matte(self):
        self.frames[:, 86:110, 37:60] = self.frames[0, 86:110, 37:60]
        with self.assertRaisesRegex(ValueError, 'matte'):
            self.run_clip()

    def test_uniform_exposure_pulse(self):
        for angle, frame in enumerate(self.frames):
            frame[..., :3] = 128 + 90*np.sin(np.radians(angle + np.array([0, 90, 180])))
        with self.assertRaisesRegex(ValueError, 'uniform'):
            self.run_clip()

    def test_loop_jump(self):
        # Each interior step is regular, but only 180 degrees were traversed.
        for i, frame in enumerate(self.frames):
            phase = np.radians(i/2) + .104*np.arange(192)
            frame[..., :3] = (96 + 50*np.sin(phase))[None, :, None]
        with self.assertRaisesRegex(ValueError, '359->0'):
            self.run_clip()

    def test_local_flash(self):
        self.frames[110, 39:45, 94:100, :3] = 255
        with self.assertRaisesRegex(ValueError, 'metal.*109->110'):
            self.run_clip()
        self.assertTrue((self.dest/'studio-motion.csv').exists())

    def test_review_flag(self):
        # Smooth base field, then add a moderate flash confined to one tile.
        y, x = np.mgrid[:128, :192]
        for angle, frame in enumerate(self.frames):
            frame[..., :3] = (96 + 20*np.sin(np.radians(angle) + .104*x + .22*y))[..., None]
        self.frames[110, 42:47, 96:101, :3] += 7
        report = self.run_clip()
        self.assertIn(110, report['regions']['metal']['flagged_to_deg'])
        self.assertFalse(report['wrap_checked'])

    def test_closure(self):
        for data in (self.frames[1], self.frames[0, :-1], self.frames[:2]):
            data.tofile(self.wrap)
            with self.assertRaisesRegex(ValueError, 'wrap'):
                self.run_clip()

    def test_invalid_layout(self):
        self.frames[33, 0, 0, 3] = 0
        with self.assertRaisesRegex(ValueError, 'alpha'):
            self.run_clip()
        self.frames = self.frames[:-1]
        with self.assertRaisesRegex(ValueError, 'size'):
            self.run_clip()


if __name__ == '__main__':
    unittest.main()
