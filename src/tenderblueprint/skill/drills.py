"""S48 六类交接演练核心实现（合成数据，脚本只做参数转发）。

演练：全新安装（仓外 wheel + venv）、地域切换、需求变化、历史复用、
低负载、失败恢复。全部只写调用方给定的工作目录，不联网下载模型、
不上传外部服务；全新安装使用本机已缓存的 uv 依赖，失败如实返回
``blocked``/``failed`` 与原因，不伪造通过。
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import traceback
from pathlib import Path

from .capability import (
    assert_module_usable,
    find_private_leaks,
    probe_capabilities,
    probe_private_library,
)
from .region import compare_region_profiles, region_switch_invalidation
from .state import (
    SkillStateError,
    build_status_message,
    invalidate_affected,
    load_last_good,
    load_state,
    mark_completed,
    new_state,
    record_failure,
    record_manual_edit,
    register_evidence,
    register_signoff,
    resolve_three_way,
    save_state,
    set_page_index,
    three_way_diff,
)

def _detect_repo_root() -> Path | None:
    """校验源码仓布局后返回仓库根；仓外 wheel 环境返回 None。"""
    candidate = Path(__file__).resolve().parents[3]
    if (candidate / "pyproject.toml").is_file() and (candidate / "skills" / "tenderblueprint" / "SKILL.md").is_file():
        return candidate
    return None


REPO_ROOT = _detect_repo_root()


def _write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# ---------------------------------------------------------------------------
# 合成项目生成（纯模板 / 单章 / 双模式），供仓外安装与失败恢复演练复用
# ---------------------------------------------------------------------------

def _doc_config(title: str, chapters: list[tuple[str, str]]) -> dict:
    return {
        "title": title, "subtitle": "施工组织设计（合成草稿）",
        "tenderer": "S48合成投标人", "date": "2026年12月", "bid_mode": "bright",
        "font_body": "SimSun", "font_heading": "SimHei", "max_pages": None,
        "chapters": [{"id": cid, "title": title_, "path": f"chapters/{cid}.typ"} for cid, title_ in chapters],
    }


def _visual_config(title: str) -> dict:
    return {
        "title": title, "subtitle": "施工组织与工序（合成草稿）",
        "width_cm": 33.867, "height_cm": 19.05, "margin_cm": 1.2,
        "font_family": "Source Han Sans", "font_size_pt": 10,
        "page_numbering": True, "max_pages": None,
        "pages": [
            {"id": "cover", "title": "项目概况", "path": "pages/01.typ"},
            {"id": "process", "title": "施工工序", "path": "pages/02.typ"},
        ],
    }


def _chapter_typ(block_id: str, heading: str, body: str) -> str:
    return (
        '#import "../base.typ": tb-block\n'
        f'#tb-block("{block_id}")\n\n= {heading}\n\n{body}\n'
    )


def _pages_typ() -> tuple[str, str]:
    p1 = (
        '#import "../base.typ": tb-kicker, tb-title\n'
        "#tb-kicker[01 / 项目概况]\n#tb-title[S48合成项目概况]\n"
    )
    p2 = (
        '#import "../base.typ": tb-kicker, tb-title, tb-card\n'
        "#tb-kicker[02 / 施工工序]\n#tb-title[S48合成主工序]\n"
        "#grid(columns: (1fr, 1fr), gutter: 12pt, "
        "tb-card([基层处理], [合成工序]), tb-card([验收], [合成检查]))\n"
    )
    return p1, p2


def make_document_project(base: Path, name: str, heading: str, body: str) -> Path:
    from ..workflow.state import init_project

    base.mkdir(parents=True, exist_ok=True)
    init_project(base, name=name)
    _write_json(base / "data" / "document_config.json", _doc_config(f"{name}技术标", [("01", heading)]))
    (base / "chapters").mkdir(parents=True, exist_ok=True)
    (base / "chapters" / "01.typ").write_text(_chapter_typ("s48-block-1", heading, body), encoding="utf-8")
    return base


def make_visual_project(base: Path, name: str) -> Path:
    from ..workflow.state import init_project

    base.mkdir(parents=True, exist_ok=True)
    init_project(base, name=name)
    _write_json(base / "data" / "visual_config.json", _visual_config(f"{name}技术图册"))
    (base / "pages").mkdir(parents=True, exist_ok=True)
    p1, p2 = _pages_typ()
    (base / "pages" / "01.typ").write_text(p1, encoding="utf-8")
    (base / "pages" / "02.typ").write_text(p2, encoding="utf-8")
    return base


def make_dual_project(base: Path, name: str) -> Path:
    from ..workflow.state import init_project

    base.mkdir(parents=True, exist_ok=True)
    init_project(base, name=name)
    _write_json(base / "data" / "document_config.json", _doc_config(f"{name}技术标", [("01", "工程概况")]))
    _write_json(base / "data" / "visual_config.json", _visual_config(f"{name}技术图册"))
    (base / "chapters").mkdir(parents=True, exist_ok=True)
    (base / "pages").mkdir(parents=True, exist_ok=True)
    (base / "chapters" / "01.typ").write_text(
        _chapter_typ("s48-dual-1", "工程概况", "本项目为合成双模式项目，文字稿与图册同源。"), encoding="utf-8"
    )
    p1, p2 = _pages_typ()
    (base / "pages" / "01.typ").write_text(p1, encoding="utf-8")
    (base / "pages" / "02.typ").write_text(p2, encoding="utf-8")
    return base


def _build_summary(project: Path, mode: str) -> dict:
    if mode == "document":
        from ..typesetting.document import build_document

        report = build_document(project)
        pdf_rel = "build/document/main.pdf"
    else:
        from ..typesetting.visual import build_visual

        report = build_visual(project)
        pdf_rel = "build/visual/main.pdf"
    pdf = project / pdf_rel
    return {
        "pdf_exists": pdf.is_file(),
        "pdf": str(pdf) if pdf.is_file() else None,
        "pages": report.get("pages"),
        "blockers": bool(report.get("blockers")),
        "issues": [str(i.get("code")) for i in (report.get("issues") or []) if isinstance(i, dict)],
    }


def generate_and_build_projects(base: Path) -> dict:
    """在当前解释器下生成纯模板/单章/双模式并编译（仓外 runner 调用）。"""
    base = Path(base)
    base.mkdir(parents=True, exist_ok=True)
    pure = make_document_project(
        base / "pure-template", "S48纯模板", "纯模板占位章节",
        "本章为合成纯模板占位内容，不含招标要求。",
    )
    single = make_document_project(
        base / "single-chapter", "S48单章", "屋面防水做法",
        "本章为合成单章示例，做法参数待核实，不引用未核实规范数值。",
    )
    dual = make_dual_project(base / "dual-mode", "S48双模式")
    return {
        "pure_template": _build_summary(pure, "document"),
        "single_chapter": _build_summary(single, "document"),
        "dual_document": _build_summary(dual, "document"),
        "dual_visual": _build_summary(dual, "visual"),
    }


def _run(cmd: list[str], cwd: Path, timeout: int, env: dict | None = None) -> dict:
    try:
        proc = subprocess.run(
            cmd, cwd=str(cwd), capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=timeout, env=env,
        )
        return {
            "returncode": proc.returncode,
            "stdout_tail": (proc.stdout or "")[-2000:],
            "stderr_tail": (proc.stderr or "")[-2000:],
        }
    except subprocess.TimeoutExpired as exc:
        return {"returncode": None, "stdout_tail": "", "stderr_tail": f"timeout after {timeout}s: {exc}"}
    except OSError as exc:
        return {"returncode": None, "stdout_tail": "", "stderr_tail": str(exc)}


def _venv_python(venv: Path) -> Path:
    if sys.platform.startswith("win"):
        return venv / "Scripts" / "python.exe"
    return venv / "bin" / "python"


def write_venv_runner(workdir: Path) -> Path:
    runner = workdir / "run_s48_generation.py"
    runner.write_text(
        "import json, sys\n"
        "from pathlib import Path\n"
        "import tenderblueprint\n"
        "from tenderblueprint.skill.drills import generate_and_build_projects\n"
        "out = Path(sys.argv[1])\n"
        "result = generate_and_build_projects(out / 'projects')\n"
        "result['tenderblueprint_file'] = tenderblueprint.__file__\n"
        "(out / 'generation-result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')\n"
        "print(json.dumps(result, ensure_ascii=False))\n",
        encoding="utf-8",
    )
    return runner


def _new_run(parent: Path) -> Path:
    """每轮独占新目录，保留已有文件和上轮演练产物。"""
    parent = Path(parent)
    parent.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(dir=parent, prefix="s48-"))


def fresh_install_drill(workdir: Path, *, install_timeout: int = 600, build_timeout: int = 600) -> dict:
    """uv build → 仓外临时 venv 安装 wheel → 断开源码生成三类草稿。"""
    workdir = _new_run(workdir)
    details: dict = {"synthetic": True}
    if REPO_ROOT is None:
        return {"status": "blocked", "reason": "source_repo_not_found", "details": details}
    uv = shutil.which("uv")
    if uv is None:
        return {"status": "blocked", "reason": "uv_not_found", "details": details}
    dist = workdir / "dist"
    build = _run([uv, "build", "--wheel", "--out-dir", str(dist)], cwd=REPO_ROOT, timeout=build_timeout)
    details["build"] = build
    wheels = sorted(dist.glob("*.whl")) if dist.is_dir() else []
    if build["returncode"] != 0 or not wheels:
        return {"status": "blocked", "reason": "wheel_build_failed", "details": details}
    wheel = wheels[0]
    details["wheel"] = str(wheel)
    venv = workdir / "venv"
    create = _run([uv, "venv", str(venv)], cwd=workdir, timeout=180)
    details["venv_create"] = create
    if create["returncode"] != 0:
        return {"status": "blocked", "reason": "venv_create_failed", "details": details}
    vpy = _venv_python(venv)
    install = _run(
        [uv, "pip", "install", "--python", str(vpy), str(wheel)],
        cwd=workdir, timeout=install_timeout,
    )
    details["install"] = install
    if install["returncode"] != 0:
        return {"status": "blocked", "reason": "wheel_install_failed", "details": details}

    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    check = _run(
        [str(vpy), "-c",
         "import tenderblueprint, json; from tenderblueprint.resources import resource_root;"
         "print(json.dumps({'file': tenderblueprint.__file__, 'templates': str(resource_root('templates'))}))"],
        cwd=workdir, timeout=120, env=env,
    )
    details["import_check"] = check
    try:
        imported = json.loads((check.get("stdout_tail") or "").strip().splitlines()[-1])
    except Exception:
        imported = {}
    details["imported_from"] = imported.get("file")
    if check["returncode"] != 0 or "site-packages" not in str(imported.get("file") or ""):
        return {"status": "failed", "reason": "import_not_from_installed_wheel", "details": details}
    if REPO_ROOT is not None and str(REPO_ROOT) in str(imported.get("file") or ""):
        return {"status": "failed", "reason": "import_from_source_tree", "details": details}

    runner = write_venv_runner(workdir)
    generation = _run([str(vpy), str(runner), str(workdir)], cwd=workdir, timeout=600, env=env)
    details["generation_run"] = generation
    result_path = workdir / "generation-result.json"
    if generation["returncode"] != 0 or not result_path.is_file():
        return {"status": "failed", "reason": "generation_failed", "details": details}
    result = json.loads(result_path.read_text(encoding="utf-8"))
    details["projects"] = result
    ok = all(
        bool((result.get(k) or {}).get("pdf_exists"))
        for k in ("pure_template", "single_chapter", "dual_document", "dual_visual")
    )
    return {"status": "passed" if ok else "failed", "reason": "" if ok else "pdf_missing", "details": details}


# ---------------------------------------------------------------------------
# 地域切换 / 需求变化
# ---------------------------------------------------------------------------

_SYNTHETIC_PROFILES = {
    "jiangsu_residence": {
        "location": "江苏", "building_type": "住宅", "synthetic": True,
        "verification": "pending_verification",
        "standards": ["SYN-NATIONAL-PENDING", "SYN-JS-LOCAL-PENDING"],
        "local_rules": ["SYN-JS-RULE-A"],
        "material_candidates": ["synthetic-coating", "synthetic-membrane"],
        "forbidden_materials": [], "scoring": {"SYN-C1": 10, "SYN-C2": 10},
        "page_limit": 80,
    },
    "shanghai_factory": {
        "location": "上海", "building_type": "厂房", "synthetic": True,
        "verification": "pending_verification",
        "standards": ["SYN-NATIONAL-PENDING", "SYN-SH-LOCAL-PENDING"],
        "local_rules": ["SYN-SH-RULE-A"],
        "material_candidates": ["synthetic-coating"],
        "forbidden_materials": ["synthetic-membrane"], "scoring": {"SYN-C1": 12, "SYN-C2": 8},
        "page_limit": 60,
    },
    "zhejiang_residence": {
        "location": "浙江", "building_type": "住宅", "synthetic": True,
        "verification": "pending_verification",
        "standards": ["SYN-NATIONAL-PENDING", "SYN-ZJ-LOCAL-PENDING"],
        "local_rules": [],
        "material_candidates": ["synthetic-coating", "synthetic-tile"],
        "forbidden_materials": [], "scoring": {"SYN-C1": 10, "SYN-C3": 10},
        "page_limit": 80,
    },
}


def _completed_state(project_id: str = "SYN-P1") -> dict:
    digests = {cat: f"v1-{cat}" for cat in (
        "inputs", "templates", "rules", "standards",
        "requirements", "scoring", "material_policy", "page_limit",
    )}
    state = new_state(project_id, digests)
    for step in (
        "input_registration", "effective_requirements", "standard_check",
        "material_selection", "outline_and_length", "content_and_figures",
        "compile_review", "delivery_record",
    ):
        mark_completed(state, step, outputs=[f"{step}.out"])
    register_evidence(state, "EV-REQ", ["requirements"])
    register_evidence(state, "EV-SCORE", ["scoring"])
    register_evidence(state, "EV-MAT", ["material_policy"])
    register_signoff(state, "SO-DELIVERY", "delivery_record", ["scoring", "page_limit"])
    set_page_index(state, [
        {"step": "outline_and_length", "page": 2, "block_id": "outline-1"},
        {"step": "content_and_figures", "page": 3, "block_id": "content-1"},
    ])
    record_manual_edit(state, "content_and_figures", "manual-v1", "合成人工修改")
    return state


def region_switch_drill() -> dict:
    page_index = {"synthetic-membrane": [3], "SYN-C1": [2], "SYN-C2": [4]}
    js, sh, zj = (_SYNTHETIC_PROFILES[k] for k in ("jiangsu_residence", "shanghai_factory", "zhejiang_residence"))
    cmp1 = compare_region_profiles(js, sh, page_index)
    cmp2 = compare_region_profiles(sh, zj, page_index)
    state = _completed_state()
    invalidation = region_switch_invalidation(state, cmp1)
    passed = bool(
        cmp1["standards"]["added"] and cmp1["scoring_changed"]
        and cmp1["material_candidates"]["removed"]
        and cmp2["scoring_changed"] and cmp2["building_type_changed"]
        and "standards" in cmp1["changed_categories"]
        and cmp1["affected_pages"]
        and invalidation["invalidated_steps"]
        and cmp1["synthetic"] and cmp1["must_confirm"]
    )
    return {
        "status": "passed" if passed else "failed", "reason": "",
        "details": {"jiangsu_to_shanghai": cmp1, "shanghai_to_zhejiang": cmp2, "invalidation": invalidation},
    }


def requirement_change_drill() -> dict:
    changes = {
        "score_change": {"scoring": "v2-scoring"},
        "disable_material": {"material_policy": "v2-material"},
        "cancel_criterion": {"scoring": "v2-scoring", "requirements": "v2-requirements"},
        "page_limit_change": {"page_limit": 40},
    }
    reports: dict = {}
    for name, changed in changes.items():
        state = _completed_state()
        reports[name] = invalidate_affected(state, changed, reason=name)
    passed = bool(
        "material_selection" in reports["score_change"]["invalidated_steps"]
        and "standard_check" in reports["score_change"]["preserved_steps"]
        and "EV-SCORE" in reports["score_change"]["expired_evidence_ids"]
        and "EV-MAT" in reports["disable_material"]["expired_evidence_ids"]
        and "effective_requirements" in reports["cancel_criterion"]["invalidated_steps"]
        and "EV-REQ" in reports["cancel_criterion"]["expired_evidence_ids"]
        and "outline_and_length" in reports["page_limit_change"]["invalidated_steps"]
        and "material_selection" in reports["page_limit_change"]["preserved_steps"]
        and reports["page_limit_change"]["stale_pages"] == [2, 3]
        and "SO-DELIVERY" in reports["page_limit_change"]["expired_signoff_ids"]
        and reports["score_change"]["preserved_manual_edits"] == ["content_and_figures"]
    )
    return {"status": "passed" if passed else "failed", "reason": "", "details": reports}


# ---------------------------------------------------------------------------
# 历史复用 / 低负载 / 失败恢复
# ---------------------------------------------------------------------------

def private_reuse_drill(workdir: Path) -> dict:
    from ..distill.package import (
        build_release, rebuild_catalog, revoke_module, validate_release,
    )
    from .capability import SkillEntryError

    workdir = _new_run(workdir)
    if REPO_ROOT is None:
        return {"status": "blocked", "reason": "source_repo_not_found", "details": {"synthetic": True}}
    source_ws = REPO_ROOT / "examples" / "distill-roof" / "expected"
    workspace = workdir / "workspace-original"
    shutil.copytree(source_ws, workspace)
    library = workdir / "lib"
    build_release(workspace, library, "1.0.0", package_kind="private", created_at="2026-12-12T00:00:00Z")
    hidden = workdir / "workspace-hidden"
    workspace.rename(hidden)  # 断开原件后仅从有效私有包重建/校验

    report = validate_release(library)
    rebuilt = rebuild_catalog(library, write=False)
    release = library / "releases" / "1.0.0"
    body_text = (release / "modules" / "roof.waterproof" / "body.md").read_text(encoding="utf-8")
    leaks = find_private_leaks(
        [body_text], private_paths=[str(hidden), str(library), str(source_ws)]
    )
    probe_before = probe_private_library(library)
    revoke = revoke_module(library, "roof.waterproof", "S48合成撤销演练")
    probe_after = probe_private_library(library)
    refused = False
    try:
        assert_module_usable(probe_after, "roof.waterproof")
    except SkillEntryError as exc:
        refused = exc.code == "module_revoked"

    passed = bool(
        report.get("ok")
        and "roof.waterproof" in (report.get("available_module_ids") or [])
        and "roof.waterproof" in rebuilt.get("available_module_ids", [])
        and not leaks
        and probe_before["status"] == "available"
        and "roof.waterproof" not in probe_after["available_module_ids"]
        and refused
    )
    return {
        "status": "passed" if passed else "failed", "reason": "",
        "details": {
            "original_disconnected": hidden.is_dir() and not workspace.exists(),
            "available_before": probe_before.get("available_module_ids"),
            "revoked_module_ids": probe_after.get("revoked_module_ids"),
            "public_leaks": leaks,
            "revoked_refused": refused,
            "revocation": {k: revoke.get(k) for k in ("module_id", "available_module_ids")},
        },
    }


def low_load_drill(workdir: Path) -> dict:
    workdir = _new_run(workdir)
    probe = probe_capabilities(workdir / "missing-private-library")
    ll = probe.get("low_load") or {}
    passed = bool(
        ll.get("ocr_enabled") is False
        and ll.get("gpu_required") is False
        and ll.get("local_model_loaded") is False
        and ll.get("external_upload") is False
        and ll.get("silent_download") is False
        and "private_library:missing" in (probe.get("missing_resources") or [])
    )
    return {
        "status": "passed" if passed else "failed", "reason": "",
        "details": {
            "low_load": ll,
            "missing_resources": probe.get("missing_resources"),
            "template_usable_without_private": probe.get("template_usable_without_private"),
            "private_status": (probe.get("private_library") or {}).get("status"),
        },
    }


def failure_recovery_drill(workdir: Path) -> dict:
    workdir = _new_run(workdir)
    sub: dict = {}

    # 1) 编译失败：好版 PDF 先留存副本，坏语法编译不得报成功。
    project = make_document_project(
        workdir / "compile-project", "S48失败恢复", "工程概况",
        "合成正文，用于失败恢复演练。",
    )
    try:
        from ..typesetting.document import build_document

        good_report = build_document(project)
        good_pdf = project / "build" / "document" / "main.pdf"
        sub["good_build_pdf_exists"] = good_pdf.is_file()
        sub["good_build_blockers"] = bool(good_report.get("blockers"))
        previous_copy = workdir / "previous-good.pdf"
        good_sha = ""
        if good_pdf.is_file():
            good_sha = _sha256(good_pdf)
            shutil.copyfile(good_pdf, previous_copy)
        (project / "chapters" / "01.typ").write_text(
            '#import "../base.typ": tb-block\n#tb-block("bad")\n\n= 工程概况\n\n#不存在的合成函数[坏语法]\n',
            encoding="utf-8",
        )
        failure_detected = False
        failure_detail = ""
        try:
            bad_report = build_document(project)
            failure_detected = bool(bad_report.get("blockers") or bad_report.get("issues"))
            failure_detail = json.dumps(
                {"blockers": bad_report.get("blockers"), "issues": bad_report.get("issues")},
                ensure_ascii=False,
            )[:1000]
        except Exception as exc:  # 编译器错误即失败检测成功
            failure_detected = True
            failure_detail = str(exc)[:1000]
        sub["compile_failure_detected"] = failure_detected
        sub["compile_failure_detail"] = failure_detail
        sub["previous_version_recoverable"] = bool(
            previous_copy.is_file() and _sha256(previous_copy) == good_sha and good_sha
        )
    except Exception as exc:
        sub["compile_error"] = str(exc)[:1000]
        sub["compile_failure_detected"] = False
        sub["previous_version_recoverable"] = False

    state = _completed_state()
    record_failure(state, "compile_review", "synthetic_compile_failed", "合成编译失败")
    message = build_status_message(state)
    sub["no_false_formal_success"] = message.get("formal_ready") is False and message.get("draft") is True

    # 2) 写盘失败：目标为目录时保存失败，好状态文件哈希不变、无临时残留。
    good_state_path = workdir / "state.json"
    save_state(good_state_path, state)
    good_state_sha = _sha256(good_state_path)
    dir_target = workdir / "state-as-dir"
    dir_target.mkdir(exist_ok=True)
    write_failed = False
    try:
        save_state(dir_target, state)
    except Exception:
        write_failed = True
    sub["write_failure_detected"] = write_failed
    sub["good_state_unchanged_after_write_failure"] = _sha256(good_state_path) == good_state_sha
    sub["no_temp_residue"] = not list(workdir.glob(".s48-state-*.tmp"))

    # 3) 审核记录损坏：当前文件损坏时 load_last_good 找回上版。
    save_state(good_state_path, state)  # 第二次保存形成 .bak
    good_state_path.write_text("{损坏的合成记录", encoding="utf-8")
    corrupt_detected = False
    recovered_id = None
    try:
        load_state(good_state_path)
    except SkillStateError as exc:
        corrupt_detected = exc.code == "state_corrupt"
    try:
        recovered_id = load_last_good(good_state_path).get("project_id")
    except Exception:
        recovered_id = None
    sub["corrupt_detected"] = corrupt_detected
    sub["last_good_recovered"] = recovered_id == "SYN-P1"

    # 4) 无权限/不可读：状态路径为目录时明确报错。
    unreadable_code = ""
    try:
        load_state(workdir)
    except SkillStateError as exc:
        unreadable_code = exc.code
    sub["unreadable_detected"] = unreadable_code == "state_unreadable"

    # 5) 用户编辑冲突：三方冲突须裁决，人工修改不被失效清除。
    conflict_state = _completed_state()
    diff = three_way_diff("base-v1", "local-manual", "incoming-v2")
    sub["three_way_conflict_detected"] = bool(diff.get("choice_required"))
    try:
        resolve_three_way(diff)
        sub["conflict_requires_choice"] = False
    except SkillStateError:
        sub["conflict_requires_choice"] = True
    sub["conflict_choice_keeps_local"] = resolve_three_way(diff, "local") == "local-manual"
    report = invalidate_affected(conflict_state, {"requirements": "v2"}, reason="synthetic")
    sub["manual_edit_preserved_on_invalidate"] = (
        "content_and_figures" in report.get("preserved_manual_edits", [])
        and "content_and_figures" in (conflict_state.get("manual_edits") or {})
    )

    passed = bool(
        sub.get("good_build_pdf_exists")
        and sub.get("compile_failure_detected")
        and sub.get("previous_version_recoverable")
        and sub.get("no_false_formal_success")
        and sub.get("write_failure_detected")
        and sub.get("good_state_unchanged_after_write_failure")
        and sub.get("no_temp_residue")
        and sub.get("corrupt_detected") and sub.get("last_good_recovered")
        and sub.get("unreadable_detected")
        and sub.get("three_way_conflict_detected") and sub.get("conflict_requires_choice")
        and sub.get("conflict_choice_keeps_local")
        and sub.get("manual_edit_preserved_on_invalidate")
    )
    return {"status": "passed" if passed else "failed", "reason": "", "details": sub}


def run_all_drills(workdir: Path, *, include_fresh_install: bool = True) -> dict:
    workdir = _new_run(workdir)
    results: dict = {}

    def _safe(name: str, fn) -> None:
        try:
            results[name] = fn()
        except Exception as exc:
            results[name] = {
                "status": "failed", "reason": f"{type(exc).__name__}: {exc}",
                "details": {"traceback_tail": traceback.format_exc()[-2000:]},
            }

    if include_fresh_install:
        _safe("fresh_install", lambda: fresh_install_drill(workdir / "fresh-install"))
    else:
        results["fresh_install"] = {"status": "skipped", "reason": "caller_disabled", "details": {}}
    _safe("region_switch", region_switch_drill)
    _safe("requirement_change", requirement_change_drill)
    _safe("private_reuse", lambda: private_reuse_drill(workdir / "private-reuse"))
    _safe("low_load", lambda: low_load_drill(workdir / "low-load"))
    _safe("failure_recovery", lambda: failure_recovery_drill(workdir / "failure-recovery"))
    statuses = [
        str(v.get("status")) for v in results.values()
        if str(v.get("status")) != "skipped"
    ]
    # R3.8：跳过 fresh_install 时 overall 不按 failed 计——skipped
    # 不参与聚合，其余全部 passed 时 overall=passed。
    overall = "passed" if statuses and all(s == "passed" for s in statuses) else (
        "blocked" if "blocked" in statuses and "failed" not in statuses else "failed"
    )
    return {"format": "tenderblueprint-s48-drills", "status": overall, "drills": results}
