"""Download source-only snapshots, pin commit URLs, then build the catalog."""
import argparse
import json
import time
from datetime import datetime,timezone
from pathlib import Path
import requests
import subprocess
import io
import zipfile
from resource_catalog import ROOT,ACTIVE_REPOS,build

REPOS=ACTIVE_REPOS
ROUTES=('ai-engineer','ai-agents','inference-engineering','ai-product-builder','backend','devops','mlops')
def get(url):
    error=None
    for i in range(3):
        try:
            r=requests.get(url,timeout=(10,45))
            r.raise_for_status()
            return r
        except requests.RequestException as ex:
            error=ex
            time.sleep(i+1)
    raise error

def selected(repo,path):
    low=path.lower()
    if low.startswith(('license','copying')) or low=='readme.md':return True
    if 'developer-roadmap' in repo:
        return any(path.startswith(prefix+r+'/') for r in ROUTES for prefix in ('src/data/roadmaps/','roadmaps/')) and Path(path).suffix in ('.json','.md','.mdx')
    if repo.startswith('huggingface/'):
        return Path(path).suffix in ('.md','.mdx','.yml','.yaml') and not path.startswith('.github/') and not any('/'+lang+'/' in '/'+path for lang in ('zh-CN','zh','fr','es','de','ko','ja','pt','ru','vi','tr','it','ar','hi'))
    return Path(path).suffix in ('.md','.mdx') and not path.startswith(('.github/','node_modules/'))

def main(repos=None, revision=None):
    ROOT.mkdir(parents=True,exist_ok=True)
    manifest=json.loads((ROOT/'manifest.json').read_text(encoding='utf8')) if (ROOT/'manifest.json').exists() else []
    for repo in repos or REPOS:
        previous=next((e for e in manifest if e['repo']==repo),None)
        manifest=[e for e in manifest if e['repo']!=repo]
        entry=dict(repo=repo,retrieved=datetime.now(timezone.utc).isoformat())
        manifest.append(entry)
        try:
            command=['git','ls-remote','https://github.com/'+repo+'.git','HEAD']
            rev=revision or subprocess.check_output(command,text=True,timeout=45).split()[0]
            archive_url='https://codeload.github.com/'+repo+'/zip/'+rev
            with zipfile.ZipFile(io.BytesIO(get(archive_url).content)) as archive:
                folder=ROOT/repo.replace('/','__')/rev
                paths=[]
                for member in archive.infolist():
                    _,_,path=member.filename.partition('/')
                    if member.is_dir() or not selected(repo,path):continue
                    target=(folder/path).resolve()
                    if not target.is_relative_to(folder.resolve()):raise ValueError('Unsafe source path')
                    target.parent.mkdir(parents=True,exist_ok=True)
                    target.write_bytes(archive.read(member))
                    paths.append(path)
                if len(paths)<3:raise ValueError('No course content selected')
                entry.update(revision=rev,folder=str(folder.relative_to(ROOT)),files=paths,selected=len(paths),downloaded=len(paths),errors=[],license_files=[p for p in paths if p.lower().startswith(('license','copying'))])
        except Exception as err:
            entry['error']=str(err)[:250]
            if previous and not previous.get('error'):
                manifest.remove(entry)
                previous['last_update_error']=entry['error']
                manifest.append(previous)
        print(entry['repo'],entry.get('downloaded'),entry.get('error',''),flush=True)
        (ROOT/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf8')

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--repo',action='append',choices=REPOS)
    parser.add_argument('--revision',help='Committed Git SHA for a single selected repository')
    args=parser.parse_args()
    if args.revision and len(args.repo or [])!=1:parser.error('--revision requires one --repo')
    main(args.repo,args.revision)
    print('Indexed',build(),flush=True)
