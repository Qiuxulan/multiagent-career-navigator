"""Read explicitly supplied public URLs and public GitHub repositories."""
import hashlib
import io
import ipaddress
import json
import re
import socket
import time
import subprocess
import os
import zipfile
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin,urlsplit,quote
import requests

from .index import SKIP,TEXT
from ..cancellation import check_stop
from .limits import Limits


class Page(HTMLParser):
    def __init__(self):
        super().__init__();self.parts=[];self.meta={};self.links=[];self.hidden=0
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if tag in ('script','style','noscript','nav','footer'):self.hidden+=1
        if tag=='meta':
            key=a.get('name',a.get('property','')).lower()
            self.meta.setdefault(key,[]).append(a.get('content',''))
        if tag=='a' and a.get('href'):self.links.append(a['href'])
        if tag in ('p','div','section','h1','h2','h3','li','br'):self.parts.append('\n')
    def handle_endtag(self,tag):
        if tag in ('script','style','noscript','nav','footer'):self.hidden=max(0,self.hidden-1)
    def handle_data(self,data):
        if not self.hidden:self.parts.append(data)
    def text(self):
        return '\n'.join(s.strip() for s in ''.join(self.parts).splitlines() if s.strip())


def fetch_public(url, max_bytes):
    for _ in range(6):
        check_stop()
        u=urlsplit(url)
        if u.scheme not in ('https','http') or not u.hostname or u.username or u.password or u.port not in (None,80,443):
            raise ValueError('网址需要是不带凭证的公开 HTTP/HTTPS 地址')
        addresses=socket.getaddrinfo(u.hostname,u.port or (443 if u.scheme=='https' else 80),type=socket.SOCK_STREAM)
        proxy=requests.utils.select_proxy(url,requests.utils.get_environ_proxies(url))
        fake_dns=[ipaddress.ip_network('198.18.0.0/15'),ipaddress.ip_network('2001:2::/48')]
        def public_address(address):
            ip=ipaddress.ip_address(address)
            return ip.is_global or bool(proxy and any(ip.version==network.version and ip in network for network in fake_dns) and not re.fullmatch(r'[0-9.]+',u.hostname))
        if not addresses or any(not public_address(a[4][0]) for a in addresses):
            raise ValueError('网络资料仅支持公开站点，本机资料请使用文件或文件夹入口')
        with requests.get(url,stream=True,allow_redirects=False,timeout=(10,60),headers={'User-Agent':'JNIT-personal-reader/1.0'}) as response:
            if response.is_redirect:
                url=urljoin(url,response.headers['Location']);continue
            response.raise_for_status()
            chunks=[];size=0
            for part in response.iter_content(65536):
                check_stop()
                size+=len(part)
                if size>max_bytes:raise ValueError('远程资料超过单文件读取预算')
                chunks.append(part)
            return b''.join(chunks),url,response.headers.get('Content-Type','')
    raise ValueError('网页跳转次数过多')


