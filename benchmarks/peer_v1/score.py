"""Report real calls only. Human semantic judgements stay separate from the detection metric."""
from pathlib import Path
import json,csv,statistics,datetime,sys
def read(path):
    return json.loads(path.read_text("utf8"))
def save(file,columns,items):
    with file.open("w",encoding="utf-8-sig",newline="") as fp:
        out=csv.writer(fp)
        out.writerow(columns.split())
        for row in items:
            assert len(row)==len(columns.split())
            out.writerow(["'"+x if isinstance(x,str) and x.lstrip().startswith(("=","@","-","+")) else x for x in row])
def report(base):
    snapshot=read(base/"frozen.json")
    marks=read(base/"adjudication.json") if (base/"adjudication.json").exists() else {}
    runs=[read(f) for f in sorted(base.glob("[ABC]_T*.json"))]
    logs=[read(f) for f in (base/"errors").glob("*.json")]
    failed=[v for v in runs if "error" in v]+logs
    runs=[r for r in runs if "result" in r]
    details=[]
    for r in runs:
        f=r["result"]
        sample=snapshot["cases"][r["id"]]
        pos=sample["gold"]["problem"]
        v=f["verdict"]
        flag=v in ("QUALIFY","NEED_EVIDENCE","CHALLENGE")
        invalid=v in ("INVALID","ABSTAIN")
        cat=("未判" if invalid else "TP" if flag and pos else "FP" if flag else "FN" if pos else "TN")
        changed=f["final"]!=f["initial"] and f["action"] in ("REVISE","WITHHOLD")
        usage=r["metrics"]
        calls=r["calls"]
        token=lambda stage:sum(c.get("usage",{}).get("total_tokens",0) for c in calls if c.get("stage")==stage)
        key=f'{r["mode"]}_{r["id"]}_{r["rep"]}'
        ok=marks.get(key,{}).get("correct")
        readok=marks.get(key,{}).get("useful")
        r.update(cat=cat,flag=flag,attempted=bool(f["opened"]),changed=changed,correct=ok,
                 positive=pos,initial=token("peer.inspect"),tokens=usage["input"]+usage["output"])
        details.append([key,r['mode'],r["id"],r["rep"],sample["item"]["dimension"],sample["item"]["author"],f["reviewer"],
                  f["initial"],sample["gold"]["criterion"],pos,v,cat,f['reason'],f['impact'],
                  ",".join(f["opened"]),f["action"],f["final"],f.get("traceable",""),changed,ok,readok,
                  usage["input"],usage["output"],r["initial"],token("peer.resolve"),r["tokens"],usage["seconds"],
                  len(calls),usage["truncated"],usage["retries"],"、".join(f["affected"])])
    save(base/"details.csv","编号 组 样本 重复 维度 产出者 审查者 原句 判据 是否有问题 初审 分类 理由 影响 打开资料 最终动作 最终判断 引用合法 发生变更 修订正确 补查有效 输入 输出 初审Token 复核Token 合计Token 秒 请求 截断 重试 待更新用途",details)
    summary=[]
    for group in "ABC":
        xs=[r for r in runs if r['mode']==group]
        if not xs:continue
        count=lambda category:sum(r['cat']==category for r in xs)
        tp,fp,fn,tn,invalid=map(count,('TP','FP','FN','TN','未判'))
        ratio=lambda x,y:round(x/y,4) if y else None
        num=lambda k:sum(bool(v[k]) for v in xs)
        checked=[v for v in xs if v["correct"] is not None and v["positive"] and v["changed"]]
        cases=[[v for v in xs if v['id']==i]for i in snapshot["cases"]]
        complete=[a for a in cases if len(a)==3]
        consistent=sum(len({r['cat'] for r in a})==1 and a[0]['cat']!='未判' for a in complete)
        secs=[v["metrics"]["seconds"]for v in xs]
        summary.append([group,len(xs),tp,fp,fn,tn,invalid,ratio(tp,num("positive")),ratio(tp,tp+fp),ratio(fp,len(xs)-num('positive')),
            num('attempted'),num('changed'),len(checked),sum(int(v["correct"]) for v in checked) if checked else None,
            consistent,len(complete),sum(v["initial"]for v in xs),sum(v["tokens"]for v in xs),round(sum(secs),3),
            round(statistics.mean(secs),3),round(statistics.median(secs),3),sum(len(v["calls"])for v in xs),
            sum(v["metrics"]["truncated"]for v in xs),sum(v["metrics"]["retries"]for v in xs)])
    save(base/"summary.csv","方案 样本次 正确发现 误报 漏报 正确放行 未判 召回率 精确率 误报率 实际补查 产生修改 人工已评问题修订 人工确认正确 三次分类一致 完整样本 初审token 总token 累计秒 平均秒 中位秒 请求数 截断 重试",summary)
    print("completed",len(runs),"/234; failures",len(failed),"failed tokens",sum(f["metrics"]["input"]+f["metrics"]["output"] for f in failed))
    for row in summary:print(*row)
    return summary
if __name__=='__main__':report(Path(__file__).resolve().parents[2]/"runs/peer_v1")
