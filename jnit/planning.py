"""Validate a model-proposed, evidence-linked stage graph."""
from graphlib import CycleError, TopologicalSorter


def validate_path(raw, admitted, budget, *, explicit_edges=()):
    by_id, rejected = {}, []
    for index, item in enumerate(raw[:8] if isinstance(raw, list) else [], 1):
        if not isinstance(item, dict):
            rejected.append('无效阶段对象')
            continue
        key = item.get('id', f'S{index}')
        source = item.get('source')
        hours = item.get('hours')
        parents = item.get('requires', [])
        task, acceptance = item.get('task'), item.get('acceptance')
        valid = (isinstance(key, str) and 0 < len(key) <= 32 and key not in by_id
                 and isinstance(source, str) and source in admitted
                 and isinstance(task, str) and bool(task.strip())
                 and isinstance(acceptance, str) and bool(acceptance.strip())
                 and isinstance(parents, list) and all(isinstance(x, str) for x in parents)
                 and (hours is None or (type(hours) in (int, float) and 0 < hours <= 1000)))
        if not valid:
            rejected.append(f'第 {index} 阶段的标识、引用、验收或投入无效')
            continue
        by_id[key] = dict(id=key, source=source, task=task.strip()[:180],
                          acceptance=acceptance.strip()[:180], hours=hours,
                          requires=list(dict.fromkeys(parents)), dependency_kind='规划假设')
    for before, after in explicit_edges:
        if before in by_id and after in by_id:
            by_id[after]['requires'] = list(dict.fromkeys(by_id[after]['requires']+[before]))
    while True:
        missing = [k for k, row in by_id.items() if set(row['requires'])-by_id.keys()]
        if not missing:
            break
        for key in missing:
            by_id.pop(key)
            rejected.append(key+' 缺少有效的前序阶段')
    try:
        order = tuple(TopologicalSorter({k:row['requires'] for k,row in by_id.items()}).static_order())
    except CycleError:
        return dict(status='invalid_graph', steps=[], known_hours=0, total_hours=None,
                    errors=rejected+['阶段先修形成环，需修订'])
    steps = [by_id[k] for k in order]
    known = round(sum(s['hours'] or 0 for s in steps), 2)
    total = known if steps and all(s['hours'] is not None for s in steps) else None
    status = ('insufficient' if not steps else 'over_budget' if budget is not None and known > budget else
              'partial' if rejected or total is None or budget is None else 'fits_budget')
    return dict(status=status, steps=steps, known_hours=known, total_hours=total, errors=rejected)
