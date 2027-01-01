/** JNIT Career Navigator main frontend entry (ES Module, zero-build). */
import { readingRoom } from './js/reading.js';
import { createRoomUI } from './js/room.js';
import { api } from './js/api.js';
import { LIMITS, TERMINAL_STATUSES } from './js/constants.js';
import { byteLength, sanitizeFilename } from './js/format.js';
import { createMaterialsController } from './js/materials.js';
import { createSitesController } from './js/sites.js';
import { groupQuestions } from './js/inbox.js';
import { createPanelController } from './js/panel.js';
import { createMessagesController } from './js/messages.js';
import { createDeliveryController } from './deliveries.js';
import { createProfileUI } from './js/profile.js';

const $ = id => document.getElementById(id);
const profileUI = createProfileUI({ loadRun, showError, refreshHistory,
  getPace: () => $('pace').value,
  groupSettings: () => ({site_settings:sites.getForRequest(false),
    intent_router:intentSwitch.checked, max_turns:panel.getMaxTurns()}),
  isLocked: () => busy || submitting || materials.isPicking() });

let selectedRole = '';
let currentId = null;
let currentRun = null;
let busy = false;
let submitting = false;
let pollTimer = null;
let pollVersion = 0;
let pollAbort = null;
let historyRuns = [];

function clearPolling() {
  if (pollTimer) {
    clearTimeout(pollTimer);
    pollTimer = null;
  }
  if (pollAbort) {
    pollAbort.abort();
    pollAbort = null;
  }
}

function showError(message, { showRetry = false } = {}) {
  $('error-text').textContent = message;
  $('poll-retry').hidden = !showRetry;
  $('error').hidden = false;
}

function hideError() {
  $('error').hidden = true;
  $('poll-retry').hidden = true;
  $('error-text').textContent = '';
}

function showStopButton(visible) {
  $('send').hidden = visible && Boolean(selectedRole);
  $('send').setAttribute("aria-label",visible?"发送消息":"开始分析");
  if(!visible)$('pause').hidden=true;
  $('stop').hidden = !visible;
  $('stop').disabled = false;
  $('stop-label').textContent = '结束';
  const hint = document.querySelector('.keyboard-hint');
  if (hint) hint.hidden = visible;
}

// Controllers
const panel = createPanelController({
  topbarTitleEl: $('topbar-title'),
  topbarStatusEl: $('topbar-status'),
  runStatusEl: $('run-status'),
  currentTaskEl: $('current-task'),
  turnCountEl: $('turn-count'),
  timelineEl: $('timeline'),
  statsEl: $('stats'),
  callCountEl: $('call-count'),
  tokenCountEl: $('token-count'),
  durationCountEl: $('duration-count'),
  retryCountEl: $('retry-count'),
  maxTurnsEl: $('max-turns'),
  budgetNoteEl: $('budget-note'),
});

const delivery = createDeliveryController({
  panelEl: $('deliveries'),
  backdropEl: $('workbench-backdrop'),
  titleEl: $('delivery-title'),
  tabsEl: $('delivery-tabs'),
  pagesEl: $('delivery-pages'),
  noteEl: $('delivery-note'),
  openReportBtn: $('open-report'),
  openReportLabelEl: $('open-report-label'),
  closeBtn: $('close-delivery'),
  fullscreenBtn: $('toggle-fullscreen'),
  saveSectionBtn: $('save-section'),
  saveReportBtn: $('save-report'),
  onJumpToTurn: turnNo => messages.jumpToTurn(turnNo),
});

const messages = createMessagesController({
  containerEl: $('messages'),
  onOpenTurnMessage: message => delivery.openTurnMessage(message),
  onOpenReport: report => delivery.openReport(report, null),
});

const sites = createSitesController({
  openBtn: $('site-open'),
  openLabelEl: $('site-open-label'),
  dialogEl: $('site-dialog'),
  formEl: $('site-form'),
  jobEl: $('site-job'),
  industryEl: $('site-industry'),
  learningEl: $('site-learning'),
  groupsEl: $('site-groups'),
  errorEl: $('site-error'),
  defaultBtn: $('site-default'),
  cancelBtn: $('site-cancel'),
  cancelTopBtn: $('site-cancel-top'),
  getBusy: () => busy || submitting,
});

