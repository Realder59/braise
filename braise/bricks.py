"""Les petites pièces que partagent le moteur et les machines : du hasard, des ondes sans parasites, un filtre."""

from __future__ import annotations

import math

from numba import njit

# "nnan" et "ninf" restent exclus : la détection des valeurs folles en sortie en dépend.
_FAST = {"contract", "reassoc", "arcp", "nsz"}
_J = dict(nogil=True, cache=True, fastmath=_FAST, error_model="numpy")

TAU = 2.0 * math.pi


@njit(**_J)
def _noise(rng, k):
    x = (rng[k] * 1664525 + 1013904223) & 0xFFFFFFFF
    rng[k] = x
    return x * 4.656612873077393e-10 - 1.0


@njit(**_J)
def _wrap(x):
    return x - math.floor(x)


@njit(**_J)
def _spline(a):
    """Ce qui manque encore au saut adouci, à `a` échantillons de lui."""
    if a < 1.0:
        return 0.5 - a * (2.0 / 3.0 - a * a * (1.0 / 3.0 - 0.125 * a))
    a = 2.0 - a
    return a * a * a * a / 24.0


@njit(**_J)
def _corner(a):
    """La même chose pour une onde qui change de pente sans sauter."""
    if a >= 2.0:
        return 0.0
    if a < 1.0:
        a2 = a * a
        return 7.0 / 30.0 - 0.5 * a + a2 / 3.0 - a2 * a2 * (1.0 / 12.0 - a / 40.0)
    a = 2.0 - a
    return a * a * a * a * a / 120.0


@njit(**_J)
def _blep4(t, dt):
    """La même correction étalée sur quatre points (une B-spline cubique) : vingt décibels de parasites en moins."""
    y = 0.0
    if t < 2.0 * dt:
        y -= 2.0 * _spline(t / dt)
    if t > 1.0 - 2.0 * dt:
        y += 2.0 * _spline((1.0 - t) / dt)
    return y


@njit(**_J)
def _square4(ph, dt, pw):
    y = 1.0 if ph < pw else -1.0
    return y + _blep4(ph, dt) - _blep4(_wrap(ph - pw), dt)


@njit(**_J)
def _osc4(kind, ph, dt, pw):
    """Les ondes du moteur affiné."""
    if kind == 0:
        return 2.0 * ph - 1.0 - _blep4(ph, dt)
    if kind == 1:
        return _square4(ph, dt, pw) - (2.0 * pw - 1.0)
    return 4.0 * abs(ph - 0.5) - 1.0 + 8.0 * dt * (_corner(abs(ph - 0.5) / dt) - _corner(min(ph, 1.0 - ph) / dt))


@njit(**_J)
def _svf(z, k, x, g, r):
    """Filtre d'état 12 dB à retour sans délai. Rend (passe-bas, passe-bande, passe-haut)."""
    hp = (x - (r + g) * z[k] - z[k + 1]) / (1.0 + g * (r + g))
    bp = g * hp + z[k]
    z[k] = g * hp + bp
    lp = g * bp + z[k + 1]
    z[k + 1] = g * bp + lp
    return lp, bp, hp
