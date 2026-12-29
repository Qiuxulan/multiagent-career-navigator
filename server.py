"""Local browser interface for the minimal agent runtime."""
import argparse
from copy import deepcopy
from datetime import datetime
from threading import Event, Lock, Thread
from uuid import uuid4

from flask import Flask, jsonify, request

from jnit.cancellation import RunStopped, bind_stop_event, check_stop
from jnit.agents import ROLES
from jnit.folder_picker import choose_paths
from jnit.model import Model
from jnit.personal import PersonalSession
from jnit.personal.materials import normalize_resources, resources_from_message, names_from_message
from pathlib import Path
from jnit.scheduler import run, discussion_view


def create_app(model_factory=Model):
    app = Flask(__name__, static_folder="web", static_url_path="/assets")
    app.config["MAX_CONTENT_LENGTH"] = 80_000
    jobs, lock = {}, Lock()
    stop_events = {}
    picker_lock = Lock()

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
            model_factory()
            configured = True
        except ValueError:
            configured = False
        return jsonify(configured=configured, roles=ROLES)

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
            return jsonify([dict(id=k, goal=v["goal"], status=v["status"], created=v["created"])
                            for k, v in reversed(list(jobs.items()))])

    @app.get("/api/runs/<job_id>")
    def get_run(job_id):
        with lock:
            job = deepcopy(jobs.get(job_id))
        if job is None:
            return jsonify(error="这次讨论已不存在，请新建讨论"), 404
        return jsonify(job)

    @app.post("/api/runs/<job_id>/stop")
    def stop_run(job_id):
        with lock:
            job = jobs.get(job_id)
            if job is None:
                return jsonify(error="这次讨论已不存在"), 404
            if job["status"] == "running":
                stop_events.pop(job_id).set()
                job.update(status="stopped", active_role=None, active_task=None)
            return jsonify(job)

    @app.post("/api/runs")
    def start_run():
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify(error="请求格式错误"), 400
        if data.get('start_analysis') is not True:
            return jsonify(error='请先检查资料清单，再点击开始分析。添加资料不会触发读取。'),400
        goal, role = data.get("goal"), data.get("role")
        turns, parent_id = data.get("max_turns", 20), data.get("parent_id")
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
        if type(turns) is not int or not 1 <= turns <= 40:
            return jsonify(error="轮数应为 1 至 40 的整数"), 400
        if role is None and turns<11:return jsonify(error='群聊至少十次转交需要十一轮或更多执行预算'),400
        if parent_id is not None and not isinstance(parent_id, str):
            return jsonify(error="讨论编号格式错误"), 400
        try:
            model = model_factory()
        except ValueError:
            return jsonify(error="尚未配置 API 密钥。请在项目 .env 中填写 JNIT_LLM_API_KEY 后重试。"), 503
        with lock:
            if any(j["status"] == "running" for j in jobs.values()):
                return jsonify(error="当前有讨论正在进行，请等待完成"), 409
            previous = jobs.get(parent_id) if parent_id else None
            if parent_id and previous is None:
                return jsonify(error="原讨论已不存在，请新建讨论"), 404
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
            if len(str(discussion_view(context))) > 100000:
                return jsonify(error="讨论内容已较长，请新建讨论并概括关键背景"), 400
            if len(jobs) >= 30:
                oldest = next(iter(jobs))
                if oldest == parent_id and len(jobs) > 1:
                    oldest = next(k for k in jobs if k != parent_id)
                jobs.pop(oldest)
            job_id = uuid4().hex
            stop = stop_events[job_id] = Event()
            jobs[job_id] = dict(id=job_id, goal=goal.strip(), mode="single" if role else "group",
                                status="running", turns=[], calls=[], context=context, materials=materials, resources=resources, names=names,
                                created=datetime.now().isoformat(timespec="seconds"),
                                active_role=role or "个人分析", active_task=goal.strip())

        def execute():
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
            try:
                check_stop()
                personal = PersonalSession(resources=resources, names=names, state=prior_personal)
                result = run(model, goal.strip(), role=role, max_turns=turns,
                             context=context, on_start=started, on_turn=received, personal=personal)
                with lock:
                    check_stop()
                    jobs[job_id].update(result, active_role=None, active_task=None)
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
                with lock:
                    stop_events.pop(job_id, None)

        Thread(target=execute, daemon=True).start()
        return jsonify(id=job_id), 202

    @app.errorhandler(413)
    def too_large(error):
        return jsonify(error="提交内容过长，请精简问题"), 413

    return app


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    create_app().run(host="127.0.0.1", port=args.port, threaded=True, debug=False)
