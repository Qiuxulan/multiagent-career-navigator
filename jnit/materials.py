import re
from .common import now

class MaterialStore:
    def __init__(self,entries,paths=None,loader=None,prefix='',children=None):
        self.entries=[(str(path),str(text)) for path,text in entries]
        self.paths=[str(path) for path in (paths or [path for path,_ in entries])]
        self.loader=loader
        self.prefix=prefix
        self.children=list(children or [])

    @classmethod
    def combine(cls,stores):
        return cls([],children=stores)

    def all_entries(self, terms=()):
        if self.children:
            return [entry for child in self.children for entry in child.all_entries(terms)]
        entries=self.entries
        if self.loader:
            entries=[]
            previews=dict(self.entries)
            ranked=sorted(self.paths,key=lambda path: (-sum(
                6*(term in path.lower())+min(previews.get(path,'').lower().count(term),4)
                for term in terms), self.paths.index(path)))
            for path in ranked[:8]:
                try:
                    text=self.loader(path).strip()
                except Exception:
                    continue
                if text: entries.append((path,text))
        if self.prefix: return [(self.prefix+'/'+path,text) for path,text in entries]
        return entries

    def search(self,question,limit=3,chars=2200):
        terms=[]
        for token in re.findall(r'[a-z_][a-z0-9_.-]*|[\u4e00-\u9fff]{2,}',question.lower()):
            if re.fullmatch(r'[\u4e00-\u9fff]{2,}',token):
                terms.extend(token[i:i+2] for i in range(len(token)-1))
            else: terms.append(token)
        stop={'请','核查','核验','个人','材料','项目','是否','能否','需要','相关','说明','能力','证据','问题','用户','当前','已有','进行','一下','我们','他们','这个','那个','根据','判断','检查','确认','提供','分析','目标','影响','结论','profile','project','please','check','verify','what','your'}
        terms=[t for t in dict.fromkeys(terms) if t not in stop and len(t)>1]
        entries=self.all_entries(terms)
        scored=[]
        for path,text in entries:
            path_lower=path.lower()
            text_lower=text.lower()
            score=sum(min(text_lower.count(t),5) for t in terms)+4*sum(t in path_lower for t in terms)
            if score: scored.append((score,path,text,text_lower))
        results=[]
        for _,path,text,text_lower in sorted(scored,key=lambda x:-x[0])[:limit]:
            positions=[text_lower.find(t) for t in terms if text_lower.find(t)>=0]
            pos=min(positions) if positions else 0
            start=max(0,pos-300)
            end=min(len(text),start+chars)
            if end-start<chars: start=max(0,end-chars)
            results.append(dict(path=path,text=text[start:end].strip(),title=path+' · 命中第'+str(text[:pos].count('\n')+1)+'行',
                                kind='个人材料定向检索',time=now()))
        return results
