/** Chat message stream renderer with in-place turn reconciliation, evidence drawers, and revision clarity. */
import {stageNotice} from './dossier.js';
import {transcript} from './thread.js';
import {
  INTENT_LABELS,
  RECOVERY_LABELS,
  ROLE_TO_AGENT,
  RUN_STATUS_DETAILS,
  RUN_STATUS_LABELS,
  TERMINAL_STATUSES,
  TURN_STATUS_LABELS,
  iconSvg,
} from './constants.js';
import { esc, externalLink, markdown, prettyNumber, safeUrl } from './format.js';

/** Deterministic snapshot key per turn so unchanged turns keep DOM/open state while revised turns re-render in place. */
export function turnSignature(turn) {
  if (!turn || typeof turn !== 'object') return '';
  const findingsSig = (turn.artifact?.findings || []).map(f => [f.id, f.state, f.replaced_by, f.statement]);
  return JSON.stringify([
    turn.turn,
    turn.discussion_turn,
    turn.previousSteps?.map(turnSignature),
    turn.role,
    turn.answer,
    turn.chat_text,
    turn.speaker,
    turn.artifact?.council?.opinions,
    turn.artifact?.peer_review?.decisions,
    turn.delivery_error,
    turn.next_role,
    turn.task,
    turn.reason,
    turn.next_dispatch?.id,
    turn.initial_next_dispatch?.id,
    turn.initial_next_dispatch?.role,
    turn.message,
    turn.metrics,
    findingsSig,
  ]);
}

function buildSearchEvidence(artifact) {
  const trace = artifact?.search_trace;
  if (!trace) return null;

  const wrap = document.createElement('div');
  wrap.className = 'sub-block';

  const heading = document.createElement('p');
  heading.className = 'sub-block-title';
  const qCount = Array.isArray(trace.queries) ? trace.queries.length : 0;
  heading.textContent = `定向检索依据 · ${qCount} 次查询，${trace.selected ?? 0} 份正文，${trace.verified_sources ?? 0} 页有匹配引文`;
  wrap.append(heading);

  const meta = document.createElement('p');
  meta.textContent = `${(trace.products || []).join('、')} · ${trace.stop || ''}`;
  wrap.append(meta);

  for (const q of trace.queries || []) {
    const box = document.createElement('div');
    box.className = 'evidence-item';
    const title = document.createElement('strong');
    title.textContent = `${q.product || ''} ${q.group || ''}${q.retry ? '（补查）' : ''}`.trim();
    const queryP = document.createElement('p');
    queryP.textContent = q.query || '';
    const stat = document.createElement('small');
    const dropped = q.dropped || {};
    stat.textContent = q.error || `候选 ${q.returned ?? 0} · 通过初筛 ${q.eligible ?? 0} · 去重 ${dropped.duplicate || 0} · 域外丢弃 ${dropped.offsite || 0}`;
    box.append(title, queryP, stat);
    wrap.append(box);
  }

  for (const f of artifact.findings || []) {
    if (!f.quote) continue;
    const box = document.createElement('div');
    box.className = 'evidence-item';
    if (f.state === 'superseded') box.classList.add('superseded-item');
    const title = document.createElement('strong');
    const stateLabel = f.state === 'supported' ? '原文匹配' : f.state === 'superseded' ? '已被后续替代' : '待核判断';
    title.textContent = `${f.product || ''} ${(f.evidence_refs || []).join('、')} · ${stateLabel}`.trim();
    const stmt = document.createElement('p');
    stmt.textContent = f.statement || '';
    if (f.state === 'superseded') stmt.className = 'claim-struck';
    const quote = document.createElement('blockquote');
    quote.textContent = f.quote;
    box.append(title, stmt, quote);
    if (f.replaced_by) {
      const rep = document.createElement('small');
      rep.textContent = `已由 ${f.replaced_by} 替代`;
      box.append(rep);
    }
    wrap.append(box);
  }

  for (const gap of artifact.unresolved || []) {
    const p = document.createElement('p');
    p.textContent = `待核实 · ${gap}`;
    wrap.append(p);
  }

  return wrap;
}

