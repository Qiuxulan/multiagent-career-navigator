import json
import re
from datetime import datetime
from urllib.parse import urlsplit
from .prompts import I, L

def now():
    return datetime.now().astimezone().isoformat(timespec='seconds')

def pack(x):
    return json.dumps(x,ensure_ascii=False)

def clean(s):
    return ''.join(str(s).split())

def specialize(role,query):
    if role==L:
        query=re.sub(r'招聘|校招|实习生?|职位|岗位|应届|20\d\d届|上海|北京|广州|深圳|杭州|届别|要求|JD',' ',query)
        query=' '.join(query.split()[:6])+' 官方教程 实践 示例 documentation'
    if role==I:
        query=re.sub(r'职位详情|招聘官网|实习生招聘|招聘要求|岗位要求','',query)
        query=' '.join(query.split()[:7])+' 人才需求 趋势 统计 报告'
    return query.strip()

def valid_url(url):
    try:
        u=urlsplit(url)
        return u.scheme in ('http','https') and bool(u.hostname) and not u.username
    except ValueError:
        return False

def needs_user(question):
    return bool(re.search(r'请自测|你能否|你是否|请用户|你有没有|你有无|请提供你的|你能不能|你愿意|请上传|请确认|你本人|(?:你的|您的).{0,40}(?:项目|经历|分工|贡献).{0,30}(?:能否|是否|有没有|有无)|课程项目是否实际|项目是否实际实现|是否实际实现过',question))
