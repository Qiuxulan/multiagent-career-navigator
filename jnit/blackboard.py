"""Session-scoped decisions and their provenance."""
import re

from .prompts import P, J, I, L

HORIZON_UPDATE = re.compile(r'(?:规划周期|学习周期)(?:改为|调整为)\s*(\d+)\s*(周|个月)[。！!\s]*')
WEEKLY_UPDATE = re.compile(r'每周(?:学习)?投入(?:改为|调整为)\s*(\d+(?:\.\d+)?)\s*小时[。！!\s]*')
HORIZON_MENTION = re.compile(r'(?:未来|接下来|规划周期(?:为|是|改为|调整为))\s*(\d+)\s*(周|个月)')
WEEKLY_MENTION = re.compile(r'每周(?:可|能)?(?:学习)?投入(?:改为|调整为)?\s*(\d+(?:\.\d+)?)\s*小时')


class Blackboard:
    def __init__(self, state):
        self.planning = state.setdefault('planning', {})
        self.records = state['records']
        self.claims = state.setdefault('claims', {})
        self.changes = state.setdefault('changes', [])

    def view(self):
        rows = []
        for record in self.records:
            if not record.get('active'):
                continue
            items = [dict(item) for item in record['accepted']
                     if item.get('claim_id') not in self.claims
                     or self.claims[item['claim_id']]['status'] == 'accepted']
            for item in items:
                if item['id'].startswith('M'):
                    item['quote'] = '原文由个人分析核对'
            row = {key:record[key] for key in ('id','role','accepted')}
            row['accepted'] = items
            row['answer'] = '；'.join(item['fact'] for item in items)
            rows.append(row)
        return rows

    def invalidate(self, seeds, cause, reason, seed_status='superseded'):
        invalid = set(seeds)
        frontier = set(seeds)
        while frontier:
            frontier = {key for key, item in self.claims.items()
                        if item['status'] == 'accepted' and key not in invalid
                        and frontier.intersection(item['depends_on'])}
            invalid.update(frontier)
        impacted = set()
        for key in sorted(invalid):
            item = self.claims[key]
            item.update(status=seed_status if key in seeds else 'stale', changed_by=cause)
            impacted.add(item['role'])
            self.changes.append(dict(claim=key, status=item['status'], cause=cause, reason=reason))
        for row in self.records:
            ids = {item.get('claim_id') for item in row.get('accepted',())}
            if row.get('active') and ids.intersection(invalid):
                if not any(self.claims[key]['status']=='accepted' for key in ids if key in self.claims):
                    row.update(active=False,superseded_by=cause)
        return impacted

    def prepare(self, role, text, cause, has_material):
        """Change only the declared dimension when the update has a narrow grammar."""
        horizon_update=HORIZON_UPDATE.fullmatch(text.strip())
        weekly_update=WEEKLY_UPDATE.fullmatch(text.strip())
        narrow=bool(horizon_update or weekly_update) and not has_material and not role
        roles = {role} if role else {L} if narrow else {P,J,I,L}
        seeds = {key for key,item in self.claims.items()
                 if item['status']=='accepted' and item['role'] in roles}
        affected = self.invalidate(seeds, cause, '规划投入或周期变更' if narrow else '任务版本变更')
        for row in self.records:
            if row.get('active') and row['role'] in roles and not any('claim_id' in c for c in row['accepted']):
                row.update(active=False,superseded_by=cause)
        horizons = {(int(n), unit) for n,unit in HORIZON_MENTION.findall(text) if int(n)>0}
        if horizon_update and int(horizon_update[1])>0:
            horizons={(int(horizon_update[1]),horizon_update[2])}
        if len(horizons)==1:
            count,unit=horizons.pop()
            self.planning.update(period=count,period_unit=unit,weeks=count*(4 if unit=='个月' else 1))
        elif len(horizons)>1:
            for key in ('period','period_unit','weeks'):
                self.planning.pop(key,None)
        weekly = {float(n) for n in WEEKLY_MENTION.findall(text) if float(n)>0}
        if len(weekly)==1:
            self.planning['weekly_hours']=weekly.pop()
        elif len(weekly)>1:
            self.planning.pop('weekly_hours',None)
        weeks, weekly_hours = self.planning.get('weeks'), self.planning.get('weekly_hours')
        budget=weeks*weekly_hours if weeks and weekly_hours else None
        return roles | affected, budget

    def commit(self, record, accepted, blocked):
        role = record['role']
        visible = {key:item for key,item in self.claims.items() if item['status']=='accepted'}
        revisions = set()
        conflicts = set()
        for index, item in enumerate(accepted, 1):
            key = f"{record['id']}C{index}"
            proposed = set(item.pop('depends_on', ()))
            proposed.update(k for k,v in visible.items() if v['source']==item['id']
                            and v['role']!=role)
            replaced={k for k in item.pop('revises', ()) if k in visible and visible[k]['role']==role}
            revisions.update(replaced)
            challenged={k for k in item.get('confirmed_conflicts',()) if k in visible and visible[k]['role']!=role}
            conflicts.update(challenged)
            dependencies = sorted(proposed.intersection(visible)-replaced-challenged)
            item['claim_id'] = key
            self.claims[key] = dict(status='accepted', source=item['id'], role=role,
                                   round=record['id'], depends_on=dependencies, fact=item['fact'],
                                   start=item['start'], end=item['end'], kind=item['kind'],
                                   conflicts=sorted(challenged))
        for index, item in enumerate(blocked,1):
            key=f"{record['id']}B{index}"
            item['claim_id']=key
            self.claims[key]=dict(status=item.get('status','rejected'), source=item['id'],
                                  role=role, round=record['id'], depends_on=[], fact=item['fact'],
                                  reason=item['reason'])
        record.update(accepted=accepted, blocked=blocked, active=bool(accepted))
        impacted=self.invalidate(revisions,record['id'],'同角色提交了有依据的修订')
        impacted.update(self.invalidate(conflicts,record['id'],'新证据与旧判断冲突','disputed'))
        return impacted
