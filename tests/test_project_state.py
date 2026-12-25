"""项目状态、原子写入与任务锁测试。"""

from __future__ import annotations

import json
import os
import time

import pytest

from tenderblueprint.workflow.state import (
    LOCK_FILENAME,
    STATE_FILENAME,
    ProjectError,
    ProjectLock,
    atomic_write_json,
    atomic_write_text,
    init_project,
    load_state,
    safe_project_path,
    save_state,
    state_summary,
    update_stage,
)


@pytest.mark.parametrize("code", [5, 32, 33])
@pytest.mark.parametrize("writer", [atomic_write_json, atomic_write_text])
def test_transient_replace_reuses_staged_file(tmp_path, monkeypatch, writer, code):
    path = tmp_path / "review-plan.json"
    path.write_bytes(b"previous")
    replace = os.replace
    sources = []
    delays = []

    def busy(src, dst):
        assert path.read_bytes() == b"previous"
        sources.append(src)
        if len(sources) <= 3:
            error = PermissionError("temporarily locked")
            error.winerror = code
            raise error
        replace(src, dst)

    monkeypatch.setattr(os, "replace", busy)
    monkeypatch.setattr(time, "sleep", delays.append)
    writer(path, "new")
    assert len(set(sources)) == 1 and len(sources) == 4
    assert len(delays) == 3 and all(delay > 0 for delay in delays)
    assert path.read_bytes() == (b'"new"\n' if writer is atomic_write_json else b"new\n")
    assert list(tmp_path.iterdir()) == [path]


@pytest.mark.parametrize("code", [5, 87, None])
def test_replace_failure_preserves_original(tmp_path, monkeypatch, code):
    path = tmp_path / "review-plan.json"
    path.write_bytes(b"previous")
    delays = []
    error = PermissionError("persistent")
    if code is not None:
        error.winerror = code

    def denied(src, dst):
        raise error

    monkeypatch.setattr(os, "replace", denied)
    monkeypatch.setattr(time, "sleep", delays.append)
    with pytest.raises(PermissionError) as caught:
        atomic_write_json(path, {"rev": 2})
    assert caught.value is error
    if code == 5:
        assert 0 < sum(delays) < 1
    else:
        assert not delays
    assert path.read_bytes() == b"previous"
    assert list(tmp_path.iterdir()) == [path]


@pytest.mark.skipif(os.name != "nt", reason="Windows 共享删除语义")
def test_windows_review_reader_releases_after_first_denial(tmp_path, monkeypatch):
    path = tmp_path / "review-plan.json"
    atomic_write_json(path, {"rev": 1})
    with path.open("rb") as reader:
        def release(delay):
            if not reader.closed:
                assert json.load(reader) == {"rev": 1}
                reader.close()

        monkeypatch.setattr(time, "sleep", release)
        atomic_write_json(path, {"rev": 2})
        assert reader.closed
    assert json.loads(path.read_text(encoding="utf-8")) == {"rev": 2}


def test_init_creates_structure_and_state(tmp_path) -> None:
    state = init_project(tmp_path, name="某医院机电改造")
    assert state["name"] == "某医院机电改造"
    assert state["status"] == "draft"
    assert (tmp_path / STATE_FILENAME).is_file()
    for rel in ("input", "data", "typesetting/document", "deliverables/public"):
        assert (tmp_path / rel).is_dir()
    assert json.loads((tmp_path / "data" / "sources.json").read_text(encoding="utf-8")) == []
    units = json.loads((tmp_path / "data" / "units.json").read_text(encoding="utf-8"))
    assert any(u["symbol"] == "m" for u in units)
    summary = state_summary(tmp_path)
    assert summary["name"] == "某医院机电改造"
    assert summary["stages"]["ingest"] == "not_started"


def test_init_refuses_overwrite(tmp_path) -> None:
    init_project(tmp_path)
    with pytest.raises(ProjectError) as exc:
        init_project(tmp_path)
    assert exc.value.code == "project_exists"


