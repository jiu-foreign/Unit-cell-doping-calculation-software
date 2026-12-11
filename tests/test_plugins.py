"""Cell-plugin framework tests: discovery, matching, YAG/Sr3SiO5 contracts."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dopenum.classify import coordination_table, spglib_dataset  # noqa: E402
from dopenum.model import read_structure, reduced_ratio  # noqa: E402
from dopenum.plugins import discover_plugins, match_plugin  # noqa: E402

YAG = ROOT / "plugins" / "yag" / "host.cif"
SR = ROOT / "plugins" / "sr3sio5" / "host.cif"
SYNTH = ROOT / "examples" / "input_synthetic"


def run_engine(*args: str, timeout: int = 120):
    proc = subprocess.run(
        [sys.executable, str(ROOT / "run_enum.py"), *args],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )
    return proc


def summary_of(out_dir: Path) -> dict:
    return json.loads((out_dir / "summary.json").read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# discovery / contract
# ---------------------------------------------------------------------------
def test_builtin_plugins_discovered():
    plugins = discover_plugins(refresh=True)
    assert {"sr3sio5", "yag"} <= set(plugins)
    sr = plugins["sr3sio5"]
    yag = plugins["yag"]
    assert sr.element == "Sr" and sr.host_elements == {"Sr", "Si", "O"}
    assert yag.element == "Y" and yag.host_elements == {"Y", "Al", "O"}
    assert sr.default_compensation == "vacancy"
    assert yag.default_compensation == "none"


def test_plugin_hosts_match_manifests():
    for path in (SR, YAG):
        crystal = read_structure(str(path))
        plugin = match_plugin(crystal)
        assert plugin.path in (SR.parent, YAG.parent)
        counts = dict(crystal.counts())
        assert reduced_ratio(counts) == plugin.ratio
        assert len(plugin.host.elements) == len(crystal.elements)


def test_yag_site_classification():
    crystal = read_structure(str(YAG))
    classes, site_class, info = coordination_table(crystal, cutoff=2.80, element="Y", label="Y")
    assert len(classes) == 1
    assert classes[0].wyckoff == "c"
    assert classes[0].multiplicity == 24
    assert classes[0].cn == 8
    assert 2.2 < classes[0].mean_bond < 2.6
    assert info["spglib_number"] == 230
    assert info["spglib_symbol"] == "Ia-3d"


def test_auto_matching():
    yag_plugin = match_plugin(read_structure(str(YAG)))
    assert yag_plugin.id == "yag"
    sr_plugin = match_plugin(read_structure(str(SYNTH / "Sr3SiO5_synthetic.xsd")))
    assert sr_plugin.id == "sr3sio5"


# ---------------------------------------------------------------------------
# CLI end-to-end for YAG
# ---------------------------------------------------------------------------
def test_list_plugins_cli():
    proc = run_engine("--list-plugins")
    assert proc.returncode == 0, proc.stderr[-1000:]
    assert "sr3sio5" in proc.stdout and "yag" in proc.stdout


def test_yag_ce1_cli(tmp_path):
    out = tmp_path / "yag_ce1"
    proc = run_engine(
        "--structure", str(YAG), "--supercell", "1", "1", "1",
        "--dopant", "Ce3+=1", "--compensation", "none",
        "--out", str(out), "--overwrite", "--formats", "cif",
    )
    assert proc.returncode == 0, proc.stderr[-2000:]
    summary = summary_of(out)
    assert summary["plugin"]["id"] == "yag"
    assert summary["input"]["substitution_element"] == "Y"
    assert summary["input"]["n_sub_supercell"] == 24
    assert summary["input"]["host"] == "Y3Al5O12"
    assert summary["doping"]["net_charge"] == 0
    stats = summary["stats"]
    assert stats["raw_combinations"] == 24
    assert stats["unique_configurations"] == 1
    assert stats["output_rows"] == 1
    row = summary["configs"][0]
    from pymatgen.core import Structure

    st = Structure.from_file(str(out / row["files"][0]))
    assert len(st) == 160
    report = (out / "report.md").read_text(encoding="utf-8")
    assert report.startswith("# YAG")
    assert "Y-O 配位" in report
    assert "母体 Sr 位点分型" not in report


def test_yag_ce2_cli_all_orbits(tmp_path):
    out = tmp_path / "yag_ce2"
    proc = run_engine(
        "--structure", str(YAG), "--dopant", "Ce3+=2", "--compensation", "none",
        "--out", str(out), "--overwrite", "--formats", "cif",
    )
    assert proc.returncode == 0, proc.stderr[-2000:]
    summary = summary_of(out)
    stats = summary["stats"]
    assert stats["raw_combinations"] == 276
    assert stats["unique_configurations"] == 8
    assert stats["output_rows"] == 8
    sigs = [c["signature_short"] for c in summary["configs"]]
    assert len(set(sigs)) == 8


def test_yag_aliovalent_rejected_without_geometry_only(tmp_path):
    out = tmp_path / "yag_ba"
    proc = run_engine(
        "--structure", str(YAG), "--dopant", "Ba2+=1",
        "--out", str(out), "--overwrite",
    )
    assert proc.returncode == 2
    summary = summary_of(out)
    assert summary["status"] == "error"
    assert summary["error"]["code"] == "CHARGE_NONNEUTRAL"


def test_explicit_plugin_mismatch_rejected(tmp_path):
    out = tmp_path / "mismatch"
    proc = run_engine(
        "--structure", str(YAG), "--plugin", "sr3sio5", "--dopant", "Ce3+=1",
        "--out", str(out), "--overwrite",
    )
    assert proc.returncode == 2
    summary = summary_of(out)
    assert summary["status"] == "error"
    assert summary["error"]["code"] in {"EXTRA_ELEMENTS", "STOICHIOMETRY", "HOST_CLASSES"}

# ---------------------------------------------------------------------------
# concentration-driven automatic supercell mode
# ---------------------------------------------------------------------------
def test_auto_supercell_cli_sr(tmp_path):
    out = tmp_path / "auto_sr"
    proc = run_engine(
        "--structure", str(SYNTH), "--dopant", "Eu3+=6.25at%",
        "--out", str(out), "--overwrite", "--formats", "cif",
    )
    assert proc.returncode == 0, proc.stderr[-2000:]
    summary = summary_of(out)
    assert summary["input"]["supercell_mode"] == "auto"
    assert summary["input"]["supercell"] == [2, 2, 2]
    selection = summary["supercell_selection"]
    assert selection["mode"] == "auto"
    chosen = selection["chosen"]
    assert chosen["n_sub_sites"] == 96
    assert chosen["counts"]["Eu"] == 6
    assert chosen["actual_atpct"]["Eu"] == 6.25
    assert chosen["max_error_atpct"] == 0.0
    report = (out / "report.md").read_text(encoding="utf-8")
    assert "超胞自动选择" in report and "选定超胞: 2 × 2 × 2" in report


def test_manual_supercell_mode_unchanged(tmp_path):
    out = tmp_path / "manual"
    proc = run_engine(
        "--structure", str(SYNTH), "--supercell", "1", "1", "1",
        "--dopant", "Eu3+=2", "--out", str(out), "--overwrite", "--formats", "cif",
    )
    assert proc.returncode == 0, proc.stderr[-1000:]
    summary = summary_of(out)
    assert summary["input"]["supercell_mode"] == "manual"
    assert summary["input"]["supercell"] == [1, 1, 1]
    assert summary["supercell_selection"]["mode"] == "manual"


def test_auto_supercell_conflict(tmp_path):
    out = tmp_path / "conflict"
    proc = run_engine(
        "--structure", str(SYNTH), "--supercell", "1", "1", "1",
        "--auto-supercell", "--dopant", "Eu3+=6.25at%",
        "--out", str(out), "--overwrite",
    )
    assert proc.returncode == 2
    assert summary_of(out)["error"]["code"] == "AUTOCELL_CONFLICT"


def test_auto_supercell_requires_concentration(tmp_path):
    out = tmp_path / "noconc"
    proc = run_engine(
        "--structure", str(SYNTH), "--auto-supercell", "--dopant", "Eu3+=2",
        "--out", str(out), "--overwrite",
    )
    assert proc.returncode == 2
    assert summary_of(out)["error"]["code"] == "AUTOCELL_NO_CONCENTRATION"

def test_xsd_embeds_element_symbol_labels(tmp_path):
    """Materials Studio must open the XSD with ElementSymbol labels attached."""
    import xml.etree.ElementTree as ET

    out = tmp_path / "yag_labels"
    proc = run_engine(
        "--structure", str(YAG), "--supercell", "1", "1", "1",
        "--dopant", "Ce3+=1", "--compensation", "none",
        "--out", str(out), "--overwrite", "--formats", "xsd",
    )
    assert proc.returncode == 0, proc.stderr[-2000:]
    summary = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    xsd = out / summary["configs"][0]["files"][0]
    assert xsd.suffix == ".xsd" and xsd.is_file()

    root = ET.parse(xsd).getroot()
    atoms = {a.get("ID"): a for a in root.iter("Atom3d")}
    annotations = list(root.iter("AnnotationProperty"))
    by_parent = {}
    for ann in annotations:
        by_parent.setdefault(ann.get("Parent"), []).append(ann)

    assert atoms
    assert len(annotations) == len(atoms) + 1  # one extra ElementName label
    assert any(a.get("Values") == "ElementSymbol" for a in annotations)
    for atom_id, atom in atoms.items():
        child = atom.get("Children")
        assert child is not None, atom_id
        labels = by_parent.get(atom_id, [])
        assert any(a.get("ID") == child and a.get("Values") == "ElementSymbol"
                   for a in labels), (atom_id, child, labels)

    ce_atoms = [a for a in atoms.values() if a.get("Components") == "Ce"]
    assert ce_atoms, "Ce dopant atoms missing"
    for atom in ce_atoms:
        labels = by_parent.get(atom.get("ID"), [])
        assert any(a.get("Values") == "ElementSymbol" for a in labels)
