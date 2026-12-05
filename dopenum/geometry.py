"""Small periodic-geometry helpers (minimum image, coordination numbers)."""

from __future__ import annotations

import numpy as np


def wrap_frac(frac: np.ndarray) -> np.ndarray:
    """Wrap fractional coordinates into [0, 1)."""
    frac = np.asarray(frac, dtype=float)
    return frac - np.floor(frac)


def pbc_delta(frac_a: np.ndarray, frac_b: np.ndarray) -> np.ndarray:
    """Minimum-image fractional displacement(s) a - b, shape (..., 3).

    Components are wrapped to [-0.5, 0.5); Cartesian distances should be
    computed with :func:`pbc_distances` (27-image search) for triclinic cells.
    """
    d = np.asarray(frac_a, dtype=float) - np.asarray(frac_b, dtype=float)
    return d - np.round(d)


def pbc_distances(
    frac_a: np.ndarray, frac_b: np.ndarray, lattice: np.ndarray
) -> np.ndarray:
    """Pairwise periodic distances between two sets of fractional coordinates.

    Parameters
    ----------
    frac_a : (m, 3)
    frac_b : (n, 3)
    lattice : (3, 3), rows are the lattice vectors

    Returns
    -------
    (m, n) distance matrix in Angstrom.
    """
    fa = np.atleast_2d(np.asarray(frac_a, dtype=float))
    fb = np.atleast_2d(np.asarray(frac_b, dtype=float))
    lat = np.asarray(lattice, dtype=float)
    d = fa[:, None, :] - fb[None, :, :]
    d = d - np.round(d)
    shifts = np.array(
        [[i, j, k] for i in (-1, 0, 1) for j in (-1, 0, 1) for k in (-1, 0, 1)],
        dtype=float,
    )
    cand = d[:, :, None, :] + shifts[None, None, :, :]  # (m, n, 27, 3)
    cart = cand @ lat
    dist = np.linalg.norm(cart, axis=-1)
    return dist.min(axis=-1)


def min_pair_distance(
    frac_a: np.ndarray, frac_b: np.ndarray, lattice: np.ndarray
) -> float | None:
    """Shortest periodic distance between two (possibly empty) site sets."""
    if len(frac_a) == 0 or len(frac_b) == 0:
        return None
    return float(pbc_distances(frac_a, frac_b, lattice).min())


def min_pair_distance_excluding_self(
    fracs: np.ndarray, lattice: np.ndarray
) -> float | None:
    """Shortest periodic distance between distinct sites of one site set."""
    if len(fracs) < 2:
        return None
    dist = pbc_distances(fracs, fracs, lattice)
    np.fill_diagonal(dist, np.inf)
    value = float(dist.min())
    return None if not np.isfinite(value) else value



def coordination(
    site_frac: np.ndarray,
    other_fracs: np.ndarray,
    lattice: np.ndarray,
    cutoff: float,
) -> tuple[int, list[float]]:
    """Coordination number and sorted neighbour distances inside `cutoff`."""
    if len(other_fracs) == 0:
        return 0, []
    dist = pbc_distances(np.atleast_2d(site_frac), other_fracs, lattice)[0]
    near = np.sort(dist[dist <= cutoff])
    return int(len(near)), [float(x) for x in near]
