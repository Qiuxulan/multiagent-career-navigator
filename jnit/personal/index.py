"""Incremental local index with lexical retrieval and immutable source locations."""
import hashlib
import json
import os
import re
import sqlite3
import stat as filemode
from collections import Counter, defaultdict, deque
from itertools import islice
from contextlib import contextmanager
from pathlib import Path
from ..cancellation import check_stop, RunStopped
from .limits import Limits
from .structure import csv_summary

SKIP = {'.git', '.venv', 'venv', 'node_modules', '__pycache__', 'dist', 'build',
        '.idea', '.vscode', '.cache', '.pytest_cache', 'site-packages', 'runs', 'vendor', 'target', 'coverage', 'out'}
TEXT = {'.html', '.htm', '.md', '.mdx', '.txt', '.rst', '.py', '.js', '.ts', '.tsx', '.jsx', '.java',
        '.csv', '.c', '.cpp', '.h', '.go', '.rs', '.sql', '.yaml', '.yml', '.toml', '.json', '.ipynb'}


def tokens(text):
    words = re.findall(r'[a-z][a-z0-9_+.-]*|[\u4e00-\u9fff]+', text.lower())
    result = []
    for word in words:
        if re.fullmatch(r'[\u4e00-\u9fff]+', word):
            result.extend(word[i:i+2] for i in range(len(word)-1))
        else:
            result.extend(re.findall(r'[a-z0-9]+', word))
    return result


