"""ENV-03 contact sheets. Map each angular sample to a solid vector square."""
from pathlib import Path
from xml.etree import ElementTree as ET

import numpy as np

from integral_cases import WIDTH, limits


MATERIAL = {
    'chrome': 'Chrome', 'polish': 'Polished metal', 'paint': 'Paint',
    'ceramic': 'Rough ceramic', 'matte': 'Matte gray', 'alloy': 'Alloy',
    'rough': 'Rough metal',
}
INK, MUTED, ACCENT = '#edf1f6', '#abb9c9', '#80dfcd'
COLUMNS = ('Full integral', 'Native Metal', 'Absolute error', 'Error × 8', 'Initial split')
CENTERS = (312, 477, 642, 807, 972)
ROW = 154
BLOCK = 6


def _cell(root, center, y, linear):
    mapped = linear / (1 + linear)
    srgb = np.where(mapped <= .0031308, 12.92 * mapped, 1.055 * mapped**(1 / 2.4) - .055)
    rgb = np.rint(255 * srgb).astype(np.uint8)
    cell = ET.SubElement(root, 'g', transform=f'translate({center - 63} {y + 14}) scale(14)',
                         **{'shape-rendering': 'crispEdges'})
    for (j, i) in np.ndindex(WIDTH, WIDTH):
        ET.SubElement(cell, 'rect', x=str(i), y=str(j), width='1', height='1',
                      fill='#' + rgb[j, i].tobytes().hex())


def write_report(path: Path, sky: str, panels: list[dict]):
    """Write a self-contained SVG in input order. Scores are linear error ratios."""
    if sky not in limits or not panels:
        raise ValueError('expected a known sky and at least one patch')
    limit = limits[sky]
    height = 220 + ROW * len(panels) + 48 * ((len(panels) + BLOCK - 1) // BLOCK)
    root = ET.Element('svg', xmlns='http://www.w3.org/2000/svg', width='1360', height=str(height),
                      viewBox=f'0 0 1360 {height}', **{'font-family': 'Helvetica Neue, Arial, sans-serif'})

    def text(x, y, label, size=16, color=INK, weight=400, anchor='start'):
        ET.SubElement(root, 'text', x=str(x), y=str(y), fill=color,
                      **{'font-size': str(size), 'font-weight': str(weight), 'text-anchor': anchor}).text = label

    def band(y, h, color):
        ET.SubElement(root, 'rect', x='0', y=str(y), width='1360', height=str(h), fill=color)

    title = f'{sky.title()} sky  /  Environment lighting'
    ET.SubElement(root, 'title').text = title
    band(0, height, '#111720')
    text(35, 36, 'ENV–03     /     ANGULAR PATCHES', 14, ACCENT, 700)
    text(35, 82, title, 36, INK, 600)
    text(1325, 80, f'Limit ≤ {limit:.0%}', 26, ACCENT, 600, 'end')
    text(35, 119, 'Each 9 × 9 patch shows total environment light. Error is the absolute difference between Metal and the full CPU integral in linear RGB.', 17)
    text(35, 148, 'At 0 EV, each channel maps to x / (1 + x) followed by one sRGB encoding. The amplified view multiplies linear error by 8 first.', 17, MUTED)
    text(35, 177, 'Scores show the highest normalized RMS error across regions and channels, measured before display mapping against the full integral.', 17, MUTED)

    y = 200
    for index, panel in enumerate(panels):
        if index % BLOCK == 0:
            band(y, 48, '#233040')
            text(35, y + 30, 'Material and patch', 16, INK, 600)
            for x, heading in zip((*CENTERS, 1125, 1265), (*COLUMNS, 'Metal error', 'Split error')):
                text(x, y + 30, heading, 16, INK, 600, 'middle')
            y += 48
        if index % 2:
            band(y, ROW, '#181f2a')
        name = panel['patch']
        text(35, y + 43, f'{index + 1:02d}  /  {len(panels):02d}', 14, ACCENT, 600)
        text(35, y + 82, MATERIAL[name.rsplit('-', 1)[-1]], 22, INK, 600)
        text(35, y + 110, name, 16, MUTED)
        ref, gpu, split = (np.asarray(panel[key], dtype=float)
                           for key in ('reference', 'observed', 'approximate'))
        for rgb in (ref, gpu, split):
            if rgb.shape != (WIDTH, WIDTH, 3) or not np.isfinite(rgb).all() or rgb.min() < 0:
                raise ValueError(f'invalid linear RGB in {name}')
        error = np.abs(gpu - ref)
        for x, rgb in zip(CENTERS, (ref, gpu, error, 8 * error, split)):
            _cell(root, x, y, rgb)
        for x, score in ((1125, panel['worst']), (1265, panel['prior'])):
            if not np.isfinite(score) or score < 0:
                raise ValueError(f'invalid error in {name}')
            passed = score <= limit
            label = f'{score:.2%}'
            if not passed and label == f'{limit:.2%}':
                label = '>' + label
            text(x, y + 74, label, 21, INK, 600, 'middle')
            text(x, y + 102, 'PASS' if passed else 'FAIL', 14,
                 ACCENT if passed else '#ffac89', 700, 'middle')
        y += ROW

    ET.ElementTree(root).write(path, encoding='utf-8', xml_declaration=True)
