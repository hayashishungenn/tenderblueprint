import hashlib
import json
import os
import subprocess
import tempfile
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path
from uuid import uuid4

from ...workflow.state import atomic_write_json
from .base import canonical_status
from .report import _esc, render_calc_markdown, render_calc_typst
from .site_draw import draw
from .site_components import NAMES, component
from .site_models import SUPPORT, frame, require, shoring
from .site_pit import dry_slip, staged_pit
from .site_variants import VARIANTS, variant
from .site_extension import TITLES, RECORDS, extend, record


ROUTES = set(NAMES) | set(VARIANTS) | {"PM05-001", "PM05-003"}


def solve(cid, p):
    require(isinstance(p, dict), "输入须为对象")
    if cid in ("PM05-001","PM05-006") and "dry_slip" in p:
        study,history=solve(cid,{k:v for k,v in p.items() if k!="dry_slip"})
        dry_slip(study,p["dry_slip"])
        study.result.params=dict(p)
        return study,history
    if cid in TITLES:
        require(cid not in RECORDS, "该目录仅登记资料，无计算模型")
        study, history = extend(cid, p, solve)
        study.result.results.setdefault("pending_items", ["品茗同版对照、专用工况与节点构造待核"])
        return study, history
    require(cid in ROUTES, f"not_implemented: {cid} 尚未接入整包")
    if "support_floor" in p:
        require("bearing_reference" not in p,"楼板支承不适用地基折减表")
        slab = p["support_floor"]
        require(isinstance(slab, dict) and "reaction_kN" not in slab, "楼板作用应由架体反力自动传入")
        main = {k:v for k,v in p.items() if k != "support_floor"}
        if cid == "PM01-004":
            require("slab_reaction_limit_kN" in main, "须明确选择楼板支承")
            study = frame(cid, main)
            force = study.result.results["slab_reaction_kN"]
            key = "单立杆标准反力"
        else:
            require(cid.startswith("PM02-") and int(cid[-3:]) in SUPPORT, "该工况未定义楼板传力")
            study = shoring(cid, main)
            key = study.result.results["control"]
            force = study.result.results["post_kN"][key]
        receiver = component("PM02-005", dict(slab, reaction_kN=force))
        study.result.params = dict(p)
        study.result.results["support_floor"] = receiver.result.results
        study.result.checks.extend(receiver.result.checks)
        study.result.assumptions.extend(receiver.result.assumptions)
        study.steps.append(f"{key} 传至下部楼板 {force:.6g} kN，仅计控制点附加作用，同一组合下另核邻杆叠加。")
        study.steps.extend(receiver.steps)
        study.sheets.extend(receiver.sheets)
        return study, []
    if cid == "PM05-005" and "rows" in p:
        from .site_variants import nail_stages
        return nail_stages(p)
    if cid in VARIANTS:
        return variant(cid, p), []
    if cid.startswith("PM05"):
        return staged_pit(cid, p)
    if cid in {"PM01-004", "PM01-005", "PM01-007", "PM01-009"}:
        return frame(cid, p), []
    if cid.startswith("PM02-") and int(cid[-3:]) in SUPPORT:
        return shoring(cid, p), []
    return component(cid, p), []


def dump(data):
    return json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def compile_pdf(root, name):
    from pypdf import PdfReader

    proc = subprocess.run(["typst", "compile", "--root", ".", name+".typ", name+".pdf"],
                          cwd=root, capture_output=True, timeout=90)
    require(proc.returncode == 0, proc.stderr.decode("utf-8", errors="replace")[:800])
    reader = PdfReader(root/(name+".pdf"))
    require(len(reader.pages) > 0, "PDF 无页面")
    return [page.extract_text() for page in reader.pages]


def _parameters(value, path=""):
    if isinstance(value, dict) and value:
        for key, child in value.items():
            yield from _parameters(child, path+"."+key if path else key)
    elif isinstance(value, list) and value:
        for i, child in enumerate(value):
            yield from _parameters(child, f"{path}[{i}]")
    else:
        yield {"field": path, "value": value}


