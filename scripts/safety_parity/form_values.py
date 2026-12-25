import argparse
import re
import struct
from collections import Counter
from pathlib import Path

from deep_resources import MODULES, ROOT
from inventory import export

TARGET = re.compile(r"Wind|Load|Scaffold|Slope|Earth|Stake|Para|Force|Beam|Section|Soil|Steel|Girder|Material|Wall|Coefficient|Timber|Wood|Ground|LandAttribute|Buckle|Intensity",re.I)
PROPS = re.compile(r"(?:^|\.)(?:Text|Caption|Hint|Title|Value|EditValue|MinValue|MaxValue|Min|Max|Items.Strings|ItemIndex|Checked|DisplayFormat|Decimals|DecimalPlaces|Increment|FieldName|DefaultValue|Precision|FixedRows|ColCount|RowCount|DataField|ReadOnly)$",re.I)


class Form:
    def __init__(self,data,start):
        self.data=data
        self.pos=start
        self.values=[]

    def take(self,n):
        if n<0 or self.pos+n>len(self.data):
            raise ValueError("长度越界")
        start=self.pos
        self.pos+=n
        return self.data[start:self.pos]

    def byte(self):
        return self.take(1)[0]

    def short(self):
        return self.take(self.byte()).decode("gb18030","replace")

    def value(self,level=0):
        if level>40:
            raise ValueError("嵌套过深")
        tag=self.byte()
        if tag in (0,8,9,13):
            return {0:None,8:False,9:True,13:None}[tag]
        if tag in (2,3,4,16,19,21):
            return int.from_bytes(self.take({2:1,3:2,4:4,16:8,19:8,21:8}[tag]),"little",signed=True)
        if tag in (6,7):
            return self.short()
        if tag in (10,12,18,20):
            n=int.from_bytes(self.take(4),"little")
            data=self.take(2*n if tag==18 else n)
            if tag==10:
                return None
            return data.decode({12:"gb18030",18:"utf-16-le",20:"utf8"}[tag],"replace")
        if tag in (15,17):
            return struct.unpack("<f" if tag==15 else "<d",self.take(4 if tag==15 else 8))[0]
        if tag==5:
            raw=self.take(10)
            exponent=int.from_bytes(raw[8:],"little")
            mantissa=int.from_bytes(raw[:8],"little")
            if not mantissa:
                return 0.
            return (-1 if exponent&0x8000 else 1)*mantissa*2.**((exponent&0x7fff)-16383-63)
        if tag in (11,14,1):
            items=[]
            while self.data[self.pos]:
                if tag==11:
                    items.append(self.short())
                elif tag==14:
                    if self.data[self.pos]!=1:
                        self.value(level+1)
                    if self.byte()!=1:
                        raise ValueError("集合项格式未知")
                    self.properties("collection",str(self.pos),level+1)
                else:
                    items.append(self.value(level+1))
            self.byte()
            return items
        raise ValueError(f"未识别类型 {tag}")

    def properties(self,kind,path,level):
        while True:
            offset=self.pos
            prop=self.short()
            if not prop:
                return
            value=self.value(level)
            if not PROPS.search(prop) or value is None:
                continue
            if re.search("password|login|token|secret|license|cookie|keycode",path,re.I):
                continue
            for index,item in enumerate(value if isinstance(value,list) else [value]):
                text=str(item).strip()
                if text and len(text)<=500 and not re.search(r"密码|注册|授权|https?://|[A-Za-z]:\\|@|口令",text):
                    self.values.append((offset,kind,path,prop,index,text,"设计期属性，运行取值待核"))

    def component(self,parent="",level=0):
        if level>50:
            raise ValueError("层级过深")
        if self.data[self.pos]&0xf0==0xf0:
            if self.byte()&2:
                self.value()
        kind=self.short()
        path=(parent+"/"+self.short()).strip("/")
        self.properties(kind,path,0)
        while self.data[self.pos]:
            self.component(path,level+1)
        self.byte()


def extract(app,out):
    app,out=app.resolve(),out.resolve()
    if out.is_relative_to(app.parent) or not out.is_relative_to((ROOT/"out").resolve()):
        raise ValueError("须使用独立输出目录")
    out.mkdir(parents=True,exist_ok=False)
    index,rows=[],[]
    for mod in MODULES:
        data=(app/mod/(mod+".dll")).read_bytes()
        for hit in re.finditer(b"TPF0",data):
            form=Form(data,hit.end())
            name=form.short()
            if not re.fullmatch(r"T\w{2,100}",name) or not TARGET.search(name):
                continue
            form.pos=hit.end()
            try:
                form.component()
            except (IndexError,ValueError,OverflowError) as error:
                index.append((mod,hit.start(),name,0,"待核 "+str(error)))
            else:
                index.append((mod,hit.start(),name,len(form.values),"结构可读"))
                rows.extend((mod,name,*v) for v in form.values)
    export(out,"forms.csv",["模块","起点","窗体","属性数","解析"],index)
    export(out,"values.csv",["模块","窗体","属性偏移","类型","控件","属性","项","值","状态"],rows)
    print(Counter(row[-1] for row in index),len(rows))


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--app",type=Path,required=True)
    parser.add_argument("--out",type=Path,required=True)
    args=parser.parse_args()
    extract(args.app,args.out)
