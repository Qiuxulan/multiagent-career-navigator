/** Collaboration context panel, topbar status, and backend-aligned run metrics calculation. */
import {segmentsOf} from './thread.js';
import { ROLE_TO_AGENT, RUN_STATUS_LABELS } from './constants.js';
import { esc, prettyNumber } from './format.js';

/**
 * Compute run statistics preferring backend `run.metrics` (deterministic ground truth),
 * falling back cleanly to `run.calls` only while running before final metrics exist.
 * Never fabricates tokens for searches or missing usage.
 */
export function computeRunStats(run) {
  const calls = Array.isArray(run?.calls) ? run.calls : [];
  const modelCalls = calls.filter(c => !c?.tool);
  const searchCalls = calls.filter(c => Boolean(c?.tool));
  const m = run?.metrics && typeof run.metrics === 'object' ? run.metrics : null;

  let totalTokens = null;
  if (m && (typeof m.input === 'number' || typeof m.output === 'number')) {
    const sum = (Number(m.input) || 0) + (Number(m.output) || 0);
    if (sum > 0 || modelCalls.some(c => c.usage)) {
      totalTokens = sum;
    }
  } else {
    let seenUsage = false;
    let sum = 0;
    for (const c of modelCalls) {
      const u = c?.usage;
      if (!u || typeof u !== 'object') continue;
      if (typeof u.total_tokens === 'number') {
        seenUsage = true;
        sum += u.total_tokens;
      } else if (typeof u.prompt_tokens === 'number' || typeof u.completion_tokens === 'number') {
        seenUsage = true;
        sum += (Number(u.prompt_tokens) || 0) + (Number(u.completion_tokens) || 0);
      }
    }
    if (seenUsage) totalTokens = sum;
  }

  const seconds = m && typeof m.seconds === 'number' ? m.seconds : null;
  const searches = m && typeof m.searches === 'number' ? m.searches : searchCalls.length;
  const retries = m && typeof m.retries === 'number'
    ? m.retries
    : calls.filter(c => (c?.attempt || 1) > 1).length;
  const truncated = m && typeof m.truncated === 'number'
    ? m.truncated
    : calls.filter(c => c?.finish_reason === 'length').length;

  return {
    hasAny: Boolean(m || calls.length),
    modelCallCount: modelCalls.length,
    searchCount: searches,
    totalTokens,
    seconds,
    retries,
    truncated,
  };
}

const methodText={peer_probe:"顾问请求补查",joint_decision:'整合结论',peer_reply:'顾问接续',open_discussion:'发起讨论',user_feedback:'回应反馈',model_within_priority:'模型选择',delivery:'独立分析'};
const intentText={question:'答疑与试算',lookup:'补查依据',discussion:'多方讨论',explore:'备选比较',history:'回顾决策',horizon:'长期判断',time:'时间调整',ownership:'项目分工',direction:'方向调整',preference:'投递偏好',repository:'仓库核验'};
const routerText={llm:'模型分派',guarded:'模型建议经校验调整',rules:'规则分派',fallback:'模型结果不可用，规则接管'};

export function progressView(run) {
  const segments=segmentsOf(run);
  const log=[],seen=new Set(),all=segments.flatMap(s=>s.items);
  const receipts=new Map(segments.flatMap(s=>s.feedback||[]).map(r=>[r.id,r]));
  const eventView=(v,goal)=>{
    if(!v||seen.has(v.id))return '';
    seen.add(v.id);
    const route=v.routing||{};
    const mode = route.mode==='rules' && route.enabled && !route.eligible
      ? '明确指令 · 规则直达' : routerText[route.mode];
    const cost = route.tokens ? route.tokens+' Token · '+Number(route.seconds||0).toFixed(2)+' 秒' : '';
    const owner = route.owner && !v.target ? route.owner : '';
    const details=[v.source,v.target?'@'+v.target:'',intentText[v.kind],mode,owner,cost,v.adopted_by?.length?'用于正式决策':v.status].filter(Boolean);
    return '<li class="progress-event"><b>'+esc(details.join(' · '))+'</b>'+
      (v.text&&v.text!==goal?'<p>'+esc(v.text)+'</p>':'')+'</li>';
  };
  let handoffs=0,rounds=0;
  segments.forEach((seg,i)=>{
    let prev=null;
    log.push('<li class="progress-section"><span>第 '+(i+1)+' 段 · '+(i?'继续讨论':'初次讨论')+'</span><p>'+esc(seg.goal||'')+'</p></li>');
    for(const t of seg.items){
      const a=t.artifact||{}, m=t.metrics?.actor||{}, trace=a.search_trace||{};
      if(!t.receipt_only){
        const who=a.council?'四方合议':t.speaker||t.role;
        if(prev!==who)rounds++;
        if(prev&&prev!==who&&who!=='四方合议'&&prev!=='四方合议')handoffs++;
        prev=who;
      }
      const ev=receipts.get(a.event||t.dispatch?.event);
      const divider=eventView(ev,seg.goal);
      if(divider)log.push(divider);
      const who=a.council?'四方合议':t.speaker||t.role;
      const name=t.receipt_only?who+' · 回执':who;
      const meta=[methodText[t.selection?.method],t.initial_next_dispatch?'调整了转交':''];
      const n=m.searches??trace.queries?.length;
      if(n){
        const failures=trace.queries?.filter(q=>q.error).length||0;
        meta.push('联网 '+n+' 次');
        if(trace.queries?.some(q=>q.fallback))meta.push('使用公开职业词补搜');
        if(failures)meta.push(failures+' 次失败');
        if(Number.isInteger(trace.selected))meta.push('筛入 '+trace.selected+' 页');
        if(Number.isInteger(trace.supported_sources))meta.push('原文支持 '+trace.supported_sources+' 页');
      }else if(n===0)meta.push(t.personal?'读取本机材料':'未发起新搜索');
      if(typeof m.seconds==='number')meta.push(prettyNumber(m.seconds)+' s');
      const why=t.selection?.reason||t.dispatch?.reason;
      const text=a.speaker_text||t.chat_text||t.message?.summary||t.answer||'';
      const queries=(trace.queries||[]).map(q=>'<small>'+esc(q.query)+' · '+(q.error?'请求失败':esc(q.eligible??'—')+' 页符合条件')+'</small>').join('');
      log.push('<li data-agent="'+esc(ROLE_TO_AGENT[t.role]||'')+'"><div class="timeline-role"><span>'+esc(name)+'</span><span class="section-count">步骤 '+esc(t.turn)+'</span></div>'+
        (why?'<small>'+esc(why)+'</small>':'')+'<p>'+esc(text)+'</p><small>'+esc(meta.filter(Boolean).join(' · '))+'</small>'+
        (t.answer&&t.answer!==text?'<details><summary>查看本步工作记录</summary><div class="step-copy">'+esc(t.answer)+'</div></details>':'')+
        (queries?'<details><summary>查看检索词</summary>'+queries+'</details>':'')+'</li>');
    }
  });
  for(const v of receipts.values())if(!seen.has(v.id))log.push(eventView(v,run.goal));
  return {log,rounds,handoffs,count:all.length};
}

