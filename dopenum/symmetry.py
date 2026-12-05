"""Permutation-group tools: supercell symmetry, canonical signatures, Burnside."""

from __future__ import annotations

from collections import Counter
from itertools import combinations

import numpy as np

from .geometry import pbc_distances


class SymmetryError(ValueError):
    """Raised when the symmetry group cannot be constructed consistently."""


def cycle_lengths(perm: np.ndarray) -> list[int]:
    """Cycle lengths of a permutation given as ``site -> image``."""
    n = len(perm)
    seen = np.zeros(n, dtype=bool)
    lengths: list[int] = []
    for start in range(n):
        if seen[start]:
            continue
        length = 0
        j = start
        while not seen[j]:
            seen[j] = True
            j = int(perm[j])
            length += 1
        lengths.append(length)
    return lengths


def _perm_key(perm: np.ndarray) -> bytes:
    return np.asarray(perm, dtype=np.int64).tobytes()


def _check_group(perms: np.ndarray, max_full: int = 512) -> None:
    """Verify bijectivity and (sampled for large groups) closure."""
    n = perms.shape[1]
    for p in perms:
        if len(np.unique(p)) != n:
            raise SymmetryError("symmetry operation is not a bijection on the sites")
    g = len(perms)
    key_set = {_perm_key(p) for p in perms}
    if g <= max_full:
        for i in range(g):
            for j in range(g):
                comp = perms[i][perms[j]]
                if _perm_key(comp) not in key_set:
                    raise SymmetryError(
                        "site permutations do not form a closed group; "
                        "refusing to enumerate"
                    )
    else:
        for i in range(0, g, max(1, g // 32)):
            for j in range(0, g, max(1, g // 32)):
                comp = perms[i][perms[j]]
                if _perm_key(comp) not in key_set:
                    raise SymmetryError(
                        "site permutations do not form a closed group (sampled)"
                    )


def build_site_permutations(crystal, site_indices: list[int], symprec: float = 1e-3):
    """Build the full permutation group G acting on the selected sites.

    G is the space group of the (pristine) supercell, including all supercell
    lattice translations, as detected by spglib.  Operations that act
    identically on the selected sublattice (a kernel) are merged.
    """
    import spglib

    from .classify import symprec_cell

    site_indices = [int(i) for i in site_indices]
    target = np.asarray(crystal.frac[site_indices], dtype=float)
    lattice = np.asarray(crystal.lattice, dtype=float)

    symmetry = spglib.get_symmetry(symprec_cell(crystal, symprec), symprec=symprec)
    rotations = np.asarray(symmetry["rotations"])
    translations = np.asarray(symmetry["translations"])

    perms: list[np.ndarray] = []
    seen: set[bytes] = set()
    max_dev = 0.0
    for rot, trans in zip(rotations, translations):
        images = (target @ rot.T + trans) % 1.0
        dist = pbc_distances(images, target, lattice)
        nearest = np.argmin(dist, axis=1)
        dev = float(dist[np.arange(len(target)), nearest].max())
        max_dev = max(max_dev, dev)
        if dev > 0.05:
            raise SymmetryError(
                "a symmetry operation of the host does not map the selected sites "
                f"onto themselves (max deviation {dev:.3f} A); the structure or "
                "symprec is inconsistent"
            )
        if len(set(nearest.tolist())) != len(target):
            raise SymmetryError("symmetry mapping on the selected sites is not 1:1")
        perm = np.asarray(nearest, dtype=np.int64)
        key = _perm_key(perm)
        if key not in seen:
            seen.add(key)
            perms.append(perm)

    if not perms:
        raise SymmetryError("empty symmetry group")
    group = np.array(perms, dtype=np.int64)
    _check_group(group)

    meta = {
        "n_spacegroup_ops": int(len(rotations)),
        "n_unique_site_perms": int(len(group)),
        "max_mapping_deviation_A": max_dev,
    }
    return group, meta


# ---------------------------------------------------------------------------
# canonical signatures
# ---------------------------------------------------------------------------
def assignment_images(assign: np.ndarray, perms: np.ndarray) -> np.ndarray:
    """All symmetry images of a label assignment, shape (|G|, N)."""
    assign = np.asarray(assign, dtype=np.int64)
    g, n = perms.shape
    out = np.empty((g, n), dtype=np.int8)
    for k in range(g):
        out[k, perms[k]] = assign
    return out


def canonical_signature(assign: np.ndarray, perms: np.ndarray):
    """Return ``(signature_bytes, signature_string, degeneracy)``.

    ``signature_string`` is the lexicographically smallest label string over
    the full symmetry group G; equal strings mean symmetry-equivalent
    configurations.
    """
    images = assignment_images(assign, perms)
    rows = [row.tobytes() for row in images]
    best = min(rows)
    degeneracy = len(set(rows))
    text = "".join(chr(48 + int(x)) for x in best) if best else ""
    return best, text, degeneracy


def signature_short(signature_bytes: bytes, length: int = 10) -> str:
    import hashlib

    return hashlib.sha1(signature_bytes).hexdigest()[:length]


# ---------------------------------------------------------------------------
# Burnside count of symmetry-inequivalent configurations (exact, no enumeration)
# ---------------------------------------------------------------------------
def burnside_count(
    perms: np.ndarray, n_sites: int, label_counts: dict[int, int]
) -> int:
    """Number of orbits of label assignments with fixed label multiplicities.

    Uses Burnside's lemma.  Host label 0 is implicit; only the dopant /
    defect labels in ``label_counts`` need to be tracked.
    """
    labels = [lab for lab, cnt in sorted(label_counts.items()) if lab != 0 and cnt > 0]
    limits = tuple(int(label_counts[lab]) for lab in labels)
    if not labels:
        return 1
    total_fixed = 0
    for perm in perms:
        cycles = cycle_lengths(perm)
        dp: dict[tuple, int] = {tuple([0] * len(labels)): 1}
        for length in cycles:
            new_dp: dict[tuple, int] = {}
            for state, ways in dp.items():
                new_dp[state] = new_dp.get(state, 0) + ways  # host / Sr at this cycle
                for j, lab in enumerate(labels):
                    if state[j] + length <= limits[j]:
                        ns = list(state)
                        ns[j] += length
                        new_dp[tuple(ns)] = new_dp.get(tuple(ns), 0) + ways
            dp = new_dp
        total_fixed += dp.get(limits, 0)
    g = len(perms)
    if total_fixed % g != 0:
        raise SymmetryError(
            "Burnside count is not divisible by the group order - symmetry group "
            "construction is inconsistent"
        )
    return total_fixed // g


# ---------------------------------------------------------------------------
# stabiliser helpers used by orbit enumeration
# ---------------------------------------------------------------------------
def stabilizer_of_assignment(perms: np.ndarray, assign: np.ndarray) -> np.ndarray:
    """Subgroup (rows of ``perms``) that fixes a partial label assignment."""
    mapped = assign[perms]                      # (g, N)
    keep = np.all(mapped == assign[None, :], axis=1)
    return perms[keep]


def stabilizer_of_subset(perms: np.ndarray, subset: np.ndarray) -> np.ndarray:
    """Subgroup that maps a site subset onto itself (setwise)."""
    target = np.sort(np.asarray(subset, dtype=np.int64))
    if len(perms) == 0:
        return perms
    images = np.sort(perms[:, target], axis=1)
    keep = np.all(images == target[None, :], axis=1)
    return perms[keep]


def canonical_subsets(unassigned: np.ndarray, k: int, subgroup: np.ndarray):
    """Yield one representative per orbit of k-subsets of ``unassigned``.

    Orbits are taken under ``subgroup`` (which is assumed to stabilise the
    already assigned sites and their labels).
    """
    unassigned = [int(x) for x in unassigned]
    if k == 0:
        yield np.array([], dtype=np.int64)
        return
    if k > len(unassigned):
        return
    if len(subgroup) == 1:
        for combo in combinations(unassigned, k):
            yield np.array(combo, dtype=np.int64)
        return
    for combo in combinations(unassigned, k):
        canon = tuple(combo)
        ok = True
        for row in subgroup:
            img = tuple(int(x) for x in row[list(combo)])
            img_sorted = tuple(sorted(img))
            if img_sorted < canon:
                ok = False
                break
        if ok:
            yield np.array(combo, dtype=np.int64)
