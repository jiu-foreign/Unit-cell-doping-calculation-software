"""Symmetry-inequivalent configuration enumeration (orbit generation)."""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass, field

import numpy as np

from .symmetry import (
    burnside_count,
    canonical_signature,
    canonical_subsets,
    signature_short,
    stabilizer_of_subset,
)


class EnumerationError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class ConfigRecord:
    index: int
    assignment: np.ndarray
    degeneracy: int
    signature: str
    signature_short: str


@dataclass
class EnumResult:
    records: list[ConfigRecord]
    raw_total: int
    unique_total: int
    complete: bool
    truncated: bool
    degeneracy_hist: Counter
    sum_degeneracy: int
    n_enumerated: int
    label_counts: dict[int, int]
    max_subset_combinations_seen: int = 0
    subset_guard_bypassed: bool = False
    mode: str = "prefix"
    skeleton_variants: int = 1


def multinomial_count(n_sites: int, counts: dict[int, int]) -> int:
    """N! / prod(k_i!) for the total number of label assignments."""
    remaining = int(n_sites)
    total = 1
    for lab in sorted(counts):
        k = int(counts[lab])
        if k < 0 or k > remaining:
            raise EnumerationError(
                "COMBINATION_COUNT", f"label {lab} count {k} exceeds remaining sites"
            )
        total *= math.comb(remaining, k)
        remaining -= k
    return total


def _subset_combo_count(n: int, k: int) -> int:
    if k < 0 or k > n:
        return 0
    return math.comb(n, k)


def _bounded_compositions(total: int, caps: list[int]):
    """All non-negative integer vectors summing to ``total`` with ``v_i <= caps[i]``."""
    n = len(caps)

    def rec(pos: int, remaining: int, prefix: list[int]):
        if pos == n:
            if remaining == 0:
                yield tuple(prefix)
            return
        cap = min(caps[pos], remaining)
        for value in range(cap + 1):
            prefix.append(value)
            yield from rec(pos + 1, remaining - value, prefix)
            prefix.pop()

    yield from rec(0, total, [])


def enumerate_class_skeleton(
    perms: np.ndarray,
    n_sites: int,
    label_counts: dict[int, int],
    class_of_site: np.ndarray,
    max_output: int = 0,
    variants_per_vector: int = 1,
) -> EnumResult:
    """Representatives per *class-occupancy vector* (coarse-grained set).

    For every distribution of each dopant count over the parent site classes,
    one deterministic structure is generated.  With ``variants_per_vector > 1``
    the function additionally emits up to that many distinct-orbit placements
    for the same class-occupancy vector (deterministic rotations of the
    intra-class filling order).  The raw and Burnside totals are unchanged;
    only the number of written representative structures increases.

    This is NOT a uniform/random sample and NOT a complete orbit enumeration.
    The report labels this clearly.
    """
    labels = sorted(
        [(int(lab), int(cnt)) for lab, cnt in label_counts.items() if lab != 0 and cnt > 0],
        key=lambda x: (-x[1], x[0]),
    )
    counts_all = {0: n_sites - sum(c for _, c in labels)}
    for lab, cnt in labels:
        counts_all[lab] = cnt
    raw_total = multinomial_count(n_sites, counts_all)
    unique_total = burnside_count(perms, n_sites, counts_all)

    class_ids = sorted(int(x) for x in set(int(v) for v in class_of_site))
    sizes = [int(np.sum(class_of_site == cid)) for cid in class_ids]

    vectors: list[tuple] = []

    def collect(pos: int, chosen: list[dict]) -> None:
        if pos == len(labels):
            totals = [
                sum(chosen[j][cid] for j in range(len(labels))) for cid in class_ids
            ]
            if all(0 <= t <= s for t, s in zip(totals, sizes)):
                vectors.append(
                    tuple(
                        tuple(chosen[j][cid] for cid in class_ids)
                        for j in range(len(labels))
                    )
                )
            return
        _label, cnt = labels[pos]
        for comp in _bounded_compositions(cnt, sizes):
            chosen.append(dict(zip(class_ids, comp)))
            collect(pos + 1, chosen)
            chosen.pop()

    collect(0, [])
    vectors.sort()
    vector_total = len(vectors)
    variants_per_vector = max(1, int(variants_per_vector))
    if variants_per_vector == 1 and max_output and vector_total > max_output:
        # Backwards-compatible behaviour: one structure per vector, cap vectors.
        vectors = vectors[:max_output]

    records: list[ConfigRecord] = []
    seen: set[str] = set()
    hist: Counter = Counter()
    attempts_per_vector = 1 if variants_per_vector == 1 else max(8, variants_per_vector * 4)
    for vec in vectors:
        if max_output and len(records) >= max_output:
            break
        added_for_vector = 0
        for attempt in range(attempts_per_vector):
            if max_output and len(records) >= max_output:
                break
            assignment = np.zeros(n_sites, dtype=np.int64)
            for class_pos, cid in enumerate(class_ids):
                sites = np.where(class_of_site == cid)[0]
                order = sites
                if attempt:
                    # Deterministic, reversible ways to place the same label
                    # blocks inside a site class: rotate, and occasionally
                    # reverse, instead of always taking the first sites.
                    shift = (attempt * (class_pos + 1) * 3) % len(sites)
                    order = np.roll(sites, shift)
                    if attempt % 3 == 2:
                        order = order[::-1]
                offset = 0
                for label_pos, (label, _counts) in enumerate(labels):
                    n = vec[label_pos][class_pos]
                    if n:
                        assignment[order[offset : offset + n]] = label
                        offset += n
            sig_bytes, sig_text, degeneracy = canonical_signature(assignment, perms)
            if sig_text in seen:
                continue
            seen.add(sig_text)
            hist[int(degeneracy)] += 1
            records.append(
                ConfigRecord(
                    index=len(records) + 1,
                    assignment=assignment,
                    degeneracy=int(degeneracy),
                    signature=sig_text,
                    signature_short=signature_short(sig_bytes),
                )
            )
            added_for_vector += 1
            if added_for_vector >= variants_per_vector:
                break
    return EnumResult(
        records=records,
        raw_total=int(raw_total),
        unique_total=int(unique_total),
        complete=False,
        truncated=True,
        degeneracy_hist=hist,
        sum_degeneracy=int(sum(r.degeneracy for r in records)),
        n_enumerated=len(records),
        label_counts=counts_all,
        max_subset_combinations_seen=0,
        subset_guard_bypassed=True,
        mode="class-skeleton",
        skeleton_variants=variants_per_vector,
    )


