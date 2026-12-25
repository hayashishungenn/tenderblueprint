import argparse
import ast
import csv
import hashlib
import html
import json
import math
import re
import sqlite3
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

from inventory import FIELDS, export, field_type, parse

ROOT = Path(__file__).resolve().parents[2]
CALC = ROOT / "src/tenderblueprint/engineering/calc"
RULES = {
    "PM02-030": ("手册320–321","门架平行梁跨时核对列距与跨距","交错支撑、方向与支点转换"),
    "PM02-041": ("手册286","核对门架净间距加宽度及跨距","斜撑模数、稳定算法"),
    "PM12-001": ("手册505","按骨料温度列 cw、ci","含水率和出机温度待核，保留近似式"),
    "PM12-003": ("手册506","按运输方式列温损系数","时间与转运次数缺失，保留近似式"),
    "PM12-013": ("手册522", "蒸汽毛管模板按各层热阻与 0.04 计算传热系数", "表格取值、热损失边界"),
    "PM01-004": ("手册86、地基承载力调整系数.rvf、pmsc.dll 14671604", "全国扣件架自动判级与地基系数分项", "手动改级、组合和地基表选用条件"),
    "PM01-023": ("主梁允许挠度两份地区图、pmsc.dll 19747220","地区悬臂挠度另核 2L/400","原筛查与地域适用性"),
    "PM02-002": ("悬挑部分的竖向荷载限值图","表 C-1 指定网格查表","杆件直接传力、含自重与分担宽度"),
    "PM02-003": ("跨空部分的竖向荷载限值图","表 C-2 指定网格查表","支架桁高、分担宽度与实际构造"),
    "PM02-025": ("手册311–312", "梁板共柱，顶层步距独立于托座悬臂", "加柱布置、荷载组合"),
    "PM02-026": ("手册313", "梁底柱独立承受下挂增量，核查分柱传力", "梁板重叠区、节点构造"),
    "PM02-038": ("手册281–282", "按钢级核碗扣板模步距与间距", "模数选用、风附加轴力"),
    "PM02-039": ("手册282–283、风荷载挡风系数图、pmmb.dll 20515680", "步距与纵横距建议值、托座悬臂、敞开架风压", "旧版规程适用性及风组合"),
    "PM05-001": ("侧壁等级表、Boardstake/cal4.3.02.jpg、pmqjk.dll 11572560", "侧壁重要性、主动土压系数、干态给定条分", "等级系数施加、嵌固和滑面搜索"),
    "PM05-006": ("CementBlockWall/Cal4.3.02.jpg","干态给定条分独立复核","地下水、主体几何和控制面搜索"),
    "PM05-004": ("手册401–402、help.CHM、pmqjk.ini:170", "瑞典条分/毕肖普可选，等宽竖条，支挡等级限值", "预设与手册冲突，孔压、圆心搜索及收敛待核"),
    "PM05-007": ("手册405、pmqjk.dll 12323320–12323656", "同级多滑面最小值、均质干态解析最小角", "非均质、外水压、多级坡"),
    "PM05-008": ("手册405、pmqjk.dll 12327400", "同级多滑面比较、给定条块力及传递系数汇总", "R、T、ψ 生成方式及 Janbu 适用性"),
}
# 候选键只用于静态对照，同名字段在不同配置节的量纲和启用条件可能不同。
BIND = {k:dict(v) for k,v in FIELDS.items()}
BIND["GroundScaffold"].update({"ScaffoldBasePara.Gamma":("auto_importance_factor",1),
                              })
BIND["TEarthSlopeStability"] = {"h":("slope_height_m",1), "MethodTypeS":("method",1),
                               "Ks":("Kreq",1)}
BIND["SlidingSlopestability"] = {"SlidingSlopestabilityBaseParam.H":("slope_height_m",1),
                                "SlidingSlopestabilityBaseParam.sCalculationmethod":("method",1)}
BIND["BuckleBoard"].update({"Board1Param.E":("panel_E_MPa",1), "Board1Param.F":("panel_strength_MPa",1)})
for key in ("GirderBuckle", "GirderBuckleShare"):
    BIND[key].update({"Board.E":("panel_E_MPa",1), "Board.F":("panel_strength_MPa",1),
                      "NofUpRightDown":("extra_posts_m",1)})


for section in ("BowlBoard","FastenerBoard","FastenerBoardCombSteel","BoardWheelBuckle",
                "DoorBoard","DoorBigBoard","ToolBoard","WoodBoard"):
    BIND[section] = {**BIND["BuckleBoard"],"Board.BoardThick":("panel_mm",1),
                     "Board.E":("panel_E_MPa",1),"Board.F":("panel_strength_MPa",1)}
