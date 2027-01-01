/** Public, optional follow-up questions. Replies reuse the group composer. */
export function groupQuestions(){
  const $=id=>document.getElementById(id);
  const reply=$('question-reply');
  let active=null;
  function clear(){
    if(active&&$('mode-label').value===active.role)$('mode-label').value='';
    active=null;
    reply.hidden=true;
  }
  reply.onclick=clear;
  $('mode-label').addEventListener('change',()=>{if(active&&$('mode-label').value!==active.role)clear()});
  function key(target){return active?.role===target?active.key:''}
  function update(run){
    const box=$('messages');
    const items=run.mode==='group'?(run.questions||[]).filter(q=>['open','shared'].includes(q.status)):[];
    if(active&&!items.some(q=>q.key===active.key&&q.status==='open'))clear();
    const nodes=new Map([...box.querySelectorAll('.ask-group')].map(n=>[n.dataset.key,n]));
    for(const q of items){
      let node=nodes.get(q.key);
      nodes.delete(q.key);
      if(node&&node.dataset.state===q.status&&node.querySelector('span')?.textContent===q.question)continue;
      if(active?.key===q.key){
        active=q;
        reply.textContent='回复'+q.role+' · '+q.question+'　×';
      }
      const line=document.createElement('div');
      line.className='ask-group';
      line.dataset.key=q.key;
      line.dataset.state=q.status;
      const role=document.createElement('strong');
      role.textContent=q.role+'　';
      const label=document.createElement('span');
      label.textContent=q.question;
      line.append(role,label);
      if(q.status==='open'){
        const button=document.createElement('button');
        button.type='button';
        button.textContent='在群里回复';
        button.onclick=()=>{
          active=q;
          $('mode-label').value=q.role;
          reply.textContent='回复'+q.role+' · '+q.question+'　×';
          reply.hidden=false;
          $('question').focus();
        };
        line.append(button);
      }else{
        const done=document.createElement('small');done.textContent='已回答';line.append(done);
      }
      if(node){node.replaceWith(line);continue}
      const turns=[...box.querySelectorAll('article[data-turn]')];
      const anchor=turns.find(n=>Number(n.dataset.turn)>=Number(q.anchor||0));
      if(anchor)anchor.after(line);
      else box.insertBefore(line,box.querySelector('#run-end-card'));
    }
    nodes.forEach(n=>n.remove());
  }
  return {clear,key,update};
}
