import argparse
import csv
import hashlib
import json
import re
from pathlib import Path

from pypdf import PdfReader


BASE = Path(__file__).resolve().parents[2]
CORE = {f"PM{m:02}-{i:03}" for m, n in ((1, 56), (2, 64), (5, 11), (6, 4)) for i in range(1, n+1)}
P0 = {"PM01-001", "PM01-004", "PM02-001", "PM02-025", "PM02-026", "PM02-039", "PM05-001", "PM05-003",
      "PM06-001", "PM06-002", "PM06-003", "PM06-004"}


def read(path):
    return json.loads(path.read_text(encoding="utf-8"),
                      parse_constant=lambda _: (_ for _ in ()).throw(ValueError("nonfinite")))


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def expect(ok, message):
    if not ok:
        raise ValueError(message)


def inspect(root, cid, inputs):
    import ezdxf
    from PIL import Image

    pointer = read(root/"current.json")
    run = pointer["run_id"]
    expect(pointer["state"] == "ready" and re.fullmatch("run-[a-f0-9]{32}", run), "invalid pointer")
    out = root/run
    expect(sha(out/"manifest.json") == pointer["manifest_sha256"], "manifest mismatch")
    manifest = read(out/"manifest.json")
    expect(manifest["catalog_id"] == cid == pointer["catalog_id"] and manifest["run_id"] == run, "identity")
    expect(manifest["reference_status"] == "pending" and manifest["construction_use_allowed"] is False, "status")
    expect(sha(out/"input.json") == pointer["input_sha256"] == manifest["input_sha256"], "input hash")
    expect(read(out/"input.json") == inputs, "input")
    files = manifest["files"]
    expect(set(files) == {p.name for p in out.iterdir()} - {"manifest.json"}, "missing/extra files")
    for name, expected in files.items():
        expect(sha(out/name) == expected, name)
    if manifest.get("scope") == "local_record":
        expect(set(files) == {"input.json", "record.json"} and manifest["sheets"] == 0, "record files")
        record = read(out/"record.json")
        expect(record["remote_action"] is False and record["construction_use_allowed"] is False
               and record["reference_status"] == "pending", "record flags")
        index = {r["id"]: next(v for k,v in r.items() if k != "id") for r in inputs["items"]}
        expect(record["selected"] == {i:index[i] for i in inputs["selected"]}, "record selection")
        return {"input": inputs, "record": record}
    model, results, trace, links = (read(out/(nm+".json")) for nm in ("model", "results", "trace", "links"))
    audit, parameters = (read(out/(nm+".json")) for nm in ("audit", "parameters"))
    expect(audit["identity"] == parameters["identity"] == model["identity"], "表格版本")
    expect(all(manifest[k] == v for k,v in model["identity"].items()), "模型版本")
    expect(audit["checks"] == trace["checks"] and audit["pending"], "审核表")
    for row in parameters["rows"]:
        value = inputs
        for key in re.findall(r"[^.\[\]]+", row["field"]):
            value = value[int(key)] if isinstance(value, list) else value[key]
        expect(mismatch(value, row["value"]) == "", row["field"])
    expect(parameters["rows"], "缺少参数表")
    expect(results["passed"] is False and results["results"]["construction_use_allowed"] is False, "false pass")
    expect(len(results["checks"]) == len(trace["checks"]) > 0, "checks")
    expect(all(a["passed"] is b["passed"] for a, b in zip(results["checks"], trace["checks"])), "verdict")
    expect(set(links) == set(model["sheets"]) and len(links) == manifest["sheets"] > 0, "index")
    pages = PdfReader(out/"report.pdf").pages
    expect(len(PdfReader(out/"drawings.pdf").pages) == len(links), "sheets")
    texts = ["".join(page.extract_text().split()) for page in pages]
    expect(len(texts) == manifest["report_pages"] and all(texts) and "品茗" in texts[0], "PDF")
    geometries = {}
    for code, row in links.items():
        expect(re.fullmatch(re.escape(cid)+r"-D\d+", code), "sheet id")
        spec = read(out/(code+".spec.json"))
        expect(spec["run_id"] == run and spec["input_sha256"] == manifest["input_sha256"], code)
        expect(all(code in texts[n-1] for n in row["report_pages"]), "page")
        from xml.etree.ElementTree import parse

        svg = out/(code+".svg")
        expect(run in svg.read_text(encoding="utf-8"), "svg")
        expect([node.attrib["data-member"] for node in parse(svg).iter() if "data-member" in node.attrib]
               == [line[-1] for line in spec["lines"]], "SVG 构件编号")
        with Image.open(out/(code+".png")) as im:
            expect(im.width > 1000 and im.convert("L").getextrema()[0] < 100, "PNG")
        doc = ezdxf.readfile(out/(code+".dxf"))
        expect(not doc.audit().errors, "DXF audit")
        notes = [e.dxf.text for e in doc.modelspace().query("TEXT")]
        expect(run in notes and any("禁止用于施工" in t for t in notes), "DXF revision")
        expect(set(row["members"]) == {line[-1] for line in spec["lines"]}, "构件索引")
        lines = list(doc.modelspace().query("LINE"))
        expect(doc.units == 4 and len(lines) == len(spec["lines"]) > 0, "DXF")
        for actual, expected in zip(lines, spec["lines"]):
            expect([tag.value for tag in actual.get_xdata("TB_MEMBER")] == [expected[-1], code, run], "DXF 构件编号")
            xy = [actual.dxf.start.x, actual.dxf.start.y, actual.dxf.end.x, actual.dxf.end.y]
            expect(actual.dxf.layer == expected[0] and all(abs(a-1000*b)<1e-6 for a,b in zip(xy, expected[1:5])), "coordinates")
        geometries[code] = spec["lines"]
    return {"input": inputs, "trace": trace, "results": results, "drawings": geometries}