for section in ("GirderFormwork","NotGirderFormwork","GirderFormworkCombSteel","GirderOblique",
                "BowlGirderShare","BowlGirder","GirderBuckleSteelBeam","WheelBuckleGirderShare",
                "WheelBuckleGirderNotShare","DoorGirder","DoorBigGirder","WoodGirder"):
    BIND[section] = dict(BIND["GirderBuckle"])


def rvf(data):
    header = re.compile(rb"(?<!\d)\d+ (\d+) -?\d+ ([89]) 0 0\r\n")
    for match in header.finditer(data):
        at = match.end()
        for i in range(min(int(match[1]), 1000)):
            end = data.find(b") ", at, at+65536)
            if end < 0 or (end-at) % 2:
                break
            try:
                value = data[at:end].decode("utf-16-le")
            except UnicodeDecodeError:
                break
            if not all(c.isprintable() or c.isspace() for c in value):
                break
            yield at, match[2]==b"9" and not i, value
            at = end+2


def rich_text(data):
    text = data.decode("latin1")
    text = re.sub(r"\\(?:pict|objdata)\b[^{}]*", "", text)
    text = re.sub(r"\\u(-?\d+)(?:\\'[0-9a-fA-F]{2}){0,2}", lambda m:chr(int(m[1])%65536),text)
    text = re.sub(r"(?:\\'[0-9a-fA-F]{2})+",lambda m:bytes.fromhex(m[0].replace("\\'","")).decode("gb18030","replace"),text)
    text = re.sub(r"\\(?:par|row|cell)\b", "\n", text)
    return re.sub(r"\\[A-Za-z]+-?\d* ?|[{}]", "", text)


def chm(file):
    table = subprocess.check_output(["7z","l","-slt","-sccUTF-8",str(file)]).decode()
    for name in re.findall(r"^Path = (.+?\.html?)\r?$",table,re.I|re.M):
        data = subprocess.check_output(["7z","e","-so","-spd",str(file),name])
        if not data:
            raise ValueError("帮助页为空 "+name)
        raw = data.decode("utf8" if b"charset=utf-8" in data.lower() else "gb18030","replace")
        body = re.sub(r"<(script|style)\b.*?</\1>", "",raw,flags=re.S|re.I)
        body = re.sub(r"<(?:br|/p|/tr|/div|/h\d)\b[^>]*>", "\n",body,flags=re.I)
        yield name,html.unescape(re.sub(r"<[^>]+>", " ",body))


def doc_fragment(data):
    if len(data)<32 or data[:2]!=b"\xec\xa5" or int.from_bytes(data[10:12],"little") & 0x8100:
        return ""
    start,end = int.from_bytes(data[24:28],"little"),int.from_bytes(data[28:32],"little")
    if not 32<=start<end<=len(data):
        return ""
    try:
        text = data[start:end].decode("utf-16-le")
    except UnicodeDecodeError:
        return ""
    if not re.search(r"[一-鿿]{4}",text) or "\x00" in text:
        return ""
    return text.replace("\x01"," [图表待核] ")


def documents(app):
    pdf, = app.glob("*.pdf")
    pages = subprocess.run(["pdftotext","-layout","-enc","UTF-8",str(pdf),"-"],
                           capture_output=True, check=True).stdout.decode().split("\f")
    for i,page in enumerate(pages,1):
        if page.strip() and not 479 <= i <= 491:
            yield pdf.name, str(i), page
    for file in sorted(app.rglob("*")):
        if not file.is_file() or "pmbp" in file.parts or "爆破" in str(file):
            continue
        ext = file.suffix.lower()
        rel = file.relative_to(app).as_posix()
        if ext == ".chm":
            for name,text in chm(file):
                if "爆破" not in name:
                    yield rel,name,text
        elif ext == ".rtf":
            yield rel,"正文",rich_text(file.read_bytes())
        elif ext == ".doc":
            doc = subprocess.run(["antiword","-m","UTF-8.txt",str(file)],capture_output=True,timeout=30)
            if doc.returncode==0 and doc.stdout.strip():
                yield rel,"正文",doc.stdout.decode("utf8","replace")
            else:
                stream = subprocess.run(["7z","e","-so",str(file),"WordDocument"],capture_output=True,timeout=30)
                yield rel,"原始文字片段，分段与图表待核",doc_fragment(stream.stdout) if not stream.returncode else ""
        elif file.name == "升级说明.txt":
            yield rel,"版本",file.read_text("gb18030")
        elif ext == ".rvf":
            cells = []
            for offset,cont,value in rvf(file.read_bytes()):
                if cont and cells:
                    cells[-1][1] += value
                else:
                    cells.append([offset,value])
            yield rel,"字节偏移","\n".join(f"{offset}\t{value}" for offset,value in cells)


