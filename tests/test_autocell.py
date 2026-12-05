"""Automatic supercell selection for concentration-driven runs."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dopenum.autocell import AutoCellError, choose_supercell  # noqa: E402
from dopenum.charge import parse_dopant  # noqa: E402
from dopenum.model import read_structure  # noqa: E402
from dopenum.plugins import get_plugin  # noqa: E402


def choose(plugin_id: str, specs: list[str], compensation: str | None = None, **kwargs):
    plugin = get_plugin(plugin_id)
    dopants = [
        parse_dopant(s, host_elements=plugin.host_elements, host_element=plugin.element)
        for s in specs
    ]
    return choose_supercell(
        plugin=plugin,
        n_sub_parent=int(plugin.host.counts()[plugin.element]),
        specs=dopants,
        compensation=compensation,
        geometry_only=False,
        **kwargs,
    )


def test_sr_625at_exact_needs_2x2x2_with_vacancy():
    result = choose("sr3sio5", ["Eu3+=6.25at%"])
    chosen = result.chosen
    assert chosen.cells == 8
    assert (chosen.na, chosen.nb, chosen.nc) == (2, 2, 2)
    assert chosen.n_sub_sites == 96
    assert chosen.counts["Eu"] == 6
    assert chosen.vacancies == 3
    assert chosen.actual_atpct["Eu"] == pytest.approx(6.25)
    assert chosen.max_error_atpct == pytest.approx(0.0)
    # the closest smaller cells have larger error and are not within default tolerance
    assert all(c.cells >= 8 for c in result.candidates if c.max_error_atpct <= 0.05)


def test_yag_5at_exact_uses_5_cells():
    result = choose("yag", ["Ce3+=5at%"], compensation="none")
    chosen = result.chosen
    assert chosen.cells == 5
    assert sorted((chosen.na, chosen.nb, chosen.nc)) == [1, 1, 5]
    assert chosen.n_sub_sites == 120
    assert chosen.counts["Ce"] == 6
    assert chosen.actual_atpct["Ce"] == pytest.approx(5.0)
    assert chosen.max_error_atpct == pytest.approx(0.0)


def test_sr_625at_with_li_allows_48_site_cell():
    result = choose("sr3sio5", ["Eu3+=6.25at%"], compensation="Li")
    chosen = result.chosen
    # 3 Eu + 3 Li on 48 Sr sites = 6.25 at% each, neutral: smaller than the
    # vacancy-compensated 96-site solution.
    assert chosen.n_sub_sites == 48
    assert chosen.counts["Eu"] == 3
    assert chosen.compensator == "Li"
    assert chosen.compensator_count == 3
    assert chosen.actual_atpct["Eu"] == pytest.approx(6.25)


def test_tolerance_failure_raises():
    with pytest.raises(AutoCellError) as excinfo:
        choose("yag", ["Ce3+=0.1at%"], compensation="none", tolerance_atpct=0.01)
    assert excinfo.value.code == "AUTOCELL_TOLERANCE"
    assert "tolerance" in str(excinfo.value).lower() or "容差" in str(excinfo.value)


def test_auto_requires_concentration():
    with pytest.raises(AutoCellError) as excinfo:
        choose("yag", ["Ce3+=1"], compensation="none")
    assert excinfo.value.code == "AUTOCELL_NO_CONCENTRATION"


def test_mixed_count_and_concentration():
    result = choose("sr3sio5", ["Eu3+=6.25at%", "Ba2+=1"])
    chosen = result.chosen
    assert chosen.counts["Ba"] == 1
    assert chosen.actual_atpct["Eu"] == pytest.approx(6.25)
    assert chosen.net_charge == 0


def test_candidate_table_is_deterministic():
    a = choose("yag", ["Ce3+=5at%"], compensation="none")
    b = choose("yag", ["Ce3+=5at%"], compensation="none")
    assert a.chosen.as_dict() == b.chosen.as_dict()
    assert [c.as_dict() for c in a.candidates] == [c.as_dict() for c in b.candidates]