class RemoteSource:
    def __init__(self, resource, cache):
        self.resource=resource
        self.base=Path(cache)/'remote'/resource['id'];self.base.mkdir(parents=True,exist_ok=True)
        self.manifest=self.base/'manifest.json';self.limits=Limits.load()
    def resolve(self):
        if self.manifest.exists():
            saved=json.loads(self.manifest.read_text('utf8'))
            target=self.base/saved['target']
            if time.time()-saved.get('fetched_at',0)<3600 and target.exists():
                if saved.get('kind')=='github_profile' and not saved.get('profile_format'):
                    page=target/'page.md'
                    if page.exists():
                        text=page.read_text(encoding='utf-8')
                        page.write_text(profile_text(text,saved.get('url',self.resource['location']),saved.get('visible_repositories',[])),encoding='utf-8')
                        saved['profile_format']=1
                        self.manifest.write_text(json.dumps(saved,ensure_ascii=False),'utf-8')
                return target,saved
        url=self.resource['location'];parts=urlsplit(url)
        segments=parts.path.strip('/').split('/')
        if parts.hostname in ('github.com','www.github.com') and len(segments)>=2 and segments[0] and segments[1]:
            return self.github(segments[0],segments[1].removesuffix('.git'),segments[2:])
        return self.web(url)
    def save(self,target,**metadata):
        value=dict(target=str(target.relative_to(self.base)),fetched_at=time.time(),**metadata)
        self.manifest.write_text(json.dumps(value,ensure_ascii=False,indent=2),'utf8')
        return target,value
    def github(self,owner,repo,selection=None):
        selection=selection or []
        if selection and (len(selection)<2 or selection[0] not in ('tree','blob')):
            raise ValueError('请提供公开仓库主页、文件或目录地址')
        branch=selection[1] if selection else None
        prefix='/'.join(selection[2:]) if selection else ''
        if selection and selection[0]=='blob':
            return self.web(f'https://raw.githubusercontent.com/{quote(owner)}/{quote(repo)}/'+quote('/'.join(selection[1:]),safe='/'))
        repository=f'https://github.com/{quote(owner)}/{quote(repo)}.git'
        try:
            check_stop()
            result=subprocess.run(['git','ls-remote',repository,('refs/heads/'+branch) if branch else 'HEAD'],capture_output=True,text=True,
                                  timeout=45,env={**os.environ,'GIT_TERMINAL_PROMPT':'0'})
            revision=result.stdout.split()[0] if result.returncode==0 and result.stdout.strip() else ''
        except (OSError,subprocess.TimeoutExpired):
            revision=''
        if not re.fullmatch(r'[a-fA-F0-9]{40,64}',revision):
            raise ValueError('无法读取公开仓库版本，请检查网址、网络或仓库访问权限')
        raw,_,_=fetch_public(f'https://codeload.github.com/{quote(owner)}/{quote(repo)}/zip/{revision}',self.limits.file_mb*1_000_000)
        folder=self.base/revision;folder.mkdir(exist_ok=True);count=0;total=0
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            for member in archive.infolist():
                rel=Path(member.filename.partition('/')[2])
                if prefix and not (rel.as_posix()==prefix or rel.as_posix().startswith(prefix.rstrip('/')+'/')):continue
                if member.is_dir() or not rel.parts or any(p in SKIP or p.startswith('.') for p in rel.parts):continue
                if rel.suffix.lower() not in TEXT|{'.pdf','.docx'}:continue
                if re.search(r'secret|credential|password|token',rel.name,re.I):continue
                if member.file_size>self.limits.file_mb*1_000_000:continue
                total+=member.file_size
                if count>=self.limits.max_files or total>self.limits.total_mb*1_000_000:raise ValueError('仓库解压内容超过读取预算')
                target=(folder/rel).resolve()
                if not target.is_relative_to(folder.resolve()):raise ValueError('仓库内存在非法路径')
                # Do not extract archive symlinks or execute any repository content.
                if (member.external_attr>>16)&0o170000==0o120000:continue
                target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(archive.read(member));count+=1
        if not count:raise ValueError('仓库没有可解析的公开材料')
        return self.save(folder,kind='github',owner=owner,repo=repo,revision=revision,files=count,url=self.resource['location'])
    def web(self,url):
        raw,final,content_type=fetch_public(url,self.limits.file_mb*1_000_000)
        if urlsplit(final).path.lower().endswith('.docx') or 'wordprocessingml' in content_type:
            target=self.base/(hashlib.sha256(raw).hexdigest()+'.docx');target.write_bytes(raw)
            return self.save(target,kind='web',url=final,authors=[])
        if raw.startswith(b'%PDF') or 'application/pdf' in content_type:
            digest=hashlib.sha256(raw).hexdigest();target=self.base/(digest+'.pdf');target.write_bytes(raw)
            return self.save(target,kind='web',url=final,authors=[])
        suffix=Path(urlsplit(final).path).suffix.lower()
        if suffix in TEXT and suffix not in ('.html','.htm') and ('text/html' not in content_type):
            target=self.base/(hashlib.sha256(raw).hexdigest()+suffix);target.write_bytes(raw)
            return self.save(target,kind='web',url=final,authors=[])
        charset=re.search(r'charset=["\']?([a-zA-Z0-9_-]+)',content_type)
        encoding=charset.group(1) if charset else 'utf8'
        try:html=raw.decode(encoding,errors='replace')
        except LookupError:html=raw.decode('utf8',errors='replace')
        page=Page();page.feed(html)
        authors=[a.strip() for a in page.meta.get('citation_author',[]) if a.strip()]
        text=page.text()
        if not text:raise ValueError('该网页没有可提取正文，可能需要登录或浏览器脚本')
        # Preserve ordered citation metadata before the page body.
        header='\n'.join(['# '+(page.meta.get('citation_title') or [final])[0],
                           '原文 '+final]+['作者 '+str(i+1)+' '+a for i,a in enumerate(authors)])
        folder=self.base/hashlib.sha256(raw).hexdigest();folder.mkdir(exist_ok=True)
        (folder/'page.md').write_text(header+'\n\n'+text,'utf8')
        address = urlsplit(final)
        owner = address.path.strip('/')
        if address.hostname in ('github.com', 'www.github.com') and owner and '/' not in owner:
            # Only keep repository links already present on this page.
            pattern = rf'/{re.escape(owner)}/[A-Za-z0-9_.-]+/?'
            repos = sorted({urlsplit(link).path.rstrip('/') for link in page.links
                            if urlsplit(urljoin(final, link)).hostname == address.hostname
                            and re.fullmatch(pattern, urlsplit(link).path, re.I)})
            (folder/'page.md').write_text(profile_text(text,final,repos[:50]),encoding='utf-8')
            return self.save(folder, kind='github_profile', url=final,
                             visible_repositories=repos[:50],profile_format=1)
        paper_links=page.meta.get('citation_pdf_url',[])
        linked_pdfs=list(dict.fromkeys(link for link in page.links if urlsplit(link).path.lower().endswith('.pdf')))
        if self.resource['category']=='paper' or authors or urlsplit(final).hostname in ('arxiv.org','www.arxiv.org') or len(linked_pdfs)==1:
            if urlsplit(final).hostname in ('arxiv.org','www.arxiv.org') and '/abs/' in urlsplit(final).path:
                paper_links=['https://arxiv.org/pdf/'+urlsplit(final).path.split('/abs/',1)[1]]
            if not paper_links:
                paper_links=linked_pdfs[:1]
            if paper_links:
                try:
                    pdf,pdf_url,_=fetch_public(urljoin(final,paper_links[0]),self.limits.file_mb*1_000_000)
                    if pdf.startswith(b'%PDF'):(folder/'paper.pdf').write_bytes(pdf)
                    else:raise ValueError('链接未返回 PDF')
                except (ValueError,OSError,requests.RequestException) as error:
                    return self.save(folder,kind='web',url=final,authors=authors,warning='论文页面已读取，全文获取失败：'+type(error).__name__)
        return self.save(folder,kind='web',url=final,authors=authors)


def profile_text(text,url,repositories):
    """Preserve observed repository links ahead of site navigation, never infer skills."""
    marker=re.search(r"(?im)^\s*(?:Popular repositories|Pinned)\s*$",text)
    body=text[marker.start():] if marker else text
    links="\n".join("- https://github.com"+r for r in repositories)
    return "# GitHub 主页\n原文 "+url+"\n页面可见仓库链接（不表示已读取实现）\n"+links+"\n\n"+body
