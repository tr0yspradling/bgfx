"""ENV-01. Closed-form full-sphere integrals of synthetic linear skies."""
import math

import numpy as np


def _lobe(lobe):
    # Integrate exp(k*(u-1)) and u*exp(k*(u-1)) for u = axis dot d.
    # Transverse moments vanish after integrating around the axis.
    axis = np.asarray(lobe["axis"], dtype=np.float64)
    length = math.hypot(*axis)
    k = float(lobe["sharpness"])
    if not (0 < length < math.inf and 0 < k < math.inf):
        raise ValueError("expected nonzero finite axis and positive finite sharpness")
    mass = math.tau * (-math.expm1(-2*k) / k)
    # Directly integrate the odd powers of exp(ku) for nearly uniform
    # lobes. For k < 1/2 the omitted terms contribute < 1e-19 relative.
    if k < .5:
        series = sum(k**(n-1) / (math.factorial(n) * (n+2)) for n in range(1, 18, 2))
        first = 4 * math.pi * math.exp(-k) * k * series
    else:
        first = mass * (1/math.tanh(k) - 1/k)
    return np.outer([mass, *(first * (axis / length))], lobe["rgb"])


def _horizontal_radius(center, half, soft):
    # Integrate sqrt(1-y²) weighted by the piecewise-linear y profile.
    # With y = sin(t), primitives for weights 1 and y are
    # (t + sin(t)cos(t))/2 and -cos³(t)/3. Difference the trigonometric
    # terms directly on each interval to retain precision on short ramps.
    outer, inner = half + soft, half - soft
    knots = (center - outer, center - inner, center + inner, center + outer)
    angles = [math.asin(max(-1., min(1., y))) for y in knots]
    total = 0.
    for a, b, slope in zip(angles, angles[1:], (1, 0, -1)):
        q = (b - a)/2
        mid = (a + b)/2
        area = q + math.cos(2*mid) * math.sin(2*q)/2
        if slope == 0:
            total += area
        else:
            ca, cb = math.cos(a), math.cos(b)
            first = 2*math.sin(mid)*math.sin(q) * (ca*ca + ca*cb + cb*cb)/3
            endpoint = math.sin(a if slope > 0 else b)
            total += slope * (first - endpoint*area) / (2*soft)
    return total


def _panel(panel):
    phi, y = panel["phi"], panel["y"]
    h, d = panel["half_phi"], panel["half_y"]
    e, f = panel["soft_phi"], panel["soft_y"]
    if not (0 < e <= h and h+e <= math.pi and 0 < f <= d and abs(y)+d+f <= 1):
        raise ValueError("invalid panel extent or ramp")
    # dΩ = dφ dy. Each trapezoid is a box convolved with a unit-area
    # box. Longitude wrapping preserves both area and the first harmonic.
    mass = 4*h*d
    horizontal = 2*math.sin(h) * (math.sin(e)/e) * _horizontal_radius(y, d, f)
    return np.outer([mass, horizontal*math.sin(phi), mass*y, horizontal*math.cos(phi)],
                    panel["rgb"])


def moments(spec):
    """Return ∫ [1, x, y, z]ᵀ L(d) dΩ, four float64 rows of linear RGB."""
    result = np.empty((4, 3), dtype=np.float64)
    result[0] = 4 * math.pi * np.asarray(spec["base"], dtype=np.float64)
    # Spherical symmetry gives ∫ d_i d_j dΩ = δ_ij 4π/3.
    result[1:] = (4 * math.pi / 3) * np.asarray(spec["slope"], dtype=np.float64).T
    for lobe in spec["lobes"]:
        result += _lobe(lobe)
    for panel in spec["panels"]:
        result += _panel(panel)
    return result
