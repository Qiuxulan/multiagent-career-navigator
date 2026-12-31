"""Local audit of four fresh, live sessions. Do not publish raw rooms or personal traces."""
import argparse,csv,json,re
from collections import Counter
from pathlib import Path
from html import escape
from urllib.parse import urlsplit
from jnit.scheduler import metrics
from jnit.proof import Graph
from jnit.agenda import P,J,I,L

LABELS={'A':'规则识别 + 原调度','B':'模型识别 + 原调度','C':'B + 模型选择就绪任务','D':'C + 角色自主补查'}
def e(v):
    return escape(str(v if v is not None else ''))
def tok(m):return m["input"]+m["output"]
def table(head,rows):
    return '<div class="wrap"><table><thead><tr>'+''.join('<th>'+e(x)+'</th>' for x in head)+'</tr></thead><tbody>'+''.join('<tr>'+''.join('<td>'+e(z)+'</td>' for z in row)+'</tr>' for row in rows)+'</tbody></table></div>'
def write_csv(out,name,header,data):
    def safe(x):
        return "'"+x if isinstance(x,str) and x.lstrip().startswith(("=","+","-","@")) else x
    with (out/(name+'.csv')).open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f)
        w.writerow(header)
        w.writerows([safe(x) for x in row] for row in data)
