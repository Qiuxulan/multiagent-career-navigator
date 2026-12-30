"""Bounded local computations and continuous windows for reports and code."""
import ast
import csv
import hashlib
import io
import re
from decimal import Decimal
from pathlib import PurePosixPath
from ..cancellation import check_stop

NUMBER = re.compile(r'[+-]?(?:\d{1,24}(?:\.\d{1,15})?|\.\d{1,15})$')
CODE = {'.py','.js','.ts','.tsx','.jsx','.java','.cpp','.c','.go','.rs','.h'}
TABLE = re.compile(r'^\s*(?:表\s*\d|table\s*\d|\|.*\|.*\||\S+\t\S+\t)',re.I)
METHOD = re.compile(r'^\s*(?:(?:public|private|static|protected|final|async|export|function|def|fn|func)\s+)+.*?\(')
def csv_summary(text):
    """First record is a header. Never infer relevance labels or include missing ranks as zero."""
    reader = csv.reader(io.StringIO(text,newline=''),strict=True)
    try:
        header = next(reader,[])
        if not header or not all(h.strip() for h in header) or len(set(header))!=len(header):
            return {'error':'表头为空或重名，未统计'}
        names = header[:16]
        stats = [dict(n=0,total=Decimal(0),missing=0,top10=0) for name in names]
        rows = 0
        for row in reader:
            if not row:
                continue
            if len(row)!=len(header):
                return {'error':'列数不一致，未统计'}
            rows += 1
            if rows%512==0:
                check_stop()
            for label,raw,s in zip(names,row,stats):
                raw = raw.strip()
                if not NUMBER.fullmatch(raw):
                    s['missing']+=1
                    continue
                num = Decimal(raw)
                s['n']+=1
                s['total']+=num
                s['min']=min(s.get('min',num),num)
                s['max']=max(s.get('max',num),num)
                if 1<=num<=10 and num==int(num):
                    s['top10']+=1
    except csv.Error:
        return {'error':'CSV 格式或字段长度异常，未统计'}
    columns=[]
    for name,s in zip(names,stats):
        if not s['n']:
            continue
        out=dict(column=name[:60],numeric=s['n'],non_numeric=s['missing'],
                 mean=str(round(s['total']/s['n'],6)),minimum=str(s['min']),maximum=str(s['max']))
        if re.search(r'rank|名次|排名',name,re.I):
            out['rank_1_to_10']=s['top10']
        columns.append(out)
    return dict(rows=rows,header=[n[:60] for n in names],column_count=len(header),
                numeric_columns=columns,rule='第一条为表头，跳过空行。均值只计数值，名次只数1至10的整数，不推导召回率。')


def regions(path,lines):
    """Yield table headers, whole small functions and callable boundaries for oversized functions."""
    ext = PurePosixPath(path).suffix.lower()
    if ext=='.py':
        try:
            tree=ast.parse('\n'.join(lines))
            for obj in ast.walk(tree):
                if isinstance(obj,(ast.FunctionDef,ast.AsyncFunctionDef)):
                    yield 'function',obj.lineno-1,obj.end_lineno
            return
        except (SyntaxError,ValueError,RecursionError):
            pass
    if ext in CODE:
        for i,line in enumerate(lines):
            if not METHOD.search(line):
                continue
            depth=0
            for j in range(i,min(i+180,len(lines))):
                part=lines[j].split('//')[0]
                depth+=part.count('{')-part.count('}')
                if depth<=0 and '}' in part:
                    yield 'function',i,j+1
                    break
                if depth==0 and (j>i+5 or ';' in part):
                    break
    else:
        for i,line in enumerate(lines):
            if TABLE.search(line) and (not i or not TABLE.search(lines[i-1])):
                end=i+1
                while end<min(i+100,len(lines)) and lines[end].strip() and not re.match(
                        r'^\s*(?:表\s*\d|图\s*\d|#{1,4} |table\s*\d)',lines[end],re.I):
                    end+=1
                yield 'table',i,end


def sections(source,terms,cap=1100):
    """Find distinct dense lines, steps and numerical comparisons within one indexed span."""
    text=source['text']
    lines=text.split('\n')
    sizes=[0]
    for line in lines:
        sizes.append(sizes[-1]+len(line)+1)
    def fits(a,b):
        return sizes[b]-sizes[a]-1<=cap
    def emit(a,b,kind,score):
        excerpt='\n'.join(lines[a:b])
        start=source['start']+a
        ident=hashlib.sha256(f"{source['path']}:{source['revision']}:{source.get('page')}:{start}:{excerpt}".encode()).hexdigest()[:20]
        item=dict(source,id='S'+ident,start=start,end=source['start']+b-1,text=excerpt,
                  structure=kind,truncated=a>0 or b<len(lines) or source.get('truncated',False))
        return score,item
    def hits(value):
        value=value.lower()
        return {term for term in terms if len(term)>=2 and term in value}
    marked=[]
    for kind,a,b in regions(source['path'],lines):
        body='\n'.join(lines[a:b])
        words=hits(body)
        if not words:
            continue
        if fits(a,b) and b>a+1:
            numeric=len(re.findall(r'\d+\.\d+',body))
            bonus=(4+min(4,numeric//4)+min(4,body.count('±')) if kind=='table' else 4)
            yield emit(a,b,kind,len(words)+bonus)
        else:
            # Preserve header and let a separate verbatim window carry an outlying row.
            end=a+1
            while end<min(a+10,b) and fits(a,end+1):
                end+=1
            if fits(a,end):
                yield emit(a,end,kind+'_header',len(words)+1)
        if kind=='table':
            marked.append((a,b))
    ranked=[]
    for i,line in enumerate(lines):
        if not line.strip() or not fits(i,i+1):
            continue
        near='\n'.join(lines[max(0,i-1):i+3])
        direct=hits(line)
        if not direct:
            continue
        score=len(hits(near))+len(direct)*.5
        if '→' in near or '->' in near or re.search(r'\d\s*±|(?:步骤|流程|顺序|对照|复现)',near):
            score+=3
        if '→' in near or re.search(r'选优|选择标准|最低者|最高者|随机种子|验收顺序',near):
            score+=3
        if re.search(r'\d+\.\d+',near):
            score+=1
        if any(a<=i<b for a,b in marked):
            score+=1
        ranked.append((score,i))
    picked=[]
    for score,i in sorted(ranked,key=lambda x:-x[0]):
        if any(a<=i<b for a,b in picked):
            continue
        a,b=i,i+1
        while True:
            left=a>0 and fits(a-1,b)
            right=b<len(lines) and fits(a,b+1)
            if not left and not right:
                break
            if left and (not right or sizes[i]-sizes[a]<sizes[b]-sizes[i]):
                a-=1
            else:
                b+=1
        picked.append((a,b))
        yield emit(a,b,'lines',score)
        if len(picked)>=5:
            break