function buildPersonalEvidence(personal) {
  if (!personal?.trace) return null;

  const wrap = document.createElement('div');
  wrap.className = 'sub-block';

  const heading = document.createElement('p');
  heading.className = 'sub-block-title';
  heading.textContent = '个人材料原句与本机检索过程（仅本地展示，不进入综合导出报告）';
  wrap.append(heading);

  const trace = personal.trace;
  const stats = trace.index_stats || {};
  const summaryP = document.createElement('p');
  summaryP.textContent = [
    trace.phase === 'overview' ? '材料概览' : '定向深读',
    trace.local_hits !== undefined ? `本轮选用 ${trace.local_hits} 段` : '',
    trace.evidence_chars !== undefined ? `${trace.evidence_chars} 字符` : '',
    stats.discovered !== undefined ? `已索引 ${stats.indexed} / ${stats.discovered} 份` : '',
    trace.opened?.length ? `新增解析 ${trace.opened.length} 份` : '',
    trace.supplemental ? '已补查' : '',
    trace.supplement_failed ? '补查失败，保留首轮结果' : '',
    trace.quotes_restored ? `恢复原文 ${trace.quotes_restored} 条` : '',
    trace.candidate_count ? `候选 ${trace.candidate_count} 条，保留 ${trace.selected_count} 条` : '',
    trace.plan_failed ? '检索规划失败，已用原问题检索' : '',
    trace.generation_failed ? '画像生成未完成，保留已有判断' : '',
    stats.limited ? '部分文件超出读取预算' : '',
    stats.error_count ? `读取异常 ${stats.error_count} 项` : '',
  ].filter(Boolean).join(' · ');
  wrap.append(summaryP);

  const sources = Array.isArray(personal.sources) ? personal.sources : [];
  const claims = Array.isArray(personal.claims) ? personal.claims : [];

  claims.forEach((c, idx) => {
    const source = sources.find(s => s.id === c.source);
    const box = document.createElement('div');
    box.className = 'evidence-item';
    if (c.status === 'superseded' || c.status === 'stale') box.classList.add('superseded-item');

    const title = document.createElement('strong');
    title.textContent = [`依据 ${idx + 1}`, c.provenance, c.fact].filter(Boolean).join(' · ');
    box.append(title);

    if (c.quote) {
      const quote = document.createElement('blockquote');
      quote.textContent = c.quote;
      box.append(quote);
    }

    if (c.line_start) {
      const line = document.createElement('small');
      line.textContent = `引文位置 ${c.line_start}–${c.line_end}`;
      box.append(line);
    }

    if (source?.csv_stats) {
      const m = source.csv_stats;
      const csv = document.createElement('small');
      csv.textContent = m.error || [
        `全表 ${m.rows} 条记录（不含表头）`,
        ...(m.numeric_columns || []).map(col =>
          `${col.column} 均值 ${col.mean}（有效 ${col.numeric} 条）${col.rank_1_to_10 !== undefined ? `，前十 ${col.rank_1_to_10} 条` : ''}`
        ),
      ].join(' · ');
      box.append(csv);
    }

    const loc = document.createElement('small');
    if (source) {
      const pathStr = source.display_path || source.path || '';
      const unit = pathStr.endsWith('.docx') ? ' 段' : pathStr.endsWith('.ipynb') ? ' 提取文本行' : ' 行';
      const pagePart = source.page ? ` · 第 ${source.page} 页` : '';
      const spanPart = source.start ? ` · ${source.start}–${source.end}${unit}` : '';
      const revPart = source.revision ? ` · 版本 ${String(source.revision).slice(0, 12)}` : '';
      loc.textContent = `${pathStr}${pagePart}${spanPart}${revPart}`;
    } else {
      loc.textContent = '来源待查';
    }
    box.append(loc);

    const cleanHref = safeUrl(source?.url);
    if (cleanHref) {
      const link = document.createElement('a');
      link.href = cleanHref;
      link.textContent = '查看原文 ↗';
      link.target = '_blank';
      link.rel = 'noopener noreferrer';
      const linkWrap = document.createElement('small');
      linkWrap.append(link);
      box.append(linkWrap);
    }

    wrap.append(box);
  });

  for (const paper of personal.papers || []) {
    const p = document.createElement('p');
    p.textContent = `论文作者顺序 · ${(paper.authors || []).map((name, i) => `${i + 1}. ${name}`).join('；')}`;
    wrap.append(p);
  }

  if (personal.gaps?.length) {
    const p = document.createElement('p');
    p.textContent = `判断边界 · ${personal.gaps.join('；')}`;
    wrap.append(p);
  }

  return wrap;
}

function buildSupersededHistory(artifact) {
  const retired = (artifact?.findings || []).filter(f => f?.state === 'superseded');
  if (!retired.length) return null;

  const wrap = document.createElement('div');
  wrap.className = 'sub-block';

  const title = document.createElement('p');
  title.className = 'sub-block-title';
  title.textContent = `已撤回 / 被替代的旧判断（${retired.length} 条，保留历史供追溯，不计入最终报告）`;
  wrap.append(title);

  for (const f of retired) {
    const box = document.createElement('div');
    box.className = 'evidence-item superseded-item';
    const stmt = document.createElement('p');
    stmt.className = 'claim-struck';
    stmt.textContent = `${f.id ? `[${f.id}] ` : ''}${f.statement || ''}`;
    const note = document.createElement('small');
    note.textContent = f.replaced_by ? `已被更新判断 ${f.replaced_by} 替代` : '已被后续核查替代';
    box.append(stmt, note);
    wrap.append(box);
  }

  return wrap;
}