def group(r,raw,steps,proofs,flow):
    arm=r["trial"]["arm"]
    calls=r['calls']
    ats=r['attempts']
    turns=r["turns"]
    events=r['interventions']
    coord=r.get("coordination",{})
    rep=r.get("report",{})
    ed=rep.get("edition",{})
    council=next((t["artifact"]["council"] for t in reversed(turns) if t["artifact"].get("council")),{})
    slots={}
    cost=metrics(calls,r["wall_seconds"])
    model_calls=[x for x in calls if not x.get('tool')]
    assert all(x.get('reasoning_effort')=='medium' for x in model_calls),arm
    quality=coord.get("evidence",{})
    g=Graph.__new__(Graph)
    g.nodes=quality.get("nodes",{})
    taskmap={t["dispatch"]["id"]:t for t in turns}
    for idx,v in enumerate(ats,1):
        for i in range(v["start"],v["end"]):
            assert i not in slots
            slots[i]=(idx,v["turn"],v["ok"])
    pre=[c for i,c in enumerate(calls) if i not in slots]
    overhead=round(r["wall_seconds"]-sum(v['actor']['seconds']+v['dispatch']['seconds'] for v in ats),3)
    ht=['轮','发言 / 执行','任务','下一个执行人','输入','输出','合计','耗时 s','检索','截断']
    rows=[]
    pm=metrics(pre,overhead)
    if pre or overhead>.02:
        rows.append(['—','轮外','开场选择及其他','',pm['input'],pm['output'],tok(pm),overhead,pm['searches'],pm['truncated']])
        steps.append([arm,0,0,'轮外','非业务轮','','','开场选择及其他','',pm['input'],pm['output'],tok(pm),0,tok(pm),0,overhead,overhead,pm['searches'],pm['truncated'],pm['retries'],'','','','','',''])
    for i,c in enumerate(calls):
        idx,num,ok=slots.get(i,(0,0,''))
        u=c.get('usage') or {}
        raw.append([arm,i+1,idx,num,ok,c.get("stage") or c.get("tool"),c.get("reasoning_effort"),c.get("documented_effort"),c.get('response_model'),c.get('http_status'),c.get("seconds"),u.get('prompt_tokens'),u.get('completion_tokens'),u.get("total_tokens"),c.get('reasoning_tokens'),c.get("finish_reason"),c.get("attempt"),c.get('query'),c.get('count'),c.get('error')])
    for idx,v in enumerate(ats,1):
        if not v["ok"]:
            # Earlier builds sometimes logged the *next* task ID on a deferred failure.
            failure=next((z for z in r["recoveries"] if z.get("call_range",[None])[0]==v["start"]
                          and z["role"]==v["role"] and z["after_turn"]==v["turn"]-1),None)
            if failure:
                v=dict(v,intent=failure["intent"],task_id=failure["task_id"])
        t=taskmap.get(v["task_id"],{}) if v['ok'] else {}
        s=t.get('selection',{})
        d=t.get("dispatch",{})
        a=t.get("artifact",{})
        nx=(ats[idx].get("executor") or ats[idx]["role"]) if idx<len(ats) else ("中断" if r["status"]=="error" else "结束")
        actor,dispatch=v['actor'],v['dispatch']
        m=metrics(calls[v["start"]:v["end"]],actor["seconds"]+dispatch["seconds"])
        who=t.get('speaker',v['executor'])
        action=d.get("autonomous") or d.get('op') or v['intent']
        if not t and any(c.get("http_status")==402 for c in calls[v["start"]:v["end"]]):action+=" · 402"
        rows.append([str(v["turn"])+('' if t else '✕'),who,action,nx,m['input'],m['output'],tok(m),m["seconds"],m["searches"],m["truncated"]])
        steps.append([arm,idx,v["turn"],who,a.get("status","失败"),v["intent"],d.get('op'),d.get("autonomous"),nx,m['input'],m['output'],tok(m),tok(actor),tok(dispatch),actor['seconds'],dispatch['seconds'],m['seconds'],m['searches'],m['truncated'],m["retries"],d.get('event'),s.get('method'),s.get('reason'),len(s.get("available",[])),len(s.get("candidates",[])),t.get("input_task")])
    assert sum(z[6] for z in rows)==tok(cost)
    selected=set()
    for a in reversed(coord.get("artifacts",[])):
        if a.get('council'):
            selected.update(a['findings'][0].get('evidence_refs',[]))
            break
    direct=sorted(selected)
    while True:
        n=len(selected)
        for ref in list(selected):
            selected.update(g.nodes.get(ref,{}).get('refs',[]))
        if len(selected)==n:break
    src=ed.get("sources",[])
    evrows=[]
    chat=['<div class="bubble me"><b>用户 · 开场</b><p>'+e(r['goal'])+'</p></div>']
    urls={J:set(),I:set()}
    for t in turns:
        a=t['artifact']
        d=t['dispatch']
        trace=a.get("search_trace",{})
        who=t.get("speaker",t["role"])
        line=t.get("chat_text") or a.get('speaker_text') or t.get("answer","")
        chat.append('<div class="bubble"><b>'+e(str(t["turn"])+" · "+who)+'</b><p>'+e(line)+'</p>')
        chat.append('<small>'+e(t["selection"]["method"]+' · '+t["selection"]["reason"])+'</small>')
        details=[]
        pages={p['id']:p for p in a.get('sources',[]) if p.get("id")}
        for f in a['findings']:
            k=f['id']
            refs=f.get("evidence_refs",[])
            page=next((pages[z] for z in refs if z in pages),{})
            url=page.get('url','')
            if t['role'] in urls and url and f.get("quote") and f.get('state')=='supported':
                urls[t["role"]].add(url)
            leaves=g.trace(k)
            state=g.nodes.get(k,{}).get('state','')
            quote=f.get("quote","") if url else ""
            proofs.append([arm,t['turn'],who,k,f.get('state'),state,k in direct,k in selected,','.join(refs),','.join(leaves),f["statement"],page.get('title'),url,quote])
            details.append([k,f.get('state'),'直接' if k in direct else '间接' if k in selected else '—',f["statement"],urlsplit(url).netloc if url else ''])
        chat.append('<details><summary>依据与检索 · '+str(len(details))+' 条判断</summary>'+table(['编号','当轮状态','合议引用','判断','来源域名'],details))
        if trace.get("queries"):
            chat.append(table(["检索组","检索式","返回","符合初筛"],[[z.get("group"),z.get("query"),z.get("returned"),z.get("eligible")] for z in trace["queries"]]))
        chat.append('</details></div>')
        for change in events:
            if change['turn']==t['turn']:
                chat.append('<div class="bubble me"><b>用户'+e(" @"+change['target'] if change['target'] else '')+'</b><p>'+e(change['text'])+'</p></div>')
    for x in r.get("feedback",[]):
        rt=x.get('routing') or {}
        tasks=[t for t in turns if t['dispatch'].get('event')==x['id']]
        count=sum(t["metrics"]["actor"]["searches"] for t in tasks)
        used=[f["id"] for t in tasks for f in t['artifact']['findings'] if f['id'] in selected]
        evrows.append([x['id'],rt.get("rule_kind"),x["kind"],rt.get("mode"),', '.join(str(t['turn']) for t in tasks),count,','.join(used) or '—'])
        flow.append([arm,x['id'],x.get('text'),rt.get('rule_kind'),x["kind"],rt.get('mode'),x.get('owner'),rt.get('tokens'),rt.get('seconds'),x.get('status'),count,','.join(used),str(x.get('adopted_by',''))])
    decisions=r["experiment_log"]
    plans=[t['artifact']['learning'] for t in turns if t["artifact"].get("learning")]
    plan=ed.get("plan",{}) or {}
    last_budget=plans[-1].get("budget",{}) if plans else {}
    choices=[x for x in decisions if x["stage"]=="trial.choose"]
    queued=[x for x in decisions if x.get('action')=='queued']
    resolved=[t for t in turns if t["dispatch"].get("autonomous")]
    us=[t for t in turns if t["dispatch"].get("event") and t["metrics"]["actor"]["searches"]]
    route=metrics([v for v in calls if v.get("stage")=="intent.route"],0)
    info=[arm,r["status"],len(turns),len(ats),cost["input"],cost["output"],tok(cost),round(r["wall_seconds"],2),cost["searches"],cost["truncated"],cost["retries"],tok(route),sum(x.get('valid',False) for x in choices),sum(x.get('changed',False) for x in choices),len(queued),len(resolved),sum(t["metrics"]["actor"]["searches"] for t in us),len(urls[J]),len(urls[I]),len(direct),sum(bool(g.trace(z)) for z in direct),ed.get("choice") or council.get('chosen',''),last_budget.get('available'),plan.get('valid')," / ".join(ed.get("checks",[])) if ed else "未生成报告正式版"]
    html='<section id="'+arm+'"><h2>'+arm+'　'+LABELS[arm]+'</h2>'
    html+='<p>'+e(f'{len(turns)} 次成功执行 · {len(ats)-len(turns)} 次失败尝试 · {tok(cost):,} tokens · {cost["seconds"]:.1f} 秒 · {cost["searches"]} 次搜索请求')+'</p>'
    if r.get("error"):html+='<p class="warn">'+e(r["error"])+' · '+e(r.get("failed_role",""))+'。本组后续步骤尚未完成。</p>'
    if r.get("recoveries"):
        html+=table(["发生在第几轮后","角色","原因","结果"],[[z.get("after_turn"),z.get("role"),z.get("reason"),z.get("outcome")] for z in r["recoveries"]])
    html+='<h3>内部合议与报告验收</h3>'
    html+='<p>'+e(council.get("chosen") or '未形成合议')+'　'+e(council.get('selection',''))+'</p>'
    html+='<p>正式版方向　'+e(ed.get('choice') or '未发布')+'</p>'
    html+='<p class="warn">'+e(' / '.join(ed.get("checks",[])) or ("通过报告内置检查" if ed else "没有生成可检查的正式版"))+'</p>'
    html+=table(['角色','意见模式','持有方向','理由','依据'],[[o["role"],o.get("mode"),council["options"][o["pick"]] if type(o.get("pick"))==int else "保留",o.get("reason"),','.join(o.get("refs",[]))] for o in council.get('opinions',[])])
    html+='<p>'+e(f'合议第一条结论直接引用 {len(direct)} 项，其中 {sum(bool(g.trace(z)) for z in direct)} 项能追溯到引文、计划或计算。')+'</p>'
    html+=table(['直接引用','状态','来源或计算标识','对应判断'],[[z,g.nodes.get(z,{}).get('state'),', '.join(g.trace(z)),g.nodes.get(z,{}).get('statement')] for z in direct])
    html+='<h3>用户反馈如何流转</h3>'+table(['事件','初判','实际路由','方式','处理轮','搜索','进入合议的判断'],evrows)
    if plans:
        html+=table(['版本','周数','每周小时','可用小时','路线','预留比例'],[[i+1,q.get("budget",{}).get("weeks"),q.get("budget",{}).get("weekly"),q.get("budget",{}).get("available"),' / '.join(str(z.get('name'))+' '+str(z.get('cost',{}).get('hours'))+'h' for z in q.get('routes',[])),str(q.get("budget",{}).get("reserve"))+"%"] for i,q in enumerate(plans)])
    if plan:
        html+='<h3>报告中的排期</h3><p>'+e(plan.get('project'))+'　'+e(plan.get('name'))+'</p>'
        html+=table(['第几周','工作分钟','任务','验收'],[[v["week"],v["work"],v['what'],v["gate"]] for v in plan.get("weeksPlan",[])])
    if plans:
        for route in plans[-1].get("routes",[]):
            html+='<details><summary>'+e(route["name"])+' · 查看最后一次计划及验收</summary><p>'+e(route.get("project"))+'</p>'+table(["任务","交付","验收","未通过时"],[[v.get("name"),v.get("output"),v.get("gate"),v.get("fail")] for v in route.get("tasks",[])])+'</details>'
    if decisions:
        html+='<h3>模型主动选择</h3>'+table(['轮','角色或选择器','结果','理由','补查问题','tokens'],[[v['turn'],v.get('role','调度器'),v.get("action") or ("回退" if not v.get("valid") else "改变顺序" if v.get("changed") else "保持顺序"),v.get("reason"),v.get("question"),tok(metrics(calls[v['start']:v['end']],0))] for v in decisions])
    html+='<h3>每轮成本</h3>'+table(ht,rows)
    html+='<details><summary>查看实际群聊、干预与引文</summary>'+''.join(chat)+'</details>'
    html+='<details><summary>查看报告采用的来源与引文</summary>'
    for q in src:
        url=q.get("link",'')
        title=e(q.get("title"))
        if url.startswith(('http://','https://')):
            title='<a href="'+e(url)+'" target="_blank" rel="noreferrer">'+title+'</a>'
        html+='<p><b>'+e(q['id'])+'</b>　'+e(q['text'])+'　'+title+'<br><small>'+e(q.get("quote"))+'</small></p>'
    return info,html+'</details></section>'

