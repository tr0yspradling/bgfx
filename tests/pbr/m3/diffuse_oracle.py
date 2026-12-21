"""ENV-03. Hemispherical integrals of continuous T01 fields, before baking."""
import math

import numpy as np


def _lobe(light, normals, nodes, weights):
    # Integrate about the light axis, t = 1 - cos(theta). Drop only the
    # exponential tail beyond 48 e-folds. Each ring's projected cosine is
    # a + b*cos(phi). Its positive arc ends at acos(-a/b).
    axis = np.asarray(light["axis"], dtype=np.float64)
    u = np.clip(normals @ (axis / math.hypot(*axis)), -1., 1.)
    v = np.sqrt(1 - u*u)
    k = light["sharpness"]
    end = 2*math.asin(math.sqrt(min(1., 24/k)))
    # Break at ring tangencies. Integrate in polar angle to resolve
    # rapidly changing visible arcs as the source approaches the horizon.
    # Flatten both ends of each interval to smooth the tangencies.
    near = np.arcsin(abs(u))
    angles = np.stack((np.zeros_like(u), near, np.minimum(8*near, math.pi/2),
                       np.maximum(math.pi-8*near, math.pi/2), math.pi-near,
                       np.full_like(u, math.pi)), axis=1)
    cuts = np.minimum(angles, end)
    width = np.diff(cuts)[..., None]
    angle = math.pi/2 * (nodes+1)
    theta = cuts[:, :-1, None] + width * np.sin(angle/2)**2
    t = 2 * np.sin(theta/2)**2
    dt = width * (math.pi/4 * np.sin(angle) * weights) * np.sin(theta)
    a = u[:, None, None] * (1-t)
    b = v[:, None, None] * np.sin(theta)
    arc = np.arccos(np.clip(np.divide(-a, b, out=-np.sign(a), where=b>0), -1, 1))
    projected = 2 * (a*arc + b*np.sin(arc))
    return np.sum(dt * np.exp(-k*t) * projected, axis=(1, 2))


def _knots(center, half, soft):
    return np.array([center-half-soft, center-half+soft, center+half-soft, center+half+soft])


def _panel(panel, normals, nodes, weights):
    # At fixed longitude, N.L = a*sqrt(1-y²) + b*y. Integrate in y
    # exactly on each linear ramp clipped to the visible side.
    x, b, z = normals.T[:, :, None]
    radius = np.hypot(x, z)
    phi = np.arctan2(x, z)
    p, h, e = panel["phi"], panel["half_phi"], panel["soft_phi"]
    ys = np.clip(_knots(panel["y"], panel["half_y"], panel["soft_y"]), -1, 1)
    edges = _knots(p, h, e)
    # Split longitude wherever the horizon crosses a y knot or the
    # equator. Work unwrapped around p, including across the back seam.
    levels = np.append(ys, 0.)
    denom = radius * np.sqrt(1-levels**2)
    ratio = np.divide(-b*levels, denom, out=np.ones_like(denom), where=denom>0)
    alpha = np.arccos(np.clip(ratio, -1, 1))
    roots = np.concatenate((phi-alpha, phi+alpha), axis=1)
    roots = p + (roots-p+math.pi) % math.tau - math.pi
    cuts = np.concatenate((np.broadcast_to(edges, (len(normals), 4)),
                           np.clip(roots, edges[0], edges[-1])), axis=1)
    cuts.sort(axis=1)
    row, col = np.nonzero(np.diff(cuts))
    start = cuts[row, col, None]
    width = cuts[row, col+1, None] - start
    angle = math.pi/2 * (nodes + 1)
    longitude = start + width*np.sin(angle/2)**2
    measure = width * (math.pi/4 * np.sin(angle) * weights)
    measure *= np.clip(.5 + (h - np.abs(longitude-p))/(2*e), 0, 1)
    a = x[row]*np.sin(longitude) + z[row]*np.cos(longitude)
    b = b[row]
    r = np.hypot(a, b)
    horizon = np.divide(-np.sign(b)*a, r, out=np.zeros_like(a), where=r>0)
    low = np.where(b>0, horizon, np.where((b==0) & (a<0), 1., -1.))
    high = np.where(b<0, horizon, 1.)

    def primitive(y, intercept, slope):
        c = np.sqrt(1-y*y)
        radial = intercept * (np.arcsin(y) + y*c)/2 - slope*c**3/3
        vertical = intercept*y*y/2 + slope*y**3/3
        return a*radial + b*vertical

    integral = np.zeros_like(a)
    for left, right, step in zip(ys, ys[1:], (1, 0, -1)):
        if left == right:
            continue
        slope = step/(right-left)
        intercept = (0 if step==1 else 1) - slope*left
        lo, hi = np.clip(low, left, right), np.clip(high, left, right)
        integral += primitive(hi, intercept, slope) - primitive(lo, intercept, slope)
    return np.bincount(row, weights=(integral*measure).sum(axis=1), minlength=len(normals))


def irradiance(spec, normals, order):
    """Return linear RGB irradiance divided by pi at N unit normals (N×3)."""
    normals = np.asarray(normals, dtype=np.float64)
    if (normals.ndim != 2 or normals.shape[1] != 3
            or not np.allclose(np.linalg.norm(normals, axis=1), 1., rtol=0, atol=1e-10)):
        raise ValueError("expected N unit normals")
    nodes, weights = np.polynomial.legendre.leggauss(order)
    # Orthogonal linear terms integrate to zero, axial term to 2π/3.
    result = spec["base"] + (2/3) * normals @ np.asarray(spec["slope"]).T
    for light in spec["lobes"]:
        result += np.outer(_lobe(light, normals, nodes, weights) / math.pi, light["rgb"])
    for panel in spec["panels"]:
        result += np.outer(_panel(panel, normals, nodes, weights) / math.pi, panel["rgb"])
    return result
