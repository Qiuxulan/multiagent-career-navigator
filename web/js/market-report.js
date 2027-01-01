import {esc as e, externalLink} from './format.js';

const css = '<style>'+
'.market-report{max-width:900px;margin:auto;padding:clamp(12px,3vw,32px);color:#263a4f;font:15px/1.82 "Microsoft YaHei",sans-serif;overflow-wrap:anywhere}'+
'.market-report h1{font-size:24px;line-height:1.45;margin:10px 0 22px}.market-report h2{font-size:18px;margin:30px 0 8px;padding-bottom:7px;border-bottom:1px solid #dce4ef}'+
'.market-report p{margin:8px 0 11px;line-height:1.8}.market-report section{padding:15px 0;border-bottom:1px solid #eef1f6;break-inside:avoid}'+
'.market-report .intro{background:#f0f5fc;border-radius:13px;padding:15px 19px}.market-report .muted,.market-report small{font-size:13px;color:#53677b}'+
'.market-report a,.market-report summary{color:#285a86;cursor:pointer}.market-report details{padding:6px 0;font-size:13px}.market-report blockquote{margin:10px 0;padding:9px 15px;border-left:2px solid #95b3cf;white-space:pre-wrap;background:#f8fafc;color:#334860}'+
'.market-report table{font-size:13px;width:100%;border-collapse:collapse;text-align:left;font-variant-numeric:tabular-nums}.market-report th,.market-report td{padding:7px 5px;border-bottom:1px solid #dfE7ef;text-align:left;vertical-align:top}'+
'.market-report .table-wrap{overflow-x:auto}.market-report .eyebrow{letter-spacing:.1em;color:#406589}.market-report .grade{font-size:13px;color:#355978;background:#eef4fa;border-radius:7px;padding:4px 8px;margin-right:8px}'+
'@media print{.market-report{font-size:11pt;padding:0}.market-report h2{break-after:avoid}.market-report section,.market-report tr{break-inside:avoid}.market-report .table-wrap{overflow:visible}}'+
'</style>';
const map=(xs,f)=>(xs||[]).map(f).join('');
const line=(l,x)=>x?'<p><strong>'+e(l)+'</strong>　'+e(x)+'</p>':'';
const note=x=>x?'<p class="muted">'+e(x)+'</p>':'';
const chapter=(l,x)=>x?'<h2>'+e(l)+'</h2>'+x:'';
const entry=(label,title,body)=>'<section><span class="grade">'+e(label)+'</span><strong>'+e(title)+'</strong>'+body+'</section>';
const quote=q=>q?'<blockquote>'+e(q)+'</blockquote>':'';
const fold=(title,body)=>body?'<details><summary>'+e(title)+'</summary>'+body+'</details>':'';
const table=(cols,rows)=>'<div class="table-wrap"><table><thead><tr>'+map(cols,x=>'<th>'+e(x)+'</th>')+'</tr></thead><tbody>'+
  map(rows,r=>'<tr>'+map(r,x=>'<td>'+e(x)+'</td>')+'</tr>')+'</tbody></table></div>';
const label=p=>p?.url?externalLink(p.url,p.title):e(p?.id+' · 给定原文');
const metadata=p=>p?.url?note((p.date?'文内或索引日期 '+p.date:'未核实发布日期')+'　·　检索于 '+p.accessed+'　·　'+p.host+'　·　'+(p.verification||'检索正文')):'';

function vacancies(doc,idx) {
  const kinds=['必需','优先','可选','职责','未提及'], n=doc.jobs.length;
  const rows=doc.matrix.map(m=>[m.name,...kinds.map(k=>(m.counts[k]||0)+'/'+n)]);
  const matrix=rows.length?table(['技能','必需','优先','任选','仅职责','未提及'],rows):'';
  const list=map(doc.jobs,j=>{
    const p=idx.get(j.id);
    const group=k=>Object.entries(j.skills).filter(([_,x])=>x.type===k).map(([skill])=>skill).join('、');
    return entry(j.status,j.id+'　'+j.company+' · '+j.name,
      note([j.city,j.batch,j.code,j.edu,j.days?'每周 '+j.days+' 天':'到岗待核对',j.validity,j.until].filter(Boolean).join('　·　'))+
      line('具体工作',j.duty)+line('岗位要求',j.require)+line('附加条件',j.extra)+
      line('必需',group('必需'))+line('优先',group('优先'))+line('任选组合',group('可选'))+line('职责提及',group('职责'))+
      (j.closure?line('下线凭证',j.closure.checked+' · '+j.closure.method+' · '+j.closure.quote):'')+
      line('资格冲突',j.conflicts.join('。'))+line('改判条件',j.checks.join('。'))+
      fold('核对技能、出勤与日期',map(Object.entries(j.skills),([k,x])=>line(k+' · '+x.type,x.quote))+line('到岗原文',j.attendance)+line('年级原文',j.grade_quote)+line('日期原文',j.date_quote))+
      label(p)+metadata(p));
  });
  return chapter('投递顺序',note('核对日 '+doc.asof+'　·　'+n+' 个不同岗位　·　'+doc.dated+' 个处于页面标示的申请期。实际受理以投递入口为准。')+
    map(doc.gaps,x=>line('覆盖不足',x))+list)+
    chapter('技能要求分布',matrix+note('分母为本轮核实的不同岗位。仅反映所选详情的可读正文，未提及不代表企业不看重。任选技能保留原文关系。'))+
    chapter('能力缺口与补证',map(doc.advice,x=>entry(x.refs.join('、'),x.name,line('当前依据',x.basis)+line('下一步',x.action))));
}

