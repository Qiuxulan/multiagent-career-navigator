"""Bound follow-ups by outstanding evidence dimensions, independently of who proposed them."""
import re
from .revisions import I,J,L,P,topics,matches,protected
from .capabilities import live
from .publication import FINAL


def wanted(c):
    names = topics(c.goal.split("最新目标：")[-1])
    if len(names)<2:
        ds=c.context.get("directions",[])
        if isinstance(ds,list):
            names=list(dict.fromkeys(names+topics(" ".join(str(d) for d in ds))))
            if len(names)<2:
                for d in ds:
                    if isinstance(d,str) and 2<=len(d)<=20 and not topics(d) and d in c.goal:names.append(d)
    omit={e["topic"] for e in getattr(c,"active_scopes",[]) if e["kind"]=="remove_direction"}
    return [n for n in dict.fromkeys(names) if n not in omit][:4]


def coverage(c):
    out={}
    for name in wanted(c):
        out[name]={I:[],J:[]}
        for k,n in c.graph.nodes.items():
            role=n.get("role")
            if role not in (J,I) or not n.get("source") or not live(c.graph,k):continue
            src=c.graph.pages.get(n["source"],{})
            if role==I and re.search(r"recruit|jobs?[./]|career|talent\.|/position|campus|zhaopin|liepin\.com|shixiseng\.com|zhipin\.com|51job\.com|lagou\.com",str(src.get("url","")),re.I):continue
            if role==I and (n.get("product")=="I01" or re.search("招聘|实习生|岗位要求|任职资格|应聘要求|猎头顾问|诚聘",str(src.get("title","")))):continue
            if role==I and re.search("招聘|岗位职责|招聘要求|任职资格|实习岗|该岗|加分项",n["statement"]):continue
            if role==I and name=="推荐系统" and re.search("手动选品|手工选品|并非算法自动推荐|并非个性化推荐|人工选择商品",n["statement"]):continue
            if matches(name, str(src.get("title",""))+" "+n.get("quote","")+" "+n["statement"]):
                out[name][role].append(k)
    return out


def allow_probe(c,action,proposal):
    """A new material or a distinct area can justify another targeted read."""
    from .agenda import INDUSTRY,JOBS
    role=I if action in INDUSTRY else J if action in JOBS else P
    if role==P and action not in ("verify_skill","revise_profile"):return []
    q=str(proposal.get("question",""))
    if role==P:
        if c.scoped or any(e["kind"]=="exclude" and protected(e["topic"],q) for e in getattr(c,"active_scopes",[])):return []
        if any(a["role"]==L and a.get("learning") for a in c.artifacts):return []
        if sum(t.get("intent") in ("verify_skill","revise_profile") for t in c.tasks.values())>=2:return []
        subjects=topics(q)
        previous=[t["question"] for t in c.tasks.values() if t["intent"] in ("verify_skill","revise_profile")]
        return [name for name in subjects if not any(matches(name,text) for text in previous)]
    if c.scoped:return []
    return [name for name,v in coverage(c).items() if not v[role] and matches(name,q)
            and not any(name in t.get("probe",[]) and t["role"]==role for t in c.tasks.values())]


def probe(c):
    from .coordinator import Coordinator
    if c.scoped or not c.managed or c.graph.pending():return False
    if any(t["status"] in ("pending","retry_wait","running") for t in c.tasks.values()):return False
    if any(a["intent"] in FINAL for a in c.artifacts):return False
    by=coverage(c)
    for role,intent in ((I,"verify_premise"),(J,"verify_job_evidence")):
        missing=[k for k,v in by.items() if not v[role] and not any(k in t.get("probe",[]) and t["role"]==role for t in c.tasks.values())]
        if not missing:continue
        prior=next((a for a in reversed(c.artifacts) if a["role"]==role and not a.get("issue")),None)
        if not prior:continue
        what="企业产品说明、真实应用或业务披露，不能拿招聘要求代替行业应用" if role==I else "具体岗位原文和硬性门槛"
        name="、".join(missing)
        t=Coordinator.add(c,dict(intent=intent,question="仅补查"+name+"的"+what+"。已有方向不重复搜索。保留覆盖局限。",
                reason=name+"仍缺"+what,basis_refs=[prior["id"]],trigger="blocking_gap"),"方向证据核查")
        if t:
            t["probe"]=missing
            return True
    return False