const materials = createMaterialsController({
  countEl: $('material-count'),
  chipsEl: $('material-chips'),
  listEl: $('material-list'),
  drawerEl: $('material-drawer'),
  toggleBtn: $('material-toggle'),
  inputEl: $('materials'),
  addBtn: $('add-material'),
  pickFolderBtn: $('pick-materials'),
  pickFilesBtn: $('pick-files'),
  nameEl: $('person-name'),
  statusEl: $('picker-status'),
  questionEl: $('question'),
  getBusy: () => busy || submitting,
  onPickingChange: () => syncInteractiveStates(),
});

const questions=groupQuestions();
const room=createRoomUI({
  run:()=>currentRun,getId:()=>currentId,error:showError,refresh:()=>pollCurrentRun(currentId),
  select:setSelectedRole
});
const drafts=new Map();

const reading=readingRoom({room,getRun:()=>currentRun,error:message=>showError(message)});
// The preference applies to the next submitted message, never to queued work.
const intentSwitch = $('intent-router');
const routerStorageKey = 'jnit.intent-router.v1';
let routerChoice;
try {
  const saved = localStorage.getItem(routerStorageKey);
  if (saved === '1' || saved === '0') routerChoice = saved === '1';
} catch { /* Storage may be unavailable in private browsing. */ }
function displayRouter(enabled) {
  intentSwitch.checked = enabled;
  $('router-label').textContent = enabled ? '模型识别' : '规则识别';
}
displayRouter(routerChoice ?? true);
intentSwitch.addEventListener('change', () => {
  routerChoice = intentSwitch.checked;
  displayRouter(routerChoice);
  try { localStorage.setItem(routerStorageKey, routerChoice ? '1' : '0'); } catch { /* session only */ }
});

function syncInteractiveStates() {
  const locked = busy || submitting;
  const picking = materials.isPicking();
  if (!locked) showStopButton(false);
  $('send').disabled = submitting || picking || (busy && !!selectedRole);
  $('new').disabled = locked || picking;
  $('max-turns').disabled = locked;
  $('site-open').disabled = locked;
  document.querySelectorAll('.role-list [data-role]').forEach(btn => { btn.disabled = locked || picking; });
  document.querySelectorAll('.history-item').forEach(btn => { btn.disabled = locked; });
  $('export').disabled = locked || !currentRun;
  materials.render();
}

function setBusy(value) {
  busy = Boolean(value);
  syncInteractiveStates();
}

function setSelectedRole(role) {
  if(selectedRole!==(role||'')){
    drafts.set(selectedRole,$('question').value);
    $('question').value=drafts.get(role||'')||'';
    materials.syncFromQuestion();
  }
  selectedRole = role || '';
  document.querySelectorAll('[data-role]').forEach(btn => {
    const active = btn.dataset.role === selectedRole;
    btn.classList.toggle('selected', active);
    btn.setAttribute('aria-pressed', String(active));
  });
  const labelEl = $('mode-label');
  labelEl.hidden=!!selectedRole;
  $('solo-name').hidden=!selectedRole;
  $('solo-name').textContent='独立任务 · '+selectedRole;
  $('question').placeholder=selectedRole?'单独向'+selectedRole+'提问，生成独立产物':'补充条件，或输入 @ 指定一位顾问…';
  $('pace').hidden=!!selectedRole;
  $('router-control').hidden=!!selectedRole;
  const soloGoals={'个人分析':'核对项目材料，区分个人贡献与团队成果。','职业匹配':'检索具体岗位，对照必要条件与加分项。','行业分析':'查找真实业务案例，核对来源与适用范围。','学习规划':'按可用时间规划练习、交付物和验收标准。'};
  document.querySelector('#welcome h1').textContent=selectedRole?selectedRole+' · 独立任务':'想从哪里开始准备？';
  document.querySelector('#welcome .intro').textContent=soloGoals[selectedRole]||'说说你在考虑的方向，或带上一份项目资料，和四位顾问一起聊聊。';
  document.querySelectorAll('#welcome button').forEach(b=>b.hidden=!!selectedRole);
  panel.setRoleBudgetHint(selectedRole);
}

