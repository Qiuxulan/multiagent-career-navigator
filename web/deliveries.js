import {renderIndependent} from './js/independent.js';
import {dossier, attachment, stageNotice} from './js/dossier.js';
/** Right-split Report Workbench, Personal Profile Dossier view, Learning Plan visuals, and offline HTML export. */
import {
  CAREER_BUCKETS,
  GRADE_ORDER,
  INDUSTRY_BUCKETS,
  PERSONAL_BUCKETS,
  RUN_STATUS_LABELS,
  TURN_STATUS_LABELS,
  iconSvg,
} from './js/constants.js';
import {
  esc,
  externalLink,
  formatHours,
  formatMinutesAsHours,
  prettyNumber,
  sanitizeFilename,
} from './js/format.js';

function renderSourceLinks(refs, sourceMap) {
  const matched = (refs || []).filter(id => sourceMap.has(id)).map(id => sourceMap.get(id));
  if (!matched.length) return '';
  return matched
    .map(s => `<div class="source-link-row">${externalLink(s.url, s.title || '公开原文')}${s.date ? `<small>${esc(s.date)}</small>` : ''}</div>`)
    .join('');
}

function renderTraceDetails(finding, sourceMap) {
  const quoteHtml = finding.quote ? `<blockquote>${esc(finding.quote)}</blockquote>` : '';
  const linksHtml = renderSourceLinks(finding.refs, sourceMap);
  const refsText = finding.refs?.length ? ` · 依据 ${esc(finding.refs.join('、'))}` : '';
  const basisHtml = `<small>${esc(finding.basis || '来源说明见原记录')}${refsText}</small>`;
  return `<details class="claim-trace"><summary>判断依据 · ${esc(finding.id)}</summary><div class="claim-trace-body">${quoteHtml}${linksHtml}${basisHtml}</div></details>`;
}

function renderClaimCard(finding, sourceMap) {
  return (
    `<div class="claim" data-grade="${esc(finding.grade)}">` +
    `<div class="claim-head"><div class="claim-text">${esc(finding.claim)}</div>` +
    `<span class="grade" data-grade="${esc(finding.grade)}">${esc(finding.grade)}</span></div>` +
    renderTraceDetails(finding, sourceMap) +
    '</div>'
  );
}

function renderCalloutList(title, items, kindClass) {
  if (!items?.length) return '';
  return `<div class="callout-box ${kindClass}"><h4>${esc(title)}</h4><ul>${items.map(x => `<li>${esc(x)}</li>`).join('')}</ul></div>`;
}

/** Collect findings grouped by exact `section.data` buckets via finding ID lookup, plus any unbucketed findings. */
function groupFindingsByData(section, buckets) {
  const findings = Array.isArray(section.findings) ? section.findings : [];
  const findingMap = new Map(findings.map(f => [f.id, f]));
  const data = section.data && typeof section.data === 'object' ? section.data : {};
  const usedIds = new Set();
  const groups = [];

  for (const [key, label] of buckets) {
    const ids = Array.isArray(data[key]) ? data[key] : [];
    const items = [];
    for (const id of ids) {
      const f = findingMap.get(id);
      if (f && !usedIds.has(f.id)) {
        usedIds.add(f.id);
        items.push(f);
      }
    }
    if (items.length) {
      groups.push({ key, label, items });
    }
  }

  // Preserve any valid findings not listed under canonical buckets (e.g. 交叉审查)
  const extraByTopic = new Map();
  for (const f of findings) {
    if (usedIds.has(f.id)) continue;
    const topic = f.topic || '补充判断';
    if (!extraByTopic.has(topic)) extraByTopic.set(topic, []);
    extraByTopic.get(topic).push(f);
  }
  for (const [topic, items] of extraByTopic.entries()) {
    groups.push({ key: `extra:${topic}`, label: topic, items });
  }

  return groups;
}

