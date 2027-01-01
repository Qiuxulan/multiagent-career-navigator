"""Validate citations, preserve immutable snippets and record profile revisions."""
import hashlib
from copy import deepcopy
from datetime import datetime, timezone
from .grounding import provenance


class EvidenceLedger:
    def __init__(self, state=None):
        self.state = {key:deepcopy(state[key]) for key in ('sources', 'claims', 'events')} if state else dict(sources={}, claims=[], events=[])

    def register(self, sources):
        for source in sources:
            self.state['sources'].setdefault(source['id'], deepcopy(source))

    def accept(self, proposed, available, task, *, allowed_revisions=None, dispatch=None):
        accepted = []; rejected = []
        if not isinstance(proposed, list):
            proposed = []
        for item in proposed[:16]:
            if not isinstance(item, dict):
                continue
            ident, quote, fact = (item.get(k, '') for k in ('source', 'quote', 'fact'))
            source = available.get(ident) if isinstance(ident, str) else None
            if not source or not isinstance(quote, str) or len(quote.strip()) < 4 or quote not in source['text'] or not isinstance(fact, str) or not fact.strip():
                rejected.append(dict(proposal=item, reason='来源不存在或引文不匹配'))
                continue
            scope = item.get('scope', 'project')
            if scope not in ('project', 'exposure', 'contribution', 'background', 'preference'):
                scope = 'project'
            status = item.get('status', 'supported')
            if status not in ('supported', 'inferred', 'pending'):
                status = 'pending'
            limitation = str(item.get('limitation', ''))[:400]
            basis=item.get('basis','material')
            origin=provenance(source,item)
            if origin=='参考资料' and (scope=='contribution' or basis in ('project_assumption','course_assumption')):
                rejected.append(dict(proposal=item,reason='参考资料不得证明个人贡献或掌握程度'))
                continue
            if source.get('kind')=='self_report':
                status='self_reported';basis='self_report'
            elif origin in ('简历自述','材料自述') and status=='supported':
                status='self_reported';basis='self_report'
            elif origin=='分工待核实' and status=='supported':
                status='pending'
                limitation='原句未明确个人分工，暂不作为个人能力依据。'
            elif basis=='project_assumption' and source.get('category')=='project' and source.get('allow_assumptions',True):
                status='assumed' if status=='supported' else status
                limitation='按用户约定，该项目作为核心成员经历；具体技术内容来自所引材料。'
            elif basis=='course_assumption' and source.get('category')=='course' and source.get('allow_assumptions',True):
                status='assumed' if status=='supported' else status
                limitation='按用户约定，该课程大部分内容已掌握。'
            elif basis=='paper_authorship' and source.get('category')=='paper':
                if source.get('authorship',{}).get('matches'):
                    status='supported'
                else:
                    status='pending'
                    limitation='作者名单尚未匹配到已提供的姓名，本条不能用于认定论文参与身份。'
            elif basis not in ('material','self_report'):
                rejected.append(dict(proposal=item,reason='资料类型与采用的约定不一致'))
                continue
            claim_id = 'C' + hashlib.sha256((ident+quote+fact+basis+status).encode()).hexdigest()[:18]
            existing = next((c for c in self.state['claims'] if c['id'] == claim_id), None)
            if existing and existing['status'] in ('superseded','stale'):
                claim_id += 'R'+str(len(self.state['claims']))
                existing=None
            if existing:
                accepted.append(deepcopy(existing))
                continue
            claim = dict(id=claim_id, source=ident, quote=quote, fact=fact.strip()[:600],
                         dimension=str(item.get('dimension', '项目经历'))[:40], scope=scope,
                         status=status, basis=basis, provenance=origin, material_id=source.get('material_id'),
                         limitation=limitation, task=task, revises=[])
            if source.get('start') and source['text'].count(quote)==1:
                claim['line_start']=source['start']+source['text'].count('\n',0,source['text'].index(quote))
                claim['line_end']=claim['line_start']+quote.count('\n')
            # Revisions require an explicit target. Old statements are preserved for auditing.
            targets = item.get('revises', [])
            if isinstance(targets, list):
                for old in self.state['claims']:
                    if allowed_revisions is not None and old['id'] not in allowed_revisions:
                        continue
                    if (old['id'] in targets and old['status'] != 'superseded'
                            and old['dimension'] == claim['dimension'] and origin!='参考资料'
                            and (status=='supported' or (status=='self_reported' and old['status'] in ('self_reported','pending','assumed')))
                            and old['id']!=claim_id):
                        before=old['status']
                        old.update(status='superseded', replaced_by=claim_id)
                        claim['revises'].append(old['id'])
                        self.event('revision', dict(old=old['id'], new=claim_id,previous_status=before,
                            before=old['fact'],after=claim['fact'],source=ident,
                            dispatch_id=(dispatch or {}).get('id'),trigger=(dispatch or {}).get('trigger'),
                            reason=str(item.get('revision_reason') or limitation or task)[:240]))
            self.state['claims'].append(claim)
            accepted.append(deepcopy(claim))
        for item in rejected:
            self.event('rejected_citation', item)
        return accepted, rejected

    def event(self, kind, data):
        self.state['events'].append(dict(time=datetime.now(timezone.utc).isoformat(), kind=kind, **deepcopy(data)))

    def apply_material_rules(self, groups):
        expected={'project_assumption':'project','course_assumption':'course'}
        for claim in self.state['claims']:
            if claim.get('basis') not in expected or claim['status']=='superseded':continue
            source=self.state['sources'][claim['source']]
            relative=source['path'].split('/',1)[-1]
            matches=[g for g in groups if g['material_id']==source.get('material_id') and
                     (not g['path_prefix'] or relative==g['path_prefix'] or relative.startswith(g['path_prefix'].rstrip('/')+'/'))]
            if not matches:continue
            group=max(matches,key=lambda g:len(g['path_prefix']))
            allowed=group.get('use_assumption',True) and group['category']==expected[claim['basis']]
            if not allowed and claim['status']!='stale':
                claim.update(previous_status=claim['status'],status='stale',invalidated_by='policy')
                self.event('material_rule_changed',dict(claim=claim['id'],reason=group.get('reason','资料说明发生变化')))
            elif allowed and claim.get('invalidated_by')=='policy':
                claim['status']=claim.pop('previous_status','assumed');claim.pop('invalidated_by',None)
                self.event('material_rule_restored',dict(claim=claim['id']))

    def check_versions(self, current):
        for claim in self.state['claims']:
            source = self.state['sources'][claim['source']]
            if source.get('kind') == 'self_report':
                continue
            if current.get(source['path']) == source['revision'] and claim['status'] == 'stale' and claim.get('invalidated_by')!='policy':
                claim['status'] = claim.pop('previous_status', 'pending')
                self.event('source_restored', dict(claim=claim['id'], path=source['path']))
            if current.get(source['path']) != source['revision'] and claim['status'] not in ('superseded', 'stale'):
                claim['previous_status'] = claim['status']
                claim['status'] = 'stale'
                self.event('source_changed', dict(claim=claim['id'], path=source['path']))
