import json
import math
from pathlib import Path

import pytest

from tenderblueprint.engineering.calc.site_bundle import solve, publish
from tenderblueprint.engineering.calc.site_extension import RECORDS, TITLES

ROOT = Path(__file__).resolve().parents[2] / "examples/safety-parity"


def read(name):
    groups = json.loads((ROOT / name).read_text(encoding="utf-8"))
    return {cid: g["input"] for g in groups for cid in g["ids"]}


CORE = read("synthetic.json")
EXT = read("extended.json")


def test_inventory():
    assert set(EXT) == set(TITLES)
    assert len(EXT) == 152 and len(RECORDS) == 12
    assert not EXT.keys() & CORE.keys()


@pytest.mark.parametrize("cid", sorted(EXT))
def test_extended_cases(cid, tmp_path):
    if cid in RECORDS:
        current = publish(cid, EXT[cid], tmp_path)
        path = Path(current["directory"])
        assert {p.name for p in path.iterdir()} == {"manifest.json", "input.json", "record.json"}
        assert json.loads((path/"record.json").read_bytes())["remote_action"] is False
        with pytest.raises(ValueError):
            publish(cid, dict(EXT[cid], selected=["invalid"]), tmp_path)
        assert json.loads((tmp_path/"current.json").read_bytes())["state"] == "failed"
    else:
        s, _ = solve(cid, EXT[cid])
        assert s.sheets and all(sheet.lines for sheet in s.sheets)
        assert s.result.checks and s.result.results["pending_items"]


@pytest.mark.parametrize("cid", ["PM05-004", "PM05-007", "PM05-008"])
def test_water_and_limits(cid):
    p = CORE[cid]
    study = solve(cid, p)[0]
    dry = study.result.results
    assert not study.result.blocked_reasons
    assert dry["Fs"] == pytest.approx(dry["resisting_kN_m"]/dry["driving_kN_m"])
    wet = solve(cid, dict(p, water_depth_m=0))[0].result.results
    assert wet["U_kN_m"] > dry["U_kN_m"] and wet["Fs"] < dry["Fs"]
    layer = p["layers"][0]
    layers = [dict(layer, thickness_m=1), dict(layer, thickness_m=7)]
    split = solve(cid, dict(p, layers=layers))[0].result.results
    assert {r["layer"] for r in split["slices"]} == {0, 1}
    assert split["Fs"] == pytest.approx(dry["Fs"], rel=1e-6)
    for change in ({"method":"other"}, {"water_depth_m":10}, {"slice_count":0}):
        with pytest.raises(ValueError):
            solve(cid, dict(p, **change))


def test_wedge_and_collinear_janbu():
    p = CORE["PM05-007"]
    width = 3*math.sqrt(3)-4.5
    weight = .5*width*3*18
    expected = (60+weight*math.cos(math.pi/6)*math.tan(math.radians(20)))/(.5*weight)
    planar = solve("PM05-007", p)[0].result.results
    assert planar["W_kN_m"] == pytest.approx(weight)
    assert planar["Fs"] == pytest.approx(expected)
    folded = dict(p, method="janbu", slip_polyline=[[-width, 0], [4.5, 3]])
    folded.pop("slip_angle_deg")
    assert solve("PM05-008", folded)[0].result.results["Fs"] == pytest.approx(expected)
    with pytest.raises(ValueError):
        solve("PM05-008", dict(folded, slip_polyline=[[-1,0], [2,0], [4.5,3]]))


def test_signed_bishop_and_candidates():
    p = CORE["PM05-004"]
    r = solve("PM05-004", p)[0].result.results
    assert len(r["candidates"]) == 9
    assert min(c[-1] for c in r["candidates"]) == r["Fs"]
    assert any(s["drive"] < 0 for s in r["slices"])
    for threshold, expected in [(r["Fs"], True), (math.nextafter(r["Fs"], 10), False)]:
        assert solve("PM05-004", dict(p, required_safety=threshold))[0].result.checks[0].passed is expected


def test_beam_equilibrium_and_displacement():
    cid = "PM10-005"
    p = EXT[cid]
    r = solve(cid, p)[0].result.results
    assert [v[1] for v in r["reactions"]] == pytest.approx([20,20])
    row = r["member_forces"][0]
    assert row["max_moment_kNm"] == pytest.approx(20)
    assert row["displacement_mm"] == pytest.approx(-5*10*4**4/384/20000*1000)
    assert not all(c.passed for c in solve(cid, dict(p, displacement_limit_mm=1))[0].result.checks)
    cantilever = solve("PM15-011", dict(EXT["PM15-011"], section_ratio=1))[0].result.results
    assert cantilever["reactions"][0] == pytest.approx([0,40,80])
    assert cantilever["member_forces"][0]["displacement_mm"] == pytest.approx(-16)
    with pytest.raises(ValueError):
        solve(cid, dict(p, nodes=[dict(v,fix=[False]*3) for v in p["nodes"]]))


