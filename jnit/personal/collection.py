"""Combine separately selected files, folders and public addresses."""
from itertools import zip_longest
from pathlib import Path
from urllib.parse import quote

import re
from .index import MaterialIndex, TEXT, representative_files, tokens, reference_only
from .materials import normalize_resources,match_authors
from .remote import RemoteSource
from ..cancellation import check_stop, RunStopped
from .limits import Limits
from .privacy import public_candidate


class MaterialCollection:
    def __init__(self, resources, cache_dir=None, names=''):
        self.resources=normalize_resources(resources);self.names=names
        self.base=Path(cache_dir) if cache_dir else Path(__file__).resolve().parents[2]/'runs'/'personal'
        self.base.mkdir(parents=True,exist_ok=True)
        self.entries=[];self.files=[];self.stats={};self.groups=[];self.limits=Limits.load()

    def refresh(self):
        self.entries = []
        self.files = []
        self._bylines = None
        self.stats = {}
        self.probe_bytes = 0
        self.opened_limit = False
        self.probed = {}
        self.focus_paths = {}
        for resource in self.resources:
            check_stop()
            item = dict(resource, status='reading')
            metadata = {}
            try:
                remaining = self.limits.max_files - len(self.files)
                if remaining <= 0:
                    self.opened_limit = True
                    raise ValueError('本次已达到文件数量上限')
                target = resource['location']
                if target.startswith(('https://', 'http://')):
                    target, metadata = RemoteSource(resource, self.base).resolve()
                index = MaterialIndex(target, self.base)
                index.refresh(max_files=remaining)
                if not index.catalog:
                    raise ValueError('没有可索引的文件。请检查格式、大小和目录权限。')
                item.update(metadata=metadata)
                if item['category'] == 'mixed' and metadata.get('authors'):
                    item['category'] = 'paper'
                if metadata.get('authors'):
                    item['authorship'] = match_authors(metadata['authors'], self.names)
                for f in index.catalog.values():
                    self.files.append(dict(f, relative_path=f['path'], path=resource['id']+'/'+f['path'],
                                           display_path=resource['label']+'/'+f['path'],
                                           reference_only=reference_only(resource['label']+'/'+f['path']),
                                           material_id=resource['id'], category=item['category']))
                self.entries.append((item, index))
            except RunStopped:
                raise
            except Exception as error:
                item.update(status='error', error=str(error)[:300])
                self.entries.append((item, None))
        self.reference_count = sum(f['reference_only'] for f in self.files)
        self._update_stats()
        return self.stats

    def _update_stats(self):
        stats = dict(discovered=len(self.files), indexed=0, chunks=0, read_bytes=0, parsed=0, reused=0,
                     excluded=0, removed=0, errors=[], limited=self.opened_limit, probe_bytes=self.probe_bytes)
        for item, idx in self.entries:
            if not idx:
                stats['errors'].append(dict(material_id=item['id'], error=item['error']))
                continue
            for key in ('indexed', 'chunks', 'read_bytes', 'parsed', 'reused', 'excluded', 'removed'):
                stats[key] += idx.stats[key]
            stats['limited'] |= idx.stats['limited']
            stats['errors'].extend(dict(material_id=item['id'], **e) for e in idx.stats['errors'])
            status = 'ready' if idx.stats['indexed'] else 'deferred'
            if not idx.stats['indexed'] and all(f.get('failed') for f in idx.catalog.values()):
                status = 'error'
                item['error'] = '没有可提取的正文。请检查空文件、损坏文件或扫描件。'
            item.update(status=status, file_count=idx.stats['indexed'], discovered=len(idx.catalog))
        stats['deferred'] = sum(not f['revision'] and not f.get('failed') for f in self.files)
        stats['reference_files'] = self.reference_count
        self.stats.update(stats)

    @staticmethod
    def _named_files(files, question):
        named = []
        for f in files:
            name = Path(f['relative_path']).name.lower()
            if name in question and re.search(r'(?<![a-z0-9_.-])' + re.escape(name) + r'(?![a-z0-9_-])', question):
                named.append(f)
        exact = [f for f in named if '/' in f['relative_path'] and f['relative_path'].lower() in question]
        return exact or named

    @staticmethod
    def _folder_matches(files, question):
        """Only use distinctive folder names explicitly present in the user's question."""
        matches = set()
        for f in files:
            for name in f['relative_path'].lower().split('/')[:-1]:
                alias=re.sub(r'^(?:[0-9]+[-_ ]+)?(?:项目|课程|资料)[-_ ]+','',name)
                if alias!=name and len(alias)>=4 and alias in question and alias not in ('课程资料','实验报告'):
                    matches.add(name)
                if (len(name) >= 4 and name not in {'docs', 'code', 'tests', 'data', 'files', 'source', 'reports'}
                        and name in question and re.search(r'(?<![a-z0-9_])' + re.escape(name) + r'(?![a-z0-9_])', question)):
                    matches.add(name)
        return [f for f in files if matches.intersection(f['relative_path'].lower().split('/')[:-1])] if matches else []

    def expand(self, queries, *, overview=False, limit=None, supplemental=False):
        """One shared budget across all attachments. Probe text only when explicitly focusing."""
        requested_limit = limit
        limit = limit or (self.limits.overview_files if overview else self.limits.deep_files)
        remaining = self.limits.total_mb * 1_000_000 - self.stats['read_bytes'] - self.probe_bytes
        budget = min(self.limits.batch_mb * 1_000_000, remaining)
        lookup = {r['id']: idx for r, idx in self.entries if idx}
        profiles = {r['id'] for r, idx in self.entries if idx and
                    r.get('metadata', {}).get('kind') == 'github_profile'}
        words = set(tokens(' '.join(queries))) - {'项目', '能力', '是否', '个人', '分析', '材料', '资料'}
        files = representative_files([f for f in self.files if not f.get('failed') and public_candidate(f)], len(self.files))
        # Warm overview selects the same representatives. Follow-ups use the remaining slots for new files.
        def rank(f):
            score = len(words.intersection(tokens(f['relative_path'])))
            idx = lookup[f['material_id']]
            name = Path(f['relative_path']).name.lower()
            important = bool(idx.only_file or re.search(r'简历|个人说明|resume|^cv[._ -]|分工|贡献', name))
            doc = bool(re.search(r'readme|报告|report|论文|paper|总结|实验', name))
            bulk = f['type'] in {'.csv', '.json'} or f['size'] > 4_000_000
            if overview:
                return (f['material_id'] not in profiles, f['reference_only'], not important, bulk, not doc, -score)
            technical=bool(re.search("代码|实现|训练|测试|接口",' '.join(queries)))
            auxiliary=bool(re.search(r"(?:^|/)(?:privacy|terms|layout|license)(?:[./]|$)",f['relative_path'],re.I))
            entry=bool(re.search(r"(?i)^(?:main|server|app|train|model|agent|pipeline|test)[_.-]",name))
            return (-score,auxiliary,not entry if technical else not doc,bulk,len(Path(f['relative_path']).parts))
        prior = self.focus_paths if supplemental else {}
        self.focus_paths = {}
        if not overview:
            if prior:
                files = [f for f in files if f['relative_path'] in prior.get(f['material_id'], set())]
            task = queries[0].lower().replace('\\', '/') if queries else ''
            named = self._named_files(files, task) if not supplemental else []
            folders = self._folder_matches(files, task) if not named and not supplemental else []
            if not named:
                named = self._named_files(folders or files, ' '.join(queries).lower().replace('\\', '/'))
            scoped = named or folders or (files if prior else [])
            for f in scoped:
                self.focus_paths.setdefault(f['material_id'], set()).add(f['relative_path'])
            if prior and not scoped:
                self.focus_paths = prior
            files = [f for f in (scoped or files) if not f['revision']]
        if overview:
            from .overview import representatives, sample_size, unit
            files=representatives(files,len(files))
            if requested_limit is None:
                breadth=sample_size(self.limits,files)
                limit=max(limit,breadth)
                # Large slides must not consume the batch before smaller reports are seen.
                small=[f for f in files if f["size"]<=budget//max(1,breadth)]
                if breadth>self.limits.overview_files and small:
                    keys={unit(f) for f in small}
                    first=set()
                    def tier(f):
                        k=unit(f)
                        if k in first:return 2
                        if k in keys and f["size"]>budget//breadth:return 2
                        first.add(k)
                        return 0 if k in keys else 1
                    files.sort(key=tier)
        else:
            files.sort(key=rank)
        if not overview and words and not named:
            # Filenames can be opaque. A bounded head/tail probe is local only, never itself a citation.
            checked = 0
            for f in files:
                if checked >= 48 or budget < 8192:
                    break
                if f['type'] not in TEXT or f['type'] in {'.csv', '.json'}:
                    continue
                check_stop()
                checked += 1
                if f['path'] not in self.probed:
                    p = lookup[f['material_id']].root / f['relative_path']
                    try:
                        if p.is_symlink() or p.resolve() != p:
                            continue
                        with p.open('rb') as handle:
                            raw = handle.read(4096)
                            if f['size'] > 4096:
                                handle.seek(max(4096, f['size']-4096))
                                raw += handle.read(4096)
                    except OSError:
                        continue
                    self.probe_bytes += len(raw)
                    budget -= len(raw)
                    self.probed[f['path']] = set(tokens(raw.decode('utf-8', errors='ignore')))
            def relevance(f):
                return -rank(f)[0]*2 + len(words & self.probed.get(f['path'], set()))
            matched = [f for f in files if relevance(f)]
            if matched:
                # A precise hit should not force another five unrelated parses.
                files = sorted(matched, key=lambda f: (-relevance(f), rank(f)[1:], f['reference_only']))
            elif any(self.search(q, limit=1, focused=True) for q in queries):
                files = []
        if not overview and self.focus_paths:
            from .overview import unit
            from collections import defaultdict
            from itertools import zip_longest
            grouped=defaultdict(list)
            for f in files:grouped[unit(f)].append(f)
            files=[f for part in zip_longest(*grouped.values()) for f in part if f]
        chosen = {}
        for f in files:
            if limit <= 0:
                break
            if f['revision']:
                limit -= 1
                continue
            if f['size'] > budget:
                self.opened_limit = True
                continue
            budget -= f['size']
            limit -= 1
            chosen.setdefault(f['material_id'], []).append(f)
        return self._read_groups(chosen, lookup)

    def open_related(self, candidates):
        # Only catalogue entries from the current refresh are eligible.
        remaining = self.limits.total_mb * 1_000_000 - self.stats['read_bytes'] - self.probe_bytes
        budget = min(self.limits.batch_mb * 1_000_000, remaining)
        allowed = {id(f) for f in self.files}
        lookup = {r['id']:idx for r,idx in self.entries if idx}
        chosen = {}
        for f in candidates[:self.limits.deep_files]:
            if id(f) not in allowed or f['revision'] or f.get('failed') or f.get('reference_only'):
                continue
            if self.focus_paths and f['relative_path'] not in self.focus_paths.get(f['material_id'],set()):
                continue
            if f['size'] > budget:
                self.opened_limit = True
                continue
            budget -= f['size']
            chosen.setdefault(f['material_id'], []).append(f)
        return self._read_groups(chosen, lookup)

    def _read_groups(self, chosen, lookup):
        for mid, group in chosen.items():
            idx = lookup[mid]
            idx.read([f['relative_path'] for f in group])
            for f in group:
                row = idx.catalog[f['relative_path']]
                f.update(revision=row['revision'], excerpt=row['excerpt'], failed=row.get('failed', False))
        self._bylines = None
        self._update_stats()
        return [f['path'] for group in chosen.values() for f in group if f['revision']]

    def overview(self):
        return dict(stats=self.stats,files=self.files,materials=[r for r,_ in self.entries])
    def annotate(self,row,resource):
        from .materials import POLICIES
        category=resource['category']
        groups=[g for g in self.groups if g['material_id']==resource['id'] and (not g['path_prefix'] or row['path']==g['path_prefix'] or row['path'].startswith(g['path_prefix'].rstrip('/')+'/'))]
        group=max(groups,key=lambda g:len(g['path_prefix'])) if groups else {}
        if category=='mixed' and group:category=group['category']
        result=dict(row,material_id=resource['id'],category=category,policy=POLICIES[category],
                    allow_assumptions=group.get('use_assumption',True),origin=resource['location'],display_path=resource['label']+'/'+row['path'],
                    path=resource['id']+'/'+row['path'])
        if reference_only(result['display_path']):
            result.update(reference_only=True, category='mixed', policy=POLICIES['mixed'], allow_assumptions=False)
        if row['path'].lower().endswith('.csv'):
            idx=next(index for r,index in self.entries if r['id']==resource['id'])
            result['csv_stats']=idx.catalog[row['path']].get('csv_stats',{})
        meta=resource.get('metadata',{})
        if meta.get('kind')=='github':
            result['url']=f"https://github.com/{meta['owner']}/{meta['repo']}/blob/{meta['revision']}/{quote(row['path'])}"
        elif meta.get('url'):result['url']=meta['url']
        if resource.get('authorship'):result['authorship']=resource['authorship']
        return result
    def search(self, query, limit=None, expand=False, *, focused=False):
        limit = limit or self.limits.search_hits
        scope = self.focus_paths if focused else {}
        rankings = []
        for resource, idx in self.entries:
            if not idx or (scope and resource['id'] not in scope):
                continue
            paths = scope.get(resource['id'])
            rows = idx.search(query, limit=limit, expand=False, paths=paths)
            rankings.append([self.annotate(row, resource) for row in rows])
        return self.interleave(rankings, limit)
    def spans(self, sources):
        lookup={r['id']:(r,idx) for r,idx in self.entries if idx}
        for path in list(dict.fromkeys(s['path'] for s in sources if s.get('kind')=='local_file'))[:4]:
            mid,rel=path.split('/',1)
            if self.focus_paths and rel not in self.focus_paths.get(mid,set()):
                continue
            resource,idx=lookup[mid]
            for span in idx.local_spans(rel):
                yield self.annotate(span,resource)

    def author_candidates(self, limit=6):
        if not self.names:
            return []
        if self._bylines is None:
            self._bylines = [(r, idx.author_candidates(self.names, limit)) for r, idx in self.entries if idx]
        return self.interleave([[self.annotate(row, r) for row in rows]
                                for r, rows in self._bylines], limit)

    def panorama(self,limit=None):
        limit=limit or self.limits.overview_hits
        return self.interleave([[self.annotate(row,r) for row in idx.panorama(limit=limit)]
                                for r,idx in self.entries if idx],limit)
    @staticmethod
    def interleave(rankings,limit):
        chosen=[];seen=set()
        for group in zip_longest(*rankings):
            for row in group:
                if row and (row['id'],row['material_id']) not in seen:
                    # Same underlying file may be attached under different categories.
                    row=dict(row,id=row['id']+'-'+row['material_id'])
                    seen.add((row['id'].split('-')[0],row['material_id']));chosen.append(row)
                    if len(chosen)>=limit:return chosen
        return chosen