function renderHistoryList() {
  $('history-count').textContent = String(historyRuns.length).padStart(2, '0');
  const container = $('history');
  container.replaceChildren();
  if (!historyRuns.length) {
    const empty = document.createElement('p');
    empty.className = 'muted-empty';
    empty.textContent = '你的下一步，从这里开始。';
    container.append(empty);
    return;
  }

  for (const item of historyRuns) {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'history-item' + (item.id === currentId ? ' active' : '');
    btn.title = `${item.goal}${item.created ? ` (${item.created})` : ''}`;
    btn.disabled = busy || submitting;

    const dot = document.createElement('span');
    dot.className = 'history-dot';
    dot.dataset.status = item.status || '';
    dot.setAttribute('aria-hidden', 'true');

    const text = document.createElement('span');
    text.className = 'history-text';
    text.textContent = item.goal;

    btn.append(dot, text);
    btn.addEventListener('click', () => {
      closeMobileDrawers();
      loadRun(item.id);
    });
    const row=document.createElement('div');
    row.className='history-row';
    const remove=document.createElement('button');
    remove.type='button';
    remove.className='history-delete';
    remove.textContent='删除';
    remove.setAttribute('aria-label','删除讨论：'+item.goal);
    remove.disabled=busy||submitting||item.status==='running';
    remove.addEventListener('click',async()=>{
      if(busy||submitting)return;
      if(!window.confirm('删除这条历史记录及其后续追问？删除后无法恢复。'))return;
      remove.disabled=true;
      try{
        const result=await api('/api/runs/'+encodeURIComponent(item.id),{method:'DELETE'});
        cachedParent=null;
        if(result.deleted.includes(currentId))resetToNewDiscussion();
        await refreshHistory();
      }catch(error){showError(error.message);remove.disabled=false;}
    });
    row.append(btn,remove);
    container.append(row);
  }
}

async function refreshHistory() {
  try {
    const runs = await api('/api/runs');
    if (Array.isArray(runs)) {
      historyRuns = runs;
      renderHistoryList();
    }
    return historyRuns;
  } catch {
    return historyRuns;
  }
}

let cachedParent = null;
async function withHistory(run) {
  if (!run.parent_id) return run;
  if (cachedParent?.id !== run.parent_id) {
    const history=await api('/api/runs/'+encodeURIComponent(run.id)+'/history',{cache:'no-store'});
    cachedParent={id:run.parent_id,...history};
  }
  return {...run,historySegments:cachedParent.segments,historyPartial:cachedParent.partial};
}

function applyRunSnapshot(run, { syncInputs = false } = {}) {
  // Never store private inbox text inside currentRun
  const { private: _ignoredPrivate, ...publicRun } = run || {};
  const follow = reading.before();
  currentRun = publicRun;
  room.snapshot(publicRun);
  profileUI.render(publicRun);
  const earlier=$('previous-version');
  earlier.hidden=!publicRun.parent_id||publicRun.status==='running';
  earlier.onclick=()=>loadRun(publicRun.parent_id);

  if (syncInputs) {
    sites.restore(publicRun.site_settings, { markTouched: false });
    materials.loadFromRun(publicRun);
  } else if (busy && Array.isArray(publicRun.resources) && publicRun.resources.length) {
    // Update live/final indexing status badges during active run polling without clobbering post-run edits
    materials.loadFromRun(publicRun);
  }

  $('welcome').hidden = true;
  if (publicRun.historyPartial) showError('有一段历史存档缺失，已保留能找到的讨论记录。');
  panel.render(publicRun);
  messages.reconcileRun(publicRun);
  questions.update(publicRun);
  delivery.refresh(publicRun);

  const running = publicRun.status === 'running';
  $('thinking').hidden = !running;
  if (running) {
    $('thinking-role').textContent = `${publicRun.active_role || '顾问'}正在思考`;
    $('thinking-task').textContent = publicRun.active_task || '';
  }
  reading.update(publicRun,follow);

  if (TERMINAL_STATUSES.has(publicRun.status)) {
    clearPolling();
    setBusy(false);
    if (publicRun.error) {
      showError(publicRun.error);
    }
    refreshHistory();
  }
}

