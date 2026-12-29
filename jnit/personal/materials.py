"""User-selected material types and locations. No topic-specific query dictionary."""
import hashlib
import re
from pathlib import Path
from urllib.parse import urlsplit

CATEGORIES = {'project':'项目', 'course':'课程与学习资料', 'profile':'个人资料', 'paper':'论文', 'mixed':'综合文件夹'}
POLICIES = {
    'project': '用户提供的项目按核心成员参与处理。结合实际内容提取实践技能，不要求补充分工。核心参与不等于所有代码均独立完成。',
    'course': '用户提供的课程和学习资料按已掌握大部分内容处理，读到的课程主题可纳入已有知识，不要求逐项确认完成度。',
    'profile': '按简历或个人网站中的陈述建立背景和经历。',
    'paper': '根据完整姓名或姓名别名匹配作者名单，显示作者顺序。作者位次与具体分工分别记录。',
    'mixed': '按文件内容整理经历与知识；综合文件夹不自动把每份论文都当作本人论文。可根据用户在对话中明确的资料类型补充分类。',
}


def normalize_resources(items=None, legacy=None):
    if items is None:
        items = []
    if not isinstance(items, list):
        raise ValueError('资料清单应为列表')
    if legacy:
        items = [*items, {'category':'mixed','location':str(legacy)}]
    result = []; seen = set()
    for item in items:
        if not isinstance(item, dict):
            raise ValueError('资料位置格式不正确')
        category = item.get('category','mixed')
        location = item.get('location','')
        if category not in CATEGORIES or not isinstance(location,str) or not location.strip():
            raise ValueError('资料类型或位置不正确')
        location = location.strip().strip('"').strip("'")
        if len(location)>2000:
            raise ValueError('资料位置过长')
        if not location.startswith(('http://','https://')):
            path = Path(location).expanduser().resolve()
            if not path.exists() or not (path.is_file() or path.is_dir()):
                raise ValueError('本机资料不存在：'+location)
            location = str(path)
        key=(category,location.rstrip('/'))
        if key in seen:continue
        seen.add(key)
        ident='M'+hashlib.sha256((category+'\n'+location).encode()).hexdigest()[:16]
        default_label=Path(location).name if '://' not in location else urlsplit(location).netloc+urlsplit(location).path
        result.append(dict(id=ident,category=category,location=location,label=str(item.get('label') or default_label)[:160],policy=POLICIES[category]))
    return result


def resources_from_message(text):
    # Only explicit addresses are authorized. The model cannot invent filesystem paths.
    resources=[]
    pattern=r'https?://[^\s<>"\u3000]+|[A-Za-z]:[\\/][^\n"\u201c\u201d]+'
    for match in re.finditer(pattern,text):
        location=match.group().rstrip('。，；;）)')
        if '://' not in location:
            location=location.strip().strip("'")
            if not Path(location).exists():continue
        category='mixed'
        resources.append({'category':category,'location':location})
    return resources


def names_from_message(text):
    match=re.search(r'(?:我的名字是|我的名字叫|我叫|姓名\s*[:：])\s*([^\n，。；;]{2,80})',text)
    return match.group(1).strip() if match else ''


def name_key(name):
    text=re.sub(r'[^\w\s]',' ',name.casefold()).replace('_',' ')
    return ''.join(sorted(text.split()))


def match_authors(authors, aliases):
    keys={name_key(a) for a in re.split(r'[,，;；\n]+',aliases or '') if a.strip()}
    if aliases and aliases.strip():keys.add(name_key(aliases))
    matches=[dict(name=name,position=i+1,total=len(authors),role='核心参与（首位作者）' if i==0 else '参与作者')
             for i,name in enumerate(authors) if name_key(name) in keys]
    return dict(authors=authors,matches=matches,note='按论文所列顺序匹配完整姓名。共同一作、通讯作者和具体贡献需要论文中的对应标记，不能只按最后一位推定。')
