import argparse
import csv
import hashlib
import json
import math
import html
import re
import sqlite3
import subprocess
from collections import Counter
from pathlib import Path


MODULES = ("pmsc", "pmmb", "pmqjk", "pmjps")
FIELDS = {
    "GroundScaffold": {"ScaffoldBasePara.High": ("height_m", 1), "ScaffoldBasePara.h": ("step_m", 1),
                       "ScaffoldBasePara.La": ("longitudinal_spacing_m", 1),
                       "ScaffoldBasePara.Lb": ("transverse_spacing_m", 1),
                       "WindLoad.W0": ("wind_pressure_kPa", 1), "WallLinker.L0": ("tie_length_m", .001)},
    "GirderBuckle": {"GirderWidth": ("beam_width_m", .001), "GirderHeight": ("beam_height_m", .001),
                     "SidesThick": ("slab_m", .001), "la": ("span_m", .001), "lb": ("width_m", .001),
                     "h": ("step_m", .001), "G2K": ("density_kN_m3", 1), "Board.BoardThick": ("panel_mm", 1)},
    "BuckleBoard": {"ConcreteSlabThick": ("slab_m", .001), "StrutHeight": ("support_height_m", 1),
                    "h": ("step_m", .001), "la": ("span_m", .001), "lb": ("width_m", .001),
                    "G2k": ("density_kN_m3", 1), "Board1Param.t": ("panel_mm", 1)},
    "TEarthWorkSideSlope": {"h": ("slope_height_m", 1), "gamma": ("soil_unit_weight_kN_m3", 1),
                            "C": ("cohesion_kPa", 1), "phi": ("friction_deg", 1), "q": ("surcharge_kPa", 1)},
}
FIELDS["GirderBuckleShare"] = FIELDS["GirderBuckle"]


def parse(path):
    group = ""
    for no, line in enumerate(path.read_text(encoding="gb18030").splitlines(), 1):
        line = line.strip()
        if line.startswith("[") and line.endswith("]"):
            group = line[1:-1]
        elif group and "=" in line and not line.startswith((";", "#")):
            key, value = line.split("=", 1)
            yield group, key.strip(), value.strip(), no


def field_type(v):
    if not v:
        return "empty"
    if v.lower() in {"true", "false"}:
        return "bool"
    try:
        number = float(v)
    except ValueError:
        return "text"
    if not math.isfinite(number) or (number != 0 and not 1e-12 <= abs(number) < 1e12):
        return "quarantine"
    return "number"


def export(out, name, header, rows):
    with (out/name).open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(header)
        for row in rows:
            writer.writerow(["'"+v if isinstance(v, str) and v.startswith(("=", "+", "-", "@")) else v for v in row])


