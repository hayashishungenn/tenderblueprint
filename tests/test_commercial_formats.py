"""Phase 12 商业封闭格式适配测试（MPP 只读 / DWG->DXF 转换）。

原则（见 ADR-0050 与 docs/commercial-formats.md）：

- 全部使用合成数据与假工具（假 MPXJ 阅读器、假 worker、假 dwg2dxf/ODA 脚本），
  不读取真实资料、不含私有路径；
- 不伪造“已用 MS Project/AutoCAD 验证”：目标软件验证字段恒为 None/pending；
- 真实 MPXJ 样本（example.mpp）与真实 LibreDWG/ODA 仅在合法样本与工具
  同时存在时才执行集成测试，否则显式 skip 并说明原因；
- MPP 写回与 DWG 写回恒为 not_implemented。
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import shutil
import sys
import textwrap
import types
from pathlib import Path

import pytest

from tenderblueprint.interchange import dwg_adapter, mpp_adapter
from tenderblueprint.interchange.dwg_adapter import DwgAdapterError
from tenderblueprint.interchange.mpp_adapter import MppAdapterError

ezdxf = pytest.importorskip("ezdxf", reason="ezdxf 未安装，跳过 DWG 输出校验路径测试")


# ---------------------------------------------------------------------------
# 公共合成数据与假工具生成
# ---------------------------------------------------------------------------

# 合成原始 payload（MPXJ/worker 契约格式，字段名见 normalize_mpp_payload）
SYNTHETIC_PAYLOAD = {
    "project": {"name": "合成示例项目", "start_date": "2026-01-05T08:00:00"},
    "tasks": [
        {
            "id": "T1",
            "name": "合成任务一",
            "duration_hours": 16,
            "start": "2026-01-05T08:00:00",
            "finish": "2026-01-06T17:00:00",
            "milestone": False,
            "calendar_id": "CAL1",
            "predecessors": [],
        },
        {
            "id": "T2",
            "name": "合成任务二",
            "duration_hours": 8,
            "milestone": True,
            "predecessors": [{"id": "T1", "type": "FINISH_START", "lag_hours": 8}],
        },
    ],
    "resources": [{"id": "R1", "name": "合成工种甲", "type": "LABOR"}],
    "assignments": [{"id": "A1", "task_id": "T1", "resource_id": "R1", "units": 1.0}],
    "calendars": [{"id": "CAL1", "name": "标准日历"}],
}


def _write_dummy_mpp(tmp_path: Path) -> Path:
    path = tmp_path / "synthetic.mpp"
    path.write_bytes(b"SYNTHETIC-MPP-DUMMY-BYTES (not a real mpp file)")
    return path


def _write_fake_worker(tmp_path: Path, mode: str) -> Path:
    """生成假外部 worker 脚本：stdout 输出 payload JSON（契约见模块 docstring）。"""
    script = textwrap.dedent(
        f"""
        import json
        import sys
        import time

        MODE = {mode!r}
        PAYLOAD = json.loads({json.dumps(SYNTHETIC_PAYLOAD)!r})

        if MODE == "sleep":
            time.sleep(3)
        elif MODE == "fail":
            print("fake worker failure", file=sys.stderr)
            sys.exit(3)
        elif MODE == "badjson":
            print("this is not json")
        else:
            print(json.dumps(PAYLOAD, ensure_ascii=False))
        """
    )
    path = tmp_path / f"fake_worker_{mode}.py"
    path.write_text(script, encoding="utf-8")
    return path


def _write_fake_dwg2dxf(tmp_path: Path, mode: str) -> Path:
    """生成假 dwg2dxf 脚本，按适配层约定支持 --version 与 -o <out> <in.dwg>。"""
    script = textwrap.dedent(
        f"""
        import sys
        import time

        MODE = {mode!r}

        def main(argv):
            if "--version" in argv:
                print("dwg2dxf 0.15-fake")
                return 0
            if MODE == "sleep":
                time.sleep(3)
                return 0
            out = argv[argv.index("-o") + 1]
            if MODE == "fail":
                print("fake dwg2dxf conversion error", file=sys.stderr)
                return 3
            if MODE == "invalid":
                with open(out, "w", encoding="utf-8") as handle:
                    handle.write("not a dxf at all\\n")
                return 0
            import ezdxf
            doc = ezdxf.new("R2010", setup=True)
            doc.header["$INSUNITS"] = 4
            names = [layer.dxf.name for layer in doc.layers]
            if "A-WALL" not in names:
                doc.layers.add("A-WALL")
            doc.modelspace().add_line((0, 0), (10, 20), dxfattribs={{"layer": "A-WALL"}})
            doc.saveas(out)
            return 0

        sys.exit(main(sys.argv[1:]))
        """
    )
    path = tmp_path / f"fake_dwg2dxf_{mode}.py"
    path.write_text(script, encoding="utf-8")
    return path


def _write_fake_oda(tmp_path: Path) -> Path:
    """生成假 ODAFileConverter：参数 <in_dir> <out_dir> <version> <DXF>。"""
    script = textwrap.dedent(
        """
        import sys
        from pathlib import Path

        in_dir = Path(sys.argv[1])
        out_dir = Path(sys.argv[2])
        import ezdxf
        for dwg in sorted(in_dir.glob("*.dwg")):
            doc = ezdxf.new("R2010", setup=True)
            doc.layers.add("A-ODA")
            doc.modelspace().add_circle((5, 5), 2.0, dxfattribs={"layer": "A-ODA"})
            doc.saveas(str(out_dir / (dwg.stem + ".dxf")))
        """
    )
    path = tmp_path / "fake_odafileconverter.py"
    path.write_text(script, encoding="utf-8")
    return path


def _write_dummy_dwg(tmp_path: Path) -> Path:
    path = tmp_path / "synthetic.dwg"
    path.write_bytes(b"SYNTHETIC-DWG-DUMMY-BYTES (not a real dwg file)")
    return path


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# ---------------------------------------------------------------------------
# MPP：归一化与 provenance（假 worker 子进程路径）
# ---------------------------------------------------------------------------


def test_worker_rejects_invalid_utf8(tmp_path):
    worker = tmp_path / "bad_bytes.py"
    worker.write_text(
        "import sys\nsys.stdout.buffer.write(bytes([123,34,120,34,58,34,255,34,125]))", encoding="utf-8"
    )
    with pytest.raises(mpp_adapter.MppAdapterError, match="UTF-8") as err:
        mpp_adapter.read_mpp(_write_dummy_mpp(tmp_path), tool="worker", tool_path=worker)
    assert err.value.code == "parse_failed"


def test_read_mpp_via_worker_normalizes_ir_and_provenance(tmp_path, monkeypatch):
    monkeypatch.setenv("PYTHONIOENCODING", "gbk")
    mpp = _write_dummy_mpp(tmp_path)
    worker = _write_fake_worker(tmp_path, "ok")

    ir = mpp_adapter.read_mpp(mpp, tool="worker", tool_path=worker)

    assert ir["format"] == "mpp"
    assert ir["project"]["name"] == "合成示例项目"
    assert ir["project"]["start_date"] == "2026-01-05T08:00:00"
    tasks = {task["id"]: task for task in ir["tasks"]}
    assert tasks["T1"]["duration_hours"] == 16.0
    assert tasks["T1"]["duration_days_8h"] == 2.0
    assert tasks["T1"]["calendar_name"] == "标准日历"
    assert tasks["T1"]["resource_assignment_ids"] == ["A1"]
    # MPXJ 枚举名 FINISH_START 归一化为 FS，时距 8 小时 = 1 个 8 小时工作日
    assert tasks["T2"]["predecessors"] == [
        {"id": "T1", "type": "FS", "lag_hours": 8.0, "lag_days_8h": 1.0}
    ]
    assert ir["links"] == [
        {
            "task_id": "T2",
            "predecessor_id": "T1",
            "type": "FS",
            "lag_hours": 8.0,
            "lag_days_8h": 1.0,
        }
    ]
    assert ir["resources"] == [{"id": "R1", "name": "合成工种甲", "type": "LABOR"}]
    assert ir["assignments"][0]["task_id"] == "T1"
    assert ir["calendars"] == [{"id": "CAL1", "name": "标准日历"}]
    # 目标软件验证固定未验，不伪造 MS Project 打开结论
    assert ir["target_software_validation"] == {
        "ms_project_open_verified": None,
        "status": "pending",
    }
    provenance = ir["provenance"]
    assert provenance["tool"] == "java-worker"
    assert provenance["exit_code"] == 0
    assert provenance["input_sha256"] == _sha256(mpp)
    assert provenance["input_size_bytes"] == mpp.stat().st_size
    assert provenance["elapsed_s"] >= 0
    # IR 全部 JSON 安全
    json.dumps(ir, ensure_ascii=False)


def test_read_mpp_via_worker_nonzero_exit_is_parse_failed(tmp_path):
    mpp = _write_dummy_mpp(tmp_path)
    worker = _write_fake_worker(tmp_path, "fail")
    with pytest.raises(MppAdapterError) as excinfo:
        mpp_adapter.read_mpp(mpp, tool="worker", tool_path=worker)
    assert excinfo.value.code == "parse_failed"
    assert excinfo.value.details["exit_code"] == 3


def test_read_mpp_via_worker_bad_json_is_parse_failed(tmp_path):
    mpp = _write_dummy_mpp(tmp_path)
    worker = _write_fake_worker(tmp_path, "badjson")
    with pytest.raises(MppAdapterError) as excinfo:
        mpp_adapter.read_mpp(mpp, tool="worker", tool_path=worker)
    assert excinfo.value.code == "parse_failed"


def test_read_mpp_via_worker_timeout(tmp_path):
    mpp = _write_dummy_mpp(tmp_path)
    worker = _write_fake_worker(tmp_path, "sleep")
    with pytest.raises(MppAdapterError) as excinfo:
        mpp_adapter.read_mpp(mpp, tool="worker", tool_path=worker, timeout_s=0.3)
    assert excinfo.value.code == "timeout"
    assert excinfo.value.details["timeout_s"] == 0.3


def test_read_mpp_worker_missing_path_is_tool_missing(tmp_path):
    mpp = _write_dummy_mpp(tmp_path)
    with pytest.raises(MppAdapterError) as excinfo:
        mpp_adapter.read_mpp(
            mpp, tool="worker", tool_path=tmp_path / "no_such_worker.py"
        )
    assert excinfo.value.code == "tool_missing"


def test_read_mpp_worker_requires_tool_path(tmp_path):
    mpp = _write_dummy_mpp(tmp_path)
    with pytest.raises(MppAdapterError) as excinfo:
        mpp_adapter.read_mpp(mpp, tool="worker")
    assert excinfo.value.code == "tool_missing"
    assert excinfo.value.details["reason"] == "worker_path_required"


def test_read_mpp_jpype_missing_jar_is_tool_missing(tmp_path):
    mpp = _write_dummy_mpp(tmp_path)
    with pytest.raises(MppAdapterError) as excinfo:
        mpp_adapter.read_mpp(
            mpp, tool="mpxj", tool_path=tmp_path / "missing-mpxj.jar"
        )
    assert excinfo.value.code == "tool_missing"


def test_read_mpp_unknown_tool_is_not_implemented(tmp_path):
    mpp = _write_dummy_mpp(tmp_path)
    with pytest.raises(MppAdapterError) as excinfo:
        mpp_adapter.read_mpp(mpp, tool="aspose")
    assert excinfo.value.code == "not_implemented"
    assert excinfo.value.details["supported_tools"] == ["mpxj", "worker"]


def test_read_mpp_missing_input_is_parse_failed(tmp_path):
    with pytest.raises(MppAdapterError) as excinfo:
        mpp_adapter.read_mpp(tmp_path / "absent.mpp", tool="worker", tool_path="x.py")
    assert excinfo.value.code == "parse_failed"
    assert excinfo.value.details["reason"] == "input_missing"


def test_read_mpp_without_optional_deps_is_not_implemented(tmp_path, monkeypatch):
    """模拟 JPype1/mpxj 未安装：显式 not_implemented，含安装提示，不静默降级。"""
    mpp = _write_dummy_mpp(tmp_path)

    def _boom():
        raise ImportError("No module named 'jpype'")

    monkeypatch.setattr(mpp_adapter, "_import_jpype_stack", _boom)
    with pytest.raises(MppAdapterError) as excinfo:
        mpp_adapter.read_mpp(mpp, tool="mpxj")
    assert excinfo.value.code == "not_implemented"
    assert "extra mpp" in excinfo.value.details["install_hint"]


def test_read_mpp_without_optional_deps_real_env_skip_when_installed(tmp_path):
    """真实环境未装可选依赖时自然走 not_implemented；已装则由假阅读器测试覆盖。"""
    if (
        importlib.util.find_spec("jpype") is not None
        and importlib.util.find_spec("mpxj") is not None
    ):
        pytest.skip("JPype1/mpxj 已安装，依赖缺失路径改由 monkeypatch 测试覆盖")
    mpp = _write_dummy_mpp(tmp_path)
    with pytest.raises(MppAdapterError) as excinfo:
        mpp_adapter.read_mpp(mpp, tool="mpxj")
    assert excinfo.value.code == "not_implemented"


# ---------------------------------------------------------------------------
# MPP：假 MPXJ 阅读器（JPype 鸭子类型提取路径）
# ---------------------------------------------------------------------------


class _FakeEnum:
    def __init__(self, name: str):
        self._name = name

    def name(self) -> str:
        return self._name


class _FakeRelation:
    def __init__(self, source_task):
        self._source = source_task

    def getSourceTask(self):
        return self._source

    def getPredecessorTask(self):
        # R3.2 后适配层优先本方法（假桩同步补齐）。
        return self._source

    def getType(self):
        return _FakeEnum("FINISH_START")

    def getLag(self):
        return 8.0


class _FakeCalendar:
    def getUniqueID(self):
        return 31

    def getName(self):
        return "标准日历"


class _FakeTask:
    def __init__(self, task_id, unique_id, name, duration_hours, predecessors=None,
                 calendar=None, start=None, finish=None, milestone=False):
        self._id = task_id
        self._uid = unique_id
        self._name = name
        self._duration = duration_hours
        self._predecessors = predecessors or []
        self._calendar = calendar
        self._start = start
        self._finish = finish
        self._milestone = milestone

    def getID(self):
        return self._id

    def getUniqueID(self):
        return self._uid

    def getName(self):
        return self._name

    def getDuration(self):
        return self._duration

    def getStart(self):
        return self._start

    def getFinish(self):
        return self._finish

    def getMilestone(self):
        return self._milestone

    def getCalendar(self):
        return self._calendar

    def getResourceCalendar(self):
        return self._calendar

    def getPredecessors(self):
        return self._predecessors


class _FakeResource:
    def getUniqueID(self):
        return 11

    def getID(self):
        return 11

    def getName(self):
        return "合成工种甲"

    def getType(self):
        return _FakeEnum("WORK")


class _FakeAssignment:
    def __init__(self, task, resource):
        self._task = task
        self._resource = resource

    def getUniqueID(self):
        return 21

    def getID(self):
        return 21

    def getTask(self):
        return self._task

    def getResource(self):
        return self._resource

    def getUnits(self):
        return 100.0


class _FakeProperties:
    def getProjectTitle(self):
        return "合成示例项目"

    def getStartDate(self):
        return "2026-01-05T08:00:00"


class _FakeProject:
    def __init__(self, tasks):
        self._tasks = tasks

    def getTasks(self):
        return self._tasks

    def getResources(self):
        return [_FakeResource()]

    def getResourceAssignments(self):
        return [
            _FakeAssignment(self._tasks[0], _FakeResource())
        ]

    def getCalendars(self):
        return [_FakeCalendar()]

    def getProjectProperties(self):
        return _FakeProperties()


def _install_fake_jpype_stack(monkeypatch, tmp_path: Path, reader):
    """注入假 jpype/mpxj 与假 org.mpxj.reader 模块（reader 为阅读器类）。"""
    fake_jpype = types.ModuleType("jpype")
    fake_jpype.isJVMStarted = lambda: True  # type: ignore[attr-defined]
    fake_jpype.addClassPath = lambda *a, **k: None  # type: ignore[attr-defined]
    fake_jpype.startJVM = lambda *a, **k: None  # type: ignore[attr-defined]

    dummy_init = tmp_path / "fake_mpxj_pkg.py"
    dummy_init.write_text("# fake mpxj module\n", encoding="utf-8")
    fake_mpxj = types.ModuleType("mpxj")
    fake_mpxj.__file__ = str(dummy_init)  # type: ignore[attr-defined]

    monkeypatch.setattr(
        mpp_adapter, "_import_jpype_stack", lambda: (fake_jpype, fake_mpxj)
    )
    for package in ("org", "org.mpxj", "org.mpxj.reader"):
        module = types.ModuleType(package)
        monkeypatch.setitem(sys.modules, package, module)
    sys.modules["org.mpxj.reader"].UniversalProjectReader = reader  # type: ignore[attr-defined]


def test_read_mpp_via_fake_mpxj_reader_extracts_ir(tmp_path, monkeypatch):
    calendar = _FakeCalendar()
    task1 = _FakeTask(
        1, 91, "合成任务一", 16.0, calendar=calendar,
        start="2026-01-05T08:00:00", finish="2026-01-06T17:00:00",
    )
    task2 = _FakeTask(
        2, 92, "合成任务二", 8.0, predecessors=[_FakeRelation(task1)], milestone=True
    )

    class _Reader:
        def read(self, _path):
            return _FakeProject([task1, task2])

    _install_fake_jpype_stack(monkeypatch, tmp_path, _Reader)
    mpp = _write_dummy_mpp(tmp_path)

    ir = mpp_adapter.read_mpp(mpp, tool="mpxj")

    tasks = {task["id"]: task for task in ir["tasks"]}
    assert tasks["1"]["duration_days_8h"] == 2.0
    assert tasks["1"]["calendar_name"] == "标准日历"
    assert tasks["1"]["resource_assignment_ids"] == ["21"]
    assert tasks["2"]["predecessors"][0]["type"] == "FS"
    assert tasks["2"]["predecessors"][0]["lag_days_8h"] == 1.0
    assert ir["assignments"][0]["units"] == 100.0
    assert ir["provenance"]["tool"] == "mpxj-jpype"
    assert ir["provenance"]["exit_code"] is None
    assert ir["target_software_validation"]["status"] == "pending"
    assert ir["target_software_validation"]["ms_project_open_verified"] is None
    json.dumps(ir, ensure_ascii=False)


def test_read_mpp_via_fake_mpxj_reader_unsupported_version(tmp_path, monkeypatch):
    class _Reader:
        def read(self, _path):
            raise RuntimeError("Unsupported version: file version 12 not supported")

    _install_fake_jpype_stack(monkeypatch, tmp_path, _Reader)
    mpp = _write_dummy_mpp(tmp_path)
    with pytest.raises(MppAdapterError) as excinfo:
        mpp_adapter.read_mpp(mpp, tool="mpxj")
    assert excinfo.value.code == "unsupported_version"


def test_write_mpp_always_not_implemented(tmp_path):
    with pytest.raises(MppAdapterError) as excinfo:
        mpp_adapter.write_mpp({"tasks": []}, tmp_path / "out.mpp")
    assert excinfo.value.code == "not_implemented"
    assert "Aspose.Tasks" in excinfo.value.details["required_license"]
    assert "MSPDI" in str(excinfo.value)


def test_normalize_rejects_payload_without_tasks():
    with pytest.raises(MppAdapterError) as excinfo:
        mpp_adapter.normalize_mpp_payload({"project": {}})
    assert excinfo.value.code == "parse_failed"


def test_normalize_rejects_assignment_without_resource():
    # S57.3 真实探针回归：MPXJ 对材料类/未指派行返回空 resource，
    # 整表抛错会丢弃全部任务；缺 resource 行显式跳过并计数，不静默丢弃。
    payload = {
        "tasks": [{"id": "T1"}],
        "assignments": [{"id": "A1", "task_id": "T1"}],
    }
    ir = mpp_adapter.normalize_mpp_payload(payload)
    assert ir["assignments"] == []
    assert ir["skipped_assignments"] == [{"index": 0, "reason": "missing_resource_id"}]
    assert len(ir["tasks"]) == 1


def test_normalize_skips_bad_assignments_keeps_good():
    payload = {
        "tasks": [{"id": "T1"}, {"id": "T2"}],
        "resources": [{"id": "R1", "name": "合成工种"}],
        "assignments": [
            {"id": "A1", "task_id": "T1", "resource_id": "R1", "units": 1.0},
            {"id": "A2", "resource_id": "R1"},
            {"id": "A3", "task_id": "T2"},
        ],
    }
    ir = mpp_adapter.normalize_mpp_payload(payload)
    assert [a["id"] for a in ir["assignments"]] == ["A1"]
    assert ir["skipped_assignments"] == [
        {"index": 1, "reason": "missing_task_id"},
        {"index": 2, "reason": "missing_resource_id"},
    ]
    assert ir["tasks"][0]["resource_assignment_ids"] == ["A1"]


def test_mpp_real_sample_integration_if_legally_available(tmp_path):
    """仅当合法取得 MPXJ 自带 example.mpp 样本且 JPype1/mpxj 就绪时才跑真实读取。"""
    import os

    sample = None
    env_sample = os.environ.get("TENDERBLUEPRINT_TEST_MPP_SAMPLE")
    if env_sample and Path(env_sample).is_file():
        sample = Path(env_sample)
    else:
        fixture = Path(__file__).parent / "fixtures" / "example.mpp"
        if fixture.is_file():
            sample = fixture
    if sample is None:
        pytest.skip(
            "未合法取得 MPXJ example.mpp 样本（且未设置 "
            "TENDERBLUEPRINT_TEST_MPP_SAMPLE），跳过真实 MPP 集成测试"
        )
    if (
        importlib.util.find_spec("jpype") is None
        or importlib.util.find_spec("mpxj") is None
    ):
        pytest.skip("JPype1/mpxj 未安装（uv sync --extra mpp），跳过真实 MPP 读取")
    ir = mpp_adapter.read_mpp(sample, tool="mpxj")
    assert ir["format"] == "mpp"
    assert ir["provenance"]["input_sha256"]
    # 真实样本下也不得伪造 MS Project 验证结论
    assert ir["target_software_validation"] == {
        "ms_project_open_verified": None,
        "status": "pending",
    }


# ---------------------------------------------------------------------------
# DWG：假 dwg2dxf / ODA 子进程路径
# ---------------------------------------------------------------------------


def test_convert_dwg_to_dxf_libredwg_success(tmp_path):
    dwg = _write_dummy_dwg(tmp_path)
    fake = _write_fake_dwg2dxf(tmp_path, "ok")
    out_dir = tmp_path / "dxf-out"

    result = dwg_adapter.convert_dwg_to_dxf(dwg, out_dir, tool_path=fake)

    dxf_out = out_dir / "synthetic.dxf"
    assert result["dxf_path"] == str(dxf_out)
    assert dxf_out.is_file()
    assert result["measurement_allowed"] is False
    assert result["scale"]["measurement_allowed"] is False
    assert "A-WALL" in result["layers"]
    assert result["units"] == {"code": 4, "name": "mm"}
    assert result["entity_type_counts"].get("LINE") == 1
    assert result["entity_count"] == 1
    assert result["source_sha256"] == _sha256(dwg)
    assert result["dxf_sha256"] == _sha256(dxf_out)
    assert "LibreDWG" in result["tool"]["name"]
    assert result["tool"]["version"] == "dwg2dxf 0.15-fake"
    assert result["provenance"]["exit_code"] == 0
    assert result["target_software_validation"] == {
        "auto_cad_open_verified": None,
        "status": "pending",
    }
    json.dumps(result, ensure_ascii=False)


def test_convert_dwg_to_dxf_invalid_output_is_dxf_invalid(tmp_path):
    dwg = _write_dummy_dwg(tmp_path)
    fake = _write_fake_dwg2dxf(tmp_path, "invalid")
    with pytest.raises(DwgAdapterError) as excinfo:
        dwg_adapter.convert_dwg_to_dxf(dwg, tmp_path / "out", tool_path=fake)
    assert excinfo.value.code == "dxf_invalid"


def test_convert_dwg_to_dxf_nonzero_exit_is_conversion_failed(tmp_path):
    dwg = _write_dummy_dwg(tmp_path)
    fake = _write_fake_dwg2dxf(tmp_path, "fail")
    with pytest.raises(DwgAdapterError) as excinfo:
        dwg_adapter.convert_dwg_to_dxf(dwg, tmp_path / "out", tool_path=fake)
    assert excinfo.value.code == "conversion_failed"
    assert excinfo.value.details["exit_code"] == 3


def test_convert_dwg_to_dxf_timeout(tmp_path):
    dwg = _write_dummy_dwg(tmp_path)
    fake = _write_fake_dwg2dxf(tmp_path, "sleep")
    with pytest.raises(DwgAdapterError) as excinfo:
        dwg_adapter.convert_dwg_to_dxf(
            dwg, tmp_path / "out", tool_path=fake, timeout_s=0.3
        )
    assert excinfo.value.code == "timeout"


def test_convert_dwg_to_dxf_missing_tool_path_is_tool_missing(tmp_path):
    dwg = _write_dummy_dwg(tmp_path)
    with pytest.raises(DwgAdapterError) as excinfo:
        dwg_adapter.convert_dwg_to_dxf(
            dwg, tmp_path / "out", tool_path=tmp_path / "no_such_dwg2dxf.py"
        )
    assert excinfo.value.code == "tool_missing"


def test_convert_dwg_to_dxf_auto_without_any_tool_is_tool_missing(tmp_path, monkeypatch):
    dwg = _write_dummy_dwg(tmp_path)
    monkeypatch.setattr(shutil, "which", lambda _name: None)
    with pytest.raises(DwgAdapterError) as excinfo:
        dwg_adapter.convert_dwg_to_dxf(dwg, tmp_path / "out")
    assert excinfo.value.code == "tool_missing"


def test_convert_dwg_to_dxf_missing_input_is_conversion_failed(tmp_path):
    fake = _write_fake_dwg2dxf(tmp_path, "ok")
    with pytest.raises(DwgAdapterError) as excinfo:
        dwg_adapter.convert_dwg_to_dxf(
            tmp_path / "absent.dwg", tmp_path / "out", tool_path=fake
        )
    assert excinfo.value.code == "conversion_failed"
    assert excinfo.value.details["reason"] == "input_missing"


def test_convert_dwg_to_dxf_ezdxf_missing_is_tool_missing(tmp_path, monkeypatch):
    dwg = _write_dummy_dwg(tmp_path)
    fake = _write_fake_dwg2dxf(tmp_path, "ok")
    monkeypatch.setitem(sys.modules, "ezdxf", None)
    with pytest.raises(DwgAdapterError) as excinfo:
        dwg_adapter.convert_dwg_to_dxf(dwg, tmp_path / "out", tool_path=fake)
    assert excinfo.value.code == "tool_missing"
    assert "ezdxf" in excinfo.value.details["reason"]


def test_convert_dwg_to_dxf_oda_blocked_without_license(tmp_path):
    dwg = _write_dummy_dwg(tmp_path)
    with pytest.raises(DwgAdapterError) as excinfo:
        dwg_adapter.convert_dwg_to_dxf(dwg, tmp_path / "out", tool="oda")
    assert excinfo.value.code == "blocked_no_license"
    assert "ODA" in excinfo.value.details["required_license"]


def test_convert_dwg_to_dxf_oda_blocked_in_auto_when_only_oda_found(tmp_path, monkeypatch):
    dwg = _write_dummy_dwg(tmp_path)

    def fake_which(name):
        return "/fake/bin/ODAFileConverter" if name == "ODAFileConverter" else None

    monkeypatch.setattr(shutil, "which", fake_which)
    with pytest.raises(DwgAdapterError) as excinfo:
        dwg_adapter.convert_dwg_to_dxf(dwg, tmp_path / "out", tool="auto")
    assert excinfo.value.code == "blocked_no_license"
    assert excinfo.value.details["reason"] == "oda_found_license_unconfirmed"


def test_convert_dwg_to_dxf_oda_missing_binary_is_tool_missing(tmp_path, monkeypatch):
    dwg = _write_dummy_dwg(tmp_path)
    monkeypatch.setattr(shutil, "which", lambda _name: None)
    with pytest.raises(DwgAdapterError) as excinfo:
        dwg_adapter.convert_dwg_to_dxf(
            dwg, tmp_path / "out", tool="oda", commercial_license_confirmed=True
        )
    assert excinfo.value.code == "tool_missing"


def test_convert_dwg_to_dxf_oda_success_with_license_confirmed(tmp_path):
    dwg = _write_dummy_dwg(tmp_path)
    fake_oda = _write_fake_oda(tmp_path)
    out_dir = tmp_path / "oda-out"

    result = dwg_adapter.convert_dwg_to_dxf(
        dwg,
        out_dir,
        tool="oda",
        tool_path=fake_oda,
        commercial_license_confirmed=True,
    )

    assert result["tool"]["name"] == "ODAFileConverter"
    assert result["measurement_allowed"] is False
    assert "A-ODA" in result["layers"]
    assert result["entity_type_counts"].get("CIRCLE") == 1
    assert (out_dir / "synthetic.dxf").is_file()


def test_probe_tools_returns_both_keys():
    probed = dwg_adapter.probe_tools()
    assert set(probed) == {"dwg2dxf", "odafileconverter"}
    # 与真实 PATH 探测一致（本机通常同为 None，不得伪造存在性结论）
    assert probed["dwg2dxf"] == shutil.which("dwg2dxf")
    assert probed["odafileconverter"] == shutil.which("ODAFileConverter")


def test_write_dwg_always_not_implemented(tmp_path):
    with pytest.raises(DwgAdapterError) as excinfo:
        dwg_adapter.write_dwg({}, tmp_path / "out.dwg")
    assert excinfo.value.code == "not_implemented"
    alternatives = " ".join(excinfo.value.details["alternatives"])
    assert "ACadSharp" in alternatives


def test_dwg_real_tool_integration_if_available(tmp_path):
    """真实 LibreDWG/ODA 仅在工具与合法 DWG 样本同时就绪时执行。"""
    import os

    probed = dwg_adapter.probe_tools()
    if not probed["dwg2dxf"] and not probed["odafileconverter"]:
        pytest.skip("本机未安装 dwg2dxf/ODAFileConverter，跳过真实 DWG 转换验证")
    sample = None
    env_sample = os.environ.get("TENDERBLUEPRINT_TEST_DWG_SAMPLE")
    if env_sample and Path(env_sample).is_file():
        sample = Path(env_sample)
    else:
        fixture = Path(__file__).parent / "fixtures" / "example.dwg"
        if fixture.is_file():
            sample = fixture
    if sample is None:
        pytest.skip(
            "真实 DWG 转换工具存在但无合法 DWG 样本（ fixtures/example.dwg 或 "
            "TENDERBLUEPRINT_TEST_DWG_SAMPLE），跳过真实转换验证；"
            f"已探测工具版本路径: dwg2dxf={probed['dwg2dxf']!r}, "
            f"odafileconverter={probed['odafileconverter']!r}"
        )
    result = dwg_adapter.convert_dwg_to_dxf(
        sample,
        tmp_path / "real-out",
        commercial_license_confirmed=bool(probed["odafileconverter"]),
    )
    assert result["measurement_allowed"] is False
    assert result["target_software_validation"]["status"] == "pending"