def bind(c,a):
    """Keep scope conditions distinct from citations. A scope change is visible even when ranking holds."""
    g=c.graph
    event=a.get("event")
    if event:
        for f in a["findings"]:g.nodes[f["id"]]["triggered_by"]=event
    if a["intent"] not in FINAL:return
    for e in getattr(c,"active_scopes",[]):
        if e["kind"] not in ("exclude","preference","remove_direction"):continue
        from .revisions import notice
        first=next(iter(a["findings"]),None)
        if first and (e["kind"]=="remove_direction" or
                     (e["kind"]=="preference" and re.search("偏好|兴趣|喜欢|更想|倾向|意愿",first["statement"])) or
                     (matches(e["topic"],first["statement"]) and re.search("搁置|排除|暂停|不计|不纳入|不再|不用于|不作为|忽略|暂不|不参与|剔除",first["statement"]))):
            g.nodes[first["id"]].setdefault("conditions",[]).append(e["id"])
            first.setdefault("conditions",[]).append(e["id"])
        if e["kind"]=="exclude":
            if (first and e.get("prior_unranked") and getattr(c,"scoped",False)
                    and all(t.get("kind") in ("exclude","question","mute") for t in c.tasks.values() if t.get("event"))
                    and not re.search("暂不排序|暂缓排序|不分主次|并列",first["statement"][:48])):
                node=g.nodes[first["id"]]
                node["proposed_statement"]=first["statement"]
                detail=re.split(r"[：:。]",first["statement"],maxsplit=1)
                basis=detail[1] if len(detail)>1 else ""
                if re.search("主选|首选|改推|更适合|优先推荐",basis):basis=""
                line="暂不排序。按用户要求暂不纳入"+e["topic"]+"项目材料，保留两个方向供试做。仅改变评估范围，没有新增能力实证。"+basis
                first.update(statement=line,assembled="按证据范围限定推荐强度")
                node.update(statement=line,assembled=first["assembled"])
                if e["id"] not in node.get("conditions",[]):
                    node.setdefault("conditions",[]).append(e["id"])
                    first.setdefault("conditions",[]).append(e["id"])
                a["change_plan"]=False
            for row in a["findings"]:
                text=row["statement"]
                if matches(e["topic"],text) and re.search("若|如果|一旦",text) and re.search("改选|切换|改推|改为",text) and re.search("找回|补出|补齐|原项目|原有|该项目|项目代码|项目的实现",text) and not re.search("恢复评估|重新纳入|用户同意|新建|新项目",text):
                    row["statement"]="仅在用户主动恢复评估"+e["topic"]+"项目之后才适用。"+text
                    node=g.nodes[row["id"]]
                    node.update(statement=row["statement"])
                    node.setdefault("conditions",[]).append(e["id"])
                    row.setdefault("conditions",[]).append(e["id"])
        line=notice(e)
        if e["kind"]=="preference":line+=" "+e["text"][:160]
        a.setdefault("changes",[]).append(line)
    if coverage(c) and not any(row[I] for row in coverage(c).values()):
        for f in a["findings"]:
            if not any(g.nodes.get(ref,{}).get("role")==I for ref in f["evidence_refs"]):continue
            if re.search("行业|招聘|岗位职责|社招",f["statement"]):
                caution="尚缺同方向的非招聘业务证据，职业描述只作场景线索。"
                f["statement"]=caution+f["statement"]
                g.nodes[f["id"]]["statement"]=f["statement"]
                a.setdefault("unresolved",[]).append(caution)
    # Reject unsupported reversals and substitutions of tests, course requirements or team code for ability.
    for f in a["findings"]:
        text=f["statement"]
        bad = re.search(r"(?:未能核实|无法核实|未通过|无法确认|无法验证|缺失|不足|无法复现|无法提供|未核实)(?:[，, ]*(?:则|就|将|可|应|建议|直接|优先)*)?(?:改[选推为]|转向|首选|转为|切换到)",text)
        if bad or re.search(r"(?:代码存在|发现代码|课程要求|项目存在|测试定义).{0,10}(?:证明|表明|说明)(?:用户|你|本人)?已?(?:掌握|熟练|独立|精通)",text):
            f.update(quarantined=True,state="tentative")
            g.nodes[f["id"]].update(held=True,disposition="证据未支持该强度的结论")
            a.setdefault("unresolved",[]).append("缺证只能降低确定性，改选需另一方向正面实证。")


