from .common import clean, needs_user
from .prompts import P,J,I,L,ROLES

class Agenda:
    def __init__(self,roles,fixed):
        self.fixed=fixed
        tasks={P:'核实已有能力和贡献，指出影响岗位选择的证据缺口',
               J:'比较真实岗位的必需门槛，结合学习成本调整候选',
               I:'核查会改变候选取舍的行业风险，限定结论范围',
               L:'比较候选方向的阶段路径、先修和可持续投入，必要时复核核心能力'}
        self.todo=[(2,r,tasks[r],'用户目标') for r in roles]
        self.seen=set()
        self.count={r:0 for r in ROLES}
        self.cursor=0
        self.trace={}

    def add(self,r,question,reason,priority):
        k=(r,clean(question))
        if r not in ROLES or not k[1] or k in self.seen or self.count[r]>=2: return False
        prior=[t for t in self.todo if t[1]==r]
        if prior and prior[0][0]<=priority: return False
        self.seen.add(k)
        self.todo=[t for t in self.todo if t[1]!=r]
        self.todo.append((priority,r,question,reason))
        return True

    def pop(self):
        if self.fixed:
            for _ in ROLES:
                role=ROLES[self.cursor%len(ROLES)]
                self.cursor+=1
                item=next((t for t in self.todo if t[1]==role),None)
                if item: break
        else:
            item=min(self.todo,key=lambda t:t[0])
        if item in self.todo: self.todo.remove(item)
        self.count[item[1]]+=1
        return item

    def select(self,api,goal,board):
        """Every dynamic round chooses from pending work and evidence-driven revisits."""
        options=list(self.todo)
        if not options: return
        best=min(t[0] for t in options)
        options=[t for t in options if t[0]==best]
        self.trace=dict(candidates=[dict(role=t[1],task=t[2],reason=t[3],priority=t[0]) for t in options],
                        selection='规则优先级')
        if len(options)==1:return
        try:
            decision=api.ask('从已有候选选最可能改变决策的一项。学习规划可以在方向取舍前评估阶段可行性。'
                             '保留程序已经给出的任务内容。返回 {"index":0,"reason":"具体取舍"}。',
                             dict(目标=goal,有效产物=board,候选=[dict(index=i,role=t[1],task=t[2],reason=t[3],priority=t[0]) for i,t in enumerate(options)]),400)
        except (RuntimeError, ValueError, KeyError, TypeError):
            return
        idx=decision.get('index')
        if type(idx) is not int or not 0<=idx<len(options): return
        t=options[idx]
        question=str(decision.get('question') or t[2])
        if needs_user(question): return question
        self.todo=[x for x in self.todo if x[1]!=t[1]]
        self.todo.insert(0,t)
        self.trace.update(selection='模型在同级候选中排序',index=idx,reason=str(decision.get('reason',''))[:180])
