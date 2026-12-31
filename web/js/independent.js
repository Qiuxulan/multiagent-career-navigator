import {marketReport} from './market-report.js';
import {esc as e, externalLink} from './format.js';

const style = `<style>
.solo-doc {max-width:820px;margin:auto;padding:clamp(12px,3vw,30px);font:15px/1.85 "Microsoft YaHei",sans-serif;color:#283945;overflow-wrap:anywhere}
.solo-doc h1 {font-size:24px;line-height:1.45;margin:8px 0 14px;color:#27374b}
.solo-doc h2 {margin:32px 0 8px;font-size:18px;color:#2e4766;border-bottom:1px solid #dce2e9;padding-bottom:8px}
.solo-doc strong {font-weight:600}
.solo-doc small,.solo-doc .note {font-size:13px;color:#53657a}
.solo-doc p {margin:6px 0 11px;line-height:1.8}
.solo-doc .entry {padding:13px 0;break-inside:avoid;border-bottom:1px solid #eef0f3}
.solo-doc .lead {background:#f2f6fa;padding:14px 18px;border-radius:12px;margin:12px 0 16px;color:#253e59}
.solo-doc .stamp {color:#365a80;font-size:12px;letter-spacing:.07em}
.solo-doc details {padding:9px 0;font-size:13px}
.solo-doc summary {cursor:pointer;color:#365a80;line-height:1.65}
.solo-doc blockquote {white-space:pre-wrap;border-left:2px solid #a9c2de;background:#f6f8fb;padding:10px 16px;margin:10px 0;line-height:1.7;color:#40536d}
.solo-doc a {color:#365a80;text-decoration:underline;text-underline-offset:3px}
.solo-doc .minutes {font-size:13px;font-variant-numeric:tabular-nums;color:#375778}
.solo-doc .anchor {scroll-margin:24px}
.solo-doc .anchor:target {background:#edf5ff}
@media print {.solo-doc {font-size:11pt;padding:0}.solo-doc h2 {break-after:avoid}.solo-doc details {break-inside:avoid}}
</style>`;
const mins = n => n%60 ? (Math.floor(n/60) ? Math.floor(n/60)+' 小时 ' : '')+(n%60)+' 分钟' : n/60+' 小时';
const arr = v => Array.isArray(v) ? v : [];
const series = (rows,fn) => arr(rows).map(fn).join('');
const note = v => v ? '<p class="note">'+e(v)+'</p>' : '';
const part = (title,body) => body ? '<h2>'+e(title)+'</h2>'+body : '';
const line = (title,text) => text ? '<p><strong>'+e(title)+'</strong>　'+e(text)+'</p>' : '';
const item = (title,body) => '<section class="entry"><strong>'+e(title)+'</strong>'+body+'</section>';
const split = m => '<div class="minutes">'+series(m,(v,i)=>['阅读','实现','测试','整理'][i]+' '+mins(v)+(i<3?' · ':''))
  +'</div>';

