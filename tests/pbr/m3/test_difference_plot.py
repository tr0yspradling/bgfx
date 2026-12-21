"""Offline checks of the five displayed columns, with synthetic measurements."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from xml.etree import ElementTree as ET

import numpy as np

from difference_plot import write_report
from integral_cases import patches


def sample(name):
    reference = np.zeros((9, 9, 3))
    reference[2, 7] = [1, .001, 0]
    observed = reference.copy()
    observed[2, 7] += [-.125, 0, .125]
    return dict(patch=name, reference=reference, observed=observed,
                approximate=np.ones_like(reference), worst=.05, prior=.1001)


class Report(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'report.svg'

    def test_pixel_positions_and_linear_differences(self):
        write_report(self.path, 'studio', [sample('key-paint')])
        root = ET.parse(self.path)
        cells = root.findall('.//{*}g[@shape-rendering="crispEdges"]')
        self.assertEqual(len(cells), 5)
        for cell, color in zip(cells, ['#bc0300', '#b6035e', '#5e005e', '#bc00bc', '#bcbcbc']):
            pixels = {(int(p.get('x')), int(p.get('y'))): p.get('fill') for p in cell}
            self.assertEqual(set(pixels), {(x, y) for y in range(9) for x in range(9)})
            self.assertEqual(pixels[7, 2], color)
            self.assertEqual(pixels[2, 7], '#bcbcbc' if cell is cells[-1] else '#000000')

    def test_both_skies(self):
        for sky, limit in [('studio', .05), ('outdoor', .10)]:
            rows = [sample(p.name) for p in patches(sky)]
            rows[-1].update(worst=limit + .001, prior=limit)
            write_report(self.path, sky, rows)
            root = ET.parse(self.path).getroot()
            labels = [p.text for p in root.findall('.//{*}text')]
            self.assertEqual(len(rows), 23)
            for row in rows:
                self.assertEqual(labels.count(row['patch']), 1)
            self.assertEqual(labels.count('PASS'), 23)
            self.assertEqual(labels.count('FAIL'), 23)
            self.assertIn('10.01%', labels)
            self.assertIn(f'{limit + .001:.2%}', labels)
            self.assertNotIn('href=', self.path.read_text())

    def test_rounded_failure_still_reads_above_limit(self):
        panel = dict(sample('corner-paint'), worst=.050001)
        write_report(self.path, 'studio', [panel])
        labels = [p.text for p in ET.parse(self.path).findall('.//{*}text')]
        self.assertIn('>5.00%', labels)
        self.assertEqual(labels.count('FAIL'), 2)

    def test_invalid_data_never_published(self):
        panel = sample('edge-alloy')
        for change in [dict(prior=-1), dict(worst=np.nan), dict(reference=np.ones((8, 9, 3))),
                       dict(approximate=np.full((9, 9, 3), np.inf)), dict(observed=-panel['observed'])]:
            with self.assertRaises(ValueError):
                write_report(self.path, 'studio', [panel, {**panel, **change, 'patch': 'edge-chrome'}])
            self.assertFalse(self.path.exists())


if __name__ == '__main__':
    unittest.main()
