import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import {
  esc,
  safeUrl,
  externalLink,
  markdown,
  prettyNumber,
  formatMinutesAsHours,
  formatHours,
  byteLength,
} from '../js/format.js';
import {
  normalizeLocation,
  extractMessageAddresses,
  serializeResourcesForRequest,
  hydrateResourcesFromRun,
} from '../js/materials.js';
import {
  parseAndValidateSiteSettings,
  emptySiteSettings,
} from '../js/sites.js';
import { computeRunStats } from '../js/panel.js';
import { turnSignature } from '../js/messages.js';
import {
  renderPersonalProfileHtml,
  renderLearningPlanHtml,
  renderSectionHtml,
  renderOverviewHtml,
  buildExportDocument,
} from '../deliveries.js';

test('XSS escaping and HTTP(S)-only external URL sanitization', () => {
  const payload = '<script>alert(1)</script><img src=x onerror=alert(2)>';
  const escaped = esc(payload);
  assert.ok(!escaped.includes('<script>'));
  assert.ok(!escaped.includes('<img'));

  assert.equal(safeUrl('javascript:alert(1)'), '');
  assert.equal(safeUrl('data:text/html,<script>alert(1)</script>'), '');
  assert.equal(safeUrl('file:///C:/Windows/win.ini'), '');
  assert.equal(safeUrl('https://example.com/job?id=1&a=2'), 'https://example.com/job?id=1&a=2');

  const badLink = externalLink('javascript:alert(1)', '<b>点我</b>');
  assert.ok(!badLink.includes('<a '));
  assert.ok(!badLink.includes('<b>'));

  const md = markdown('测试 [恶意](javascript:alert(1)) 与 [正常](https://example.org/p?x=1) <script>x</script>');
  assert.ok(!md.includes('<script>'));
  assert.ok(!md.includes('href="javascript:'));
  assert.equal((md.match(/<a\b/g) || []).length, 1);
  assert.ok(md.includes('href="https://example.org/p?x=1"'));
});

test('Materials extraction, dedupe, category preservation, explicit empty [], legacy hydration', () => {
  assert.equal(normalizeLocation('  "D:\\示例资料\\项目"  '), 'D:\\示例资料\\项目');

  const addrs = extractMessageAddresses('请参考 https://github.com/demo/repo 和 D:\\示例资料\\项目，以及 C:/notes/a.md。');
  assert.ok(addrs.has('https://github.com/demo/repo'));
  assert.ok(addrs.has('D:\\示例资料\\项目'));
  assert.ok(addrs.has('C:/notes/a.md'));

  // Explicit empty array when cleared
  assert.deepEqual(serializeResourcesForRequest([]), []);

  const serialized = serializeResourcesForRequest([
    { location: 'D:\\示例资料\\项目', label: '项目', category: 'project', status: 'ready', fromMessage: true },
    { location: 'D:\\示例资料\\项目', label: '重复项', category: 'course' },
    { location: 'https://example.com/paper', category: 'invalid_cat' },
  ]);
  assert.equal(serialized.length, 2);
  assert.deepEqual(serialized[0], { location: 'D:\\示例资料\\项目', label: '项目', category: 'project' });
  assert.deepEqual(serialized[1], { location: 'https://example.com/paper' });

  // Legacy run.materials compatibility
  const hydrated = hydrateResourcesFromRun({ materials: 'D:\\旧资料目录' });
  assert.equal(hydrated.length, 1);
  assert.equal(hydrated[0].location, 'D:\\旧资料目录');
});

test('Site settings validation rejects schemes, paths, queries, >24 hosts', () => {
  const ok = parseAndValidateSiteSettings({
    '职业匹配': 'TALENT.ALIBABA.COM, job.chinatelecom.com.cn\ntalent.alibaba.com',
    '行业分析': '',
    '学习规划': 'fastapi.tiangolo.com',
  });
  assert.equal(ok.ok, true);
  assert.deepEqual(ok.settings['职业匹配'], ['talent.alibaba.com', 'job.chinatelecom.com.cn']);
  assert.deepEqual(ok.settings['行业分析'], []);
  assert.deepEqual(ok.settings['学习规划'], ['fastapi.tiangolo.com']);

  for (const bad of [
    'https://talent.alibaba.com',
    'talent.alibaba.com/jobs',
    'site:alibaba.com',
    '*.alibaba.com',
    'localhost',
  ]) {
    const res = parseAndValidateSiteSettings({ ...emptySiteSettings(), '职业匹配': bad });
    assert.equal(res.ok, false, `Expected rejection for ${bad}`);
  }

  const tooMany = Array.from({ length: 25 }, (_, i) => `a${i}.example.com`).join(',');
  assert.equal(parseAndValidateSiteSettings({ ...emptySiteSettings(), '行业分析': tooMany }).ok, false);
});