function industry(doc,idx) {
  const s=doc.survey;
  const survey=s?chapter('样本口径与复算',table(['时期','使用门店','样本门店','采用率'],s.periods.map((yr,i)=>[yr,s.counts[i],s.bases[i],s.rates[i]+'%']))+
    (s.comparable?line('百分点变化',s.points+' 个百分点')+line('相对变化',s.relative===null?'首期为零，无法计算':s.relative+'%')+
      note('百分点取两期采用率之差。相对变化以第一期采用率为分母。'):
      line('口径变化','样本或口径不一致，撤回原增长判断。'))+note('依据　'+s.refs.join('、'))):'';
  const registry=map(doc.registry,x=>{
    const p=idx.get(x.id);
    return entry(x.kind||'原文',x.id+'　'+x.publisher, line('事实范围',x.meaning)+note(x.scope)+
      (x.original?line('同源',x.original+' 的转述，不重复计数。'):'')+quote(x.quote)+label(p)+metadata(p));
  });
  const claims=map(doc.assessments,x=>entry(x.grade,x.topic,'<p>'+e(x.reason)+'</p>'+
    note('依据　'+x.refs.join('、')+(x.counter?.length?'　·　反例或限制　'+x.counter.join('、'):''))+
    fold('核对原句',map([...new Set(x.refs.concat(x.counter||[]))],id=>quote(id+'　'+(doc.registry.find(s=>s.id===id)?.quote||''))))));
  return (doc.revision?line('U1 · 本轮补充',doc.revision):'')+chapter('业务场景',line('应用场景',doc.mapping))+survey+chapter('判断核验',claims)+
    chapter('岗位与行动',line('工作影响',doc.impact)+line('改判条件',doc.change))+
    chapter('来源登记',note('共 '+doc.registry.length+' 份材料，按发布机构并排除已识别转载后有 '+doc.independent+' 组。相同发布者的页面不作为多方验证。')+registry);
}

export function marketReport(doc,opts={}) {
  const job=doc.code==='J01',idx=new Map(doc.sources.map(x=>[x.id,x])),t=doc.trace;
  return css+'<article class="market-report"><small class="eyebrow">'+(job?'职业匹配':'行业分析')+'　／　'+e(t.source_mode)+'　·　'+e(doc.checked)+'</small>'+
    (opts.isExport?'':'<h1>'+e(doc.title)+'</h1>')+'<p class="intro">'+e(doc.lead)+'</p>'+line('建议先做',doc.next)+
    chapter('本轮变更',map(doc.changes,x=>note(x)))+
    (doc.outlook?chapter('行业判断如何变化',line('初判',doc.outlook.before)+line(doc.outlook.effect,doc.outlook.reason)+
      line('建议',doc.outlook.advice)+note('正式依据　'+doc.outlook.refs.join('、')+'　·　采用的作者观点　'+(doc.outlook.opinions.join('、')||'无'))):'')+
    chapter('知乎行业讨论',map(doc.community,p=>entry(p.stance||'待核查',p.id+' · '+p.author,
      label(p)+note(p.date||'日期未提供')+note(p.relevance)+quote(p.quote||p.text))))+
    fold('查看用户条件和问题',quote(doc.statement))+
    (job?vacancies(doc,idx):industry(doc,idx))+
    chapter('核验记录',note(t.stop+'。进入筛选 '+t.candidates+' 份，产物保留 '+t.selected+' 份。')+
      map(t.excluded,x=>note(x))+
      fold('查看搜索和补查过程',map(t.queries,q=>line(q.retry?'补查':'检索',q.query)+note('返回 '+q.returned+'，候选 '+q.eligible+'　'+(q.error||'')+
        Object.entries(q.dropped||{}).map(([label,n])=>label+' '+n).join('　'))))+
      fold('核对选用材料',map(doc.sources,p=>'<strong>'+e(p.id)+'　'+label(p)+'</strong>'+metadata(p)+
        note(p.fingerprint?'摘录指纹　'+p.fingerprint:'')+(opts.isExport&&p.url?'':quote(p.text))))+
      fold('产物结构自检',map(doc.checks,([k,ok])=>line(ok?'已满足':'需补充',k))))+'</article>';
}
