"""TenderBlueprint 统一 CLI。

当前仅暴露已实现并测试的命令：doctor / init / status / validate。
其他任务书命令在对应阶段真实实现后才加入。
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from . import __version__
from .ingest.indexer import IngestError, index_inputs
from .ingest.legacy_office import legacy_office_available
from .ingest.ocr import (
    available_languages,
    paddle_ocr_available,
    pdf_render_available,
    tesseract_version,
)
from .ingest.tables import TableExtractionError, extract_tables
from .ingest.drawings import DrawingExtractionError, extract_drawings
from .graphics.draw import GraphicsError, draw_all
from .evaluation.report import EvaluationError, build_scoring_report
from .evaluation.review import ReviewError, build_review_plan, update_issue_status
from .quality.anonymity import (
    AnonymityError,
    scan_anonymity,
    write_anonymity_report,
)
from .quality.export import ExportError, export_project
from .quality.visual_review import VisualReviewError, summary as visual_summary, update_page_status
from .planning.plan import PlanError, build_plan
from .typesetting.document import DocumentBuildError, build_document
from .typesetting.style_map import map_docx_style, map_pptx_style
from .typesetting.visual import VisualBuildError, build_visual
from .requirements.candidates import RequirementImportError, import_requirements
from .requirements.matrix import MatrixError, build_response_matrix
from .requirements.personnel import PersonnelError, build_personnel_plan
from .requirements.procedures import ProcedureError, build_procedure_plan
from .requirements.resume import ResumeError, build_resumes
from .schema import validate_project
from .workflow.derive import (
    DeriveError,
    derive_capabilities,
    derive_catalog,
    derive_exit_code,
    run_derive,
)
from .workflow.state import (
    STATE_FILENAME,
    ProjectError,
    init_project,
    load_state,
    state_summary,
)

REQUIRED_FONTS = (
    "SimSun",
    "SimHei",
    "Microsoft YaHei",
    "Source Han Serif SC",
    "Source Han Sans",
    "Noto Serif SC",
    "Noto Sans SC",
    "Noto Serif CJK SC",
    "Noto Sans CJK SC",
)
OPTIONAL_MODULES = {
    "shapely": "几何校验（extra: geometry）",
    "pypdf": "PDF 文本层读取（核心依赖）",
    "fitz": "PDF 渲染与检查（本机可选，AGPL）",
    "docx": "DOCX 读取（extra: ingest）",
    "pptx": "PPTX 读取（extra: ingest）",
    "openpyxl": "XLSX 读取（extra: ingest）",
    "ezdxf": "DXF 读取（extra: ingest）",
    "pdfplumber": "PDF 表格结构抽取（extra: tables）",
    "ortools": "RCPSP 求解（extra: solver）",
}


def _check(name: str, status: str, detail: str, **extra) -> dict:
    item = {"name": name, "status": status, "detail": detail}
    item.update(extra)
    return item


_PDFTEXT_WORD_RE = re.compile(
    r'<word xMin="([\d.]+)" yMin="([\d.]+)" xMax="([\d.]+)" yMax="([\d.]+)">([^<]*)</word>'
)
PDFTEXT_BBOX_GUIDANCE = (
    "排版词框检查需要 Poppler pdftotext -bbox（见 docs/compatibility.md 固定版本）"
)


def _minimal_smoke_pdf() -> bytes:
    content = b"BT /F1 24 Tf 72 720 Td (Doctor Smoke) Tj ET\n"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>"
        ),
        f"<< /Length {len(content)} >>\nstream\n".encode("ascii")
        + content
        + b"endstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out.extend(f"{number} 0 obj\n".encode("ascii"))
        out.extend(body)
        out.extend(b"\nendobj\n")
    xref = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    out.extend(b"0000000000 65535 f \n")
    for offset in offsets:
        out.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    out.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
        f"startxref\n{xref}\n%%EOF\n".encode("ascii")
    )
    return bytes(out)


def _pdfplumber_fallback_state() -> tuple[bool, str]:
    """探测 pdfplumber 词框兜底可用性（S60.1），返回 (可用, 说明)。"""
    try:
        import pdfplumber

        return True, f"pdfplumber {getattr(pdfplumber, '__version__', 'unknown')}"
    except Exception as exc:
        return False, f"pdfplumber 不可用（{exc}）"


def _pdftotext_check() -> dict:
    exe = shutil.which("pdftotext")
    if not exe:
        fb_ok, fb_text = _pdfplumber_fallback_state()
        if fb_ok:
            return _check(
                "optional:pdftotext:bbox",
                "warn",
                f"未安装 pdftotext（{PDFTEXT_BBOX_GUIDANCE}）；"
                f"fallback=pdfplumber（{fb_text}），排版词框检查可用（兜底路径）",
                required=False,
                version=None,
                path=None,
                bbox_words=[],
                word_count=0,
                fallback="pdfplumber",
            )
        return _check(
            "optional:pdftotext:bbox",
            "warn",
            f"未安装 pdftotext，{PDFTEXT_BBOX_GUIDANCE}；排版词框检查不可用（{fb_text}）",
            required=False,
            version=None,
            path=None,
            bbox_words=[],
            word_count=0,
        )
    version = None
    try:
        vproc = subprocess.run(
            [exe, "-v"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
        )
        first = ((vproc.stderr or "") + (vproc.stdout or "")).splitlines()
        version = first[0].strip() if first else None
    except Exception:
        version = None
    version_text = version or "版本未知"
    try:
        with tempfile.TemporaryDirectory(prefix="tb-pdftotext-smoke-") as tmp:
            pdf_path = Path(tmp) / "smoke.pdf"
            pdf_path.write_bytes(_minimal_smoke_pdf())
            proc = subprocess.run(
                [exe, "-bbox", str(pdf_path), "-"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
            )
    except Exception as exc:
        fb_ok, fb_text = _pdfplumber_fallback_state()
        extra = {"fallback": "pdfplumber"} if fb_ok else {}
        fb_note = f"；fallback=pdfplumber（{fb_text}），排版词框检查可用（兜底路径）" if fb_ok else f"；{fb_text}，排版词框检查不可用"
        return _check(
            "optional:pdftotext:bbox",
            "warn",
            f"{version_text}；pdftotext -bbox 无法执行（{exc}），{PDFTEXT_BBOX_GUIDANCE}{fb_note}",
            required=False,
            version=version,
            path=exe,
            bbox_words=[],
            word_count=0,
            **extra,
        )
    stdout = proc.stdout or ""
    words = [
        {
            "text": text,
            "xMin": float(x0),
            "yMin": float(y0),
            "xMax": float(x1),
            "yMax": float(y1),
        }
        for x0, y0, x1, y1, text in _PDFTEXT_WORD_RE.findall(stdout)
    ]
    if proc.returncode != 0 or "<word" not in stdout or not words:
        err = (proc.stderr or "").strip().splitlines()
        err_text = f"；{err[0].strip()}" if err else ""
        fb_ok, fb_text = _pdfplumber_fallback_state()
        extra = {"fallback": "pdfplumber"} if fb_ok else {}
        fb_note = f"；fallback=pdfplumber（{fb_text}），排版词框检查可用（兜底路径）" if fb_ok else "；排版词框检查不可用"
        return _check(
            "optional:pdftotext:bbox",
            "warn",
            f"{version_text}；pdftotext -bbox 未产生词框（退出码 {proc.returncode}{err_text}），{PDFTEXT_BBOX_GUIDANCE}{fb_note}",
            required=False,
            version=version,
            path=exe,
            bbox_words=words,
            word_count=len(words),
            returncode=proc.returncode,
            **extra,
        )
    texts = " ".join(w["text"] for w in words)
    return _check(
        "optional:pdftotext:bbox",
        "ok",
        f"{version_text}；-bbox 词框冒烟通过（{len(words)} 词：{texts}）",
        required=False,
        version=version,
        path=exe,
        bbox_words=words,
        word_count=len(words),
        returncode=proc.returncode,
    )


def run_doctor() -> dict:
    checks: list[dict] = []

    py_ok = sys.version_info >= (3, 11)
    checks.append(
        _check(
            "python",
            "ok" if py_ok else "fail",
            f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
            required=True,
        )
    )

    has_jsonschema = importlib.util.find_spec("jsonschema") is not None
    checks.append(
        _check(
            "jsonschema",
            "ok" if has_jsonschema else "fail",
            "已安装" if has_jsonschema else "缺少 jsonschema，核心校验不可用",
            required=True,
        )
    )

    typst = shutil.which("typst")
    typst_version = ""
    if typst:
        try:
            out = subprocess.run(
                [typst, "--version"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=15
            )
            typst_version = (out.stdout or out.stderr).strip()
            typst_ok = out.returncode == 0
        except Exception as exc:  # pragma: no cover - 环境问题
            typst_ok = False
            typst_version = str(exc)
    else:
        typst_ok = False
        typst_version = "未找到 typst 可执行文件"
    checks.append(
        _check(
            "typst",
            "ok" if typst_ok else "fail",
            typst_version,
            required=True,
        )
    )

    fonts_found: list[str] = []
    if typst_ok:
        try:
            out = subprocess.run(
                [typst, "fonts"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30
            )
            available = out.stdout or ""
            fonts_found = [f for f in REQUIRED_FONTS if f in available]
        except Exception as exc:  # pragma: no cover - 环境问题
            fonts_found = []
            checks.append(_check("fonts", "warn", f"字体列表读取失败: {exc}"))
        else:
            checks.append(
                _check(
                    "fonts",
                    "ok" if fonts_found else "fail",
                    "可用中文字体: " + ("、".join(fonts_found) if fonts_found else "未找到"),
                    found=fonts_found,
                    required=True,
                )
            )
    else:
        checks.append(_check("fonts", "skip", "typst 不可用，跳过字体检查"))

    ocr_version = tesseract_version()
    checks.append(
        _check(
            "optional:ocr:tesseract",
            "ok" if ocr_version else "warn",
            ocr_version or "未安装 tesseract，扫描件 OCR 不可用",
            required=False,
        )
    )
    if ocr_version:
        langs = available_languages()
        has_cn = "chi_sim" in langs
        checks.append(
            _check(
                "optional:ocr:languages",
                "ok" if has_cn else "warn",
                "语言包: " + (", ".join(langs) if langs else "无"),
                required=False,
            )
        )
    _has_pdftoppm = bool(shutil.which("pdftoppm"))
    _render_ok, _render_detail = pdf_render_available()
    _paddle_ok, _paddle_detail = paddle_ocr_available()
    # PDF 渲染可用性以 pypdfium2 或 pdftoppm 任意可用为准（兼容旧 pdftoppm 检查名）。
    checks.append(
        _check(
            "optional:ocr:pdftoppm",
            "ok" if _has_pdftoppm else "warn",
            "已安装" if _has_pdftoppm else "未安装 pdftoppm（扫描 PDF 渲染可走 pypdfium2，见 optional:ocr:pypdfium2）",
            required=False,
        )
    )
    checks.append(
        _check(
            "optional:ocr:pypdfium2",
            "ok" if _render_ok else "warn",
            f"PDF 渲染可用（{_render_detail}）" if _render_ok else _render_detail,
            required=False,
        )
    )
    checks.append(
        _check(
            "optional:ocr:paddle_ollama",
            "ok" if _paddle_ok else "warn",
            _paddle_detail if _paddle_ok else f"{_paddle_detail}；可选，本地回环，未启动不阻断无 OCR 工作流",
            required=False,
        )
    )
    _soffice_ok, _soffice_detail = legacy_office_available()
    checks.append(
        _check(
            "optional:legacy_office:soffice",
            "ok" if _soffice_ok else "warn",
            _soffice_detail if _soffice_ok else f"{_soffice_detail}；旧版 Office 转换不可用",
            required=False,
        )
    )
    checks.append(_pdftotext_check())

    for module, purpose in OPTIONAL_MODULES.items():
        found = importlib.util.find_spec(module) is not None
        checks.append(
            _check(
                f"optional:{module}",
                "ok" if found else "warn",
                "已安装" if found else f"未安装，{purpose}不可用",
                required=False,
            )
        )

    statuses = [c["status"] for c in checks if c.get("required")]
    if "fail" in statuses:
        overall = "fail"
    elif any(c["status"] == "warn" for c in checks):
        overall = "warn"
    else:
        overall = "ok"
    # S61.3：可复核构建标识（包文件指纹），同版不同构建也能区分。
    build_id = _doctor_build_id()
    return {
        "status": overall,
        "tenderblueprint_version": __version__,
        "build_id": build_id,
        "checks": checks,
        "capabilities": derive_capabilities(),
    }


def _doctor_build_id() -> str | None:
    """计算当前运行时包的构建标识（源文件集合指纹）；失败返回 None。"""
    try:
        import hashlib
        from pathlib import Path as _Path

        pkg_dir = _Path(__file__).resolve().parent
        digest = hashlib.sha256()
        found = False
        for rel in ("__init__.py", "cli.py"):
            target = pkg_dir / rel
            if target.is_file():
                found = True
                digest.update(rel.encode("utf-8"))
                digest.update(target.read_bytes())
        return digest.hexdigest()[:16] if found else None
    except OSError:
        return None


def _print_json(data: object) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False))


def _print_human_doctor(report: dict) -> None:
    print(f"TenderBlueprint {report['tenderblueprint_version']} 环境检查")
    for item in report["checks"]:
        print(f"[{item['status']:>4}] {item['name']}: {item['detail']}")
    for entry in (report.get("capabilities") or {}).get("derive") or []:
        state = "可用" if entry["available"] else f"缺失 {entry['missing_dependency']}"
        print(f"[derive] {entry['module']} ({entry['interface']}): {state}")
    print(f"总体状态: {report['status']}")


def cmd_doctor(args: argparse.Namespace) -> int:
    report = run_doctor()
    if args.json:
        _print_json(report)
    else:
        _print_human_doctor(report)
    return 0 if report["status"] in ("ok", "warn") else 1


def cmd_init(args: argparse.Namespace) -> int:
    root = Path(args.project)
    state = init_project(root, name=args.name)
    result = {
        "ok": True,
        "project": str(root.expanduser().resolve()),
        "state_file": str(root.expanduser().resolve() / STATE_FILENAME),
        "project_id": state["project_id"],
        "name": state["name"],
    }
    if args.json:
        _print_json(result)
    else:
        print(f"项目已初始化: {result['project']}")
        print(f"项目 ID: {result['project_id']}")
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    summary = state_summary(Path(args.project))
    if args.json:
        _print_json(summary)
    else:
        print(f"{summary['name']}  [{summary['status']}]")
        print(f"项目 ID: {summary['project_id']}")
        print(f"版本: {summary['tenderblueprint_version']}  更新: {summary['updated_at']}")
        print(f"输入 {summary['input_count']}  产物 {summary['artifact_count']}  构建 {summary['build_count']}")
        print("阶段:")
        for stage, status in summary["stages"].items():
            print(f"  {stage:<12} {status}")
        if summary["locked"]:
            print("注意: 项目当前存在任务锁")
    return 0


def cmd_ingest(args: argparse.Namespace) -> int:
    if getattr(args, "table_header_rows", None) is not None and not getattr(
        args, "tables", False
    ):
        raise TableExtractionError(
            "header_rows_without_tables",
            "--table-header-rows 必须与 --tables 一起使用；未抽取表格时该参数不生效",
            {"table_header_rows": args.table_header_rows},
        )
    summary = index_inputs(
        Path(args.project),
        ocr=args.ocr,
        ocr_backend=getattr(args, "ocr_backend", "auto"),
        ocr_model=getattr(args, "ocr_model", None),
        ocr_base_url=getattr(args, "ocr_base_url", None),
        ocr_dpi=getattr(args, "ocr_dpi", 200),
        convert_legacy=bool(getattr(args, "convert_legacy", False)),
        unpack_zip=bool(getattr(args, "unpack_zip", False)),
        convert_dwg=bool(getattr(args, "convert_dwg", False)),
    )
    tables_summary = None
    if getattr(args, "tables", False):
        tables_report = extract_tables(
            Path(args.project),
            strategy=getattr(args, "table_strategy", "lines"),
            header_rows=getattr(args, "table_header_rows", None),
        )
        tables_summary = tables_report["summary"]
        summary["tables"] = tables_summary
    drawings_summary = None
    if getattr(args, "drawings", False):
        drawings_report = extract_drawings(
            Path(args.project),
            convert_dwg=bool(getattr(args, "convert_dwg", False)),
            dwg_converter=getattr(args, "dwg_converter", None),
        )
        drawings_summary = drawings_report["summary"]
        summary["drawings"] = drawings_summary
    if args.json:
        _print_json(summary)
    else:
        print(
            f"已索引 {summary['files']} 个文件，文本字符 {summary['total_text_chars']}"
        )
        print("类型: " + "、".join(f"{k}={v}" for k, v in sorted(summary["by_type"].items())))
        print("状态: " + "、".join(f"{k}={v}" for k, v in sorted(summary["by_status"].items())))
        if summary.get("ocr_items"):
            print(f"OCR: {summary['ocr_items']} 项（{summary.get('ocr_engine') or 'tesseract'}），需人工复核")
        if summary["unparseable"]:
            print("不可解析/受限:")
            for item in summary["unparseable"]:
                print(f"  - {item['path']} [{item['status']}] {'; '.join(item['notes'])}")
        print("索引已写入 analysis/index.json")
        if tables_summary is not None:
            print(
                f"表格 {tables_summary['tables']} 个，逻辑表 {tables_summary['logical_tables']} 个，"
                f"跨页合并 {tables_summary['merged']} 个，评分候选 {tables_summary['scoring_candidates']} 个"
            )
            print("表格报告: analysis/tables/index.json")
            print("评分候选: analysis/tables/scoring-candidates.json")
        if drawings_summary is not None:
            print(
                f"图纸源 {drawings_summary['sources']} 个，实体 {drawings_summary['entities']} 个，"
                f"图层 {drawings_summary['layers']} 个，块 {drawings_summary['blocks']} 个，"
                f"unsupported {drawings_summary['unsupported_entities']} 个，"
                f"错误 {drawings_summary['errors']} 个"
            )
            if drawings_summary.get("dwg_converted") or drawings_summary.get("dwg_conversion_unavailable"):
                print(
                    f"DWG 转换 {drawings_summary.get('dwg_converted', 0)} 个，无转换器跳过"
                    f" {drawings_summary.get('dwg_conversion_unavailable', 0)} 个"
                )
            print("图纸报告: analysis/drawings/index.json")
        if summary.get("zip_unpacked"):
            _zu = summary["zip_unpacked"]
            print(
                f"ZIP 解包 {_zu.get('archives', 0)} 包，派生 {_zu.get('unpacked_files', 0)} 件，"
                f"阻断条目 {_zu.get('blocked_entries', 0)} 个"
            )
            print("解包报告: analysis/unpacked/archive-report.json")
    return 0


def cmd_analyze(args: argparse.Namespace) -> int:
    report = build_response_matrix(Path(args.project))
    summary = report["summary"]
    if args.json:
        _print_json(report)
    else:
        print(
            f"需求 {summary['requirements']} 项，评分项 {summary['criteria']} 项，"
            f"内容块 {summary['content_blocks']} 个"
        )
        if summary["mandatory_total"]:
            print(
                f"强制要求覆盖: {summary['mandatory_covered']}/{summary['mandatory_total']} "
                f"({summary['mandatory_coverage']:.0%})"
            )
        else:
            print("强制要求覆盖: 无强制要求登记")
        print(
            f"未覆盖强制 {summary['unaddressed_mandatory']}，开放否决 {summary['open_disq']}，"
            f"评分项缺证据 {summary['criteria_without_evidence']}，"
            f"冲突 {summary['open_conflicts']}，待澄清 {summary['blocking_questions']}，"
            f"缺资料 {summary['missing_items']}"
        )
        print(
            f"清单 {summary['boq_items']} 项：数量缺失 {summary['boq_quantity_missing']}，"
            f"负数量 {summary['boq_quantity_invalid']}，重复编码 {summary['duplicate_boq_codes']}，"
            f"未知单位 {summary['boq_unknown_units']}"
        )
        if report["unaddressed_mandatory"]:
            print("未覆盖强制项:")
            for item in report["unaddressed_mandatory"]:
                print(f"  - {item['req_id']} [{item['category']}] {item['text']}")
        print("输出: analysis/response-matrix.json / .csv / coverage.json")
    if args.strict and summary["blockers"]:
        return 1
    return 0


def cmd_plan(args: argparse.Namespace) -> int:
    report = build_plan(
        Path(args.project),
        start_date=args.start_date,
        calendar_id=args.calendar,
        level_resources=args.level_resources,
    )
    if args.json:
        _print_json(report)
    else:
        print(
            f"工期 {report['project_duration_workdays']} 个工作日，"
            f"活动 {len(report['activities'])} 项，关键活动 {len(report['critical_activities'])} 项"
        )
        if report.get("calendar"):
            info = report["calendar"]
            print(
                f"日历 {info['calendar_id']}: {info['project_start_date']} "
                f"至 {info['project_finish_date']}"
            )
        for warning in report.get("calendar_warnings") or []:
            print(f"  - {warning['message']}")
        for kind, peak in report["resource_summary"]["peaks"].items():
            if peak["peak"]:
                print(
                    f"资源峰值 {peak['label']}: {peak['peak']:g}"
                    + (
                        f"（{peak['peak_date']}）"
                        if peak.get("peak_date")
                        else f"（第 {peak['peak_day']} 天）"
                        if peak["peak_day"]
                        else ""
                    )
                )
        violations = report["resource_summary"]["violations"]
        if violations:
            print(f"资源限额违规 {len(violations)} 项:")
            for v in violations:
                print(f"  - {v['message']}")
        cpm_errors = [i for i in report["cpm_issues"] if i.get("severity") == "error"]
        if cpm_errors:
            print(f"CPM 错误 {len(cpm_errors)} 项")
        leveling = report.get("resource_leveling")
        if leveling:
            print(
                f"资源平衡: {leveling['status']}，移动 {len(leveling['moved_activities'])} 项，"
                f"最严重超限比 {leveling['baseline']['worst_over_ratio']:g} → "
                f"{leveling['leveled']['worst_over_ratio']:g}，"
                f"违规 {leveling['baseline']['violations']} → "
                f"{leveling['leveled']['violations']}"
            )
            print("平衡结果: plans/resource-leveling.json")
        print("输出: plans/schedule.json / schedule.csv / resource-plan.json / resource-histogram.csv")
    if args.strict and report["blockers"]:
        return 1
    return 0


def cmd_derive(args: argparse.Namespace) -> int:
    if getattr(args, "list", False):
        catalog = derive_catalog()
        if args.json:
            _print_json({"modules": catalog})
        else:
            for entry in catalog:
                state = (
                    "可用"
                    if entry["available"]
                    else f"缺失依赖 {entry['missing_dependency']}"
                )
                print(f"{entry['module']} ({entry['interface']}): {state}")
                print("  输入: " + "、".join(entry["inputs"]))
                print(
                    "  依赖: "
                    + ("、".join(entry["dependencies"]) or "无（核心依赖）")
                )
                for item in entry["support_domain"]:
                    print(f"  支持域: {item}")
                for item in entry["limitations"]:
                    print(f"  限制: {item}")
        return 0
    if not getattr(args, "project", None):
        raise DeriveError("project_required", "derive 必须提供 --project（--list 除外）")
    if not getattr(args, "module", None):
        raise DeriveError(
            "module_required",
            "derive 必须提供 --module（或用 --list 查看模块目录）",
        )
    envelope = run_derive(Path(args.project), args.module)
    if args.json:
        _print_json(envelope)
    else:
        module = envelope["module"]
        status = envelope["status"]
        print(f"derive[{module}] {status}")
        result = envelope.get("result") or {}
        if module == "boq" and result:
            summary = result.get("summary") or {}
            print(
                f"清单 {summary.get('items')} 项，编码组 {summary.get('groups')} 个，"
                f"已换算 {summary.get('converted_groups')} 个，错误 {summary.get('errors')} 项"
            )
        elif module == "sheets" and result:
            summary = result.get("summary") or {}
            print(
                f"源 {summary.get('sources')} 个，工作表 {summary.get('sheets')} 张，"
                f"单元格 {summary.get('cells')} 个，公式 {summary.get('formulas')} 个"
            )
        elif module == "rcpsp" and result:
            print(
                f"求解状态 {result.get('status')}，makespan {result.get('makespan')}"
            )
            if result.get("conflict_hint"):
                print(f"  - {result['conflict_hint']}")
        elif module == "crashing" and result:
            print(
                f"赶工状态 {result.get('status')}，工期 "
                f"{result.get('original_duration')} → {result.get('achieved_duration')} 天，"
                f"成本 {result.get('total_cost')}"
            )
        error = envelope.get("error")
        if error:
            print(f"  - [{error['code']}] {error['message']}")
        for item in envelope.get("limitations") or []:
            print(f"  限制: {item}")
        if status in ("ok", "infeasible", "unknown"):
            print(f"输出: analysis/derive/{module}.json")
        else:
            print("未写入统一结果文件（输入/依赖未满足，旧结果已清理）")
    return derive_exit_code(envelope, strict=bool(getattr(args, "strict", False)))


def cmd_draw(args: argparse.Namespace) -> int:
    result = draw_all(Path(args.project), require_aoa=args.aoa)
    if args.json:
        _print_json(result)
    else:
        if "gantt" in result:
            print(f"已生成 {result['activities']} 项活动的进度图")
            print(f"横道图: {result['gantt']} ({result['gantt_bytes']} B)")
            print(f"网络图: {result['network']} ({result['network_bytes']} B)")
            aoa = result.get("aoa") or {}
            if aoa.get("status") == "generated":
                print(
                    f"双代号图: {aoa['svg']}（{aoa['events']} 个事件，"
                    f"{aoa['dummies']} 条虚箭线）"
                )
            elif aoa.get("status") == "unsupported":
                print(f"双代号图未生成: {aoa['message']}")
        if "svg" in result:
            print(
                f"施工平面: {result['features']} 个设施，{result['routes']} 条道路，"
                f"错误 {result['errors']}"
            )
            print(f"平面图: {result['svg']} ({result['svg_bytes']} B)")
            print(f"检查报告: {result['checks']}")
    return 0


def cmd_personnel(args: argparse.Namespace) -> int:
    report = build_personnel_plan(
        Path(args.project), base_date=args.base_date, anonymize=args.anonymize
    )
    if args.json:
        _print_json(report)
    else:
        print(
            f"岗位 {report['positions']} 个，人员 {report['persons']} 人，基准日 {report['base_date']}"
        )
        for row in report["rows"]:
            print(
                f"  {row['title']}: 需 {row['headcount']}，有效 {row['valid']}，缺 {row['gap']}"
            )
        errors = [i for i in report["issues"] if i["severity"] == "error"]
        if errors:
            print(f"资格问题 {len(errors)} 项:")
            for item in errors:
                print(f"  - {item['message']}")
        print("输出: plans/personnel-matrix.json / .csv")
    if args.strict and report["blockers"]:
        return 1
    return 0


def cmd_procedures(args: argparse.Namespace) -> int:
    report = build_procedure_plan(Path(args.project), base_date=args.base_date)
    if args.json:
        _print_json(report)
    else:
        print(
            f"手续 {report['count']} 项，适用 {report['applicable']} 项，待确认 {report['pending']} 项"
        )
        errors = [i for i in report["issues"] if i["severity"] == "error"]
        if errors:
            print(f"手续问题 {len(errors)} 项:")
            for item in errors:
                print(f"  - {item['message']}")
        print("输出: plans/procedure-plan.json / .csv")
    if args.strict and report["blockers"]:
        return 1
    return 0


def cmd_resume(args: argparse.Namespace) -> int:
    report = build_resumes(
        Path(args.project),
        base_date=args.base_date,
        anonymize=args.anonymize,
        compile_pdf=not args.no_pdf,
    )
    if args.json:
        _print_json(report)
    else:
        print(f"已生成 {report['count']} 份人员简历，基准日 {report['base_date']}")
        if report["anonymize"]:
            print("输出为脱敏版本（姓名/证书号/证据 ID）")
        errors = [i for i in report["issues"] if i["severity"] == "error"]
        if errors:
            print(f"简历问题 {len(errors)} 项:")
            for item in errors:
                print(f"  - {item['message']}")
        print("输出: plans/resumes/index.json")
    if args.strict and report["blockers"]:
        return 1
    return 0


def cmd_style_import(args: argparse.Namespace) -> int:
    from .workflow.state import ProjectLock, assert_within, atomic_write_json, validate_single_name

    root = Path(args.project).expanduser().resolve()
    # R1.3：source 与 name 均为外部给定单级名，校验后仍须确认解析后
    # 落在对应子目录内（防符号链接逃逸）；全过程持 ProjectLock。
    try:
        source_name = validate_single_name(str(args.source))
        profile_name = validate_single_name(str(args.name))
    except ProjectError as exc:
        raise DocumentBuildError("style_name_invalid", f"样式名称不合法: {exc}") from exc
    with ProjectLock(root, purpose="style-import"):
        analysis_text_root = root / "analysis" / "text"
        source_root = assert_within(analysis_text_root / source_name, analysis_text_root)
        style_path = source_root / "style.json"
        if not style_path.is_file():
            raise DocumentBuildError("style_source_missing", f"缺少样式文件: {style_path}")
        try:
            style = json.loads(style_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise DocumentBuildError("style_json_invalid", f"样式 JSON 解析失败: {exc}") from exc
        if args.mode == "document":
            profile = map_docx_style(style, name=profile_name)
            out_dir = assert_within(root / "data" / "style_profiles", root / "data", allow_equal=True)
        else:
            profile = map_pptx_style(style, name=profile_name)
            out_dir = assert_within(root / "data" / "visual_profiles", root / "data", allow_equal=True)
        out = assert_within(out_dir / f"{profile_name}.json", out_dir)
        atomic_write_json(out, profile)
    if args.json:
        _print_json({"profile": profile, "path": str(out)})
    else:
        print(f"已生成 {args.mode} 样式 profile: {out}")
        for key, value in profile.items():
            print(f"  {key}: {value}")
    return 0


def cmd_req_import(args: argparse.Namespace) -> int:
    report = import_requirements(
        Path(args.project),
        Path(args.file),
        commit=args.commit,
        allow_needs_check=args.allow_needs_check,
    )
    counts = report["counts"]
    if args.json:
        _print_json(report)
    else:
        print(
            f"候选 {counts['total']} 项：通过 {counts['verified']}，"
            f"待核验 {counts['needs_check']}，拒绝 {counts['rejected']}"
        )
        if report["committed"]:
            print(
                f"已写入要求 {report['imported']} 项，跳过 {report['skipped']} 项；"
                f"冲突/证据已同步登记"
            )
            print("输出: analysis/requirement-import.json / data/requirements.json")
        else:
            print("未写入登记；确认后加 --commit")
        for item in report["issues"]:
            print(f"  - [{item['code']}] {item['candidate_id']} {item['message']}")
    if not report["committed"] and report["issues"]:
        return 1
    return 0


def cmd_review(args: argparse.Namespace) -> int:
    if args.issue_id is not None:
        if not args.issue_status:
            raise ReviewError("issue_status_required", "--issue-id 必须同时给 --issue-status")
        issue = update_issue_status(
            Path(args.project), args.issue_id, args.issue_status, args.recheck or ""
        )
        print(json.dumps(issue, ensure_ascii=False, indent=2))
        return 0
    if args.mark_page is not None:
        if not args.page_status:
            raise VisualReviewError("page_status_required", "--mark-page 必须同时给 --page-status")
        if args.page_status == "reviewed" and not (args.reviewer or "").strip():
            raise VisualReviewError(
                "reviewer_required", "标记 reviewed 必须提供 --reviewer"
            )
        data = update_page_status(
            Path(args.project),
            args.mark_page,
            args.page_status,
            args.note or "",
            mode=args.mode or "document",
            reviewer=args.reviewer or "",
            synthetic=bool(args.synthetic),
        )
        print(json.dumps(visual_summary(data), ensure_ascii=False, indent=2))
        return 0
    report = build_review_plan(Path(args.project))
    if args.json:
        _print_json(report)
    else:
        print(
            f"评审任务 {len(report['tasks'])} 个，未解决问题 {report['open_issues']}，"
            f"其中 P0/P1 {len(report['blocking_issues'])}"
        )
        if report["missing_artifacts"]:
            print("缺少前置产物: " + ", ".join(report["missing_artifacts"]))
        for issue in report["blocking_issues"]:
            print(f"  - [{issue['priority']}] {issue['issue_id']} {issue['description']}")
        print("输出: review/review-plan.json")
    if args.strict and report["blockers"]:
        return 1
    return 0


def cmd_anonymity(args: argparse.Namespace) -> int:
    pdfs = [Path(value) for value in args.pdf] if args.pdf else None
    report = scan_anonymity(
        Path(args.project),
        pdf_paths=pdfs,
        terms_path=Path(args.terms) if args.terms else None,
    )
    path = write_anonymity_report(Path(args.project), report)
    if args.json:
        _print_json(report)
    else:
        summary = report["summary"]
        print(
            f"排查 {summary['files']} 个 PDF、{summary['terms']} 个术语："
            f"命中 {summary['hits']}（P0 {summary['P0']}，P1 {summary['P1']}），"
            f"未完成项 {summary.get('unknowns', 0)}"
        )
        for item in report["files"]:
            for hit in item["hits"]:
                page = f" 第 {hit['page']} 页" if hit["page"] else ""
                print(
                    f"  - [{hit['severity']}] {Path(item['file']).name}{page} "
                    f"{hit['location']}: {hit['term']} … {hit['context']}"
                )
        print(f"报告: {path}")
        print("机器检查不覆盖 Logo、照片、扫描图内文字与水印，仍需逐页视觉审核")
    if args.strict and (
        report["summary"]["P0"]
        or report["summary"]["P1"]
        or report["summary"].get("unknowns")
    ):
        return 1
    return 0


def cmd_export(args: argparse.Namespace) -> int:
    manifest = export_project(
        Path(args.project),
        include_visual=args.include_visual,
        draft=args.draft,
        require_visual_review=args.require_visual_review,
        require_anonymity=args.require_anonymity,
    )
    if args.json:
        _print_json(manifest)
    else:
        print("正式导出" if not manifest["draft"] else "草稿导出（DRAFT）")
        for item in manifest["files"]:
            print(f"  {item['kind']}: {item['output']} ({item['pages']} 页)")
        manifest_path = (
            "deliverables/draft/manifest.json"
            if manifest["draft"]
            else "deliverables/public/manifest.json"
        )
        print(f"清单: {manifest_path}")
    return 0


def cmd_score(args: argparse.Namespace) -> int:
    report = build_scoring_report(Path(args.project))
    if args.json:
        _print_json(report)
    else:
        print(
            f"评分项 {report['criteria_count']} 项，最高可达 {report['total_max']} 分，"
            f"声明总分 {report['declared_total']}"
        )
        print(
            f"确定值 {report['certain_score']}，保守下界 {report['conservative_low']}，"
            f"乐观上界 {report['optimistic_high']}，覆盖率 {report['coverage']:.0%}"
        )
        errors = [i for i in report["issues"] if i["severity"] in ("blocker", "error")]
        for item in errors:
            print(f"  - [{item['code']}] {item['message']}")
        print("输出: review/scoring-report.json")
    if args.strict and report["blockers"]:
        return 1
    return 0


def cmd_build(args: argparse.Namespace) -> int:
    if args.mode == "document":
        report = build_document(Path(args.project), compile_pdf=not args.no_pdf)
    else:
        report = build_visual(Path(args.project), compile_pdf=not args.no_pdf)
    if args.json:
        _print_json(report)
    else:
        print(f"{'文字型' if report['mode'] == 'document' else '图片型'}构建完成：{report['pages']} 页")
        if report["page_size_pt"]:
            print(f"页面尺寸: {report['page_size_pt'][0]:.1f} × {report['page_size_pt'][1]:.1f} pt")
        print(f"可检索文本: {report['text_chars']} 字符")
        if report.get("anonymous"):
            print("模式: 暗标（匿名封面/页眉）")
        if report["warnings"]:
            print("警告:")
            for item in report["warnings"]:
                print(f"  - {item}")
        errors = [i for i in report["issues"] if i["severity"] == "error"]
        if errors:
            print("阻塞:")
            for item in errors:
                print(f"  - [{item['code']}] {item['message']}")
        if report["pdf"]:
            print(f"PDF: {report['pdf']}")
    if args.strict and report["blockers"]:
        return 1
    return 0


class CalcCliError(RuntimeError):
    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def cmd_calc(args: argparse.Namespace) -> int:
    from .engineering.calc.diagram import render_calc_diagram_svg
    from .engineering.calc.registry import list_calculators, run_calculation, run_calculation_batch
    from .engineering.calc.report import render_calc_markdown, render_calc_typst
    from .engineering.calc.base import canonical_status
    from .engineering.materials import get_section, list_sections
    from .engineering.calc.base import VALID_STATUS_SET
    from .standards.taxonomy import build_gb_coverage_report, list_nodes

    def _strict_json(text: str):
        def _bad_const(x):
            raise ValueError(f"非标准 JSON 常量: {x}")
        return json.loads(text, parse_constant=_bad_const)

    def _commit_outputs(files: list[tuple[Path, bytes]]) -> None:
        from .engineering.calc.drawings import _commit_files_transaction

        staged: list[tuple[Path, Path]] = []
        try:
            if len({target.resolve() for target, _ in files}) != len(files):
                raise CalcCliError("calc_output_conflict", "多个输出指向同一路径")
            for target, data in files:
                target.parent.mkdir(parents=True, exist_ok=True)
                fd, name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=target.parent)
                staged.append((target, Path(name)))
                with os.fdopen(fd, "wb") as fh:
                    fh.write(data)
            _commit_files_transaction(staged)
        except CalcCliError:
            raise
        except (OSError, RuntimeError, ValueError) as exc:
            raise CalcCliError("calc_output_write_failed", f"计算结果写入失败: {exc}") from exc
        finally:
            for _, tmp in staged:
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass

    def _write(path_text: str, text: str) -> None:
        p = Path(path_text)
        tmp = None
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp_name = tempfile.mkstemp(prefix=f".{p.name}.", suffix=".tmp", dir=str(p.parent))
            tmp = Path(tmp_name)
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(text)
            os.replace(tmp, p)
            tmp = None
        except OSError as exc:
            raise CalcCliError("calc_output_write_failed", f"计算结果写入失败: {exc}", {"path": str(p)}) from exc
        finally:
            if tmp is not None:
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass

    if getattr(args, "catalog_id", None) or getattr(args, "out_bundle", None):
        from .engineering.calc.site_bundle import publish

        if not (args.catalog_id and args.out_bundle and args.input):
            raise CalcCliError("bundle_input_required", "整包需要 --catalog-id、--input、--out-bundle")
        if any(getattr(args, k, None) for k in (
            "calc_id", "batch", "list", "taxonomy", "standards", "out_json", "out_md", "out_typ",
            "out_svg", "out_png", "out_spec", "drawing_type", "drawing_geometry", "drawing_no",
            "standard_query", "standard_kind", "standard_code", "mandatory", "discipline", "hazardous",
        )) or args.drawing_version != "A" or args.png_scale != 2.0:
            raise CalcCliError("bundle_conflict", "整包与单项、查询或批处理选项互斥")
        try:
            source = Path(args.input).resolve()
            if source.is_relative_to(Path(args.out_bundle).resolve()):
                raise ValueError("输入须位于整包目录之外")
            inputs = _strict_json(source.read_text(encoding="utf-8-sig"))
            receipt = publish(args.catalog_id, inputs, args.out_bundle)
        except Exception as exc:
            raise CalcCliError(getattr(exc, "code", "bundle_failed"), str(exc)) from exc
        if args.json:
            _print_json(receipt)
        else:
            print(f"{receipt['directory']}  {receipt['warning']}，品茗待核，禁止用于施工")
        return 0

    if getattr(args, "batch", None):
        try:
            items = _strict_json(Path(args.batch).read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as exc:
            raise CalcCliError("calc_batch_invalid", f"批量参数读取失败: {exc}") from exc
        if not isinstance(items, list):
            raise CalcCliError("calc_batch_invalid", "批量参数须为数组")
        out = run_calculation_batch(items)
        rows = []
        any_nonpass = False
        for r in out:
            if not isinstance(r, dict):
                any_nonpass = True
                rows.append({"ok": False, "output_status": "invalid", "error": "batch_row_not_object"})
                continue
            if r.get("ok") is False:
                any_nonpass = True
                rows.append({"row": r, "output_status": "error"})
                continue
            st = canonical_status(r)
            if st["status"] != "screening_pass":
                any_nonpass = True
            rows.append({"row": r, "status": st})
        out_doc = {"results": out}
        if args.out_json:
            try:
                json_text = json.dumps(out_doc, ensure_ascii=False, indent=2, allow_nan=False)
            except (TypeError, ValueError) as exc:
                raise CalcCliError("calc_output_invalid", f"批量结果无法序列化为严格 JSON: {exc}") from exc
            _write(args.out_json, json_text)
        if args.json:
            _print_json(out_doc)
        else:
            for item in rows:
                r = item.get("row", {})
                st = item.get("status")
                if item.get("output_status") == "error":
                    print(f"{r.get('calc_id')}: 错误 [{r.get('code')}] {r.get('message')}")
                elif st is None:
                    print("批量结果行非法：非对象")
                else:
                    cid = r.get("calc_id", "")
                    status = st["status"]
                    head_map = {
                        "blocked": "未验证/阻断（模型依据或输入来源待专业复核，禁止对外输出通过）",
                        "pending": "待核/未通过（存在待核事项，禁止对外输出通过，须专业复核）",
                        "invalid": "结果结构/状态非法（失效阻断）",
                        "fail": "超限/失效（须整改复算）",
                        "screening_pass": "仅筛查（仅试算，非正式设计，须专业复核）",
                    }
                    head = head_map.get(status, "未知状态（失效阻断，禁止对外输出通过）")
                    print(f"{cid}: {head}")
                    if st["reasons"]:
                        print("  原因/阻断：" + "；".join(st["reasons"]))
        return 0 if not any_nonpass else 1
    if getattr(args, "list", False):
        rows = list_calculators(discipline=args.discipline)
        if args.json:
            _print_json({"calculators": rows, "count": len(rows)})
        else:
            for r in rows:
                print(f"{r['calc_id']} [{r['discipline']}] {r['title']}：{','.join(r['required_params'])}")
        return 0
    if getattr(args, "sections", False):
        if args.spec:
            try:
                rows = [get_section(args.spec)]
            except KeyError as exc:
                raise CalcCliError("section_not_found", str(exc)) from exc
        else:
            rows = list_sections(args.family)
        if args.json:
            _print_json({"sections": rows, "count": len(rows)})
        else:
            for s in rows:
                print(f"{s['spec']} [{s['family']}] A={s['A_cm2']}cm2 Wx={s['Wx_cm3']}cm3 Ix={s['Ix_cm4']}cm4 {s['weight_kg_m']}kg/m")
        return 0
    if getattr(args, "taxonomy", False):
        nodes = list_nodes(discipline=args.discipline, hazardous_only=bool(args.hazardous))
        payload = {"nodes": [n.to_dict() for n in nodes], "count": len(nodes), "coverage": build_gb_coverage_report([])}
        if args.json:
            _print_json(payload)
        else:
            for n in payload["nodes"]:
                mark = "危大" if n["is_hazardous"] else ""
                print(f"{n['code']} {n['name']} [{n['discipline']}] {n['standard_ref']} {mark}")
        return 0
    if getattr(args, "standards", False):
        from .engineering.calc.registry import get_calculator as _get_calc
        from .standards.catalog_full import get_catalog_entry, recommend_standards_for_calc, search_catalog
        # 组合过滤取交集：--mandatory/--id 均在检索结果上进一步收窄，而非互相覆盖
        rows = search_catalog(
            query=args.standard_query,
            kind=args.standard_kind,
            discipline=args.discipline,
            mandatory_only=bool(args.mandatory),
        )
        calc_id = getattr(args, "calc_id", None)
        if calc_id:
            try:
                _get_calc(calc_id)
            except Exception as exc:
                raise CalcCliError("unknown_calc", str(exc), {"calc_id": calc_id}) from exc
            calc_codes = {e["code"] for e in recommend_standards_for_calc(calc_id)}
            rows = [r for r in rows if r["code"] in calc_codes]
        code = getattr(args, "standard_code", None)
        if code:
            try:
                single = get_catalog_entry(code)
            except KeyError as exc:
                raise CalcCliError("standard_not_found", str(exc), {"code": code}) from exc
            rows = [r for r in rows if r["code"] == single["code"]]
        payload = {"standards": rows, "count": len(rows)}
        if args.json:
            _print_json(payload)
        else:
            for s in rows:
                mark = "强制" if s.get("is_mandatory") else ""
                print(f"{s['code']} {s['name']} [{s.get('kind','')}/{s.get('discipline','')}] {mark}")
        return 0
    if getattr(args, "calc_id", None):
        if not getattr(args, "input", None):
            raise CalcCliError("calc_input_required", "--id 必须同时给 --input 参数 JSON")
        try:
            params = _strict_json(Path(args.input).read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as exc:
            code = "non_finite_param" if "非标准 JSON 常量" in str(exc) else "calc_input_invalid"
            raise CalcCliError(code, f"参数文件读取失败: {exc}") from exc
        if not isinstance(params, dict):
            raise CalcCliError("calc_input_invalid", "参数 JSON 须为对象")
        try:
            result = run_calculation(args.calc_id, params)
        except Exception as exc:
            code = getattr(exc, "code", "calc_failed")
            raise CalcCliError(code, str(exc), getattr(exc, "details", {}) or {}) from exc
        payload = result.to_dict()
        st = canonical_status(payload)
        if st["status"] == "invalid":
            raise CalcCliError("calc_output_invalid", "计算结果结构/状态非法（fail-closed）", {"reasons": st["reasons"]})
        figures = []
        staged_drawing: list[tuple[str | None, Path]] = []
        stage_dir: Path | None = None
        drawing_requested = bool(getattr(args, "drawing_type", None) or getattr(args, "out_spec", None) or getattr(args, "out_png", None))
        if drawing_requested:
            from .engineering.calc.drawings import build_drawing_spec, write_drawing
            try:
                geometry = None
                if getattr(args, "drawing_geometry", None):
                    try:
                        geometry = _strict_json(Path(args.drawing_geometry).read_text(encoding="utf-8-sig"))
                    except (OSError, ValueError) as exc:
                        raise CalcCliError("drawing_geometry_invalid", f"图纸几何 JSON 读取失败: {exc}") from exc
                    if not isinstance(geometry, dict):
                        raise CalcCliError("drawing_geometry_invalid", "图纸几何 JSON 须为对象")
                png_scale_raw = getattr(args, "png_scale", 2.0)
                try:
                    png_scale = float(png_scale_raw)
                except (TypeError, ValueError) as exc:
                    raise CalcCliError("invalid_param", f"--png-scale 必须为有限正数: {png_scale_raw!r}") from exc
                if not (math.isfinite(png_scale) and png_scale > 0):
                    raise CalcCliError("invalid_param", f"--png-scale 必须为有限正数: {png_scale_raw!r}")
                spec = build_drawing_spec(
                    args.calc_id, params, getattr(args, "drawing_type", None) or None,
                    drawing_no=getattr(args, "drawing_no", None) or None,
                    drawing_version=getattr(args, "drawing_version", None) or "A",
                    result=result, geometry=geometry,
                )
                stage_dir = Path(tempfile.mkdtemp(prefix="tb_calc_stage_"))
                stage_spec = stage_dir / "drawing.spec.json" if getattr(args, "out_spec", None) else None
                stage_svg = stage_dir / "drawing.svg" if getattr(args, "out_svg", None) else None
                stage_png = stage_dir / "drawing.png" if getattr(args, "out_png", None) else None
                out_draw = write_drawing(
                    spec, result,
                    svg_path=stage_svg, png_path=stage_png, spec_path=stage_spec, png_scale=png_scale,
                )
                layout_issues = list(out_draw.get("layout_issues") or [])
                if layout_issues:
                    raise CalcCliError("calc_drawing_layout_invalid", "图形布局检查未通过", {"layout_issues": layout_issues})
            except CalcCliError:
                if stage_dir is not None:
                    shutil.rmtree(stage_dir, ignore_errors=True)
                raise
            except Exception as exc:
                if stage_dir is not None:
                    shutil.rmtree(stage_dir, ignore_errors=True)
                raise CalcCliError("calc_drawing_failed", f"参数化图纸生成失败: {exc}") from exc
            if stage_spec is not None:
                staged_drawing.append((getattr(args, "out_spec", None), stage_spec))
            if stage_svg is not None:
                staged_drawing.append((getattr(args, "out_svg", None), stage_svg))
            if stage_png is not None:
                staged_drawing.append((getattr(args, "out_png", None), stage_png))
            figures.append({
                "drawing_no": spec["drawing_no"],
                "drawing_version": spec["drawing_version"],
                "drawing_type": spec["drawing_type"],
                "title": spec["title"],
                "svg": getattr(args, "out_svg", None),
                "png": getattr(args, "out_png", None),
                "spec": getattr(args, "out_spec", None),
                "calc_result_hash": spec["calc_result_hash"],
                "is_schematic": True,
            })
        md_text = render_calc_markdown(payload, figures=figures or None) if args.out_md else None
        typ_text = render_calc_typst(payload, figures=figures or None) if args.out_typ else None
        svg_text = None
        if getattr(args, "out_svg", None) and not drawing_requested:
            try:
                svg_text = render_calc_diagram_svg(result)
            except Exception as exc:
                raise CalcCliError("calc_svg_failed", f"SVG 简图生成失败: {exc}") from exc
        files: list[tuple[Path, bytes]] = []
        try:
            if args.out_json:
                try:
                    json_text = json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False)
                except (TypeError, ValueError) as exc:
                    raise CalcCliError("calc_output_invalid", f"计算结果无法序列化为严格 JSON: {exc}") from exc
                files.append((Path(args.out_json), json_text.encode("utf-8")))
            if args.out_md and md_text is not None:
                files.append((Path(args.out_md), md_text.encode("utf-8")))
            if args.out_typ and typ_text is not None:
                files.append((Path(args.out_typ), typ_text.encode("utf-8")))
            if svg_text is not None:
                files.append((Path(args.out_svg), svg_text.encode("utf-8")))
            for target_name, stage_path in staged_drawing:
                if target_name:
                    files.append((Path(target_name), stage_path.read_bytes()))
            _commit_outputs(files)
        finally:
            if stage_dir is not None:
                try:
                    shutil.rmtree(stage_dir, ignore_errors=True)
                except Exception:
                    pass
        if args.json:
            _print_json(payload)
        else:
            head_map = {
                "blocked": "未验证/阻断（模型依据或输入来源待专业复核，禁止对外输出通过）",
                "pending": "待核/未通过（存在待核事项，禁止对外输出通过，须专业复核）",
                "invalid": "结果结构/状态非法（失效阻断）",
                "fail": "超限/失效（须整改复算）",
                "screening_pass": "已列校核项满足筛查阈值（仅试算，非正式设计，须专业复核）",
            }
            head = head_map.get(st["status"], "未知状态（失效阻断，禁止对外输出通过）")
            print(f"{payload['calc_id']}：{head}")
            for c in payload["checks"]:
                extra = f"；{c['note']}" if c.get("note") else ""
                verdict = "通过" if c.get("passed") is True else ("超限" if c.get("passed") is False else "非法/未判定")
                util_txt = "不可计算" if c.get("utilization") is None else c.get("utilization")
                print(f"  - {c['name']}：{c['actual']} {c['unit']}（限值 {c['limit']}，利用率 {util_txt}，{verdict}{extra}）")
            for r in st.get("invalid_reasons", []):
                print(f"  无效/格式错误：{r}")
            if st.get("blocked_reasons"):
                print("  阻断原因：" + "；".join(str(x) for x in st["blocked_reasons"]))
            if st.get("pending_reasons"):
                print("  待核/专业复核：" + "；".join(str(x) for x in st["pending_reasons"]))
        return 0 if st["status"] == "screening_pass" else 1
    raise CalcCliError("calc_selector_required", "calc 须给 --list/--sections/--taxonomy/--standards/--id+--input/--batch 之一")


def cmd_validate(args: argparse.Namespace) -> int:
    report = validate_project(Path(args.project))
    if args.json:
        _print_json(report)
    else:
        print("校验通过" if report["valid"] else "校验未通过")
        for err in report["errors"]:
            print(f"  错误 [{err['code']}] {err['path']}: {err['message']}")
        for warn in report["warnings"]:
            print(f"  警告 [{warn['code']}] {warn['path']}: {warn['message']}")
    return 0 if report["valid"] else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="tenderblueprint",
        description="工程技术标智能编制与评审工具集（确定性计算与校验）",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    doctor = sub.add_parser("doctor", help="检查运行环境与可选依赖")
    doctor.add_argument("--json", action="store_true", help="输出 JSON")
    doctor.set_defaults(func=cmd_doctor)

    init = sub.add_parser("init", help="初始化项目目录与状态文件")
    init.add_argument("--project", required=True, help="项目目录")
    init.add_argument("--name", help="项目名称，默认取目录名")
    init.add_argument("--json", action="store_true", help="输出 JSON")
    init.set_defaults(func=cmd_init)

    status = sub.add_parser("status", help="查看项目状态")
    status.add_argument("--project", required=True, help="项目目录")
    status.add_argument("--json", action="store_true", help="输出 JSON")
    status.set_defaults(func=cmd_status)

    validate = sub.add_parser("validate", help="校验项目状态、登记文件与引用")
    validate.add_argument("--project", required=True, help="项目目录")
    validate.add_argument("--json", action="store_true", help="输出 JSON")
    validate.set_defaults(func=cmd_validate)

    style_import = sub.add_parser("style-import", help="将 DOCX/PPTX 样式映射为 Typst profile")
    style_import.add_argument("--project", required=True, help="项目目录")
    style_import.add_argument("--source", required=True, help="来源 source_id")
    style_import.add_argument("--mode", choices=["document", "visual"], required=True)
    style_import.add_argument("--name", default="imported", help="profile 名称")
    style_import.add_argument("--json", action="store_true", help="输出 JSON")
    style_import.set_defaults(func=cmd_style_import)

    req_import = sub.add_parser("req-import", help="导入招标要求候选并做证据/结构校验")
    req_import.add_argument("--project", required=True, help="项目目录")
    req_import.add_argument("--file", required=True, help="候选 JSON 文件")
    req_import.add_argument("--commit", action="store_true", help="校验通过后写入 data/ 登记")
    req_import.add_argument(
        "--allow-needs-check",
        action="store_true",
        help="允许摘录无法字面校验的候选入库（扫描件需人工核对）",
    )
    req_import.add_argument("--json", action="store_true", help="输出 JSON")
    req_import.set_defaults(func=cmd_req_import)

    anonymity = sub.add_parser("anonymity", help="排查公开 PDF 中的身份信息")
    anonymity.add_argument("--project", required=True, help="项目目录")
    anonymity.add_argument(
        "--pdf",
        action="append",
        help="待排查 PDF；可重复，默认扫描 deliverables/public/*.pdf",
    )
    anonymity.add_argument("--terms", help="附加身份术语 JSON")
    anonymity.add_argument(
        "--strict",
        action="store_true",
        help="存在 P0/P1 命中时返回非零",
    )
    anonymity.add_argument("--json", action="store_true", help="输出 JSON")
    anonymity.set_defaults(func=cmd_anonymity)

    export = sub.add_parser("export", help="校验评审闸门并导出正式 PDF")
    export.add_argument("--project", required=True, help="项目目录")
    export.add_argument("--include-visual", action="store_true", help="同时导出 16:9 图册")
    export.add_argument("--draft", action="store_true", help="未过闸门时导出带 DRAFT 标识的草稿")
    export.add_argument("--require-visual-review", action="store_true", help="兼容参数；正式导出始终要求逐页视觉审核")
    export.add_argument(
        "--require-anonymity",
        action="store_true",
        help="即使明标也强制排查身份信息；暗标配置下正式导出始终排查",
    )
    export.add_argument("--json", action="store_true", help="输出 JSON")
    export.set_defaults(func=cmd_export)

    review = sub.add_parser("review", help="生成分角色独立评审计划与交付闸门")
    review.add_argument("--project", required=True, help="项目目录")
    review.add_argument("--json", action="store_true", help="输出 JSON")
    review.add_argument("--strict", action="store_true", help="存在 P0/P1 或缺失正式 PDF 时返回非零")
    review.add_argument("--mark-page", type=int, help="回填视觉审核页码")
    review.add_argument("--page-status", choices=["pending", "reviewed", "rejected"], help="视觉审核状态")
    review.add_argument("--mode", choices=["document", "visual"], default="document", help="审核模式")
    review.add_argument("--reviewer", help="审核人/方式标识（reviewed 必填）")
    review.add_argument(
        "--synthetic",
        action="store_true",
        help="标记合成回填，正式导出不认作人工审核",
    )
    review.add_argument("--note", help="视觉审核说明")
    review.add_argument("--issue-id", help="回填整改问题 ID")
    review.add_argument("--issue-status", choices=["open", "fixing", "fixed", "verified", "waived", "blocked"], help="整改状态")
    review.add_argument("--recheck", help="复评说明")
    review.set_defaults(func=cmd_review)

    score = sub.add_parser("score", help="按评分规则汇总模拟技术标得分")
    score.add_argument("--project", required=True, help="项目目录")
    score.add_argument("--json", action="store_true", help="输出 JSON")
    score.add_argument("--strict", action="store_true", help="存在阻塞项时返回非零")
    score.set_defaults(func=cmd_score)

    build = sub.add_parser("build", help="编译技术标 PDF（document/visual）")
    build.add_argument("--project", required=True, help="项目目录")
    build.add_argument("--mode", choices=["document", "visual"], default="document")
    build.add_argument("--no-pdf", action="store_true", help="只生成 Typst 源码")
    build.add_argument("--json", action="store_true", help="输出 JSON")
    build.add_argument("--strict", action="store_true", help="存在阻塞项时返回非零")
    build.set_defaults(func=cmd_build)

    analyze = sub.add_parser("analyze", help="生成响应矩阵与覆盖诊断")
    analyze.add_argument("--project", required=True, help="项目目录")
    analyze.add_argument("--json", action="store_true", help="输出 JSON")
    analyze.add_argument("--strict", action="store_true", help="存在阻塞项时返回非零")
    analyze.set_defaults(func=cmd_analyze)

    plan = sub.add_parser("plan", help="计算 CPM、关键路径与资源峰值")
    plan.add_argument("--project", required=True, help="项目目录")
    plan.add_argument("--start-date", help="项目开始日期 YYYY-MM-DD；启用单日历日期映射")
    plan.add_argument("--calendar", help="data/calendars.json 中的日历 ID")
    plan.add_argument(
        "--level-resources",
        action="store_true",
        help="在总时差内移动非关键活动做资源平衡（不改变 CPM 基线）",
    )
    plan.add_argument("--json", action="store_true", help="输出 JSON")
    plan.add_argument("--strict", action="store_true", help="存在阻塞项时返回非零")
    plan.set_defaults(func=cmd_plan)

    derive = sub.add_parser(
        "derive",
        help="运行已登记输入的统一派生模块（boq/sheets/rcpsp/crashing）",
    )
    derive.add_argument("--project", help="项目目录（--list 时可省略）")
    derive.add_argument(
        "--module",
        choices=["boq", "sheets", "rcpsp", "crashing"],
        help="派生模块（--list 时可省略）",
    )
    derive.add_argument(
        "--list",
        action="store_true",
        help="列出模块、所需输入、依赖、支持域与可用性",
    )
    derive.add_argument("--json", action="store_true", help="输出 JSON")
    derive.add_argument(
        "--strict",
        action="store_true",
        help="ok 但含数据错误或赶工目标未达成时返回非零",
    )
    derive.set_defaults(func=cmd_derive)

    draw = sub.add_parser("draw", help="由进度数据生成横道图与网络图")
    draw.add_argument("--project", required=True, help="项目目录")
    draw.add_argument(
        "--aoa",
        action="store_true",
        help="要求生成双代号图；含 SS/FF/SF 或非零时距时返回错误",
    )
    draw.add_argument("--json", action="store_true", help="输出 JSON")
    draw.set_defaults(func=cmd_draw)

    resume = sub.add_parser("resume", help="生成人员简历 JSON、Typst 与 PDF")
    resume.add_argument("--project", required=True, help="项目目录")
    resume.add_argument("--base-date", required=True, help="招标基准日 YYYY-MM-DD")
    resume.add_argument("--anonymize", action="store_true", help="输出脱敏简历")
    resume.add_argument("--no-pdf", action="store_true", help="只生成 JSON/Typst，不编译 PDF")
    resume.add_argument("--json", action="store_true", help="输出 JSON")
    resume.add_argument("--strict", action="store_true", help="证书过期/缺证据时返回非零")
    resume.set_defaults(func=cmd_resume)

    personnel = sub.add_parser("personnel", help="人员资格矩阵与证书有效期校验")
    personnel.add_argument("--project", required=True, help="项目目录")
    personnel.add_argument("--base-date", required=True, help="招标基准日 YYYY-MM-DD")
    personnel.add_argument("--anonymize", action="store_true", help="输出脱敏版本")
    personnel.add_argument("--json", action="store_true", help="输出 JSON")
    personnel.add_argument("--strict", action="store_true", help="存在资格缺口时返回非零")
    personnel.set_defaults(func=cmd_personnel)

    procedures = sub.add_parser("procedures", help="政府手续适用性与时限检查")
    procedures.add_argument("--project", required=True, help="项目目录")
    procedures.add_argument("--base-date", help="基准日 YYYY-MM-DD（用于逾期判断）")
    procedures.add_argument("--json", action="store_true", help="输出 JSON")
    procedures.add_argument("--strict", action="store_true", help="存在手续问题时返回非零")
    procedures.set_defaults(func=cmd_procedures)

    ingest = sub.add_parser("ingest", help="索引 input/ 资料并提取文本层")
    ingest.add_argument("--project", required=True, help="项目目录")
    ingest.add_argument("--json", action="store_true", help="输出 JSON")
    ingest.add_argument("--ocr", action="store_true", help="对扫描页/图片启用 OCR（配合 --ocr-backend）")
    ingest.add_argument(
        "--ocr-backend",
        choices=["auto", "paddle_ollama", "tesseract"],
        default="auto",
        help="OCR 后端：auto（优先本地回环 PaddleOCR-VL，未运行则回退 Tesseract）、paddle_ollama、tesseract",
    )
    ingest.add_argument("--ocr-model", default=None, help="Ollama 模型名（默认 AuditAid/PaddleOCR-VL 或环境变量 TENDERBLUEPRINT_OCR_MODEL）")
    ingest.add_argument("--ocr-base-url", default=None, help="本地回环 Ollama 地址（默认 127.0.0.1:11434，非回环拒绝）")
    ingest.add_argument("--ocr-dpi", type=int, default=200, help="PDF 页渲染 DPI（72..600，默认 200）")
    ingest.add_argument(
        "--tables",
        action="store_true",
        help="在索引后抽取 PDF 表格结构（需 extra: tables 的 pdfplumber）",
    )
    ingest.add_argument(
        "--table-strategy",
        choices=["lines", "text"],
        default="lines",
        help="表格抽取策略：lines 框线策略（默认），text 文本策略",
    )
    ingest.add_argument(
        "--table-header-rows",
        type=int,
        default=None,
        help="显式表头行数 1-3，必须与 --tables 一起使用；省略时默认首行并受限自动识别两行表头",
    )
    ingest.add_argument(
        "--drawings",
        action="store_true",
        help="在索引后抽取 DXF 图纸几何索引（需 extra: ingest 的 ezdxf）",
    )
    ingest.add_argument(
        "--convert-legacy",
        action="store_true",
        help="将旧版 .doc/.ppt/.xls 经本机 LibreOffice 隔离转换到 analysis/converted/ 后解析（需本机 soffice，缺失时降级为 unsupported）",
    )
    ingest.add_argument(
        "--unpack-zip",
        action="store_true",
        help="安全解包 input/ 中的 .zip 到 analysis/unpacked/ 并派生成员参与解析（Zip-Slip/Zip-Bomb 防护，嵌套 zip 不递归）",
    )
    ingest.add_argument(
        "--convert-dwg",
        action="store_true",
        help="配合 --drawings 将 .dwg 经本机转换器（LibreDWG/ODA）转 DXF 后做几何索引（需本机转换器，缺失时显式登记不可用）",
    )
    ingest.add_argument(
        "--dwg-converter",
        default=None,
        help="DWG 转换器可执行文件路径（配合 --convert-dwg；未指定时在 PATH 中探测 dwg2dxf/ODAFileConverter）",
    )
    ingest.set_defaults(func=cmd_ingest)

    calc = sub.add_parser("calc", help="工程计算：计算器清单、型钢库、国标分类与单项计算")
    calc.add_argument("--list", action="store_true", help="列出计算器")
    calc.add_argument("--sections", action="store_true", help="列出型钢截面")
    calc.add_argument("--family", help="型钢族筛选（与 --sections 配合）")
    calc.add_argument("--spec", help="型钢规格筛选（与 --sections 配合）")
    calc.add_argument("--taxonomy", action="store_true", help="国标专业分类")
    calc.add_argument("--standards", action="store_true", help="全集标准/图集目录检索（可配合 --standard-query/--standard-kind/--mandatory/--id 按计算器反查）")
    calc.add_argument("--standard-query", help="标准检索关键词（规范号/名称子串，与 --standards 配合）")
    calc.add_argument("--standard-kind", help="标准类型筛选 mandatory_general/gb_standard/industry_standard/atlas/handbook/tsg_regulation（与 --standards 配合）")
    calc.add_argument("--standard-code", help="按规范号精确查询单条（与 --standards 配合）")
    calc.add_argument("--mandatory", action="store_true", help="仅强制性条目（与 --standards 配合）")
    calc.add_argument("--discipline", help="专业筛选（--list/--taxonomy/--standards 配合）")
    calc.add_argument("--hazardous", action="store_true", help="仅危大节点（与 --taxonomy 配合）")
    calc.add_argument("--id", dest="calc_id", help="计算器 ID（与 --input 配合运行单项计算）")
    calc.add_argument("--catalog-id", help="工程试算目录号，如 PM01-004，须配合 --input 和 --out-bundle")
    calc.add_argument("--out-bundle", help="专用书图目录，以 current.json 标识本次运行")
    calc.add_argument("--input", help="参数 JSON 文件路径（与 --id 配合）")
    calc.add_argument("--out-json", help="结果输出 JSON 路径")
    calc.add_argument("--out-md", help="计算书 Markdown 输出路径")
    calc.add_argument("--out-typ", help="计算书 Typst 输出路径")
    calc.add_argument("--out-svg", help="计算简图 SVG 输出路径（单给本项沿用 legacy 简图；与图纸参数同给输出参数化 SVG）")
    calc.add_argument("--drawing-type", help="参数化图纸类型（如 scaffold_fastener_elevation/pit_section/climbing_scaffold_elevation；缺省按 calc_id 自动选择）")
    calc.add_argument("--out-spec", help="图纸 spec JSON 输出路径")
    calc.add_argument("--out-png", help="参数化图纸高清 PNG 输出路径（本机 Chrome/Edge headless 渲染）")
    calc.add_argument("--drawing-no", help="图号（缺省按 calc_id/图型生成）")
    calc.add_argument("--drawing-version", default="A", help="图纸版本（默认 A）")
    calc.add_argument("--png-scale", type=float, default=2.0, help="PNG 相对 SVG 的倍率（默认 2）")
    calc.add_argument("--drawing-geometry", help="图纸专用几何 JSON（如基坑平面长宽、支撑层标高、机位数量；不参与计算）")
    calc.add_argument("--batch", help="批量参数 JSON（[{calc_id, params}]）")
    calc.add_argument("--json", action="store_true", help="输出 JSON")
    calc.set_defaults(func=cmd_calc)

    return parser


def main(argv: list[str] | None = None) -> int:
    try:
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")
        if hasattr(sys.stderr, "reconfigure"):
            sys.stderr.reconfigure(encoding="utf-8")
    except Exception:  # pragma: no cover - 特殊捕获环境
        pass
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except (ProjectError, DeriveError, IngestError, TableExtractionError, DrawingExtractionError, PlanError, GraphicsError, PersonnelError, ProcedureError, ResumeError, MatrixError, RequirementImportError, DocumentBuildError, VisualBuildError, EvaluationError, ReviewError, ExportError, VisualReviewError, AnonymityError, CalcCliError) as exc:
        payload = {"ok": False, "code": exc.code, "message": str(exc), "details": exc.details}
        if getattr(args, "json", False):
            _print_json(payload)
        else:
            print(f"错误 [{exc.code}] {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