def inventory(app, out):
    out.mkdir(parents=True, exist_ok=True)
    groups, fields, proposals, tables, schemes, images = Counter(), [], [], [], [], []
    originals, quarantined, bindings = Counter(), [], []
    layouts = []
    for path in sorted((app/"DefaultSet").glob("*.ini")):
        module = path.stem
        for group, key, value, line in parse(path):
            originals[module, group] += 1
            exact = group
            group = re.sub(r"\s+info(?:r)?mation$", "", group, flags=re.I)
            groups[module, group] += 1
            kind = field_type(value)
            fields.append((module, group, key, kind, line, exact))
            if kind == "quarantine":
                quarantined.append((module, exact, key, line, "异常量级，禁止自动导入"))
            if key.lower().endswith("collectionitemcount") and kind == "number":
                bindings.append((module, exact, key, line, value))
            if module in MODULES and key in FIELDS.get(group, {}) and kind == "number":
                name, factor = FIELDS[group][key]
                proposals.append((module, group, key, line, name, factor, round(float(value)*factor, 10), "待核"))
    for path in sorted(app.rglob("*.db")):
        module = str(path.relative_to(app))
        if path.read_bytes()[:16] != b"SQLite format 3\0":
            continue
        db = sqlite3.connect(path.resolve().as_uri()+"?mode=ro&immutable=1", uri=True)
        try:
            db.execute("pragma trusted_schema=OFF")
            for (name,) in db.execute("select name from sqlite_master where type='table' order by name"):
                if name.startswith("sqlite_") or not re.fullmatch(r"\w+", name):
                    continue
                cols = [r[1] for r in db.execute(f'pragma table_info("{name}")')]
                tables.append((module, name, len(cols), ",".join(cols)))
        finally:
            db.close()
    for path in sorted(app.rglob("*")):
        if path.is_file():
            rel = path.relative_to(app)
            if path.suffix.lower() == ".dwg":
                with path.open("rb") as stream:
                    signature = stream.read(6).decode("ascii", "replace")
                layouts.append((rel.parts[0], rel.as_posix(), signature, path.stat().st_size))
            images.append((rel.parts[0] if len(rel.parts)>1 else "app", path.suffix.lower(), rel.as_posix()))
    for folder in sorted(p.name for p in (app/"我的方案").iterdir() if p.is_dir()):
        for path in sorted((app/"我的方案"/folder).rglob("SchemeConfig.ini")):
            for group, key, value, line in parse(path):
                if key.isdigit():
                    schemes.append((folder, path.parent.name, group, key, value, line))
    export(out, "raw-sections.csv", ["配置","原始节名","字段行数"], [(*k,v) for k,v in sorted(originals.items())])
    export(out, "quarantine.csv", ["配置","节名","字段","行号","处理方式"], quarantined)
    export(out, "collections.csv", ["配置","节名","计数键","行号","声明长度"], bindings)
    export(out, "dwg.csv", ["模块","相对路径","文件头","字节数"], layouts)
    export(out, "sections.csv", ["配置","参数节","字段行数"], [(*k,v) for k,v in sorted(groups.items())])
    pages = subprocess.run(["pdftotext", "-enc", "UTF-8", "-layout", str(app/"建筑施工云安全计算帮助手册.pdf"), "-"],
                           check=True, capture_output=True).stdout.decode().split("\f")
    if not pages[-1].strip():
        pages.pop()
    headings = []
    for no, page in enumerate(pages, 1):
        lines = [s.strip() for s in page.splitlines() if s.strip()]
        titles = [x for x in lines if re.match(r"^(?:第.{1,6}[章节篇]|[一二三四五六七八九十]+、)", x) and len(x)<46 and "---" not in x]
        params = [x.split("：")[0].strip() for x in lines if "：" in x and 1<len(x.split("：")[0])<=24]
        headings.append((no, len(page.strip()), " / ".join(titles), " / ".join(params)))
    export(out, "manual.csv", ["物理页","文本层长度","标题候选","参数标签候选"], headings)
    help_rows = []
    for file in sorted(app.glob("*.CHM")):
        data = subprocess.check_output(["7z","e","-so",str(file),"*.hhc"]).decode("gb18030")
        for block in re.findall(r'<object type="text/sitemap">(.*?)</object>', data, re.I | re.S):
            attrs = dict(re.findall(r'<param name="([^"]+)" value="([^"]*)"', block, re.I))
            if "Name" in attrs:
                help_rows.append((file.name, html.unescape(attrs["Name"]), attrs.get("Local", "")))
    export(out, "help.csv", ["来源","主题","定位"], help_rows)
    mapping = []
    for row in csv.reader(Path(__file__).with_name("targets.csv").read_text(encoding="utf-8").splitlines()[1:]):
        cid, label, module, section, page = row
        count = groups[module, section]
        mapping.append((cid, label, module, section, page if page != "-" else "", count,
                        "候选节名待核" if count else "未命中", "未实测"))
    export(out, "catalog.csv", ["编号","项目","模块","参数节候选","手册物理页","字段行数","映射","品茗"], mapping)
    export(out, "fields.csv", ["模块","配置节","键","类型","行","原始节名"], fields)
    export(out, "conversions.csv", ["模块","配置节","键","行","目标字段","换算","候选值","状态"], proposals)
    export(out, "tables.csv", ["模块","表名","列数","列"], tables)
    export(out, "schemes.csv", ["类别","目录","配置节","方案编号","模板","行"], schemes)
    export(out, "assets.csv", ["模块","格式","相对位置"], images)
    stats = {"manual": len(headings), "chm_topics": len(help_rows),
             "ini": len({m for m,_ in groups}), "db": len({row[0] for row in tables}),
             "raw_sections": len(originals), "sections": len(groups), "collection_counts": len(bindings), "keys": len(fields), "candidates": len(proposals),
             "quarantine": sum(r[3]=="quarantine" for r in fields), "tables": len(tables),
             "scheme_links": len(schemes), "assets": len(images), "mapped": sum(bool(r[5]) for r in mapping),
             "manual_pages": sum(bool(r[4]) for r in mapping), "modules": {}}
    for m in MODULES:
        stats["modules"][m] = {"sections": sum(k[0]==m for k in groups),
                               "keys": sum(r[0]==m for r in fields),
                               "quarantine": sum(r[0]==m and r[3]=="quarantine" for r in fields),
                               "drawings": sum(r[:2]==(m,".dwg") for r in images)}
    updates = []
    data_file = Path(__file__).with_name("changes.psv")
    for line in data_file.read_text(encoding="utf-8").splitlines():
        no, area, feature, branch, module, names, test = line.split("|")
        candidates = names.split()
        hits = [n for n in candidates if (module, n) in groups]
        updates.append([no, area, feature, branch, module, names, len(hits), len(candidates),
                        "候选节名" if hits else "说明或模块级证据", test])
    export(out, "v6-changes.csv", ["升级序号","领域","内容","分支","资料","候选节","命中","候选数","证据级别","后续验收"], updates)
    unbound = [(m,g,c) for (m,g),c in sorted(groups.items()) if (m,g) not in {(r[2],r[3]) for r in mapping}]
    export(out, "unbound.csv", ["配置","未被旧任务号单独引用的配置节","字段行数"], unbound)
    raw_files = []
    for file in sorted((app/"DefaultSet").glob("*.ini")):
        active = None
        for no, txt in enumerate(file.read_text(encoding="gb18030").splitlines(), 1):
            txt = txt.strip()
            if txt.startswith("[") and txt.endswith("]"):
                active = [file.stem, txt[1:-1], no, 0]
                raw_files.append(active)
            elif active and "=" in txt and not txt.startswith((";", "#")):
                active[3] += 1
    export(out, "physical-sections.csv", ["配置","原名","开始行","字段行数"], raw_files)
    stats["physical_sections"] = len(raw_files)
    stats["unbound"] = len(unbound)
    stats["v6_changes"] = len(updates)
    stats["v6_unresolved"] = [r[0] for r in updates if r[6]!=r[7]]
    stats["dwg_formats"] = dict(Counter(row[2] for row in layouts))
    stats["regional_schemes"] = dict(Counter(row[1] for row in schemes if row[0] in {"模板","脚手架"}))
    return stats


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--app", required=True, type=Path)
    p.add_argument("--installer", required=True, type=Path)
    p.add_argument("--out", required=True, type=Path)
    args = p.parse_args()
    if args.out.resolve().is_relative_to(args.app.resolve().parent):
        p.error("安装资料仅供读取")
    listing = subprocess.check_output(["innoextract", "--list", "--list-checksums", str(args.installer)],
                                      encoding="utf-8")
    checked = 0
    entries = {}
    for rel, sha in re.findall(r'"app[\\/]([^"]+)".*?SHA-1 ([a-fA-F0-9]{40})', listing):
        file = (args.app/rel.replace(chr(92), "/")).resolve()
        if not file.is_relative_to(args.app.resolve()):
            p.error("安装包包含越界路径")
        entries.setdefault(file, set()).add(sha.lower())
    for file, hashes in entries.items():
        if hashlib.sha1(file.read_bytes()).hexdigest() not in hashes:
            p.error("解包资料校验不一致 "+file.name)
        checked += 1
    extras = {}
    for name, sha in re.findall(r'"commonappdata[\\/]([^"\r\n]+)".*?SHA-1 ([a-fA-F0-9]{40})', listing):
        base = args.app.parent/"commonappdata"
        path = (base/name.replace(chr(92), "/")).resolve()
        if not path.is_relative_to(base.resolve()) or hashlib.sha1(path.read_bytes()).hexdigest() != sha.lower():
            p.error("共享目录校验不一致")
        extras[path] = sha
    if checked == 0:
        p.error("未获得校验信息")
    stats = inventory(args.app, args.out)
    if stats["assets"] != checked:
        p.error("安装资源有缺失或额外文件")
    stats["checksums_verified"] = checked
    stats["common_verified"] = len(extras)
    with args.installer.open("rb") as stream:
        stats["installer_sha256"] = hashlib.file_digest(stream, "sha256").hexdigest()
    raw = json.dumps(stats, ensure_ascii=False, indent=2)
    print(raw)
    (args.out/"summary.json").write_text(raw, encoding="utf-8")


if __name__ == "__main__":
    main()
