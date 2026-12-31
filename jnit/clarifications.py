"""Questions are visible in the group. Unanswered questions never suspend scheduling."""
from copy import deepcopy
from threading import RLock
import re

from .learning import budget, clean, latest, render, reprice, course_only
from .model import mask_contacts

def time_question(b):
    known = set(b["confirmed"])
    if {"weeks", "weekly"} <= known:
        return ""
    if "weeks" in known:
        return "每周大约能投入多少小时学习？"
    if "weekly" in known:
        return "你打算用多长时间完成学习计划？可以按周、月或年回答。"
    return "你打算学习多久，每周能投入多少小时？可以先回答一项。"


def asks_for_time(question):
    return (not re.search("到岗|出勤|连续实习|实习时长", question) and
            bool(re.search("每周|每星期|每天.*小时|学习时间|准备几周|学习周期|学习多久|准备多久|投入多少时间", question)))
DEFAULTS={
    "个人分析":("ownership","哪些工作是你亲自完成的？可以举一个最近的例子。","区分个人贡献、团队成果和待核实的能力。","分工|个人贡献|独立完成|本人负责"),
    "职业匹配":("constraints","你什么时候能到岗，可以连续实习多久？","决定岗位资格和可投范围。","到岗|出勤|实习时间|实习时长|实习周期|连续实习"),
    "行业分析":("sector","最想核查哪个行业或业务场景？","缩小案例范围，避免跨行业类推。","目标行业|行业偏好|具体行业|行业范围"),
    "学习规划":("device","准备练习时，有设备或付费课程方面的限制吗？","选择可以实际运行的资源和替代练习。","缺少设备|设备条件|资源预算|费用限制"),
}


class Inbox:
    def __init__(self,goal,previous=None,solo=None):
        self.goal=goal
        self.lock=RLock()
        self.items={}
        self.public=deepcopy(list(previous or [])[-8:])
        self.solo=solo
        self.plan=None
        self.time_prior = {}
        self.summaries={}

    def ask(self,role,key,question,reason):
        with self.lock:
            if not clean(question) or not clean(reason) or len(self.items)>=6:return
            if key != "time" and asks_for_time(question):
                return self.ensure_time()
            if any(m.get("key")==key for m in self.public):return
            if any(v["role"]==role and v["status"]=="open" for v in self.items.values()):return
            self.items.setdefault(key,dict(key=key,role=role,question=clean(question,150),
                                            reason=clean(reason,130),status="open"))

    def ensure_time(self):
        with self.lock:
            prior = (self.plan or {}).get("budget") or self.time_prior
            b = budget(self.goal+"\n"+self.shared(), prior)
            question = time_question(b)
            item = self.items.get("time")
            if item and item["status"] == "open":
                if question:
                    item["question"] = question
                else:
                    item["status"] = "shared"
            elif question and not item and not course_only(self.goal):
                self.ask("学习规划","time",question,"用你的时间重算周计划，未回复时先按假设试算。")

    def before(self,role,task,history):
        if role=="学习规划" or (not self.solo and role=="个人分析" and re.search("实习|计划|学习|备考|入门",self.goal)):
            prior=latest(history)
            if prior:
                self.time_prior = prior.get("budget", {})
            self.ensure_time()

    def observe(self,role,artifact,answer):
        if not isinstance(artifact,dict):return
        with self.lock:
            self.summaries[role]=answer[:900]
            if artifact.get("learning"):
                self.plan=deepcopy(artifact["learning"])
                self.refresh_time()
        # Group work can continue with project-level evidence. Do not ask the
        # user to prove ownership after every profile update.
        if artifact.get("cooperative") and role=="个人分析":
            return
        note=artifact.get("clarify")
        if isinstance(note,dict) and clean(note.get("question")) and clean(note.get("reason")):
            self.ask(role,role+"-ask",note["question"],note["reason"])
        elif role in DEFAULTS:
            key,q,why,rule=DEFAULTS[role]
            evidence=[f for f in (artifact.get("findings") or []) if isinstance(f,dict)]
            self_report=role=="个人分析" and evidence and all(
                f.get("provenance") in ("简历自述","用户自述","材料自述","分工待核实","项目或团队结果") for f in evidence)
            if self_report or re.search(rule," ".join(str(x) for x in artifact.get("unresolved") or [])):
                self.ask(role,key,q,why)

    def shared(self):
        with self.lock:
            return "\n".join(f'{row["role"]}收到用户确认的条件：{row["text"]}' for row in self.public[-8:])

    def context(self):
        with self.lock:
            return self.shared(),len(self.public)

    def refresh_time(self):
        if not self.plan:return
        for m in self.public:
            if m["key"]=="time":
                m["update"]=self.recalculate(self.goal+"\n"+m["text"])
    def recalculate(self,text):
        if not self.plan:return "已收到。形成学习方案后在这里显示改期结果。"
        try:
            plan=reprice(self.plan,budget(text,self.plan["budget"]))
        except ValueError:
            return "按可投入时间推算周期过长，请拆分任务后重排。"
        opt=plan["routes"][plan["pick"]]
        cost=opt["cost"]
        return (f'{opt["name"]}预计 {cost["hours"]:g} 小时，当前预算 {plan["budget"]["available"]:g} 小时，'
                f'至少 {cost["weeks"]} 周，缺口 {cost["shortfall"]} 小时。未确认的条件沿用试算值。\n'
                +render(plan).split("### L04")[-1].split("### L05")[0].split("### L06")[0][:2000])

    def respond(self,key,text,share,skip=False):
        with self.lock:
            item=self.items.get(key)
            if not item or item["status"]!="open":raise ValueError("问题不存在或已经回答")
            if skip:
                item['status']="skipped"
                return None
            if not isinstance(text,str) or not 0<len(text.strip())<=400:raise ValueError("请填写 1 至 400 字")
            text=text.strip()
            if key=="time":
                b=budget(text)
                parts=[]
                if "weeks" in b["confirmed"]:parts.append(f'{b["weeks"]}周')
                if "weekly" in b["confirmed"]:parts.append(f'每周{b["weekly"]:g}小时')
                if not parts:raise ValueError("可填写“6周，每周8小时”，也可以只填周期或每周小时数。")
                text="，".join(parts)
            if not share:raise ValueError("请直接在群聊中回答或跳过")
            item["status"]="shared"
            self.public.append(dict(role=item["role"],key=key,text=mask_contacts(text)))
            self.refresh_time()
            return None

    def view(self):
        with self.lock:
            data=dict(questions=list(self.items.values()),shared_updates=self.public)
            return deepcopy(data)