export function renderIndependent(d,{isExport=false}={}) {
  if (['J01','I01'].includes(d.code)) return marketReport(d,{isExport});
  const p = d.code==='P01', ev=d.evidence, index = new Map([...ev.rows,...ev.calculations].map(x=>[x.id,x]));
  function refs(row) {
    const keys = arr(row.refs).filter(id=>index.has(id));
    if(!keys.length)return '';
    if(isExport)return note('依据　'+keys.join('、'));
    return '<details><summary>核对依据　'+keys.map(e).join(' · ')+'</summary>'+
      series(keys,id=>{
        const x=index.get(id);
        return '<strong>'+e(id)+'　'+e(x.location||x.title)+'</strong><blockquote>'+e(x.quote||x.result)+'</blockquote>';
      })+'</details>';
  }
  const intro = '<div class="stamp">'+(p?'个人分析　／　经历核验':'学习规划　／　作品交付')+'</div>'+
    (isExport?'':'<h1>'+e(d.title)+'</h1>')+
    '<strong>'+e(d.target)+'</strong><p class="lead">'+e(d.lead)+'</p>'+refs(d)+
    line('先做这一步',d.next)+series(d.changes,s=>note(s));
  const computed=part('复算依据',series(ev.calculations,x=>item(x.id+'　'+x.title,
    line('复算结果',x.result)+note(x.method)+refs(x))));
  let main='';
  if(p){
    main=part('项目核验',series(d.projects,x=>item(x.name,
      line('问题',x.context)+line('实现',x.work)+line('可核对的结果',x.outcome)+refs(x))))+computed+
      part('能力与分工',series(d.skills,x=>item(x.name+'　·　'+x.level,
        '<p>'+e(x.basis)+'</p>'+line('验证方法',x.test)+refs(x))))+
      part('简历建议',series(d.resume,x=>item(x.scope,'<blockquote>'+e(x.text)+'</blockquote>'+note(x.boundary)+refs(x))))+
      part('面试演示',series(d.interview,x=>item(x.question,'<p>'+e(x.demo)+'</p>'+refs(x))));
  }else{
    const names=new Map(d.tasks.map(x=>[x.id,x.name]));
    const b=d.budget;
    const links=series(d.resources,x=>'<section class="entry">'+externalLink(x.url,x.title||x.chapter)+
      line(x.chapter,x.use)+note('费用依据　'+(x.fee||'未核实'))+note(x.prereq)+note(x.alternative)+
      '<details><summary>查看网页原文</summary><blockquote>'+e(x.quote)+'</blockquote></details></section>');
    main=part('目标作品',line('交付范围',d.project)+series(ev.notes,v=>line('开始前确认',v))+line('主要风险',d.risk)+line('调整条件',d.switch))+
      part('起点诊断',series(d.skills,x=>item(x.name+'　·　'+x.state,
        note(x.why)+line('短测',x.diagnose)+line('未通过时',x.fail)+refs(x))))+computed+
      part('每周安排',line('时间预算',b.weeks+' 周 × 每周 '+b.weekly+' 小时。其中每周机动 '+mins(b.reserve_minutes)+'。')+
        note(['weeks','weekly','reserve'].filter(k=>!b.confirmed.includes(k)).map(k=>({weekly:'周时数',weeks:'周期',reserve:'机动时间'}[k])+'为试算值。').join(''))+
        split(d.components)+note(d.timeboxed?'分项表示可投入的时间上限。若超时，先删减扩展内容，保留核心验证。':'按剩余工作量排期。')+
        series(d.schedule,w=>item('第 '+w.week+' 周　·　工作 '+mins(w.work)+'　机动 '+mins(w.slack),
          series(w.parts,v=>line(v.id+'　'+names.get(v.id),mins(v.minutes)))+
          note(w.parts.length?'':'可用于补练或返工。'))))+
      part('交付与验收',note('以下是目标和检查办法。实际完成情况以提交作品后的复验记录为准。')+
        series(d.tasks,x=>item(x.id+'　'+x.name,split(x.minutes)+note(x.basis)+
          line('先完成',arr(x.needs).join('、'))+line('提交',x.output)+line('通过条件',x.gate)+
          line('未通过时',x.fail)+refs(x))))+
      part('延期与取舍',series(d.deferred,x=>'<p>'+e(x)+'</p>'))+
      part('资源与费用',line('本地练习','从'+arr(d.local).join('、')+'开始，沿用现有环境核对基线。'+
        (d.free?'必需新增支出为 0 元。':'')+'外链供选读，若要求付费或注册可直接跳过。')+links+series(d.warnings,s=>note(s)))+
      part('作品复验',series(d.reviews,r=>item(r.task+'　'+r.verdict,line('依据',r.reason)+line('下一步',r.next)+note(r.ref))));
  }
  return style+'<article class="solo-doc">'+intro+main+
    part('材料索引',note('目录发现 '+ev.stats.discovered+' 份，索引 '+ev.stats.indexed+' 份，本次选取 '+ev.stats.selected+' 份。')+
      (p?series(ev.notes,v=>note(v)):'')+series(ev.rows,x=>isExport ? note(x.id+'　'+x.location+(x.fingerprint?'　·　'+x.fingerprint:'')) :
        '<details><summary>'+e(x.id)+'　'+e(x.location)+'</summary><blockquote>'+e(x.quote)+'</blockquote></details>'))+
    part('交付自检',note('仅核对产物结构与可计算约束。材料可信度和作品完成度需另行核验。')+
      series(d.checks,([name,ok])=>line(ok?'符合':'需补充',name)))+'</article>';
}
