"""Incremental local index with lexical retrieval and immutable source locations."""
import hashlib
import json
import os
import re
import sqlite3
from collections import Counter, defaultdict, deque
from itertools import islice
from contextlib import contextmanager
from pathlib import Path
from ..cancellation import check_stop
from .limits import Limits

SKIP = {'.git', '.venv', 'venv', 'node_modules', '__pycache__', 'dist', 'build',
        '.idea', '.vscode', '.cache', '.pytest_cache', 'site-packages', 'runs'}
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
        return [(n + 1, page.extract_text() or '') for n, page in enumerate(reader.pages)]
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


def representative_files(files, limit):
    """Give each source and each directory a turn before taking more examples."""
    sources = defaultdict(lambda: defaultdict(list))
    for f in files:
        path = f.get('relative_path', f['path'])
        parent = path.rpartition('/')[0]
        sources[f.get('material_id')][parent].append(f)

    def priority(f):
        name = Path(f['path']).name.lower()
        if re.search(r'简历|resume|^cv[._ -]', name):
            return 0
        if name.startswith('readme') or re.search(r'报告|report', name):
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
        ordered = sorted(dirs, key=lambda d: (len(Path(d).parts), min(map(priority, dirs[d])), d))
        return rounds(sorted(dirs[d], key=priority) for d in ordered)

    return list(islice(rounds(sample(d) for d in sources.values()), limit))


class MaterialIndex:
    def __init__(self, root, cache_dir=None):
        self.limits = Limits.load()
        self.signature = f"v3:{self.limits.chunk_lines}:{self.limits.chunk_chars}:{self.limits.long_line_chars}:{self.limits.pdf_pages}:{self.limits.docx_mb}"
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
        self.stats = {}

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.db_path, timeout=30)
        try:
            with db:
                yield db
        finally:
            db.close()

    def refresh(self):
        stats = dict(discovered=0, parsed=0, reused=0, removed=0, excluded=0, errors=[], limited=False)
        seen = set()
        total_bytes = 0
        with self.connect() as db:
            saved = db.execute("SELECT value FROM settings WHERE key='parser'").fetchone()
            reparse = not saved or saved[0] != self.signature
            for folder, dirs, names in os.walk(self.root, followlinks=False):
                check_stop()
                if self.only_file:
                    dirs[:] = []
                    names = [self.only_file]
                dirs[:] = sorted(d for d in dirs if d not in SKIP and not d.startswith('.')
                                 and not (Path(folder)/d).is_symlink())
                for name in sorted(names):
                    check_stop()
                    p = Path(folder)/name
                    if p.is_symlink() or name.startswith(('.', '~$')) or re.search(r'(?i)(secret|credential|token|password|对话|chat_history)', name):
                        stats['excluded'] += 1
                        continue
                    if p.suffix.lower() not in TEXT | {'.pdf', '.docx'}:
                        stats['excluded'] += 1
                        continue
                    rel = p.relative_to(self.root).as_posix()
                    stats['discovered'] += 1
                    if stats['discovered'] > self.limits.max_files or total_bytes >= self.limits.total_mb * 1_000_000:
                        stats['limited'] = True
                        break
                    seen.add(rel)
                    try:
                        size = p.stat().st_size
                        if size > self.limits.file_mb * 1_000_000:
                            raise ValueError(f'单文件超过 {self.limits.file_mb}MB，未索引')
                        raw = p.read_bytes()
                        total_bytes += len(raw)
                        digest = hashlib.sha256(raw).hexdigest()
                        old = db.execute('SELECT digest FROM files WHERE path=?', (rel,)).fetchone()
                        if old and old[0] == digest and not reparse:
                            stats['reused'] += 1
                            continue
                        pages = parse_file(p, raw, self.limits)
                        self._remove(db, rel)
                        project = self._project(p)
                        excerpt = '\n'.join(t[:700] for _, t in pages[:1])[:700]
                        db.execute('INSERT INTO files VALUES (?,?,?,?,?,?)', (rel, digest, size, project, p.suffix, excerpt))
                        for page, text in pages:
                            for start, end, section, body, truncated in chunks(text, self.limits):
                                ident = 'E' + hashlib.sha256(f'{rel}:{digest}:{page}:{start}:{self.signature}'.encode()).hexdigest()[:18]
                                db.execute('INSERT INTO passages VALUES (?,?,?,?,?,?,?,?,?)',
                                           (ident, rel, digest, page, start, end, section, body, truncated))
                                contextual = ' '.join(tokens(f'{project} {rel} {section}'))
                                db.execute('INSERT INTO search VALUES (?,?,?)', (ident, contextual, ' '.join(tokens(body))))
                        stats['parsed'] += 1
                    except Exception as error:
                        self._remove(db, rel)
                        stats['errors'].append(dict(path=rel, error=type(error).__name__, message=str(error)[:150]))
                if stats['limited']:
                    break
            if not stats['limited']:
                for rel, in db.execute('SELECT path FROM files').fetchall():
                    if rel not in seen:
                        self._remove(db, rel)
                        stats['removed'] += 1
            if not stats['limited']:
                db.execute("INSERT OR REPLACE INTO settings VALUES ('parser',?)", (self.signature,))
            stats['read_bytes'] = total_bytes
            stats['limits'] = self.limits.__dict__
            stats['indexed'] = db.execute('SELECT count(*) FROM files').fetchone()[0]
            stats['chunks'] = db.execute('SELECT count(*) FROM passages').fetchone()[0]
        self.stats = stats
        return stats

    @staticmethod
    def _remove(db, rel):
        db.execute('DELETE FROM search WHERE id IN (SELECT id FROM passages WHERE path=?)', (rel,))
        db.execute('DELETE FROM passages WHERE path=?', (rel,))
        db.execute('DELETE FROM files WHERE path=?', (rel,))

    def _project(self, path):
        parent = path.parent
        while parent != self.root:
            if any((parent/marker).exists() for marker in ('.git', 'README.md', 'pyproject.toml', 'package.json')):
                return parent.relative_to(self.root).as_posix()
            parent = parent.parent
        return path.relative_to(self.root).parts[0] if path.parent != self.root else '.'

    def overview(self):
        with self.connect() as db:
            records = [dict(zip(('path','revision','size','project','type','excerpt'), row))
                       for row in db.execute('SELECT * FROM files ORDER BY path')]
        return dict(root=str(self.selected), stats=self.stats, files=records)

    @staticmethod
    def _row(row):
        return dict(kind='local_file', **dict(zip(('id','path','revision','page','start','end','section','text','truncated'), row)))

    def search(self, query, limit=None, expand=True):
        limit = limit or self.limits.search_hits
        terms = list(dict.fromkeys(tokens(query)))[:100]
        if not terms:
            return []
        match = ' OR '.join('"'+t+'"' for t in terms)
        with self.connect() as db:
            ranked = db.execute('SELECT p.* FROM search s JOIN passages p ON p.id=s.id '
                                'WHERE search MATCH ? ORDER BY bm25(search,0,3,1) LIMIT ?', (match, limit*8)).fetchall()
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

    def panorama(self, limit=None):
        limit = limit or self.limits.overview_hits
        with self.connect() as db:
            files = [dict(path=path, project=project) for path, project in
                     db.execute('SELECT path,project FROM files ORDER BY path')]
            chosen = []
            projects = Counter()
            for file in representative_files(files, len(files)):
                path, project = file['path'], file['project']
                if projects[project] >= self.limits.per_file:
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
