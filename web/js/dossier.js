import {esc as E, safeUrl} from './format.js';

function link(v){
  const href=safeUrl(v.link||v.url);
  return href?'<a href="'+E(href)+'" rel="noopener noreferrer" target="_blank">'+E(v.title||new URL(href).hostname)+'</a>':E(v.title);
}
// The offline document uses the same typography and budget layout as the reader.
const style=`<style>
.dossier{
  --ink:#222a3c;--muted:#58657b;--rule:#dfe5ef;--accent:#424ec5;--tint:#f0f3ff;
  font:15px/1.85 "Segoe UI","Microsoft YaHei",system-ui,sans-serif;
  max-width:50rem;margin:auto;color:var(--ink);overflow-wrap:anywhere;container-type:inline-size
}
.dossier .sheet{background:transparent;border:0;border-radius:0;overflow:visible;margin:0;padding:0}
.dossier .sheet+.sheet{border-top:1px solid var(--rule);margin-top:36px;padding-top:32px}
.dossier h2,.dossier h3,.dossier p{color:inherit;line-height:inherit;margin:0 0 .85em}
.dossier h2{font-size:1.55em;font-weight:700;line-height:1.42;letter-spacing:.01em}
.dossier h3{margin:1.5em 0 .5em;font-size:1.09em;line-height:1.6;font-weight:650}
.dossier .lead{font-size:1.07em;background:none;padding:0;border:0}
.dossier .annotation,.dossier .source{font-size:.89em;color:var(--muted);line-height:1.7}
.dossier .eyebrow{display:flex;align-items:center;gap:10px;margin:0 0 .7em;color:var(--accent);font-size:12px;font-weight:650;letter-spacing:.035em}
.dossier .eyebrow span{margin-left:auto;font-variant-numeric:tabular-nums;white-space:nowrap;color:var(--muted)}
.dossier table{width:100%;min-width:0;font-size:.93em;line-height:1.6;border-collapse:collapse;margin:1em 0;table-layout:fixed}
.dossier td,.dossier th{padding:.85em .6em;text-align:left;vertical-align:top;border-bottom:1px solid var(--rule);overflow-wrap:anywhere;white-space:normal}
.dossier th{background:#f3f5fa;color:#46546b}
.dossier .quote{margin:1em 0 1.4em;border-left:2px solid var(--accent);padding-left:1em}
.dossier .source{margin:1em 0;scroll-margin-top:1em}.dossier .source:target{background:var(--tint)}
.dossier a{color:var(--accent);text-decoration:underline;text-underline-offset:3px}
.dossier sup a{font-size:12px;text-decoration:none;padding:0 2px}
.dossier .action-entry{border-top:1px solid var(--rule);margin:1em 0;padding:.9em 0 0}
.dossier .action-entry p{margin:.45em 0}.dossier .action-entry h3{margin:.2em 0}
.dossier .action-meta{font-size:.92em;color:var(--muted);font-weight:600}
.dossier .budget-summary{font-variant-numeric:tabular-nums;margin:18px 0 14px;line-height:1.5}
.dossier .budget-summary strong{font-size:1.25em;color:var(--ink)}
.dossier .allocation{display:flex;height:7px;overflow:hidden;border-radius:3px;background:#e9edf5;margin:10px 0}
.dossier .allocation i{background:#535cdc}.dossier .allocation i+i{background:#22877e}
.dossier .budget-key{display:flex;flex-wrap:wrap;gap:6px 18px;font-size:13px;color:var(--muted)}
.dossier .budget-key span:before{content:"";display:inline-block;width:9px;height:9px;margin-right:6px;background:#535cdc;border-radius:2px}
.dossier .budget-key span+span:before{background:#22877e}
.dossier .work-grid{font-variant-numeric:tabular-nums;font-size:14px}
.dossier .work-grid :is(th,td){text-align:right;vertical-align:middle;padding:11px 6px}
.dossier .work-grid :is(th,td):first-child{width:36%;text-align:left;padding-left:10px}
.dossier .work-grid :is(th,td):last-child{width:16%;padding-right:10px;font-weight:650;color:var(--accent)}
.dossier .work-grid td small{display:block;font-size:.85em}
.dossier .work-grid tfoot td{border-top:1px solid var(--rule);background:#f7f9fc;font-weight:600}
.dossier .work-grid caption{text-align:left;color:var(--muted);font-size:13px;margin-bottom:8px}
.dossier .stage-notice{border-left:3px solid #b6751c;padding:10px 14px;background:#fff7e7;color:#744510;margin-bottom:24px;font-size:14px}
@media screen{
  @container (max-width: 550px){
    .dossier .sheet{font-size:14px}
    .dossier .sheet h2{font-size:1.33em}
    .dossier table{font-size:13px}
    .dossier :is(td,th){padding:.5em .3em}
    .dossier .work-grid,.dossier .work-grid :is(tbody,tfoot,caption){display:block}
    .dossier .work-grid thead{position:absolute;clip-path:inset(50%);width:1px;height:1px;overflow:hidden}
    .dossier .work-grid tr{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));border-top:1px solid var(--rule);padding:12px 0;row-gap:8px}
    .dossier .work-grid tr td:nth-child(n){padding:0;width:auto;border:0;text-align:left;font-size:13px}
    .dossier .work-grid tr td:first-child{grid-column:1/4;font-weight:600;font-size:14px}
    .dossier .work-grid tr td:last-child{grid-row:1;grid-column:4;text-align:right;font-size:14px}
    .dossier .work-grid [data-label]:before{display:block;content:attr(data-label);font-size:12px;color:var(--muted)}
    .dossier .work-grid tfoot tr{background:#f7f9fc;padding:10px}
  }
}
.paper:has(.dossier) .export-cover,.paper:has(.dossier) .export-ribbon{display:none}
body.paper:has(.dossier){background:#f4f6fa;margin:0;padding:clamp(12px,3vw,32px)}
.paper:has(.dossier) .folio{max-width:900px;margin:auto;background:white}
.paper:has(.dossier) .export-content{padding:clamp(16px,5vw,54px)}
@media print{
 @page{size:A4;margin:17mm 18mm 19mm;@bottom-right{content:counter(page) " / " counter(pages);font-size:9pt}}
 body.paper:has(.dossier),.paper:has(.dossier) .folio,.paper:has(.dossier) .export-content{background:white;padding:0;margin:0;box-shadow:none;max-width:none;border:0}
 .dossier{font-size:10.5pt;max-width:none;container-type:normal}
 .dossier .sheet+.sheet{break-before:page;margin:0;border:0;padding:0}
 .dossier .action-entry,.dossier tr,.dossier .source,.dossier p{break-inside:avoid}
 .dossier .action-entry p{line-height:1.45}.dossier .sheet .source{margin:.45em 0;font-size:.87em}
 .dossier h3{break-after:avoid}.dossier thead{display:table-header-group}.dossier a{color:inherit}
 .dossier .work-grid{font-size:9pt}.dossier .allocation{print-color-adjust:exact}
}
</style>`;
const title=s=>'<h3>'+E(s)+'</h3>';
const para=(s,c='')=>s?'<p class="'+c+'">'+s+'</p>':'';
const sheet=(meta,h,s)=>'<section class="sheet">'+para(E(meta),'eyebrow')+'<h2>'+E(h)+'</h2>'+s+'</section>';
const minutes=n=>[Math.floor(n/60)?Math.floor(n/60)+' 小时':'',n%60?(n%60)+' 分钟':''].filter(Boolean).join(' ')||'0 分钟';
function table(cols,widths,rows){
  return '<table><thead><tr>'+cols.map((v,i)=>'<th scope="col" style="width:'+widths[i]+'%">'+E(v)+'</th>').join('')+'</tr></thead><tbody>'+rows.map(row=>'<tr>'+row.map(v=>'<td>'+v+'</td>').join('')+'</tr>').join('')+'</tbody></table>';
}
const wrapper=s=>'<article class="dossier">'+style+s+'</article>';
function practice(p,resources){
  if(!p?.valid)return para('先核对可用时间，再确认每周安排。');
  const requiresCustomers=/复购|\bRFM\b|去重人数/i.test([p.project,...p.weeksPlan.map(w=>w.what+w.gate)].join(' '));
  return para(E(p.name)+'。','lead')+
    (p.project&&p.project!==p.name?para('项目背景　'+E(p.project)+'。'+(p.reduced?'本期仅验收下表列出的部分。':'')):'')+
    (requiresCustomers?para('数据前提　先核对稳定的客户标识、交易时间、金额及退款口径。缺少客户标识时，改用字段齐全的脱敏交易样本，或只验收订单去重和金额核对，暂缓客户分群与复购结论。','annotation'):'')+
    para((p.estimated?'按暂估时间':'按已确认时间')+'，'+p.weeks+' 周，每周 '+p.weekly+' 小时，共 '+p.hours+' 小时。完整路线预计 '+p.full+' 小时。'+(p.reduced?'本期按缩减后的任务验收。':'本期按完整路线执行。'))+
    (p.deferred?.length?para('调整前的净任务估时为 '+minutes(p.originalMinutes)+'。本期推迟'+E(p.deferred.join('、'))+'。','annotation'):'')+
    table(['周次','投入 / 缓冲','交付','验收标准'],[11,23,33,33],p.weeksPlan.map(w=>[String(w.week),minutes(w.work)+'<br>＋'+minutes(w.slack),E(w.what),E(w.gate)]))+
    para('预计工作 '+minutes(p.total)+'，余下 '+minutes(p.spare)+' 用于返工或机动。'+(p.delay?'推迟'+E(p.delay)+'。':''))+
    para('复测应使用固定的输入样本，并分别记录预期输出、实际输出及差异。如运行环境无法复现，应提交依赖清单、失败日志及复现步骤。')+
    (Number.isFinite(p.fullBuffer)?para('完整方案工时已包含 '+minutes(p.fullBuffer)+' 的预留时间。表中的机动时间按本期可用工时减去任务投入计算。','annotation'):'')+
    (resources?.length?title('学习资料与实践用途')+resources.map(x=>para(link(x)+(x.use?' · '+E(x.use):''),'annotation')).join(''):para('本期未取得适用的外部教程。建议以现有样本、复现说明和验收记录为实践材料。','annotation'));
}
export function attachment(section){
  const x=section.publication;
  let body='';
  const stats=section.coverage;
  if(stats?.units)body+=para(E("发现 "+stats.discovered+" 份文件，已解析 "+stats.parsed+" 份，摘录覆盖 "+stats.covered+"/"+stats.units+" 个资料单元。未摘录不代表没有相关经历。"));
  if(section.material_overview?.length)body+='<details><summary>查看资料主题</summary>'+para(E(section.material_overview.join('、')))+'</details>';
  if(x.plan?.weeks || Object.keys(x.plan||{}).length)body+=practice(x.plan,x.resources);
  else{
    const groups=new Map();
    for(const r of x.rows){
      const key=(r.branch?'探索 · ':'')+(r.link||r.title);
      if(!groups.has(key))groups.set(key,[]);
      groups.get(key).push(r);
    }
    for(const list of groups.values()){
      const first=list[0];
      body+='<h3>'+(first.branch?'备选方向 · ':'')+link(first)+' '+E(first.date)+'</h3>';
      for(const row of list)body+=para(E(row.text)+'。'+(row.quote?'<br><span class="annotation">原文　'+E(row.quote)+'</span>':''));
    }
  }
  return wrapper(sheet(x.date+'　/　'+x.choice,section.role+' · '+section.title,body||para('本次尚未取得可核对的独立材料。')));
}
function entryHtml(block){
  const job=block.position;
  if(!job)return '<h3>'+E(block.title)+'</h3>'+para(E(block.body));
  const meta=[job.stage,job.city,job.cohort,job.status].filter(x=>x && x!=='未注明').map(E).join('　·　');
  return '<div class="action-entry"><h3>'+link(job)+'</h3>'+para(meta,'action-meta')+
    para(E(block.body))+(job.check?para('投递核对　'+E(job.check),'annotation'):'')+'</div>';
}
function workHtml(work){
  if(!work?.tasks?.length)return '';
  const total=work.net+work.buffer;
  const available=Math.round(Number(work.limit)*60);
  const scale=Math.max(1,total,available);
  const labels=['学习','实现','测试','整理'];
  const sums=labels.map((_,i)=>work.tasks.reduce((sum,t)=>sum+t.minutes[i],0));
  function time(n){
    if(!n)return '—';
    const h=Math.floor(n/60), m=n%60;
    if(!m)return h+'h';
    return (h?h+'h ':'')+m+'分';
  }
  function row(name,values){
    return '<tr><td>'+E(name)+'</td>'+values.map((v,i)=>
      '<td data-label="'+labels[i]+'">'+time(v)+'</td>').join('')+
      '<td>'+time(values.reduce((a,b)=>a+b,0))+'</td></tr>';
  }
  const balance=available-total;
  return title(work.project)+
    '<div class="budget-summary"><strong>'+minutes(total)+'</strong> / 可用 '+minutes(available)+
    '<div class="allocation" aria-hidden="true"><i style="width:'+100*work.net/scale+'%"></i>'+
    '<i style="width:'+100*work.buffer/scale+'%"></i></div>'+
    '<div class="budget-key"><span>任务 '+minutes(work.net)+'</span><span>缓冲 '+minutes(work.buffer)+'</span>'+
    (balance?'<b>'+(balance>0?'剩余 ':'超出 ')+minutes(Math.abs(balance))+'</b>':'')+'</div></div>'+
    (balance<0?para('建议先缩减范围，再安排超出预算的任务。','annotation'):'')+
    '<table class="work-grid"><caption>任务工时明细 · h 表示小时，缓冲单独计算</caption><thead><tr>'+
    ['实践任务',...labels,'合计'].map(v=>'<th scope="col">'+v+'</th>').join('')+'</tr></thead>'+
    '<tbody>'+work.tasks.map(t=>row(t.name,t.minutes)).join('')+'</tbody><tfoot>'+row('任务小计',sums)+'</tfoot></table>'+
    (sums.reduce((a,b)=>a+b,0)!==work.net?para('任务小计与计划记录的净工时不一致，请核对原始估时。','stage-notice'):'')+
    para('课程选读计入学习，项目练习计入实现。','annotation');
}
function guideHtml(materials){
  if(!materials?.length)return '';
  return materials.map(r=>{
    const time=Number.isFinite(r.minutes) ? (r.minutes?
      (r.project?'练习与项目实现共 ':'选读与学习共 ')+minutes(r.minutes):'备选延伸'):'';
    const info=[r.kind,r.focus,time].filter(Boolean).map(E).join('　·　');
    const path=r.entry && r.entry!==r.focus?para('学习入口　'+E(r.entry),'annotation'):'';
    return '<div class="action-entry"><h3>'+link(r)+'</h3>'+para(info,'action-meta')+
      (r.intro?para(E(r.intro)):'')+(r.taskName?para('对应实践　'+E(r.taskName),'annotation'):'')+path+para(E(r.method))+'</div>';
  }).join('');
}
export function stageNotice(report){
  if(!report || report.formal?.pages?.length)return '';
  const unchanged=report.comparison?.before && report.comparison.before===report.comparison.after;
  if(unchanged && (report.edition?.checks?.length || report.decision_state?.published===false))
    return '本次追问未形成新的结论。下方沿用上版建议，最新要求仍待核实。';
  if(report.status==='turn_limit')return '本次讨论达到执行限制，新增信息可能尚未纳入结论。下方仅展示阶段结果。';
  if(report.status==='needs_revision'||report.decision_state?.published===false || report.edition?.checks?.length)
    return '仍有问题待核实，下方为阶段结果。';
  return '';
}
export function dossier(report){
  if(report.formal?.pages?.length){
    const {title:heading,pages,sources=[]}=report.formal;
    const sections=pages.map((p,i)=>{
      const blocks=p.sections.map(entryHtml).join('')+workHtml(p.practice)+guideHtml(p.resources);
      const refs=i===pages.length-1 && sources.length ? '<h3>主要参考依据</h3>'+sources.map(v=>'<div class="source">'+link(v)+' '+E(v.date||'')+'</div>').join(''):'';
      return '<section class="sheet"><div class="eyebrow">JNIT · '+E(heading)+'<span>'+(i+1)+' / '+pages.length+'</span></div><h2>'+E(p.title)+'</h2>'+blocks+refs+'</section>';
    });
    return wrapper(sections.join(''));
  }
  if(report.edition?.problemDriven){
    const x=report.edition;
    const draft=stageNotice(report);
    let body=x.checks?.length?'<details><summary>查看待核实事项</summary>'+
      [...new Set(x.checks)].map(s=>para(E(s),'annotation')).join('')+'</details>':'';
    if(draft)body=para(E(draft),'stage-notice')+body;
    body+=(x.conclusions||[]).map(r=>para(E(r.text))).join('');
    const linked=new Set((x.conclusions||[]).flatMap(r=>r.refs||[]));
    const evidence=x.sources.filter(r=>linked.has(r.id));
    body+=title('本轮证据与范围')+(evidence.length?evidence.map(r=>para(link(r)+'<br>'+E(r.quote||r.text))).join(''):para('详细依据可在各顾问产物中查看。'));
    let output=sheet(x.issued||'',draft?'阶段性建议':'本次讨论结论',body);
    if(x.plan?.valid)output+=sheet('阶段安排','实践与验收',practice(x.plan,x.resources||[]));
    return wrapper(output);
  }

  const x=report.edition,p=x.plan,src=new Map(x.sources.map(r=>[r.id,r])),refs=[];
  const cite=id=>{
    const row=src.get(id);if(!row)return '';
    if(!refs.includes(row))refs.push(row);
    const n=refs.indexOf(row)+1;
    return '<sup><a href="#ref-'+n+'" aria-label="来源 '+n+'">['+n+']</a></sup>';
  };
  const evidence=id=>src.has(id)?E(src.get(id).text)+cite(id)+'。':'';
  const choice=E(x.choice);
  const refsOf=r=>(r||[]).filter(id=>src.has(id)).map(cite).join('');
  const formal=s=>E(String(s||'').replace(/^我(?:更倾向|建议|认为)[，,]?/,'').replace(/[。；，]+$/,''));
  const route=x.compare.find(v=>v.name===x.choice);
  const head=(x.checks.length?'阶段性评估':'职业方向评估与实践建议书')+'　/　'+E(x.issued||'')+'　/　V'+E(report.revision);
  const byRole=r=>x.sources.filter(v=>v.role===r&&!v.branch);
  const count=r=>new Set(byRole(r).map(v=>v.link).filter(Boolean)).size;
  const focus=k=>x.focus.map(id=>src.get(id)).filter(v=>v?.role===k).map(v=>evidence(v.id)).join('');
  let intro=x.checks.length?para(E(x.checks.join('。'))+'。以下为阶段性意见，供下一次核验使用。','annotation'):'';
  intro+=para('本期建议优先准备'+choice+'。'+(route?.goal?'实践目标为'+formal(route.goal)+'。':'')+
    (p.valid?'可用时间为 '+E(p.hours)+' 小时，完整方案预计需要 '+E(p.full)+' 小时。'+(p.reduced?'建议将本期范围限定为“'+E(p.name)+'”，其余任务顺延。':'本期可按完整方案执行。'):''),'lead');
  intro+=title('决策依据')+para((x.preferred?'本次排序优先采纳已确认的投递意向。':'本次排序综合考虑项目基础、岗位要求与完成成本。')+
    (x.expert?'顾问意见中，支持人数最多的方向为'+E(x.expert)+'。':'')+(x.preferred&&x.choice!==x.expert?'专业意见与个人选择存在差异，建议通过阶段验收重新比较。':''));
  if(focus('个人分析'))intro+=para(focus('个人分析'));
  if(focus('职业匹配'))intro+=para(focus('职业匹配'));
  intro+=title('资料范围')+para('证据库收录 '+count('职业匹配')+' 个招聘页面和 '+count('行业分析')+' 个行业页面，按链接去重，另列的探索方向单独统计。岗位页面反映样本要求，申请时需再次确认招聘状态及资格。企业案例用于说明业务场景，无法据此估计行业招聘规模。','annotation');
  let body=sheet(head,choice+' · 求职准备评估',intro);
  let compare='';
  if(x.compare.length)compare+=table(['方向','完整工时','时间缺口','阶段目标'],[24,17,17,42],x.compare.map(v=>[E(v.name),E(v.hours)+' 小时',v.gap?E(v.gap)+' 小时':'预算内',formal(v.goal||v.transfer)]));
  for(const v of x.compare){
    compare+=title(E(v.name))+(v.examples.length?para(v.examples.map(evidence).join('')):para('本方向缺少能直接对应的样本，暂列为探索选项。','annotation'));
    compare+=para('建议通过以下实践验证能力。'+formal(v.transfer)+'。'+(v.risk?'主要风险为'+formal(v.risk)+'。':''));
  }
  if(x.switch)compare+=title('调整方向的条件')+para(formal(x.switch)+'。');
  const long=x.notes.filter(n=>n.topic==='horizon');
  if(long.length)compare+=title('长期能力迁移')+long.map(n=>para(formal(n.text)+refsOf(n.refs)+'。')).join('');
  body+=sheet('02　/　比较分析','方向选择与机会成本',compare);
  const self=src.get(x.selfReport);
  const shared=byRole('个人分析').filter(r=>r.profileItem && r.kind==='self');
  let basis=title('个人贡献与项目成果');
  if(shared.length){
    basis+=para('以下为本人确认并共享的能力摘要。本次导入未核验原始材料，项目成果和个人贡献仍需分别核实。','annotation');
    for(const row of shared)basis+=para(E(row.text)+cite(row.id));
  }
  if(self && !self.profileItem)basis+=para('本人陈述所涉及的分工为“'+E(self.text.replace(/^用户补充[：:]?/,'').replace(/^本人说明\s*/,''))+'”'+cite(self.id)+'。该陈述用于解释分工，项目指标按团队成果列示。');
  else if(!shared.length)basis+=para('现有材料用于说明项目实现和验证方法，个人职责仍需结合分工记录或提交记录说明。','annotation');
  basis+=para([...new Set([...x.proofs,...byRole('个人分析').filter(r=>r.kind==='project').slice(0,3).map(v=>v.id)])].map(evidence).join(''));
  const diagnostics=x.diagnostics||[];
  if(diagnostics.length){
    basis+=title('能力差距与验证办法');
    for(const d of diagnostics){
      basis+=para('<b>'+E(d.name)+'</b>'+refsOf(d.refs)+(d.why?'<br>'+formal(d.why)+'。':'')+'<br>验证任务　'+formal(d.diagnose)+'。'+(d.fail?'<br>未达标时　'+formal(d.fail)+'。':''));
    }
  }
  basis+=title('业务场景及适用范围')+para(focus('行业分析')||'尚缺与首选方向直接对应的业务材料，其他案例仅供比较。');
  basis+=para('面试材料建议保留业务目标、本人承担的环节、输入样例、基线与复测结果。对涉及团队协作的指标，另附个人交付记录。对尚未执行的测试，仅列预期结果。');
  body+=sheet('03　/　证据评估','项目基础与能力差距',basis);
  body+=sheet('04　/　执行计划',p.reduced?'阶段交付与验收标准':'实践安排与验收标准',practice(p,x.resources));
  let end='';
  if(x.feedback?.length){
    const kinds={eligibility:'投递资格',time:'工时调整',preference:'方向偏好',ownership:'个人分工',lookup:'补充检索',explore:'备选方向',discussion:'多方讨论',repository:'提交核验',direction:'更改方向',exclude:'排除材料',remove_direction:'移除方向',restore:'重新纳入'};
    end+=title('用户反馈的处理结果')+table(['来源','事项','对本次建议的影响'],[22,22,56],x.feedback.map(f=>[E(f.source||'群聊'),E(kinds[f.kind]||f.owner),E(f.effect)+refsOf(f.refs)+(f.limit?'<br>适用限制　'+formal(f.limit)+'。':'')]));
  }
  if(x.extra.length)end+=title('备选方向的补充评估')+para(x.extra.map(evidence).join(''))+para('该方向独立评估，未占用主方案工时。建议以同一批输入完成小规模样例，对照交付难度和岗位相关性后再决定是否调整。','annotation');
  const discussion=x.notes.filter(n=>n.topic==='discussion');
  if(discussion.length)end+=title('讨论中的取舍')+discussion.map(n=>para(E(n.role)+'　'+formal(n.text)+refsOf(n.refs)+'。')).join('');
  if(x.opinions.length)end+=title('各方意见及依据')+table(['顾问','优先方向','依据'],[21,26,53],x.opinions.map(o=>[E(o.role),E(o.choice),formal(o.reason)+refsOf(o.refs)]));
  if(x.history?.length>1)end+=title('决策修订记录')+x.history.map(h=>para('V'+E(h.revision)+'　'+formal(h.change)+'。','annotation')).join('');
  if(refs.length)end+=title('来源与引文')+refs.map((v,i)=>'<div class="source" data-ref="'+E(v.id)+'" id="ref-'+(i+1)+'">['+(i+1)+'] '+link(v)+(v.date?'　'+E(v.date):v.link?'　未标注发布日期':'　'+E(v.role))+'<br>'+E(v.quote||v.text)+'</div>').join('');
  body+=sheet('05　/　附录','合议意见及证据索引',end);
  return wrapper(body);
}