def _write(root, cid, inputs, run):
    if cid in RECORDS:
        data = record(cid, inputs)
        for name, obj in (("input", inputs), ("record", data)):
            (root/f"{name}.json").write_bytes(dump(obj).encode())
        manifest = {"catalog_id":cid, "run_id":run, "status":"pending", "scope":"local_record",
                    "reference_status":"pending", "construction_use_allowed":False, "sheets":0,
                    "warning":"仅本地登记，未执行远程操作或工程计算",
                    "input_sha256":digest(dump(inputs).encode()),
                    "files":{file.name:digest(file.read_bytes()) for file in root.iterdir()}}
        (root/"manifest.json").write_bytes(dump(manifest).encode())
        return manifest
    import pypdfium2 as pdfium

    study, history = solve(cid, inputs)
    result = study.result
    result.results.setdefault("pending_items", []).append("品茗实测及专项完整性待核")
    result.params = dict(inputs)
    output = result.to_dict()
    status = canonical_status(output)["status"]
    require(status != "invalid", "计算结果状态非法")
    warning = "存在超限，须复核" if any(not c.passed for c in result.checks) else "专业复核待完成"
    if status == "blocked" or result.blocked_reasons:
        warning = "阻断 · "+warning
    identity = {"catalog_id": cid, "run_id": run, "input_sha256": digest(dump(inputs).encode()),
                "reference_status": "pending", "construction_use_allowed": False,
                "status": status, "warning": warning}
    codes = [f"{cid}-D{i:02}" for i in range(1, len(study.sheets)+1)]
    identity.update({"target_version": "2027 V6.0", "target_build": "6.0.0.31773.5",
                     "region": "pending", "scope": "partial_screening",
                     "review_status": "pending_professional_review",
                     "failed_checks": [c.name for c in result.checks if not c.passed]})
    model = {"identity": identity, "quantities": study.quantities, "sheets": list(codes)}
    links = {}
    trajectory = {"steps": study.steps, "stages": history, "assumptions": result.assumptions,
                  "checks": [asdict(c) for c in result.checks], "raw": result.results}
    parameters = {"identity": identity, "rows": list(_parameters(inputs))}
    audit = {"identity": identity, "checks": trajectory["checks"], "pending": result.results["pending_items"]}
    for name, data in (("input", inputs), ("results", output), ("trace", trajectory), ("model", model),
                       ("parameters", parameters), ("audit", audit)):
        (root/f"{name}.json").write_bytes(dump(data).encode("utf-8"))
    gallery = ['#set page(width: 420mm, height: 297mm, margin: 0mm)']
    index = []
    for code, sheet in zip(codes, study.sheets):
        (root/f"{code}.spec.json").write_text(dump({**identity, **asdict(sheet), "drawing_no": code,
                                                    "unit": "m"}), encoding="utf-8")
        draw(sheet, code, run, root, warning)
        links[code] = {"members": sorted({line[-1] for line in sheet.lines}), "drawing_page": len(index)+1,
                       "calculation": result.calc_id, "trace": "trace.json", "title": sheet.title}
        index.append(code+" "+sheet.title)
        gallery.append(f'#image("{code}.svg", width: 100%, height: 100%, fit: "contain")')
    (root/"drawings.typ").write_text(gallery[0]+"\n"+"\n#pagebreak()\n".join(gallery[1:]), encoding="utf-8")
    require(len(compile_pdf(root, "drawings")) == len(codes), "出图页数与图号不符")
    with pdfium.PdfDocument(root/"drawings.pdf") as pdf:
        for i, code in enumerate(codes):
            page = pdf[i]
            page.render(scale=1.6).to_pil().save(root/f"{code}.png")
            page.close()
    notice = f"{cid} / {run} / 品茗实测待核 / {warning} / 禁止用于施工"
    listing = ["计算过程", *study.steps, "工程量与模型统计",
               *(f"{k} = {v:.6g}" for k, v in study.quantities.items()), "图纸目录", *index]
    from dataclasses import replace

    details = {"slip_points","slices","ground_points"} if "slip_points" in result.results else set()
    if "surface_trials" in result.results:
        details.add("surface_trials")
    if "zones" in result.results:
        details.add("zones")
    if "support_floor" in result.results:
        details.add("support_floor")
    if "member_forces" in result.results:
        details.update({"member_forces","node_displacements","reactions"})
    printable = replace(result, results={k:v for k,v in result.results.items() if k not in details},
                        params={k:v for k,v in inputs.items() if k!="dxf_text"})
    (root/"report.md").write_text(notice+"\n\n"+render_calc_markdown(printable)+"\n\n"+"\n\n".join(listing),
                                  encoding="utf-8")
    typ = ['#set text(font: ("Microsoft YaHei", "SimSun"), size: 10pt, lang: "zh")',
           '#set page(paper: "a4", margin: 20mm, numbering: "1", header: [施工安全试算  /  '+cid+'  /  品茗待核，禁止施工])',
           '= '+_esc(result.title), _esc(notice), '== 试算摘要',
           _esc(f"目标 V6.0 / 地区待核 / 验算 {len(result.checks)} 项 / 超限 {len(identity['failed_checks'])} 项 / 图纸 {len(codes)} 张"),
           *["- "+_esc(name) for name in identity["failed_checks"]],
           '#outline(depth: 2)', '#pagebreak()',
           render_calc_typst(printable), '== 过程与图纸索引']
    typ += [_esc(line)+"\n" for line in listing]
    typ += [f'#image("{codes[0]}.svg", width: 95%)']
    (root/"report.typ").write_text("\n".join(typ), encoding="utf-8")
    pages = compile_pdf(root, "report")
    compact = ["".join(t.split()) for t in pages]
    for code in codes:
        found = [i for i, content in enumerate(compact, 1) if code in content]
        require(found, "计算书未检出图号 "+code)
        links[code]["report_pages"] = found
    (root/"links.json").write_text(dump(links), encoding="utf-8")
    (root/"diff.json").write_text(dump({"status": "pending", "reason": "缺授权同版对照样本"}), encoding="utf-8")
    files = {path.name: digest(path.read_bytes()) for path in root.iterdir()}
    manifest = {**identity, "format": 1, "files": files, "report_pages": len(pages), "sheets": len(codes)}
    (root/"manifest.json").write_text(dump(manifest), encoding="utf-8")
    return manifest


