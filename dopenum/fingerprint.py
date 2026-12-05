"""Per-configuration fingerprint calculation.

The fingerprint is a computable proxy for "different local structure":
remaining space group, occupation counts per parent Sr site class,
dopant-dopant minimum periodic distances, dopant coordination numbers /
mean bond lengths, normalised formula and net effective charge.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass

import numpy as np

from .geometry import coordination, min_pair_distance, min_pair_distance_excluding_self


@dataclass
class ConfigMetrics:
    values: dict
    fingerprint: tuple


def normalized_formula(element_counts: dict[str, float], n_fu: int, vacancy: int = 0) -> str:
    """Formula per host formula unit, ASCII, vacancy written as ``Va``."""
    order = [
        "Sr", "Ba", "Y", "La", "Ce", "Pr", "Nd", "Sm", "Eu", "Gd", "Tb", "Dy",
        "Ho", "Er", "Tm", "Yb", "Lu", "Li", "Na", "K", "Ca", "Mg", "Al", "Ga",
        "In", "Si", "B", "O", "N", "F", "Cl",
    ]
    counts = dict(element_counts)
    if vacancy:
        counts["Va"] = counts.get("Va", 0) + vacancy
    keys = sorted(counts, key=lambda k: (order.index(k) if k in order else 50, k))
    parts = []
    for key in keys:
        value = counts[key] / n_fu
        if abs(value) < 1e-12:
            continue
        if abs(value - 1.0) < 5e-5:
            parts.append(key)
        else:
            txt = f"{value:.4f}".rstrip("0").rstrip(".")
            parts.append(f"{key}{txt}")
    return "".join(parts)


def _round_or_none(value, nd=3):
    if value is None:
        return None
    return round(float(value), nd)


def compute_metrics(
    *,
    crystal,
    sr_sites: list[int],
    assignment: np.ndarray,
    label_elements: dict[int, str | None],
    vacancy_label: int | None,
    classes,
    class_of_site: np.ndarray,
    plan,
    n_fu: int,
    symprec: float,
    cn_cutoff: float,
    geometry_only: bool = False,
    sub_element: str = "Sr",
) -> ConfigMetrics:
    """Compute all fingerprint columns for one configuration."""
    import spglib

    from .classify import symprec_cell
    from pymatgen.core import Element

    n_sr = len(sr_sites)
    supercell_counts = Counter(crystal.elements)
    o_idx = crystal.indices_of("O")
    o_frac = crystal.frac[o_idx] if o_idx else np.zeros((0, 3))
    lattice = crystal.lattice

    labels_present = Counter(int(x) for x in assignment)
    n_vac = int(labels_present.get(vacancy_label, 0)) if vacancy_label is not None else 0

    # -- net effective charge (independent re-check) -----------------------
    z_host = int(plan.host_valence)
    q = {}
    for spec in plan.dopants:
        q[spec.element] = spec.effective_charge(z_host)
    if plan.compensator:
        q[plan.compensator] = int(plan.compensator_valence) - z_host if plan.compensator_valence is not None else 0
    net = 0
    for lab, el in label_elements.items():
        if lab == 0 or el is None:
            continue
        n = int(labels_present.get(lab, 0))
        net += q.get(el, 0) * n
    net -= z_host * n_vac
    if net != 0 and not geometry_only:
        raise AssertionError(
            f"internal charge check failed for configuration: net={net} "
            f"(expected {plan.net_charge})"
        )

    # -- remaining space group of the doped supercell ----------------------
    species: list[str] = []
    fracs: list[np.ndarray] = []
    sr_lookup = {int(site): pos for pos, site in enumerate(sr_sites)}
    dopant_fracs: dict[str, list[np.ndarray]] = defaultdict(list)
    label_fracs: dict[int, list[np.ndarray]] = defaultdict(list)
    for atom_i, (el, f) in enumerate(zip(crystal.elements, crystal.frac)):
        pos = sr_lookup.get(atom_i)
        if pos is None:
            species.append(el)
            fracs.append(f)
            continue
        lab = int(assignment[pos])
        if vacancy_label is not None and lab == vacancy_label:
            label_fracs[lab].append(f)
            continue
        new_el = label_elements.get(lab, sub_element)
        species.append(new_el)
        fracs.append(f)
        if lab != 0:
            label_fracs[lab].append(f)
        if new_el != sub_element:
            dopant_fracs[new_el].append(f)

    frac_arr = np.array(fracs, dtype=float).reshape(-1, 3)
    numbers = [Element(el).Z for el in species]
    try:
        dataset = spglib.get_symmetry_dataset(
            (lattice, frac_arr, numbers), symprec=symprec
        )
        if dataset is None:
            sg_number, sg_symbol = 1, "P1"
        else:
            sg_number, sg_symbol = int(dataset.number), str(dataset.international)
    except Exception:
        sg_number, sg_symbol = 1, "P1"

    # -- occupation counts per parent Sr class -----------------------------
    label_order = sorted(label_elements)
    class_vectors: dict[int, np.ndarray] = {}
    for cls in classes:
        vec = np.zeros(len(label_order), dtype=int)
        for pos, site in enumerate(sr_sites):
            if int(class_of_site[pos]) != cls.class_id:
                continue
            lab = int(assignment[pos])
            vec[label_order.index(lab)] += 1
        class_vectors[cls.class_id] = vec
    occ_parts = []
    for lab in label_order:
        el = label_elements[lab] or "Va"
        vals = [int(class_vectors[c.class_id][label_order.index(lab)]) for c in classes]
        occ_parts.append(f"{el}[{','.join(str(v) for v in vals)}]")
    occupancy_by_class = ";".join(occ_parts)
    class_fingerprint = tuple(
        tuple(int(x) for x in class_vectors[c.class_id]) for c in classes
    )

    # -- dopant / defect pair minimum periodic distances -------------------
    pair_distances: dict[str, float | None] = {}
    label_names = {
        lab: (label_elements.get(lab) or "Va")
        for lab, fr in label_fracs.items()
        if fr
    }
    pair_labels = sorted(label_names)
    for i, lab_a in enumerate(pair_labels):
        for lab_b in pair_labels[i:]:
            el_a, el_b = label_names[lab_a], label_names[lab_b]
            fa = np.array(label_fracs[lab_a])
            fb = np.array(label_fracs[lab_b])
            if lab_a == lab_b:
                if len(fa) < 2:
                    continue
                value = min_pair_distance_excluding_self(fa, lattice)
            else:
                value = min_pair_distance(fa, fb, lattice)
            key = f"{el_a}-{el_b}"
            pair_distances[key] = _round_or_none(value)

    # -- full defect-cluster geometry (distances + orientation vs lattice) --
    defect_sites: list[np.ndarray] = []
    for lab in sorted(label_fracs):
        for f in label_fracs[lab]:
            defect_sites.append(np.asarray(f, dtype=float))
    lattice_lengths = np.linalg.norm(lattice, axis=1)
    cluster_geometry: list[tuple] = []
    for i in range(len(defect_sites)):
        for j in range(i + 1, len(defect_sites)):
            delta = defect_sites[j] - defect_sites[i]
            delta -= np.round(delta)
            cart = delta @ lattice
            d = float(np.linalg.norm(cart))
            if d < 1e-8:
                continue
            cosines = tuple(
                round(abs(float(np.dot(cart, axis))) / (d * lattice_lengths[k]), 2)
                for k, axis in enumerate(lattice)
            )
            cluster_geometry.append((round(d, 3),) + cosines)
    cluster_geometry.sort()
    defect_geometry = ";".join(
        f"{g[0]:.3f}(" + ",".join(f"{c:.2f}" for c in g[1:]) + ")"
        for g in cluster_geometry
    )

    # -- CN / mean bond length of dopants ----------------------------------
    cn_mean: dict[str, float | None] = {}
    bond_mean: dict[str, float | None] = {}
    for el, frs in dopant_fracs.items():
        if not frs:
            continue
        cns, means = [], []
        for f in frs:
            cn, dists = coordination(f, o_frac, lattice, cn_cutoff)
            cns.append(cn)
            if dists:
                means.append(float(np.mean(dists)))
        cn_mean[el] = round(float(np.mean(cns)), 3) if cns else None
        bond_mean[el] = round(float(np.mean(means)), 4) if means else None

    # -- formula and concentrations ----------------------------------------
    element_counts = Counter(species)
    element_counts["Va"] = n_vac
    formula_norm = normalized_formula(dict(element_counts), n_fu, vacancy=0)

    actual_atpct: dict[str, float] = {}
    delta_atpct: dict[str, float | None] = {}
    for lab, el in label_elements.items():
        if lab == 0 or el is None:
            continue
        n = int(labels_present.get(lab, 0))
        actual = n / n_sr * 100.0
        actual_atpct[el] = actual
        target = plan.targets_atpct.get(el)
        delta_atpct[el] = (actual - target) if target is not None else None

    values = {
        "n_sub_sites": int(n_sr),
        "spacegroup_remaining": sg_symbol,
        "spacegroup_remaining_number": sg_number,
        "occupancy_by_class": occupancy_by_class,
        "defect_geometry": defect_geometry,
        "formula_norm": formula_norm,
        "net_charge": int(net),
        "n_vacancies": int(n_vac),
        "n_atoms_total": len(species),
        "cn": cn_mean,
        "mean_bond": bond_mean,
        "actual_atpct": actual_atpct,
        "delta_atpct": delta_atpct,
        "pair_distances": pair_distances,
    }
    fingerprint = (
        sg_number,
        class_fingerprint,
        tuple(cluster_geometry),
        tuple(sorted((k, round(v, 2) if v is not None else None) for k, v in pair_distances.items())),
        tuple(sorted((k, round(v, 3) if v is not None else None) for k, v in cn_mean.items())),
        tuple(sorted((k, round(v, 3) if v is not None else None) for k, v in bond_mean.items())),
        formula_norm,
        int(net),
    )
    return ConfigMetrics(values=values, fingerprint=fingerprint)