/** Personal Profile Dossier View (`agent === 'personal'`). Strictly deterministic public fields only. */
export function renderPersonalProfileHtml(section, { isExport = false } = {}) {
  const findings = Array.isArray(section.findings) ? section.findings : [];
  const sourceMap = new Map((section.sources || []).map(s => [s.id, s]));
  const turnLabel = section.turns
    ? `第 ${section.turns.join('、')} 轮汇总`
    : `第 ${section.turn} 轮 · ${TURN_STATUS_LABELS[section.status] || section.status || ''}`;

  // Deterministic count per evidence grade (no fabricated score or match %)
  const counts = new Map();
  for (const f of findings) {
    counts.set(f.grade, (counts.get(f.grade) || 0) + 1);
  }
  const gradePills = GRADE_ORDER
    .filter(g => counts.has(g))
    .map(g => `<span class="grade" data-grade="${esc(g)}">${esc(g)} ${counts.get(g)}</span>`)
    .join('');

  const groups = groupFindingsByData(section, PERSONAL_BUCKETS);

  let bodyHtml = '';
  for (const group of groups) {
    const head = `<div class="profile-section-head"><h4>${esc(group.label)}</h4><span class="section-badge-count">${group.items.length} 项</span></div>`;
    if (group.key === 'background') {
      const chips = group.items.map(f =>
        `<div class="profile-bg-chip"><div class="chip-top"><span>${esc(f.claim)}</span><span class="grade" data-grade="${esc(f.grade)}">${esc(f.grade)}</span></div>${renderTraceDetails(f, sourceMap)}</div>`
      ).join('');
      bodyHtml += `<div class="profile-section">${head}<div class="profile-bg-grid">${chips}</div></div>`;
    } else if (group.key === 'knowledge') {
      const cards = group.items.map(f =>
        `<div class="skill-card" data-grade="${esc(f.grade)}"><div class="claim-head"><div class="claim-text">${esc(f.claim)}</div><span class="grade" data-grade="${esc(f.grade)}">${esc(f.grade)}</span></div>${renderTraceDetails(f, sourceMap)}</div>`
      ).join('');
      bodyHtml += `<div class="profile-section">${head}<div class="skill-grid">${cards}</div></div>`;
    } else if (group.key === 'projects') {
      const expCards = group.items.map(f =>
        `<div class="exp-card"><div class="exp-card-head"><div class="exp-claim">${esc(f.claim)}</div><span class="grade" data-grade="${esc(f.grade)}">${esc(f.grade)}</span></div>${renderTraceDetails(f, sourceMap)}</div>`
      ).join('');
      bodyHtml += `<div class="profile-section">${head}<div class="exp-timeline">${expCards}</div></div>`;
    } else {
      const claims = group.items.map(f => renderClaimCard(f, sourceMap)).join('');
      bodyHtml += `<div class="profile-section">${head}<div class="claim-list">${claims}</div></div>`;
    }
  }

  if (!groups.length) {
    bodyHtml += '<p class="notice">本轮尚未形成可归档的个人能力条目，请结合讨论记录与边界说明核查。</p>';
  }

  const commits = [...new Map((section.sources || [])
    .filter(s => /^https:\/\/github\.com\/[^/]+\/[^/]+\/commit\/[a-f0-9]{40}$/i.test(s.url || ''))
    .map(s => [s.url, s])).values()];
  if (commits.length) {
    bodyHtml = '<div class="profile-section"><h4>可核查的 GitHub 提交 · ' + commits.length +
      ' 条</h4><p>提交可证明该账号修改了文件。账号是否属于本人、是否独立完成，需另行核实。</p>' +
      commits.map(s => externalLink(s.url, s.title)).join('　') + '</div>' + bodyHtml;
  }

  const reviewItems = (section.reviews || []).map(r => `第 ${r.turn} 轮 · ${r.summary}`);
  const footerBlocks = [
    renderCalloutList('待核实与能力边界', section.limitations, 'is-limits'),
    renderCalloutList('交叉审查意见', reviewItems, 'is-reviews'),
    renderCalloutList('档案修订记录', section.changes, 'is-changes'),
  ].filter(Boolean).join('');

  const lastTurn = Array.isArray(section.turns) && section.turns.length
    ? section.turns[section.turns.length - 1]
    : section.turn;

  const localHint = !isExport && lastTurn
    ? `<div class="local-origin-hint"><span>为保护隐私，本机文件原文与行号不进入综合报告与导出文件，可在本地对话流中展开核查。</span><button type="button" class="jump-turn-btn" data-jump-turn="${esc(lastTurn)}">定位到第 ${esc(lastTurn)} 轮查看本地依据 ↗</button></div>`
    : '';

  return (
    `<section class="product" data-agent="personal">` +
    `<div class="profile-header">` +
    `<div class="profile-header-top">` +
    `<div class="profile-identity"><div class="profile-avatar">${iconSvg('profile', 'icon')}</div>` +
    `<div><div class="product-eyebrow"><span class="role-pill" data-agent="personal">${esc(section.role)}</span><span>${esc(turnLabel)}</span></div><h3>${esc(section.title || '个人能力画像')}</h3></div></div>` +
    `<div class="profile-grade-bar" aria-label="证据分级统计">${gradePills || '<span class="grade" data-grade="待核实">暂无分级条目</span>'}</div>` +
    `</div>` +
    `<p class="profile-bio">${esc(section.summary || '')}</p>` +
    `</div>` +
    bodyHtml +
    (footerBlocks ? `<div class="profile-footer-grid">${footerBlocks}</div>` : '') +
    localHint +
    `</section>`
  );
}

