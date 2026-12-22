import re
from .common import now, needs_user, specialize
from .prompts import ROLES, P, J, I, L, POLICY
from .evidence import verify, review
from .retrieval import retrieve
from .planning import validate_path
from .profile_web import fetch_portfolios, submitted_urls
from .job_history import hints
from .blackboard import Blackboard
from .providers import API
from .scheduler import Agenda
from resource_catalog import search as search_resources

def session():
    return dict(start=now(),messages=[],records=[],calls=[],sources={},events=[])

def run(state,text,role='',fixed=False,material='',emit=lambda *a:None,stop=lambda:False,api=None,material_store=None):
    api=api or API(state)
    ver=len(state['messages'])+1
    uid=f'U{ver}'
    state['messages'].append(dict(id=uid,text=text,role=role,mode='固定' if fixed else '动态',time=now()))
    sources=state['sources']
    sources[uid]=dict(kind='用户自述',text=text,title=uid,time=now())
    if material: sources['M'+str(ver)]=dict(kind='个人材料',text=material,title='选入材料',time=now())
    def signal(s):
        state['events'].append(dict(version=ver,time=now(),action=s))
        emit('event',s)
    def done():
        if stop():
            state['messages'][-1]['end_reason']='paused'
            signal('暂停旧任务，保留已完成轮次')
            return True
        return False
    goal=[m['text'] for m in state['messages']]
    if done(): return
    blackboard=Blackboard(state)
    affected,budget=blackboard.prepare(role,text,uid,bool(material))
    state['budget_hours']=budget
    if budget is not None:
        schedule=blackboard.planning
        signal(f"规划周期 {schedule['period']}{schedule['period_unit']}，每周投入 {schedule['weekly_hours']:g} 小时")
    roles=[role] if role else [r for r in ROLES if r in affected]
    agenda=Agenda(roles,fixed and not role)
    def board():
        return blackboard.view()
    signal('固定顺序开始' if fixed and not role else '从待办及有效证据选择下一项任务')
    user_waiting=[]
    web_cache=state.setdefault('job_search_cache',{})
    retrieval_mode=getattr(api,'retrieval_mode','single')
    for turn in range(1,9):
        if done(): return
        if not agenda.todo: break
        if not role and not fixed and getattr(api,'scheduler_mode','semantic')!='rules' and not (turn==1 and material):
            signal('正在比较待办问题与学习成本，选择下一位顾问')
            user_question=agenda.select(api,goal,board())
            if user_question:
                user_waiting.append(user_question)
                signal('留给用户确认，不派给其他角色：'+user_question)
            if done(): return
        priority,r,q,reason=agenda.pop()
        rid='R'+str(len(state['records'])+1)
        rec=dict(id=rid,version=ver,role=r,task=q,reason=reason,priority=priority,time=now(),
                 active=False,accepted=[],blocked=[],answer='',
                 dispatch=dict(agenda.trace), trigger=reason.split(' · ',1)[0])
        state['records'].append(rec)
        signal(f'{rid} → {r} · {reason} · {q}')
        ctx=dict(用户消息=goal[-6:],当前问题=q,有效产物=board(),派单原因=reason,
                 角色=r,规划条件=blackboard.planning,可投入总小时=state.get('budget_hours'))
        try:
            if r==P:
                available={k:v for k,v in sources.items() if k.startswith(('M','U'))}
                if material_store and (turn>1 or ver>1):
                    matches=material_store.search(q+' '+text)
                    rec['material_matches']=[m['title'] for m in matches]
                    if matches:
                        found={f'M{ver}_{turn}_{i}':m for i,m in enumerate(matches,1)}
                        sources.update(found)
                        available.update(found)
                        signal(f'定向检索个人材料 · 命中 {len(matches)} 个片段')
                    else: signal('定向检索个人材料 · 未发现新增匹配')
                if hasattr(api,'fetch_public'):
                    urls=submitted_urls(text)
                    if urls:
                        state['portfolio_urls']=urls
                    depth=turn>1 or ver>1
                    if urls or (depth and state.get('portfolio_urls')):
                        web,failures=fetch_portfolios(api,text,depth=depth,urls=urls or state.get('portfolio_urls'))
                        rec['portfolio_errors']=failures
                        found={f'M{ver}_{turn}_W{i}':p for i,p in enumerate(web,1)}
                        sources.update(found)
                        available.update(found)
            else:
                focus={J:'搜索具体职位样本，保留地域和职业阶段。备选词用岗位同义称呼或官网渠道。',
                       I:'搜索官方统计、原始报告或行业公告，指明观察范围或时间。',
                       L:'生成两个不同知识点的短搜索词，覆盖共同基础与目标方向缺口。'}[r]
                search=api.ask('当前角色：'+r+'。'+focus+' 只产生一条短公开搜索词 query，并可给一条不同的 alternative。'
                               '去掉个人身份、私有信息和所有本地内容。返回 {"query":"关键词","alternative":"关键词或空"}。',
                               dict(当前任务=q,用户目标=goal[-1],有效判断=board()),180)
                if done(): return
                def public_query(value):
                    raw=str(value or '').strip()[:140]
                    if not raw or re.search(r'@|[\\/]|\d{10}|sk-',raw,re.I):
                        return ''
                    return specialize(r,raw)
                query=public_query(search.get('query'))
                alternative=public_query(search.get('alternative'))
                if not query: raise ValueError('检索词为空或含疑似私人信息')
                rec['query']=query
                if r==J:
                    rec['historical_hints']=hints(query)
                pages,search_trace=retrieve(api,r,query,alternative,search_resources,web_cache,retrieval_mode,done,
                                            fresh=priority==0 or '复核' in q)
                rec['retrieval']=search_trace
                rec['local_matches']=search_trace['local_hits']
                signal(f"检索 · 本地 {search_trace['local_hits']} 项，联网 {search_trace['web_calls']} 次，复用 {search_trace['cache_hits']} 次")
                available={f'{rid}E{i}':p for i,p in enumerate(pages,1)}
                sources.update(available)
                if not pages: raise ValueError('检索无匹配结果：'+'；'.join(search_trace['errors']))
            if r==I:
                for page in available.values():
                    page['origin']='industry_web'
            inherited={}
            for previous in board():
                for claim in previous['accepted']:
                    key=claim['id']
                    if key not in sources or key in available or (r!=P and key.startswith('M')):
                        continue
                    if r!=I or sources[key].get('origin')=='industry_web':
                        inherited[key]=sources[key]
            rec['sources']=list(available)
            if done(): return
            if r==P:
                ctx['画像阶段']='定向核验' if rec.get('material_matches') or turn>1 or ver>1 else '初读概览'
            ctx['本轮材料']=available
            ctx['可沿用原文']=inherited
            if r==I:
                ctx['本轮口径']='行业判断只引用联网材料。分开发布日期、事件日期、统计期与范围。日期未知不能当作近期变化。'
            result=api.ask('你是'+r+'。'+POLICY[r]+' 允许的next枚举：个人分析、职业匹配、行业分析、学习规划、空串。遇到会改变结论且可查证的问题必须交给另一角色，说明具体问题和影响。'+'''
回应最新目标和本轮具体问题。材料不支持的结论保持未知。只输出 JSON：
{"claims":[{"id":"本轮材料或有效产物中已核验来源的键","quote":"逐字连续短原句","fact":"这段材料直接支持的一个判断","depends_on":["实际采用的判断编号"],"revises":["明确替代的本人旧判断编号"],"challenges":["新证据直接反驳的其他角色判断编号"]}],"answer":"面向用户的 Markdown 草案，最多400字。学习规划先比较发展方向的可行性，再说明阶段目标、估时依据、项目成果和复盘条件。","next":"角色全名或空字符串","question":"一句具体核验问题","reason":"核验会改变哪项结论","conflict":false,"plan_hours":null}
学习规划另加 steps 数组，每项格式为 {"id":"S1","requires":[],"task":"阶段名称与主要项目","hours":null,"acceptance":"可检查的阶段里程碑","source":"一条本轮 claims 已引用的来源编号"}。requires 填本轮计划中前序阶段的 ID，顺序属于规划假设。hours 填该阶段预计总投入，无法估计时填 null。缺少整份估计时 plan_hours 填 null。个人分析的 fact 避免复制私有片段、路径或个人标识，原句在来源中展示。初读可额外给 profile_cards 数组，每项含 dimension、fact 和 source，覆盖学习背景、技术主题、项目职责和待核验事项。只能复述本轮已提案中的判断。
仅引用本轮正文、个人材料、用户自述，或有效产物中已通过原文检查的原始来源编号，最多3项。复用旧编号时沿用其原句，不得编造新引文或把角色发言当作事实来源。摘要不能证实事实。优先找可能推翻已有判断的反例。有实质疑问才请求个人分析、职业匹配、行业分析、学习规划之一复核，不能请求自己。不得把只有用户才能回答的问题派给角色。独立调用也须交付本职成果。''',ctx)
            if done(): return
            ok,bad=verify(result.get('claims'),available,inherited)
            ok,review_blocked=review(api,ok,{**inherited,**available},r,q,board())
            bad+=review_blocked
            if done(): return
            rec['sources']+= [x['id'] for x in ok+bad if x['id'] in inherited and x['id'] not in rec['sources']]
            impacted=blackboard.commit(rec,ok,bad)
            if r==P:
                cards=result.get('profile_cards')
                if isinstance(cards,list):
                    by_fact={(x['id'],x['fact']):x['claim_id'] for x in ok}
                    rec['profile_cards']=[
                        dict(dimension=c['dimension'][:24], claim=by_fact[(c['source'],c['fact'])])
                        for c in cards[:6] if isinstance(c,dict) and all(
                            isinstance(c.get(k),str) for k in ('dimension','source','fact'))
                        and (c['source'],c['fact']) in by_fact
                    ]
            if bad:
                signal(rid+' · 隔离未通过证据检查的判断')
            if not ok:
                rec['answer']='证据不足。'+('；'.join(x['reason'] for x in bad) or '没有可定位的引用')
            else:
                rec['answer']='\n\n'.join('- '+x['fact']+' ['+x['id']+']' for x in ok)
                if role and r!=L and not bad and result.get('answer'):
                    rec['proposal']=str(result['answer'])[:1600]
                    if role:
                        rec['answer']+='\n\n**建议草案**\n\n'+rec['proposal']
            target=result.get('next')
            task=str(result.get('question') or '').strip()[:220]
            hours=result.get('plan_hours')
            limit=state.get('budget_hours')
            if r==L:
                admitted={x['id'] for x in ok}
                plan=validate_path(result.get('steps'),admitted,limit)
                steps=plan['steps']
                if not steps and ok and getattr(api,'semantic_review',False):
                    signal('阶段路径未通过校验，基于已采纳依据修订一次')
                    try:
                        repair=api.ask('用已采纳依据给出一至三个递进阶段，包含能力里程碑及可验收成果。'
                                       '任务和验收是行动建议。每项 source 必须逐字复制依据的 id 字段。'
                                       '总投入须符合给定预算。无适合练习时返回空列表。'
                                       '返回 {"steps":[{"id":"S1","requires":[],"task":"阶段及其主要项目","hours":null,"acceptance":"阶段验收","source":"依据id"}]}。',
                                       dict(任务=q,校验问题=plan['errors'],最新用户消息=text,规划条件=blackboard.planning,可投入总小时=limit,
                                            已采纳依据=[dict(id=x['id'],fact=x['fact'],quote=x['quote']) for x in ok]),450)
                        plan=validate_path(repair.get('steps'),admitted,limit)
                        steps=plan['steps']
                    except (RuntimeError,ValueError,TypeError,KeyError):
                        signal('学习步骤修订未完成')
                    if done(): return
                rec['plan_validation']=plan
                if not steps and (getattr(api,'semantic_review',False) or plan['errors']):
                    hours=None
                if steps:
                    hours=plan['total_hours']
                    if plan['status']=='over_budget':
                        hours=plan['known_hours']
                    rec['steps']=steps
                    if plan['status']=='partial':
                        signal('路径包含未知投入或缺项，当前无法确认完整可行性')
                    rec['proposal']='\n'.join(
                        f"- {x['id']} {x['task']} [{x['source']}]。验收：{x['acceptance']}。"
                        + (f"此前完成 {'、'.join(x['requires'])}（规划假设）。" if x['requires'] else '')
                        + (f"阶段投入估计 {x['hours']:g} 小时" if x['hours'] is not None else '阶段投入待评估')
                        for x in steps
                    )
                    if role:
                        rec['answer']+='\n\n**分阶段学习路径草案**\n\n'+rec['proposal']
                elif role:
                    rec['answer']+='\n\n本轮暂无来源和验收条件都齐全的阶段里程碑。'
            if r==L and ok and type(hours) in (float,int) and 0<hours<=10000:
                rec['plan_hours']=hours
                if limit is not None and hours>limit:
                    rec['budget_conflict']=dict(estimate=hours,limit=limit)
                    if role:
                        rec['answer']+=f'\n\n预算冲突：估算 {hours:g} 小时，预算 {limit:g} 小时。'
                    target,task=J,'复核拉长学习路径的能力是否属于目标方向的核心要求'
                    result.update(conflict=True,reason=f'计划估算 {hours:g} 小时超过 {limit:g} 小时')
            if r==J and ok and any(previous['id']==rec['trigger'] and previous.get('budget_conflict')
                                  for previous in state['records']):
                target,task=L,'依据重新核实的核心能力调整阶段顺序、里程碑和备选方向'
                result.update(conflict=True,reason='已复查岗位门槛，需要重新评估时间预算')
            if not role:
                for affected_role in sorted(impacted-{r}):
                    if not agenda.add(affected_role,'根据修订后的证据重新核验已失效判断',rid+' · 上游判断修订',0):
                        if agenda.count[affected_role]>=2:
                            rec.setdefault('pending',[]).append(affected_role+' 已达回访上限')
                if ok and target in ROLES and target!=r and task:
                    why=rid+' · '+str(result.get('reason') or '补充核验')[:180]
                    if needs_user(task):
                        rec['unresolved']=task
                        signal('留给用户确认：'+task)
                    elif agenda.add(target,task,why,0 if result.get('conflict') is True else 1):
                        rec['request']=[target,task,why]
                        rec['trigger_claims']=[x['claim_id'] for x in ok]
                        signal('请求 '+target+' · '+task)
                    elif agenda.count[target]>=2:
                        rec['unresolved']=task
                        signal('该角色已达回访上限：'+task)
        except (RuntimeError,ValueError,KeyError,TypeError,IndexError) as e:
            rec['answer']='未完成 · '+str(e)[:170]
            rec['error']=True
        emit('turn',rec)
        if role:
            state['messages'][-1]['end_reason']='direct_completed' if rec['active'] else 'direct_unverified'
            return
    if done(): return
    signal('达到回合上限' if agenda.todo else '待办已处理，汇总有效产物')
    current=board()
    missing=[r for r in ROLES if not any(a['role']==r for a in current)]
    answer='本次没有可引用的产物，请检查网络、材料和来源。'
    if current:
        answer='\n\n'.join('**'+a['role']+' ['+a['id']+']**\n\n'+
                             '\n'.join('- '+item['fact'] for item in a['accepted']) for a in current)
        learning=next((row for row in reversed(state['records']) if row['role']==L and row['active']),None)
        if (learning and learning.get('proposal') and not learning.get('budget_conflict')
                and all(state['claims'][claim['claim_id']]['status']=='accepted' for claim in learning['accepted'])):
            answer+='\n\n**学习计划草案 ['+learning['id']+']**\n\n'+learning['proposal']
        elif learning and not learning.get('budget_conflict'):
            answer+='\n\n学习路径待补齐带来源和验收条件的阶段里程碑。'
        latest_plan=next((row for row in reversed(state['records'])
                          if row.get('active') and 'plan_hours' in row),None)
        for row in [latest_plan] if latest_plan else []:
            if row.get('budget_conflict'):
                conflict=row['budget_conflict']
                answer+=f"\n\n预算待解决：[{row['id']}] 计划估算 {conflict['estimate']:g} 小时，预算 {conflict['limit']:g} 小时。"
    if done(): return
    if missing: answer+='\n缺少有效证据：'+'、'.join(missing)
    waiting=[a['unresolved'] for a in state['records'] if a['version']==ver and a.get('unresolved')]+user_waiting
    waiting += ['旧判断 '+key+' 存在冲突，需参考后续核验' for key,claim in state['claims'].items()
                if claim['status']=='disputed' and not any(
                    row.get('active') and row.get('trigger')==claim.get('changed_by') and row['role']==claim['role']
                    for row in state['records'])]
    waiting += [issue for a in state['records'] if a['version']==ver for issue in a.get('pending',[])]
    if waiting: answer+='\n待确认：'+'；'.join(dict.fromkeys(waiting))
    if agenda.todo: answer+='\n仍待解决：'+'；'.join(t[2] for t in agenda.todo)
    state['messages'][-1].update(report=answer,inputs=[a['id'] for a in current],
                                 end_reason='round_limit' if agenda.todo else 'agenda_empty',
                                 claim_inputs=[v['claim_id'] for a in current for v in a['accepted'] if 'claim_id' in v])
    emit('report',answer)