def test_lock_is_exclusive_and_released(tmp_path) -> None:
    init_project(tmp_path)
    with ProjectLock(tmp_path, purpose="test"):
        assert (tmp_path / LOCK_FILENAME).exists()
        with pytest.raises(ProjectError) as exc:
            with ProjectLock(tmp_path, purpose="second"):
                pass
        assert exc.value.code == "project_locked"
    assert not (tmp_path / LOCK_FILENAME).exists()
    with ProjectLock(tmp_path):
        pass


def test_update_stage_persists(tmp_path) -> None:
    init_project(tmp_path)
    state = update_stage(
        tmp_path,
        "ingest",
        "completed",
        artifacts=[{"artifact_id": "a1", "path": "analysis/index.json"}],
    )
    assert state["stages"]["ingest"]["status"] == "completed"
    assert state["stages"]["ingest"]["finished_at"]
    assert load_state(tmp_path)["stages"]["ingest"]["status"] == "completed"


def test_unknown_stage_rejected(tmp_path) -> None:
    init_project(tmp_path)
    with pytest.raises(ProjectError) as exc:
        update_stage(tmp_path, "nonexistent", "completed")
    assert exc.value.code == "unknown_stage"


def test_safe_project_path(tmp_path) -> None:
    inside = safe_project_path(tmp_path, "data/sources.json")
    assert inside == (tmp_path / "data/sources.json").resolve()
    for bad in ("../outside.json", "/etc/passwd", "C:\\Windows\\win.ini"):
        with pytest.raises(ProjectError) as exc:
            safe_project_path(tmp_path, bad)
        assert exc.value.code == "unsafe_path"


@pytest.mark.parametrize(
    "bad",
    [
        r"C:\Windows\win.ini",
        "C:/Windows/win.ini",
        r"c:\windows\win.ini",
        "C:foo",
        r"C:..\outside.json",
        r"\\server\share\x",
        "//server/share/x",
        r"\Windows\win.ini",
        "/etc/passwd",
        "../outside.json",
        r"..\outside.json",
        "data/../../outside.json",
        r"data\..\..\outside.json",
        "data/../..\\outside.json",
        "a/b/../../../outside.json",
    ],
)
def test_safe_project_path_rejects_windows_absolute_on_any_host(tmp_path, bad) -> None:
    with pytest.raises(ProjectError) as exc:
        safe_project_path(tmp_path, bad)
    assert exc.value.code == "unsafe_path"


def test_safe_project_path_accepts_portable_relative_paths(tmp_path) -> None:
    cases = [
        ("data/sources.json", ("data", "sources.json")),
        (r"data\sources.json", ("data", "sources.json")),
        ("data/./sources.json", ("data", "sources.json")),
        ("./data/sources.json", ("data", "sources.json")),
        ("data/sub/../sources.json", ("data", "sources.json")),
        (r"a/b\c.json", ("a", "b", "c.json")),
    ]
    for relative, parts in cases:
        expected = tmp_path.joinpath(*parts).resolve()
        assert safe_project_path(tmp_path, relative) == expected


def test_invalid_state_detected(tmp_path) -> None:
    init_project(tmp_path)
    path = tmp_path / STATE_FILENAME
    state = json.loads(path.read_text(encoding="utf-8"))
    state["stages"]["ingest"]["status"] = "bad_status"
    path.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(ProjectError) as exc:
        load_state(tmp_path)
    assert exc.value.code == "state_schema"


def test_save_state_validates(tmp_path) -> None:
    init_project(tmp_path)
    state = load_state(tmp_path)
    state["name"] = ""
    with pytest.raises(ProjectError) as exc:
        save_state(tmp_path, state)
    assert exc.value.code == "invalid_state"


def test_atomic_write_leaves_no_temp_files(tmp_path) -> None:
    target = tmp_path / "out" / "data.json"
    atomic_write_json(target, {"b": 2, "a": 1})
    assert json.loads(target.read_text(encoding="utf-8")) == {"b": 2, "a": 1}
    assert [p.name for p in target.parent.iterdir()] == ["data.json"]
