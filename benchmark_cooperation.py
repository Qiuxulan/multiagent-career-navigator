"""Reproducible independent tasks, plus a native group run and a fixed-slot comparator."""
from pathlib import Path
import argparse, json, time, re
from jnit.model import Model
from jnit.scheduler import run
from jnit.dialog import Room
from jnit.personal import PersonalSession
from jnit.proof import P,J,I,L
from jnit.publication import FINAL
ROOT=Path('runs/coop_v3')
CASES={
 P:"参考材料中的格物RAG与推荐系统，梳理我能展示的项目实践，列出我可以在面试里讲的具体内容和需要补的证据。",
 J:"结合企业当前公开招聘原文，比较推荐算法和大模型智能体应用开发两类实习，区分门槛与加分项，给出准备建议。",
 I:"实际有哪些企业在电商中落地了智能体或推荐系统？找出可核查的企业案例，讲讲这对我找实习有什么启发。",
 L:"我会Python，做过推荐评估和RAG小项目。按4周每周8小时分别设计推荐算法、智能体应用两条实习准备路线，给我资源、作品和验收方法。"
}
def save(file,obj):
 file.parent.mkdir(parents=True,exist_ok=True)
 file.write_text(json.dumps(obj,ensure_ascii=False,default=str),encoding="utf-8")
def one(old,role):
 m=Model()
 m.site_settings=old["site_settings"]
 resources=old["resources"] if role==P else []
 q=CASES[role]
 out=run(m,q,role=role,personal=PersonalSession(resources=resources))
 t=out['turns'][0] if out['turns'] else {}
 a=t.get('artifact',{})
 rows=a.get("findings",[])
 snippets=[x for x in rows if x.get("state")=='supported' and x.get('quote')]
 plan=a.get("learning",{})
 ok=out["status"]=="single_completed" and bool(rows) and not t.get("delivery_error")
 conditions={P:"至少两项有材料来源的项目判断",J:"两类岗位和至少两项有原文的判断",I:"至少两项有证据且含适用范围的行业判断",L:"两条路线、32小时预算、有学习资源与验收方式"}
 if role==P:ok=ok and len(t.get("personal",{}).get("claims",[]))>=2 and bool(t['personal'].get("sources"))
 if role in (J,I):
  s=" ".join(f["statement"]for f in rows)
  ok=ok and len(snippets)>=2 and (bool(re.search('推荐',s) and re.search('智能体|Agent|大模型',s)) if role==J else bool(re.search("仅|范围|代表|适用|外推|趋势|不等于|案例|局限|样本",s) or a.get('unresolved')))
 if role==L:ok=ok and len(plan.get('routes',[]))>=2 and plan["budget"]["available"]==32 and bool(plan['resources']) and all(t["gate"] for r in plan["routes"] for t in r["tasks"])
 out['check']=dict(role=role,condition=conditions[role],passed=bool(ok))
 return out
def metrics(out):
 return [out.get("status"),len(out.get("turns",[])),out.get("metrics"),out.get("check"),out.get("coordination",{}).get("completion_gaps")]
def group(old,args,folder):
    goal=old["goal"]
    m=Model()
    m.site_settings=old["site_settings"]
    box=Room(goal)
    posted=set()
    def post(c,room,t):
        a=t['artifact']
        if args.case==2 and a.get("learning",{}).get("routes") and "change" not in posted:
            posted.add("change")
            room.submit("4周，每周8小时",source="自动同步时间")
            room.submit("我在推荐项目中负责评估，模型训练由同学完成。格物 RAG 基本是我自己做的。",source="私聊摘要")
            room.submit("企业在真实业务中用上智能体了吗？这些案例可以说明未来的招聘趋势吗？",I)
        if args.case==3 and a["role"]==J and a.get("search_trace") and not posted:
            posted.add("error")
            c.graph.observe(c,dict(owner=J,statement="练习岗位规定必须熟练使用LangChain，否则无法投递。",
                sources=[dict(title="实验岗位原文（模拟）",text="要求熟悉 Python，熟悉 LangChain 等主流框架者优先。")]))
    if args.case==2:box.submit("4周，每周10小时",source="自动同步时间")
    def log(t):
        print(t["turn"],t["role"],t["dispatch"]["intent"],t["artifact"]["status"],t['metrics']['actor']['input'],flush=True)
    out=run(m,goal,resources=old["resources"],inbox=box,policy="quality",strategy=args.strategy,
            max_turns=20,token_limit=225000,after_artifact=post,on_turn=log)
    out["scenario"]=args.case
    save(folder/(str(args.case)+"-"+args.strategy+".json"),out)
    print(args.case,args.strategy,metrics(out),flush=True)

def main():
 parser=argparse.ArgumentParser()
 parser.add_argument("mode",choices=["solo","group"])
 parser.add_argument('--archive',required=True)
 parser.add_argument('--dir',default="trial1")
 parser.add_argument('--only',choices=list(CASES))
 parser.add_argument('--strategy',choices=["dynamic","fixed"],default="dynamic")
 parser.add_argument('--case',type=int,default=1,choices=[1,2,3])
 args=parser.parse_args()
 old=json.loads((Path("runs/rooms")/(args.archive+".json")).read_text("utf-8"))
 folder=ROOT/args.dir
 if args.mode=="solo":
  for role in CASES:
   if args.only and args.only!=role:continue
   out=one(old,role)
   save(folder/('solo-'+role+'.json'),out)
   print(role,metrics(out),flush=True)
 else:
  group(old,args,folder)
if __name__=="__main__":main()
