"""Reader/writer for Materials Studio ``.xsd`` files.

Only the documented MS XML container is used; no Materials Studio
installation, COM server or GUI is required.

Format notes discovered from real MS 23.1 files
------------------------------------------------
* Space-group operators are stored as 16 comma separated numbers per
  operator, i.e. a **3x4 row-major affine matrix** ``[r11 r12 r13 t1
  r21 r22 r23 t2 r31 r32 r33 t3]``; operators are separated by ``:``.
* Integer coordinates equal to zero are omitted by MS; a missing ``XYZ``
  attribute therefore means ``(0, 0, 0)``.
* An ``Atom3d`` with an ``ImageOf`` attribute is a symmetry image and must
  not be read as an independent atom.  Atoms without ``ImageOf`` are the
  asymmetric-unit atoms (or the full cell when the group is P1).
* Lattice vectors are ``AVector`` / ``BVector`` / ``CVector`` attributes on
  ``SpaceGroup`` (older files may use ``VectorA`` children).
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

import numpy as np

from .geometry import pbc_distances
from ._xsd_props import PROPERTIES

_ELEMENT_RE = re.compile(r"^([A-Z][a-z]?)")
_IDENTITY_34 = "1,0,0,0,0,1,0,0,0,0,1,0"


class XsdError(ValueError):
    """Raised when an .xsd file cannot be parsed into a crystal structure."""


@dataclass
class XsdData:
    lattice: np.ndarray                      # (3, 3), rows = a, b, c
    elements: list[str]
    frac: np.ndarray                         # (N, 3)
    source: str = ""
    spacegroup_name: str | None = None
    it_number: int | None = None
    n_asymmetric_atoms: int = 0
    expanded_from_asymmetric: bool = False
    n_operators: int = 0
    warnings: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# parsing helpers
# ---------------------------------------------------------------------------
def _parse_float_list(text: str) -> list[float]:
    return [float(x) for x in text.replace(" ", "").split(",") if x != ""]


def _parse_affine_34(text: str) -> tuple[np.ndarray, np.ndarray]:
    vals = _parse_float_list(text)
    if len(vals) != 12:
        raise XsdError(
            f"symmetry operator must contain 12 numbers (3x4 affine), got {len(vals)}"
        )
    rot = np.array(
        [[vals[0], vals[1], vals[2]],
         [vals[4], vals[5], vals[6]],
         [vals[8], vals[9], vals[10]]],
        dtype=float,
    )
    trans = np.array([vals[3], vals[7], vals[11]], dtype=float)
    return rot, trans


def _parse_vector_attr(text: str) -> np.ndarray:
    vals = _parse_float_list(text)
    if len(vals) != 3:
        raise XsdError(f"lattice vector must contain 3 numbers, got {len(vals)}")
    return np.array(vals, dtype=float)


def _read_lattice(spacegroup: ET.Element) -> np.ndarray:
    # modern MS: AVector / BVector / CVector attributes on <SpaceGroup>
    if spacegroup.get("AVector"):
        rows = [
            _parse_vector_attr(spacegroup.get("AVector")),
            _parse_vector_attr(spacegroup.get("BVector") or ""),
            _parse_vector_attr(spacegroup.get("CVector") or ""),
        ]
        return np.array(rows, dtype=float)
    # older / alternative: VectorA children with X, Y, Z attributes
    vectors = {}
    for tag in ("VectorA", "VectorB", "VectorC"):
        el = spacegroup.find(f".//{tag}")
        if el is not None:
            vectors[tag] = np.array(
                [float(el.get("X", 0.0)), float(el.get("Y", 0.0)), float(el.get("Z", 0.0))]
            )
    if len(vectors) == 3:
        return np.array([vectors["VectorA"], vectors["VectorB"], vectors["VectorC"]])
    raise XsdError(
        "no lattice vectors found (expected AVector/BVector/CVector on SpaceGroup "
        "or VectorA/VectorB/VectorC children)"
    )


def _element_of(atom: ET.Element) -> str:
    comp = atom.get("Components")
    if comp:
        m = _ELEMENT_RE.match(comp.strip())
        if m:
            return m.group(1)
        return comp.strip()
    name = atom.get("Name") or ""
    m = _ELEMENT_RE.match(name.strip())
    if m:
        return m.group(1)
    raise XsdError(f"cannot determine element of Atom3d ID={atom.get('ID')!r}")


def _parse_xyz(atom: ET.Element) -> np.ndarray:
    xyz = atom.get("XYZ")
    if xyz is None:          # MS omits XYZ when it is exactly (0, 0, 0)
        return np.zeros(3)
    vals = _parse_float_list(xyz)
    if len(vals) != 3:
        raise XsdError(f"bad XYZ {xyz!r} for Atom3d ID={atom.get('ID')!r}")
    return np.array(vals, dtype=float)


def _dedupe_atoms(
    elements: list[str], frac: np.ndarray, lattice: np.ndarray, tol: float = 1e-3
) -> tuple[list[str], np.ndarray, int]:
    """Remove crystallographically duplicate positions (minimum image)."""
    keep_el: list[str] = []
    keep_frac: list[np.ndarray] = []
    n_removed = 0
    for el, f in zip(elements, frac):
        f = f - np.floor(f)
        if keep_el:
            same = [i for i, e in enumerate(keep_el) if e == el]
            if same:
                dist = pbc_distances(
                    f, np.array([keep_frac[i] for i in same]), lattice
                )[0]
                if dist.min() < tol:
                    n_removed += 1
                    continue
        keep_el.append(el)
        keep_frac.append(f)
    return keep_el, np.array(keep_frac).reshape(-1, 3), n_removed


def read_xsd(path) -> XsdData:
    """Parse an MS ``.xsd`` file into a full (symmetry expanded) crystal.

    The function never requires the xsd to be P1: if the file only stores an
    asymmetric unit plus a space group, the group operators stored in the file
    are applied here.  If no operators are available the atoms are taken as a
    full cell (this is exactly the "convert to P1, let spglib find symmetry"
    fallback performed later by the pipeline).
    """
    path = str(path)
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError as exc:
        raise XsdError(f"XML parse error in {path}: {exc}") from exc

    ss = root.find(".//SymmetrySystem")
    if ss is None:
        raise XsdError(
            f"{path}: no <SymmetrySystem> element - is this a periodic 3D .xsd?"
        )

    spacegroup = None
    for el in ss.iter():
        if el.tag in ("SpaceGroup", "SymmetryDefinition"):
            if el.get("Operators") or el.get("AVector") or el.tag == "SpaceGroup":
                spacegroup = el
                break
    if spacegroup is None:
        raise XsdError(f"{path}: no <SpaceGroup>/<SymmetryDefinition> element")

    lattice = _read_lattice(spacegroup)
    if abs(np.linalg.det(lattice)) < 1e-8:
        raise XsdError(f"{path}: singular lattice (det = {np.linalg.det(lattice):.3g})")

    group_name = spacegroup.get("Name") or spacegroup.get("GroupName") or ""
    it_number = None
    if spacegroup.get("ITNumber"):
        try:
            it_number = int(spacegroup.get("ITNumber"))
        except ValueError:
            it_number = None

    ops: list[tuple[np.ndarray, np.ndarray]] = []
    if spacegroup.get("Operators"):
        for item in spacegroup.get("Operators").split(":"):
            if item.strip():
                ops.append(_parse_affine_34(item))

    asym_elements: list[str] = []
    asym_frac: list[np.ndarray] = []
    for atom in ss.iter("Atom3d"):
        if atom.get("ImageOf"):
            continue                       # symmetry image, not an independent atom
        if not (atom.get("Components") or atom.get("Name")):
            continue
        asym_elements.append(_element_of(atom))
        asym_frac.append(_parse_xyz(atom))

    if not asym_elements:
        raise XsdError(f"{path}: no atoms found (Atom3d without ImageOf)")

    # Expand the asymmetric unit when a non-P1 group with operators is present.
    is_p1 = group_name.replace(" ", "").upper() in ("P1", "") or it_number == 1
    warnings: list[str] = []
    expanded = False
    if ops and not is_p1:
        el_all: list[str] = []
        f_all: list[np.ndarray] = []
        for el, f in zip(asym_elements, asym_frac):
            for rot, trans in ops:
                el_all.append(el)
                f_all.append((rot @ f + trans) % 1.0)
        elements, frac, n_removed = _dedupe_atoms(el_all, np.array(f_all), lattice)
        expanded = True
    else:
        elements = list(asym_elements)
        frac = np.array(asym_frac, dtype=float)
        frac = frac - np.floor(frac)
        if not ops:
            warnings.append(
                "no symmetry operators stored in the xsd; atoms were treated as a "
                "full cell and symmetry will be re-derived with spglib"
            )
        n_removed = 0
        # for a P1/full-cell input duplicated atoms indicate a broken file
        if len(elements) > 1:
            _, _, n_dup = _dedupe_atoms(elements, frac, lattice, tol=1e-4)
            if n_dup:
                raise XsdError(
                    f"{path}: {n_dup} overlapping atom(s) in a P1/full-cell xsd; "
                    "the file is inconsistent"
                )

    return XsdData(
        lattice=lattice,
        elements=elements,
        frac=frac,
        source=path,
        spacegroup_name=group_name or None,
        it_number=it_number,
        n_asymmetric_atoms=len(asym_elements),
        expanded_from_asymmetric=expanded,
        n_operators=len(ops),
        warnings=warnings,
    )


# ---------------------------------------------------------------------------
# writer (P1 supercell, the format actually needed for the output structures)
# ---------------------------------------------------------------------------
def _fmt(x: float, nd: int = 8) -> str:
    s = f"{x:.{nd}f}".rstrip("0").rstrip(".")
    if s in ("-0", ""):
        s = "0"
    return s


def _vec3(v: np.ndarray) -> str:
    return ",".join(_fmt(float(x)) for x in v)


def _xml_escape(text: str) -> str:
    return (
        str(text)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def _write_xsd_template(
    path,
    name: str,
    lattice: np.ndarray,
    elements: list[str],
    frac: np.ndarray,
    operators: str,
    group_name: str,
    it_number: int,
    long_name: str,
    schoenflies: str,
    crystal_system: str,
    point_class: str,
    n_images: int,
) -> None:
    n = len(elements)
    if n == 0:
        raise XsdError("cannot write an empty structure")

    ids_atoms = list(range(4, 4 + n))
    sg_id = 4 + n
    ms_id = 5 + n
    mf_id = 6 + n
    im_id = 7 + n
    rec_id = 8 + n
    ann_id = 9 + n

    children = ",".join(str(i) for i in ids_atoms + [sg_id])
    mapped = ",".join(str(i) for i in ids_atoms)

    out: list[str] = []
    out.append('<?xml version="1.0" encoding="latin1"?>')
    out.append("<!DOCTYPE XSD []>")
    out.append('<XSD Version="23.1" WrittenBy="Materials Studio 23.1">')
    out.append(
        f'\t<AtomisticTreeRoot ID="1" NumProperties="63" NumChildren="1" '
        f'Name="{_xml_escape(name)}">'
    )
    for pname, defined_on, ptype in PROPERTIES:
        out.append(
            f'\t\t<Property Name="{pname}" DefinedOn="{defined_on}" Type="{ptype}"/>'
        )
    out.append(
        f'\t\t<SymmetrySystem ID="2" Mapping="3" Children="{children}" '
        f'Normalized="1" Name="{_xml_escape(name)}" OverspecificationTolerance="0.05">'
    )
    out.append(
        f'\t\t\t<MappingSet ID="{ms_id}" SymmetryDefinition="{sg_id}" ActiveSystem="2" '
        f'NumFamilies="1" OwnsTotalConstraintMapping="1" TotalConstraintMapping="3">'
    )
    out.append(f'\t\t\t\t<MappingFamily ID="{mf_id}" NumImageMappings="0">')
    out.append(
        f'\t\t\t\t\t<IdentityMapping ID="{im_id}" Element="{_IDENTITY_34}" '
        f'Constraint="{_IDENTITY_34}" MappedObjects="{mapped}" '
        f'DefectObjects="{sg_id},{rec_id},{ann_id}" NumImages="{n_images}" '
        f'NumDefects="3">'
    )
    for idx, (el, f) in enumerate(zip(elements, frac)):
        # Materials Studio shows element-symbol labels when an
        # AnnotationProperty with Values="ElementSymbol" is attached to the
        # atom.  Add one for every atom (the same effect as selecting
        # Label -> ElementSymbol in the Materials Studio label dialog).
        label_id = ann_id + 1 + idx
        out.append(
            f'\t\t\t\t\t\t<Atom3d ID="{ids_atoms[idx]}" Mapping="{im_id}" Parent="2" '
            f'Children="{label_id}" '
            f'Name="{_xml_escape(el)}{idx + 1}" DisplayStyle="Ball and Stick" '
            f'XYZ="{_vec3(f)}" TemperatureType="Isotropic" '
            f'AnisotropicTemperature="0,0,0,0,0,0,0,0,0" Components="{_xml_escape(el)}"/>'
        )
    out.append(
        f'\t\t\t\t\t\t<SpaceGroup ID="{sg_id}" Parent="2" Children="{rec_id}" '
        f'DisplayStyle="Solid" AVector="{_vec3(lattice[0])}" '
        f'BVector="{_vec3(lattice[1])}" CVector="{_vec3(lattice[2])}" '
        f'Color="255,255,255,255" OrientationBase="C along Z, B in YZ plane" '
        f'Centering="3D Primitive-Centered" Lattice="{crystal_system}" '
        f'GroupName="{_xml_escape(group_name)}" Operators="{operators}" '
        f'DisplayRange="0,1,0,1,0,1" LineThickness="2" CylinderRadius="0.2" '
        f'LabelAxes="1" ActiveSystem="2" ITNumber="{it_number}" '
        f'LongName="{_xml_escape(long_name)}" Qualifier="Origin-1" '
        f'SchoenfliesName="{schoenflies}" System="{crystal_system}" Class="{point_class}"/>'
    )
    out.append(f'\t\t\t\t\t\t<ReciprocalLattice3D ID="{rec_id}" Parent="{sg_id}" Visible="0"/>')
    out.append(
        f'\t\t\t\t\t\t<AnnotationProperty ID="{ann_id}" Parent="4" DisplayStyle="Annotation" '
        f'Color="255,255,255,255" Values="ElementName" CustomText="" Movable="1"/>'
    )
    for idx, atom_id in enumerate(ids_atoms):
        label_id = ann_id + 1 + idx
        out.append(
            f'\t\t\t\t\t\t<AnnotationProperty ID="{label_id}" Parent="{atom_id}" '
            f'DisplayStyle="Annotation" Color="255,255,255,255" '
            f'Values="ElementSymbol" CustomText="" Movable="1"/>'
        )
    out.append("\t\t\t\t\t</IdentityMapping>")
    out.append("\t\t\t\t\t<MappingRepairs NumRepairs=\"0\"/>")
    out.append("\t\t\t\t</MappingFamily>")
    out.append(
        f'\t\t\t\t<InfiniteMapping ID="3" Element="{_IDENTITY_34}" MappedObjects="2"/>'
    )
    out.append("\t\t\t</MappingSet>")
    out.append("\t\t</SymmetrySystem>")
    out.append("\t</AtomisticTreeRoot>")
    out.append("</XSD>")

    with open(path, "w", encoding="latin1", newline="\n") as fh:
        fh.write("\n".join(out) + "\n")


def write_xsd_p1(path, lattice, elements, frac, name: str = "structure") -> None:
    """Write a P1 (explicitly expanded) MS .xsd file."""
    _write_xsd_template(
        path=path,
        name=name,
        lattice=np.asarray(lattice, dtype=float),
        elements=[str(e) for e in elements],
        frac=np.asarray(frac, dtype=float),
        operators=_IDENTITY_34,
        group_name="P1",
        it_number=1,
        long_name="P 1",
        schoenflies="C1-1",
        crystal_system="3D Triclinic",
        point_class="1",
        n_images=len(elements),
    )


def write_xsd_asymmetric(
    path,
    lattice,
    elements,
    frac,
    spacegroup_name: str,
    it_number: int,
    operators: list[tuple[np.ndarray, np.ndarray]],
    name: str = "structure",
) -> None:
    """Write an xsd that stores only the asymmetric unit + group operators.

    Used by the test-fixture generator to exercise asymmetric-unit expansion.
    Materials Studio regenerates the images from the operators.
    """
    ops_text = ":".join(
        ",".join(
            _fmt(float(v))
            for v in [
                rot[0, 0], rot[0, 1], rot[0, 2], trans[0],
                rot[1, 0], rot[1, 1], rot[1, 2], trans[1],
                rot[2, 0], rot[2, 1], rot[2, 2], trans[2],
            ]
        )
        for rot, trans in operators
    )
    _write_xsd_template(
        path=path,
        name=name,
        lattice=np.asarray(lattice, dtype=float),
        elements=[str(e) for e in elements],
        frac=np.asarray(frac, dtype=float),
        operators=ops_text,
        group_name=spacegroup_name,
        it_number=int(it_number),
        long_name="P 4/N 21/C 2/C" if it_number == 130 else spacegroup_name,
        schoenflies="D4H-8" if it_number == 130 else "C1-1",
        crystal_system="3D Tetragonal" if it_number == 130 else "3D Triclinic",
        point_class="4/m m m" if it_number == 130 else "1",
        n_images=len(elements),
    )
