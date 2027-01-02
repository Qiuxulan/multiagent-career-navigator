"""Group clarifications and replies bound to a discussion."""

from copy import deepcopy
from threading import Condition
from uuid import uuid4
import re

from .agents import ROLES
from .clarifications import Inbox, asks_for_time
from .cancellation import check_stop
from .learning import budget, latest
from .model import mask_contacts
from .routing import trial


def short_id():
    return uuid4().hex[:12]


def time_summary(text):
    b = budget(text)
    parts = {
        "weeks": f"{b['weeks']}周",
        "weekly": f"每周{b['weekly']:g}小时",
        "reserve": f"预留{b['reserve']:g}%",
    }
    return "，".join(parts[k] for k in parts if k in b["confirmed"])


OWN = re.compile(
    r"(?:本人|自己|我|用户|自述|个人).{0,16}(?:写的|做的|写过|分工|负责|贡献|编写|独立|调参|开发|实现|参与)|提交记录|分工说明|归属核实|我.{0,5}(?:不会|掌握)|由队友|不是我"
)
GIT = re.compile(r"github|仓库|commit|提交哈希|合并请求", re.I)


def topic(text):
    if re.search(r"账号|账户|用户名|GitHub ID", text, re.I):
        return "account"
    if re.search(r"提交|代码署名|分工说明|\bPR\b|GitHub|可复现记录", text, re.I):
        return "proof"
    if re.search("分工|独立完成|自己完成|负责|参与|亲自|贡献", text):
        return "ownership"
    if re.search("到岗|出勤|连续实习", text):
        return "eligibility"
    if asks_for_time(text):
        return "time"
    return ""