def test_floor_transfer_and_bending():
    p = dict(CORE["PM02-005"], lower_floors=[
        dict(storey_m=3, slab_capacity_kN=50, post_share=.25, post_count=2, post_limit_kN=10),
        dict(storey_m=4, slab_capacity_kN=14)],
        slab_strip=dict(span_m=2, moment_limit_kNm=30, shear_limit_kN=50,
                        EI_kNm2=3000, deflection_limit_mm=5))
    study = solve("PM02-005", p)[0]
    r = study.result.results
    assert [v["slab_kN"] for v in r["lower_floors"]] == [45,15]
    assert r["strip"]["moment_kNm"] == pytest.approx(90*2/8)
    assert r["strip"]["deflection_mm"] == pytest.approx(5*90*2**3/384/3000*1000)
    assert not study.result.checks[-1].passed and len(study.sheets) == 4


@pytest.mark.parametrize("cid", ["PM01-004", "PM02-025"])
def test_load_transfer(cid):
    p = dict(CORE[cid])
    slab = dict(CORE["PM02-005"])
    slab.pop("reaction_kN")
    if cid == "PM01-004":
        p.pop("foundation_capacity_kPa")
        p["slab_reaction_limit_kN"] = 20
    study = solve(cid, dict(p, support_floor=slab))[0]
    values = study.result.results
    force = values.get("slab_reaction_kN") or max(values["post_kN"].values())
    assert values["support_floor"]["post_total_kN"] == pytest.approx(force*.4)
    assert len(study.sheets) == len(solve(cid,p)[0].sheets)+2
    with pytest.raises(ValueError):
        solve(cid, dict(p, support_floor=dict(slab, reaction_kN=10)))


def test_tie_flexibility():
    p = dict(CORE["PM01-028"], projection_m=3, tie_rise_m=4, self_kN_m=0,
             loads=[dict(x_m=3, force_kN=12)], elastic_tie=dict(
                 EI_kNm2=900, EA_kN=781.25, deflection_limit_mm=50, anchor_limit_kN=12))
    r = solve("PM01-028",p)[0].result.results
    assert r["tip_mm"] == pytest.approx(60)
    assert r["connection_kN"] == pytest.approx(7.5)
    assert r["support_vertical_kN"] == pytest.approx(6)
    assert r["root_kNm"] == pytest.approx(18)
    assert r["support_horizontal_kN"] == pytest.approx(4.5)


def test_nail_activation_and_loss_of_bond():
    row = dict(CORE["PM05-005"], depth_m=1, inclination_deg=0)
    row.pop("excavation_depth_m")
    p = dict(excavation_depth_m=5, stage_depths_m=[2,5], slip_angle_deg=45,
             rows=[row, dict(row, depth_m=3)])
    study, history = solve("PM05-005", p)
    assert len(study.sheets) == 2
    assert [len(h["nails"]) for h in history] == [1,2]
    assert history[0]["nails"][0]["bond_m"] == pytest.approx(5)
    assert history[1]["nails"][0]["Tu_used_kN"] == pytest.approx(math.pi*.1*2*25)
    with pytest.raises(ValueError):
        solve("PM05-005", dict(p, rows=[dict(row, nail_length_m=4)]))


def test_independent_zones():
    p = EXT["PM16-002"]
    a = dict(name="A", x_m=0, y_m=0, input=p)
    b = dict(name="B", x_m=10, y_m=0, input=dict(p, bays=2))
    model = solve("PM16-002", dict(zones=[a,b]))[0]
    assert model.quantities["zone_area_m2"] == pytest.approx(p["width_m"]*p["span_m"]*(p["bays"]+2))
    assert len(model.sheets) == 3
    with pytest.raises(ValueError):
        solve("PM16-002", dict(zones=[a,dict(b,x_m=1)]))


def test_stage_and_monitoring():
    history = solve("PM05-001", dict(CORE["PM05-001"], embedment_m=4))[1]
    assert all(s["heave"]["Kb_jgj120"] > 0 for s in history)
    assert history[-1]["embedded_m"] == 4
    p = dict(CORE["PM06-003"], aquifer_type="confined", well_points_m=[[0,0],[40,0],[40,20],[0,20]],
             observation=dict(x_m=20,y_m=10,elapsed_time_d=3,storage_coeff=.001))
    p["confined_thickness_m"] = p.pop("saturated_thickness_m")
    r = solve("PM06-003",p)[0].result.results
    assert r["observation_drawdown_m"] == pytest.approx(4*r["drawdown_contributions_m"][0])
    with pytest.raises(ValueError):
        solve("PM06-003", dict(p, well_points_m=[[0,0]]*4))