test('Run metrics prefers backend run.metrics and never fabricates tokens for searches', () => {
  const fromMetrics = computeRunStats({
    metrics: { seconds: 12.45, input: 1000, output: 350, searches: 3, retries: 1, truncated: 0 },
    calls: [{ tool: 'site_search' }, { usage: { total_tokens: 99999 } }],
  });
  assert.equal(fromMetrics.totalTokens, 1350);
  assert.equal(fromMetrics.seconds, 12.45);
  assert.equal(fromMetrics.searches ?? fromMetrics.searchCount, 3);
  assert.equal(fromMetrics.retries, 1);

  const searchOnly = computeRunStats({
    calls: [{ tool: 'site_search', query: 'abc' }],
  });
  assert.equal(searchOnly.totalTokens, null);
  assert.equal(searchOnly.searchCount, 1);
  assert.equal(searchOnly.modelCallCount, 0);
});

test('turnSignature detects in-place revisions (superseded, replaced_by, initial_next_dispatch)', () => {
  const base = {
    turn: 1,
    role: '职业匹配',
    answer: '初始判断',
    next_role: '行业分析',
    artifact: { findings: [{ id: 'A1F1', state: 'supported', statement: '本科以上' }] },
  };
  const revised = {
    ...base,
    next_role: '学习规划',
    initial_next_dispatch: { id: 'D2', role: '行业分析' },
    artifact: { findings: [{ id: 'A1F1', state: 'superseded', replaced_by: 'A3F1', statement: '本科以上' }] },
  };
  assert.notEqual(turnSignature(base), turnSignature(revised));
});

test('Personal Profile Dossier renders deterministic grade counts and data buckets without leaking export-only controls', () => {
  const personalSection = {
    agent: 'personal',
    role: '个人分析',
    title: '个人能力画像',
    summary: '具备 Python 后端课程项目基础，待补压测与分工记录。',
    turns: [1, 4],
    data: {
      background: ['A1F1'],
      projects: ['A1F2'],
      knowledge: ['A1F3'],
      papers: [],
      other: [],
    },
    findings: [
      { id: 'A1F1', topic: '背景', claim: '计算机大三在读', grade: '自述', basis: '简历自述', refs: ['C1'], quote: '' },
      { id: 'A1F2', topic: '项目', claim: '实现 Redis 缓存模块 <script>bad()</script>', grade: '原文支持', basis: '源码核验', refs: ['C2'], quote: '' },
      { id: 'A1F3', topic: '知识', claim: '掌握 Python 异步编程', grade: '约定', basis: '课程资料约定', refs: ['C3'], quote: '' },
    ],
    sources: [],
    reviews: [{ turn: 3, summary: '建议核实项目并发测试指标。' }],
    changes: ['更新了项目分工说明。'],
    limitations: ['缺少本人压测报告。'],
  };

  const uiHtml = renderPersonalProfileHtml(personalSection, { isExport: false });
  assert.ok(uiHtml.includes('原文支持 1'));
  assert.ok(uiHtml.includes('自述 1'));
  assert.ok(uiHtml.includes('约定 1'));
  assert.ok(uiHtml.includes('profile-bg-grid'));
  assert.ok(uiHtml.includes('skill-grid'));
  assert.ok(uiHtml.includes('exp-timeline'));
  assert.ok(!uiHtml.includes('论文与科研')); // empty bucket omitted
  assert.ok(!uiHtml.includes('<script>bad()</script>'));
  assert.ok(uiHtml.includes('定位到第 4 轮查看本地依据'));

  const exportHtml = renderPersonalProfileHtml(personalSection, { isExport: true });
  assert.ok(!exportHtml.includes('jump-turn-btn'));
});

