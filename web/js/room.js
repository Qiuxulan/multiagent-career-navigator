import {api} from './api.js';
import {esc} from './format.js';


export function feedbackMarkup(rows=[], archive=[]) {
  const cards=rows.map(r=>{
    const budget=r.new_budget ? '<b>可用 '+esc(r.old_budget?.available ?? '未确认')+' → '+esc(r.new_budget.available)+' 小时</b>' : '';
    const actions=(r.actions || []).map(a=>'<li>第 '+esc(a.turn)+' 步 · '+esc(a.role)+'　'+esc(a.summary)+'</li>').join('');
    const kept=r.preserved?.length?'本次未重算　'+esc(r.preserved.join('、')):'';
    const received=r.delivery?'已送达 @'+r.delivery.target+' · '+(r.delivery.turns?.length?'第 '+r.delivery.turns.join('、')+' 步回应':'等待回应'):'';
    const trace=[r.id,received,r.delivery?.client_id||'','收到时待办 '+(r.before?.join('、')||'无'),'本次安排 '+(r.planned?.join(' → ')||'待定'),
      '涉及产物 '+(r.actions?.map(a=>a.artifact).join('、')||'待定'),'已替代 '+(r.retired?.join('、')||'无')].join('　·　');
    return '<details class="live-record"><summary>'+esc(r.source)+' · '+(r.target?'@'+esc(r.target)+' ':'')+esc(r.text)+'　<strong>'+esc(r.status==='已采用' && ['ownership','repository'].includes(r.kind) ? '已更新项目分工' : r.status)+'</strong> '+budget+'</summary><ul>'+actions+'</ul><p>'+kept+'</p><p>'+esc(r.impact||r.boundary||'')+'</p><small>'+esc(trace)+'</small></details>';
  }).join('');
  const old=archive.length?'<details class="live-record"><summary>历史判断与草案依据 · '+archive.length+'</summary>'+archive.map(f=>'<p><b>'+esc(f.id)+' · '+esc(f.grade)+'</b>　'+esc(f.claim)+'<br><small>依据 '+esc(f.refs?.join('、'))+(f.replaced_by?'　由 '+esc(f.replaced_by)+' 替代':'')+'</small></p>').join('')+'</details>':'';
  return cards+old;
}

export function createRoomUI({run,getId,error,refresh,select}) {
  const $=id=>document.getElementById(id);
  const post=data=>api('/api/runs/'+encodeURIComponent(getId())+'/messages',{method:'POST',body:JSON.stringify(data)});
  function snapshot(data){
    const here=$('update-log'),sig=JSON.stringify(data.feedback||[]);
    if(here.dataset.sig!==sig){
      const open=[...here.querySelectorAll('details')].map(d=>d.open);
      here.innerHTML=feedbackMarkup(data.feedback);
      here.querySelectorAll('details').forEach((d,i)=>d.open=!!open[i]);
      here.dataset.sig=sig;
    }
    $('pause').textContent=data.paused?'继续':'暂停';
    $('pause').hidden=data.status!=='running'||data.mode==='single';
    $('live-bar').hidden=!data.paused;
    $('version-note').hidden=!data.report?.revision;
    $('version-note').textContent='报告 V'+(data.report?.revision||1);
    $('send').querySelector('span')?.replaceChildren(data.status==='running'?'发送':data.id?'继续发送':'开始分析');
  }
  $('pause').onclick=async()=>{
    $('pause').disabled=true;
    try{await post({type:run()?.paused?'resume':'pause'});await refresh();}catch(e){error(e.message);}finally{$('pause').disabled=false;}
  };
  return {open:select,snapshot,post};
}
