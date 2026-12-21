"""CPU measurements of the seam sun's trilinear specular response."""
import math
from pathlib import Path

import numpy as np


def _axis(n):
    return np.r_[-1., (2*np.arange(n)+1-n)/n, 1.]


def _stitched(red):
    """Add shared bilinear knots along each edge and three-way corner."""
    n = red.shape[1]
    padded = np.pad(red, ((0, 0), (1, 1), (1, 1)), mode='edge')
    # Integer world coordinates identify coincident knots without a
    # face-neighbor table, including edges with opposing local order.
    coords = np.r_[-n, 2*np.arange(n)+1-n, n]
    groups = {}
    for j, t in enumerate(coords):
        for i in (range(n+2) if abs(t) == n else (0, n+1)):
            s = coords[i]
            rays = ((n, -t, -s), (-n, -t, s), (s, n, t),
                    (s, -n, -t), (s, -t, n), (-s, -t, -n))
            for face, ray in enumerate(rays):
                groups.setdefault(ray, []).append((face, j, i))
    for group in groups.values():
        value = sum(padded[k] for k in group)/len(group)
        for k in group:
            padded[k] = value
    return padded


def _moments(levels):
    """Integrate radiance and adjacent-level products for fractional variance."""
    # Every level's bilinear knots coincide with half-texel boundaries
    # of the finest grid. Two-point Gaussian integration per subinterval
    # is exact for products of linear functions before Jacobian weighting.
    n = max(32, levels[0].shape[1]-2)
    q = ((np.arange(2*n)[:, None]+.5 + np.array([-.5, .5])/math.sqrt(3))/n-1).ravel()
    lookup = []
    for level in levels:
        axis = _axis(level.shape[1]-2)
        i = np.searchsorted(axis, q)-1
        lookup.append((i, (q-axis[i])/(axis[i+1]-axis[i])))
    energy = np.zeros(len(levels))
    second = np.zeros((len(levels), len(levels)))
    # Process strips instead of allocating all six faces at quadrature resolution.
    for start in range(0, len(q), 64):
        rows = slice(start, start+64)
        w = (1 + q*q + q[rows, None]**2)**-1.5 / (2*n)**2
        for face in range(6):
            previous = None
            for k, (level, (i, u)) in enumerate(zip(levels, lookup)):
                j, v = i[rows, None], u[rows, None]
                src = level[face]
                top = (1-u)*src[j, i] + u*src[j, i+1]
                bottom = (1-u)*src[j+1, i] + u*src[j+1, i+1]
                signal = (1-v)*top + v*bottom
                weighted = signal*w
                energy[k] += weighted.sum()
                second[k, k] += (weighted*signal).sum()
                if previous is not None:
                    second[k-1, k] += (weighted*previous).sum()
                    second[k, k-1] = second[k-1, k]
                previous = signal
    return energy, second


def _profile(level):
    """Ordinate at the equator, parameterized linearly on each of −X, −Z, +X."""
    axis = _axis(level.shape[1]-2)
    j = len(axis)//2
    red = level[:, j-1:j+1].mean(axis=1)
    # q = -2,-1,0,1,2 means -90,-45,0,45,90 degrees around -Z.
    q = np.unique(np.r_[-2., -2-axis[axis < 0], -axis, 2-axis[axis > 0], 2., 0.])
    result = np.empty_like(q)
    for face, offset, mask in ((1, -2, q < -1), (5, 0, abs(q) <= 1), (0, 2, q > 1)):
        result[mask] = np.interp(offset-q[mask], axis, red[face])
    return q, result


def _width(q, signal):
    peak = float(signal.max())
    half = peak/2
    center = q.searchsorted(0.)
    if peak <= 0 or signal[center] <= half:
        raise ValueError('missing centered sun peak')
    above = np.flatnonzero(signal >= half)
    lo, hi = above[0], above[-1]
    if lo == 0 or hi == len(q)-1 or len(above) != hi-lo+1:
        raise ValueError('unbounded or disconnected half-maximum region')
    if np.any((signal[1:] == half) & (signal[:-1] == half)):
        raise ValueError('ambiguous half-maximum plateau')

    def crossing(a, b):
        x = q[a] + (q[b]-q[a])*(half-signal[a])/(signal[b]-signal[a])
        offset = 2 if x > 1 else -2 if x < -1 else 0
        return 45*offset + math.degrees(math.atan(x-offset))

    return crossing(hi, hi+1)-crossing(lo, lo-1), peak