test('Learning Plan keeps minutes vs hours exact and preserves unknown values', () => {
  assert.equal(formatMinutesAsHours(90), '1.5 h');
  assert.equal(formatHours(15), '15 h');
  assert.equal(prettyNumber(null), '未知');

  const learningHtml = renderLearningPlanHtml({
    budget: { weeks: 6, weekly: 8, reserve: 20, available: 48, confirmed: ['weekly'] },
    routes: [
      {
        name: '后端实习冲刺',
        goal: '补齐项目验收',
        risk: '时间较紧',
        hours: 54,
        minimum_weeks: 7,
        shortfall: 6,
        minutes: [600, 900, 600, 600], // 2700 min = 45 h
        buffer_minutes: 540, // 9 h
      },
    ],
    chosen: '后端实习冲刺',
    project: '构建可复现的任务调度服务',
    switch: '若第 3 周仍未通过并发测试则转做基础版',
    diagnosis: [{ name: 'SQL 优化', state: '先测', why: '尚无索引调优证据', diagnose: '执行计划分析题', fail: '补练 3 小时', refs: ['A1F2'] }],
    tasks: [{ id: 'T1', name: '接口压测', minutes: 180, output: '压测报告', gate: 'P95 < 100ms', fail: '定位慢查询', refs: ['A2F1'] }],
    schedule: [{ week: 7, work: 360, slack: 120, parts: [{ id: 'T1', minutes: 180 }] }],
    resources: [
      {
        id: 'R1',
        title: 'FastAPI 官方文档',
        url: 'https://fastapi.tiangolo.com/tutorial/',
        chapter: '异步并发章节',
        use: '掌握依赖注入与测试',
        hours: null,
        fee: '免费公开文档',
        time_quote: '',
        alternative: '本地跑通 3 个最小接口',
      },
    ],
    checks: [{ task: 'T1', verdict: '待验证', reason: '未见压测日志', next: '补充原始输出' }],
    review: [],
  });

  assert.ok(learningHtml.includes('45 h')); // 2700 / 60
  assert.ok(learningHtml.includes('9 h')); // 540 / 60
  assert.ok(learningHtml.includes('54 h')); // hours directly
  assert.ok(learningHtml.includes('48 h')); // available directly
  assert.ok(learningHtml.includes('6 h')); // shortfall directly
  assert.ok(learningHtml.includes('第 7 周 · 延期')); // week 7 > budget.weeks 6
  assert.ok(learningHtml.includes('净投入 6 h · 预留缓冲 2 h')); // 360/60, 120/60
  assert.ok(learningHtml.includes('标称时长待核'));
  assert.ok(learningHtml.includes('通过线是练习目标，企业实际要求请核对目标岗位原文'));
});

test('Overview & offline standalone export HTML expand details, escape HTML, and exclude private strings', () => {
  const report = {
    status: 'needs_revision',
    missing: ['行业分析'],
    incomplete: [3],
    sections: [
      {
        agent: 'career',
        role: '职业匹配',
        title: '岗位与能力差距',
        summary: '建议优先投递后端实习 <b>测试</b>',
        turns: [2],
        data: { directions: [], jobs: [], duties: [], eligibility: ['A2F1'], skills: [], fit: [], gaps: [], decision: [] },
        findings: [
          {
            id: 'A2F1',
            topic: '资格与门槛',
            claim: '本科及以上学历',
            grade: '原文支持',
            basis: '官网 JD',
            refs: ['S1'],
            quote: '学历要求：本科及以上<script>x</script>',
          },
        ],
        sources: [{ id: 'S1', title: '某招聘页', url: 'https://talent.example.com/1', date: '2026-12-01' }],
        reviews: [],
        changes: [],
        limitations: ['待核实实习时长'],
      },
    ],
  };

  const overview = renderOverviewHtml(report, { isExport: true });
  const section = renderSectionHtml(report.sections[0], { isExport: true });
  const doc = buildExportDocument({
    title: '职业发展综合报告 <img src=x>',
    subtitle: '离线测试',
    bodyHtml: overview + section,
    cssText: '.paper{color:#2a2630}',
  });

  assert.ok(doc.startsWith('<!doctype html>'));
  assert.ok(doc.includes('<details open class="claim-trace">'));
  assert.ok(doc.includes('缺席角色：行业分析'));
  assert.ok(doc.includes('第 3 轮交付格式存在异常'));
  assert.ok(!doc.includes('<script>x</script>'));
  assert.ok(!doc.includes('<img src=x>'));
  assert.ok(!doc.includes('<b>测试</b>'));
  assert.ok(byteLength(doc) > 200);
});

test('JobNavigator theme uses indigo accents and standalone offline export embeds deliveries.css', () => {
  const webDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
  const styleCss = fs.readFileSync(path.join(webDir, 'style.css'), 'utf8');
  const deliveriesCss = fs.readFileSync(path.join(webDir, 'deliveries.css'), 'utf8');

  assert.match(styleCss, /--brand-gradient:\s*linear-gradient/);
  assert.match(styleCss, /--bg-base:\s*#f4f5f7/);
  assert.equal(/(?:linear|radial|conic)-gradient\s*\(/i.test(deliveriesCss), false);

  const offlineHtml = buildExportDocument({
    title: '离线可独立打开报告',
    subtitle: '含内联 deliveries.css',
    bodyHtml: renderOverviewHtml({
      status: 'completed',
      missing: [],
      incomplete: [],
      sections: [],
    }, { isExport: true }),
    cssText: deliveriesCss,
  });
  assert.ok(offlineHtml.includes('.profile-header'));
  assert.ok(!offlineHtml.includes('/assets/'));
});