export function createPanelController({
  topbarTitleEl,
  topbarStatusEl,
  runStatusEl,
  currentTaskEl,
  turnCountEl,
  timelineEl,
  statsEl,
  callCountEl,
  tokenCountEl,
  durationCountEl,
  retryCountEl,
  maxTurnsEl,
  budgetNoteEl,
}) {
  function setRoleBudgetHint(selectedRole) {
    if (selectedRole) {
      budgetNoteEl.textContent = `当前为单角色模式（${selectedRole}），实际只执行 1 轮独立交付。`;
    } else {
      budgetNoteEl.textContent = '按交付进度结束。同一顾问连续处理的步骤合并为一轮。达到上限后，可在原对话中继续。';
    }
  }

  function reset() {
    topbarTitleEl.textContent = '生涯讨论室';
    topbarTitleEl.title = '生涯讨论室';
    topbarStatusEl.textContent = RUN_STATUS_LABELS.idle;
    topbarStatusEl.dataset.status = 'idle';
    runStatusEl.textContent = '等待一个好问题';
    currentTaskEl.textContent = '你的背景、目标与选择条件。';
    turnCountEl.textContent = '0 轮';
    timelineEl.innerHTML = '<li class="timeline-empty">开始后，在这里查看四位顾问之间的任务转交。</li>';
    statsEl.hidden = true;
  }

  function render(run) {
    if (!run) {
      reset();
      return;
    }

    const status = run.status || 'idle';
    const label = RUN_STATUS_LABELS[status] || status;
    const goal = run.goal || '生涯讨论室';

    topbarTitleEl.textContent = goal;
    topbarTitleEl.title = goal;
    topbarStatusEl.textContent = status === 'running' && run.turns?.length
      ? `${label} · 第 ${run.turns.at(-1)?.discussion_turn || run.turns.length} 轮`
      : label;
    topbarStatusEl.dataset.status = status;

    runStatusEl.textContent = label;
    const careerSummary = run.report?.sections?.find(s => s.agent === 'career')?.summary;
    currentTaskEl.textContent = run.active_task || careerSummary || goal;

    const {log:itemsHtml,rounds,handoffs,count}=progressView(run);
    turnCountEl.textContent=run.mode==='single'?count+' 步 · 单角色':
      rounds+' 轮 · '+handoffs+' 次转交 · '+count+' 步';
    if (status === 'running' && run.active_role) {
      const activeAgent = ROLE_TO_AGENT[run.active_role] || '';
      itemsHtml.push(
        `<li class="timeline-active" data-agent="${esc(activeAgent)}"><div class="timeline-role"><span>${esc(run.active_role)}</span><span class="section-count">进行中</span></div><small>${esc(run.active_task || '正在分析…')}</small></li>`
      );
    }

    timelineEl.innerHTML = itemsHtml.length
      ? itemsHtml.join('')
      : `<li class="timeline-empty">${status === 'stopped' ? '已在首轮完成前停止。' : '角色正在处理第一个任务。'}</li>`;

    const stats = computeRunStats(run);
    statsEl.hidden = !stats.hasAny;
    if (stats.hasAny) {
      callCountEl.textContent = `${stats.modelCallCount} / ${stats.searchCount}`;
      tokenCountEl.textContent = stats.totalTokens === null ? '—' : stats.totalTokens.toLocaleString('zh-CN');
      durationCountEl.textContent = stats.seconds === null ? '—' : `${prettyNumber(stats.seconds)} s`;
      retryCountEl.textContent = `${stats.retries} / ${stats.truncated}`;
    }
  }

  return {
    render,
    reset,
    setRoleBudgetHint,
    getMaxTurns: () => Number(maxTurnsEl.value) || 20,
  };
}
