/** Shared constants, schema labels, limits, and inline SVG icon helpers. */

export const ROLE_TO_AGENT = {
  '个人分析': 'personal',
  '职业匹配': 'career',
  '行业分析': 'industry',
  '学习规划': 'learning',
};

export const AGENT_TO_ROLE = {
  personal: '个人分析',
  career: '职业匹配',
  industry: '行业分析',
  learning: '学习规划',
};

export const VALID_ROLES = Object.keys(ROLE_TO_AGENT);
export const SITE_ROLES = ['职业匹配', '行业分析', '学习规划'];
export const VALID_CATEGORIES = new Set(['project', 'course', 'profile', 'paper', 'mixed']);

export const DOMAIN_RE = /^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$/;

export const LIMITS = {
  MAX_PAYLOAD_BYTES: 80000,
  MAX_GOAL_LEN: 6000,
  MAX_NAMES_LEN: 500,
  MAX_RESOURCES: 100,
  MAX_LOCATION_LEN: 2000,
  MAX_INBOX_TEXT: 400,
  MAX_HOSTS_PER_ROLE: 24,
  MAX_HOST_LEN: 180,
  GROUP_MIN_TURNS: 1,
  SINGLE_MIN_TURNS: 1,
  MAX_TURNS: 40,
};

export const TERMINAL_STATUSES = new Set([
  'completed',
  'single_completed',
  'stopped',
  'turn_limit',
  'insufficient_work',
  'needs_revision',
  'error',
]);

export const RUN_STATUS_LABELS = {
  idle: '待开始',
  running: '讨论进行中',
  completed: '讨论已完成',
  single_completed: '单角色已完成',
  stopped: '已主动停止',
  turn_limit: '已达执行上限',
  insufficient_work: '协作未达目标',
  needs_revision: '仍有待修订项',
  error: '运行异常中断',
};

export const RUN_STATUS_DETAILS = {
  running: '四位顾问正在按证据接力分析，随时可停止并保留已完成轮次。',
  completed: '已完成必要协作与审查，可点击右侧成果工作台查看或导出综合报告。',
  single_completed: '单角色独立任务已完成，可打开产物或继续追问其他角色。',
  stopped: '已按你的请求停止分析并保留已完成轮次，可随时基于当前上下文追问。',
  turn_limit: '执行达到保护上限，已保留产物和待办。继续对话即可处理剩余事项。',
  insufficient_work: '有效工作或实际转交次数不足，未达到群聊协作目标，已保留现有记录。',
  needs_revision: '仍有核查、修订或恢复失败的任务尚未闭环，请结合边界提示与原记录复核。',
  error: '本次运行出现异常中断，已保留此前完成的内容，请查看错误说明后重试。',
};

export const TURN_STATUS_LABELS = {
  done: '已交付',
  partial: '部分待核',
  blocked: '缺少前提',
};

export const INTENT_LABELS = {
  feedback_respond:'回应群内提问', feedback_confirm:'确认准备时间',
  feedback_reschedule:'按新条件重排', feedback_impact:'核对方向是否受影响',
  feedback_verify_job_evidence:'复查岗位证据', feedback_revise_profile:'修订个人贡献',
  feedback_verify_premise:'复核行业前提', feedback_redesign:'重新制定计划',
  feedback_compare_roles:'重新比较方向', feedback_compare_industries:'复查行业方向',feedback_verify_skill:'复查个人能力',
  single: '独立咨询',
  profile_overview: '画像概览',
  verify_skill: '能力核查',
  revise_profile: '画像修订',
  compare_roles: '方向比较',
  check_requirements: '门槛核验',
  revise_candidates: '候选调整',
  finalize_recommendation: '综合建议',
  verify_premise: '前提核查',
  compare_paths: '路径成本',
  draft_path: '路径草案',
  revise_path: '排期修订',
  finalize_plan: '最终计划',
  audit_fit: '适配复核',
  audit_recommendation: '建议复核',
  audit_plan: '计划复核',
};

export const GRADE_ORDER = ['原文支持', '约定', '自述', '估算', '审查意见', '待核实'];

export const PERSONAL_BUCKETS = [
  ['background', '背景快照'],
  ['knowledge', '能力与知识'],
  ['projects', '项目经历'],
  ['papers', '论文与科研'],
  ['other', '其他补充'],
];

export const CAREER_BUCKETS = [
  ['directions', '候选方向'],
  ['jobs', '岗位样本'],
  ['duties', '核心职责'],
  ['eligibility', '资格与门槛'],
  ['skills', '能力要求'],
  ['fit', '匹配分析'],
  ['gaps', '能力差距'],
  ['decision', '主备方向决策'],
];

export const INDUSTRY_BUCKETS = [
  ['mapping', '职业与行业映射'],
  ['scope', '适用边界'],
  ['cases', '真实业务案例'],
  ['market', '市场与规模数据'],
  ['impact', '行业变化影响'],
  ['demand', '人才与招聘需求'],
  ['technology', '技术演进'],
  ['risks', '风险与反例'],
  ['decision', '综合判断'],
  ['verification', '进一步核查建议'],
];

export const RECOVERY_LABELS = {
  deferred: '暂缓，等待后续恢复',
  recovered: '已在第 {n} 轮恢复执行',
  failed: '仍未完成，已保留其他结果',
};

const SVG_PATHS = {
  group: '<circle cx="12" cy="5" r="2.2"/><circle cx="5" cy="17" r="2.2"/><circle cx="19" cy="17" r="2.2"/><path d="M10.6 6.8 6.4 15.1M13.4 6.8l4.2 8.3M7.2 17h9.6"/>',
  personal: '<circle cx="10" cy="8" r="3.5"/><path d="M3.5 19a6.5 6.5 0 0 1 11-4.6"/><circle cx="17.5" cy="16.5" r="2.8"/><path d="m19.6 18.6 1.9 1.9"/>',
  career: '<circle cx="12" cy="12" r="8.5"/><circle cx="12" cy="12" r="4"/><circle cx="12" cy="12" r="1.2" fill="currentColor"/>',
  industry: '<path d="M4 19h16"/><path d="M6 15 10.5 10.5 14 13.5 19.5 7.5"/><path d="M15.5 7.5h4v4"/>',
  learning: '<rect x="4" y="5" width="16" height="15" rx="2.5"/><path d="M8 3v4M16 3v4M4 10h16"/><path d="m9 15 2 2 4-4"/>',
  user: '<circle cx="12" cy="8.5" r="3.5"/><path d="M5 19.5a7 7 0 0 1 14 0"/>',
  file: '<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8Z"/><path d="M14 3v5h5"/><path d="M9 13h6M9 17h4"/>',
  arrow: '<path d="M7 17 17 7M9 7h8v8"/>',
  profile: '<rect x="4" y="3" width="16" height="18" rx="3"/><circle cx="12" cy="9.5" r="2.5"/><path d="M8 16.5a4 4 0 0 1 8 0"/>',
};

export function iconSvg(key, className = 'icon') {
  const mapped = ROLE_TO_AGENT[key] || (key === '你' ? 'user' : key);
  const body = SVG_PATHS[mapped] || SVG_PATHS.group;
  return `<svg class="${className}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${body}</svg>`;
}
