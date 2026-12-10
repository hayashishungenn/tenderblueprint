"""derive 统一派生入口测试（R3-07，ADR-0041）。

小型手算夹具：
- boq：1000 mm + 1 m 同编码换算为 2 m；
- rcpsp：A(2d)/B(3d) 共享容量 1 的 labor:crew，C(1d) 依赖 A、B，
  手算最优工期 6 天；
- crashing：A(10d)→B(5d)，压 A 3 天（100/天）到 12 天，成本 300；
- sheets：openpyxl 现场生成的合成工作簿（无真实资料）。
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

from tenderblueprint.workflow import derive as derive_mod
from tenderblueprint.cli import main
from tenderblueprint.requirements.units import default_units
from tenderblueprint.schema import SCHEMAS, validate_document
from tenderblueprint.workflow.state import init_project

needs_openpyxl = pytest.mark.skipif(
    importlib.util.find_spec("openpyxl") is None,
    reason="需要 openpyxl（extra: ingest）",
)
needs_ortools = pytest.mark.skipif(
    importlib.util.find_spec("ortools") is None,
    reason="需要 ortools（extra: solver）",
)


def run_json(capsys, argv: list[str]) -> tuple[int, dict]:
    code = main(argv)
    out = capsys.readouterr().out
    return code, json.loads(out)


def write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def sha256_of(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def assert_envelope(payload: dict, project: Path, module: str, status: str) -> None:
    assert payload["module"] == module
    assert payload["status"] == status
    assert payload["generated_at"]
    assert payload["tool_versions"]["tenderblueprint"]
    assert payload["tool_versions"]["python"]
    assert isinstance(payload["limitations"], list)
    assert validate_document(payload, "derive_result") == []
    for entry in payload["inputs"]:
        assert entry["sha256"] == sha256_of(project / entry["path"])


def input_map(payload: dict) -> dict[str, str]:
    return {e["path"]: e["sha256"] for e in payload["inputs"]}


def derive_file(project: Path, module: str) -> Path:
    return project / "analysis" / "derive" / f"{module}.json"


def make_project(tmp_path: Path, name: str = "derive 测试") -> Path:
    init_project(tmp_path, name=name)
    return tmp_path


# ---------------------------------------------------------------------------
# --list 与 doctor
# ---------------------------------------------------------------------------


def test_derive_list_json(capsys) -> None:
    code, payload = run_json(capsys, ["derive", "--list", "--json"])
    assert code == 0
    modules = {e["module"]: e for e in payload["modules"]}
    assert set(modules) == {"boq", "sheets", "rcpsp", "crashing"}
    for entry in modules.values():
        assert entry["interface"] == "cli"
        assert isinstance(entry["available"], bool)
        assert entry["missing_dependency"] is None or isinstance(
            entry["missing_dependency"], str
        )
        assert entry["inputs"]
        assert entry["support_domain"]
        assert entry["limitations"]
    assert modules["boq"]["inputs"] == ["data/boq_items.json", "data/units.json"]
    assert modules["boq"]["available"] is True
    assert modules["boq"]["missing_dependency"] is None
    assert "openpyxl" in modules["sheets"]["dependencies"]
    assert modules["sheets"]["available"] is (
        importlib.util.find_spec("openpyxl") is not None
    )
    assert "ortools" in modules["rcpsp"]["dependencies"]
    assert modules["rcpsp"]["available"] is (
        importlib.util.find_spec("ortools") is not None
    )
    assert any("多日历" in x for x in modules["rcpsp"]["limitations"])
    assert "data/crashing.json" in modules["crashing"]["inputs"]


def test_derive_list_human(capsys) -> None:
    assert main(["derive", "--list"]) == 0
    out = capsys.readouterr().out
    for name in ("boq", "sheets", "rcpsp", "crashing"):
        assert name in out
    assert "data/activities.json" in out


def test_derive_requires_module_without_list(capsys, tmp_path) -> None:
    project = make_project(tmp_path)
    code, payload = run_json(
        capsys, ["derive", "--project", str(project), "--json"]
    )
    assert code == 1
    assert payload["code"] == "module_required"


def test_doctor_capabilities_derive(capsys) -> None:
    code, report = run_json(capsys, ["doctor", "--json"])
    derive = report["capabilities"]["derive"]
    modules = {e["module"]: e for e in derive}
    assert set(modules) == {"boq", "sheets", "rcpsp", "crashing"}
    for entry in modules.values():
        assert entry["interface"] == "cli"
        assert isinstance(entry["available"], bool)
        assert "missing_dependency" in entry
        assert entry["support_domain"]
        assert entry["limitations"]
    assert modules["sheets"]["available"] is (
        importlib.util.find_spec("openpyxl") is not None
    )
    assert modules["rcpsp"]["available"] is (
        importlib.util.find_spec("ortools") is not None
    )
    assert code in (0, 1)  # 取决于本机 typst/字体，与 derive 能力无关


def test_derive_result_schema_registered() -> None:
    assert SCHEMAS["derive_result"] == "derive-result.schema.json"


# ---------------------------------------------------------------------------
# boq
# ---------------------------------------------------------------------------


def boq_project(tmp_path: Path) -> Path:
    project = make_project(tmp_path)
    write_json(
        project / "data" / "boq_items.json",
        [
            {
                "item_id": "b1",
                "code": "PIPE-1",
                "description": "管道安装",
                "quantity": 1000,
                "unit": "mm",
                "area": "1F",
            },
            {
                "item_id": "b2",
                "code": "PIPE-1",
                "description": "管道安装",
                "quantity": 1,
                "unit": "m",
                "area": "2F",
            },
        ],
    )
    write_json(project / "data" / "units.json", default_units())
    return project


def test_derive_boq_ok_hashes_and_file(capsys, tmp_path) -> None:
    project = boq_project(tmp_path)
    code, payload = run_json(
        capsys,
        ["derive", "--project", str(project), "--module", "boq", "--json"],
    )
    assert code == 0
    assert_envelope(payload, project, "boq", "ok")
    assert payload["error"] is None
    assert set(input_map(payload)) == {"data/boq_items.json", "data/units.json"}
    # 手算：1000 mm * 0.001 + 1 m * 1 = 2 m
    assert payload["result"]["summary"]["items"] == 2
    assert payload["result"]["summary"]["errors"] == 0
    group = payload["result"]["groups"][0]
    assert group["status"] == "converted"
    assert group["total_in_base"] == 2
    written = read_json(derive_file(project, "boq"))
    assert written == payload


def test_derive_boq_input_change_hash_changes(capsys, tmp_path) -> None:
    project = boq_project(tmp_path)
    _, first = run_json(
        capsys,
        ["derive", "--project", str(project), "--module", "boq", "--json"],
    )
    items = read_json(project / "data" / "boq_items.json")
    items[0]["quantity"] = 2000
    write_json(project / "data" / "boq_items.json", items)
    code, second = run_json(
        capsys,
        ["derive", "--project", str(project), "--module", "boq", "--json"],
    )
    assert code == 0
    assert_envelope(second, project, "boq", "ok")
    assert input_map(second)["data/boq_items.json"] != input_map(first)[
        "data/boq_items.json"
    ]
    assert input_map(second)["data/units.json"] == input_map(first)["data/units.json"]
    assert second["result"]["groups"][0]["total_in_base"] == 3


def test_derive_boq_missing_blocked_and_stale_removed(capsys, tmp_path) -> None:
    project = boq_project(tmp_path)
    code, _ = run_json(
        capsys,
        ["derive", "--project", str(project), "--module", "boq", "--json"],
    )
    assert code == 0
    assert derive_file(project, "boq").is_file()

    (project / "data" / "boq_items.json").unlink()
    code, payload = run_json(
        capsys,
        ["derive", "--project", str(project), "--module", "boq", "--json"],
    )
    assert code == 1
    assert_envelope(payload, project, "boq", "blocked")
    assert payload["result"] is None
    assert payload["error"]["code"] == "boq_missing"
    assert set(input_map(payload)) == {"data/units.json"}
    # 失败不写半套结果：旧的成功文件被清理，不残留误导产物
    assert not derive_file(project, "boq").exists()


def test_derive_boq_invalid_structure_failed_no_file(capsys, tmp_path) -> None:
    project = boq_project(tmp_path)
    # 缺 description/unit，不通过 boq_item schema
    write_json(project / "data" / "boq_items.json", [{"item_id": "bad"}])
    code, payload = run_json(
        capsys,
        ["derive", "--project", str(project), "--module", "boq", "--json"],
    )
    assert code == 1
    assert_envelope(payload, project, "boq", "failed")
    assert payload["result"] is None
    assert payload["error"]["code"] == "registry_schema"
    assert not derive_file(project, "boq").exists()


def test_derive_boq_strict_flags_data_errors(capsys, tmp_path) -> None:
    project = boq_project(tmp_path)
    items = read_json(project / "data" / "boq_items.json")
    del items[0]["quantity"]  # 数量缺失：对账完成但有 error
    write_json(project / "data" / "boq_items.json", items)
    code, payload = run_json(
        capsys,
        ["derive", "--project", str(project), "--module", "boq", "--json"],
    )
    assert code == 0
    assert payload["status"] == "ok"
    assert payload["result"]["summary"]["errors"] > 0
    code, strict_payload = run_json(
        capsys,
        [
            "derive",
            "--project",
            str(project),
            "--module",
            "boq",
            "--json",
            "--strict",
        ],
    )
    assert code == 1
    assert strict_payload["status"] == "ok"


# ---------------------------------------------------------------------------
# sheets
# ---------------------------------------------------------------------------


def make_sheets_project(tmp_path: Path) -> Path:
    import openpyxl

    project = make_project(tmp_path)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "清单"
    ws["A1"] = "编码"
    ws["B1"] = "数量"
    ws["A2"] = "001"
    ws["B2"] = 100
    ws["B3"] = "=SUM(B2:B2)"
    xlsx = project / "input" / "boq.xlsx"
    xlsx.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(xlsx))
    wb.close()
    return project


@needs_openpyxl
def test_derive_sheets_ok_after_ingest(capsys, tmp_path) -> None:
    project = make_sheets_project(tmp_path)
    code, _summary = run_json(
        capsys, ["ingest", "--project", str(project), "--json"]
    )
    assert code == 0

    code, payload = run_json(
        capsys,
        ["derive", "--project", str(project), "--module", "sheets", "--json"],
    )
    assert code == 0
    assert_envelope(payload, project, "sheets", "ok")
    assert set(input_map(payload)) == {
        "data/sources.json",
        "analysis/index.json",
        "input/boq.xlsx",
    }
    result = payload["result"]
    assert result["status"] == "ok"
    assert result["summary"]["sources"] == 1
    assert result["summary"]["sheets"] == 1
    sheet = result["sources"][0]["sheets"][0]
    assert sheet["name"] == "清单"
    rows = {r["coordinate"]: r for r in sheet["rows"]}
    assert rows["A1"]["value"] == "编码"
    assert rows["A2"]["value"] == "001"
    assert rows["B3"]["formula"] == "=SUM(B2:B2)"
    assert rows["B3"]["cached_value_null"] is True
    assert sheet["header_candidates"][0]["texts"][:2] == ["编码", "数量"]
    assert derive_file(project, "sheets").is_file()


def test_derive_sheets_no_xlsx_blocked_no_file(capsys, tmp_path) -> None:
    project = make_project(tmp_path)  # init 生成空 sources.json
    code, payload = run_json(
        capsys,
        ["derive", "--project", str(project), "--module", "sheets", "--json"],
    )
    assert code == 1
    assert_envelope(payload, project, "sheets", "blocked")
    assert payload["error"]["code"] == "no_xlsx_source"
    assert payload["result"] is None
    assert not derive_file(project, "sheets").exists()


def test_derive_sheets_missing_backend_not_available(capsys, tmp_path, monkeypatch) -> None:
    project = make_project(tmp_path)
    write_json(
        project / "data" / "sources.json",
        [{"source_id": "src-1", "path": "input/boq.xlsx", "type": "xlsx"}],
    )
    monkeypatch.setattr(
        derive_mod,
        "sheet_backend_available",
        lambda: (False, "未安装 openpyxl: simulated"),
    )
    code, payload = run_json(
        capsys,
        ["derive", "--project", str(project), "--module", "sheets", "--json"],
    )
    assert code == 1
    assert_envelope(payload, project, "sheets", "not_available")
    assert payload["error"]["code"] == "backend_missing"
    assert payload["error"]["details"]["missing_dependency"] == "openpyxl"
    assert "missing" in payload["tool_versions"]["openpyxl"]
    assert not derive_file(project, "sheets").exists()


@needs_openpyxl
def test_derive_sheets_missing_index_blocked(capsys, tmp_path) -> None:
    project = make_project(tmp_path)
    write_json(
        project / "data" / "sources.json",
        [{"source_id": "src-1", "path": "input/boq.xlsx", "type": "xlsx"}],
    )
    code, payload = run_json(
        capsys,
        ["derive", "--project", str(project), "--module", "sheets", "--json"],
    )
    assert code == 1
    assert payload["status"] == "blocked"
    assert payload["error"]["code"] == "index_missing"
    assert not derive_file(project, "sheets").exists()


# ---------------------------------------------------------------------------
# rcpsp
# ---------------------------------------------------------------------------


def rcpsp_project(
    tmp_path: Path,
    *,
    demand_a: int = 1,
    calendars: list[dict] | None = None,
    activity_calendars: dict[str, str] | None = None,
) -> Path:
    project = make_project(tmp_path)
    cal = activity_calendars or {}

    def act(aid: str, dur: int, preds: list[dict] | None = None) -> dict:
        item: dict = {"id": aid, "duration_days": dur}
        if preds:
            item["predecessors"] = preds
        if aid in cal:
            item["calendar_id"] = cal[aid]
        return item

    write_json(
        project / "data" / "activities.json",
        [
            act("A", 2),
            act("B", 3),
            act("C", 1, [{"id": "A", "type": "FS"}, {"id": "B", "type": "FS"}]),
        ],
    )
    write_json(
        project / "data" / "resource_assignments.json",
        [
            {
                "assignment_id": "r1",
                "activity_id": "A",
                "resource_kind": "labor",
                "trade": "crew",
                "quantity": demand_a,
                "unit": "人",
            },
            {
                "assignment_id": "r2",
                "activity_id": "B",
                "resource_kind": "labor",
                "trade": "crew",
                "quantity": 1,
                "unit": "人",
            },
        ],
    )
    write_json(
        project / "data" / "resource_limits.json",
        [
            {
                "limit_id": "lim-1",
                "resource_kind": "labor",
                "trade": "crew",
                "max_quantity": 1,
                "unit": "人",
            }
        ],
    )
    if calendars is not None:
        write_json(project / "data" / "calendars.json", calendars)
    return project


@needs_ortools
def test_derive_rcpsp_ok_hand_computed(capsys, tmp_path) -> None:
    project = rcpsp_project(tmp_path)
    code, payload = run_json(
        capsys,
        ["derive", "--project", str(project), "--module", "rcpsp", "--json"],
    )
    assert code == 0
    assert_envelope(payload, project, "rcpsp", "ok")
    assert set(input_map(payload)) == {
        "data/activities.json",
        "data/resource_assignments.json",
        "data/resource_limits.json",
        "data/calendars.json",
    }
    result = payload["result"]
    assert result["status"] in ("OPTIMAL", "FEASIBLE")
    # 手算：A、B 共用容量 1 只能串行 (2+3)，C 依赖两者 1d => makespan 6
    assert result["makespan"] == 6
    assert result["starts"]["C"] == 5
    assert result["finishes"]["C"] == 6
    assert payload["tool_versions"]["ortools"]
    assert read_json(derive_file(project, "rcpsp")) == payload
    assert not (project / ".tenderblueprint.lock").exists()


@needs_ortools
def test_derive_rcpsp_infeasible_no_plan(capsys, tmp_path) -> None:
    # A 单项需求 2 超过限额 1，手算不可行
    project = rcpsp_project(tmp_path, demand_a=2)
    code, payload = run_json(
        capsys,
        ["derive", "--project", str(project), "--module", "rcpsp", "--json"],
    )
    assert code == 1
    assert_envelope(payload, project, "rcpsp", "infeasible")
    result = payload["result"]
    assert result["status"] == "INFEASIBLE"
    # 不得生成满足承诺的可执行排程
    assert result["starts"] is None
    assert result["finishes"] is None
    assert result["makespan"] is None
    assert result["conflict_hint"]
    assert derive_file(project, "rcpsp").is_file()


def test_derive_rcpsp_unknown_no_plan(capsys, tmp_path, monkeypatch) -> None:
    project = rcpsp_project(tmp_path)
    monkeypatch.setattr(
        derive_mod, "rcpsp_available", lambda: (True, "test-version")
    )
    monkeypatch.setattr(
        derive_mod,
        "solve_rcpsp",
        lambda activities, assignments, limits: {
            "status": "UNKNOWN",
            "makespan": None,
            "starts": None,
            "finishes": None,
            "conflict_hint": "时间上限内未找到可行解（或未证明不可行）",
        },
    )
    code, payload = run_json(
        capsys,
        ["derive", "--project", str(project), "--module", "rcpsp", "--json"],
    )
    assert code == 1
    assert_envelope(payload, project, "rcpsp", "unknown")
    result = payload["result"]
    assert result["status"] == "UNKNOWN"
    assert result["starts"] is None
    assert result["finishes"] is None
    assert result["makespan"] is None
    assert payload["tool_versions"]["ortools"] == "test-version"


def test_derive_rcpsp_missing_ortools_not_available(
    capsys, tmp_path, monkeypatch
) -> None:
    project = rcpsp_project(tmp_path)
    monkeypatch.setattr(
        derive_mod,
        "rcpsp_available",
        lambda: (False, "ortools_not_available: simulated"),
    )
    code, payload = run_json(
        capsys,
        ["derive", "--project", str(project), "--module", "rcpsp", "--json"],
    )
    assert code == 1
    assert_envelope(payload, project, "rcpsp", "not_available")
    assert payload["error"]["code"] == "ortools_not_available"
    assert payload["error"]["details"]["missing_dependency"] == "ortools"
    assert payload["result"] is None
    assert not derive_file(project, "rcpsp").exists()


def test_derive_rcpsp_multi_calendar_unsupported(capsys, tmp_path) -> None:
    project = rcpsp_project(
        tmp_path,
        calendars=[
            {"calendar_id": "cal-a", "workweek": [1, 2, 3, 4, 5]},
            {"calendar_id": "cal-b", "workweek": [1, 2, 3, 4, 5, 6]},
        ],
        activity_calendars={"A": "cal-a", "B": "cal-b"},
    )
    code, payload = run_json(
        capsys,
        ["derive", "--project", str(project), "--module", "rcpsp", "--json"],
    )
    assert code == 1
    assert_envelope(payload, project, "rcpsp", "blocked")
    assert payload["error"]["code"] == "unsupported"
    assert payload["error"]["details"]["calendar_refs"] == ["cal-a", "cal-b"]
    assert payload["result"] is None
    assert not derive_file(project, "rcpsp").exists()


def test_derive_rcpsp_missing_assignments_blocked(capsys, tmp_path) -> None:
    project = rcpsp_project(tmp_path)
    (project / "data" / "resource_assignments.json").unlink()
    code, payload = run_json(
        capsys,
        ["derive", "--project", str(project), "--module", "rcpsp", "--json"],
    )
    assert code == 1
    assert payload["status"] == "blocked"
    assert payload["error"]["code"] == "resource_assignments_missing"
    assert not derive_file(project, "rcpsp").exists()


# ---------------------------------------------------------------------------
# crashing
# ---------------------------------------------------------------------------


def crashing_project(tmp_path: Path, config: dict | None = None) -> Path:
    project = make_project(tmp_path)
    write_json(
        project / "data" / "activities.json",
        [
            {"id": "A", "duration_days": 10},
            {
                "id": "B",
                "duration_days": 5,
                "predecessors": [{"id": "A", "type": "FS"}],
            },
        ],
    )
    if config is None:
        config = {
            "options": {
                "A": {"min_duration_days": 7, "cost_per_day": 100},
                "B": {"min_duration_days": 2, "cost_per_day": 300},
            },
            "target_project_duration": 12,
        }
    write_json(project / "data" / "crashing.json", config)
    return project


def test_derive_crashing_ok_hand_computed(capsys, tmp_path) -> None:
    project = crashing_project(tmp_path)
    code, payload = run_json(
        capsys,
        ["derive", "--project", str(project), "--module", "crashing", "--json"],
    )
    assert code == 0
    assert_envelope(payload, project, "crashing", "ok")
    assert set(input_map(payload)) == {
        "data/activities.json",
        "data/crashing.json",
    }
    result = payload["result"]
    # 手算：原始 15 天，A 每天 100 最便宜，压 3 天到 12 天，成本 300
    assert result["status"] == "target_met"
    assert result["original_duration"] == 15
    assert result["achieved_duration"] == 12
    assert result["total_cost"] == 300
    assert result["not_optimal"] is True
    assert derive_file(project, "crashing").is_file()


def test_derive_crashing_cannot_meet_passed_through(capsys, tmp_path) -> None:
    config = {
        "options": {
            "A": {"min_duration_days": 7, "cost_per_day": 100},
            "B": {"min_duration_days": 2, "cost_per_day": 300},
        },
        "target_project_duration": 5,  # 下限 7+2=9，手算不可达
    }
    project = crashing_project(tmp_path, config)
    code, payload = run_json(
        capsys,
        ["derive", "--project", str(project), "--module", "crashing", "--json"],
    )
    assert code == 0
    assert payload["status"] == "ok"
    assert payload["result"]["status"] == "cannot_meet"
    assert payload["result"]["achieved_duration"] == 9
    assert payload["result"]["remaining_gap"] == 4

    code, _strict = run_json(
        capsys,
        [
            "derive",
            "--project",
            str(project),
            "--module",
            "crashing",
            "--json",
            "--strict",
        ],
    )
    assert code == 1


def test_derive_crashing_cost_limit_passed_through(capsys, tmp_path) -> None:
    config = {
        "options": {
            "A": {"min_duration_days": 7, "cost_per_day": 100},
            "B": {"min_duration_days": 2, "cost_per_day": 300},
        },
        "target_project_duration": 12,
        "max_cost": 250,  # 压 2 天花 200，第 3 天将花 100 超限
    }
    project = crashing_project(tmp_path, config)
    code, payload = run_json(
        capsys,
        ["derive", "--project", str(project), "--module", "crashing", "--json"],
    )
    assert code == 0
    assert payload["result"]["status"] == "cost_limit_reached"
    assert payload["result"]["achieved_duration"] == 13
    assert payload["result"]["total_cost"] == 200


def test_derive_crashing_missing_config_blocked(capsys, tmp_path) -> None:
    project = crashing_project(tmp_path)
    (project / "data" / "crashing.json").unlink()
    code, payload = run_json(
        capsys,
        ["derive", "--project", str(project), "--module", "crashing", "--json"],
    )
    assert code == 1
    assert_envelope(payload, project, "crashing", "blocked")
    assert payload["error"]["code"] == "crashing_config_missing"
    assert not derive_file(project, "crashing").exists()


def test_derive_crashing_invalid_input_failed_no_file(capsys, tmp_path) -> None:
    config = {
        "options": {"ZZ": {"min_duration_days": 1, "cost_per_day": 10}},
        "target_project_duration": 12,
    }
    project = crashing_project(tmp_path, config)
    code, payload = run_json(
        capsys,
        ["derive", "--project", str(project), "--module", "crashing", "--json"],
    )
    assert code == 1
    assert_envelope(payload, project, "crashing", "failed")
    assert payload["error"]["code"] == "crashing_invalid_input"
    assert payload["result"] is None
    assert not derive_file(project, "crashing").exists()


def test_derive_crashing_unknown_config_key_failed(capsys, tmp_path) -> None:
    config = {
        "options": {},
        "target_project_duration": 12,
        "targte_typo": 12,
    }
    project = crashing_project(tmp_path, config)
    code, payload = run_json(
        capsys,
        ["derive", "--project", str(project), "--module", "crashing", "--json"],
    )
    assert code == 1
    assert payload["status"] == "failed"
    assert payload["error"]["code"] == "invalid_crashing_config"
    assert not derive_file(project, "crashing").exists()


# ---------------------------------------------------------------------------
# ProjectLock
# ---------------------------------------------------------------------------


def _hold_lock(project: Path) -> Path:
    lock = project / ".tenderblueprint.lock"
    lock.write_text(json.dumps({"pid": 999999, "purpose": "test"}), encoding="utf-8")
    return lock


def test_derive_rcpsp_project_locked(capsys, tmp_path) -> None:
    project = rcpsp_project(tmp_path)
    _hold_lock(project)
    code, payload = run_json(
        capsys,
        ["derive", "--project", str(project), "--module", "rcpsp", "--json"],
    )
    assert code == 1
    assert payload["code"] == "project_locked"
    assert not derive_file(project, "rcpsp").exists()


def test_derive_boq_project_locked(capsys, tmp_path) -> None:
    project = boq_project(tmp_path)
    _hold_lock(project)
    code, payload = run_json(
        capsys,
        ["derive", "--project", str(project), "--module", "boq", "--json"],
    )
    assert code == 1
    assert payload["code"] == "project_locked"
    assert not derive_file(project, "boq").exists()


def test_derive_crashing_project_locked(capsys, tmp_path) -> None:
    project = crashing_project(tmp_path)
    _hold_lock(project)
    code, payload = run_json(
        capsys,
        ["derive", "--project", str(project), "--module", "crashing", "--json"],
    )
    assert code == 1
    assert payload["code"] == "project_locked"
    assert not derive_file(project, "crashing").exists()