function buildCoordinationDrawer(turn) {
  const hasDispatch = Boolean(turn.dispatch);
  const hasInitial = Boolean(turn.initial_next_dispatch);
  const hasNext = Boolean(turn.next_role || turn.next_dispatch);
  const proposals = Array.isArray(turn.message?.review_requests) ? turn.message.review_requests : [];

  if (!hasDispatch && !hasInitial && !hasNext && !proposals.length) return null;

  const drawer = document.createElement('details');
  drawer.className = 'turn-drawer';

  const summary = document.createElement('summary');
  if (hasNext && turn.role === turn.next_role) {
    summary.textContent = '继续核对 · 同一顾问处理';
  } else if (hasNext) {
    summary.textContent = `协作与转交 · 实际交给 ${turn.next_role || turn.next_dispatch?.role}${hasInitial ? '（已修订转交）' : ''}`;
  } else if (hasInitial) {
    summary.textContent = '协作与转交 · 原定后续任务已取消 / 结束';
  } else {
    summary.textContent = '协作与调度依据';
  }
  summary.textContent='协作与调整 · '+summary.textContent.replace(/^协作与转交 · /,'');
  drawer.append(summary);

  if (hasDispatch) {
    const box = document.createElement('div');
    box.className = 'handoff-box';
    const h = document.createElement('strong');
    h.textContent = '为什么安排这一轮（实际派单）';
    const p1 = document.createElement('p');
    p1.textContent = `原因 · ${turn.dispatch.reason || '—'}`;
    const p2 = document.createElement('p');
    p2.textContent = `本轮任务 · ${turn.dispatch.question || '—'}`;
    const p3 = document.createElement('p');
    p3.textContent = `期望交付 · ${turn.dispatch.expected_output || '—'}`;
    box.append(h, p1, p2, p3);
    drawer.append(box);
  }

  const delta = turn.evidence_delta;
  if (delta) {
    const box = document.createElement('div');
    box.className = 'handoff-box';
    const heading = document.createElement('strong');
    heading.textContent = '本轮核验与修订';
    box.append(heading);
    const line = (text) => {
      const p = document.createElement('p');
      p.textContent = text;
      box.append(p);
    };
    const board = turn.artifact?.capability_snapshot;
    if (board && Object.keys(board).length) {
      const title = document.createElement('strong');
      title.textContent = '共享能力证据表 · 本轮快照';
      box.append(title);
      for (const [skill, columns] of Object.entries(board)) {
        line(skill + '　' + Object.entries(columns).map(([role, refs]) =>
          role + ' ' + refs.join('、')).join(' ｜ '));
      }
      line('材料和测试定义只能证明对应内容，个人分工需另核。');
      for (const ref of turn.artifact.ownership_blocks || []) line('归属越界已隔离 · ' + ref);
      for (const gap of turn.artifact.decision_gaps || []) line('待复核 · ' + gap);
    }
    const peer = turn.artifact?.peer_review;
    if (peer?.mode === 'C') {
      const words={SUPPORT:'支持', QUALIFY:'需限定', NEED_EVIDENCE:'需补查', CHALLENGE:'质疑', ABSTAIN:'保留意见', INCOMPLETE:'审查未完成'};
      for (const r of peer.decisions || []) {
        line(r.reviewer+' · '+r.dimension+' · '+r.id+' · '+(words[r.verdict] || r.verdict)+(r.reused?'（依据未变，沿用）':'')+'　'+r.reason);
      }
    }
    if (peer) line(`顾问复核了 ${peer.inspected.length} 条判断，提出 ${peer.raised.length} 项质疑`);
    if (turn.selection?.available) line("可选任务 · " + turn.selection.available.join("、"));
    if (turn.selection?.reason) line("选择依据 · " + turn.selection.reason);
    for (const issue of delta.issues || []) {
      line(issue.id + "　" + issue.origins.join("、") + " 质疑 " + issue.target + "　" + issue.reason);
      if (issue.result) line("处理 · " + (issue.decision || issue.status) + " → " + issue.result);
    }
    if (delta.raised?.length) line('新增核查 · ' + delta.raised.join('、'));
    if (delta.closed?.length) line('已处理 · ' + delta.closed.join('、') + '　' + (turn.artifact?.verdict || ''));
    if (delta.open?.length) line('等待核查 · ' + delta.open.join('、'));
    for (const claim of delta.claims || []) {
      line(claim.id + '　' + (claim.leaves?.length ? '可追溯至 ' + claim.leaves.map(id => id.replace(/^calc:/, '工时表 ').replace(/^plan:/, '计划定义 ')).join('、') : '尚无直接原文或计算记录'));
    }
    drawer.append(box);
  }

  if (proposals.length) {
    const box = document.createElement('div');
    box.className = 'handoff-box';
    const h = document.createElement('strong');
    h.textContent = '本轮提出的复核提议（仅作调度参考，不等于已执行派单）';
    box.append(h);
    for (const req of proposals) {
      const p = document.createElement('p');
      p.innerHTML = `<span class="proposal-tag">提议 · ${esc(req.role)}</span>${esc(req.question)} <small>（影响：${esc(req.impact)}${req.refs?.length ? ` · 依据 ${esc(req.refs.join('、'))}` : ''}）</small>`;
      box.append(p);
    }
    drawer.append(box);
  }

  if (hasInitial || hasNext) {
    const box = document.createElement('div');
    box.className = 'handoff-box';
    const h = document.createElement('strong');
    h.textContent = hasInitial ? '后续转交（已按实际执行校正）' : '后续转交（实际下一棒）';
    box.append(h);

    if (hasInitial) {
      const orig = turn.initial_next_dispatch;
      const oldP = document.createElement('p');
      oldP.className = 'handoff-revised';
      oldP.textContent = `原计划交给 ${orig.role || '未知角色'} · ${orig.question || ''}`;
      box.append(oldP);
    }

    if (hasNext) {
      const role = turn.next_role || turn.next_dispatch?.role || '';
      const task = turn.task || turn.next_dispatch?.question || '';
      const reason = turn.reason || turn.next_dispatch?.reason || '';
      const actualP = document.createElement('p');
      actualP.textContent = `${role === turn.role ? '继续由' : '最终转交'} ${role}${task ? ` · ${task}` : ''}`;
      box.append(actualP);
      if (reason) {
        const reasonP = document.createElement('p');
        reasonP.textContent = `转交依据 · ${reason}`;
        box.append(reasonP);
      }
    } else if (hasInitial) {
      const endedP = document.createElement('p');
      endedP.textContent = '最终未再发起后续转交（讨论在此轮结束）。';
      box.append(endedP);
    }

    drawer.append(box);
  }

  return drawer;
}