async function pollCurrentRun(expectedId) {
  const targetId = expectedId || currentId;
  if (!targetId) return;
  const version = ++pollVersion;
  clearPolling();
  pollAbort = new AbortController();

  try {
    const run = await withHistory(await api(`/api/runs/${encodeURIComponent(targetId)}`, {
      cache: 'no-store',
      signal: pollAbort.signal,
    }));
    if (version !== pollVersion || currentId !== targetId) return;
    hideError();
    applyRunSnapshot(run, { syncInputs: false });
    if (run.status === 'running') {
      pollTimer = setTimeout(() => pollCurrentRun(targetId), 1000);
    }
  } catch (err) {
    if (err.isAbort || version !== pollVersion || currentId !== targetId) return;
    // Query failure does NOT imply backend has stopped. Keep stop & retry controls available.
    $('thinking').hidden = true;
    if (err.status === 404) {
      setBusy(false);
      showError(err.message);
      refreshHistory();
      return;
    }
    showError(`${err.message}（若任务仍在后台运行，可点击右侧重新检查状态或直接停止）`, { showRetry: true });
    if (busy) {
      showStopButton(true);
    }
  }
}

async function loadRun(id) {
  if (busy || submitting || !id) return;
  const version = ++pollVersion;
  clearPolling();
  hideError();
  delivery.close();

  try {
    const run = await withHistory(await api(`/api/runs/${encodeURIComponent(id)}`, { cache: 'no-store' }));
    if (busy || submitting || version !== pollVersion) return;

    questions.clear();setSelectedRole(run.solo||'');$('mode-label').value='';$('question').value='';drafts.clear();
    currentId = id;
    applyRunSnapshot(run, { syncInputs: true });
    renderHistoryList();

    if (run.status === 'running') {
      setBusy(true);
      showStopButton(true);
      pollCurrentRun(id);
    } else {
      setBusy(false);
    }
  } catch (err) {
    if (err.isAbort) return;
    showError(err.message);
    if (err.status === 404) refreshHistory();
  }
}

function resetToNewDiscussion() {
  if (busy || submitting || materials.isPicking()) return;
  pollVersion++;
  clearPolling();
  cachedParent=null;
  reading.reset();questions.clear();room.snapshot({});setSelectedRole('');drafts.clear();$('mode-label').value='';
  currentId = null;
  profileUI.render(null);
  currentRun = null;
  hideError();
  messages.clear();
  panel.reset();
  materials.reset();
  sites.reset();
  delivery.close();
  delivery.refresh({});
  $('welcome').hidden = false;
  $('thinking').hidden = true;
  $('question').value = '';
  syncInteractiveStates();
  renderHistoryList();
  $('question').focus();
}

