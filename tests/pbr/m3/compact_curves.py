"""M3-T05 compact-source response reconstructed on the sphere."""
import math
from pathlib import Path

import numpy as np


def _weights():
    # The cap through x has area 2π(1−cos θ) = 4πx⁴. Under normalized
    # measure 4x³ dx, linear ramps and their squares have degree ≤5.
    # Three-point Gauss integration on each segment is therefore exact.
    u = .5 + np.array([-1., 0., 1.])*math.sqrt(3/5)/2
    x = (np.arange(511)[:, None]+u)/511
    return u, 4*x**3*np.array([5., 8., 5.])/(18*511)


def _width(signal):
    peak = float(signal.max())
    half = peak/2
    if peak <= 0 or signal[0] <= half:
        raise ValueError('missing central peak')
    inside = np.flatnonzero(signal >= half)
    i = inside[-1]
    if len(inside) != i+1:
        raise ValueError('disconnected half-maximum region')
    if i == 511 or (i and signal[i-1] == signal[i] == half):
        raise ValueError('unbounded or ambiguous half-maximum width')
    fraction = (signal[i]-half)/(signal[i]-signal[i+1])
    x = (i+fraction)/511
    return peak, 4*math.degrees(math.asin(x*x))


def curves(table, rgb, path: Path):
    """Measure the red lobe alone at 49 evenly spaced perceptual roughnesses."""
    table = np.asarray(table, dtype=np.float64)
    rgb = np.asarray(rgb, dtype=np.float64)
    if (table.shape != (128, 512) or not np.isfinite(table).all()
            or table.min() < 0 or table.max() > 1):
        raise ValueError('expected a 128 by 512 unit response in [0, 1]')
    if rgb.shape != (3,) or not np.isfinite(rgb).all() or rgb.min() < 0 or rgb[0] == 0:
        raise ValueError('expected nonnegative RGB and positive red amplitude')
    u, weight = _weights()
    rows = []
    for i in range(49):
        r = .06+.94*i/48
        y = 127*math.log(r/.06)/math.log(1/.06)
        j = min(126, math.floor(y))
        f = y-j
        signal = rgb[0]*((1-f)*table[j]+f*table[j+1])
        try:
            peak, width = _width(signal)
        except ValueError as exc:
            raise ValueError(f'level {i/8:g} {exc}') from exc
        values = (1-u)*signal[:-1, None]+u*signal[1:, None]
        mean = float(np.sum(weight*values))
        variance = float(np.sum(weight*(values-mean)**2))
        rows.append(dict(level=i/8, roughness=r, energy=4*math.pi*mean,
                         variance=variance, width_deg=width, peak=peak))
    _plot(rows, path)
    return rows


def _plot(rows, path):
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 980 900" width="980" height="900">',
           '<title>Compact source response across perceptual roughness</title>',
           '<rect width="980" height="900" fill="#fbfaf6"/>',
           '<g font-family="Helvetica,Arial,sans-serif" fill="#182b36">']

    def text(x, y, value, size=14, anchor='start', bold=400):
        svg.append(f'<text x="{x}" y="{y}" font-size="{size}" text-anchor="{anchor}" '
                   f'font-weight="{bold}">{value}</text>')

    text(40, 49, 'Compact source across perceptual roughness', 30, bold=700)
    text(40, 79, 'Red radiance from the lobe alone   /   49 bilinear reconstructions   /   Dots at integer equivalent LOD', 16)
    panels = [('energy', 'Integrated radiance', 'radiance × sr', '#036758', False),
              ('width_deg', 'Half-maximum width', 'degrees', '#b04a1c', False),
              ('variance', 'Sphere variance', 'radiance² · log scale', '#345a9e', True),
              ('peak', 'Peak', 'radiance · log scale', '#7b488f', True)]
    x = np.linspace(320, 922, len(rows))
    for index, (key, title, unit, color, logarithmic) in enumerate(panels):
        top = 123+163*index
        text(40, top+38, title, 18, bold=600)
        text(40, top+62, unit)
        values = np.array([row[key] for row in rows])
        text(40, top+96, f'{values[0]:.4g} → {values[-1]:.4g}', 16)
        v = np.log10(values) if logarithmic else values
        low, high = v.min(), v.max()
        pad = max(.05*(high-low), .01*max(abs(low), abs(high)), 1e-8 if logarithmic else 0.)
        low, high = low-pad, high+pad
        if not logarithmic:
            low = max(0., low)
        for tick in range(3):
            yy = top+61*tick
            value = high-(high-low)*tick/2
            text(305, yy+5, f'{10**value if logarithmic else value:.4g}', anchor='end')
            svg.append(f'<path d="M320 {yy}h602" stroke="#d6d9d6"/>')
        y = top+122*(high-v)/(high-low)
        points = ' '.join(f'{a:.2f},{b:.2f}' for a, b in zip(x, y))
        svg.append(f'<polyline points="{points}" fill="none" stroke="{color}" stroke-width="3"/>')
        for a, b in zip(x[::8], y[::8]):
            svg.append(f'<circle cx="{a}" cy="{b}" r="5" fill="{color}" stroke="white"/>')
    text(305, 765, 'Equivalent LOD', anchor='end')
    text(305, 789, 'Roughness', anchor='end')
    for a, row in zip(x[::8], rows[::8]):
        text(a, 765, f'{row["level"]:g}', anchor='middle', bold=600)
        text(a, 789, f'{row["roughness"]:.3f}', anchor='middle')
    energy = np.array([row['energy'] for row in rows])
    step = np.diff(energy)/energy[:-1]
    text(40, 840, f'Energy per ⅛ LOD   /   Largest rise {max(0., step.max()):+.3%}'
         f'     Largest drop {min(0., step.min()):+.3%}     Overall {energy[-1]/energy[0]-1:+.3%}', 16, bold=600)
    text(40, 867, 'Exact radial segment integration on the sphere. Width spans both sides of the source axis.', 15)
    svg.append('</g></svg>')
    path.write_text('\n'.join(svg)+'\n', encoding='utf-8')