function buildDevDrawer(turn) {
  const debug = document.createElement('details');
  debug.className = 'turn-drawer dev-info';
  const m = turn.message;
  const actor = turn.metrics?.actor;
  const dispatch = turn.metrics?.dispatch;

  const summary = document.createElement('summary');
  const parts = [`开发者 · ${m?.intent || turn.dispatch?.intent || 'single'}`];
  if (actor) {
    const tok = (actor.input || 0) + (actor.output || 0) + (dispatch?.input || 0) + (dispatch?.output || 0);
    const sec = (actor.seconds || 0) + (dispatch?.seconds || 0);
    parts.push(`${prettyNumber(tok)} Token`);
    parts.push(`${prettyNumber(sec)} s`);
  }
  const cost=turn.metrics;
  const calls=[cost?.actor,cost?.dispatch].filter(Boolean);
  const tokens=calls.reduce((s,c)=>s+(c.input||0)+(c.output||0),0);
  const seconds=calls.reduce((s,c)=>s+(c.seconds||0),0);
  summary.textContent = calls.length?'运行明细 · '+tokens.toLocaleString()+' Token · '+seconds.toFixed(1)+' 秒 · 原始 JSON':parts.join(' · ');

  const pre = document.createElement('pre');
  debug.addEventListener('toggle', () => {
    if (debug.open && !pre.textContent) {
      pre.textContent = JSON.stringify(
        {
          message: m || null,
          dispatch: turn.dispatch || null,
          initial_next_dispatch: turn.initial_next_dispatch || null,
          next_dispatch: turn.next_dispatch || null,
          metrics: turn.metrics || null,
          evidence: turn.evidence_delta || null,
          peer: turn.artifact?.peer_review || null,
          search: turn.artifact?.search_trace || null,
          delivery_error: turn.delivery_error || null,
        },
        null,
        2
      );
    }
  });

  debug.append(summary, pre);
  return debug;
}

function renderUserNode(text, key) {
  const article = document.createElement('article');
  article.className = 'message user';
  article.dataset.msgKey = key;

  const head = document.createElement('div');
  head.className = 'message-heading';
  head.innerHTML = `<span class="message-role-name">你</span><span class="avatar">${iconSvg('你', 'icon icon-sm')}</span>`;

  const body = document.createElement('div');
  body.className = 'message-body';
  body.innerHTML = markdown(text);

  article.append(head, body);
  return article;
}

