import {esc as e,safeUrl} from './format.js';

const $=id=>document.getElementById(id);
const label={'个人分析':'在核对项目材料','职业匹配':'在对照岗位要求','行业分析':'在核对业务案例','学习规划':'在核算实践安排','四方合议':'在整理不同意见','综合结论':'在整合有效判断'};
const sourceLink=x=>safeUrl(x.link||x.url)?'<a target="_blank" rel="noreferrer" href="'+e(safeUrl(x.link||x.url))+'">'+e(x.title||'查看原文')+' ↗</a>':e(x.title||x.basis||'材料依据');
export function readingRoom({room,getRun,error}){
  const menu=document.createElement('details');
  menu.id='extra-tools';
  menu.innerHTML='<summary aria-label="更多操作">•••</summary><div></div>';
  $('open-report').before($('context-toggle'));
  $('open-report').after(menu);
  const buttons=menu.lastChild;
  buttons.append($('previous-version'),$('site-open'),$('dev-mode'),$('export'));
  buttons.addEventListener('click',event=>{if(event.target.closest('button'))menu.open=false});
  document.addEventListener('click',event=>{if(!menu.contains(event.target))menu.open=false});
  menu.addEventListener('keydown',ev=>{if(ev.key==='Escape'){menu.open=false;menu.firstChild.focus()}});
  const dialog=$('reading-detail'),content=$('reading-content');
  const show=(name,body)=>{
    $('reading-title').textContent=name;
    content.innerHTML=body;
    if(!dialog.open)dialog.showModal();
    dialog.scrollTop=0;
  };
  dialog.querySelector('button').onclick=()=>dialog.close();
  dialog.addEventListener('click',ev=>{if(ev.target===dialog)dialog.close()});
  function sourceView(list){
    return list.map(v=>'<section><small>'+e(v.role||v.topic||'材料')+'　'+e(v.date||'')+'</small><p>'+e(v.text||v.claim||v.statement)+'</p>'+
      (v.quote?'<blockquote>'+e(v.quote)+'</blockquote>':'')+sourceLink(v)+'</section>').join('');
  }
  function openSources(t,run){
    const arts=run.coordination?.artifacts||[],a=t.artifact||arts.find(a=>a.id==='A'+t.turn)||{};
    const all=run.sources||run.report?.edition?.sources||[];
    const keys=[...(a.forum?.refs||[]),...(a.findings||[]).flatMap(f=>[f.id,...(f.evidence_refs||[])])];
    let list=[...new Set(keys.map(k=>all.find(v=>v.id===k)).filter(Boolean))];
    if(!list.length){
      const refs=t.message?.sources||a.sources||[];
      list=(t.message?.findings||a.findings||[]).filter(v=>!['superseded','tentative'].includes(v.state)&&v.grade!=='待核实').map(v=>{
        const src=refs.find(s=>(v.refs||v.evidence_refs||[]).includes(s.id));
        return {...src,...v};
      });
    }
    if(a.council)list=a.council.opinions.map(o=>({role:o.role,text:o.reason,title:a.council.options[o.pick]||'保留意见'}));
    show(a.council?'四方意见':'本条依据',sourceView(list)||'<p>此处是行动建议。可在答辩模式查看相应记录。</p>');
  }
  $('messages').addEventListener('click',ev=>{
    const b=ev.target.closest('.peek-source');
    if(!b)return;
    const current=getRun(), key=b.closest('article').dataset;
    const run=current.historySegments?.find(old=>old.id===key.request)||current;
    const t=[...run.turns,...(run.context||[])].find(i=>i.turn&&String(i.turn)===key.turn);
    if(t)openSources(t,run);
  });
  $('delivery-pages').addEventListener('click',ev=>{
    const a=ev.target.closest('a[href^="#ref-"]');
    if(!a)return;
    const n=Number(a.hash.slice(5)),row=$('ref-'+n);
    const id=row?.dataset.ref;
    const src=getRun()?.report?.edition?.sources.find(r=>r.id===id);
    if(src){ev.preventDefault();show('来源 '+n,sourceView([src]))}
  });
  $('changes-open').onclick=()=>{
    const history=[...(getRun()?.report?.edition?.history||[])].reverse();
    const select=(key,name,items)=>'<select aria-label="'+name+'" id="by-'+key+'"><option value="">全部'+name+'</option>'+[...new Set(items)].map(o=>'<option>'+e(o)+'</option>').join('')+'</select>';
    show('决策变化',select('role','顾问',history.flatMap(h=>h.roles))+select('version','版本',history.map(h=>h.revision))+select('result','结果',history.map(h=>h.outcome))+'<div id="changes-list"></div><button type="button" id="full-list">展开全部</button>');
    const paint=full=>{
      const role=$('by-role').value,rev=$('by-version').value,out=$('by-result').value;
      const match=history.filter(h=>(!role||h.roles.includes(role))&&(!rev||rev===String(h.revision))&&(!out||out===h.outcome));
      $('changes-list').innerHTML=match.slice(0,full?match.length:3).map(h=>'<section><small>V'+e(h.revision)+'　'+e(h.roles.join(' · '))+'</small><p>'+e(h.change)+'</p></section>').join('')||'没有符合条件的记录';
      $('full-list').hidden=full||match.length<=3;
    };
    content.querySelectorAll('select').forEach(s=>s.onchange=()=>paint(false));
    $('full-list').onclick=()=>paint(true);
    paint(false);
  };
  const readGate=type=>room.post({type}).catch(err=>{if(type==='publish')error(err.message)});
  $('release').onclick=()=>readGate('publish');
  let gate='',typing=false,last='',count=0,unseen=0;
  const extend=()=>{if(gate&&!typing){typing=true;readGate('typing')}};
  $('question').addEventListener('input',extend);
  const toEnd=()=>{
    unseen=0;$('new-replies').hidden=true;
    window.scrollTo(0,document.documentElement.scrollHeight);
  };
  const near=()=>document.documentElement.scrollHeight-window.scrollY-window.innerHeight<140;
  $('new-replies').onclick=toEnd;
  window.addEventListener('scroll',()=>{if(near()){unseen=0;$('new-replies').hidden=true}},{passive:true});
  function before(){return near()}
  function update(run,follow){
    const active=run.status==='running',waiting=active&&run.decision_window;
    $('decision-gate').hidden=!waiting;
    $('pace').disabled=active;
    if(waiting&&gate!==run.id){
      gate=run.id;typing=false;
      $('gate-copy').textContent=waiting==='confirm'?'等你确认后出报告':'准备合议，现在还可以补充条件';
      readGate('ready').then(()=>{if($('question').value)extend()});
    }else if(!waiting)gate='';
    $('thinking').hidden=!active||waiting||run.paused;
    if(active&&!waiting){
      const role=run.active_role;
      const work=label[role];
      const speaking=run.turns?.at(-1)?.artifact?.forum;
      $('thinking-role').textContent=work?role+(speaking?'在回应刚才的建议':work)+'…':'正在整理材料…';
      if(run.question_wait_seconds>0){
        $('thinking-role').textContent='等待你的回答，还剩 '+run.question_wait_seconds+' 秒；超时后继续讨论';
      }
    }
    $('changes-open').hidden=!run.report?.edition?.history?.length;
    if (run.report?.edition?.choice) $('topbar-title').textContent=run.report.edition.choice+' · 求职准备';
    else if(run.root_goal)$('topbar-title').textContent=run.root_goal.slice(0,25)+(run.root_goal.length>25?'…':'');
    const total=$('messages').querySelectorAll('article.message').length;
    const initial=last!==run.id;
    if(initial||(follow&&total!==count))requestAnimationFrame(toEnd);
    else if(total>count){
      unseen+=total-count;$('new-replies').textContent=unseen+' 条新消息 ↓';$('new-replies').hidden=false;
    }
    last=run.id;count=total;
  }
  function reset(){
    for(const id of ['changes-open','new-replies','decision-gate'])$(id).hidden=true;
    $('pace').disabled=false;last=gate='';
    if(dialog.open)dialog.close();
  }
  return {before,update,reset};
}
