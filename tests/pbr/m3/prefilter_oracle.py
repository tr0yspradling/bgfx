"""ENV-02. Integrate the raw GGX radiance filter, before BRDF factors.

Use R as the polar axis and theta as the angle from R to L. When V=N=R,
N.H = cos(theta/2), and the half-vector Jacobian cancels the N.H factor
in the projected GGX density. With q = roughness^4, a full azimuth ring
has projected weight

    2*pi * sin(theta) * cos(theta) * D(H)/4 dtheta
    = 2*q*sin(theta)*cos(theta) / (1+q-(1-q)*cos(theta))^2 dtheta.

Divide by the sum of these weights over the front hemisphere. Integrate
azimuth analytically, then use piecewise Gauss-Legendre in polar angle.
"""
import math

import numpy as np


def _rings(roughness, order, extra=None):
    """Return ring angles and unnormalized weights, optionally per source angle."""
    if not 0 < roughness <= 1 or roughness**8 == 0:
        raise ValueError("expected representable kernel for roughness in (0,1]")
    alpha = roughness**2
    # Resolve the central peak (width about 2*alpha) and its long tail.
    cuts = [0.]
    edge = 2*alpha
    while edge < math.pi/2:
        cuts.append(edge)
        edge *= 4
    cuts.append(math.pi/2)
    cuts = np.array(cuts)
    if extra is not None:
        cuts = np.broadcast_to(cuts, (len(extra), len(cuts)))
        cuts = np.sort(np.column_stack((cuts, np.clip(extra, 0, math.pi/2))), axis=1)
    nodes, weights = np.polynomial.legendre.leggauss(order)
    half = np.diff(cuts)[..., None]/2
    theta = cuts[..., :-1, None] + half*(1+nodes)
    q = alpha**2
    # Half-angle form avoids subtracting two nearly equal cosines.
    denom = 2*(q + (1-q)*np.sin(theta/2)**2)
    w = half*weights * 2*q*np.sin(theta)*np.cos(theta) / denom**2
    return theta.reshape(*theta.shape[:-2], -1), w.reshape(*w.shape[:-2], -1)


def _scaled_i0(x):
    """Azimuth mean of exp(x*(cos(phi)-1)) for nonnegative x."""
    result = np.empty_like(x)
    small = x < 64
    result[small] = np.exp(-x[small])*np.i0(x[small])
    # At large x the unscaled Bessel function may overflow. The expansion
    # about phi=0 follows by substituting t=2*x*sin(phi/2)^2 and expanding
    # (1-t/(2*x))^(-1/2) under the exp(-t)/sqrt(t) integral. The first
    # omitted term at the crossover is below 1e-16 relative.
    z = x[~small]
    term = np.ones_like(z)
    series = term.copy()
    for j in range(1, 12):
        term *= (2*j-1)**2 / (8*j*z)
        series += term
    result[~small] = series/np.sqrt(math.tau*z)
    return result


def sun(spec, cosines, roughness, order):
    """Filter a constant plus one spherical exponential, given R dot light axis."""
    mu = np.asarray(cosines, dtype=np.float64)
    if mu.ndim != 1 or not np.all(np.abs(mu) <= 1+1e-14):
        raise ValueError("expected direction cosines")
    if len(spec["lobes"]) != 1 or spec["panels"] or np.any(spec["slope"]):
        raise ValueError("expected one lobe on a constant background")
    if not len(mu):
        return np.empty((0, 3), dtype=np.float64)
    light = spec["lobes"][0]
    k = light["sharpness"]
    beta = np.arccos(np.clip(mu, -1, 1))[:, None]
    # Also split around the source in units of its angular width.
    offsets = np.array([-12, -4, -1, 0, 1, 4, 12])/math.sqrt(k)
    theta, w = _rings(roughness, order, beta + offsets)
    # L.axis - 1 = cos(theta-beta)-1 + sin(theta)*sin(beta)*(cos(phi)-1).
    # Factor by the ring maximum to keep both exponentials nonpositive.
    peak = np.exp(-2*k*np.sin((theta-beta)/2)**2)
    ring = peak * _scaled_i0(k*np.sin(theta)*np.sin(beta))
    response = (ring*w).sum(axis=1)/w.sum(axis=1)
    return spec["base"] + np.outer(response, light["rgb"])


def gradient(spec, normals, roughness, order):
    """Filter an affine sky. The transverse components cancel around each ring."""
    n = np.asarray(normals, dtype=np.float64)
    if n.ndim != 2 or n.shape[1] != 3 or spec["lobes"] or spec["panels"]:
        raise ValueError("expected N×3 directions and an affine sky")
    theta, w = _rings(roughness, order)
    axial = (np.cos(theta)*w).sum()/w.sum()
    return spec["base"] + axial * (n @ np.asarray(spec["slope"]).T)