def classify(text, target=""):
    """Return scope, primary owner. Explicit mentions override who speaks first."""
    from .discourse import detect
    special=detect(text,target)
    if special and special[0]=="horizon" and time_summary(text) and re.search(
            "每周|每天|学习计划|准备时间|学习周期|投入|改成|调整为", text):
        special = None
    if special:return special
    if trial(text) and time_summary(text) and not OWN.search(text):
        return "question",target or "学习规划"
    # A retrospective question can quote both the old and new constraints.
    # Only an actual request to update a value should mutate shared state.
    if re.search(
        "为什么|怎么得|怎么算|为何|怎么判断|依据是什么|说明依据|解释一下", text
    ):
        historical = re.match(r"^(为什么|为何|请解释|请问为什么|怎么会)", text.strip())
        new_instruction = re.search(
            r"(请|帮我|现在|接下来).{0,8}(改为|改成|重新排|调整为|重排|只有|只剩)", text
        )
        if not new_instruction and (
            historical or not re.search("改为|调整成|改成|现在只有|只剩", text)
        ):
            return "question", target or (
                "学习规划"
                if re.search("学习|预算|小时|几周", text)
                else "行业分析"
                if "行业" in text
                else "职业匹配"
            )
    if time_summary(text) and re.search("现在确定|已经确定|正式改|最终确定|就按",text):return "time","学习规划"
    if re.search("只想了解|不用重排|仅解释|只解释|无需重排|只问原因", text):
        return "question", target or "职业匹配"
    from .revisions import instruction
    scope=instruction(text)
    if scope:
        return scope["kind"], "个人分析" if scope["kind"] in ("exclude","restore","mute","clarify_scope") else "职业匹配"
    if GIT.search(text) and re.search("提交|补充|仓库|改动|贡献|核实|署名|账号|用户名|账户", text):
        return "repository", "个人分析"
    if re.search(
        "改做|转做|改为主攻|换方向|只考虑.*方向|转行|方向改|优先考虑.*方向|主攻", text
    ):
        return "direction", "职业匹配"
    if re.search(r"(?:我(?:目前|现在)?(?:是|读)?|^|[，,])(?:大[一二三四五]|研[一二三]|(?:985|211)?(?:工科|理科|文科)?(?:本科生|硕士生|博士生)|20\d{2}届)",text) and not re.search("能否|能不能|可以吗|假设|如果",text):
        return "eligibility","职业匹配"
    if re.search("我上传的|我的项目|项目材料",text) and re.search("简历|证明|核对|补查",text):
        return "lookup", "个人分析"
    if re.search("均衡|平衡|分配|兼顾|各占|对半",text) and not re.search("分工|负责|独立|贡献|队友",text):
        return ("time","学习规划") if time_summary(text) else ("preference","职业匹配")
    if OWN.search(text):
        if re.search("我(?:自己)?(?:做的|写的).{0,16}(?:吗|哪些|怎么|能否|能不能|什么|[？?])",text) and not re.search("都是我|全是我",text):
            return "question", target or "个人分析"
        return "ownership", "个人分析"
    if time_summary(text):
        return "time", "学习规划"
    if re.search(
        "转做|改做|转行|职业目标改|不想做|换方向|重新规划|主攻|改为主|为主方向|优先考虑.*方向",
        text,
    ):
        return "direction", "职业匹配"
    if re.search(
        "到岗|出勤|实习时长|只投|只考虑|国企|换城市|实习地点|工作地点|实习.{0,3}个月",
        text,
    ):
        return "eligibility", "职业匹配"
    if re.search(
        "我.{0,6}(负责|做了|参与|实现|开发)|不是我|个人贡献|我.{0,5}掌握|我.{0,5}不会|分工|我的代码",
        text,
    ):
        return "ownership", "个人分析"
    if re.search(r"(?:我|本人)(?:最近|刚刚|新近|刚|最新|已经|曾经|此前|之前|也|还|已)*(?:完成|做过|做完|加入|参与过|搭建|维护)",text) and not re.search(r"[?？]|^(如果|假设|假如)",text):
        return "ownership","个人分析"
    if re.search(
        "停止招聘|已经下架|岗位过期|核实在招|重新搜|重新查|补搜|查一下|查找|联网|重新检索",
        text,
    ):
        return "lookup", target or (
            "行业分析" if re.search("行业|市场|趋势", text) else "职业匹配"
        )
    if re.search("行业改|场景改|换.*行业|只看.*行业", text):
        return "industry", "行业分析"
    if re.search(
        "调整计划|缩短|改期|改学|重排|改成.*个月|没时间|重新安排|不学|换.*课程|只学",
        text,
    ):
        return "plan", "学习规划"
    if re.search(r"行业|市场|趋势|前景|替代|取代|技术壁垒", text) and not time_summary(text):
        return "question", target or "行业分析"
    for role, words in (
        ("学习规划", r"学习|预算|学习时间|工时|课程|几周|第\s*[一二三四五六七八九十两\d]+\s*(?:个)?(?:周|星期)"),
        ("行业分析", "行业|场景|增长|趋势"),
        ("个人分析", "个人|我做过|我会|简历|我的能力"),
    ):
        if re.search(words, text):
            return "question", target or role
    return "question", target or "职业匹配"


