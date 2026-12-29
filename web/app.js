'use strict';
const $ = id => document.getElementById(id);
const icons = {'个人分析':'◉','职业匹配':'↗','行业分析':'◈','学习规划':'▤','你':'↗'};
let picking=false;
let materialItems=[];
let dismissedMessageLocations=new Set();
let selectedRole = '', currentId = null, busy = false, displayed = 0, currentRun = null, timer;
const esc = text => String(text).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
function inline(text) {
  return esc(text).replace(/`([^`]+)`/g,'<code>$1</code>').replace(/\*\*([^*]+)\*\*/g,'<strong>$1</strong>')
    .replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g,'<a href="$2" target="_blank" rel="noopener noreferrer">$1 ↗</a>');
}
function markdown(text) {
  const lines = String(text).replace(/\r/g,'').split('\n'); let html = '', list = '', code = null;
  const closeList = () => {if(list){html += '</'+list+'>';list='';}};
  const cells = line => line.trim().replace(/^\||\|$/g,'').split('|').map(s=>s.trim());
  for (let n=0;n<lines.length;n++) {
    const line=lines[n];
    if(line.trim().startsWith('```')) {closeList(); if(code!==null){html+='<pre><code>'+esc(code.join('\n'))+'</code></pre>';code=null;}else code=[];continue;}
    if(code!==null){code.push(line);continue;}
    if(line.includes('|') && n+1<lines.length && /^\s*\|?\s*:?-+:?\s*\|[\s|:\-]*$/.test(lines[n+1])) {
      closeList();html+='<div class="table-wrap"><table><thead><tr>'+cells(line).map(c=>'<th>'+inline(c)+'</th>').join('')+'</tr></thead><tbody>';n+=2;
      while(n<lines.length && lines[n].includes('|')){html+='<tr>'+cells(lines[n]).map(c=>'<td>'+inline(c)+'</td>').join('')+'</tr>';n++;}n--;html+='</tbody></table></div>';continue;
    }
    const item=line.match(/^\s*(?:([-*])|\d+[.)])\s+(.+)$/);
    if(item){const type=item[1]?'ul':'ol';if(list!==type){closeList();list=type;html+='<'+type+'>';}html+='<li>'+inline(item[2])+'</li>';continue;}
    closeList();
    const heading=line.match(/^#{1,6}\s+(.+)$/);
    if(heading)html+='<h3>'+inline(heading[1])+'</h3>';
    else if(line.startsWith('> '))html+='<blockquote>'+inline(line.slice(2))+'</blockquote>';
    else if(/^\s*[-*_]{3,}\s*$/.test(line))html+='<hr>';
    else if(line.trim())html+='<p>'+inline(line)+'</p>';
  }
  closeList();if(code!==null)html+='<pre><code>'+esc(code.join('\n'))+'</code></pre>';return html;
}
async function api(url, options={}) {
  const response=await fetch(url,{...options,headers:{'Content-Type':'application/json',...options.headers}});
  const body=await response.json();if(!response.ok)throw new Error(body.error || '服务暂时不可用');return body;
}
function error(message){$('error').textContent=message;$('error').hidden=false;}
let pollVersion=0;
function showStop(visible){
  $('send').hidden=visible;
  $('stop').hidden=!visible;
  $('stop').disabled=false;
  $('stop').textContent='■ 停止分析';
  document.querySelector('.keyboard-hint').hidden=visible;
}
function setBusy(value){busy=value;if(!value)showStop(false);$('send').disabled=value||picking;$('new').disabled=value||picking;$('max-turns').disabled=value;for(const id of ['materials','person-name','pick-materials','pick-files','add-material'])$(id).disabled=value||picking;document.querySelectorAll('[data-role]').forEach(b=>b.disabled=value);$('export').disabled=value||!currentRun;renderMaterials();}
function addMessage(role, answer, turn=null) {
  const article=document.createElement('article');article.className='message'+(role==='你'?' user':'');
  article.innerHTML='<div class="message-heading"><span class="avatar">'+(icons[role]||'✳')+'</span><strong>'+esc(role)+'</strong>'+(turn?'<small>第 '+turn.turn+' 轮</small>':'')+'</div><div class="message-body">'+markdown(answer)+'</div>';
  if(turn?.next_role)article.innerHTML+='<details class="handoff"><summary>交给'+esc(turn.next_role)+'继续处理 ↗</summary><p>'+esc(turn.task)+'</p><p>原因 · '+esc(turn.reason)+'</p></details>';
  if(turn?.dispatch){const info=document.createElement('details');info.className='dispatch-info';const title=document.createElement('summary');title.textContent='为什么安排这一轮？';const body=document.createElement('p');body.textContent=turn.dispatch.reason;const work=document.createElement('p');work.textContent='本轮处理 · '+turn.dispatch.question;const output=document.createElement('p');output.textContent='需要交付 · '+turn.dispatch.expected_output;info.append(title,body,work,output);article.append(info);}
  if(turn?.personal){
    const p=turn.personal;
    const details=document.createElement('details');details.className='personal-evidence';
    const summary=document.createElement('summary');summary.textContent='查看本轮依据与检索过程 ↗';details.append(summary);
    const trace=document.createElement('p');trace.textContent='阶段 '+p.trace.phase+' · 命中 '+p.trace.local_hits+' 个文件片段 · '+(p.trace.supplemental?'已自动补查':'初次检索');details.append(trace);
    for(const c of p.claims||[]){
      const source=(p.sources||[]).find(s=>s.id===c.source);const box=document.createElement('div');box.className='evidence-item';
      const title=document.createElement('strong');title.textContent='依据 '+((p.claims||[]).indexOf(c)+1)+' · '+c.fact;box.append(title);
      const quote=document.createElement('blockquote');quote.textContent=c.quote;box.append(quote);
      const loc=document.createElement('small');loc.textContent=source?(source.display_path||source.path)+(source.page?' · 第 '+source.page+' 页':'')+(source.start?' · '+source.start+'–'+source.end+(source.path.endsWith('.docx')?' 段':source.path.endsWith('.ipynb')?' 提取文本行':' 行'):'')+' · 版本 '+source.revision.slice(0,12):'来源待查';box.append(loc);if(source?.url){const link=document.createElement('a');link.href=source.url;link.textContent=' 查看原文 ↗';link.target='_blank';link.rel='noopener noreferrer';box.append(link);}details.append(box);
    }
    for(const paper of p.papers||[]){const authors=document.createElement('p');authors.textContent='论文作者顺序 · '+paper.authors.map((name,i)=>(i+1)+'. '+name).join('；');details.append(authors);}
    if(p.gaps?.length){const gaps=document.createElement('p');gaps.textContent='判断边界 · '+p.gaps.join('；');details.append(gaps);}
    article.append(details);
  }
  $('messages').append(article);
}
const statuses={stopped:'分析已停止，可继续追问',running:'讨论进行中',completed:'本次讨论已结束',single_completed:'单角色任务已完成',turn_limit:'已达轮数上限，结果待完善',error:'本轮未能完成',insufficient_work:'有效工作不足，未达到协作目标',needs_revision:'仍有核查或修订未完成'};
function panel(run){
  $('run-status').textContent=statuses[run.status]||'等待一个好问题';
  $('current-task').textContent=run.active_task||run.goal;
  $('turn-count').textContent=run.turns.length+' 轮 · '+Math.max(0,run.turns.length-1)+' 次转交';
  $('timeline').innerHTML=run.turns.map(t=>'<li>'+esc(t.role)+'<small>'+esc(t.next_role?'→ '+t.next_role+' · '+t.task:'完成本轮回答')+'</small></li>').join('')||(run.status==='stopped'?'':'<li class="timeline-empty">角色正在处理第一个任务。</li>');
  const calls=(run.calls||[]).filter(c=>!c.tool);const usage=calls.filter(c=>c.usage&&typeof c.usage.total_tokens==='number');
  $('stats').hidden=!calls.length;$('call-count').textContent=calls.length;$('token-count').textContent=usage.length?usage.reduce((s,c)=>s+c.usage.total_tokens,0).toLocaleString():'—';
}
function render(run){
  materialItems=run.resources||[];$('person-name').value=run.names||'';renderMaterials();
  currentRun=run;panel(run);
  for(let i=displayed;i<run.turns.length;i++)addMessage(run.turns[i].role,run.turns[i].answer,run.turns[i]);
  displayed=run.turns.length;
  $('thinking').hidden=run.status!=='running';
  $('thinking-role').textContent=(run.active_role||'顾问')+'正在思考';$('thinking-task').textContent=run.active_task||'';
  if(run.status!=='running'){
    setBusy(false);clearTimeout(timer);
    if(run.error)error(run.error);
    if(!$('messages').querySelector('.run-end')){const end=document.createElement('div');end.className='run-end';end.textContent=statuses[run.status];$('messages').append(end);}
    refreshHistory();
  }
}
async function poll(){
  const version=++pollVersion;
  try{
    const run=await api('/api/runs/'+currentId);
    if(version!==pollVersion)return;
    render(run);
    if(run.status==='running')timer=setTimeout(poll,1000);
  }catch(e){
    if(version!==pollVersion)return;
    error(e.message);$('thinking').hidden=true;setBusy(false);
  }
}
$('stop').onclick=async()=>{
  if(!busy||!currentId||$('stop').disabled)return;
  clearTimeout(timer);
  ++pollVersion;
  $('stop').disabled=true;
  $('stop').textContent='正在停止…';
  $('error').hidden=true;
  try{
    const run=await api('/api/runs/'+currentId+'/stop',{method:'POST'});
    render(run);
  }catch(e){
    error('未能确认停止状态，正在重新检查。'+e.message);
    showStop(true);
    poll();
  }
};
async function refreshHistory(){
  try{const runs=await api('/api/runs');$('history-count').textContent=String(runs.length).padStart(2,'0');$('history').innerHTML='';
    for(const run of runs){const b=document.createElement('button');b.textContent=run.goal;b.title=run.goal;b.onclick=()=>loadRun(run.id);$('history').append(b);}
  }catch(e){/* History is optional when the local service disconnects. */}
}
async function loadRun(id){
  if(busy)return;
  try{const run=await api('/api/runs/'+id);if(busy)return;clearTimeout(timer);currentId=id;displayed=0;$('messages').innerHTML='';$('error').hidden=true;$('welcome').hidden=true;for(const t of run.context||[])addMessage(t.role==='用户'?'你':t.role,t.answer,t.turn?t:null);addMessage('你',run.goal);render(run);if(run.status==='running'){setBusy(true);showStop(true);poll();}}
  catch(e){error(e.message);}
}
$('composer').addEventListener('submit',async event=>{
  event.preventDefault();const goal=$('question').value.trim();if(busy||picking||!goal)return;
  if($('materials').value.trim()){addMaterial($('materials').value.trim());$('materials').value='';$('picker-status').textContent='已加入清单。检查后再点击开始分析。';return;}
  $('error').hidden=true;setBusy(true);
  try{
    const job=await api('/api/runs',{method:'POST',body:JSON.stringify({start_analysis:true,goal,role:selectedRole||null,parent_id:currentId,max_turns:Number($('max-turns').value),resources:materialItems.map(r=>({location:r.location,label:r.label})),names:$('person-name').value.trim()})});
    clearTimeout(timer);currentId=job.id;currentRun=null;displayed=0;$('welcome').hidden=true;$('messages').querySelectorAll('.run-end').forEach(e=>e.remove());
    addMessage('你',goal);$('question').value='';$('thinking').hidden=false;showStop(true);poll();refreshHistory();
  }catch(e){error(e.message);setBusy(false);}
});
$('question').addEventListener('input',syncMessageMaterials);
document.querySelectorAll('[data-role]').forEach(b=>b.onclick=()=>{selectedRole=b.dataset.role;document.querySelectorAll('[data-role]').forEach(x=>x.classList.toggle('selected',x===b));$('mode-label').textContent=(icons[selectedRole]||'✳')+' '+(selectedRole||'共同讨论');$('question').focus();});
document.querySelectorAll('[data-question]').forEach(b=>b.onclick=()=>{if(busy)return;$('question').value=b.dataset.question;syncMessageMaterials();$('question').focus();});
$('new').onclick=()=>{if(busy)return;clearTimeout(timer);currentId=null;currentRun=null;displayed=0;materialItems=[];dismissedMessageLocations.clear();$('materials').value='';$('person-name').value='';renderMaterials();$('welcome').hidden=false;$('messages').innerHTML='';$('error').hidden=true;$('thinking').hidden=true;$('question').value='';$('export').disabled=true;$('stats').hidden=true;$('run-status').textContent='等待一个好问题';$('current-task').textContent='你的背景、目标与选择条件。';$('turn-count').textContent='0 轮';$('timeline').innerHTML='<li class="timeline-empty">开始后，在这里查看角色之间的任务转交。</li>';};
$('export').onclick=()=>{if(!currentRun)return;const url=URL.createObjectURL(new Blob([JSON.stringify(currentRun,null,2)],{type:'application/json'}));const a=document.createElement('a');a.href=url;a.download='jnit-'+currentId.slice(0,8)+'.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);};
api('/api/status').then(s=>{$('connection').textContent=s.configured?'API 已配置':'待配置 API';$('connection-dot').classList.toggle('ready',s.configured);}).catch(()=>{$('connection').textContent='服务未连接';});
refreshHistory();


function renderMaterials(){
  $('material-count').textContent=materialItems.length;
  $('material-list').innerHTML='';
  for(let i=0;i<materialItems.length;i++){
    const item=materialItems[i],row=document.createElement('div');row.className='material-row';row.setAttribute('role','listitem');
    const text=document.createElement('div');const title=document.createElement('strong');title.textContent=item.label||item.location.split(/[\\/]/).filter(Boolean).pop()||item.location;
    const location=document.createElement('small');location.textContent=item.location;
    const state=document.createElement('small');state.textContent=item.status==='ready'?'已读取'+(item.file_count!==undefined?' · '+item.file_count+' 个文件':''):item.status==='error'?'读取失败 · '+item.error:(busy?'本次分析正在处理':'未读取 · 点击开始分析后处理');
    text.append(title,location,state);row.append(text);
    const remove=document.createElement('button');remove.type='button';remove.textContent='×';remove.setAttribute('aria-label','移除 '+title.textContent);remove.disabled=busy||picking;remove.onclick=()=>{dismissedMessageLocations.add(item.location);materialItems.splice(i,1);renderMaterials();};row.append(remove);$('material-list').append(row);
  }
}
function addMaterial(location,fromMessage=false){
  location=location.trim().replace(/^["']|["']$/g,'');
  if(location&&!materialItems.some(r=>r.location===location))materialItems.push({location,fromMessage});
  renderMaterials();
}
function syncMessageMaterials(){
  if(busy||picking)return;
  const text=$('question').value;
  const addresses=new Set();
  const pattern=/https?:\/\/[^\s<>"'，。；）]+|[A-Za-z]:[\\/][^\r\n"“”'，。；]+/g;
  for(const match of text.matchAll(pattern)){
    const location=match[0].trim().replace(/[;)）]+$/g,'');
    if(location)addresses.add(location);
  }
  materialItems=materialItems.filter(r=>!r.fromMessage||addresses.has(r.location));
  for(const location of addresses){if(!dismissedMessageLocations.has(location))addMaterial(location,true);}
  renderMaterials();
}
$('add-material').onclick=()=>{addMaterial($('materials').value);$('materials').value='';};
$('materials').addEventListener('keydown',e=>{if(e.key==='Enter'){e.preventDefault();$('add-material').click();}});
async function pickMaterials(mode){
  if(busy||picking)return;
  picking=true;setBusy(false);$('picker-status').textContent='请在系统窗口中选择资料，可取消。';
  try{
    const result=await api('/api/materials/pick',{method:'POST',body:JSON.stringify({mode})});
    if(!result.cancelled){for(const path of result.paths)addMaterial(path);$('picker-status').textContent='已添加，尚未读取。点击开始分析后处理。';}
    else $('picker-status').textContent='已取消，已有资料保留。';
  }catch(e){$('picker-status').textContent=e.message;}
  finally{picking=false;setBusy(false);}
}
$('pick-materials').onclick=()=>pickMaterials('folder');
$('pick-files').onclick=()=>pickMaterials('files');
renderMaterials();
