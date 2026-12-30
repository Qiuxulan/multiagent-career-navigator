/** Site allowlist validation, inheritance tracking, and dialog controller. */
import { DOMAIN_RE, LIMITS, SITE_ROLES } from './constants.js';

export function emptySiteSettings() {
  return {
    '职业匹配': [],
    '行业分析': [],
    '学习规划': [],
  };
}

export function normalizeSiteSettings(raw) {
  const result = emptySiteSettings();
  if (!raw || typeof raw !== 'object') return result;
  for (const role of SITE_ROLES) {
    const list = raw[role];
    if (Array.isArray(list)) {
      result[role] = [...new Set(list.map(x => String(x || '').trim().toLowerCase()).filter(Boolean))];
    }
  }
  return result;
}

export function parseAndValidateSiteSettings(rawTextByRole) {
  const next = emptySiteSettings();
  for (const role of SITE_ROLES) {
    const text = String(rawTextByRole?.[role] ?? '').trim().toLowerCase();
    const tokens = text ? text.split(/[,，、;\s]+/).filter(Boolean) : [];
    const hosts = [...new Set(tokens)];
    if (hosts.length > LIMITS.MAX_HOSTS_PER_ROLE) {
      return {
        ok: false,
        role,
        error: `${role}最多填写 ${LIMITS.MAX_HOSTS_PER_ROLE} 个域名。`,
      };
    }
    for (const host of hosts) {
      if (host.length > LIMITS.MAX_HOST_LEN || !DOMAIN_RE.test(host)) {
        return {
          ok: false,
          role,
          error: `${role}存在无效域名「${host.slice(0, 48)}」：请只填纯域名（如 job.chinatelecom.com.cn），不要带协议、路径或搜索语法。`,
        };
      }
    }
    next[role] = hosts;
  }
  return { ok: true, settings: next };
}

export function createSitesController({
  openBtn,
  openLabelEl,
  dialogEl,
  formEl,
  jobEl,
  industryEl,
  learningEl,
  groupsEl,
  errorEl,
  defaultBtn,
  cancelBtn,
  cancelTopBtn,
  getBusy,
}) {
  let settings = emptySiteSettings();
  let touched = false;

  const fieldByRole = {
    '职业匹配': jobEl,
    '行业分析': industryEl,
    '学习规划': learningEl,
  };

  function updateButton() {
    const count = SITE_ROLES.reduce((sum, role) => sum + (settings[role]?.length || 0), 0);
    openBtn.classList.toggle('has-badge', count > 0);
    openLabelEl.textContent = count > 0 ? `已指定网站 (${count})` : '检索网站';
  }

  function restore(nextSettings, { markTouched = false } = {}) {
    settings = normalizeSiteSettings(nextSettings);
    touched = markTouched;
    updateButton();
  }

  function reset() {
    restore(emptySiteSettings(), { markTouched: false });
  }

  function renderGroups(siteGroups) {
    groupsEl.replaceChildren();
    for (const [group, sites] of Object.entries(siteGroups || {})) {
      const p = document.createElement('p');
      p.textContent = `${group}：${(sites || []).join('、')}`;
      groupsEl.append(p);
    }
  }

  /**
   * For new runs (parentId === null): always send explicit site_settings.
   * For follow-ups (parentId !== null): omit site_settings when untouched so backend inherits parent's setting;
   * if user applied changes or restored defaults, explicitly send site_settings.
   */
  function getForRequest(isFollowUp) {
    if (isFollowUp && !touched) return undefined;
    return normalizeSiteSettings(settings);
  }

  openBtn.addEventListener('click', () => {
    if (getBusy()) return;
    jobEl.value = (settings['职业匹配'] || []).join('\n');
    industryEl.value = (settings['行业分析'] || []).join('\n');
    learningEl.value = (settings['学习规划'] || []).join('\n');
    errorEl.textContent = '';
    dialogEl.showModal();
  });

  defaultBtn.addEventListener('click', () => {
    jobEl.value = '';
    industryEl.value = '';
    learningEl.value = '';
    errorEl.textContent = '';
  });

  const closeDialog = () => dialogEl.close();
  cancelBtn.addEventListener('click', closeDialog);
  cancelTopBtn?.addEventListener('click', closeDialog);

  formEl.addEventListener('submit', e => {
    e.preventDefault();
    const res = parseAndValidateSiteSettings({
      '职业匹配': jobEl.value,
      '行业分析': industryEl.value,
      '学习规划': learningEl.value,
    });
    if (!res.ok) {
      errorEl.textContent = res.error;
      fieldByRole[res.role]?.focus();
      return;
    }
    restore(res.settings, { markTouched: true });
    dialogEl.close();
  });

  updateButton();

  return {
    restore,
    reset,
    renderGroups,
    getForRequest,
    getSettings: () => normalizeSiteSettings(settings),
  };
}