class Room(Inbox):
    def __init__(self, goal, previous=None, solo=None, parent=None):
        super().__init__(goal, previous, solo)
        self.signal = Condition(self.lock)
        self.pace="auto"
        self.gate=None
        self.approved=False
        self.waited=0.0
        self.paused = False
        self.sealed = False
        self.receipts = []
        self.pending = []
        self.question_started = {}
        self.question_grace_seconds = 0
        self.question_deadline = None
        self.graced_questions = set()
        self.prior = []
        if parent:
            with parent.lock:
                self.summaries = deepcopy(parent.summaries)
                self.plan = deepcopy(parent.plan)
                self.items = deepcopy(parent.items)
                self.receipts = deepcopy(parent.receipts)
                self.prior = deepcopy(parent.receipts)
                self.graced_questions.update((q["key"],q["question"]) for q in self.items.values())

    def ask(self, role, key, question, reason):
        with self.lock:
            if key != "time" and asks_for_time(question or ""):
                return self.ensure_time()
            from .revisions import suppress
            if suppress(self.receipts,question or ""):return
            area = topic(question or "")
            if area:
                if any(
                    topic(q["question"]) == area
                    and q["status"] in ("open", "shared", "skipped")
                    for q in self.items.values()
                ):
                    return
                if area == "ownership" and any(
                    e["kind"] in ("ownership", "repository") for e in self.receipts
                ):
                    return
                if area == "proof" and any(
                    e["kind"] == "repository" for e in self.receipts
                ):
                    return
            if not question or not reason:
                return
            if any(
                r["question"] == question[:150] and r["role"] == role
                for r in self.items.values()
            ):
                return
            if key in self.items:
                if not key.endswith("-ask"):
                    return
                key = key + "-" + short_id()
            if (
                sum(
                    v["role"] == role and v["status"] == "open"
                    for v in self.items.values()
                )
                >= 4
            ):
                return
            self.items[key] = dict(
                role=role,
                key=key,
                question=mask_contacts(question[:150]),anchor=getattr(self,"anchor",0),
                reason=reason[:130],
                status="open",
            )

    def validate_question(self,key,target):
        if key=="" or key is None:return
        item=self.items.get(key) if isinstance(key,str) else None
        if not item or item["status"]!="open" or target and item["role"]!=target:
            raise ValueError("这条追问已处理或顾问不符，请直接在群里补充。")

    def submit(
        self,
        text,
        target="",
        source="群聊",
        key="",
        already_shared=False,
        material_ids=None,
        repository=False,
        mention_trace=None,
        intent_router=None,
    ):
        with self.signal:
            if self.sealed or self.solo:
                raise ValueError("本轮已收尾，请作为同一会话的追问发送")
            if (
                not isinstance(text, str)
                or not 0 < len(text.strip()) <= 6000
                or target
                and target not in ROLES
            ):
                raise ValueError("消息或收件人无效")
            self.validate_question(key,target)
            text = mask_contacts(text.strip())
            from .study_time import time_reply,split_availability
            original=text
            if key=="time":
                text=time_reply(text,self.items[key]["question"])
            if key == "time" and re.fullmatch(r"[\d.零一二三四五六七八九十两半]+\s*个?(?:小时|分钟|h)",text,re.I):
                text = "每周" + text
            kind, owner = classify(text, target)
            from .route_delta import commitment
            selected_route=commitment(text,self.plan) if not key and not material_ids else None
            if selected_route is not None and kind in ("direction","question","history","preference","eligibility"):
                kind,owner="direction","学习规划"
            if key:
                item=self.items[key]
                if kind=="question" and not trial(text):
                    inferred={"constraints":"eligibility","device":"plan","sector":"industry"}
                    if key in inferred:kind,owner=inferred[key],item["role"]
                    elif not re.search(r"[?？]|^(为什么|怎么|请问|能否|可以不|不清楚|不知道|跳过|暂不|不想|不确定|不方便|随便|好的?$|谢谢|不用|如何|能不能|啥意思)",text.strip()):
                        question=item["question"]
                        if re.search(r"经历|积累|背景|项目|进展|做过|产出|成果|研究|科研|实现|能力|掌握|技能|课程|负责|分工|参与|论文|作品|学过|基础",question) or item["role"]=="个人分析":
                            kind,owner="ownership","个人分析"
                        elif re.search(r"设备|费用|资源|预算|练习",question):
                            kind,owner="plan","学习规划"
                        elif re.search(r"城市|地域|学历|到岗|实习|出勤",question):
                            kind,owner="eligibility","职业匹配"
                if not trial(text) and key != "time" and kind!="question":item.update(status="shared")

            uncertain=split_availability(text) if not material_ids and not trial(text) else None
            if uncertain and kind in ("time","question","plan","preference"):
                kind,owner="question",target or "学习规划"
            if material_ids and kind != "direction":
                kind, owner = ("repository" if repository else "ownership"), "个人分析"
            has_time = bool(time_summary(text)) and kind not in ("question","explore","history","horizon")
            if kind == "discussion":
                prior = (self.plan or {}).get("budget", {})
                requested = budget(text)
                has_time = (has_time and not trial(text)
                            and bool(re.search("现在只有|只剩|改成|改为|调整|确定|确认|就按|每周", text))
                            and any(requested[k] != prior.get(k) for k in requested["confirmed"]))
            intents = list(
                dict.fromkeys(
                    [kind]
                    + (["time"] if has_time else [])
                    + (
                        ["ownership"]
                        if kind not in ("question", "ownership", "repository","preference","history","explore","horizon")
                        and OWN.search(text)
                        else []
                    )
                )
            )
            if kind in ("ownership", "repository"):
                for q in self.items.values():
                    if q["status"] == "open" and (
                        topic(q["question"]) == "ownership"
                        or kind == "repository"
                        and (topic(q["question"]) == "proof" or (topic(q["question"])=="account" and topic(text)=="account"))
                    ):
                        q["status"] = "shared"
            if kind == "time" and self.plan and not already_shared:
                prior = self.plan["budget"]
                if budget(text, prior) == prior and re.search(
                    "为什么|依据|解释|为何|吗[？?]?$", text
                ):
                    kind, owner = "question", target or "学习规划"
            normalized = time_summary(text) if kind == "time" else text
            if kind != "question" and not target:
                last = next(
                    (e for e in reversed(self.receipts) if e["kind"] == kind), None
                )
                if (
                    last
                    and last["id"] not in {e["id"] for e in self.prior}
                    and not material_ids
                    and last["text"] == text
                    and last["status"] not in ("待核实", "未完成")
                ):
                    return deepcopy(last)
            eid = "U" + short_id()
            ev = dict(
                id=eid,
                kind=kind,
                intents=intents if kind != "question" else [kind],
                material_ids=material_ids or [],
                text=text,
                source=source,
                target=target,
                owner=owner,
                status="已收到",
                actions=[],
                before=[],
                preserved=[],
                key=key,
            )
            if original!=text:ev["original_text"]=original
            if uncertain and kind=="question":ev["uncertain_time"]=uncertain
            if intent_router is not None:
                ev["intent_router"] = intent_router
            from .revisions import instruction,suppress
            info=instruction(text)
            if info and info["kind"]==kind:ev["topic"]=info["topic"]
            if key:
                ev["reply_to"]=self.items[key]["question"]
                self.items[key]["answered_by"]=eid
            if target:
                ev["delivery"]=dict(target=target,received=eid,turns=[])
                if isinstance(mention_trace,dict) and re.fullmatch("[a-fA-F0-9-]{32,36}",str(mention_trace.get("client_id",""))):
                    ev["delivery"].update(client_id=mention_trace["client_id"],input="typed" if mention_trace.get("input")=="typed" else "picker")
            if kind=="discussion" and info and info["kind"]=="preference":
                ev["interest"]=info["topic"];ev["intents"].append("preference")
            self.receipts.append(ev)
            for q in self.items.values():
                if q["status"]=="open" and suppress(self.receipts,q["question"]):
                    q.update(status="skipped",closed_by=eid)
            self.pending.append(ev)
            if not already_shared and kind not in ("question","explore","history","horizon","discussion"):
                self.public.append(
                    dict(
                        key=eid,
                        role=owner,
                        text=normalized if source == "自动同步时间" else text,
                    )
                )
            if kind=="eligibility" and "constraints" in self.items:self.items["constraints"]["status"]="shared"
            if has_time and kind != "question" and "time" in self.items:
                self.ensure_time()
            self.signal.notify_all()
            return deepcopy(ev)

    def respond(self,key,text,share=True,skip=False):
        if skip:return super().respond(key,text,True,True)
        if not share:raise ValueError("只支持群聊回复")
        with self.signal:
            if not key:raise ValueError("请指定问题")
            self.validate_question(key,"")
            return self.submit(text,self.items[key]["role"],key=key)

    def gate_control(self, action):
        from time import monotonic
        with self.signal:
            if not self.gate:return False
            now=monotonic()
            if action=="ready" and not self.gate.get("seen"):
                self.gate.update(seen=now,deadline=now+8)
            if action=="typing" and self.gate.get("seen"):
                self.gate["deadline"]=self.gate["seen"]+20
            if action=="publish":
                self.gate["approved"]=True
                self.approved=True
            self.signal.notify_all()
            return True

    def wait_for_answers(self, *, overlap=False):
        """Give newly displayed questions one grace window without consuming replies."""
        from time import monotonic
        with self.signal:
            fresh={(q["key"],q["question"]) for q in self.items.values()
                   if q["status"]=="open"} - self.graced_questions
            if not fresh or self.question_grace_seconds<=0 or self.solo:
                return
            now=monotonic()
            for key in fresh:self.question_started.setdefault(key,now)
            # Let unrelated work run while questions remain open and visible.
            if overlap and self.pace=="auto" and not self.pending:
                return
            self.graced_questions.update(fresh)
            if self.pending or self.sealed:
                return
            started=monotonic()
            self.question_deadline=max(self.question_started[k] for k in fresh)+self.question_grace_seconds
            try:
                while not self.pending and not self.sealed:
                    check_stop()
                    if not any(q["status"]=="open" and (q["key"],q["question"]) in fresh
                               for q in self.items.values()):
                        break
                    remaining=self.question_deadline-monotonic()
                    if remaining<=0:
                        break
                    self.signal.wait(min(.2,remaining))
            finally:
                self.waited+=monotonic()-started
                self.question_deadline=None

    def wait_for_decision(self, plan):
        from time import monotonic
        if self.pace=="auto" or self.approved or not plan:return
        routes=plan.get("learning",{}).get("routes",[])
        if self.pace=="guided" and len(routes)<2 and not any(r["cost"]["shortfall"] for r in routes):return
        with self.signal:
            if self.pending:return
            now=monotonic()
            self.gate=dict(mode=self.pace,seen=None,deadline=now+15,approved=False)
            try:
                while not self.sealed and not self.pending and not self.approved:
                    check_stop()
                    if self.pace!="confirm" and monotonic()>=self.gate["deadline"]:
                        self.approved=True;break
                    self.signal.wait(.16)
                if self.pending and self.pace=="guided":self.approved=True
            finally:
                self.waited+=monotonic()-now
                self.gate=None

    def pause(self, flag):
        with self.signal:
            if self.sealed:
                raise ValueError("本轮已收尾")
            self.paused = flag
            self.signal.notify_all()

    def take(self, seal=False):
        with self.signal:
            while self.paused:
                check_stop()
                self.signal.wait(0.15)
            check_stop()
            if not self.pending and seal:
                self.sealed = True
            queue, self.pending = self.pending, []
            return queue

    def view(self):
        with self.lock:
            from time import monotonic
            from math import ceil
            data = super().view()
            data["question_wait_seconds"]=max(0,ceil(self.question_deadline-monotonic())) if self.question_deadline else 0
            data.update(
                paused=self.paused,pace=self.pace,decision_window=self.gate.get("mode") if self.gate else None,
                interaction_seconds=round(self.waited,3),
                accepting=not self.sealed and not self.solo,
                feedback=deepcopy(self.receipts),
            )
            return data

    def restore_public(self, job):
        self.items = {v["key"]: v for v in job.get("questions", [])}
        self.graced_questions.update((q["key"],q["question"]) for q in self.items.values())
        self.receipts = deepcopy(job.get("feedback", []))
        self.plan = latest({"已有发言": job.get("context", []) + job.get("turns", [])})
        self.summaries = {
            t["role"]: t["answer"][:900]
            for t in job.get("context", []) + job.get("turns", [])
            if t.get("role") in ROLES
        }
        self.sealed = True
