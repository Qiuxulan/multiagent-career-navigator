"""Turn accounting for archived group and solo runs. No model calls, prompts or excerpts."""
if __package__:
    from ._bootstrap import ROOT
else:
    from _bootstrap import ROOT
import argparse
import csv
import json
from pathlib import Path


def read(file):
    return json.loads(Path(file).read_text(encoding="utf8"))


def tokens(m):
    return m["input"]+m["output"]


def rows(name, r):
    for t in r.get("turns",[]):
        m=t["metrics"]
        actor,dispatch=m["actor"],m["dispatch"]
        start,end=m.get("start",0),m.get("end",0)
        s=t.get("selection") or {}
        d=t.get("dispatch") or {}
        delta=t.get("evidence_delta",{})
        tr=t.get("turn",0)
        yield [name,r["status"],tr,t.get("discussion_turn",tr),t["role"],d.get("intent","single"),s.get("method",""),
            s.get("trigger",""),s.get("origin","")," / ".join(s.get("available",[])),d.get("id",""),t.get("next_role",""),
            actor["input"],actor["output"],tokens(dispatch),tokens(actor)+tokens(dispatch),
            actor["seconds"],dispatch["seconds"],round(actor["seconds"]+dispatch["seconds"],3),
            actor["searches"]+dispatch["searches"],actor["truncated"]+dispatch["truncated"],end-start,
            " / ".join(delta.get("raised",[]))," / ".join(delta.get("closed",[])),
            " / ".join(s.get("basis_refs",[])),t.get("artifact",{}).get("id","")]


def export(files,output):
    def safe(value):
        return "'"+value if isinstance(value,str) and value.lstrip().startswith(("=","+","-","@")) else value
    with Path(output).open("w",encoding="utf-8-sig",newline="") as f:
        w=csv.writer(f)
        w.writerow("组别,状态,后台步骤,群聊轮次,顾问,任务,选择方式,触发,来源,可选任务,选中任务,下一顾问,执行输入Token,执行输出Token,调度Token,合计Token,执行秒,调度秒,步骤合计秒,搜索次数,截断数,调用记录,新问题,关闭问题,依据,产物".split(","))
        for name,file in files:
            for row in rows(name,read(file)):
                w.writerow([safe(v) for v in row])


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("output",type=Path)
    p.add_argument("runs",nargs="+",type=Path)
    args=p.parse_args()
    if any(args.output.resolve()==r.resolve() for r in args.runs):p.error("请另选输出文件")
    export([(r.stem,r) for r in args.runs],args.output)
