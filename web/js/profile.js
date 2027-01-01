import { api } from './api.js';

const el = (tag, text, cls) => {
  const node = document.createElement(tag);
  if (text) node.textContent = text;
  if (cls) node.className = cls;
  return node;
};
const post = (url, data) => api(url, {method: 'POST', body: JSON.stringify(data), timeoutMs: 25000});
const personal = '个人分析';

export function createProfileUI({loadRun, refreshHistory, showError, isLocked, getPace, groupSettings}) {
  const $ = id => document.getElementById(id);
  const dialog = $('profile-dialog'), bar = $('profile-bar'), body = $('profile-body');
  const actions = $('profile-actions'), error = $('profile-error');
  let pending = false;
  $('profile-close').onclick = () => dialog.close();
  dialog.addEventListener('cancel', e => { if (pending) e.preventDefault(); });

  function button(where, text, handler, primary=false) {
    const b = el('button', text, primary ? 'profile-primary' : 'profile-button');
    b.type = 'button';
    b.onclick = async () => {
      if (pending || isLocked()) return;
      pending = true;
      bar.inert = true;
      b.disabled = true;
      error.hidden = true;
      $('profile-close').disabled = true;
      try { await handler(); }
      catch (e) {
        if (dialog.open) { error.hidden = false; error.textContent = e.message; }
        else showError(e.message);
      } finally {
        pending = false;
        bar.inert = false;
        b.disabled = false;
        $('profile-close').disabled = false;
      }
    };
    where.append(b);
  }
  function open(title, note) {
    $('profile-title').textContent = title;
    body.replaceChildren(el('p', note, 'profile-note'));
    actions.replaceChildren();
    error.hidden = true;
    if (!dialog.open) dialog.showModal();
    body.scrollTop = 0;
  }
  function entry(label, text, detail) {
    const item = el('div', '', 'profile-entry');
    item.append(el('strong', label), el('p', text));
    if (detail) item.append(el('small', detail));
    body.append(item);
    return item;
  }
  function field(label, initial, max=240) {
    const wrapper = el('label', label, 'profile-field');
    const box = el(max <= 60 ? 'input' : 'textarea');
    box.maxLength = max;
    box.value = initial || '';
    wrapper.append(box);
    body.append(wrapper);
    return box;
  }
  async function navigate(id) {
    bar.hidden = true;
    dialog.close();
    await loadRun(id);
    refreshHistory();
  }
  async function launch(options) {
    const result = await post('/api/runs', {start_analysis:true, pace:getPace(), ...options});
    await navigate(result.id);
  }
  function edit(run, doc, section, row, index) {
    if (section === 'projects') {
      const title = row ? '编辑项目 · ' + row.name : '补充项目经历';
      open(title, '确认后的项目摘要将随能力一起传入群聊，仅展示筛选和编辑后的内容，不暴露本机路径。');
      const name = field('项目名称', row?.name, 60);
      const context = field('业务背景与输入', row?.context, 200);
      const work = field('实际实现与本人分工', row?.work, 240);
      const outcome = field('可复核结果与边界', row?.outcome, 200);
      button(actions, '返回', () => editor(run, doc));
      button(actions, '保存为新草稿', () => launch({
        goal:title, role:personal, parent_id:run.id, profile_action:'edit',
        edit:{section:'projects', item_id:row?.item_id, add:!row,
              name:name.value, context:context.value, work:work.value, outcome:outcome.value}
      }), true);
      name.focus();
      return;
    }
    const skill = section === 'skills';
    const title = row ? '编辑' + (skill ? row.name : '简历第 ' + (index+1) + ' 条') : '补充个人能力';
    open(title, skill ? '手动更正会标记为自述。需要核验时请在个人分析中补充材料并提问。'
      : '仅改写这条简历，原有能力不变。新表述需要重新核实。');
    const name = !row ? field('能力名称','',60) : null;
    const text = field(skill ? '个人分工与能力' : '简历表述', skill ? row?.basis : row?.text);
    button(actions, '返回', () => editor(run, doc));
    button(actions, '保存为新草稿', () => launch({
      goal:title, role:personal, parent_id:run.id, profile_action:'edit',
      edit:{section, item_id:row?.item_id, text:text.value, add:!row, name:name?.value}
    }), true);
    text.focus();
  }
  function editor(run, doc) {
    const saved = run.confirmed_profile;
    open('编辑个人画像', saved ? '已确认的版本保持不变。修改会生成新草稿。'
      : '勾选希望传入群聊的能力与具体项目经历；未勾选项、简历和原始对话不会直接进入群聊。');
    const checks = [];
    const projectChecks = [];
    body.append(el('p', '技能与能力（最多 16 项）', 'profile-note'));
    (doc.skills || []).forEach((row, i) => {
      const item = entry(row.name + ' · ' + row.level, row.basis, row.test);
      const label = el('label', '', 'profile-check');
      const cb = el('input');
      cb.type = 'checkbox';
      cb.value = row.item_id;
      cb.checked = !!saved?.items.some(x => x.item_id === row.item_id);
      cb.disabled = !!saved || row.level === '未展示';
      label.append(cb, ' 选入画像');
      checks.push(cb);
      item.append(label);
      button(item, '修改能力', () => edit(run, doc, 'skills', row, i));
    });
    if ((doc.skills || []).length < 16) button(body, '＋ 补充能力', () => edit(run, doc, 'skills'));

    body.append(el('p', '具体项目经历（可选，最多 6 项，与能力一起带入群聊）', 'profile-note'));
    (doc.projects || []).forEach((row, i) => {
      const detail = [row.context ? '背景：' + row.context : '', row.outcome ? '结果：' + row.outcome : ''].filter(Boolean).join('　');
      const item = entry('项目 · ' + row.name, row.work || row.context || '', detail);
      const label = el('label', '', 'profile-check');
      const cb = el('input');
      cb.type = 'checkbox';
      cb.value = row.item_id;
      cb.checked = saved ? !!(saved.projects || []).some(x => x.item_id === row.item_id) : false;
      cb.disabled = !!saved || !row.item_id;
      label.append(cb, ' 选入群聊');
      projectChecks.push(cb);
      item.append(label);
      button(item, '修改项目', () => edit(run, doc, 'projects', row, i));
    });
    if ((doc.projects || []).length < 6) button(body, '＋ 补充项目', () => edit(run, doc, 'projects'));

    (doc.resume || []).forEach((row,i) => {
      const item = entry('简历第 ' + (i+1) + ' 条（仅个人草稿，不传入群聊）', row.text, row.boundary);
      button(item, '修改简历', () => edit(run,doc,'resume',row,i));
    });
    if (saved) button(actions,'查看确认版',() => summary(run,saved),true);
    else button(actions, '确认所选能力', async () => {
      const items = checks.filter(x=>x.checked).map(x=>x.value);
      const projects = projectChecks.filter(x=>x.checked).map(x=>x.value);
      if (!items.length) throw new Error('请至少选择一条能力。');
      const snapshot = await post('/api/runs/'+run.id+'/profile',{items, projects});
      run.confirmed_profile = snapshot;
      render(run);
      summary(run,snapshot);
    },true);
  }
  function review(run) {
    return launch({goal:'单独复核个人画像 V'+run.profile_snapshot.version,role:personal,
                   profile_action:'review',review_target:run.id});
  }
  async function preview(run, snapshot) {
    const target = run.review_target;
    const result = await post('/api/runs/'+target+'/profile-preview',{snapshot_id:snapshot.id});
    open('同步到原讨论 · V'+result.before+' → V'+result.after,
      '确认后，所选摘要将用于群聊、模型分析、合议及报告。原讨论保留历史版本。');
    for (const x of result.changes.added || []) entry('新增能力 · '+x.name,x.basis);
    for (const x of result.changes.removed || []) entry('不再采用能力 · '+x.name,x.basis);
    for (const x of result.changes.changed || []) entry('更正能力 · '+x.after.name,
      x.after.level+' · '+x.after.basis,'原先为 '+x.before.level+' · '+x.before.basis);
    for (const x of result.changes.added_projects || []) entry('新增项目 · '+x.name,x.work,x.outcome);
    for (const x of result.changes.removed_projects || []) entry('不再采用项目 · '+x.name,x.work);
    for (const x of result.changes.changed_projects || []) entry('更正项目 · '+x.after.name,
      x.after.work,'原先为 '+x.before.work);
    if (result.impact?.replan?.length) entry('需要重新规划', result.impact.replan.join('、'));
    if (result.impact?.check?.length) entry('可尝试沿用的任务', result.impact.check.join('、'),
      '同步时将再次核对项目、预算、起点与引用依据。条件变化时重新规划。');
    entry('重新评估', '匹配建议、学习安排与综合结论。缺少依据时顾问可补查。',
          result.reusable.length ? '可沿用这些顾问核验的公开引文 · '+result.reusable.join('、') : '未找到可直接沿用的公开引文。');
    button(actions,'暂不同步',()=>dialog.close());
    button(actions,'确认同步',()=>launch({goal:'同步个人画像 V'+snapshot.version,profile_action:'sync',
      snapshot_id:snapshot.id,parent_id:target}),true);
  }
  function summary(run,snapshot) {
    const group = !!run.profile_snapshot;
    open('个人画像 V'+snapshot.version, group ? '本次讨论采用的筛选摘要。单独复核会创建独立草稿。'
      : '请检查下列筛选后的能力与项目摘要。开始讨论或同步后，只有这些已选内容会作为首轮画像传入群聊。');
    for (const x of snapshot.items) entry(x.name+' · '+x.level,x.basis);
    for (const p of snapshot.projects || []) {
      const detail = [p.context ? '背景：' + p.context : '', p.outcome ? '结果：' + p.outcome : ''].filter(Boolean).join('　');
      entry('项目 · '+p.name, p.work, detail);
    }
    if (run.profile_impact?.generated?.length) entry('重新规划',run.profile_impact.generated.join('、'));
    if (run.profile_impact?.reused?.length) entry('沿用任务',run.profile_impact.reused.join('、'));
    if (group) {
      if (run.profile_head === run.id) button(actions,'单独复核',()=>review(run),true);
    } else if (run.review_target) {
      button(actions,'返回原讨论',()=>navigate(run.review_target));
      button(actions,'预览同步',()=>preview(run,snapshot),true);
    } else {
      const goal = field('共同讨论的目标', '', 6000);
      goal.placeholder = '例如，比较后端与测试实习，安排四周的实践计划。';
      button(actions, '开始共同讨论', () => {
        if (!goal.value.trim()) throw new Error('请输入共同讨论的目标。');
        return launch({...groupSettings(),goal:goal.value.trim(),profile_action:'import',snapshot_id:snapshot.id});
      },true);
    }
  }
  function render(run) {
    bar.replaceChildren();
    bar.hidden = true;
    if (!run || run.status === 'running') return;
    const doc = run.turns?.at(-1)?.artifact?.independent;
    if (run.profile_snapshot) {
      const snapshot = run.profile_snapshot;
      bar.hidden = false;
      const active = run.profile_head === run.id;
      const projCount = (snapshot.projects || []).length;
      bar.append(el('strong', '画像 V'+snapshot.version+' · '+snapshot.items.length+' 项能力'+(projCount ? ' · '+projCount+' 个项目' : '')));
      button(bar,'查看依据',()=>summary(run,snapshot));
      if (active) button(bar,'单独复核',()=>review(run),true);
      else if (run.profile_head) button(bar,run.profile_operation==='sync' && !run.profile_applied ?
        '同步未完成 · 返回原讨论' : '返回最新讨论',()=>navigate(run.profile_head));
    } else if (doc?.code === 'P01' && run.profile_family && run.status==='single_completed') {
      bar.hidden = false;
      const saved = run.confirmed_profile;
      bar.append(el('strong',saved ? '已确认 V'+saved.version : run.review_target ? '独立复核 · 未同步' : '个人画像草稿'));
      button(bar, saved ? '继续编辑' : '编辑与确认', ()=>editor(run,doc), !saved);
      if (run.review_target) button(bar,'返回原讨论',()=>navigate(run.review_target));
      if (saved) button(bar,run.review_target ? '预览同步' : '发起共同讨论',
        ()=>run.review_target ? preview(run,saved) : summary(run,saved),true);
    } else if (run.review_target) {
      bar.hidden = false;
      button(bar,'返回原讨论',()=>navigate(run.review_target));
    }
  }
  return {render};
}