@contextmanager
def _lock(root):
    with (root/".bundle.lock").open("a+b") as f:
        f.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def publish(cid, inputs, target):
    root = Path(target).resolve()
    root.mkdir(parents=True, exist_ok=True)
    require(all(x.name in {"current.json", ".bundle.lock"} or x.name.startswith(("run-", ".stage-"))
                for x in root.iterdir()), "目标须为专用整包目录")
    require(not (root/".bundle.lock").is_symlink(), "锁文件路径非法")
    if (root/"current.json").exists():
        prior = json.loads((root/"current.json").read_text(encoding="utf-8"))
        require(isinstance(prior, dict) and prior.get("catalog_id") == cid
                and prior.get("state") in ("building", "failed", "ready")
                and str(prior.get("run_id", "")).startswith("run-"), "目录已用于其他工程或目录号")
    with _lock(root):
        if (root/"current.json").exists():
            require(json.loads((root/"current.json").read_bytes()).get("catalog_id") == cid, "目录号冲突")
        run = "run-"+uuid4().hex
        current = root/"current.json"
        request = {"run_id": run, "catalog_id": cid, "input_sha256": digest(dump(inputs).encode())}
        atomic_write_json(current, {**request, "state": "building"})
        try:
            with tempfile.TemporaryDirectory(dir=root, prefix=".stage-") as tmp:
                stage = Path(tmp)
                manifest = _write(stage, cid, inputs, run)
                stage.rename(root/run)
            pointer = {**request, "state": "ready", "manifest_sha256": digest((root/run/"manifest.json").read_bytes())}
            atomic_write_json(current, pointer)
        except Exception:
            atomic_write_json(current, {**request, "state": "failed"})
            raise
        return {**pointer, "directory": str(root/run), "reference_status": "pending",
                "construction_use_allowed": False, "warning": manifest["warning"], "status": manifest["status"]}