async function handleSubmit(event) {
  event.preventDefault();
  if (submitting || materials.isPicking() || (busy && selectedRole)) return;
  const raw=$('question').value.trim();
  const typed=raw.match(/^[@＠](个人分析|职业匹配|行业分析|学习规划)\s*/);
  const target=selectedRole?'':typed?.[1]||$('mode-label').value;
  const goal=typed&&!selectedRole?raw.slice(typed[0].length).trim():raw;
  const sentTo=target ? {client_id:crypto.randomUUID(),input:typed?'typed':'picker'} : null;
  if(busy&&goal&&currentId){
    $('send').disabled=true;
    try{
      const receipt=await room.post({type:'public',intent_router:intentSwitch.checked,target,text:goal,mention_trace:sentTo,reply_key:questions.key(target)});
      if (target && (receipt?.target!==target || receipt?.delivery?.client_id!==sentTo.client_id)) throw new Error('指定顾问未确认收件，请检查讨论记录。');
      questions.clear();$('question').value='';$('mode-label').value='';
      await pollCurrentRun();
    }catch(e){
      if(/本轮已经结束/.test(e.message)&&currentId){
        await pollCurrentRun(currentId);
        if(!busy&&$('question').value.trim()===raw)return handleSubmit(event);
      }
      showError(e.message);
    }
    finally{syncInteractiveStates();}
    return;
  }
  if (!goal) {
    $('question').focus();
    return;
  }
  if (goal.length > LIMITS.MAX_GOAL_LEN) {
    showError(`问题长度不能超过 ${LIMITS.MAX_GOAL_LEN} 字。`);
    return;
  }

  // If user pasted a material path/URL without clicking Add, commit it first so they can verify scope
  if (materials.commitPendingInput()) return;

  const maxTurns = panel.getMaxTurns();
  if (!selectedRole && (maxTurns < LIMITS.GROUP_MIN_TURNS || maxTurns > LIMITS.MAX_TURNS)) {
    showError(`后台执行步数上限需为 ${LIMITS.GROUP_MIN_TURNS}–${LIMITS.MAX_TURNS} 的整数。`);
    return;
  }

  const { resources, names } = materials.getPayload();
  const isFollowUp = Boolean(currentId);
  const payload = {
    start_analysis: true, pace: $('pace').value,
    ...(!selectedRole ? {intent_router:intentSwitch.checked} : {}),
    goal,
    role: selectedRole || null,
    parent_id: currentId || null,
    mention: target, mention_trace:sentTo, reply_key:questions.key(target),
    max_turns: maxTurns,
    resources,
    names,
  };

  const reqSites = sites.getForRequest(isFollowUp);
  if (reqSites !== undefined) {
    payload.site_settings = reqSites;
  }

  const bodyStr = JSON.stringify(payload);
  if (byteLength(bodyStr) > LIMITS.MAX_PAYLOAD_BYTES) {
    showError('提交内容超过 80,000 字节上限，请精简问题或减少资料清单后再提交。');
    return;
  }

  hideError();
  submitting = true;
  syncInteractiveStates();
  $('send').textContent = '正在创建…';

  try {
    const job = await api('/api/runs', {
      method: 'POST',
      body: bodyStr,
      timeoutMs: 25000,
    });
    if (!job?.id) {
      throw new Error('服务未返回有效任务编号。');
    }

    if (target && (job.target!==target || job.client_id!==sentTo.client_id)) throw new Error('这条消息没有取得指定顾问的回执，请刷新历史记录核对。');
    pollVersion++;
    clearPolling();
    questions.clear();currentId = job.id;
    $('mode-label').value='';
    currentRun = null;
    submitting = false;
    sites.restore(sites.getSettings(), { markTouched: false });
    materials.setDrawerOpen(false);
    setBusy(true);

    $('welcome').hidden = true;
    $('question').value = '';
      delivery.close();
    delivery.refresh({});
    if (!isFollowUp) {
      messages.clear();
    }
    messages.appendOptimisticUser(goal);
    $('thinking').hidden = false;
    $('thinking-role').textContent = `${selectedRole || '个人分析'}正在思考`;
    $('thinking-task').textContent = goal;
    showStopButton(true);

    pollCurrentRun(job.id);
    refreshHistory();
  } catch (err) {
    submitting = false;
    setBusy(false);

    if (err.isTimeout || err.isNetworkError) {
      // Check history once instead of auto-retrying POST (prevents duplicate paid runs)
      const runs = await refreshHistory();
      const runningJob = runs.find(r => r.status === 'running');
      if (runningJob) {
        showError('创建请求连接中断，但检测到后台已有正在运行的讨论，已为你切换至该任务。');
        loadRun(runningJob.id);
        return;
      }
      showError(`${err.message} 请先确认历史列表中没有重复任务后再决定是否重新提交。`);
      return;
    }

    showError(err.message);
    if (err.status === 409) {
      refreshHistory();
    }
  } finally {
    $('send').innerHTML =
      (busy?'<span>发送</span>':'<span>开始分析</span>') +
      '<svg class="icon icon-sm" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12h14M13 6l6 6-6 6"/></svg>';
  }
}

async function handleStop() {
  if (!busy || !currentId || $('stop').disabled) return;
  const targetId = currentId;
  pollVersion++;
  clearPolling();
  $('stop').disabled = true;
  $('stop-label').textContent = '正在停止…';
  hideError();

  try {
    const stoppedRun = await api(`/api/runs/${encodeURIComponent(targetId)}/stop`, {
      method: 'POST',
    });
    if (currentId !== targetId) return;
    applyRunSnapshot(await withHistory(stoppedRun), { syncInputs: false });

    // Follow-up GET to confirm final server snapshot and any pending inbox questions
    try {
      const confirmed = await api(`/api/runs/${encodeURIComponent(targetId)}`, { cache: 'no-store' });
      if (currentId === targetId) {
        applyRunSnapshot(await withHistory(confirmed), { syncInputs: false });
      }
    } catch {
      // Already rendered the stop response safely
    }
  } catch (err) {
    showError(`未能确认停止状态，正在重新核对：${err.message}`, { showRetry: true });
    showStopButton(true);
    pollCurrentRun(targetId);
  }
}