def parse_file(path, raw, limits=None):
    limits = limits or Limits.load()
    if path.suffix.lower() == '.pdf':
        from pypdf import PdfReader
        import io
        reader = PdfReader(io.BytesIO(raw))
        if len(reader.pages) > limits.pdf_pages:
            raise ValueError(f'PDF 超过 {limits.pdf_pages} 页')
        pages = []
        for n, page in enumerate(reader.pages, 1):
            check_stop()
            pages.append((n, page.extract_text() or ''))
        return pages
    if path.suffix.lower() == '.docx':
        import io, zipfile
        from xml.etree import ElementTree as ET
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            if archive.getinfo('word/document.xml').file_size > limits.docx_mb * 1_000_000:
                raise ValueError('DOCX 解压正文过大')
            tree = ET.fromstring(archive.read('word/document.xml'))
        ns = {'w': 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'}
        paragraphs = [''.join(t.text or '' for t in p.findall('.//w:t', ns))
                      for p in tree.findall('.//w:p', ns)]
        return [(None, '\n'.join(paragraphs))]
    text = None
    for encoding in ('utf-8-sig', 'utf-16', 'gb18030'):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeError:
            continue
    if text is None or '\x00' in text:
        raise ValueError('无法解析文本编码')
    if path.suffix.lower() in ('.html','.htm'):
        from .remote import Page
        page=Page();page.feed(text);text=page.text()
    if path.suffix.lower() == '.ipynb':
        notebook=json.loads(text);parts=[]
        for i,cell in enumerate(notebook.get('cells',[])):
            parts.append(f"# Cell {i+1} ({cell.get('cell_type','')})\n"+''.join(cell.get('source',[])))
            for output in cell.get('outputs',[]):
                value=output.get('text') or output.get('data',{}).get('text/plain')
                if value:
                    value=''.join(value) if isinstance(value,list) else str(value)
                    parts.append('## 单元文本输出\n'+value)
        text='\n'.join(parts)
    return [(None, text)]


def chunks(text, limits=None):
    limits = limits or Limits.load()
    lines = text.splitlines()
    section = ''
    start = 0
    while start < len(lines):
        end = start
        size = 0
        while end < len(lines) and end-start < limits.chunk_lines:
            line = lines[end]
            if end > start + 8 and re.match(r'^#{1,4}\s|^(?:async )?def |^class ', line):
                break
            if size + len(line) > limits.chunk_chars and end > start:
                break
            size += len(line) + 1
            end += 1
        headings = [l.strip() for l in lines[start:end] if re.match(r'^#{1,4}\s|^(?:async )?def |^class ', l)]
        if headings:
            section = headings[0][:200]
        body = '\n'.join(lines[start:end])
        # Long generated lines are excluded explicitly rather than silently truncated.
        if len(body) > limits.long_line_chars:
            yield start+1, end, section, body[:limits.long_line_chars], True
        elif body.strip():
            yield start+1, end, section, body, False
        if end == len(lines):
            break
        start = max(start+1, end-5) if end-start >= 15 else end


def reference_only(path):
    """An explicit folder label is stronger than a heuristic like '个人贡献' in a filename."""
    return any(marker in path for marker in ('仅供参考', '仅作参考', '只作参考', '只供参考', '非本人作品'))


def representative_files(files, limit):
    """Give each source and each directory a turn before taking more examples."""
    sources = defaultdict(lambda: defaultdict(list))
    for f in files:
        path = f.get('relative_path', f['path'])
        parent = path.rpartition('/')[0]
        sources[f.get('material_id')][parent].append(f)

    def priority(f):
        name = Path(f['path']).name.lower()
        if f.get('reference_only') or reference_only(f['path']):
            return 4
        if re.search(r'模板|模版|template|教学大纲|实验.*要求|作业.*要求', name):
            return 3
        if re.search(r'简历|个人说明|resume|^cv[._ -]', name):
            return 0
        if name.startswith('readme') or re.search(r'报告|report', name):
            return 1
        if re.search(r'分工|贡献|成果|总结|实验|论文|paper|author|contribut', name):
            return 1
        return 2 if name.endswith(('.pdf', '.docx', '.md', '.ipynb')) else 3

    def rounds(groups):
        active = deque(map(iter, groups))
        while active:
            group = active.popleft()
            item = next(group, None)
            if item is not None:
                yield item
                active.append(group)

    def sample(dirs):
        # Round-robin recursively so a project with many subdirectories gets one
        # turn alongside each sibling course or paper directory.
        def walk(prefix):
            own = sorted(dirs.get(prefix, []), key=priority)
            children = {}
            for directory in dirs:
                relative = directory[len(prefix)+1:] if prefix else directory
                if relative and (not prefix or directory.startswith(prefix+'/')):
                    child = relative.split('/')[0]
                    children[child] = (prefix+'/' if prefix else '')+child
            preferred = [f for f in own if priority(f) <= 1]
            deferred = [f for f in own if priority(f) > 1]
            streams = ([iter(preferred)] if preferred else []) + [walk(children[k]) for k in sorted(children)]
            if deferred:
                streams.append(iter(deferred))
            return rounds(streams)
        return walk('')

    return list(islice(rounds(sample(d) for d in sources.values()), limit))


class MaterialIndex:
    def __init__(self, root, cache_dir=None):
        self.limits = Limits.load()
        self.signature = f"v4:{self.limits.chunk_lines}:{self.limits.chunk_chars}:{self.limits.long_line_chars}:{self.limits.pdf_pages}:{self.limits.docx_mb}"
        selected = Path(root).expanduser().resolve()
        if not selected.exists() or not (selected.is_dir() or selected.is_file()):
            raise ValueError('个人材料不存在')
        self.only_file = selected.name if selected.is_file() else None
        self.root = selected.parent if self.only_file else selected
        self.selected = selected
        base = Path(cache_dir) if cache_dir else Path(__file__).resolve().parents[2] / 'runs' / 'personal'
        base.mkdir(parents=True, exist_ok=True)
        self.db_path = base / (hashlib.sha256(str(self.selected).encode()).hexdigest()[:20] + '.sqlite')
        with self.connect() as db:
            db.executescript('''CREATE TABLE IF NOT EXISTS files(path TEXT PRIMARY KEY, digest TEXT, size INTEGER,
                project TEXT, type TEXT, excerpt TEXT);
                CREATE TABLE IF NOT EXISTS passages(id TEXT PRIMARY KEY, path TEXT, digest TEXT, page INTEGER,
                start INTEGER, end INTEGER, section TEXT, text TEXT, truncated INTEGER);
                CREATE INDEX IF NOT EXISTS by_file ON passages(path,page,start);
                CREATE VIRTUAL TABLE IF NOT EXISTS search USING fts5(id UNINDEXED, context, body);''')
            db.execute('CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT)')
            db.execute('CREATE TABLE IF NOT EXISTS csv_metrics(path TEXT PRIMARY KEY, digest TEXT, summary TEXT)')
            if 'stamp' not in {r[1] for r in db.execute('PRAGMA table_info(files)')}:
                db.execute('ALTER TABLE files ADD COLUMN stamp TEXT')
        self.stats = {}
        self.catalog = {}

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.db_path, timeout=30)
        try:
            with db:
                yield db
        finally:
            db.close()

    @staticmethod
    def _stamp(stat):
        return f'{stat.st_size}:{stat.st_mtime_ns}:{stat.st_ctime_ns}'

    def _inventory(self, stats):
        """Reuse directory entry metadata and propagate the nearest project marker."""
        if self.only_file:
            yield '', '.', [self.selected]
            return
        stack = [(self.root, '', '.')]
        markers = {'.git', 'readme.md', 'pyproject.toml', 'package.json'}
        while stack:
            check_stop()
            directory, prefix, project = stack.pop()
            try:
                with os.scandir(directory) as scan:
                    entries = sorted(scan, key=lambda e: e.name)
            except OSError as error:
                stats['errors'].append(dict(path=prefix or '.', error=str(error)[:150]))
                continue
            if prefix and any(e.name.lower() in markers for e in entries):
                project = prefix
            files, children = [], []
            for e in entries:
                try:
                    if e.is_symlink() or getattr(e, 'is_junction', lambda: False)():
                        stats['excluded'] += 1
                    elif e.is_dir(follow_symlinks=False):
                        if not e.name.startswith('.') and e.name.lower() not in SKIP:
                            rel = prefix + '/' + e.name if prefix else e.name
                            children.append((e.path, rel, project if prefix else e.name))
                    else:
                        files.append(e)
                except OSError as error:
                    stats['errors'].append(dict(path=e.name, error=str(error)[:150]))
            stack.extend(reversed(children))
            yield prefix, project, files

    def refresh(self, max_files=None):
        """Inventory only. Cached passages stay searchable only for current files."""
        stats = dict(discovered=0, parsed=0, reused=0, removed=0, excluded=0, errors=[],
                     limited=False, read_bytes=0)
        limit = self.limits.max_files if max_files is None else max_files
        self.catalog = {}
        with self.connect() as db:
            saved = db.execute("SELECT value FROM settings WHERE key='parser'").fetchone()
            if not saved or saved[0] != self.signature:
                # Legacy caches have no file stamps and no matching FTS rowids.
                for table in ('search', 'passages', 'files', 'csv_metrics'):
                    db.execute('DELETE FROM ' + table)
                db.execute("INSERT OR REPLACE INTO settings VALUES ('parser',?)", (self.signature,))
            cached = {r[0]: r[1:] for r in db.execute('SELECT path,stamp,digest,excerpt FROM files')}
            metrics = {p:json.loads(s) for p,s in db.execute(
                'SELECT m.path,m.summary FROM csv_metrics m JOIN files f ON f.path=m.path AND f.digest=m.digest')}
            for folder, project, entries in self._inventory(stats):
                for entry in entries:
                    check_stop()
                    name = entry.name
                    suffix = os.path.splitext(name)[1].lower()
                    if (suffix not in TEXT | {'.pdf', '.docx'} or name.startswith(('.', '~$'))
                            or re.search(r'(?i)(secret|credential|token|password|对话|chat_history)', name)):
                        stats['excluded'] += 1
                        continue
                    if len(self.catalog) >= limit:
                        stats['limited'] = True
                        break
                    rel = folder + '/' + name if folder else name
                    try:
                        stat = entry.stat(follow_symlinks=False)
                        if not filemode.S_ISREG(stat.st_mode):
                            stats['excluded'] += 1
                            continue
                        if stat.st_size > self.limits.file_mb * 1_000_000:
                            raise ValueError('单文件超过读取预算')
                    except (OSError, ValueError) as error:
                        stats['errors'].append(dict(path=rel, error=str(error)[:150]))
                        continue
                    stamp = self._stamp(stat)
                    old = cached.get(rel)
                    valid = old and old[0] == stamp and (suffix!='.csv' or rel in metrics)
                    if valid:
                        stats['reused'] += 1
                    self.catalog[rel] = dict(path=rel, stamp=stamp, size=stat.st_size,
                                             type=suffix, project=project,
                                             revision=old[1] if valid else None,
                                             excerpt=old[2] if valid else '')
                    if valid and suffix=='.csv':
                        self.catalog[rel]['csv_stats']=metrics[rel]
                if stats['limited']:
                    break
            for rel in cached:
                if not self.catalog.get(rel, {}).get('revision'):
                    self._remove(db, rel)
                    stats['removed'] += 1
            stats.update(discovered=len(self.catalog), indexed=stats['reused'],
                         chunks=db.execute('SELECT count(*) FROM passages').fetchone()[0])
        self.stats = stats
        return stats

    def read(self, paths):
        """Parse just the selected files. A failed or cancelled parse cannot leave partial FTS rows."""
        with self.connect() as db:
            for rel in paths:
                check_stop()
                f = self.catalog[rel]
                if f['revision'] or f.get('failed'):
                    continue
                path = self.root / rel
                db.execute('SAVEPOINT one_file')
                try:
                    if (path.is_symlink() or path.resolve() != path or
                            self._stamp(path.stat()) != f['stamp']):
                        raise ValueError('材料在扫描后发生变化，请重新分析')
                    raw = path.read_bytes()
                    self.stats['read_bytes'] += len(raw)
                    if self._stamp(path.stat()) != f['stamp']:
                        raise ValueError('材料在读取时发生变化，请重新分析')
                    digest = hashlib.sha256(raw).hexdigest()
                    pages = parse_file(path, raw, self.limits)
                    if f['type']=='.csv':
                        summary=csv_summary(pages[0][1])
                        db.execute('INSERT OR REPLACE INTO csv_metrics VALUES (?,?,?)',
                                   (rel,digest,json.dumps(summary,ensure_ascii=False)))
                        f['csv_stats']=summary
                    excerpt = next((t[:350] for _, t in pages if t.strip()), '')
                    count = 0
                    for page, text in pages:
                        check_stop()
                        for start, end, section, body, truncated in chunks(text, self.limits):
                            check_stop()
                            ident = 'E' + hashlib.sha256(f'{rel}:{digest}:{page}:{start}:{self.signature}'.encode()).hexdigest()[:18]
                            cur = db.execute('INSERT INTO passages VALUES (?,?,?,?,?,?,?,?,?)',
                                             (ident, rel, digest, page, start, end, section, body, truncated))
                            context = ' '.join(tokens(f"{f['project']} {rel} {section}"))
                            db.execute('INSERT INTO search(rowid,id,context,body) VALUES (?,?,?,?)',
                                       (cur.lastrowid, ident, context, ' '.join(tokens(body))))
                            count += 1
                    if not count:
                        raise ValueError('无可提取文字，请检查空文件或扫描件')
                    db.execute('INSERT INTO files(path,digest,size,project,type,excerpt,stamp) VALUES (?,?,?,?,?,?,?)',
                               (rel, digest, len(raw), f['project'], f['type'], excerpt, f['stamp']))
                    db.execute('RELEASE one_file')
                except RunStopped:
                    db.execute('ROLLBACK TO one_file')
                    db.execute('RELEASE one_file')
                    raise
                except Exception as error:
                    db.execute('ROLLBACK TO one_file')
                    db.execute('RELEASE one_file')
                    f['failed'] = True
                    self.stats['errors'].append(dict(path=rel, error=type(error).__name__, message=str(error)[:150]))
                    continue
                f.update(revision=digest, excerpt=excerpt)
                self.stats['parsed'] += 1
                self.stats['indexed'] += 1
                self.stats['chunks'] += count

    @staticmethod
    def _remove(db, rel):
        db.execute('DELETE FROM csv_metrics WHERE path=?',(rel,))
        db.execute('DELETE FROM search WHERE rowid IN (SELECT rowid FROM passages WHERE path=?)', (rel,))
        db.execute('DELETE FROM passages WHERE path=?', (rel,))
        db.execute('DELETE FROM files WHERE path=?', (rel,))

    def overview(self):
        return dict(root=str(self.selected), stats=self.stats, files=list(self.catalog.values()))

    @staticmethod
    def _row(row):
        return dict(kind='local_file', **dict(zip(('id','path','revision','page','start','end','section','text','truncated'), row)))

    def search(self, query, limit=None, expand=True, *, paths=None):
        limit = limit or self.limits.search_hits
        terms = list(dict.fromkeys(tokens(query)))[:100]
        if not terms:
            return []
        match = ' OR '.join('"'+t+'"' for t in terms)
        condition, params = '', [match]
        if paths is not None:
            # Match the requested file before ranking. A shared extension like .py is not evidence.
            active = sorted(p for p in paths if self.catalog[p]['revision'])
            if not active:
                return []
            if len(active) <= 100:
                condition = 'AND p.path IN (' + ','.join('?' for _ in active) + ') '
                params.extend(active)
            else:
                condition = 'AND p.path IN (SELECT value FROM json_each(?)) '
                params.append(json.dumps(active, ensure_ascii=False))
        with self.connect() as db:
            ranked = db.execute('SELECT p.* FROM search s JOIN passages p ON p.id=s.id '
                                'WHERE search MATCH ? ' + condition + 'ORDER BY bm25(search,0,3,1) LIMIT ?',
                                [*params, limit*8]).fetchall()
        chosen = []; by_file = Counter(); seen_text = set()
        for row in ranked:
            item = self._row(row)
            fingerprint = hashlib.sha256(item['text'].encode()).hexdigest()
            if by_file[item['path']] >= self.limits.per_file or fingerprint in seen_text:
                continue
            chosen.append(item); by_file[item['path']] += 1; seen_text.add(fingerprint)
            if len(chosen) >= limit:
                break
        return chosen

    def candidate_passages(self, paths, max_per_file=96):
        # Caller gives catalogue paths, never arbitrary filesystem names.
        with self.connect() as db:
            for path in paths:
                check_stop()
                if not self.catalog.get(path, {}).get('revision'):
                    continue
                for raw in db.execute('SELECT * FROM passages WHERE path=? ORDER BY page,start LIMIT ?',
                                      (path,max_per_file)):
                    yield self._row(raw)

    def local_spans(self, rel):
        """Only reconstruct contiguous indexed lines of a selected file. Never join across pages."""
        with self.connect() as db:
            rows = db.execute('SELECT * FROM passages WHERE path=? ORDER BY page,start LIMIT 96',(rel,))
            current=None
            for raw in rows:
                check_stop()
                row=self._row(raw)
                if (current and row['page']==current['page'] and not current['truncated']
                        and current['end']+1>=row['start'] and len(current['text'])+len(row['text'])<=64000):
                    overlap=current['end']+1-row['start']
                    current['text']+='\n'+'\n'.join(row['text'].split('\n')[overlap:])
                    current.update(end=row['end'],truncated=row['truncated'])
                else:
                    if current:
                        yield current
                    current=row
            if current:
                yield current

    def panorama(self, limit=None):
        limit = limit or self.limits.overview_hits
        with self.connect() as db:
            files = [dict(path=path, project=project) for path, project in
                     db.execute('SELECT path,project FROM files ORDER BY path')]
            chosen = []
            projects = Counter()
            for file in representative_files(files, len(files)):
                path, project = file['path'], file['project']
                if projects[project] >= max(3, self.limits.per_file) and project != '.':
                    continue
                row = db.execute('SELECT * FROM passages WHERE path=? ORDER BY page,start LIMIT 1', (path,)).fetchone()
                if row:
                    chosen.append(self._row(row))
                    projects[project] += 1
                if len(chosen) >= limit:
                    break
        return chosen

    def author_candidates(self, names, limit):
        """Find bylines even when the paper points to a later contributor list."""
        aliases = [a.strip().lower() for a in re.split(r'[,，;；\n]+', names) if len(a.strip()) >= 2]
        if not aliases:
            return []
        condition = ' OR '.join('instr(lower(text), ?)>0' for _ in aliases[:8])
        sql = f"""SELECT * FROM passages WHERE lower(path) LIKE '%.pdf' AND ({condition})
                  ORDER BY CASE WHEN page=1 OR lower(trim(text)) LIKE 'contributors%'
                  OR lower(trim(text)) LIKE 'authors%' OR trim(text) LIKE '作者%' THEN 0 ELSE 1 END,
                  start,page LIMIT ?"""
        results = {}
        with self.connect() as db:
            for row in db.execute(sql, (*aliases[:8], limit * 5)):
                item = self._row(row)
                results.setdefault(item['path'], item)
        return list(results.values())[:limit]
