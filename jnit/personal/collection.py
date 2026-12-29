"""Combine separately selected files, folders and public addresses."""
from itertools import zip_longest
from pathlib import Path
from urllib.parse import quote

from .index import MaterialIndex
from .materials import normalize_resources,match_authors
from .remote import RemoteSource
from ..cancellation import check_stop, RunStopped
from .limits import Limits


class MaterialCollection:
    def __init__(self, resources, cache_dir=None, names=''):
        self.resources=normalize_resources(resources);self.names=names
        self.base=Path(cache_dir) if cache_dir else Path(__file__).resolve().parents[2]/'runs'/'personal'
        self.base.mkdir(parents=True,exist_ok=True)
        self.entries=[];self.files=[];self.stats={};self.groups=[];self.limits=Limits.load()
    def refresh(self):
        self.entries=[];self.files=[]
        self._bylines = None
        stats=dict(indexed=0,chunks=0,read_bytes=0,parsed=0,reused=0,excluded=0,errors=[],limited=False)
        for resource in self.resources:
            check_stop()
            item=dict(resource,status='reading');metadata={}
            try:
                if stats['read_bytes']>=self.limits.total_mb*1_000_000 or stats['indexed']>=self.limits.max_files:
                    stats['limited']=True;raise ValueError('本次已达到总读取预算，本份资料未读')
                target=resource['location']
                if target.startswith(('https://','http://')):
                    target,metadata=RemoteSource(resource,self.base).resolve()
                index=MaterialIndex(target,self.base)
                scan=index.refresh();overview=index.overview()
                if not scan['chunks']:
                    raise ValueError('没有可提取的正文。支持 DOCX、文本 PDF、代码和笔记；扫描件需要 OCR，旧版 DOC 需先另存为 DOCX 或 PDF。')
                item.update(status='ready',file_count=scan['indexed'],metadata=metadata)
                if item['category']=='mixed' and metadata.get('authors'):item['category']='paper'
                if metadata.get('authors'):item['authorship']=match_authors(metadata['authors'],self.names)
                for key in ('indexed','chunks','read_bytes','parsed','reused','excluded'):
                    stats[key]+=scan.get(key,0)
                stats['limited']=stats['limited'] or scan.get('limited',False)
                stats['errors'] += [dict(material_id=resource['id'],**e) for e in scan['errors']]
                self.entries.append((item,index))
                for f in overview['files']:
                    self.files.append(dict(f,relative_path=f['path'],path=resource['id']+'/'+f['path'],display_path=resource['label']+'/'+f['path'],
                                           material_id=resource['id'],category=resource['category']))
            except RunStopped:
                raise
            except Exception as error:
                item.update(status='error',error=str(error)[:300])
                stats['errors'].append(dict(material_id=resource['id'],error=str(error)[:300]))
                self.entries.append((item,None))
        self.stats=stats
        return stats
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
        meta=resource.get('metadata',{})
        if meta.get('kind')=='github':
            result['url']=f"https://github.com/{meta['owner']}/{meta['repo']}/blob/{meta['revision']}/{quote(row['path'])}"
        elif meta.get('url'):result['url']=meta['url']
        if resource.get('authorship'):result['authorship']=resource['authorship']
        return result
    def search(self,query,limit=None,expand=False):
        limit=limit or self.limits.search_hits
        rankings=[[self.annotate(row,r) for row in idx.search(query,limit=limit,expand=False)]
                  for r,idx in self.entries if idx]
        return self.interleave(rankings,limit)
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