def extract_documents(app,out):
    counts = Counter()
    index,bindings,passages = [],[],[]
    with (out/"hints.jsonl").open("x",encoding="utf8") as hints, (out/"text.jsonl").open("x",encoding="utf8") as raw:
        for file,loc,body in documents(app):
            ext = Path(file).suffix.lower()
            n = 0
            for i,line in enumerate(body.splitlines(),1):
                offset = str(i)
                if ext == ".rvf" and "\t" in line:
                    offset,line = line.split("\t",1)
                line = " ".join(line.split())
                if not line or len(line)>8000 or re.search("爆破|炸药|装药|雷管",line):
                    continue
                raw.write(json.dumps([file,loc,offset,line],ensure_ascii=False)+"\n")
                if ext == ".rvf":
                    hints.write(json.dumps([file,offset,line],ensure_ascii=False)+"\n")
                    for field in re.findall(r'PATH="([^"]+)"',line):
                        bindings.append((file,offset,field))
                    if "<DATA " in line:
                        continue
                if re.search(r"[=＝≤≥×÷∑√±]|[α-ωA-Za-z]\s*[+*/]\s*[α-ω\d]|[<>]\s*\d",line):
                    tag = "表达式候选"
                elif re.search(r"取值|宜取|不应|不得|限值|系数|至少|[0-9]\s*(?:mm|m|kN|kPa|MPa|％|%)",line,re.I):
                    tag = "取值候选"
                elif re.search(r"算法|计算方法|条分法|滑动法|验算|公式|按.+计算|计算简图|简支|连续梁",line):
                    tag = "方法候选"
                else:
                    continue
                passages.append((file,loc,offset,tag,line,"待核"))
                counts[tag]+=1
                n+=1
            index.append((file,loc,len(body),n,"已读文本层" if body.strip() else "无可读文本，待核"))
            counts[ext]+=1
    export(out,"documents.csv",["来源","页或主题","文本长度","线索","状态"],index)
    export(out,"passages.csv",["来源","页或主题","行或偏移","类型","原文候选","状态"],passages)
    export(out,"bindings.csv",["模板","字节偏移","参数路径"],bindings)
    counts["参数路径"] = len(bindings)
    counts["空文本"] = sum(not row[2] for row in index)
    return counts


def databases(app,out):
    from tenderblueprint.engineering.materials import list_sections

    steel = defaultdict(list)
    for item in list_sections():
        steel[tuple(item[k] for k in ("h_mm","b_mm","tw_mm","tf_mm"))].append(item)
    compared, index = [], []
    with (out/"tables.jsonl").open("x",encoding="utf8") as dst:
        for f in sorted(app.rglob("*.db")):
            rel = f.relative_to(app).as_posix()
            db = sqlite3.connect(f.resolve().as_uri()+"?mode=ro&immutable=1",uri=True)
            try:
                db.execute("PRAGMA trusted_schema=OFF")
                for name, in db.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"):
                    if not re.fullmatch(r"\w+",name) or name.startswith("sqlite_"):
                        continue
                    if f.parent.name == "pmbp" or f.name=="HazardIdentify.db":
                        index.append((rel,name,0,"仅登记"))
                        continue
                    cursor = db.execute(f'SELECT * FROM "{name}"')
                    cols = [c[0] for c in cursor.description]
                    n = 0
                    for n,row in enumerate(cursor,1):
                        data = {k:v for k,v in zip(cols,row) if not isinstance(v,bytes)
                                and not re.search("password|token|secret|license",k,re.I)}
                        dst.write(json.dumps([rel,name,n,data],ensure_ascii=False)+"\n")
                        if f.name!="GlobalDBC.db" or name not in ("HSteel","OtherSteelParaOfHoriGirder","SlotSteelParaOfHoriGirder"):
                            continue
                        h = name=="HSteel"
                        dims = ("tf_H","tf_B","tf_t1","tf_t2") if h else ("h","b","d","t")
                        for local in steel[tuple(data[k] for k in dims)]:
                            expected = {"HSteel":"H-section","OtherSteelParaOfHoriGirder":"I-beam",
                                        "SlotSteelParaOfHoriGirder":"channel"}[name]
                            if local["family"]!=expected:
                                continue
                            for attr,field in [("A","A_cm2"),("G","weight_kg_m"),("Ix","Ix_cm4"),
                                               ("Iy","Iy_cm4"),("Wx","Wx_cm3"),("Wy","Wy_cm3")]:
                                key = ("tf_" if h else "")+attr
                                if local.get(field) is None or data[key] is None:
                                    continue
                                delta = local[field]-data[key]
                                compared.append((name,n,data["tf_type" if h else "typecaption"],local["spec"],
                                                 field,data[key],local[field],round(delta,10),
                                                 "数值相同，版本待核" if abs(delta)<1e-9 else "差异待核"))
                    index.append((rel,name,n,"原始顺序，字段单位待核"))
            finally:
                db.close()
    export(out,"databases.csv",["库","表","导出行","范围"],index)
    export(out,"steel.csv",["表","序号","随包规格","本地规格","本地字段","随包值","本地值","差值","结论"],compared)
    return {"表数":len(index),"数据行":sum(r[2] for r in index),"截面字段":len(compared),
            "截面差异":sum(row[-1]=="差异待核" for row in compared)}


