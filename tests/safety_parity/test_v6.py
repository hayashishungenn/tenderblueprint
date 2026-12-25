import json
import math
from pathlib import Path
from runpy import run_path

import pytest

from tenderblueprint.engineering.calc.site_bundle import solve
from tenderblueprint.engineering.calc.site_continuous import continuous

ROOT = Path(__file__).resolve().parents[2]
CASES = {cid: group["input"] for group in json.loads(
    (ROOT / "examples/safety-parity/synthetic.json").read_text(encoding="utf-8"))
    for cid in group["ids"]}


def test_independent_tie_and_boundary():
    cid = "PM01-001"
    data = CASES[cid]
    study, _ = solve(cid, data)
    n = study.result.results["axial_kN"]
    assert n == pytest.approx(7.914)
    assert len(study.sheets) == 2
    for limit, ok in [(math.nextafter(n, 0), False), (n, True), (math.nextafter(n, math.inf), True)]:
        assert solve(cid, dict(data, connection_limit_kN=limit))[0].result.checks[0].passed is ok
    with pytest.raises(ValueError):
        solve(cid, CASES["PM01-004"])


def test_guardrail_not_platform():
    cid = "PM01-050"
    study, _ = solve(cid, CASES[cid])
    assert study.result.results["post_reaction_kN"] == pytest.approx([.6,1.2,1.2,.6])
    assert study.result.checks[-1].actual == pytest.approx(9.6)
    assert not study.result.checks[-1].passed
    single, _ = solve(cid, dict(CASES[cid], bays=1))
    assert single.result.checks[-1].actual == pytest.approx(4.8)
    with pytest.raises(ValueError):
        solve(cid, CASES["PM01-045"])


def test_floor_support():
    p = dict(CASES["PM01-004"], slab_reaction_limit_kN=8)
    with pytest.raises(ValueError):
        solve("PM01-004", p)
    del p["foundation_capacity_kPa"]
    study, _ = solve("PM01-004", p)
    assert study.result.results["slab_reaction_kN"] == pytest.approx(9.3)
    assert not study.result.checks[-1].passed
    assert not any("地基承载力" in c.name for c in study.result.checks)
    assert "楼板" in study.sheets[-1].title


def test_three_moment_hand_values():
    pytest.importorskip("numpy")
    reactions, moments, peak = continuous([0, 2, 4, 6], 10)
    assert reactions == pytest.approx([8, 22, 22, 8])
    assert moments == pytest.approx([0, -4, -4, 0])
    assert peak == pytest.approx(4)
    assert continuous([0, 2, 4], 10)[0] == pytest.approx([7.5, 25, 7.5])


@pytest.mark.parametrize("cid,offsets", [("PM02-025", [.3,.6,.9]), ("PM02-026", [.45,.82]), ("PM02-039", [.6])])
def test_continuous_rows(cid, offsets):
    p = dict(CASES[cid], continuous=True, extra_posts_m=offsets, longitudinal_limit_kNm=20, bays=3)
    study, _ = solve(cid, p)
    r = study.result.results
    assert r["longitudinal_tributary_m"] == pytest.approx([.48, 1.32, 1.32, .48])
    assert sum(r["post_kN"].values()) == pytest.approx(r["total_kN"])
    ys = [0, *offsets, p["width_m"]]
    assert [line[1] for line in study.sheets[2].lines if line[0] == "POST"] == ys
    moment = sum(ys[int(key.split("-")[1])-1]*v for key, v in r["post_kN"].items())
    assert moment == pytest.approx(r["total_kN"] * p["width_m"]/2)
    for bad in (dict(extra_posts_m=[.6,.6]), dict(extra_posts_m=[-.1]), dict(point_loads=[]),
                dict(continuous=1), dict(continuous=False)):
        with pytest.raises(ValueError):
            solve(cid, dict(p, **bad))


def test_real_length_and_equivalent_fixity_are_independent():
    p = CASES["PM05-001"]
    study, h = solve("PM05-001", dict(p, embedment_m=7))
    assert [s["embedded_m"] for s in h] == [10,10,7]
    assert study.result.results["pile_length_m"] == 12
    assert h[-1]["moment_kNm"] == solve("PM05-001", p)[1][-1]["moment_kNm"]
    assert any(line[4] == -12 for line in study.sheets[-2].lines)
    for depth in [2, 8]:
        with pytest.raises(ValueError):
            solve("PM05-001", dict(p, embedment_m=depth))


def test_boarding():
    p = CASES["PM05-003"]
    board = dict(direction="horizontal", bay_m=1.5, board_width_m=.2, moment_limit_kNm=1, end_limit_kN=10)
    a, h = solve("PM05-003", dict(p, boarding=board))
    b, j = solve("PM05-003", dict(p, boarding=dict(board, direction="vertical", bay_m=3)))
    assert a.sheets[-1].lines != b.sheets[-1].lines
    assert j[-1]["boarding"]["moment_kNm"] == pytest.approx(4*h[-1]["boarding"]["moment_kNm"])
    assert j[-1]["boarding"]["end_kN"] == pytest.approx(2*h[-1]["boarding"]["end_kN"])
    with pytest.raises(ValueError):
        solve("PM05-001", dict(p, boarding=board))


def test_well_points():
    cid = "PM06-003"
    p = CASES[cid]
    count = int(solve(cid, p)[0].result.results["n_wells"])
    wells = [[i, -1.] for i in range(count)]
    s = solve(cid, dict(p, well_points_m=wells))[0]
    assert s.sheets[0].lines[-1][-1] == f"W{count}"
    assert "自定义" in s.sheets[0].notes[0]
    with pytest.raises(ValueError):
        solve(cid, dict(p, well_points_m=wells[:-1]))


@pytest.mark.parametrize("key,value", [
    ("unit", "N"), ("factor", 1.5), ("steps", [2,1]), ("control", "P2"),
    ("water", 2.2), ("dimension", 5999), ("version", "other"),
])
def test_first_difference(key, value):
    compare = run_path(str(ROOT/"scripts/safety_parity/verify.py"))["mismatch"]
    base = dict(unit="kN", factor=1.4, steps=[1,2], control="P1", water=2., dimension=6000, version="6")
    assert compare(base, base) == ""
    assert compare(base, dict(base, **{key: value})) == "$."+key+("[0]" if key=="steps" else "")