function renderTable(heads, rows) {
  if (!rows?.length) return '';
  return (
    `<div class="sheet"><table><thead><tr>${heads.map(h => `<th>${esc(h)}</th>`).join('')}</tr></thead>` +
    `<tbody>${rows.map(row => `<tr>${row.map(cell => `<td>${cell}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`
  );
}

/** Learning Plan Visual View (`agent === 'learning'`). Strictly respects minutes vs hours units and unknown values. */
export function renderLearningPlanHtml(data) {
  if (!data || typeof data !== 'object') return '';
  let out = '';

  if (data.budget) {
    const b = data.budget;
    const confirmed = new Set(Array.isArray(b.confirmed) ? b.confirmed : []);
    const tag = key =>
      confirmed.has(key)
        ? '<span class="confirm-tag confirmed">已确认</span>'
        : '<span class="confirm-tag assumed">试算假设</span>';

    out += '<h4>投入预算与可行性</h4>';
    out +=
      '<div class="kpi-strip">' +
      `<div class="kpi-card"><div class="kpi-card-label"><span>准备周期</span>${tag('weeks')}</div><span class="kpi-card-val">${prettyNumber(b.weeks)} 周</span></div>` +
      `<div class="kpi-card"><div class="kpi-card-label"><span>每周投入</span>${tag('weekly')}</div><span class="kpi-card-val">${formatHours(b.weekly)}</span></div>` +
      `<div class="kpi-card"><div class="kpi-card-label"><span>总可用预算</span></div><span class="kpi-card-val">${formatHours(b.available)}</span></div>` +
      `<div class="kpi-card"><div class="kpi-card-label"><span>预留缓冲</span>${tag('reserve')}</div><span class="kpi-card-val">${prettyNumber(b.reserve)}%</span></div>` +
      '</div>';
  }

  if (Array.isArray(data.routes) && data.routes.length) {
    out += '<h4>路线工时比较</h4>';
    const routeCards = data.routes.map(r => {
      const isChosen = Boolean(data.chosen && r.name === data.chosen);
      const netMinutes = Array.isArray(r.minutes) ? r.minutes.reduce((sum, x) => sum + (Number(x) || 0), 0) : null;
      const shortfallNum = Number(r.shortfall);
      const hasShortfall = Number.isFinite(shortfallNum) && shortfallNum > 0;
      return (
        `<div class="route-card${isChosen ? ' is-chosen' : ''}">` +
        `<div class="route-head"><strong>${esc(r.name)}</strong>${isChosen ? '<span class="role-pill" data-agent="learning">当前主方案</span>' : ''}</div>` +
        `<div class="route-metrics">` +
        `<span>净工时 ${formatMinutesAsHours(netMinutes)}</span>` +
        `<span>缓冲 ${formatMinutesAsHours(r.buffer_minutes)}</span>` +
        `<span>合计 <strong>${formatHours(r.hours)}</strong></span>` +
        `<span>最少 ${prettyNumber(r.minimum_weeks)} 周</span>` +
        `<span class="${hasShortfall ? 'shortfall-tag' : ''}">超出预算 ${formatHours(r.shortfall)}</span>` +
        `</div>` +
        (r.goal ? `<p><small>目标：</small>${esc(r.goal)}</p>` : '') +
        (r.risk ? `<p><small>风险：</small>${esc(r.risk)}</p>` : '') +
        '</div>'
      );
    }).join('');
    out += `<div class="route-grid">${routeCards}</div>`;

    out += renderTable(
      ['方向', '净工时', '缓冲', '合计', '最少周数', '超出预算'],
      data.routes.map(r => {
        const netMinutes = Array.isArray(r.minutes) ? r.minutes.reduce((sum, x) => sum + (Number(x) || 0), 0) : null;
        return [
          esc(r.name),
          esc(formatMinutesAsHours(netMinutes)),
          esc(formatMinutesAsHours(r.buffer_minutes)),
          esc(formatHours(r.hours)),
          esc(prettyNumber(r.minimum_weeks)),
          esc(formatHours(r.shortfall)),
        ];
      })
    );
  }

  if (Array.isArray(data.diagnosis) && data.diagnosis.length) {
    out += '<h4>起点能力诊断</h4>';
    out += renderTable(
      ['能力项', '建议处理', '诊断依据', '验证方式', '未通过处理'],
      data.diagnosis.map(s => [
        esc(s.name),
        `<span class="state-badge" data-state="${esc(s.state)}">${esc(s.state)}</span>`,
        esc(s.why) + (s.refs?.length ? `<br><small>依据 ${esc(s.refs.join('、'))}</small>` : ''),
        esc(s.diagnose),
        esc(s.fail || '—'),
      ])
    );
  }

  if (data.project) {
    out += `<div class="callout-box is-changes" style="margin-top:16px;"><h4>实践项目${data.chosen ? ` · ${esc(data.chosen)}` : ''}</h4><p>${esc(data.project)}</p></div>`;
  }

  const taskNameMap = new Map((data.tasks || []).map(t => [t.id, t.name]));

  if (Array.isArray(data.schedule) && data.schedule.length) {
    out += '<h4>每周排期与负荷分配</h4>';
    const budgetWeeks = data.budget?.weeks;
    const weekHtml = data.schedule.map(w => {
      const workMin = Number(w.work) || 0;
      const slackMin = Number(w.slack) || 0;
      const totalMin = Math.max(1, workMin + slackMin);
      const workPct = Math.round((workMin / totalMin) * 100);
      const slackPct = 100 - workPct;
      const overdue = Boolean(budgetWeeks && w.week > budgetWeeks);
      const parts = (w.parts || []).map(p =>
        `<span class="week-part-chip">${esc(taskNameMap.get(p.id) || p.id)} · ${esc(formatMinutesAsHours(p.minutes))}</span>`
      ).join('');
      return (
        `<div class="week-card${overdue ? ' is-overdue' : ''}">` +
        `<div class="week-head"><strong>第 ${esc(w.week)} 周${overdue ? ' · 延期' : ''}</strong>` +
        `<small>净投入 ${esc(formatMinutesAsHours(w.work))} · 预留缓冲 ${esc(formatMinutesAsHours(w.slack))}</small></div>` +
        `<div class="week-bar" aria-hidden="true"><span class="week-bar-work" style="width:${workPct}%"></span><span class="week-bar-slack" style="width:${slackPct}%"></span></div>` +
        `<div class="week-parts">${parts || '<small>本周为预留复盘/缓冲周</small>'}</div>` +
        '</div>'
      );
    }).join('');
    out += `<div class="schedule-list">${weekHtml}</div>`;
  }

  if (Array.isArray(data.tasks) && data.tasks.length) {
    out += '<h4>任务交付与验收标准</h4><p class="note">通过线是练习目标，企业实际要求请核对目标岗位原文。</p>';
    out += renderTable(
      ['任务', '预计工时', '交付件', '通过条件', '未通过处理'],
      data.tasks.map(t => [
        `${esc(t.id)} ${esc(t.name)}`,
        esc(formatMinutesAsHours(t.minutes)),
        esc(t.output),
        esc(t.gate),
        esc(t.fail),
      ])
    );
  }

  if (Array.isArray(data.resources) && data.resources.length) {
    out += '<h4>可核验学习资源</h4>';
    const cards = data.resources.map(r => {
      const timeMeta = r.hours === null || r.hours === undefined
        ? (r.time_quote ? '选读用时按任务预算安排' : '标称时长待核')
        : `${prettyNumber(r.hours)} h${r.time_quote ? ` · ${r.time_quote}` : ''}`;
      return (
        `<div class="reading">` +
        `<div class="reading-title">${externalLink(r.url, r.title || r.chapter)}</div>` +
        `<p>${esc(r.chapter)} · ${esc(r.use)}</p>` +
        `<div class="reading-meta">${esc(timeMeta)}　·　费用依据：${esc(r.fee || '待核实')}</div>` +
        (r.alternative ? `<p><small>备选练习：</small>${esc(r.alternative)}</p>` : '') +
        '</div>'
      );
    }).join('');
    out += `<div class="resource-grid">${cards}</div>`;
  }

  if (Array.isArray(data.checks) && data.checks.length) {
    out += '<h4>作品材料复验</h4>';
    out += renderTable(
      ['任务', '材料结论', '核验原因', '补测建议'],
      data.checks.map(c => [
        esc(c.task),
        `<span class="state-badge" data-state="${esc(c.verdict)}">${esc(c.verdict)}</span>`,
        esc(c.reason),
        esc(c.next),
      ])
    );
  }

  if (data.switch) {
    out += `<div class="callout-box is-limits" style="margin-top:16px;"><h4>何时调整方向</h4><p>${esc(data.switch)}</p></div>`;
  }

  return out;
}

/** Structured Advisor Section Renderer (`career`, `industry`, `learning`, or fallback). */
export function renderSectionHtml(section, options = {}) {
  if (!section) return '';
  if (section.independent) return renderIndependent(section.independent, options);
  if (section.publication) return attachment(section);
  if (section.agent === 'personal') {
    return renderPersonalProfileHtml(section, options);
  }

  const sourceMap = new Map((section.sources || []).map(s => [s.id, s]));
  const turnLabel = section.turns
    ? `第 ${section.turns.join('、')} 轮汇总`
    : `第 ${section.turn} 轮 · ${TURN_STATUS_LABELS[section.status] || section.status || ''}`;

  let contentHtml = '';
  if (section.agent === 'learning') {
    contentHtml += renderLearningPlanHtml(section.data);
    // Render remaining findings (skipping redundant 估算 when routes table is present)
    const remaining = (section.findings || []).filter(
      f => !(f.grade === '估算' && section.data?.routes?.length)
    );
    if (remaining.length) {
      const byTopic = new Map();
      for (const f of remaining) {
        const topic = f.topic || '规划依据';
        if (!byTopic.has(topic)) byTopic.set(topic, []);
        byTopic.get(topic).push(f);
      }
      for (const [topic, items] of byTopic.entries()) {
        contentHtml += `<h4>${esc(topic)}</h4><div class="claim-list">${items.map(f => renderClaimCard(f, sourceMap)).join('')}</div>`;
      }
    }
  } else {
    const buckets = section.agent === 'career' ? CAREER_BUCKETS : section.agent === 'industry' ? INDUSTRY_BUCKETS : [];
    const groups = groupFindingsByData(section, buckets);
    for (const g of groups) {
      contentHtml += `<h4>${esc(g.label)}</h4><div class="claim-list">${g.items.map(f => renderClaimCard(f, sourceMap)).join('')}</div>`;
    }
  }

  const commits = [...new Map((section.sources || [])
    .filter(s => /^https:\/\/github\.com\/[^/]+\/[^/]+\/commit\/[a-f0-9]{40}$/i.test(s.url || ''))
    .map(s => [s.url, s])).values()];
  if (commits.length) {
    bodyHtml = '<div class="profile-section"><h4>可核查的 GitHub 提交 · ' + commits.length +
      ' 条</h4><p>提交可证明该账号修改了文件。账号是否属于本人、是否独立完成，需另行核实。</p>' +
      commits.map(s => externalLink(s.url, s.title)).join('　') + '</div>' + bodyHtml;
  }

  const reviewItems = (section.reviews || []).map(r => `第 ${r.turn} 轮 · ${r.summary}`);
  const footerBlocks = [
    renderCalloutList('交叉审查意见', reviewItems, 'is-reviews'),
    renderCalloutList('修改记录', section.changes, 'is-changes'),
    renderCalloutList('判断边界与待核项', section.limitations, 'is-limits'),
  ].filter(Boolean).join('');

  return (
    `<section class="product" data-agent="${esc(section.agent || '')}">` +
    `<div class="product-eyebrow"><span class="role-pill" data-agent="${esc(section.agent || '')}">${esc(section.role)}</span><span>${esc(turnLabel)}</span></div>` +
    `<h3>${esc(section.title || section.role)}</h3>` +
    `<p class="lead">${esc(section.summary || '')}</p>` +
    contentHtml +
    (footerBlocks ? `<div class="profile-footer-grid">${footerBlocks}</div>` : '') +
    '</section>'
  );
}

/** Executive Overview Page for `run.report`. */
import {feedbackMarkup} from "./js/room.js";
export function renderOverviewHtml(report, { isExport = false } = {}) {
  if (!report) return '';
  if (report.formal || report.edition) {
    const html=dossier(report);
    return isExport ? html.replace(/ data-ref="[^"]*"/g,'') : html;
  }
  const sections = Array.isArray(report.sections) ? report.sections : [];
  const stateLabel = RUN_STATUS_LABELS[report.status] || report.status || '已完成';
  const career = sections.find(s => s.agent === 'career');
  const learning = sections.find(s => s.agent === 'learning');
  const firstTask = learning?.data?.tasks?.[0];

  const missingHtml = report.missing?.length
    ? `<p class="notice">本次讨论尚未收齐所有顾问产物 · 缺席角色：${esc(report.missing.join('、'))}</p>`
    : '';
  const incompleteHtml = report.incomplete?.length
    ? `<p class="notice is-alert">第 ${esc(report.incomplete.join('、'))} 轮交付格式存在异常，暂未自动纳入综合结论，请在讨论流中核对原记录。</p>`
    : '';

  let highlights = '';
  if (career || firstTask) {
    highlights = '<div class="overview-highlights">';
    if (career && !report.council) {
      highlights += `<div class="highlight-card"><small>核心方向结论 · 职业匹配</small><p>${esc(career.summary)}</p></div>`;
    }
    if (firstTask) {
      highlights += `<div class="highlight-card action-card"><small>现在就可以先做 · 第一步任务</small><p><strong>${esc(firstTask.name)}</strong>${firstTask.output ? ` · 交付件：${esc(firstTask.output)}` : ''}</p></div>`;
    }
    highlights += '</div>';
  }

  const cards = sections.map((s, idx) => {
    const tag = isExport ? 'div' : 'button';
    const attrs = isExport
      ? 'class="overview-card"'
      : `type="button" class="overview-card" data-open-agent="${esc(s.agent)}"`;
    const preview = s.summary;
    const turnCount = s.turns?.length || 1;
    const limitCount = s.limitations?.length || 0;
    return (
      `<${tag} ${attrs}>` +
      `<div class="overview-card-head"><span class="role-pill" data-agent="${esc(s.agent)}">${esc(s.role)}</span><span class="overview-card-num">0${idx + 1}</span></div>` +
      `<strong>${esc(s.title)}</strong>` +
      `<p>${esc(preview)}</p>` +
      `<small>${turnCount} 个处理步骤${limitCount ? ` · ${limitCount} 条边界或待核项` : ''}</small>` +
      `</${tag}>`
    );
  }).join('');

  return (
    '<section class="product">' +
    `<div class="product-eyebrow"><span class="role-pill">JNIT 综合成果</span><span>${esc(stateLabel)}</span></div>` +
    '<h3>本次讨论成果概览'+(report.revision?' · V'+esc(report.revision):'')+'</h3>' +
    (report.overview?.items?.length ? '<div class="highlight-card"><strong>'+esc(report.overview.status)+'</strong>'+
      report.overview.items.filter(row=>!report.council || !['foundation','industry','gap','feasibility'].includes(row.dimension)).map(row=>'<p>'+esc(row.text)+' <small>'+esc(row.id)+' · '+esc(row.refs.join('、'))+'</small></p>').join('')+'</div>' : '')+
    (report.council ? '<div class="highlight-card"><strong>四方意见与依据</strong><p>'+esc(report.council.selection)+'</p>'+
       report.council.opinions.map(o=>'<p><b>'+esc(o.role)+' · '+esc(report.council.options[o.pick]||'保留意见')+(o.reused?'（沿用）':'')+'</b>　'+esc(o.reason)+' <small>'+esc(o.refs.join('、'))+'</small></p>').join('')+'</div>' : '')+
    (report.diff?'<p>'+Object.entries(report.diff).map(([k,v])=>esc(k)+' · '+esc(v)).join('　')+'</p>':'')+
    (report.decision_state?.gaps?.length ? '<p class="notice is-alert">当前建议仍待复核，未完成项为' + esc(report.decision_state.gaps.join('、')) + '。</p>' : '') +
    (report.comparison && report.comparison.before ? '<details class="live-record"><summary>本次调整与前一版的区别</summary><p>原建议　'+esc(report.comparison.before)+'</p><p>现建议　'+esc(report.comparison.after||'待核实')+'</p><p>'+esc(report.feedback?.find(e=>e.id===report.comparison.trigger)?.impact||'')+'</p></details>' : '')+
    (report.coverage ? Object.entries(report.coverage).map(([topic,by])=>'<p>'+esc(topic)+'　'+Object.entries(by).map(([role,ids])=>esc(role)+' · '+(ids.length?esc(ids.length)+' 条有原文的判断':'尚缺可定位依据')).join('　')+'</p>').join(''):'')+
    (report.review_log?.length ? '<details class="live-record"><summary>质疑与处理记录 · '+report.review_log.length+'</summary>'+report.review_log.map(q=>'<p>'+esc(q.id)+' · '+esc(q.origins?.join('、'))+' → '+esc(q.target)+'　'+esc(q.reason)+'<br>'+esc(q.decision||(q.status==='superseded'?'原判断已被替代':'待处理'))+' '+esc(q.result||'')+'</p>').join('')+'</details>' : '')+
    feedbackMarkup(report.feedback,report.archive)+
    (report.capacity ? '<div class="highlight-card"><strong>时间预算内的实际范围</strong>'+
      [['finish','预计可完成'],['progress','部分完成'],['defer','需延期']].map(([key,label])=>{
        const cells=(report.capacity[key]||[]).map(t=>esc(t.name)+(key==='progress'?'（还差 '+esc(t.later)+' 分钟）':''));
        return cells.length?'<p>'+label+' · '+cells.join('、')+'</p>':'';
      }).join('')+'</div>':'')+
    missingHtml +
    incompleteHtml +
    highlights +
    `<div class="overview-grid">${cards || '<p class="notice">暂无可展示的顾问产物。</p>'}</div>` +
    '</section>'
  );
}

/** Build a 100% self-contained offline HTML document (zero external URLs, all details expanded, escaped). */
export function buildExportDocument({ title, subtitle = '', bodyHtml, cssText = '' }) {
  const expanded = String(bodyHtml || '').replace(/<details(?=(\s|>))/g, '<details open');
  return (
    '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">' +
    '<meta name="viewport" content="width=device-width,initial-scale=1">' +
    `<title>${esc(title)}</title><style>${cssText}</style></head>` +
    '<body class="paper"><main class="folio">' +
    '<div class="export-ribbon"></div>' +
    `<header class="export-cover"><small>JNIT 生涯讨论室 · 离线成果文件（不含私聊记录与本机材料原文）</small><h1>${esc(title)}</h1>${subtitle ? `<small>${esc(subtitle)}</small>` : ''}</header>` +
    `<div class="export-content">${expanded}</div>` +
    '</main></body></html>'
  );
}

function readDeliveryCssText() {
  const linkEl = document.getElementById('delivery-css');
  const sheet = linkEl?.sheet || [...document.styleSheets].find(s => s.href?.endsWith('/deliveries.css'));
  if (!sheet) return '';
  try {
    return [...sheet.cssRules].map(r => r.cssText).join('\n');
  } catch {
    return '';
  }
}

export function createDeliveryController({
  panelEl,
  backdropEl,
  titleEl,
  tabsEl,
  pagesEl,
  noteEl,
  openReportBtn,
  openReportLabelEl,
  closeBtn,
  fullscreenBtn,
  saveSectionBtn,
  saveReportBtn,
  onJumpToTurn,
}) {
  let currentReport = null;
  let currentSection = null;
  let isOpen = false;
  let isFullscreen = false;
  let returnFocus;
  const chapters = panelEl.querySelector('#chapter-tools');
  const select = panelEl.querySelector('#chapter-index');
  const prev = panelEl.querySelector('#chapter-prev');
  const next = panelEl.querySelector('#chapter-next');
  let sheets = [];

  function markChapter(index) {
    select.selectedIndex = index;
    prev.disabled = index <= 0;
    next.disabled = index >= sheets.length - 1;
  }

  function goTo(index) {
    const sheet = sheets[index];
    if (!sheet) return;
    pagesEl.scrollTop = index === 0 ? 0 : pagesEl.scrollTop +
      sheet.getBoundingClientRect().top - pagesEl.getBoundingClientRect().top;
    markChapter(index);
  }

  function prepareChapters() {
    sheets = [...pagesEl.querySelectorAll('.dossier > .sheet')];
    chapters.hidden = sheets.length < 2;
    select.replaceChildren();
    if (chapters.hidden) return;
    sheets.forEach((sheet, i) => {
      const title = sheet.querySelector('h2')?.textContent || '章节';
      select.add(new Option((i+1)+' / '+sheets.length+'　'+title, String(i)));
    });
    markChapter(0);
  }

  prev.addEventListener('click', () => goTo(select.selectedIndex-1));
  next.addEventListener('click', () => goTo(select.selectedIndex+1));
  select.addEventListener('change', () => goTo(select.selectedIndex));
  pagesEl.addEventListener('scroll', () => {
    if (chapters.hidden) return;
    const top = pagesEl.getBoundingClientRect().top + 6;
    const last = pagesEl.scrollHeight - pagesEl.clientHeight - pagesEl.scrollTop < 2;
    const index = last ? sheets.length-1 : sheets.findLastIndex(s => s.getBoundingClientRect().top <= top);
    markChapter(Math.max(index,0));
  }, {passive:true});

  function setOpenState(open) {
    if (open && !isOpen) returnFocus = document.activeElement;
    isOpen = open;
    panelEl.hidden = !open;
    panelEl.setAttribute('aria-hidden', String(!open));
    document.body.classList.toggle('workbench-open', open);
    if (!open) {
      isFullscreen = false;
      document.body.classList.remove('workbench-full');
      fullscreenBtn.setAttribute('aria-pressed', 'false');
      fullscreenBtn.textContent = '全屏';
      returnFocus?.focus?.({preventScroll:true});
    }
  }

  function renderTabs() {
    tabsEl.replaceChildren();
    if (!currentReport || currentReport.status==='single_completed') {
      tabsEl.hidden = true;
      return;
    }
    tabsEl.hidden = false;
    const entries = [null, ...(currentReport.sections || [])];
    for (const sec of entries) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.textContent = sec ? sec.role : stageNotice(currentReport) ? '阶段建议' : '综合报告';
      if (sec?.agent) btn.dataset.agent = sec.agent;
      btn.setAttribute('aria-pressed', String(sec === currentSection));
      btn.addEventListener('click', () => {
        show(currentReport, sec);
        tabsEl.querySelector('[aria-pressed="true"]')?.focus();
      });
      tabsEl.append(btn);
    }
  }

  function bindDynamicPageActions() {
    pagesEl.querySelectorAll('[data-open-agent]').forEach(btn => {
      btn.addEventListener('click', () => {
        if (!currentReport) return;
        const sec = (currentReport.sections || []).find(s => s.agent === btn.dataset.openAgent);
        if (sec) show(currentReport, sec);
      });
    });

    pagesEl.querySelectorAll('[data-jump-turn]').forEach(btn => {
      btn.addEventListener('click', () => {
        const turnNo = Number(btn.dataset.jumpTurn);
        if (window.innerWidth < 1120 || isFullscreen) {
          setOpenState(false);
        }
        onJumpToTurn?.(turnNo);
      });
    });
  }

  function show(report, section) {
    const single=report?.status==='single_completed'&&report.sections?.length===1;
    if(single)section=report.sections[0];
    currentReport = report || null;
    currentSection = section || null;
    pagesEl.innerHTML = single && report.formal ? dossier(report) : section
      ? renderSectionHtml(section, { isExport: false })
      : renderOverviewHtml(report, { isExport: false });
    pagesEl.scrollTop = 0;
    prepareChapters();
    const draft = stageNotice(report);
    saveReportBtn.textContent = draft ? '导出阶段建议' : '导出综合报告';
    saveSectionBtn.textContent = single ? '导出独立报告' : '导出本页';

    saveSectionBtn.hidden = !section;
    saveReportBtn.hidden = !report||single;
    titleEl.textContent = (draft ? '阶段建议 · 待核实' : '') || report?.formal?.title || (single ? section.title : report ? '求职准备建议书' : (section?.title || '本轮产物'));
    noteEl.textContent = !chapters.hidden ? '' : single ? '独立任务 · '+section.role : report?.edition ? '' : report
      ? '导出独立 HTML 文件，断网可打开，可在浏览器直接打印为 PDF。'
      : '当前展示单轮产物，完整原文与本地依据可在左侧对话流展开。';

    renderTabs();
    bindDynamicPageActions();

    if (!isOpen) {
      setOpenState(true);
      titleEl.focus();
    }
  }

  function download(all) {
    if (all && !currentReport) return;
    if (!all && !currentSection) return;

    const title = all
      ? (stageNotice(currentReport) ? '阶段建议' : '职业发展综合报告')
      : (currentSection.turns
          ? `${currentSection.role}-${currentSection.title}`
          : `${currentSection.title}-第${currentSection.turn}轮`);

    const bodyHtml = all || (currentReport?.formal && currentReport.status==='single_completed')
      ? renderOverviewHtml(currentReport, { isExport: true }) +
        (currentReport.formal || currentReport.edition ? '' : (currentReport.sections || []).map(s => renderSectionHtml(s, { isExport: true })).join(''))
      : renderSectionHtml(currentSection, { isExport: true });

    const subtitle = all
      ? `状态：${RUN_STATUS_LABELS[currentReport.status] || currentReport.status} · 共 ${(currentReport.sections || []).length} 份顾问产物`
      : `${currentSection.role} · ${currentSection.turns ? `第 ${currentSection.turns.join('、')} 轮` : `第 ${currentSection.turn} 轮`}`;

    const html = buildExportDocument({
      title,
      subtitle,
      bodyHtml,
      cssText: readDeliveryCssText(),
    });

    const blob = new Blob([html], { type: 'text/html;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `${sanitizeFilename(`JNIT-${title}`)}.html`;
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 2000);

    const btn = all ? saveReportBtn : saveSectionBtn;
    const orig = btn.textContent;
    btn.textContent = '已开始下载 ✓';
    setTimeout(() => { btn.textContent = orig; }, 1600);
  }

  function refresh(run) {
    const sections = run?.report?.sections || [];
    const ready = sections.length > 0;
    openReportBtn.hidden = !ready;
    openReportLabelEl.textContent = ready&&run.report.status==='single_completed'?'查看独立产物':ready && stageNotice(run.report) ? '阶段建议' : '查看报告';

    if (!ready) {
      if (isOpen && currentReport) setOpenState(false);
      currentReport = null;
      return;
    }

    // If workbench is currently open showing the report, update it live with the newest snapshot
    if (isOpen && currentReport && (currentReport.status!==run.report.status || currentReport.previous!==run.report.previous || currentReport.revision!==run.report.revision || !run.report.edition)) {
      const activeAgent = currentSection?.agent || null;
      const nextSection = activeAgent ? sections.find(s => s.agent === activeAgent) || null : null;
      show(run.report, nextSection);
    }
  }

  function close() {
    setOpenState(false);
  }

  function toggleFullscreen() {
    if (!isOpen) return;
    const index = select.selectedIndex;
    const sheet = sheets[index];
    const offset = sheet ? (pagesEl.getBoundingClientRect().top-sheet.getBoundingClientRect().top) / sheet.offsetHeight : 0;
    isFullscreen = !isFullscreen;
    document.body.classList.toggle('workbench-full', isFullscreen);
    fullscreenBtn.setAttribute('aria-pressed', String(isFullscreen));
    fullscreenBtn.textContent = isFullscreen ? '分屏' : '全屏';
    if (sheet) pagesEl.scrollTop += sheet.getBoundingClientRect().top -
      pagesEl.getBoundingClientRect().top + Math.max(0,offset)*sheet.offsetHeight;
  }

  closeBtn.addEventListener('click', close);
  backdropEl.addEventListener('click', close);
  fullscreenBtn.addEventListener('click', toggleFullscreen);
  saveReportBtn.addEventListener('click', () => download(true));
  saveSectionBtn.addEventListener('click', () => download(false));

  document.addEventListener('keydown', e => {
    if (e.key === 'Escape' && isOpen && !document.querySelector('dialog[open]')) {
      close();
    }
  });

  return {
    openReport: (report, section = null) => show(report, section),
    openTurnMessage: message => show(null, message),
    refresh,
    close,
    isOpen: () => isOpen,
  };
}