def local_cases():
    from tenderblueprint.engineering.calc.site_bundle import solve, RECORDS, record

    expressions = {}
    for path in CALC.glob("*.py"):
        if path.name in ("base.py","site_bundle.py","site_variants.py"):
            continue
        source = path.read_text("utf8")
        lines = defaultdict(list)
        for node in ast.walk(ast.parse(source)):
            if isinstance(node,(ast.Assign,ast.AugAssign,ast.Return)) and any(
                    isinstance(op,(ast.BinOp,ast.AugAssign))
                    and not any(isinstance(v,(ast.JoinedStr,ast.List,ast.Tuple)) or
                                (isinstance(v,ast.Constant) and isinstance(v.value,str))
                                for v in ast.iter_child_nodes(op))
                    for op in ast.walk(node)):
                lines[node.lineno].append(ast.unparse(node))
        expressions[str(path.resolve())] = lines
    for name in ("synthetic","extended"):
        for group in json.loads((ROOT/"examples/safety-parity"/(name+".json")).read_bytes()):
            for cid in group["ids"]:
                params = group["input"]
                if cid in RECORDS:
                    record(cid,params)
                    yield cid,params,None,[]
                    continue
                hits = set()

                def trace(frame,event,arg):
                    file = frame.f_code.co_filename
                    if file not in expressions:
                        return None
                    if event == "line" and frame.f_lineno in expressions[file]:
                        hits.add((file,frame.f_lineno,frame.f_code.co_name))
                    return trace

                prior = sys.gettrace()
                try:
                    sys.settrace(trace)
                    model,_ = solve(cid,params)
                finally:
                    sys.settrace(prior)
                rows = [(cid,Path(f).name,n,fn,expr) for f,n,fn in sorted(hits)
                        for expr in expressions[f][n]]
                yield cid,params,model,rows


def review(out,targets,cases):
    pages = defaultdict(list)
    with (out/"passages.csv").open(encoding="utf-8-sig") as source:
        for file,page,line,kind,value,_ in list(csv.reader(source))[1:]:
            if file.lower().endswith(".pdf") and page.isdigit():
                pages[int(page)].append(f"p{page}行{line} {kind} {value}")
    starts = sorted({int(t["manual_page"]) for t in targets if t["manual_page"].isdigit()})
    rows = []
    for t in targets:
        cid,start = t["catalog_id"],t["manual_page"]
        _,study,code = cases[cid]
        notes = []
        if study and start.isdigit():
            first = int(start)
            stop = next((n for n in starts if n>first),first+1)
            notes = [s for i in range(first,min(first+5,stop)) for s in pages[i]]
        local = " / ".join(map(str,study.steps)) if study else "仅登记"
        refs = ", ".join(dict.fromkeys(f"{f}:{n}" for _,f,n,_,_ in code))
        rows.append((cid,t["task"],start,"\n".join(notes) or "无可定位文本",refs,local,
                     *RULES.get(cid,("","","缺逐式证据" if study else "仅登记")),"待核"))
    export(out,"review.csv",["编号","功能","起始页","相邻页线索（可能跨节或共页）","本地代码","合成过程",
                             "复核来源","已核分项","缺口","同版核验"],rows)
    return sum(row[3]!="无可定位文本" for row in rows)