function renderAdvisorNode(turn, key, { onOpenTurnMessage }) {
  const role = turn.speaker || turn.role || '顾问';
  const m = turn.message || null;
  const agent = turn.artifact?.council ? 'group' : m?.agent || ROLE_TO_AGENT[role] || '';
  const hasSuperseded = Boolean(
    turn.artifact?.findings?.some(f => f?.state === 'superseded') ||
    turn.personal?.claims?.some(c => c?.status === 'superseded')
  );

  const article = document.createElement('article');
  article.className = 'message';
  article.dataset.msgKey = key;
  if (agent) article.dataset.agent = agent;
  if (turn.requestId) article.dataset.request=turn.requestId;
  if (turn.turn) article.dataset.turn = String(turn.turn);
  article.dataset.signature = turnSignature(turn);

  const head = document.createElement('div');
  head.className = 'message-heading';
  const intentKey = m?.intent || turn.dispatch?.intent || '';
  const intentLabel = turn.artifact?.council ? '共同建议' : INTENT_LABELS[intentKey] || '';

  head.innerHTML =
    `<span class="avatar">${iconSvg(agent || role, 'icon icon-sm')}</span>` +
    `<span class="message-role-name">${esc(role)}</span>` +
    (turn.turn ? `<span class="turn-badge">第 ${esc(turn.discussion_turn || turn.turn)} 轮</span>` : '') +
    (intentLabel ? `<span class="intent-badge">${esc(intentLabel)}</span>` : '') +
    (hasSuperseded ? '<span class="superseded-pill">含已修订旧判断</span>' : '') +
    (turn.delivery_error ? '<span class="superseded-pill">格式降级 · 请查原记录</span>' : '');

  const card = document.createElement('div');
  card.className = 'message-card';

  const body = document.createElement('div');
  body.className = 'message-body';
  if (m?.summary) {
    body.innerHTML = (turn.chat_text || m.summary).replace(/\*\*/g, '').split(/\n+/).filter(Boolean).map(t=>'<p>'+esc(t)+'</p>').join('');
  } else {
    body.innerHTML = markdown(turn.answer || '');
  }
  card.append(body);
  // Only link references actually used by live statements, never unused search results.
  const cited = new Set((turn.artifact?.findings || [])
    .filter(f => f.state === 'supported' && !f.quarantined && !f.replaced_by && f.quote)
    .flatMap(f => f.evidence_refs || []));
  const ordered = turn.artifact?.outlook;
  const preferred = [...(ordered?.opinions || []), ...(ordered?.refs || []), ...cited];
  const seen = new Set();
  for (const ref of preferred) {
    if (!cited.has(ref) || seen.size >= 3) continue;
    const src = turn.artifact?.sources?.find(s => s.id === ref);
    const href = safeUrl(src?.url);
    if (!href || seen.has(href)) continue;
    seen.add(href);
    const a = document.createElement('a');
    a.href = href;
    a.target = '_blank';
    a.rel = 'noopener noreferrer';
    a.textContent = (src.evidence_type === 'community_opinion' ? '知乎观点 · ' : '') +
      (src.title || '查看依据').slice(0, 55) + ' ↗';
    const line = document.createElement('div');
    const label = document.createElement('small');
    label.append(a);
    line.append(label);
    body.append(line);
  }
  if(turn.turn && (turn.artifact?.council || turn.artifact?.forum || m?.findings?.length || turn.artifact?.findings?.length)){
    const peek=document.createElement('button');
    peek.type='button';peek.className='peek-source';
    peek.textContent=turn.artifact?.council?'四方意见 ↗':'依据 ↗';
    card.append(peek);
  }
  if (turn.artifact?.council) {
    const council=turn.artifact.council;
    const box=document.createElement('details');
    box.className='live-record';
    const label=document.createElement('summary');
    label.textContent='查看四位顾问的依据与分歧';
    box.append(label);
    for (const opinion of council.opinions) {
      const p=document.createElement('p');
      const who=document.createElement('strong');
      who.textContent=opinion.role+' · '+(council.options[opinion.pick]||'保留意见')+(opinion.reused?'（沿用）':'');
      p.append(who,document.createElement('br'),document.createTextNode(opinion.reason+' '+opinion.refs.join('、')));
      box.append(p);
    }
    card.append(box);
  }
  const peerNotes = turn.artifact?.peer_review?.decisions || [];
  const shown = new Set();
  for (const opinion of peerNotes) {
    if (!opinion.issue || !opinion.say || shown.has(opinion.issue)) continue;
    shown.add(opinion.issue);
    const reply = document.createElement('p');
    reply.className = 'message-body';
    const name = document.createElement('strong');
    name.textContent = opinion.reviewer + '　';
    reply.append(name, document.createTextNode(opinion.say));
    card.append(reply);
  }

  if (m) {
    const fileBtn = document.createElement('button');
    const doc = turn.artifact?.independent;
    fileBtn.type = 'button';
    fileBtn.className = 'turn-file';
    const findingsCount = Array.isArray(m.findings) ? m.findings.length : 0;
    const sourcesCount = Array.isArray(m.sources) ? m.sources.length : 0;
    const statusText = TURN_STATUS_LABELS[m.status] || m.status || '部分待核';
    fileBtn.innerHTML =
      `<span class="file-mark">${iconSvg(agent === 'personal' ? 'profile' : 'file', 'icon')}</span>` +
      `<span class="turn-file-meta"><span class="turn-file-title"><strong>${esc(m.title)}</strong><span class="turn-status-tag" data-state="${esc(m.status)}">${esc(statusText)}</span></span>` +
      `<small>${findingsCount} 项判断${sourcesCount ? ` · ${sourcesCount} 个公开来源` : ''}${m.limitations?.length ? ` · ${m.limitations.length} 条待核项` : ''}</small></span>` +
      `<span class="turn-file-arrow">${iconSvg('arrow', 'icon icon-sm')}</span>`;
    if (doc) {
      fileBtn.querySelector('small').textContent = doc.code === 'J01'
        ? doc.jobs.length+' 个岗位 · '+doc.matrix.length+' 项技能'
        : doc.code === 'I01' ? doc.registry.length+' 份来源 · '+doc.assessments.length+' 项判断'
        : (doc.code === 'P01'
        ? doc.projects.length+' 个项目 · '+doc.skills.length+' 项能力'
        : doc.schedule.length+' 周 · '+doc.tasks.length+' 项交付')+' · '+doc.evidence.stats.selected+' 份材料';
    }
    fileBtn.addEventListener('click', () => onOpenTurnMessage?.(doc ? {...m,independent:doc} : m));
    card.append(fileBtn);
  }

  const drawers = document.createElement('div');
  drawers.className = 'turn-drawers';

  // Drawer 1: Full analysis + local personal evidence + search evidence + superseded history
  const hasFullDetail = Boolean(
    (m && turn.answer) ||
    turn.personal?.trace ||
    turn.artifact?.search_trace ||
    hasSuperseded
  );
  if (hasFullDetail) {
    const detail = document.createElement('details');
    detail.className = 'turn-drawer turn-detail';
    const sum = document.createElement('summary');
    sum.textContent = '依据与边界 · 查看来源与完整分析';
    detail.append(sum);
    for (const f of turn.artifact?.findings || []) {
      if(!f.statement) continue;
      const item=document.createElement('div');
      item.className='basis-row';
      const state=f.quarantined?'暂缓采用':f.provenance || ({supported:'原文支持',assumed:'分析判断',tentative:'待核实',superseded:'已修订'}[f.state]||'待核实');
      const src=turn.artifact?.sources?.find(s=>(f.evidence_refs||[]).includes(s.id));
      const head=document.createElement('strong');
      head.textContent=[state,src?.kind,src?.date?.slice(0,10)].filter(Boolean).join(' · ');
      const line=document.createElement('p');
      line.textContent=f.statement;
      item.append(head,line);
      if(f.quote && f.quote!==f.statement){
        const q=document.createElement('blockquote');q.textContent=f.quote;item.append(q);
      }
      const href=safeUrl(src?.url);
      if(href){
        const a=document.createElement('a');a.href=href;a.target='_blank';a.rel='noopener noreferrer';
        a.textContent=src.title||'查看原文';item.append(a);
      }
      detail.append(item);
    }

    if (turn.answer) {
      const fullBody = document.createElement('div');
      fullBody.className = 'message-body';
      fullBody.innerHTML = markdown(turn.answer);
      detail.append(fullBody);
    }

    const supersededEl = buildSupersededHistory(turn.artifact);
    if (supersededEl) detail.append(supersededEl);

    const searchEl = buildSearchEvidence(turn.artifact);
    if (searchEl) detail.append(searchEl);

    const personalEl = buildPersonalEvidence(turn.personal);
    if (personalEl) detail.append(personalEl);

    drawers.append(detail);
  }

  // Drawer 2: Coordination / dispatch / review proposals / actual handoff
  const coordEl = buildCoordinationDrawer(turn);
  if (coordEl) drawers.append(coordEl);

  // Drawer 3: Developer info (hidden unless developer mode is active)
  drawers.append(buildDevDrawer(turn));

  if (turn.previousSteps?.length) {
    const steps = document.createElement('details');
    steps.className = 'turn-drawer';
    const title = document.createElement('summary');
    title.textContent = '本轮另有 ' + turn.previousSteps.length + ' 个处理步骤 · 展开查看原始产物';
    steps.append(title);
    for (const s of turn.previousSteps) {
      steps.append(renderAdvisorNode(s, 'sub:' + s.turn, {onOpenTurnMessage}));
    }
    drawers.prepend(steps);
  }
  card.append(drawers);
  article.append(head, card);
  return article;
}

