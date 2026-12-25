from hashlib import sha256 as hash_bytes
import json
import os
from pathlib import Path
import re
import shutil
import subprocess

from ..typesetting.build_inputs import digest
from ..workflow.state import ProjectLock, atomic_write_json, load_state, safe_project_path
from .drawings import DrawingExtractionError

REPORT = "analysis/cad-inspect.json"


def _executable():
    from .cad_update import managed_executable
    managed = managed_executable()
    if managed:
        return managed
    name = "maiyulao-cad.exe" if os.name == "nt" else "maiyulao-cad"
    binary = shutil.which(name)
    if binary or os.name != "nt":
        return binary
    # 只解析官方安装目录的转发脚本，图纸路径不经过 cmd.exe。
    shim = shutil.which("maiyulao-cad.cmd")
    if shim:
        match = re.search(r'(?im)^"%USERPROFILE%[\\/]Tools[\\/]MaiyulaoCAD[\\/]([\d.]+)[\\/]maiyulao-cad\.exe" %\*\s*$',
                          Path(shim).read_text(encoding="utf-8-sig"))
        if match and re.fullmatch(r"\d+(?:\.\d+)+", match[1]):
            target = Path.home() / "Tools" / "MaiyulaoCAD" / match[1] / name
            if target.is_file():
                return str(target)
    return None


def _run(binary, *args):
    return subprocess.run([binary, *args], stdin=subprocess.DEVNULL, capture_output=True,
                          check=True, timeout=120, encoding="utf-8", errors="strict").stdout


def inspect_drawings(project: Path):
    root = project.resolve()
    with ProjectLock(root, purpose="cad-inspect"):
        load_state(root)
        output = safe_project_path(root, REPORT)
        if not output.is_relative_to(root / "analysis"):
            raise DrawingExtractionError("cad_output_invalid", "图纸报告路径越界")
        sources = json.loads(safe_project_path(root, "analysis/index.json").read_bytes())["sources"]
        rows = []
        try:
            binary = _executable()
            if not binary:
                raise FileNotFoundError()
            version = _run(binary, "--version").strip()
        except (OSError, UnicodeError, subprocess.SubprocessError) as exc:
            atomic_write_json(output, {"error": "cad_unavailable", "sources": []})
            raise DrawingExtractionError("cad_unavailable", "请检查本机 maiyulao-cad --version") from exc
        for src in sources:
            rel = src["path"]
            if Path(rel).suffix.lower() not in (".dwg", ".dxf") or not rel.startswith("input/"):
                continue
            row = {key: src[key] for key in ("source_id", "path", "sha256")}
            rows.append(row)
            path = safe_project_path(root, rel)
            try:
                if not path.is_relative_to(root / "input") or digest(path) != src["sha256"]:
                    row["error"] = "source_changed"
                    continue
                data = json.loads(_run(binary, "inspect", str(path), "--full", "--json"))["inspect"]
                if digest(path) != src["sha256"]:
                    row["error"] = "source_changed"
                elif (not isinstance(data, dict) or data.get("ok") is not True
                      or not isinstance(data.get("texts"), list)
                      or any(not isinstance(t, dict) or not isinstance(t.get("text"), str) for t in data["texts"])):
                    row["error"] = "invalid_inspect"
                else:
                    row["inspect"] = data
                    row["needs_review"] = any(data.get(k) for k in (
                        "degraded", "texts_truncated", "needs_oda_fallback", "missing_shx_fonts",
                        "dims_truncated", "grid_tables_truncated"))
            except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
                row["error"] = type(exc).__name__
        summary = dict(report=REPORT, version=version, sources=len(rows),
                       errors=sum("error" in row for row in rows),
                       needs_review=sum(bool(row.get("needs_review")) for row in rows),
                       texts=sum(len(row.get("inspect", {}).get("texts", [])) for row in rows))
        atomic_write_json(output, {"summary": summary, "sources": rows})
        if summary["errors"]:
            raise DrawingExtractionError("cad_inspect_failed", "部分图纸读取失败，请检查图纸报告", summary)
        return summary


def cad_excerpt(root, rel, sha256, anchor, inputs):
    path = safe_project_path(root, REPORT)
    raw = path.read_bytes()
    fingerprint = hash_bytes(raw).hexdigest()
    if inputs.setdefault(REPORT, fingerprint) != fingerprint:
        raise ValueError("图纸报告已变化")
    drawing, = [row["inspect"] for row in json.loads(raw)["sources"]
                if row["path"] == rel and row["sha256"] == sha256 and not row.get("needs_review")]
    if not anchor.get("handle") or drawing["active_layout"] != anchor["layout"]:
        raise ValueError("需核对图纸布局和实体编号")
    text, = [item["text"] for item in drawing["texts"]
             if isinstance(item, dict) and item.get("handle") == anchor["handle"]]
    if not isinstance(text, str):
        raise ValueError("实体文字无效")
    return text