def enumerate_configurations(
    perms: np.ndarray,
    n_sites: int,
    label_counts: dict[int, int],
    max_output: int = 0,
    max_subset_combinations: int = 5_000_000,
    progress=None,
) -> EnumResult:
    """Enumerate one representative per symmetry orbit.

    ``label_counts`` maps label ids to multiplicities; label 0 is the host
    (Sr) label and need not be listed.  Each orbit is generated exactly once
    by a canonical-augmentation recursion over the stabiliser chain.
    """
    labels = sorted(
        [(lab, int(cnt)) for lab, cnt in label_counts.items() if lab != 0 and cnt > 0],
        key=lambda x: (-x[1], x[0]),
    )
    counts_all = {0: n_sites - sum(c for _, c in labels)}
    for lab, cnt in labels:
        counts_all[lab] = cnt

    raw_total = multinomial_count(n_sites, counts_all)
    unique_total = burnside_count(perms, n_sites, counts_all)

    records: list[ConfigRecord] = []
    seen_signatures: set[str] = set()
    deck: list[int] = []
    seen_degeneracies: Counter = Counter()
    max_subset_seen = 0
    guard_bypassed = False
    state = {"stop": False}

    assign = np.full(n_sites, -1, dtype=np.int64)

    def recurse(assign_now: np.ndarray, color_pos: int, subgroup: np.ndarray) -> None:
        nonlocal max_subset_seen, guard_bypassed
        if state["stop"]:
            return
        if color_pos == len(labels):
            final = assign_now.copy()
            final[final < 0] = 0
            sig_bytes, sig_text, degeneracy = canonical_signature(final, perms)
            if sig_text in seen_signatures:
                raise EnumerationError(
                    "SYMMETRY_REDUCTION",
                    "duplicate canonical signature generated - orbit enumeration "
                    "is inconsistent; refusing to write duplicate configurations",
                )
            seen_signatures.add(sig_text)
            index = len(records) + 1
            records.append(
                ConfigRecord(
                    index=index,
                    assignment=final,
                    degeneracy=int(degeneracy),
                    signature=sig_text,
                    signature_short=signature_short(sig_bytes),
                )
            )
            deck.append(int(degeneracy))
            seen_degeneracies[int(degeneracy)] += 1
            if progress is not None:
                progress(len(records), unique_total)
            if max_output and len(records) >= max_output:
                state["stop"] = True
            return

        label, count = labels[color_pos]
        unassigned = np.where(assign_now < 0)[0]
        combo_count = _subset_combo_count(len(unassigned), count)
        max_subset_seen = max(max_subset_seen, combo_count)
        if combo_count > max_subset_combinations:
            if max_output <= 0:
                raise EnumerationError(
                    "ENUMERATION_SCALE",
                    f"placing {count} x label {label} among {len(unassigned)} sites needs "
                    f"{combo_count:.3g} subset checks (> {max_subset_combinations:.3g}). "
                    "Reduce doping count / supercell, or raise --max-combinations only "
                    "for smaller counts.",
                )
            # Truncated mode: enumerate lazily and stop after max_output orbits.
            # This is safe because itertools.combinations is a lazy iterator and
            # the lexicographically smallest subset is always canonical, so the
            # first representatives are found after a small number of checks.
            guard_bypassed = True

        for subset in canonical_subsets(unassigned, count, subgroup):
            if state["stop"]:
                return
            new_assign = assign_now.copy()
            new_assign[subset] = label
            new_subgroup = stabilizer_of_subset(subgroup, subset)
            recurse(new_assign, color_pos + 1, new_subgroup)

    recurse(assign, 0, perms)

    sum_degeneracy = int(sum(deck))
    complete = not state["stop"]
    return EnumResult(
        records=records,
        raw_total=int(raw_total),
        unique_total=int(unique_total),
        complete=bool(complete and len(records) == unique_total),
        truncated=bool(not complete),
        degeneracy_hist=seen_degeneracies,
        sum_degeneracy=sum_degeneracy,
        n_enumerated=len(records),
        label_counts=counts_all,
        max_subset_combinations_seen=int(max_subset_seen),
        subset_guard_bypassed=guard_bypassed,
    )