def compare(app,out):
    with Path(__file__).with_name("targets.csv").open(encoding="utf8") as src:
        targets = list(csv.DictReader(src))
    ids = defaultdict(list)
    for t in targets:
        ids[t["module"],t["section_candidate"]].append(t["catalog_id"])
    cases = {cid:(data,study,rows) for cid,data,study,rows in local_cases()}
    if len(targets)!=287 or len(cases)!=287 or set(cases)!={r["catalog_id"] for r in targets}:
        raise ValueError("目录与试算入口不一致")
    totals, mapped = Counter(), Counter()
    fields, diffs = [], []
    for f in sorted((app/"DefaultSet").glob("*.ini")):
        for raw,k,v,line in parse(f):
            section = re.sub(r"\s+info(?:r)?mation$", "",raw,flags=re.I)
            links = ids[f.stem,section]
            typ = field_type(v)
            omitted = (f.stem=="pmbp" and (not links or any(c.startswith("PM11-00") and int(c[-3:])<=5 for c in links)))
            private = bool(re.search(r"password|license|secret|token|username|clientid|phone|email|keycode",k,re.I))
            if omitted or private:
                v,typ = "","仅登记"
            fields.append((" ".join(links),f.stem,raw,line,k,v,typ,"待核"))
            for cid in links:
                totals[cid]+=1
                if k not in BIND.get(section,{}) or typ in ("仅登记","quarantine","empty"):
                    continue
                key,factor = BIND[section][k]
                params,study,_ = cases[cid]
                if study is None:
                    continue
                local = params.get(key,study.result.results.get(key))
                if key=="extra_posts_m":
                    local = len(params.get(key,[])) if params.get("continuous") else None
                value = float(v)*factor if typ=="number" else v
                status = "未传入或分支未启用"
                if local is not None:
                    if isinstance(value,float) and isinstance(local,(int,float)):
                        status = "同值" if math.isclose(value,local,rel_tol=1e-10,abs_tol=1e-10) else "不同值"
                    else:
                        status = "方法名称待核"
                mapped[cid]+=1
                diffs.append((cid,f.stem,raw,line,k,v,factor,value,key,local,status,"预设对合成输入，待核"))
    export(out,"defaults.csv",["候选号","配置","节","行号","字段","原值","类型","状态"],fields)
    export(out,"parameter-diff.csv",["目录","配置","节","行","键","原值","倍率","换算","本地字段","合成值","比较","范围"],diffs)
    export(out,"code.csv",["目录","计算模块","行","函数","执行行上的候选算式"],
           (row for _,_,rows in cases.values() for row in rows))
    export(out,"checks.csv",["目录","名称","计算","限值","单位","通过"],
           ((cid,c.name,c.actual,c.limit,c.unit,c.passed) for cid,(_,s,_) in cases.items() if s for c in s.result.checks))
    matrix = []
    with (out/"local.jsonl").open("x",encoding="utf8") as dst:
        for t in targets:
            cid = t["catalog_id"]
            data,study,rows = cases[cid]
            if study:
                dst.write(json.dumps(dict(id=cid,params=data,steps=study.steps,assumptions=study.result.assumptions,
                                          results=study.result.results),ensure_ascii=False,allow_nan=False)+"\n")
            evidence,confirmed,gap = RULES.get(cid,("","", "公式、参数启用条件与输出待核" if study else "仅登记"))
            matrix.append((cid,t["task"],t["module"],t["section_candidate"],t["manual_page"],
                           totals[cid],mapped[cid],study.result.calc_id if study else "本地登记",
                           study.result.title if study else "",len(rows),len(study.result.checks) if study else 0,
                           evidence,confirmed,gap,"待核"))
    export(out,"comparison.csv",["编号","功能","模块","候选节","候选页","配置行","已比较键数","本地计算器",
           "模型标题","算式候选","检查项","复核来源","手册可确认范围","缺口","同版一致性"],matrix)
    return {"目录":len(matrix),"有配置":len(totals),"默认字段":len(fields),"对照键":len(diffs),
            "本地算式候选":sum(r[9] for r in matrix),"本地检查":sum(r[10] for r in matrix),
            "含邻页线索":review(out,targets,cases),"分项规则":len(RULES),"同版待核":len(matrix)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--app",type=Path,required=True)
    parser.add_argument("--out",type=Path,required=True)
    args = parser.parse_args()
    app,out = args.app.resolve(),args.out.resolve()
    if out.is_relative_to(app.parent) or not out.is_relative_to((ROOT/"out").resolve()):
        parser.error("仅允许项目 out 下的新目录，禁止写入资料目录")
    out.mkdir(parents=True,exist_ok=False)
    summary = {**extract_documents(app,out),**compare(app,out),**databases(app,out)}
    summary["手册SHA256"] = hashlib.sha256(next(app.glob("*.pdf")).read_bytes()).hexdigest()
    text = json.dumps(summary,indent=2,ensure_ascii=False)
    (out/"summary.json").write_text(text,encoding="utf8")
    print(text)


if __name__=="__main__":
    main()