function handleExportJson() {
  if (!currentRun || busy || submitting) return;
  // Defense-in-depth: strip any private property before exporting developer JSON
  const { private: _omitPrivate, historySegments: _localPlayback, ...safeRun } = currentRun;
  const blob = new Blob([JSON.stringify(safeRun, null, 2)], { type: 'application/json;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = `${sanitizeFilename(`jnit-${(currentId || 'run').slice(0, 8)}`)}.json`;
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1500);
}

function closeMobileDrawers() {
  document.body.classList.remove('sidebar-open', 'context-open');
  $('context-toggle')?.setAttribute('aria-expanded', 'false');
}

// Event Wiring
$('question').addEventListener('input',e=>{
  if(!selectedRole&&/^[@＠]$/.test(e.target.value.trim())){
    try { $('mode-label').showPicker?.(); } catch {}
  }
});
$('mode-label').addEventListener('change',()=>{
  $('question').value=$('question').value.replace(/^\s*[@＠]\s*/,'');
  $('question').focus();
});
$('composer').addEventListener('submit', handleSubmit);
$('stop').addEventListener('click', handleStop);
$('new').addEventListener('click', () => {
  closeMobileDrawers();
  resetToNewDiscussion();
});
$('export').addEventListener('click', handleExportJson);
$('open-report').addEventListener('click', () => {
  if (currentRun?.report) {
    closeMobileDrawers();
    delivery.openReport(currentRun.report, null);
  }
});

$('dev-mode').addEventListener('click', () => {
  const on = document.body.classList.toggle('developer');
  $('dev-mode').setAttribute('aria-pressed', String(on));
  $('dev-mode').textContent = on ? '退出答辩模式' : '答辩模式';
});

$('poll-retry').addEventListener('click', () => {
  if (!currentId) return;
  hideError();
  pollCurrentRun(currentId);
});
$('error-dismiss').addEventListener('click', hideError);

document.querySelectorAll('[data-role]').forEach(btn => {
  btn.addEventListener('click', () => {
    if (submitting || (busy&&selectedRole) || (busy && !currentRun)) return;
    if(busy)return;
    if(currentId && selectedRole!==btn.dataset.role){
      resetToNewDiscussion();
    }
    room.open(btn.dataset.role);
    closeMobileDrawers();
    $('question').focus();
  });
});

document.querySelectorAll('[data-question]').forEach(btn => {
  btn.addEventListener('click', () => {
    if (busy || submitting) return;
    $('question').value = btn.dataset.question;
    materials.syncFromQuestion();
    $('question').focus();
  });
});

// Mobile/Medium responsive drawers
$('sidebar-toggle')?.addEventListener('click', () => {
  document.body.classList.toggle('sidebar-open');
  document.body.classList.remove('context-open');
});
$('sidebar-close')?.addEventListener('click', closeMobileDrawers);
$('sidebar-backdrop')?.addEventListener('click', closeMobileDrawers);

$('context-toggle')?.addEventListener('click', () => {
  const open = document.body.classList.toggle('context-open');
  document.body.classList.remove('sidebar-open');
  $('context-toggle').setAttribute('aria-expanded', String(open));
});
$('context-close')?.addEventListener('click', closeMobileDrawers);
$('context-backdrop')?.addEventListener('click', closeMobileDrawers);

// Clean up timers & in-flight browser fetches on page leave (does not stop backend task)
window.addEventListener('pagehide', () => {
  clearPolling();
  questions.clear();
});

// Bootstrapping
setSelectedRole('');
panel.reset();
syncInteractiveStates();

api('/api/status')
  .then(status => {
    $('connection').textContent = status.configured ? 'API 已配置' : '待配置 API';
    $('connection-dot').classList.toggle('ready', Boolean(status.configured));
    $('connection-dot').classList.remove('offline');
    displayRouter(routerChoice ?? status.intent_router ?? true);
    sites.renderGroups(status.site_groups || {});
  })
  .catch(() => {
    $('connection').textContent = '服务未连接';
    $('connection-dot').classList.remove('ready');
    $('connection-dot').classList.add('offline');
  });

refreshHistory().then(history=>{
  const wanted=new URL(location.href).searchParams.get('run');
  if(wanted&&history.some(item=>item.id===wanted))loadRun(wanted);
});
