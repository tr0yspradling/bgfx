"""Double-precision M3-T03 oracle for stored RGB source cube levels."""
import math
from pathlib import Path

import numpy as np


def _areas(n):
    # Split each square along its ascending coordinate diagonal. For
    # rays a,b,c the spherical triangle area is twice atan2 of the
    # absolute determinant and the sum of length and dot products below.
    # All rays end on z=1, so either determinant has magnitude (2/n)^2.
    axis = np.linspace(-1., 1., n+1)
    x, y = axis[:-1][None, :], axis[:-1][:, None]
    step = 2. / n
    a, c = (x, y), (x+step, y+step)

    def dot(u, v):
        return 1 + u[0]*v[0] + u[1]*v[1]

    def triangle(b):
        la, lb, lc = (np.sqrt(dot(v, v)) for v in (a, b, c))
        denom = la*lb*lc + la*dot(b, c) + lb*dot(c, a) + lc*dot(a, b)
        return 2*np.arctan2(step*step, denom)

    return triangle((x+step, y)) + triangle((x, y+step))


def _sample(source, x, y, z):
    # Polar angle from the horizontal radius and height needs no normalization.
    h, w, _ = source.shape
    radius = np.hypot(x, z)
    longitude = np.where(radius == 0, 0., np.arctan2(x, z))
    col = (w-1)/2 + longitude*(w/(2*math.pi))
    row = np.clip(np.arctan2(radius, y)*(h/math.pi) - .5, 0, h-1)
    i, j = np.floor(col).astype(int), np.floor(row).astype(int)
    u, v = (col-i)[..., None], (row-j)[..., None]

    def horizontal(r):
        return (1-u)*source[r, i % w] + u*source[r, (i+1) % w]

    return (1-v)*horizontal(j) + v*horizontal(np.minimum(j+1, h-1))


def _base(source, n):
    centers = (2*np.arange(n) + 1 - n) / n
    s, t = centers[None, :], centers[:, None]
    # Signed axis projections in +X,-X,+Y,-Y,+Z,-Z order.
    rays = ((1, -t, -s), (-1, -t, s), (s, 1, t),
            (s, -1, -t), (s, -t, 1), (-s, -t, -1))
    return np.stack([_sample(source, *ray) for ray in rays])


def _validate(data, name):
    if not np.isfinite(data).all() or np.any(data < 0):
        raise ValueError(f'{name} requires finite nonnegative RGB radiance')


def check_chain(blob: Path, panorama: np.ndarray, size: int) -> list[dict]:
    """Check every stored channel. Energy drift is signed against stored level 0."""
    if size < 1 or size & (size-1):
        raise ValueError('face size must be a positive power of two')
    if (panorama.ndim != 3 or not panorama.shape[0]
            or panorama.shape[1:] != (2*panorama.shape[0], 3)):
        raise ValueError('expected a nonempty 2:1 RGB panorama')
    _validate(panorama, 'panorama')
    sizes = [size >> level for level in range(size.bit_length())]
    if blob.stat().st_size != 6*3*4*sum(n*n for n in sizes):
        raise ValueError('incorrect cube byte length')

    expected = _base(panorama.astype(np.float64, copy=False), size)
    rows = []
    with blob.open('rb') as stream:
        for level, n in enumerate(sizes):
            actual = np.fromfile(stream, '<f4', 18*n*n).reshape(6, n, n, 3)
            _validate(actual, f'level {level}')
            area = _areas(n)
            total = float(6*area.sum())
            if abs(total - 4*math.pi) > 1e-12:
                raise ValueError(f'level {level} solid angle {total} differs from 4 pi')
            error = np.abs(actual-expected)
            relative = error / np.maximum(.01, np.abs(expected))
            worst = float(relative.max())
            if worst > 5e-6:
                face, y, x, channel = np.unravel_index(relative.argmax(), relative.shape)
                raise ValueError(f'level {level} face {face} x {x} y {y} channel {channel} '
                                 f'scaled error {worst} exceeds 5e-6')
            weighted = expected * area[..., None]
            energy = (actual * area[..., None]).sum(axis=(0, 1, 2))
            if level == 0:
                base_energy = energy
            drift = energy - base_energy
            rows.append(dict(level=level, size=n, max_absolute=float(error.max()),
                             max_relative=worst, solid_angle_sum=total, energy=energy.tolist(),
                             reference_energy=weighted.sum(axis=(0, 1, 2)).tolist(),
                             energy_drift=drift.tolist(),
                             max_relative_drift=float((abs(drift)/np.maximum(.01, base_energy)).max())))
            if n > 1:
                m = n // 2
                flux = weighted.reshape(6, m, 2, m, 2, 3).sum(axis=(2, 4))
                expected = flux / area.reshape(m, 2, m, 2).sum(axis=(1, 3))[..., None]
    return rows
