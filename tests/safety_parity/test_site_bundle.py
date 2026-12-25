import json
import math
import shutil
from pathlib import Path

import pytest

from tenderblueprint.engineering.calc import site_bundle as bundle
from tenderblueprint.engineering.calc.base import canonical_status

BASE = Path(__file__).resolve().parents[2]
SAMPLES = BASE/"examples/safety-parity"
CASES = {cid: group["input"] for group in json.loads((SAMPLES/"synthetic.json").read_text(encoding="utf-8"))
         for cid in group["ids"]}


@pytest.mark.parametrize("cid", sorted(CASES))
def test_synthetic(cid):
    study, stages = bundle.solve(cid, CASES[cid])
    assert study.result.checks and study.steps and all(sheet.lines for sheet in study.sheets)
    payload = study.result.to_dict()
    assert canonical_status(payload)["status"] != "invalid"
    assert not payload["results"]["construction_use_allowed"]
    assert all(math.isfinite(v) for sheet in study.sheets for line in sheet.lines for v in line[1:5])
    assert bool(stages) == (cid in {"PM05-001", "PM05-003"})


def test_registered_input_sets():
    assert set(CASES) == bundle.ROUTES
    assert len(CASES) == 135
    for path in SAMPLES.glob("*/input.json"):
        assert json.loads(path.read_text(encoding="utf-8")) == CASES[path.parent.name]


def test_shared_split_and_point_equilibrium():
    p = CASES["PM02-025"]
    for cid, count in [("PM02-025", 12), ("PM02-026", 18)]:
        base = bundle.solve(cid, p)[0].result.results
        assert len(base["post_kN"]) == count
        assert sum(base["post_kN"].values()) == pytest.approx(67.05)
        point = {"x_m": 1.5, "y_m": .6, "kN": 40}
        updated = bundle.solve(cid, dict(p, point_loads=[point]))[0].result.results
        assert sum(updated["post_kN"].values()) == pytest.approx(107.05)
        assert updated["post_kN"]["P2-1"] - base["post_kN"]["P2-1"] == pytest.approx(15)
        if count == 18:
            assert updated["post_kN"]["P2-2"] == base["post_kN"]["P2-2"]
    with pytest.raises(ValueError):
        bundle.solve("PM02-025", dict(p, point_loads=[dict(point, x_m=10)]))


@pytest.mark.parametrize("factor,passed", [(1-1e-8, False), (1, True), (1+1e-8, True)])
def test_raw_threshold(factor, passed):
    p = CASES["PM02-025"]
    n = bundle.solve("PM02-025", p)[0].result.results["post_kN"]["P2-1"]
    check = bundle.solve("PM02-025", dict(p, post_capacity_kN=n*factor))[0].result.checks[3]
    assert check.passed is passed


def test_wind_and_tie_grid():
    p = CASES["PM01-004"]
    first = bundle.solve("PM01-004", p)[0]
    second = bundle.solve("PM01-004", dict(p, tie_horizontal_spacing_m=1.5))[0]
    assert first.result.results["Nlw_std_kN"] == pytest.approx(2*second.result.results["Nlw_std_kN"])
    assert len(second.sheets[1].lines) > len(first.sheets[1].lines)
    assert second.result.results["N_no_wind_kN"] == first.result.results["N_no_wind_kN"]


def test_parallel_springs():
    p = {k: v for k,v in CASES["PM02-005"].items() if k != "post_share"}
    study, _ = bundle.solve("PM02-005", dict(p, post_stiffness_kN_m=100, slab_stiffness_kN_m=400))
    assert study.result.results["post_total_kN"] == pytest.approx(75)
    assert study.result.results["slab_kN"] == pytest.approx(75)


def test_dry_cantilever_closed_form():
    p = dict(CASES["PM05-001"], stages=[{"depth_m": 4, "water_depth_m": 8}], surcharge_kPa=0,
             layers=[{"thickness_m": 10, "unit_weight_kN_m3": 18, "friction_deg": 0,
                      "saturated_unit_weight_kN_m3": 20, "cohesion_kPa": 0}])
    row = bundle.solve("PM05-001", p)[1][0]
    assert row["force_kN"] == pytest.approx(144)
    assert row["moment_kNm"] == pytest.approx(144*(8-8/3))
    assert row["z_p_V_M_mm"][-1][-1] == pytest.approx(0)
    expected = 18*(2*8**3*4**2/2-3*8**2*4**3/3+4**5/5)/(6*120000)
    assert row["z_p_V_M_mm"][0][-1] == pytest.approx(expected*1000)


def test_install_remove_and_water():
    p = CASES["PM05-001"]
    final = p["stages"][-1]
    stages = p["stages"] + [dict(final, remove_m=1), dict(final, inside_water_depth_m=3)]
    _, data = bundle.solve("PM05-003", dict(p, stages=stages))
    assert data[1]["reaction_kN"]["1.0"] == pytest.approx(0)
    assert data[2]["reaction_kN"]["1.0"] > 0
    assert not data[3]["reaction_kN"]
    assert data[3]["force_kN"] > data[4]["force_kN"]
    assert data[3]["moment_kNm"] > data[2]["moment_kNm"]
    with pytest.raises(ValueError):
        bundle.solve("PM05-001", dict(p, stages=[stages[3]]))


@pytest.mark.parametrize("cid", ["PM01-004", "PM02-025", "PM05-001"])
def test_reject_bad_input(cid):
    p = CASES[cid]
    for case in ({}, dict(p, typo=True), {key: False for key in p}):
        with pytest.raises((ValueError, KeyError)):
            bundle.solve(cid, case)


def test_failed_publish_retains_history(tmp_path, monkeypatch):
    history = tmp_path/"run-old"
    history.mkdir()
    marker = history/"historic"
    marker.write_bytes(b"ok")
    def fail(*args):
        raise PermissionError("busy")
    monkeypatch.setattr(bundle, "_write", fail)
    with pytest.raises(PermissionError):
        bundle.publish("PM01-004", {}, tmp_path)
    assert marker.read_bytes() == b"ok"
    assert json.loads((tmp_path/"current.json").read_bytes())["state"] == "failed"
    assert not list(tmp_path.glob(".stage-*"))


@pytest.mark.skipif(not shutil.which("typst"), reason="requires local Typst")
def test_bundle_readback(tmp_path):
    ezdxf = pytest.importorskip("ezdxf")
    pytest.importorskip("pypdfium2")
    pytest.importorskip("PIL")
    cid = "PM02-025"
    target = tmp_path/"bundle"
    receipt = bundle.publish(cid, CASES[cid], target)
    run = Path(receipt["directory"])
    assert bundle.digest((run/"input.json").read_bytes()) == receipt["input_sha256"]
    doc = ezdxf.readfile(run/(cid+"-D01.dxf"))
    lengths = {round(d.get_measurement()) for d in doc.modelspace().query("DIMENSION")}
    assert lengths == {6000, 1200}
    assert "品茗实测待核" in (run/"report.md").read_text(encoding="utf-8")
    assert receipt["reference_status"] == "pending"
    assert not receipt["construction_use_allowed"]
    with pytest.raises(ValueError):
        bundle.publish("PM01-004", CASES["PM01-004"], target)
    assert json.loads((target/"current.json").read_bytes())["state"] == "ready"
