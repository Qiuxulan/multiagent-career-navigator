// The server's context is a working set. The transcript belongs to the request chain.
export function segmentsOf(run) {
  const history = [];
  if (Array.isArray(run.historySegments)) {
    for (const old of run.historySegments) history.push({...old, items:old.turns||[]});
  } else {
    for (const t of run.context||[]) {
      if (t.role==='用户'||!history.length)
        history.push({id:'legacy-'+history.length,goal:t.role==='用户'?t.answer:'历史讨论',items:[]});
      if (t.role!=='用户' && t.turn) history.at(-1).items.push(t);
    }
  }
  return [...history,{...run,items:run.turns||[]}];
}

export function transcript(run) {
  const entries=[], seen=new Set(), questions=new Set();
  const segments=segmentsOf(run);
  segments.forEach((seg,i)=>{
    const id=seg.id||'draft', prefix=id+':', old=i<segments.length-1;
    const events=(seg.feedback||[]).filter(ev=>{
      if (!ev.id||seen.has(ev.id))return false;
      seen.add(ev.id);
      return true;
    });
    const opener=events.find(e=>e.text===seg.goal && (e.source==='报告追问'||seg.parent_id));
    const user=(key,text,target)=>entries.push({kind:'user',key:prefix+key,text:(target?'@'+target+' ':'')+text});
    if (i) entries.push({key:prefix+'separator',kind:'marker',text:'第 '+(i+1)+' 段 · 继续讨论　'+(seg.created||'').replace('T',' ')});
    if (seg.goal)user('goal',seg.goal,seg.mention||opener?.target);
    const pending=new Map(events.filter(e=>e!==opener).map(e=>[e.id,e]));
    const asked=anchor=>{
      for(const q of seg.questions||[]){
        const label=[q.role,q.question,q.anchor].join('|');
        if (q.status!=='shared'||(q.anchor||0)!==anchor||questions.has(label))continue;
        questions.add(label);
        entries.push({kind:'marker',key:prefix+'q:'+label,text:q.role+' 提问　'+q.question});
      }
    };
    asked(0);
    for(const t of seg.items){
      const ev=pending.get(t.dispatch?.event||t.artifact?.event);
      if(ev){user(ev.id,ev.text,ev.target);pending.delete(ev.id);}
      if (!t.receipt_only)entries.push({kind:'advisor',key:prefix+'turn:'+t.turn,turn:{...t,requestId:id}});
      asked(t.turn);
    }
    for(const e of pending.values())user(e.id,e.text,e.target);
    if(old && seg.has_report)entries.push({kind:'marker',key:prefix+'report',text:'查看第 '+(i+1)+' 段报告 · V'+(seg.revision||1),report:id});
  });
  return entries;
}