def export(base,out):
    out.mkdir(exist_ok=True,parents=True)
    raw,steps,proofs,flow,infos,html=[],[],[],[],[],[]
    shared=None
    for arm in LABELS:
        f=base/arm/"result.json"
        if not f.exists():continue
        r=json.loads(f.read_text(encoding="utf8"))
        assert r['trial']['arm']==arm
        sig={k:r["trial"][k] for k in ("manifest","goal","events","model","requested","limit","token_limit","site_settings")}
        if shared is not None:assert shared==sig
        shared=sig
        info,body=group(r,raw,steps,proofs,flow)
        print(info)
        infos.append(info)
        html.append(body)
    write_csv(out,"01-总表","组 状态 成功执行 全部尝试 输入 输出 总tokens 总秒数 搜索请求 截断 重试 意图tokens 有效模型选单 改变默认顺序 自主入队 自主执行 用户事件搜索次数 职业引用URL数 行业引用URL数 合议直接引用 可追溯引用 方向 最新计划小时 正式版排期合规 报告缺口".split(),infos)
    write_csv(out,"02-逐轮成本和调度","组 尝试序号 轮次 执行人 状态 任务 操作 自主工具 下一次尝试 输入 输出 总tokens 执行tokens 调度tokens 执行秒 调度秒 总秒 搜索请求 截断 模型重试 用户事件 调度方式 调度依据 就绪数 候选数 输入任务".split(),steps)
    write_csv(out,"03-逐次调用","组 调用序号 尝试序号 轮次 该尝试成功 阶段 请求强度 官方映射 返回模型 HTTP 耗时秒 输入 输出 总tokens 其中推理 结束原因 第几次 检索式 返回条数 错误".split(),raw)
    write_csv(out,"04-证据去向","组 轮次 角色 编号 当轮状态 最终状态 合议直接引用 合议引用含间接 上游编号 溯源终点 判断 来源标题 URL 公开网页引文".split(),proofs)
    write_csv(out,"05-用户干预","组 事件 原话 规则判定 实际路由 模式 负责角色 意图tokens 意图秒 状态 对应轮搜索次数 进入合议的判断 系统标记采用方".split(),flow)
    page="""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>四种调度方案实测</title>
<style>body{font:16px/1.65 "Microsoft YaHei",sans-serif;color:#252533;margin:0 auto;padding:25px;max-width:1120px;background:#fcfafb}h1,h2,h3{line-height:1.4}h2{margin-top:50px;padding-top:22px;border-top:2px solid #c5a7b2}h3{margin:30px 0 8px}a,summary{color:#804457}details{margin:20px 0}summary{cursor:pointer;font-weight:bold}.wrap{overflow:auto;margin-bottom:16px}table{background:white;border-collapse:collapse;min-width:100%;font-size:14px}td,th{border-bottom:1px solid #eee5e9;padding:10px 12px;min-width:3em;max-width:35em;overflow-wrap:anywhere;text-align:left;vertical-align:top}th{background:#f5e9ef;white-space:nowrap}small{color:#616679}.warn{color:#923c23}.bubble{padding:16px 22px;margin:20px 0;background:white;border-radius:15px}.me{background:#f5e9ef;margin-left:8%}p{white-space:pre-wrap}nav{background:#fcfafb;padding:10px 0;position:sticky;top:0;z-index:1}nav a{margin-right:20px}section{scroll-margin-top:55px}</style>
<h1 id="home">数据分析与数据开发实习 · 群聊对照</h1>
<p>同一批 2,000 份本地材料 · 共用开场和三次按角色触发的干预 · 每组一次独立会话，结果受实时检索和模型波动影响。各组完成阶段不同，总量不能直接排名。</p>
<p>DeepSeek Flash 请求值为 medium，按<a href="https://api-docs.deepseek.com/zh-cn/guides/thinking_mode/">官方说明</a>映射为 high。总用量含重试和推理，搜索接口按请求另计。耗时为并发实测的单组墙钟时间。</p>
<nav><a href="#home">总览</a>"""
    page+=''.join('<a href="#'+v[0]+'">'+v[0]+' 组</a>' for v in infos)+'</nav>'
    page+=table(['组','流程状态','执行数','tokens','秒','搜索','截断','内部合议倾向','报告缺口'],[[q[0],q[1],q[2],q[6],q[7],q[8],q[9],q[21],q[24] or "见分组"] for q in infos])
    page+='<p>'+e('　 / 　'.join(k+' '+v for k,v in LABELS.items()))+'</p>'
    page+='<p>轮数含同角色连续办事和四方合议。✕ 表示该轮尝试失败。调度开销归入作出决定的轮，首轮之前的模型选单列在轮外。证据可追溯只表示程序能定位终点，岗位仍在招、作者归属和因果关系均需另行核对。</p>'
    (out/"群聊对照.html").write_text(page+''.join(html)+'</html>',encoding="utf8")
if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("batch",type=Path)
    parser.add_argument("out",type=Path)
    args=parser.parse_args()
    export(args.batch,args.out)
