"""Run standalone roles or an evidence-referenced dynamic work queue."""
from dataclasses import asdict

from .agents import ROLES,invoke
from .coordinator import Coordinator


def discussion_view(records):
    result=[]
    for record in records:
        item={k:v for k,v in record.items() if k!='personal'}
        if record.get('personal'):
            item['personal']={'claims':record['personal'].get('claims',[]),'gaps':record['personal'].get('gaps',[])}
        result.append(item)
    return result


def run(model,goal,*,role=None,first_role='个人分析',max_turns=20,context=None,
        on_turn=None,on_start=None,materials=None,personal=None,resources=None,names='',min_handoffs=10):
    if type(max_turns) is not int or max_turns<1:raise ValueError('轮数应为正整数')
    if type(min_handoffs) is not int or min_handoffs<0:raise ValueError('最低转交数不能小于零')
    current=role or first_role
    if current not in ROLES:raise ValueError('未知角色：'+current)
    if not role and max_turns<=min_handoffs:raise ValueError('轮数上限至少要比最低转交数多一轮')
    result=dict(goal=goal,mode='single' if role else 'group',turns=[],status='running')
    if personal is None:
        from .personal import PersonalSession
        personal=PersonalSession(materials,resources=resources,names=names)
    # Materials are prepared only when personal analysis is actually dispatched.
    previous=list(context or [])
    coordinator=Coordinator(goal,min_handoffs) if not role else None
    active=None
    if coordinator:
        coordinator.opening(current)
        active=coordinator.choose(model)
    for number in range(1,(1 if role else max_turns)+1):
        task=active['question'] if active else goal
        current=active['role'] if active else role
        if on_start:on_start(current,task)
        history={'用户目标':goal,'已有发言':discussion_view(previous+result['turns'])}
        if coordinator:
            history['调度指令']=dict(active,user_goal=goal,planning_context=coordinator.context)
            history['协作状态']=coordinator.view()
        try:
            reply=invoke(model,current,task,history,personal=personal,dispatch=history.get('调度指令'))
        except (ValueError,RuntimeError,KeyError,TypeError,IndexError) as error:
            result.update(status='error',error=str(error),failed_role=current)
            if active:active['status']='failed'
            break
        record=dict(turn=number,role=current,input_task=task,**asdict(reply))
        result['turns'].append(record)
        if role:
            result['status']='single_completed'
            if on_turn:on_turn(record)
            break
        record['dispatch']=dict(active)
        record['proposed_next_role']=reply.next_role
        record['artifact']=coordinator.ingest(active,reply,number)
        record['completed_handoffs']=max(0,number-1)
        record['min_handoffs']=min_handoffs
        handoffs=max(0,len(result['turns'])-1)
        following=None
        if number==max_turns:
            if not coordinator.completion_gaps(handoffs):
                result['status']='completed';coordinator.stop_reason='必要工作与转交目标均已完成'
            else:
                result['status']='turn_limit';coordinator.stop_reason='达到执行上限，未自动认定任务完成'
        else:
            following=coordinator.choose(model)
            if following is None:
                finish=coordinator.replenish(model,handoffs)
                following=coordinator.choose(model)
                if following is None:
                    if finish and not coordinator.completion_gaps(handoffs):result['status']='completed'
                    else:result['status']='insufficient_work' if handoffs<min_handoffs else 'needs_revision'
        record['next_role']=following['role'] if following else ''
        record['task']=following['question'] if following else ''
        record['reason']=following['reason'] if following else ''
        record['next_dispatch']=dict(following) if following else None
        if on_turn:on_turn(record)
        if not following:break
        active=following
    if coordinator:
        result['coordination']=coordinator.export(max(0,len(result['turns'])-1))
    result['personal']=personal.save()
    result['calls']=list(getattr(model,'calls',[]))
    return result
