/** Material list pure helpers and UI controller (explicit reading scope, never reads file contents). */
import { LIMITS, VALID_CATEGORIES } from './constants.js';
import { api } from './api.js';

export function normalizeLocation(raw) {
  if (typeof raw !== 'string') return '';
  return raw.trim().replace(/^["'“”]+|["'“”]+$/g, '').trim();
}

export function defaultLabelForLocation(location) {
  if (!location) return '';
  if (/^https?:\/\//i.test(location)) {
    try {
      const u = new URL(location);
      const path = u.pathname && u.pathname !== '/' ? u.pathname : '';
      return (u.hostname + path).slice(0, 120);
    } catch {
      return location.slice(0, 120);
    }
  }
  const parts = location.split(/[\\/]/).filter(Boolean);
  return (parts[parts.length - 1] || location).slice(0, 120);
}

export function extractMessageAddresses(text) {
  const result = new Set();
  if (typeof text !== 'string' || !text) return result;
  const pattern = /https?:\/\/[^\s<>"'，。；）\u3000]+|[A-Za-z]:[\\/][^\r\n"“”'，。；]+/g;
  for (const match of text.matchAll(pattern)) {
    const loc = normalizeLocation(match[0].replace(/[;)）]+$/g, ''));
    if (loc && loc.length <= LIMITS.MAX_LOCATION_LEN) {
      result.add(loc);
    }
  }
  return result;
}

export function serializeResourcesForRequest(items) {
  const out = [];
  const seen = new Set();
  for (const item of items || []) {
    const location = normalizeLocation(item?.location);
    if (!location || location.length > LIMITS.MAX_LOCATION_LEN || seen.has(location)) continue;
    seen.add(location);
    const entry = { location };
    if (typeof item.label === 'string' && item.label.trim()) {
      entry.label = item.label.trim().slice(0, 160);
    }
    if (typeof item.category === 'string' && VALID_CATEGORIES.has(item.category)) {
      entry.category = item.category;
    }
    out.push(entry);
    if (out.length >= LIMITS.MAX_RESOURCES) break;
  }
  return out;
}

export function hydrateResourcesFromRun(run) {
  if (Array.isArray(run?.resources) && run.resources.length > 0) {
    return run.resources.map(r => ({ ...r }));
  }
  if (typeof run?.materials === 'string' && run.materials.trim()) {
    const location = normalizeLocation(run.materials);
    if (location) {
      return [{ location, label: defaultLabelForLocation(location), category: 'mixed' }];
    }
  }
  return [];
}

function statusTextForItem(item, busy) {
  if (item.status === 'ready') {
    const discovered = item.discovered ?? item.file_count ?? 0;
    return `已索引 ${item.file_count ?? 0} / ${discovered} 份`;
  }
  if (item.status === 'deferred') return '已登记，待按需读取';
  if (item.status === 'error') return `读取失败 · ${item.error || '请检查路径'}`;
  if (busy) return '本次分析正在处理';
  return item.fromMessage ? '来自问题文本 · 点击开始分析后处理' : '未读取 · 点击开始分析后处理';
}

export function createMaterialsController({
  countEl,
  chipsEl,
  listEl,
  drawerEl,
  toggleBtn,
  inputEl,
  addBtn,
  pickFolderBtn,
  pickFilesBtn,
  nameEl,
  statusEl,
  questionEl,
  getBusy,
  onPickingChange,
}) {
  let items = [];
  let dismissedMessageLocations = new Set();
  let picking = false;

  function setStatus(msg) {
    if (statusEl) statusEl.textContent = msg || '';
  }

  function setDrawerOpen(open) {
    drawerEl.hidden = !open;
    toggleBtn.setAttribute('aria-expanded', String(open));
    toggleBtn.querySelector('#material-action').textContent = open ? '收起 ▴' : '展开 ▾';
  }

  function render() {
    const busy = getBusy();
    const disabled = busy || picking;
    countEl.textContent = String(items.length);

    inputEl.disabled = disabled;
    addBtn.disabled = disabled;
    pickFolderBtn.disabled = disabled;
    pickFilesBtn.disabled = disabled;
    nameEl.disabled = disabled;

    // Compact chip bar (always visible when non-empty)
    chipsEl.replaceChildren();
    listEl.replaceChildren();

    items.forEach((item, index) => {
      const label = item.label || defaultLabelForLocation(item.location) || item.location;

      const pill = document.createElement('span');
      pill.className = 'material-pill';
      pill.setAttribute('role', 'listitem');
      if (item.status) pill.dataset.status = item.status;
      if (item.fromMessage) pill.dataset.from = 'message';
      pill.title = item.location;

      const textSpan = document.createElement('span');
      textSpan.className = 'material-pill-label';
      const example=/[\\/]examples[\\/](retail|booking|search)[\\/]?$/i.test(item.location);
      const count=item.file_count??item.discovered;
      textSpan.textContent = (example?'示例 · ':'')+label+(Number.isInteger(count)?' · '+count+' 份':'');
      pill.append(textSpan);

      if (item.fromMessage) {
        const tag = document.createElement('span');
        tag.className = 'material-pill-tag';
        tag.textContent = '问题中';
        pill.append(tag);
      }

      const rmChip = document.createElement('button');
      rmChip.type = 'button';
      rmChip.className = 'material-pill-remove';
      rmChip.textContent = '×';
      rmChip.setAttribute('aria-label', `移除 ${label}`);
      rmChip.disabled = disabled;
      rmChip.onclick = () => removeAt(index);
      pill.append(rmChip);
      chipsEl.append(pill);

      // Detailed row inside expandable drawer
      const row = document.createElement('div');
      row.className = 'material-row';
      row.setAttribute('role', 'listitem');

      const info = document.createElement('div');
      info.className = 'material-row-info';
      const title = document.createElement('strong');
      title.textContent = label;
      const locEl = document.createElement('small');
      locEl.textContent = item.location;
      const stateEl = document.createElement('small');
      stateEl.textContent = statusTextForItem(item, busy);
      info.append(title, locEl, stateEl);

      const rmRow = document.createElement('button');
      rmRow.type = 'button';
      rmRow.className = 'material-pill-remove';
      rmRow.textContent = '×';
      rmRow.setAttribute('aria-label', `移除 ${label}`);
      rmRow.disabled = disabled;
      rmRow.onclick = () => removeAt(index);

      row.append(info, rmRow);
      listEl.append(row);
    });
  }

  function removeAt(index) {
    if (getBusy() || picking) return;
    const [removed] = items.splice(index, 1);
    if (removed?.location) {
      dismissedMessageLocations.add(removed.location);
    }
    setStatus(items.length === 0 ? '清单已清空，提交后将不读取原资料。' : '');
    render();
  }

  function addLocation(raw, { fromMessage = false, category = undefined } = {}) {
    const location = normalizeLocation(raw);
    if (!location) return false;
    if (location.length > LIMITS.MAX_LOCATION_LEN) {
      setStatus(`资料位置不能超过 ${LIMITS.MAX_LOCATION_LEN} 个字符。`);
      return false;
    }
    if (!fromMessage) {
      // Explicit user re-add clears any prior dismissal
      dismissedMessageLocations.delete(location);
    }
    if (items.some(r => r.location === location)) {
      if (!fromMessage) setStatus('该资料已在清单中（已自动去重）。');
      return false;
    }
    if (items.length >= LIMITS.MAX_RESOURCES) {
      setStatus(`单次最多添加 ${LIMITS.MAX_RESOURCES} 份资料。`);
      return false;
    }
    const entry = {
      location,
      label: defaultLabelForLocation(location),
      fromMessage,
    };
    if (category && VALID_CATEGORIES.has(category)) {
      entry.category = category;
    }
    items.push(entry);
    render();
    return true;
  }

  function syncFromQuestion() {
    if (getBusy() || picking) return;
    const addresses = extractMessageAddresses(questionEl.value);
    items = items.filter(r => !r.fromMessage || addresses.has(r.location));
    for (const loc of addresses) {
      if (!dismissedMessageLocations.has(loc)) {
        addLocation(loc, { fromMessage: true });
      }
    }
    render();
  }

  async function pick(mode) {
    if (getBusy() || picking) return;
    picking = true;
    onPickingChange?.(true);
    setStatus('请在系统窗口中选择资料（可随时取消）…');
    render();
    try {
      const result = await api('/api/materials/pick', {
        method: 'POST',
        body: JSON.stringify({ mode }),
      });
      if (result.cancelled) {
        setStatus('已取消选择，原有资料清单保持不变。');
      } else {
        const pickedPaths = Array.isArray(result.paths) && result.paths.length
          ? result.paths
          : (result.path ? [result.path] : []);
        let added = 0;
        for (const p of pickedPaths) {
          if (addLocation(p)) added++;
        }
        setStatus(
          added > 0
            ? `已登记 ${added} 项位置（尚未读取），检查清单后点击“开始分析”。`
            : '所选资料已在清单中（已去重）。'
        );
      }
    } catch (err) {
      setStatus(err.message);
    } finally {
      picking = false;
      onPickingChange?.(false);
      render();
    }
  }

  function commitPendingInput() {
    const raw = inputEl.value.trim();
    if (!raw) return false;
    addLocation(raw);
    inputEl.value = '';
    setDrawerOpen(true);
    setStatus('已加入资料清单。请核对后再点击“开始分析”。');
    return true;
  }

  function loadFromRun(run) {
    items = hydrateResourcesFromRun(run);
    dismissedMessageLocations = new Set();
    nameEl.value = run?.names || '';
    setStatus('');
    render();
  }

  function reset() {
    items = [];
    dismissedMessageLocations = new Set();
    inputEl.value = '';
    nameEl.value = '';
    setStatus('');
    setDrawerOpen(false);
    render();
  }

  function getPayload() {
    return {
      resources: serializeResourcesForRequest(items),
      names: nameEl.value.trim().slice(0, LIMITS.MAX_NAMES_LEN),
    };
  }

  // Event bindings
  toggleBtn.addEventListener('click', () => setDrawerOpen(drawerEl.hidden));
  drawerEl.addEventListener('keydown', e => {
    if (e.key === 'Escape') {
      setDrawerOpen(false);
      toggleBtn.focus();
    }
  });
  addBtn.addEventListener('click', () => {
    if (!inputEl.value.trim()) return;
    addLocation(inputEl.value);
    inputEl.value = '';
  });
  inputEl.addEventListener('keydown', e => {
    if (e.key === 'Enter') {
      e.preventDefault();
      addBtn.click();
    }
  });
  pickFolderBtn.addEventListener('click', () => pick('folder'));
  pickFilesBtn.addEventListener('click', () => pick('files'));
  questionEl.addEventListener('input', syncFromQuestion);

  render();

  return {
    render,
    syncFromQuestion,
    commitPendingInput,
    loadFromRun,
    reset,
    getPayload,
    isPicking: () => picking,
    setDrawerOpen,
  };
}
