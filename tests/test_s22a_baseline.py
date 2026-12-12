"""S22a 保护与基线：默认缓存幂等、哨兵保留、旧缓存迁移、来源删除失效、输入哈希不变。

全部使用 tmp 合成目录与仓内合成案例；不写真实用户目录，不读取真实资料根。
真实默认缓存（仓库 .research-cache）的两次端到端运行在验收命令中执行；
本文件通过重定向 DEFAULT_DEST_BASE 与守卫级用例覆盖相同路径逻辑。
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import shutil
from pathlib import Path

import pytest

from tenderblueprint.requirements.matrix import build_response_matrix
from tenderblueprint.workflow.state import (
    ProjectError,
    guarded_rmtree,
    init_project,
    mark_owned_directory,
    reset_owned_directory,
    reset_project_output_directory,
)

ROOT = Path(__file__).resolve().parents[1]
CONTENT_SLICE_SCRIPT = ROOT / "scripts" / "e2e" / "run_content_slice.py"
PHASE9_SCRIPT = ROOT / "scripts" / "e2e" / "run_phase9_demo.py"


def _load_module(name: str, script: Path):
    spec = importlib.util.spec_from_file_location(name, script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _tree_hash(root: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(p for p in root.rglob("*") if p.is_file()):
        rel = path.relative_to(root).as_posix()
        digest.update(rel.encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def _sentinel(directory: Path, text: str = "keep-me\n") -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "sentinel.txt"
    path.write_text(text, encoding="utf-8")
    return path


def _assert_sentinel_intact(path: Path, text: str = "keep-me\n") -> None:
    assert path.is_file(), f"哨兵文件被删除: {path}"
    assert path.read_text(encoding="utf-8") == text


def _assert_unsafe_cleanup(call) -> None:
    with pytest.raises(ProjectError) as excinfo:
        call()
    assert excinfo.value.code == "unsafe_cleanup", excinfo.value


# ---------------------------------------------------------------------------
# 清理守卫：禁止根内的显式允许根（缓存根模型）与拒绝面
# ---------------------------------------------------------------------------


def test_allowed_cache_inside_forbidden_root_resets(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    allowed = repo / ".research-cache"
    target = allowed / "content-slice" / "flow-hvac-a" / "project"
    first = reset_owned_directory(
        target, allowed_roots=[allowed], ownership="marker", forbidden_roots=[repo],
        cache_roots=[allowed],
    )
    assert first.is_dir()
    assert (first / ".tenderblueprint-owned").is_file()
    _sentinel(first)
    # 二次运行幂等：已标记目录可重置，哨兵随旧产物清除，标记重建。
    again = reset_owned_directory(
        target, allowed_roots=[allowed], ownership="marker", forbidden_roots=[repo],
        cache_roots=[allowed],
    )
    assert again == first
    assert not (again / "sentinel.txt").exists()
    assert (again / ".tenderblueprint-owned").is_file()


def test_forbidden_root_rejection_surfaces_preserve_sentinels(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    allowed = repo / ".research-cache"
    allowed.mkdir(parents=True)

    # 未显式允许的禁止根后代：拒绝，哨兵保留。
    outside_allowed = _sentinel(repo / "other" / "proj")
    _assert_unsafe_cleanup(
        lambda: reset_owned_directory(
            repo / "other" / "proj",
            allowed_roots=[allowed],
            ownership="marker",
            forbidden_roots=[repo],
            cache_roots=[allowed],
        )
    )
    _assert_sentinel_intact(outside_allowed)

    # 禁止根本身与允许根本身：拒绝，哨兵保留。
    repo_sentinel = _sentinel(repo)
    _assert_unsafe_cleanup(
        lambda: guarded_rmtree(
            repo, allowed_roots=[allowed], ownership="marker", forbidden_roots=[repo],
            cache_roots=[allowed],
        )
    )
    _assert_sentinel_intact(repo_sentinel)
    allowed_sentinel = _sentinel(allowed)
    _assert_unsafe_cleanup(
        lambda: guarded_rmtree(
            allowed, allowed_roots=[allowed], ownership="marker", forbidden_roots=[repo],
            cache_roots=[allowed],
        )
    )
    _assert_sentinel_intact(allowed_sentinel)

    # 禁止根祖先（包含禁止根的目录）：拒绝，哨兵保留。
    ancestor_sentinel = _sentinel(tmp_path)
    _assert_unsafe_cleanup(
        lambda: guarded_rmtree(
            tmp_path, allowed_roots=[allowed], ownership="marker", forbidden_roots=[repo],
            cache_roots=[allowed],
        )
    )
    _assert_sentinel_intact(ancestor_sentinel)

    # 允许根等于禁止根时不豁免：禁止根后代仍拒绝（缓存根须严格位于禁止根内）。
    equal_target = allowed / "proj"
    equal_sentinel = _sentinel(equal_target)
    mark_owned_directory(equal_target)
    _assert_unsafe_cleanup(
        lambda: guarded_rmtree(
            equal_target, allowed_roots=[allowed], ownership="marker", forbidden_roots=[allowed],
            cache_roots=[allowed],
        )
    )
    _assert_sentinel_intact(equal_sentinel)


def test_input_root_sentinel_preserved(tmp_path: Path) -> None:
    root = tmp_path / "proj"
    sentinel = _sentinel(root / "input")
    _assert_unsafe_cleanup(lambda: reset_project_output_directory(root, "input"))
    _assert_sentinel_intact(sentinel)


def test_materialize_refuses_unowned_sentinel_dir(tmp_path: Path) -> None:
    # 镜像 examples 源目录形状的未归属目录：物化拒绝且不删除哨兵。
    module = _load_module("run_content_slice_s22a_guard", CONTENT_SLICE_SCRIPT)
    source_like = tmp_path / "examples" / "flow-hvac"
    sentinel = _sentinel(source_like)
    with pytest.raises(ValueError) as excinfo:
        module.materialize("flow-hvac", source_like)
    assert "unsafe_cleanup" in str(excinfo.value)
    _assert_sentinel_intact(sentinel)


def test_materialize_refuses_examples_subdir_in_repo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # S22d P1-2：--project-dir 指向 examples/flow-hvac/sub 时，即使目标
    # 父目录已列入 allowed 且 sub 内有标记/有效状态，也不豁免禁止根。
    module = _load_module("run_content_slice_s22d_examples_sub", CONTENT_SLICE_SCRIPT)
    repo = tmp_path / "repo"
    examples_case = repo / "examples" / "flow-hvac"
    sub = examples_case / "sub"
    sentinel = _sentinel(sub)
    mark_owned_directory(sub)
    init_project(sub, name="S22d examples 子目录合成项目")
    _assert_sentinel_intact(sentinel)
    # 把模块 ROOT 重定向到合成仓库，禁止根即合成 repo（不触碰真实 examples）。
    monkeypatch.setattr(module, "ROOT", repo)
    with pytest.raises(ValueError) as excinfo:
        module.materialize("flow-hvac", sub)
    assert "unsafe_cleanup" in str(excinfo.value)
    _assert_sentinel_intact(sentinel)
    assert (sub / ".tenderblueprint-owned").is_file()
    assert (sub / "project-state.json").is_file()


def test_dest_parent_allowed_does_not_exempt_forbidden(tmp_path: Path) -> None:
    # 守卫级：allowed 含目标父目录（禁止根内的 examples 子目录）时，
    # 无 cache_roots 仍拒绝；显式把该父目录声明为 cache_roots 才豁免——
    # 证明豁免只认 cache_roots 参数，不认普通 allowed。
    repo = tmp_path / "repo"
    parent = repo / "examples" / "flow-hvac"
    target = parent / "sub"
    sentinel = _sentinel(target)
    mark_owned_directory(target)
    _assert_unsafe_cleanup(
        lambda: reset_owned_directory(
            target,
            allowed_roots=[parent],
            ownership="marker",
            forbidden_roots=[repo],
        )
    )
    _assert_sentinel_intact(sentinel)
    # 显式声明该目录为缓存根时豁免成立（重置成功，标记重建）。
    migrated = reset_owned_directory(
        target,
        allowed_roots=[parent],
        ownership="marker",
        forbidden_roots=[repo],
        cache_roots=[parent],
    )
    assert migrated == target.resolve()
    assert (migrated / ".tenderblueprint-owned").is_file()


# ---------------------------------------------------------------------------
# 旧缓存迁移：无标记但有 project-state.json 可重置；任意无证明仍拒绝
# ---------------------------------------------------------------------------


def test_legacy_cache_with_project_state_migrates(tmp_path: Path) -> None:
    allowed = tmp_path / "cache"
    target = allowed / "e2e" / "project"
    target.parent.mkdir(parents=True)
    init_project(target, name="旧缓存合成项目")
    assert (target / "project-state.json").is_file()
    assert not (target / ".tenderblueprint-owned").exists()  # 标记机制引入前产物
    _sentinel(target)
    migrated = reset_owned_directory(
        target, allowed_roots=[allowed], ownership="marker"
    )
    assert migrated == target.resolve()
    assert not (migrated / "sentinel.txt").exists()
    assert (migrated / ".tenderblueprint-owned").is_file()

    # 任意无标记、无状态证明的目录仍拒绝，哨兵保留。
    unowned = allowed / "e2e" / "other"
    sentinel = _sentinel(unowned)
    _assert_unsafe_cleanup(
        lambda: reset_owned_directory(
            unowned, allowed_roots=[allowed], ownership="marker"
        )
    )
    _assert_sentinel_intact(sentinel)


@pytest.mark.parametrize(
    "state_text",
    ["", "坏 JSON\n", "{}\n", '{"schema_version": "1.0.0"}\n'],
)
def test_legacy_invalid_project_state_not_migration_proof(
    tmp_path: Path, state_text: str
) -> None:
    # S22d P1-3：无效 project-state.json（空/坏 JSON/缺必填字段）
    # 不被当作旧缓存迁移证明，哨兵保留。
    allowed = tmp_path / "cache"
    target = allowed / "e2e" / "bad-project"
    sentinel = _sentinel(target)
    (target / "project-state.json").write_text(state_text, encoding="utf-8")
    _assert_unsafe_cleanup(
        lambda: reset_owned_directory(
            target, allowed_roots=[allowed], ownership="marker"
        )
    )
    _assert_sentinel_intact(sentinel)


# ---------------------------------------------------------------------------
# 默认缓存内容切片：--no-build 两次幂等，examples 输入树哈希不变
# ---------------------------------------------------------------------------


def test_content_slice_default_cache_idempotent_and_examples_unchanged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    module = _load_module("run_content_slice_s22a_default", CONTENT_SLICE_SCRIPT)
    case_dir = ROOT / "examples" / "flow-hvac"
    before = _tree_hash(case_dir)
    cache_base = tmp_path / ".research-cache" / "content-slice"
    monkeypatch.setattr(module, "DEFAULT_DEST_BASE", cache_base)
    argv = ["--case", "flow-hvac", "--variant", "a", "--no-build"]
    assert module.main_entry(argv) == 0
    dest = cache_base / "flow-hvac-a" / "project"
    assert (dest / "summary.json").is_file()
    summary = json.loads((dest / "summary.json").read_text(encoding="utf-8"))
    assert summary["project"] == str(dest.resolve())
    assert summary["case"] == "flow-hvac"
    # S22d P2-3：摘要在发布前按最终路径生成，不含暂存/备份路径。
    summary_text = (dest / "summary.json").read_text(encoding="utf-8")
    assert ".staging-" not in summary_text
    assert ".bak-" not in summary_text
    # 二次运行：替换旧成功产物仍成功（幂等）。
    assert module.main_entry(argv) == 0
    assert (dest / "summary.json").is_file()
    summary_text2 = (dest / "summary.json").read_text(encoding="utf-8")
    assert ".staging-" not in summary_text2 and ".bak-" not in summary_text2
    assert not list(dest.parent.glob(f"{dest.name}.bak-*"))
    assert _tree_hash(case_dir) == before


def test_content_slice_failure_preserves_previous_success(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    module = _load_module("run_content_slice_s22a_failure", CONTENT_SLICE_SCRIPT)
    dest = tmp_path / "cache" / "flow-hvac-a" / "project"
    summary = module.run_slice("flow-hvac", "a", dest, build=False)
    assert Path(summary["project"]) == dest.resolve()
    old_summary_text = (dest / "summary.json").read_text(encoding="utf-8")
    manual = dest / "manual-note.txt"
    manual.write_text("手工文件保留\n", encoding="utf-8")

    def _boom(*args, **kwargs):  # 中途失败：模拟编译计划写入异常
        raise RuntimeError("合成中途失败")

    monkeypatch.setattr(module, "write_work_package_plans", _boom)
    with pytest.raises(RuntimeError, match="合成中途失败"):
        module.run_slice("flow-hvac", "a", dest, build=False)
    # 上一个成功版本与手工文件完整，暂存目录已清理。
    assert (dest / "summary.json").read_text(encoding="utf-8") == old_summary_text
    assert manual.read_text(encoding="utf-8") == "手工文件保留\n"
    assert not list(dest.parent.glob(".project.staging-*"))


def test_publish_move_failure_restores_old_and_keeps_staging(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # S22d P1-1：旧目标已备份后 shutil.move（暂存→目标）抛错时，
    # 旧版与手工哨兵完整恢复，暂存保留不删（不是唯一副本丢失），无备份残留。
    module = _load_module("run_content_slice_s22d_publishfail", CONTENT_SLICE_SCRIPT)
    dest = tmp_path / "cache" / "flow-hvac-a" / "project"
    summary = module.run_slice("flow-hvac", "a", dest, build=False)
    assert Path(summary["project"]) == dest.resolve()
    old_summary_text = (dest / "summary.json").read_text(encoding="utf-8")
    manual = dest / "manual-note.txt"
    manual.write_text("手工文件保留\n", encoding="utf-8")

    real_move = shutil.move

    def _move_boom(src, dst, *args, **kwargs):
        # 只在暂存→目标这一步失败；备份（dest→bak）与恢复（bak→dest）放行。
        if ".staging-" in str(src):
            raise OSError("合成发布失败：暂存改名目标失败")
        return real_move(src, dst, *args, **kwargs)

    monkeypatch.setattr(module.shutil, "move", _move_boom)
    with pytest.raises(OSError, match="合成发布失败"):
        module.run_slice("flow-hvac", "a", dest, build=False)
    # 旧版完整恢复（含手工文件与摘要原文）。
    assert (dest / "summary.json").read_text(encoding="utf-8") == old_summary_text
    assert manual.read_text(encoding="utf-8") == "手工文件保留\n"
    assert (dest / ".tenderblueprint-owned").is_file()
    # 暂存保留（新版副本未被失败清理删掉），备份已恢复故无 .bak- 残留。
    stagings = list(dest.parent.glob(f".{dest.name}.staging-*"))
    assert stagings, "发布失败后暂存应保留"
    assert (stagings[0] / "summary.json").is_file()
    assert not list(dest.parent.glob(f"{dest.name}.bak-*"))


def test_phase9_publish_move_failure_restores_old_and_keeps_staging(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    module = _load_module("run_phase9_demo_s22d_publishfail", PHASE9_SCRIPT)
    repo = tmp_path / "repo"
    monkeypatch.setattr(module, "ROOT", repo)
    base = repo / ".research-cache" / "e2e"
    dest = base / "project"
    dest.parent.mkdir(parents=True)
    init_project(dest, name="Phase9 发布失败旧版")
    mark_owned_directory(dest)
    manual = dest / "manual-note.txt"
    manual.write_text("手工文件保留\n", encoding="utf-8")

    staging = base / ".project.staging-cafe1234"
    staging.mkdir(parents=True)
    mark_owned_directory(staging)
    (staging / "new-output.txt").write_text("新产物\n", encoding="utf-8")

    real_move = shutil.move

    def _move_boom(src, dst, *args, **kwargs):
        if ".staging-" in str(src):
            raise OSError("合成发布失败：Phase9 暂存改名失败")
        return real_move(src, dst, *args, **kwargs)

    monkeypatch.setattr(module.shutil, "move", _move_boom)
    with pytest.raises(OSError, match="合成发布失败"):
        module._publish_staging(staging, dest)
    # 旧版与手工文件完整恢复，暂存保留新版副本，备份无残留。
    assert manual.read_text(encoding="utf-8") == "手工文件保留\n"
    assert (dest / "project-state.json").is_file()
    assert not (dest / "new-output.txt").exists()
    assert (staging / "new-output.txt").read_text(encoding="utf-8") == "新产物\n"
    assert not list(dest.parent.glob(f"{dest.name}.bak-*"))


def test_phase9_publish_helpers_legacy_and_discard(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    module = _load_module("run_phase9_demo_s22a", PHASE9_SCRIPT)
    repo = tmp_path / "repo"
    monkeypatch.setattr(module, "ROOT", repo)
    base = repo / ".research-cache" / "e2e"
    dest = base / "project"
    dest.parent.mkdir(parents=True)
    init_project(dest, name="Phase9 旧缓存")
    assert not (dest / ".tenderblueprint-owned").exists()

    staging = base / ".project.staging-deadbeef"
    staging.mkdir(parents=True)
    mark_owned_directory(staging)
    (staging / "new-output.txt").write_text("新产物\n", encoding="utf-8")
    published = module._publish_staging(staging, dest)
    assert published == dest.resolve()
    assert (published / "new-output.txt").read_text(encoding="utf-8") == "新产物\n"
    assert (published / ".tenderblueprint-owned").is_file()
    assert not (published / "project-state.json").exists()

    # 失败丢弃只删暂存，不触碰已发布目标中的哨兵。
    sentinel = _sentinel(published)
    staging2 = base / ".project.staging-cafe"
    staging2.mkdir(parents=True)
    mark_owned_directory(staging2)
    module._discard_staging(staging2)
    assert not staging2.exists()
    _assert_sentinel_intact(sentinel)


# ---------------------------------------------------------------------------
# 来源删除/不可用：强制项失效（mandatory_coverage=0），R02 分列不变
# ---------------------------------------------------------------------------


def _write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _source_entry(status: str) -> dict:
    return {
        "source_id": "src-1",
        "path": "input/tender.txt",
        "type": "txt",
        "sha256": hashlib.sha256(b"s22a-source-fixture").hexdigest(),
        "status": status,
    }


def _make_matrix_project(tmp_path: Path) -> Path:
    init_project(tmp_path, name="S22a 来源失效合成项目")
    _write_json(tmp_path / "data" / "sources.json", [_source_entry("registered")])
    _write_json(
        tmp_path / "data" / "evidence.json",
        [
            {
                "evidence_id": "ev-1",
                "source_id": "src-1",
                "locator": {"page": 1},
                "review_status": "verified",
            }
        ],
    )
    _write_json(
        tmp_path / "data" / "requirements.json",
        [
            {
                "req_id": "req-1",
                "text": "提供施工组织设计",
                "category": "MAND",
                "mandatory": True,
                "applicability": "applicable",
                "status": "verified",
                "evidence_ids": ["ev-1"],
                "target_section": "第1章",
            }
        ],
    )
    _write_json(
        tmp_path / "data" / "criteria.json",
        [
            {
                "criterion_id": "crit-1",
                "rule_text": "施工组织设计完整性",
                "max_score": 10,
                "kind": "subjective",
                "status": "scored",
                "evidence_ids": ["ev-1"],
            }
        ],
    )
    _write_json(
        tmp_path / "data" / "content_blocks.json",
        [
            {
                "block_id": "block-1",
                "chapter": "第1章",
                "requirement_ids": ["req-1"],
                "criterion_ids": ["crit-1"],
                "status": "reviewed",
            }
        ],
    )
    return tmp_path


def test_source_deletion_and_unusable_invalidate_mandatory(tmp_path: Path) -> None:
    project = _make_matrix_project(tmp_path)
    before = build_response_matrix(project)
    assert before["summary"]["mandatory_coverage"] == 1.0
    assert before["summary"]["mandatory_covered"] == 1
    assert before["summary"]["evidence_source_missing"] == 0
    before_sources_hash = before["input_sha256"]["sources.json"]
    assert before_sources_hash is not None

    def _assert_invalidated(report: dict, label: str) -> None:
        summary = report["summary"]
        assert summary["mandatory_coverage"] == 0, label
        assert summary["mandatory_covered"] == 0, label
        assert summary["criteria_covered"] == 0, label
        assert summary["blockers"] is True, label
        # R02 review_status 分列语义不变：证据仍为已审核（verified）。
        assert summary["evidence_verified"] == 1, label
        assert report["evidence_rejected"] == [], label
        assert summary["evidence_source_missing"] == 1, label
        assert report["evidence_source_missing"] == ["ev-1"], label
        assert "req-1" in {u["req_id"] for u in report["unaddressed_mandatory"]}, label
        req_row = next(r for r in report["rows"] if r["id"] == "req-1")
        assert req_row["evidence_complete"] is False, label
        assert req_row["covered"] is False, label
        codes = {i["code"] for i in report["issues"]}
        assert "evidence_source_missing" in codes, label
        assert "criterion_evidence_source_missing" in codes, label
        issue = next(i for i in report["issues"] if i["code"] == "evidence_source_missing")
        assert issue["severity"] == "error", label
        assert issue["req_id"] == "req-1", label
        assert issue["evidence_ids"] == ["ev-1"], label

    # 删除来源登记：强制覆盖归零，sources 哈希随登记变化失效旧绑定。
    _write_json(project / "data" / "sources.json", [])
    after_delete = build_response_matrix(project)
    _assert_invalidated(after_delete, "来源删除")
    assert after_delete["input_sha256"]["sources.json"] != before_sources_hash

    # 状态不可用（unparseable）同样失效。
    _write_json(project / "data" / "sources.json", [_source_entry("unparseable")])
    after_unusable = build_response_matrix(project)
    _assert_invalidated(after_unusable, "来源不可用")

    # 恢复可用登记后覆盖恢复（证明失效由来源登记驱动，非永久污染）。
    _write_json(project / "data" / "sources.json", [_source_entry("registered")])
    restored = build_response_matrix(project)
    assert restored["summary"]["mandatory_coverage"] == 1.0
    assert restored["summary"]["evidence_source_missing"] == 0