def curves(blob: Path, edges, roughness, path: Path):
    """Return integrated red excess, sphere variance and equatorial FWHM at 1/8 LOD."""
    if (len(edges) < 2 or len(edges) != len(roughness)
            or any(n < 2 or n & (n-1) for n in edges)
            or any(a != 2*b for a, b in zip(edges, edges[1:]))
            or not all(0 <= a < b <= 1 for a, b in zip(roughness, roughness[1:]))):
        raise ValueError('invalid specular dimensions or roughness sequence')
    if blob.stat().st_size != 72*sum(n*n for n in edges):
        raise ValueError('incorrect specular byte length')
    levels = []
    minimum = 0.
    with blob.open('rb') as stream:
        for n in edges:
            rgb = np.fromfile(stream, '<f4', 18*n*n).reshape(6, n, n, 3)
            if not np.isfinite(rgb).all() or rgb.min() < 0:
                raise ValueError('invalid specular radiance')
            red = rgb[..., 0].astype(float) - float(np.float32(.025))
            minimum = min(minimum, float(red.min()))
            levels.append(_stitched(np.maximum(red, 0.)))
    energy, second = _moments(levels)
    profiles = [_profile(level) for level in levels]
    rows = []
    for k, ((x, a), (y, b)) in enumerate(zip(profiles, profiles[1:])):
        q = np.union1d(x, y)
        left, right = np.interp(q, x, a), np.interp(q, y, b)
        for step in range(0 if k == 0 else 1, 9):
            t = step/8
            blend = np.array([1-t, t])
            flux = float(blend @ energy[k:k+2])
            square = float(blend @ second[k:k+2, k:k+2] @ blend)
            var = square/(4*math.pi) - (flux/(4*math.pi))**2
            try:
                width, peak = _width(q, (1-t)*left+t*right)
            except ValueError as exc:
                raise ValueError(f'level {k+t:g} {exc}') from exc
            rows.append(dict(level=k+t, roughness=float(blend @ roughness[k:k+2]),
                             energy=flux, variance=var, width_deg=width, peak=peak))
    _plot(rows, minimum, path)
    return rows


def _plot(rows, minimum, path):
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" width="1060" height="790" viewBox="0 0 1060 790">',
           '<title>Seam sun specular response</title>',
           '<rect width="1060" height="790" fill="#fbfaf6"/>',
           '<g font-family="Helvetica,Arial,sans-serif" fill="#182b36">']

    def label(x, y, value, size=14, anchor='start', bold=400):
        svg.append(f'<text x="{x}" y="{y}" font-size="{size}" text-anchor="{anchor}" '
                   f'font-weight="{bold}">{value}</text>')

    label(38, 47, 'Seam sun across fractional mip levels', 30, bold=700)
    label(38, 75, 'CPU trilinear reconstruction   /   Red radiance above 0.025   /   Dots mark stored levels', 16)
    panels = [('energy', 'Integrated radiance  ·  sr', '#036758', False),
              ('width_deg', 'Equatorial width at half maximum  ·  °', '#b04a1c', False),
              ('variance', 'Solid-angle variance  ·  log scale', '#345a9e', True),
              ('peak', 'Equatorial peak  ·  log scale', '#7b488f', True)]
    stored = [row for row in rows if row['level'].is_integer()]
    for index, (key, title, color, logarithmic) in enumerate(panels):
        x0, y0 = 106+515*(index % 2), 142+282*(index//2)
        label(x0-68, y0-18, title, 19, bold=600)
        values = np.array([r[key] for r in rows])
        v = np.log10(values) if logarithmic else values
        low, high = v.min(), v.max()
        margin = max(.07*(high-low), 1.e-6*abs(high))
        low, high = low-margin, high+margin
        if not logarithmic:
            low = max(0., low)
        x = np.linspace(x0, x0+400, len(v))
        y = y0+180*(high-v)/(high-low)
        for tick in range(5):
            yy = y0+45*tick
            val = high-(high-low)*tick/4
            label(x0-9, yy+5, f'{10**val if logarithmic else val:.4g}', 13, 'end')
            svg.append(f'<path d="M{x0} {yy}h400" stroke="#d6d9d6"/>')
        points = ' '.join(f'{xx:.2f},{yy:.2f}' for xx, yy in zip(x, y))
        svg.append(f'<polyline points="{points}" fill="none" stroke="{color}" stroke-width="3"/>')
        for i, row in enumerate(stored):
            xx, yy = x[i*8], y[i*8]
            svg.append(f'<circle cx="{xx}" cy="{yy}" r="4.8" fill="{color}" stroke="white"/>')
            label(xx, y0+201, str(i), 14, 'middle', 600)
            label(xx, y0+222, f'{row["roughness"]:.3f}', 13, 'middle')
        label(x0-10, y0+201, 'LOD', 13, 'end', 600)
        label(x0-10, y0+222, 'r', 13, 'end')
    energy = np.array([row['energy'] for row in stored])
    changes = np.diff(energy)/energy[:-1]
    label(38, 699, f'Energy change between stored levels   /   Largest rise {max(0., changes.max()):+.2%}'
          f'     Largest drop {min(0., changes.min()):+.2%}     Overall {energy[-1]/energy[0]-1:+.2%}', 17, bold=600)
    label(38, 731, 'Sphere integrals use the cube Jacobian. Width follows the equator from −X through −Z to +X.', 15)
    label(38, 756, f'Negative red residuals are clipped before interpolation. Most negative residual {minimum:.5g}.', 15)
    svg.append('</g></svg>')
    path.write_text('\n'.join(svg)+'\n', encoding='utf-8')