def decision_gaps(c,a,valid):
    if not getattr(c.graph,"quality",False) or not valid:return []
    g=c.graph
    errors=[]
    def facts(f,role):
        return [g.nodes[r] for r in f["evidence_refs"] if live(g,r) and g.nodes[r].get("role")==role and
                (role==P or g.nodes[r].get("source"))]
    pairs=[f for f in valid if facts(f,J) and facts(f,P)]
    if any(row[I] for row in coverage(c).values()):
        applications={i for row in coverage(c).values() for i in row[I]}
        if not any(applications.intersection(f["evidence_refs"]) for f in valid):
            errors.append("行业判断需直接引用已有的非招聘类业务原文")
    if not pairs:errors.append("在方向比较中同时引用岗位原文与个人事实")
    by=coverage(c)
    for name,row in by.items():
        if row[J] and not any(set(row[J]).intersection(f["evidence_refs"]) and matches(name,f["statement"]) for f in valid):
            errors.append(name+"的岗位判断与直接岗位引用")
    if not any(re.search("若|当|如能|如果|取得|一旦|满足|只有|触发条件",f["statement"])
               and re.search("改选|转向|改推|改为|反转|升为|调整为|重新比较|重新评估|切换",f["statement"]) for f in valid):
        errors.append("改选需可检验的正向实证")
    for e in getattr(c,"active_scopes",[]):
        if e["kind"]=="exclude" and not any(re.search("搁置|排除|暂停|不计|不纳入|不再|不用于|不作为|忽略|暂不|不参与|剔除",f["statement"]) and matches(e["topic"],f["statement"]) for f in valid):
            errors.append("明确"+e["topic"]+"的项目材料暂不纳入及对选择的影响")
        if e["kind"]=="preference" and not any(re.search("偏好|兴趣|喜欢|更想|倾向|意愿",f["statement"]) for f in valid):
            errors.append("交代偏好与能力实证如何影响选择")
    return errors

def comparison_cards(c,a):
    """Assemble missing comparisons from same-topic live facts, never infer a candidate's proficiency."""
    if a["intent"] not in FINAL:return
    g=c.graph
    rows=coverage(c)
    valid=[f for f in a["findings"] if live(g,f["id"]) and not f.get("quarantined") and all(
        g.nodes.get(r,{}).get("kind") in ("constraint","boundary") or live(g,r) for r in f["evidence_refs"])]
    def append(label,text,refs):
        from .proof import key
        fid=a["id"]+"F"+str(len(a["findings"])+1)
        if fid in g.nodes:return
        f=dict(id=fid,statement=text,state="assumed",evidence_refs=refs,assembled=label)
        a["findings"].append(f)
        c.refs.add(fid);c.ref_owner[fid]=J
        g.nodes[fid]=dict(id=fid,kind="judgment",role=J,refs=refs,statement=text,
                         state="assumed",relation="同方向原文对照",turn=g.turn,assembled=label)
        g.nodes[a["id"]]["refs"].append(fid)

    for name,row in rows.items():
        adoption=next((e for e in getattr(c,"active_scopes",[]) if e["kind"]=="exclude" and e["topic"]==name),None)
        if row[I] and not any(set(row[I]).intersection(f["evidence_refs"]) for f in valid):
            src=next((k for k in row[I] if g.nodes[k].get("product")=="I03"),row[I][0])
            append("行业场景",name+"的应用样本　"+g.nodes[src]["statement"]+" 仅限该案例，不能外推招聘规模或个人适配。",[src])
        ps=[]
        for k,n in g.nodes.items():
            if n.get("role")!=P or not live(g,k) or not matches(name,n["statement"]):continue
            if not n.get("source") and not any(g.nodes.get(r,{}).get("kind")=="claim" for r in n["refs"]):continue
            ps.append(k)
        if not row[J] or not ps:continue
        if any(set(row[J]).intersection(f["evidence_refs"]) and set(ps).intersection(f["evidence_refs"]) and matches(name,f["statement"]) for f in valid):continue
        p=next((k for k in reversed(ps) if re.search("代码|实现|实验要求|课程|验收|自述",g.nodes[k]["statement"])),ps[-1])
        j=next((k for k in row[J] if g.nodes[k].get("product") in ("J03","J05")),row[J][0])
        text=f"{name}方向对照　岗位材料载明「{g.nodes[j]['statement']}」。个人材料记录「{g.nodes[p]['statement']}」。"
        text+="两者仅为相关线索，任务要求、材料描述或自述均不足以证明个人独立交付，需用同类任务实测。"
        append("岗位与个人材料",text,[j,p])
        if adoption:g.nodes[a["findings"][-1]["id"]]["conditions"]=[adoption["id"]]