export function createMessagesController({
  containerEl,
  onOpenTurnMessage,
  onOpenReport,
}) {
  let renderedRunKey = null;

  function clear() {
    renderedRunKey = null;
    containerEl.replaceChildren();
  }

  function appendOptimisticUser(goal) {
    const key = `optimistic:${Date.now()}`;
    containerEl.append(renderUserNode(goal, key));
  }

  function renderSharedUpdates(updates) {
    let el = containerEl.querySelector('#shared-notes');
    const list = Array.isArray(updates) ? updates : [];
    if (!list.length) {
      el?.remove();
      return;
    }
    const sig = JSON.stringify(list);
    if (el && el.dataset.signature === sig) {
      // Ensure it stays near the end (before recovery/end cards)
      return;
    }
    if (!el) {
      el = document.createElement('aside');
      el.id = 'shared-notes';
      el.className = 'shared-banner';
    }
    el.dataset.signature = sig;
    el.innerHTML =
      '<div class="shared-banner-head">已同步给共同讨论的条件（供后续轮次参考，不改写此前发言）</div>' +
      list.map(u =>
        `<p><strong>${esc(u.role)}</strong> · ${esc(u.text)}</p>` +
        (u.update ? `<details><summary>查看最新试算</summary><div class="message-body">${markdown(u.update)}</div></details>` : '')
      ).join('');
    containerEl.append(el);
  }

  function renderRecoveries(recoveries) {
    let el = containerEl.querySelector('#recovery-note');
    const list = Array.isArray(recoveries) ? recoveries : [];
    if (!list.length) {
      el?.remove();
      return;
    }
    // Deduplicate by task_id keeping latest event per task
    const latestByTask = [...new Map(list.map(ev => [ev.task_id || `${ev.role}-${ev.after_turn}`, ev])).values()];
    const sig = JSON.stringify(latestByTask);
    if (el && el.dataset.signature === sig) return;
    if (!el) {
      el = document.createElement('aside');
      el.id = 'recovery-note';
      el.className = 'recovery-banner';
    }
    el.dataset.signature = sig;
    el.replaceChildren();
    const head = document.createElement('strong');
    head.textContent = '任务异常与恢复记录（失败尝试不计为有效轮次）';
    el.append(head);
    for (const ev of latestByTask) {
      const p = document.createElement('span');
      const statusText = (RECOVERY_LABELS[ev.outcome] || '处理中').replace('{n}', String(ev.recovered_turn ?? ''));
      const who=ev.failed_roles?.length?ev.failed_roles.join('、'):(ev.role||'顾问');
      const phase=ev.executor==='四方合议'?' · 合议调用':'';
      p.textContent = `${who}${phase} · ${statusText}${ev.reason ? `（${ev.reason}）` : ''}`;
      el.append(p);
    }
    containerEl.append(el);
  }

  function renderRunEnd(run) {
    let el = containerEl.querySelector('#run-end-card');
    if (!TERMINAL_STATUSES.has(run.status)) {
      el?.remove();
      return;
    }
    const sectionCount = run.report?.sections?.length || 0;
    const sig = JSON.stringify([run.id, run.status, sectionCount]);
    if (el && el.dataset.signature === sig) return;

    if (!el) {
      el = document.createElement('div');
      el.id = 'run-end-card';
      el.className = 'run-end-card';
    }
    el.dataset.status = run.status;
    el.dataset.signature = sig;
    el.replaceChildren();

    const copy = document.createElement('div');
    copy.className = 'run-end-copy';
    const title = document.createElement('strong');
    title.textContent = RUN_STATUS_LABELS[run.status] || run.status;
    const desc = document.createElement('small');
    desc.textContent = RUN_STATUS_DETAILS[run.status] || '';
    if (run.report?.edition){
      const notice=stageNotice(run.report);
      el.hidden=!notice&&!run.report.edition.changed&&!run.report.edition.checks?.length;
      const x=run.report.edition;
      title.textContent=notice||x.checks.length?'阶段建议':x.changed?'V'+run.report.revision+' · '+(x.history.at(-1)?.change||'已更新'):'';
      desc.textContent=notice || (x.checks.length?x.checks.join('。'):'');
    }
    copy.append(title, desc);
    el.append(copy);

    if (sectionCount > 0) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.id = 'final-delivery';
      btn.className = 'final-delivery-btn';
      btn.textContent = stageNotice(run.report) ? '查看阶段建议 ↗' : run.report?.edition ? '查看报告 ↗' : `打开成果工作台 · ${sectionCount} 份顾问产物 →`;
      btn.addEventListener('click', () => onOpenReport?.(run.report));
      el.append(btn);
    }

    containerEl.append(el);
  }

  function reconcileRun(run) {
    if (!run) {
      clear();
      return;
    }

    const runKey = run.id || 'draft';
    if (renderedRunKey !== runKey) {
      containerEl.replaceChildren();
      renderedRunKey = runKey;
    }

    const expected = transcript(run);
    // Keep every original step accessible. User messages always break a group.
    for (let i=1; i<expected.length; i++) {
      const prev=expected[i-1].turn, next=expected[i].turn;
      if (next?.discussion_turn && prev?.discussion_turn === next.discussion_turn && (prev.speaker||prev.role) === (next.speaker||next.role)) {
        const {previousSteps = [], ...last} = prev;
        expected[i-1].turn = {...next, previousSteps:[...previousSteps,last]};
        expected.splice(i--,1);
      }
    }
    // Map existing message nodes by msgKey
    const existingByKey = new Map();
    for (const child of Array.from(containerEl.querySelectorAll(':scope > article.message'))) {
      existingByKey.set(child.dataset.msgKey, child);
    }

    const expectedKeys = new Set(expected.map(x => x.key));
    for (const [k, node] of existingByKey.entries()) {
      if (!expectedKeys.has(k)) {
        node.remove();
        existingByKey.delete(k);
      }
    }

    // Anchor before system banners so messages stay cleanly ordered above banners
    const firstBanner = containerEl.querySelector(':scope > #shared-notes, :scope > #recovery-note, :scope > #run-end-card');

    for (const entry of expected) {
      const prev = existingByKey.get(entry.key);
      if (entry.kind === 'marker') {
        if (!prev) {
          const node=document.createElement('article');
          node.className='message history-marker';
          node.dataset.msgKey=entry.key;
          const text=document.createElement(entry.report?'a':'span');
          text.textContent=entry.text;
          if(entry.report) {
            text.href='?run='+encodeURIComponent(entry.report);
            text.target='_blank';
            text.rel='noopener';
          }
          node.append(text);
          containerEl.insertBefore(node,firstBanner||null);
        }
      } else if (entry.kind === 'user') {
        if (!prev) {
          const node = renderUserNode(entry.text, entry.key);
          containerEl.insertBefore(node, firstBanner || null);
        }
      } else {
        const sig = turnSignature(entry.turn);
        if (!prev) {
          const node = renderAdvisorNode(entry.turn, entry.key, { onOpenTurnMessage });
          containerEl.insertBefore(node, firstBanner || null);
        } else if (prev.dataset.signature !== sig) {
          // Preserve which drawers the user had open before replacing in place
          const openIndices = [...prev.querySelectorAll('details.turn-drawer')].map(d => d.open);
          const nextNode = renderAdvisorNode(entry.turn, entry.key, { onOpenTurnMessage });
          [...nextNode.querySelectorAll('details.turn-drawer')].forEach((d, idx) => {
            if (openIndices[idx]) d.open = true;
          });
          prev.replaceWith(nextNode);
        }
      }
    }

    // Late receipts can precede messages already mounted during polling.
    const actual=Array.from(containerEl.querySelectorAll(':scope > article.message'));
    if (actual.some((node,i)=>node.dataset.msgKey!==expected[i]?.key)) {
      const nodes=new Map(actual.map(node=>[node.dataset.msgKey,node]));
      for(const item of expected)containerEl.insertBefore(nodes.get(item.key),firstBanner||null);
    }

    // Render trailing banners in deterministic order
    renderSharedUpdates(run.feedback?.length?[]:(run.shared_updates || []));
    renderRecoveries(run.recoveries || []);
    renderRunEnd(run);
  }

  function jumpToTurn(turnNumber) {
    const raw = String(turnNumber);
    const safe = typeof CSS !== 'undefined' && typeof CSS.escape === 'function' ? CSS.escape(raw) : raw.replace(/[^0-9A-Za-z_-]/g, '');
    const target = containerEl.querySelector(`article.message[data-turn="${safe}"]`);
    if (!target) return false;
    const group=target.parentElement?.closest('details');
    if(group)group.open=true;
    const detail = target.querySelector('details.turn-detail');
    if (detail) detail.open = true;
    target.scrollIntoView({ behavior: 'smooth', block: 'start' });
    return true;
  }

  return {
    clear,
    appendOptimisticUser,
    reconcileRun,
    renderSharedUpdates,
    jumpToTurn,
  };
}
