"""Optional import of previous-market JD samples. Live search remains authoritative."""
import argparse
from contextlib import closing
import gzip
import json
import sqlite3
from pathlib import Path

DB = Path(__file__).resolve().parents[1]/'data'/'jobs'/'history.sqlite'


def build(ledger, start, end, fields, target=DB):
    from datetime import date
    if date.fromisoformat(start) > date.fromisoformat(end):
        raise ValueError('snapshot start must not follow end')
    target.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(target)) as db, db, gzip.open(ledger,'rt',encoding='utf-8-sig') as lines:
        db.execute('CREATE TABLE IF NOT EXISTS jobs (row_id INTEGER, title TEXT, company TEXT, city TEXT, start TEXT, end TEXT)')
        db.execute('DELETE FROM jobs')
        accepted = rejected = 0
        for index,line in enumerate(lines,1):
            try:
                obj=json.loads(line)
                title,company,city=(obj.get(fields[name]) or '' for name in ('title','company','city'))
                if not isinstance(title,str) or not title.strip():
                    raise ValueError
                db.execute('INSERT INTO jobs VALUES (?,?,?,?,?,?)',
                           (index,title[:300],str(company)[:200],str(city)[:120],start,end))
                accepted+=1
            except (ValueError, AttributeError):
                rejected+=1
        if not accepted:
            raise ValueError('no title matched, check field mapping')
    return dict(imported=accepted, skipped=rejected)


def hints(query, target=DB):
    import re
    if not target.is_file():
        return []
    tokens=list(dict.fromkeys(re.findall(r'[\w+#.-]{2,}',query.casefold())))[:6]
    if not tokens:
        return []
    where=' OR '.join('instr(lower(title), ?) > 0' for _ in tokens)
    with closing(sqlite3.connect(target)) as db:
        return [dict(row=row,title=title,company=company,city=city,start=start,end=end)
                for row,title,company,city,start,end in db.execute(
                    'SELECT * FROM jobs WHERE '+where+' ORDER BY row_id LIMIT 5',tokens)]


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('ledger',type=Path)
    p.add_argument('--start',required=True)
    p.add_argument('--end',required=True)
    for key in ('title','company','city'):
        p.add_argument('--'+key+'-field',default=key)
    args=p.parse_args()
    print(build(args.ledger,args.start,args.end,{k:getattr(args,k+'_field') for k in ('title','company','city')}))
