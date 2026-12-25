"""只读提取三个模块的可见字符串和图片，保留原始偏移以供复核。"""
import argparse
import hashlib
import io
import json
import re
from pathlib import Path

from PIL import Image
from inventory import export
from static_compare import ROOT, rvf

MODULES = ("pmsc", "pmmb", "pmqjk")
HEADER = re.compile(rb"\xb0\x04\x02\x00\xff{4}(.{4})",re.S)
PNG = b"\x89PNG\r\n\x1a\n"


def literals(data):
    for m in HEADER.finditer(data):
        n = int.from_bytes(m[1],"little")
        end = m.end()+2*n
        if not 1<=n<=16384 or data[end:end+2]!=b"\0\0":
            continue
        try:
            s = data[m.end():end].decode("utf-16-le")
        except UnicodeError:
            continue
        if not all(c.isprintable() or c.isspace() for c in s):
            continue
        if re.search(r"密码|口令|授权码|注册号|https?://|token|secret|password|[A-Za-z]:\\",s,re.I):
            continue
        if re.search(r"[=＝≤≥×÷∑√±]|[A-Za-zα-ω]\s*[/+*]\s*[\dα-ωA-Za-z]",s):
            kind = "算式片段"
        elif re.search(r"系数|取值|采用|宜取|不应|不得|限值|kPa|MPa|mm|kN",s,re.I):
            kind = "参数片段"
        elif re.search("条分|滑面|滑动|毕肖普|瑞典|验算|稳定性|计算方法|规范|荷载组合",s):
            kind = "方法片段"
        else:
            continue
        yield m.start(),kind,s


def images(data):
    for match in re.finditer(rb"\x89PNG\r\n\x1a\n|\xff\xd8\xff",data):
        start=match.start()
        png=match[0]==PNG
        tail=b"IEND\xaeB\x60\x82" if png else b"\xff\xd9"
        end=data.find(tail,start+3,start+16000000)
        if end<0:
            continue
        blob=data[start:end+len(tail)]
        try:
            with Image.open(io.BytesIO(blob)) as im:
                w,h=im.size
                if w*h>24000000 or im.format not in ("PNG","JPEG"):
                    continue
                im.verify()
        except (ValueError,OSError,SyntaxError,Image.DecompressionBombError):
            continue
        yield start,w,h,blob,"png" if png else "jpg"


def extract(app,out):
    app,out=app.resolve(),out.resolve()
    if out.is_relative_to(app.parent) or not out.is_relative_to((ROOT/"out").resolve()):
        raise ValueError("仅允许写入项目独立输出目录")
    out.mkdir(parents=True,exist_ok=False)
    pics=out/"images"
    pics.mkdir()
    evidence,strings,figures,cells=[],[],[],[]
    for mod in MODULES:
        folder=app/mod
        if not (folder/(mod+".dll")).is_file():
            raise ValueError("核心模块缺失")
        for file in sorted(folder.rglob("*")):
            ext=file.suffix.lower()
            if not file.is_file() or ext not in (".dll",".rvf",".png",".jpg",".jpeg",".bmp"):
                continue
            name=file.relative_to(app).as_posix()
            data=file.read_bytes()
            sha=hashlib.sha256(data).hexdigest()
            n=len(strings)
            if ext==".dll":
                strings.extend((mod,name,i,k,s,"待核") for i,k,s in literals(data))
            if ext==".rvf":
                for cell in re.finditer(rb"C\.Data\x0a(.{4})",data,re.S):
                    size=int.from_bytes(cell[1],"little")
                    payload=data[cell.end():cell.end()+size]
                    if size<4 or len(payload)!=size or int.from_bytes(payload[:4],"little")!=size-4:
                        continue
                    text="".join(v for _,_,v in rvf(payload[4:]))
                    cells.append((mod,name,cell.start(),text,"行列与合并关系待核"))
            before=len(figures)
            if ext==".bmp":
                with Image.open(file) as im:
                    figures.append((mod,name,0,*im.size,sha,"原文件","待核"))
            else:
                for i,w,h,blob,suffix in images(data):
                    digest=hashlib.sha256(blob).hexdigest()
                    target=pics/(digest+"."+suffix)
                    if not target.exists():
                        target.write_bytes(blob)
                    figures.append((mod,name,i,w,h,digest,target.relative_to(out).as_posix(),"待核"))
            evidence.append((name,sha,len(strings)-n,len(figures)-before))
    export(out,"sources.csv",["文件","SHA256","片段数","图片数"],evidence)
    export(out,"literals.csv",["模块","文件","头偏移","类型","原始文字","状态"],strings)
    export(out,"pictures.csv",["模块","文件","偏移","宽","高","SHA256","本地图片","状态"],figures)
    export(out,"cells.csv",["模块","文件","偏移","单元格","状态"],cells)
    summary={m:dict(strings=sum(r[0]==m for r in strings),images=sum(r[0]==m for r in figures),
                    cells=sum(r[0]==m for r in cells)) for m in MODULES}
    summary["unique_images"]=len({r[5] for r in figures})
    (out/"summary.json").write_text(json.dumps(summary,indent=2),encoding="utf8")
    return summary


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--app",type=Path,required=True)
    parser.add_argument("--out",type=Path,required=True)
    args=parser.parse_args()
    print(extract(args.app,args.out))
