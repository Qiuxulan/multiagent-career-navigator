"""Commit scope edits atomically against a copy of the active task ledger."""
from copy import deepcopy

PROTOCOL = """
changes 是可执行操作数组。各项 op 选 keep、update、replace、remove、add。已有项用原 id。remove 只填 id 与非空 reason，不可删除已通过任务。add 不指定 id，追加到当前专项任务；update 可只改 gate/fail；replace 和 add 以及任何调整工时的操作均填全 name、output、minutes、gate、fail。合并通过替换一项并移除其他项完成。整体重建可用 rebuild 数组代替 changes，填完整的新专项任务，保留共同基线与已通过记录。只用当前可用预算，不必填满。answer 解释业务原因，程序单独报告实际变动。不能在文字中宣告未经执行的变更。"""


def commit(plan, proposal):
    from .learning import clean, compatible, compute, selected
    work=deepcopy(plan)
    route=work["routes"][work["pick"]]
    locked={v["task"] for v in work["reviews"] if v["verdict"]=="材料通过"}
    known={t["id"] for t in work["shared"]+[t for r in work["routes"] for t in r["tasks"]]}
    before={t["id"]:t for t in selected(work)}
    edits=proposal.get("changes") or []
    applied=[]
    touched=set()
    def require(ok,msg):
        if not ok:raise ValueError(msg)
    try:
        if "rebuild" in proposal and proposal["rebuild"]:
            new=proposal["rebuild"]
            require(not edits and isinstance(new,list) and all(isinstance(t,dict) for t in new),"重建与增量操作不能混用")
            edits=[dict(op="remove",id=t["id"],reason="重建专项任务") for t in route["tasks"] if t["id"] not in locked]
            edits.extend(dict(t,op="add") for t in new)
        require(isinstance(edits,list),"操作列表格式错误")
        for i,edit in enumerate(edits,1):
            require(isinstance(edit,dict),"无效的修改项")
            op=edit.get("op","update")
            key=edit.get("id")
            require(op in ("add","remove","update","replace","keep"),"不支持的操作")
            if op=="add":
                key=f"V{plan['version']}N{i}"
                while key in known:key+="n"
                known.add(key)
                t=dict(id=key,refs=[],basis="")
                route["tasks"].append(t)
            else:
                require(isinstance(key,str) and key in before and key not in touched,"任务不存在或重复修改")
                t=before[key]
                if op=="keep":continue
                require(key not in locked,key+" 已验收，保留原任务")
            touched.add(key)
            prior=t.get("name","")
            if op=="remove":
                require(clean(edit.get("reason")),key+" 缺少移除依据")
                group=work["shared"] if t in work["shared"] else route["tasks"]
                group.remove(t)
            elif op in ("add","replace") or any(k in edit for k in ("name","output","minutes")):
                mins=edit.get("minutes")
                body={k:clean(edit.get(k),500) for k in ("name","output","gate","fail")}
                require(all(body.values()) and isinstance(mins,list) and len(mins)==4 and
                        all(type(n)==int and 0<=n<=18000 for n in mins) and sum(mins)>0,key+" 的替换信息不完整，保留原任务。")
                if t.get("name")!=body["name"] or op=="replace":t.update(refs=[],basis="")
                t.update(**body,minutes=mins)
            else:
                require(compatible(t,edit),key+" 新验收涉及其他技术，尚需成套修订。")
                for k in ("gate","fail"):
                    if clean(edit.get(k)):t[k]=clean(edit[k])
            applied.append(dict(id=key,op=op,before=prior,after=t["name"] if op!="remove" else "",reason=clean(edit.get("reason"))))
        require(route["tasks"],"主线至少需要一项专项任务")
        for r in work["routes"]:
            r["cost"]=compute([t for t in work["shared"]+r["tasks"] if t["id"] not in locked],work["budget"])
    except (ValueError,TypeError,KeyError) as exc:
        return dict(applied=[],failed=str(exc)[:180])
    plan.update(routes=work["routes"],shared=work["shared"])
    return dict(applied=applied,failed="")
