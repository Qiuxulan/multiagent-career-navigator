import {esc as E, safeUrl} from './format.js';

function link(v){
  const href=safeUrl(v.link||v.url);
  return href?'<a href="'+E(href)+'" rel="noopener noreferrer" target="_blank">'+E(v.title||new URL(href).hostname)+'</a>':E(v.title);
}
const style='<style>'+".dossier{font:15px/1.78 system-ui,\"Microsoft YaHei\",sans-serif;max-width:46em;margin:auto;color:#383444;overflow-wrap:anywhere;background:transparent}\n.dossier .sheet{margin:0 0 2.7em;padding:1.4em 0 0;border-top:1px solid #eadfe9}\n.dossier .sheet:first-of-type{border-top:none;padding-top:0}\n.dossier h2,.dossier h3,.dossier p{margin:0 0 .85em;line-height:1.65}\n.dossier h2{font-size:1.58em;letter-spacing:.02em;font-weight:660}\n.dossier h3{font-size:1.07em;font-weight:650;margin-top:1.55em}\n.dossier .lead{font-size:1.12em;line-height:1.84}.dossier .sheet:first-of-type h2{font-size:1.82em}.dossier .sheet:first-of-type p{line-height:1.94}.dossier .sheet:nth-of-type(2) p{line-height:1.85}.dossier .sheet:first-of-type h3{margin-top:2em}\n.dossier .eyebrow,.dossier .annotation,.dossier .source{font-size:.88em;color:#695c72}\n.dossier .eyebrow{letter-spacing:.1em;margin:0 0 .55em;color:#925173}\n.dossier table{width:100%;font-size:.93em;line-height:1.6;border-collapse:collapse;margin:1em 0;table-layout:fixed}\n.dossier td,.dossier th{padding:.7em .5em;text-align:left;vertical-align:top;border-bottom:1px solid #e7dfe6}\n.dossier th{background:#faf4f8;color:#64495d}\n.dossier .quote{margin:1em 0 1.4em;border-left:2px solid #d4acc5;padding-left:1em}\n.dossier .source{margin:1.45em 0;line-height:1.76;scroll-margin-top:2em}.dossier .source:target{background:#fcf0f5}\n.dossier a{color:#865375;text-decoration:underline;text-underline-offset:3px}\n.dossier sup a{font-size:12px;text-decoration:none;padding:0 2px}\n.paper:has(.dossier) .export-cover,.paper:has(.dossier) .export-ribbon{display:none}\n.paper:has(.dossier){background:white;margin:auto;padding:3em 6%}\n@media(max-width:540px){.dossier{font-size:14px}.dossier table{font-size:13px}.dossier td,.dossier th{padding:.55em .3em}.dossier .sheet{margin-bottom:1.6em}}\n@media print{@page{size:A4;margin:17mm 18mm 19mm;@bottom-right{content:counter(page) \" / \" counter(pages);font-size:9pt}}\nbody.paper:has(.dossier),.paper:has(.dossier) .folio,.paper:has(.dossier) .export-content{background:white;padding:0;margin:0;box-shadow:none;max-width:none;border:0}\n.dossier{font-size:10.5pt;max-width:none}.dossier .sheet{break-before:page;margin:0;border:0;padding:0}.dossier .sheet:first-of-type{break-before:auto}.dossier tr,.dossier .source,.dossier p{break-inside:avoid}.dossier h3{break-after:avoid}.dossier thead{display:table-header-group}.dossier a{color:inherit}}"+'</style>';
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
export function dossier(report){
  if(report.edition?.problemDriven){
    const x=report.edition;
    let body=(x.checks.length?para(E(x.checks.join('。')),'annotation'):'');
    body+=(x.conclusions||[]).map(r=>para(E(r.text))).join('');
    const linked=new Set((x.conclusions||[]).flatMap(r=>r.refs||[]));
    const evidence=x.sources.filter(r=>linked.has(r.id));
    body+=title('本轮证据与范围')+(evidence.length?evidence.map(r=>para(link(r)+'<br>'+E(r.quote||r.text))).join(''):para('详细依据可在各顾问产物中查看。'));
    let output=sheet(x.issued||'','本次讨论结论',body);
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