def mismatch(actual, ref, path="$"):
    if type(actual) is not type(ref):
        return path
    if isinstance(ref, dict):
        if actual.keys() != ref.keys():
            return path+".keys"
        for key in sorted(ref):
            diff = mismatch(actual[key], ref[key], path+"."+key)
            if diff:
                return diff
    elif isinstance(ref, list):
        if len(actual) != len(ref):
            return path+".length"
        for i, (a, b) in enumerate(zip(actual, ref)):
            diff = mismatch(a, b, f"{path}[{i}]")
            if diff:
                return diff
    elif actual != ref:
        return path
    return ""


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--scope", choices=("p0", "core", "all"), default="core")
    parser.add_argument("--reference-root", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--generate", action="store_true")
    parser.add_argument("--synthetic", action="store_true")
    args = parser.parse_args()
    if args.synthetic and args.reference_root:
        parser.error("合成与实测模式互斥")
    if args.reference_root and args.out.resolve().is_relative_to(args.reference_root.resolve()):
        parser.error("对照输入目录只读")
    args.out.mkdir(parents=True, exist_ok=True)
    ids = P0 if args.scope == "p0" else CORE
    if args.scope == "all":
        path = BASE/"docs/requirements/2026-12-25-品茗云安全逐项对标开发任务书.md"
        entries = re.findall(r"^\|(PM\d+-\d+)\|", path.read_text(encoding="utf-8"), re.M)
        ids = set(entries)
        expect(len(entries) == len(ids), "duplicate id")
        expect(len(ids) == 287 and CORE <= ids, "catalog mismatch")
    examples = read(BASE/"examples/safety-parity/synthetic.json")
    mapping = {cid: group["input"] for group in examples for cid in group["ids"]}
    expect(set(mapping) == CORE and sum(len(g["ids"]) for g in examples) == len(CORE), "fixture coverage")
    if args.scope == "all":
        examples += read(BASE/"examples/safety-parity/extended.json")
        mapping = {cid: group["input"] for group in examples for cid in group["ids"]}
        expect(set(mapping) == ids and sum(len(g["ids"]) for g in examples) == len(ids), "all fixtures")
    rows = []
    for cid in sorted(ids):
        state, reason = "pending", "missing_reference"
        try:
            if cid not in mapping:
                reason = "not_implemented"
            else:
                sample = args.reference_root/(cid+".json") if args.reference_root else None
                ref = read(sample) if sample and sample.is_file() else None
                if args.synthetic or ref is not None:
                    inputs = mapping[cid] if args.synthetic else ref["expected"]["input"]
                    root = args.out/("synthetic" if args.synthetic else "reference")/cid
                    if args.generate:
                        from tenderblueprint.engineering.calc.site_bundle import publish
                        publish(cid, inputs, root)
                    actual = inspect(root, cid, inputs)
                    if args.synthetic:
                        state = "record_ok" if "record" in actual else "synthetic_ok"
                        reason = "pending_reference"
                    else:
                        expect(all(ref[k] for k in ("version", "region", "evidence", "case_id")), "provenance")
                        expect(ref["version"] == "6.0.0.31773.5", "V6.0 build mismatch")
                        reason = mismatch(actual, ref["expected"])
                        state = "failed" if reason else "case_equal_pending_review"
        except Exception as exc:
            state, reason = "failed", type(exc).__name__ + (": "+str(exc)[:120] if args.synthetic else "")
            if args.synthetic:
                print(cid, state, str(exc)[:200], flush=True)
        rows.append([cid, state, reason])
        if len(rows) % 10 == 0:
            print(len(rows), "/", len(ids), flush=True)
    with (args.out/"catalog.csv").open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["catalog_id", "state", "reason"])
        writer.writerows(rows)
    (args.out/"cases.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")
    print({key: sum(row[1] == key for row in rows) for key in sorted({row[1] for row in rows})})
    return int(any(row[1] not in {"synthetic_ok", "record_ok"} for row in rows))


if __name__ == "__main__":
    raise SystemExit(main())
