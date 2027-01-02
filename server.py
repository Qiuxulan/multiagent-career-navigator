"""Local browser interface for the minimal agent runtime."""
import argparse
import json
from copy import deepcopy
from datetime import datetime
from threading import Event, Lock, Thread
from uuid import uuid4

from flask import Flask, jsonify, request

from jnit.cancellation import RunStopped, bind_stop_event, check_stop
from jnit.agents import ROLES
from jnit import profiles
from jnit import profile_impact
from jnit.dialog import Room
from jnit.report_versions import project
from jnit.learning import want_review
from jnit.folder_picker import choose_paths
from jnit.model import Model
from jnit.personal import PersonalSession
from jnit.personal.materials import normalize_resources, resources_from_message, names_from_message
from pathlib import Path
from jnit.scheduler import run
from jnit.site_search import RULES, site_settings


def create_app(model_factory=Model, *, archive_dir=None):
    app = Flask(__name__, static_folder="web", static_url_path="/assets")
    app.config["MAX_CONTENT_LENGTH"] = 80_000
    app.config["QUESTION_GRACE_SECONDS"] = 30 if model_factory is Model else 0
    jobs, lock = {}, Lock()
    stop_events = {}
    inboxes = {}
    picker_lock = Lock()

    archive=Path(__file__).resolve().parent/"runs"/"rooms"
    if archive_dir is not None:archive=Path(archive_dir)
    persistent=model_factory is Model or archive_dir is not None
    profile_store = profiles.ProfileStore(archive)
    archive_lock=Lock()
    def persist(job_id):
        with archive_lock:save_public(job_id)
    def save_public(job_id):
        if not persistent:return
        with lock:
            if job_id not in jobs:return
            data=deepcopy(dict(jobs[job_id],**inboxes[job_id].view()))
        try:
            write_archive(job_id, data)
        except (TypeError,OSError):
            app.logger.warning("本地历史保存失败")

    def write_archive(job_id, data):
        archive.mkdir(parents=True,exist_ok=True)
        target=archive/(job_id+".json")
        tmp=target.with_suffix(".tmp")
        tmp.write_text(json.dumps(data,ensure_ascii=False),"utf-8")
        tmp.replace(target)

    # Only the live cache is bounded. Older requests are reopened by exact ID.
    from jnit.history import ancestors
    import re
    catalog = {}

    def disk_job(key):
        if not persistent or not re.fullmatch("[a-f0-9]{32}", key):
            return None
        try:
            job = json.loads((archive / (key + ".json")).read_text("utf-8"))
            if job["id"] != key or not all(k in job for k in ("goal","status","created","turns")):
                return None
            if job["status"] == "running":
                job["status"] = "stopped"
            return job
        except (ValueError, KeyError, TypeError, OSError):
            return None

    def remember(job):
        catalog[job["id"]] = {k: job[k] for k in ("id","goal","status","created")}

    def cache_slot(protect=None):
        if not persistent or len(jobs) < 30:
            return
        key = next((k for k,v in jobs.items() if k != protect and v["status"] != "running"
                    and (archive / (k + ".json")).is_file()), None)
        if key:
            remember(jobs.pop(key))
            inboxes.pop(key, None)

    def reopen(key):
        if key in jobs:
            return jobs[key]
        job = disk_job(key)
        if job is None:
            return None
        try:
            box = Room(job["goal"], job.get("shared_updates"), solo=job.get("solo"))
            project(job)
            box.restore_public(job)
        except (ValueError, KeyError, TypeError, AttributeError):
            return None
        cache_slot()
        jobs[key], inboxes[key] = job, box
        return job

    if persistent and archive.is_dir():
        for path in sorted(archive.glob("*.json"), key=lambda p:p.stat().st_mtime):
            item = disk_job(path.stem)
            if item:
                remember(item)

    @app.get("/api/runs/<job_id>/history")
    def get_history(job_id):
        with lock:
            job = jobs.get(job_id) or disk_job(job_id)
            if not job:
                return jsonify(error="未找到这个讨论"), 404
            segments, partial = ancestors(job, lambda key: jobs.get(key) or disk_job(key))
        return jsonify(segments=segments, partial=partial)

    @app.before_request
    def local_requests():
        if request.host.split(":")[0] not in ("127.0.0.1", "localhost"):
            return jsonify(error="请通过本机地址访问"), 403
        if request.method == "POST" and request.headers.get("Origin") not in (None, request.host_url.rstrip("/")):
            return jsonify(error="请求来源不匹配"), 403

    @app.get("/")
    def home():
        return app.send_static_file("index.html")

    @app.get("/api/status")
    def status():
        try:
            current_model = model_factory()
            configured = True
        except ValueError:
            configured = False
        return jsonify(configured=configured, roles=ROLES, site_groups=RULES["groups"],
            intent_router=getattr(current_model,"intent_router",True) if configured else True,
            reasoning_effort=getattr(current_model,"reasoning_effort",None) if configured else None)

    @app.post("/api/materials/pick")
    def pick_materials():
        if not picker_lock.acquire(blocking=False):
            return jsonify(error="选择窗口已打开，请先完成或取消选择"), 409
        try:
            data=request.get_json(silent=True) or {}
            mode=data.get('mode','folder')
            if mode not in ('folder','files'):return jsonify(error='选择方式不正确'),400
            paths=choose_paths(mode)
            return jsonify(paths=paths,path=paths[0] if paths else '',cancelled=not bool(paths))
        except RuntimeError as error:
            return jsonify(error=str(error)), 503
        finally:
            picker_lock.release()

    @app.get("/api/runs")
    def list_runs():
        with lock:
            for job in jobs.values():
                remember(job)
            return jsonify(sorted(reversed(list(catalog.values())), key=lambda j:j["created"], reverse=True))

    @app.delete("/api/runs/<job_id>")
    def delete_run(job_id):
        # A follow-up depends on its ancestors. Delete descendants together so
        # surviving conversations never point at a missing parent.
        with archive_lock, lock:
            if not re.fullmatch("[a-f0-9]{32}",job_id):
                return jsonify(error="记录不存在"),404
            records={key:disk_job(key) for key in catalog}
            records.update(jobs)
            if not records.get(job_id):
                return jsonify(error="记录不存在"),404
            selected={job_id}
            while True:
                more={key for key,value in records.items() if value and value.get("parent_id") in selected}
                if more<=selected:break
                selected.update(more)
            if any(records[key]["status"]=="running" for key in selected):
                return jsonify(error="请先停止这条记录及后续追问中正在运行的讨论"),409
            try:
                for key in selected:
                    (archive/(key+".json")).unlink(missing_ok=True)
            except OSError:
                return jsonify(error="删除存档失败，请重试"),500
            for key in selected:
                jobs.pop(key,None)
                catalog.pop(key,None)
                inboxes.pop(key,None)
                stop_events.pop(key,None)
        return jsonify(deleted=sorted(selected))

    @app.get("/api/runs/<job_id>")
    def get_run(job_id):
        with lock:
            job = deepcopy(reopen(job_id))
            if job is not None and job_id in inboxes:
                job.update(inboxes[job_id].view())
        if job is None:
            return jsonify(error="这次讨论已不存在，请新建讨论"), 404
        # The personal engine's local cache filename is never a UI resource.
        # Strip it from both live and reopened runs without editing the archive.
        for turn in job.get("turns", []) + job.get("context", []):
            if isinstance(turn.get("personal"), dict):
                turn["personal"].pop("artifact", None)
        if job.get("profile_family") and job["status"] == "single_completed":
            profiles.document(job)
            job["confirmed_profile"] = profile_store.published(job_id)
        if job.get("profile_thread"):
            job["profile_head"] = profile_store.head(job["profile_thread"])
        return jsonify(job)

    @app.post("/api/runs/<job_id>/profile")
    def confirm_profile(job_id):
        data = request.get_json(silent=True)
        with lock:
            job = reopen(job_id)
            if not (job and job.get("profile_family") and job["status"] == "single_completed"
                    and profiles.document(job) and isinstance(data, dict)):
                return jsonify(error="请选择已完成的个人分析草稿"), 422
            try:
                return jsonify(profile_store.publish(job, data.get("items"), data.get("projects")))
            except ValueError as exc:
                return jsonify(error=str(exc)), 422

    @app.post("/api/runs/<job_id>/profile-preview")
    def preview_profile(job_id):
        data = request.get_json(silent=True)
        with lock:
            target = reopen(job_id)
            if not (target and target.get("profile_snapshot") and isinstance(data, dict)
                    and isinstance(data.get("snapshot_id"), str)):
                return jsonify(error="请选择带有画像的原讨论"), 422
            try:
                snapshot = profile_store.resolve(data["snapshot_id"], target)
            except ValueError as exc:
                return jsonify(error=str(exc)), 409
            old = target["profile_snapshot"]
            return jsonify(before=old["version"], after=snapshot["version"],
                           impact=profile_impact.impact(target,snapshot),
                           changes=profiles.changes(old, snapshot),
                           reusable=list(dict.fromkeys(r["role"] for r in profiles.reusable_research(target))))

    @app.post("/api/runs/<job_id>/messages")
    def messages(job_id):
        payload=request.get_json(silent=True)
        if not isinstance(payload,dict):return jsonify(error="消息格式错误"),400
        with lock:
            job=jobs.get(job_id)
            box=inboxes.get(job_id)
            if not box:return jsonify(error="会话不存在"),404
            running=job["status"]=="running"
        if "intent_router" in payload and type(payload["intent_router"]) is not bool:
            return jsonify(error="意图识别开关应为布尔值"),400
        kind=payload.get("type")
        text=payload.get("text","")
        who=payload.get("target","")
        if not isinstance(who,str) or who and who not in ROLES:return jsonify(error="顾问不存在"),400
        try:
            if kind not in ("public","ready","publish","typing","pause","resume"):
                return jsonify(error="仅支持群聊消息和讨论控制"),400
            if not running or box.sealed:return jsonify(error="本轮已经结束，请作为同一会话的追问发送"),409
            if kind in ("ready","typing","publish"):
                return jsonify(accepted=box.gate_control(kind))
            if kind in ("pause","resume"):
                box.pause(kind=="pause")
                return jsonify(paused=box.paused)
            ev=box.submit(text,who,key=payload.get("reply_key",""),mention_trace=payload.get("mention_trace"),
                          intent_router=payload.get("intent_router",job.get("intent_router")))
            persist(job_id)
            return jsonify(ev),202
        except ValueError as exc:return jsonify(error=str(exc)),400

    @app.post("/api/runs/<job_id>/stop")
    def stop_run(job_id):
        with lock:
            job = jobs.get(job_id)
            if job is None:
                return jsonify(error="这次讨论已不存在"), 404
            if job["status"] == "running":
                stop_events.pop(job_id).set()
                box=inboxes[job_id]
                with box.signal:
                    box.sealed=True
                    box.paused=False
                    for e in box.receipts:
                        if e["status"] in ("已排入复核","复核中","已收到"):e["status"]="未完成"
                    box.signal.notify_all()
                job.update(status="stopped", active_role=None, active_task=None)
            snapshot = deepcopy(job)
        persist(job_id)
        return jsonify(snapshot)

    @app.post("/api/runs")
    def start_run():
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify(error="请求格式错误"), 400
        if data.get('start_analysis') is not True:
            return jsonify(error='请先检查资料清单，再点击开始分析。添加资料不会触发读取。'),400
        goal, role = data.get("goal"), data.get("role")
        action = data.get("profile_action")
        if action not in (None, "edit", "review", "import", "sync"):
            return jsonify(error="未知画像操作"), 422
        if data.get("share_origin"):return jsonify(error="请直接在群里补充"),400
        if role and (data.get("mention") or data.get("reply_key")):return jsonify(error="独立任务不接受群聊点名"),400
        if "intent_router" in data and type(data["intent_router"]) is not bool:
            return jsonify(error="意图识别开关应为布尔值"),400
        policy=data.get("policy","quality" if persistent else None)
        if action and (not persistent or policy != "quality" or data.get("restart") or data.get("mention")):
            return jsonify(error="画像操作只支持默认工作台模式"), 422
        if policy not in (None,"fixed","staged","evidence","quality"):
            return jsonify(error="未知调度策略"),400
        turns, parent_id = data.get("max_turns"), data.get("parent_id")
        materials=data.get('materials')
        if materials is not None and not isinstance(materials,str):return jsonify(error='资料位置格式错误'),400
        raw_resources=data.get('resources')
        if raw_resources is not None and (not isinstance(raw_resources,list) or len(raw_resources)>100):
            return jsonify(error='一次最多添加一百份资料'),400
        names=data.get('names','')
        if not isinstance(names,str) or len(names)>500:return jsonify(error='姓名格式不正确'),400
        if not isinstance(goal, str) or not goal.strip() or len(goal) > 6000:
            return jsonify(error="请输入 1 至 6000 字的问题"), 400
        if role is not None and (not isinstance(role, str) or role not in ROLES):
            return jsonify(error="请选择有效角色"), 400
        if turns is not None and (type(turns) is not int or turns < 1):
            return jsonify(error="自定义实验轮数应为正整数"), 400
        if parent_id is not None and not isinstance(parent_id, str):
            return jsonify(error="讨论编号格式错误"), 400
        try:
            sites = site_settings(data.get('site_settings', {}))
        except ValueError as error:
            return jsonify(error=str(error)), 400
        try:
            model = model_factory()
        except ValueError:
            return jsonify(error="尚未配置 API 密钥。请在项目 .env 中填写 JNIT_LLM_API_KEY 后重试。"), 503
        with lock:
            if any(j["status"] == "running" for j in jobs.values()):
                return jsonify(error="当前有讨论正在进行，请等待完成"), 409
            previous = reopen(parent_id) if parent_id else None
            if parent_id and previous is None:
                return jsonify(error="原讨论已不存在，请新建讨论"), 404
            if previous and role != previous.get("solo"):
                return jsonify(error="切换角色请新建任务，或使用已确认的画像"), 422
            local_doc = None
            review_target = None
            snapshot = None
            research = []
            try:
                if action == "review":
                    source_id = data.get("review_target")
                    source = reopen(source_id) if isinstance(source_id, str) else None
                    if not (role == profiles.PERSONAL and not previous and source and source.get("profile_snapshot")
                            and profile_store.head(source["profile_thread"]) == source_id):
                        raise ValueError("请从最新的画像讨论开始独立复核")
                    review_target = source_id
                    local_doc = profiles.draft(source["profile_snapshot"])
                    raw_resources, materials, names = [], None, ""
                elif action == "edit":
                    if role != profiles.PERSONAL or not profiles.document(previous):
                        raise ValueError("请选择已有的个人分析")
                    local_doc = profiles.edit_document(profiles.document(previous), data.get("edit"))
                    if previous.get("review_target") and data["edit"].get("add") is True:
                        # Re-assessment can split a shared skill into narrower rows.
                        # Re-adding its unique original name restores its identity.
                        key = previous["review_target"]
                        base = jobs.get(key) or disk_job(key)
                        if base and base.get("profile_snapshot"):
                            profiles.restore_added_identity(local_doc,base["profile_snapshot"])
                elif action in ("import", "sync"):
                    if role or (action == "import" and previous) or (action == "sync" and not previous):
                        raise ValueError("请选择正确的共同讨论")
                    if not isinstance(data.get("snapshot_id"), str):
                        raise ValueError("请选择已确认的画像")
                    snapshot = profile_store.resolve(data["snapshot_id"], previous)
                    if previous:
                        research = profiles.reusable_research(previous)
                        sites = previous.get("site_settings", {})
                        raw_resources, materials, names = previous["resources"], None, previous.get("names","")
                    elif data.get("allow_deep_read") is not False:
                        origin_id = profile_store.source_of(snapshot["id"])
                        origin_job = reopen(origin_id) if origin_id else None
                        raw_resources = deepcopy((origin_job or {}).get("resources", []))
                        materials = None
                        names = (origin_job or {}).get("names", "") if raw_resources else ""
                    else:
                        raw_resources, materials, names = [], None, ""
                elif previous and previous.get("profile_thread") and not data.get("restart"):
                    if profile_store.head(previous["profile_thread"]) != parent_id:
                        raise ValueError("请返回最新的画像讨论继续，历史版本仅供查看")
                    snapshot = previous["profile_snapshot"]
            except ValueError as exc:
                return jsonify(error=str(exc)), 409
            if previous and 'site_settings' not in data:
                sites = previous.get('site_settings', {})
            model.site_settings = sites
            strategy="dynamic" if persistent and not role and policy=="quality" else None
            prior_personal = deepcopy(previous.get("personal")) if previous else None
            try:
                selected = raw_resources if raw_resources is not None else (previous.get('resources',[]) if previous else [])
                # The submitted list is the reading boundary. Do not silently re-add removed message links.
                if raw_resources is None:
                    selected=[*selected,*resources_from_message(goal)]
                else:
                    descriptions={r['location']:r for r in resources_from_message(goal)}
                    selected=[dict(r,category=descriptions[r['location']]['category'])
                              if isinstance(r,dict) and r.get('location') in descriptions
                              and descriptions[r['location']]['category']!='mixed' else r for r in selected]
                resources=normalize_resources(selected, legacy=materials)
                if len(resources)>100:raise ValueError('一次最多添加一百份资料')
            except (ValueError,OSError) as error:
                return jsonify(error=str(error)),400
            names=(names or names_from_message(goal)) if 'names' in data else (names_from_message(goal) or (previous.get('names','') if previous else ''))
            context = deepcopy(previous["context"] + [{"role": "用户", "answer": previous["goal"]}]
                               + previous["turns"]) if previous else []
            # Model inputs have separate budgets. Bound the in-memory UI history by whole turns.
            if not strategy:context = context[-60:]
            cache_slot(parent_id)
            job_id=uuid4().hex
            parent=inboxes.get(parent_id)
            old=previous or {}
            root=old.get("root_goal",old.get("goal",goal))
            target=data.get("mention") or ""
            if not isinstance(target,str) or (target and target not in ROLES):return jsonify(error="指定顾问无效"),400
            if data.get("restart"):
                parent = None
            use_router = False if role else data.get("intent_router",
                old.get("intent_router",getattr(model,"intent_router",False)))
            model.intent_router = use_router
            def materials_of(items):
                return [(s["location"],s.get("category")) for s in items]
            # Reuse the latest ledger even if the previous decision was conditional or cut short.
            # A removed resource, new site permissions or explicit restart invalidate this context.
            from jnit.goal_loop import prior_turns
            before=set(materials_of(old.get("resources",[])))
            after=set(materials_of(resources))
            fresh=[s for s in resources if (s["location"],s.get("category")) not in before]
            incremental=bool(policy=="quality" and old.get("coordination",{}).get("policy")=="quality" and
                old.get("coordination",{}).get("evidence") and old["status"] in ("completed","turn_limit","needs_revision"))
            scoped=bool(previous and not role and old.get("report",{}).get("sections")
                and ((incremental and before<=after) or (not incremental and before==after and old["status"]=="completed"))
                and sites==old.get("site_settings") and not want_review(goal) and not data.get("restart"))
            carried=prior_turns(context,old) if scoped else []
            if incremental and scoped and (not carried or (not strategy and not any(t["artifact"].get("learning",{}).get("routes") for t in carried))):
                scoped=False
                carried=[]
            previous_doc = None
            resume_study=(previous and role=="学习规划" and not data.get("restart")
                          and previous.get("status")=="single_completed" and sites==old.get("site_settings")
                          and (before<=after or want_review(goal)))
            if action == "sync":
                # Keep the public goal and constraints, but discard the superseded
                # profile, recommendations and plan before scheduling a revision.
                scoped = False
                carried, context, prior_personal = [], [], None
                parent = None
            elif (previous and role == profiles.PERSONAL and not data.get("restart")
                  and before <= after and (not old.get("names") or names == old["names"])
                  and profiles.document(old)):
                previous_doc = profiles.document(old)
                context = previous["turns"][-1:]
                root = goal
            elif previous and role in ("职业匹配","行业分析") and not data.get("restart") and previous.get("status")=="single_completed":
                context=previous["turns"][-1:] if sites==old.get("site_settings") else []
                prior_personal=None
                root=root+"\n本轮变更："+goal
            elif resume_study:
                # Share only the prior task rubric and budget, never previous excerpts.
                last=next((t["artifact"]["learning"] for t in reversed(previous["turns"])
                           if t.get("artifact",{}).get("learning",{}).get("routes")),None)
                context=[dict(role=role,answer="",artifact=dict(learning=last))] if last else []
                prior_personal=None
                root=root+"\n本轮变更："+goal
            elif not scoped and previous and policy=="quality":
                # Do not feed obsolete plans, ids, or withdrawn local evidence into a fresh ledger.
                context=[]
                prior_personal=None
                if not data.get("restart"):root=root+"\n本轮变更："+goal
            start_goal=root if previous and policy=="quality" and not data.get("restart") else (root if scoped else goal)
            updates = old.get("shared_updates", []) if action=="sync" else (parent.view()["shared_updates"] if parent else None)
            box=inboxes[job_id]=Room(start_goal,updates,solo=role,parent=parent)
            if action == "sync":
                box.receipts = deepcopy(old.get("feedback", []))
                box.prior = deepcopy(box.receipts)
            pace=data.get("pace","auto")
            box.pace=pace if pace in ("auto","guided","confirm") else "auto"
            change=None
            if scoped or target and not role:
                reply_key=data.get("reply_key","")
                try:box.validate_question(reply_key,target)
                except ValueError as exc:
                    inboxes.pop(job_id,None)
                    return jsonify(error=str(exc)),400
                change=box.submit(goal,target,"报告追问" if scoped else "群聊",key=reply_key,
                     intent_router=use_router,mention_trace=data.get("mention_trace"),material_ids=[s['id'] for s in fresh] if incremental and scoped else [],
                     repository=any("github.com/" in s["location"].lower() for s in fresh))
                if change["kind"]=="direction":
                    box.goal=start_goal+"\n最新目标："+goal
            version=old.get("revision",0)+int(not scoped or change["kind"] not in ("question","history","discussion","horizon","explore"))
            stop = stop_events[job_id] = Event()
            jobs[job_id] = dict(id=job_id, goal=goal.strip(), mode="single" if role else "group",
                                parent_id=parent_id if previous else None,revision=version,solo=role,
                                root_goal=box.goal,scoped=scoped,site_settings=sites,mention=target,
                                intent_router=use_router,reasoning_effort=getattr(model,"reasoning_effort",None),
                                status="running", turns=[], calls=[], context=context, materials=materials, resources=resources, names=names,
                                created=datetime.now().isoformat(timespec="seconds"),
                                active_role=role or target or (change or {}).get("owner") or "个人分析", active_task=goal.strip())
            job = jobs[job_id]
            if role == profiles.PERSONAL and persistent:
                family = (source["profile_snapshot"]["family"] if review_target else
                          old.get("profile_family") if previous_doc else None)
                job.update(profile_family=family or uuid4().hex,
                           review_target=review_target or (old.get("review_target") if previous_doc else None))
            if snapshot:
                job.update(profile_snapshot=snapshot, profile_thread=old.get("profile_thread",job_id),
                           profile_operation=action or "continue")
                if action == "sync":
                    job["profile_changes"] = profiles.changes(old["profile_snapshot"],snapshot)
                    job["profile_impact"] = profile_impact.impact(old,snapshot)

        def execute(change=change,version=version):
            bind_stop_event(stop)
            def started(current, task):
                with lock:
                    check_stop()
                    jobs[job_id].update(active_role=current, active_task=task)

            def received(turn):
                with lock:
                    check_stop()
                    jobs[job_id]["turns"].append(deepcopy(turn))
                    jobs[job_id]["calls"] = deepcopy(model.calls)
                    if turn.get('personal',{}).get('resources'):
                        jobs[job_id]['resources']=deepcopy(turn['personal']['resources'])
                persist(job_id)
            def recovery(event):
                with lock:
                    check_stop()
                    jobs[job_id].setdefault('recoveries',[]).append(event)
                    jobs[job_id]['calls']=deepcopy(model.calls)
            try:
                check_stop()
                personal = PersonalSession(resources=resources, names=names, state=prior_personal)
                box.question_grace_seconds=app.config["QUESTION_GRACE_SECONDS"]
                personal.previous_profile = previous_doc
                personal.local_profile = local_doc
                personal.shared_profile = snapshot
                personal.shared_research = research
                if action=="sync":
                    personal.route_candidates=profile_impact.candidates(old,job["profile_impact"])
                result = run(model, box.goal.strip(), role=role, max_turns=turns,prior=carried,
                             context=context, on_start=started, on_turn=received, on_recovery=recovery, personal=personal,
                             inbox=box,policy=policy,strategy=strategy,
                             prior_tasks=old.get("coordination",{}).get("tasks") if scoped else None,
                             prior_evidence=old.get("coordination",{}).get("evidence") if scoped else None)
                box.sealed=True
                result["goal"]=goal.strip()
                if change and scoped:
                    change=next((e for e in box.view()["feedback"] if e["id"]==change["id"]),change)
                    version=old.get("revision",0)+int(change["kind"] not in ("question","history","discussion","horizon","explore"))
                if "report" in result:
                    report=result["report"]
                    report.update(revision=version,previous=parent_id,feedback=box.view()["feedback"])
                    if scoped and incremental:
                        responding={t["role"] for t in result["turns"] if t["dispatch"].get("op")=="respond"}
                        touched={t["role"] for t in result["turns"] if t["dispatch"].get("op") not in ("respond","confirm")}
                        if change["kind"]=="question" and not touched:
                            # The answer is a new chat event. Preserve the actual decision and its original gate status.
                            report["sections"]=deepcopy(old["report"]["sections"])
                            if change.get("clarification"):
                                report.setdefault("decision_state",{})["published"]=False
                                report["status"]="needs_revision"
                            else:
                                report["decision_state"]=deepcopy(old["report"].get("decision_state",{}))
                                report["status"]=old["report"].get("status",old["status"])
                        report["diff"]={s["role"]:("已复核或调整" if s["role"] in touched else "答疑，沿用原产物" if s["role"] in responding else "沿用") for s in report["sections"]}
                    if scoped and not incremental:
                        old_sections={s["role"]:s for s in old["report"]["sections"]}
                        touched={t["role"] for t in result["turns"] if t["dispatch"].get("op") not in ("respond","confirm")}
                        for section in report["sections"]:
                            if section["role"] not in touched and section["role"] in old_sections:
                                section.update(deepcopy(old_sections[section["role"]]))
                        report["diff"]={r:"已复核或调整" if r in touched else "沿用" for r in old_sections}
                        if change and change["kind"]=="question":
                            report["diff"][change["owner"]]="答疑，沿用原产物"
                if policy=="quality" and "report" in result and not role:
                    from jnit.revisions import audit
                    audit(result)
                    with box.lock:
                        for live_event,saved in zip(box.receipts,result.get("feedback",[])):
                            if live_event["id"]==saved["id"]:live_event.update(deepcopy(saved))
                    if scoped:
                        decision=(result["report"].get("decision_state") or {}).get("ref")
                        before_ref=old["report"].get("decision_state",{}).get("ref")
                        def text_of(v,ref):
                            return v.get("coordination",{}).get("evidence",{}).get("nodes",{}).get(ref,{}).get("statement","")
                        result["report"]["comparison"]=dict(previous=old.get("revision"),trigger=change["id"],
                            before=text_of(old,before_ref),after=text_of(result,decision),roles=result["report"].get("diff",{}))
                if scoped and strategy and "report" in result:
                    rep=result["report"]
                    before={s["role"]:s for s in old["report"]["sections"]}
                    for section in rep["sections"]:
                        role_name=section["role"]
                        if role_name=="学习规划" and section["data"]!=before.get(role_name,{}).get("data"):
                            rep.setdefault("diff",{})[role_name]="已按新主线或预算更新"
                    joint=next((t["artifact"]["council"] for t in reversed(result["turns"]) if t.get("artifact",{}).get("council")),None)
                    if joint:
                        rep["joint_update"]={v["role"]:("沿用意见" if v.get("reused") else "重新评估" if v.get("mode")=="agent" else "仅供参考") for v in joint["opinions"]}
                        if not any(t["role"]=="职业匹配" and not t["artifact"].get("council") for t in result["turns"]):
                            rep.setdefault("diff",{})["职业匹配"]="沿用岗位资料，更新四方建议"
                    if rep.get("comparison"):rep["comparison"]["roles"]=rep.get("diff",{})
                if scoped:project(result)
                if strategy and result.get("report") and not role:
                    from jnit.edition import prepare
                    prepare(result,old,change,scoped)
                # Same lock order as persist(). Publish a head only after its
                # completed archive is readable, including immediately on restart.
                with archive_lock, lock:
                    check_stop()
                    final = dict(result, revision=result.get("revision",version), active_role=None, active_task=None)
                    if action=="sync":
                        routes=profile_impact.last_plan(result).get("routes",[])
                        final["profile_impact"]=dict(job["profile_impact"],
                            reused=[r["name"] for r in routes if r.get("dependencies",{}).get("reused")],
                            generated=[r["name"] for r in routes if not r.get("dependencies",{}).get("reused")])
                    if job.get("profile_family"):
                        write_archive(job_id, {**job, **final, **box.view()})
                    if snapshot and result["status"] in ("completed","needs_revision","turn_limit"):
                        if action=="sync" and final["status"]=="completed":
                            edition=result.get("report",{}).get("edition") or {}
                            if (not edition.get("problemDriven") or any(a.get("learning",{}).get("routes") for a in result.get("coordination",{}).get("artifacts",[]))) and not (edition.get("plan") or {}).get("valid"):
                                final["status"]="needs_revision"
                        final["profile_applied"] = final["status"]=="completed" or action!="sync"
                        if final["profile_applied"]:
                            write_archive(job_id, {**job, **final, **box.view()})
                            profile_store.commit_group(job)
                    job.update(final)
            except RunStopped:
                return
            except Exception:
                with lock:
                    if stop.is_set():
                        return
                    app.logger.exception("Agent run failed")
                    jobs[job_id].update(status="error", error="运行中断，请检查服务端日志后重试。",
                                        calls=deepcopy(model.calls), active_role=None, active_task=None)

            finally:
                box.sealed=True
                persist(job_id)
                with lock:
                    stop_events.pop(job_id, None)

        Thread(target=execute, daemon=True).start()
        if target and change:
            return jsonify(id=job_id,target=target,client_id=change.get("delivery",{}).get("client_id")),202
        return jsonify(id=job_id), 202

    @app.get("/api/review-mode")
    def review_mode():
        return jsonify(mode="dynamic",group_chat=True,version="coop-v10",single_tasks=["P01","L01","J01","I01"],review="on_demand")

    @app.errorhandler(413)
    def too_large(error):
        return jsonify(error="提交内容过长，请精简问题"), 413

    return app


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    create_app().run(host="127.0.0.1", port=args.port, threaded=True, debug=False)
