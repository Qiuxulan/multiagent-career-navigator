import html
import json
import os
import re
import sys
from pathlib import Path
from PySide6.QtWidgets import (QApplication,QMainWindow,QWidget,QLabel,QPushButton,
    QVBoxLayout,QHBoxLayout,QComboBox,QTextBrowser,QPlainTextEdit,QFileDialog,
    QMessageBox,QTabWidget,QSplitter)
from PySide6.QtCore import Qt,QThread,Signal,QUrl
from PySide6.QtGui import QDesktopServices,QKeySequence,QShortcut,QTextDocument,QPainter,QColor
import engine as e

def esc(s):
    return html.escape(str(s)).replace('\n','<br>')

COLORS={'个人分析':'#427565','职业匹配':'#456a96','行业分析':'#97733c','学习规划':'#89629b','共同建议':'#303e50','你':'#59636f'}
MATERIAL_LIMIT=60000
MATERIAL_FILE_LIMIT=40
MATERIAL_PREVIEW_PER_FILE=12000
MATERIAL_SUFFIXES={'.txt','.md','.py','.pdf','.json','.js','.jsx','.ts','.tsx','.java',
                   '.c','.h','.cpp','.cs','.go','.rs','.sql','.yaml','.yml','.toml','.html','.css'}
SKIP_DIRS={'.git','__pycache__','node_modules','dist','build','.venv','venv','.idea','.vscode'}

def read_material(path,limit=None):
    if path.stat().st_size>10000000: raise ValueError('单个文件不能超过 10 MB')
    if path.suffix.lower()=='.pdf':
        from pypdf import PdfReader
        parts=[]
        size=0
        for i,page in enumerate(PdfReader(path).pages[:10]):
            text=f'第{i+1}页 '+(page.extract_text() or '')
            parts.append(text)
            size+=len(text)
            if limit is not None and size>=limit: break
        return '\n'.join(parts)[:limit]
    with path.open(encoding='utf-8-sig') as file:
        return file.read() if limit is None else file.read(limit)

def read_folder_material(root):
    paths=[]
    for base,dirs,files in os.walk(root):
        dirs[:]=sorted(d for d in dirs if not d.startswith('.') and d not in SKIP_DIRS)
        for name in sorted(files):
            path=Path(base)/name
            relative=path.relative_to(root)
            looks_like_chat=re.search(r'聊天记录|对话导出|ai对话|chatgpt|conversation[s]?[_ .-]|gemini[_ .-]?(?:chat|对话)',str(relative),re.I)
            if (path.suffix.lower() in MATERIAL_SUFFIXES and not path.is_symlink()
                    and not name.startswith('.') and not looks_like_chat):
                paths.append(relative)
    if not paths: raise ValueError('文件夹中没有可读取的文本、代码或文字型 PDF')

    paths.sort(key=lambda p:(0 if re.search(r'readme|resume|cv|简历|报告|portfolio',p.stem,re.I) else 1,len(p.parts),str(p)))
    entries=[]
    for relative in paths[:MATERIAL_FILE_LIMIT]:
        try:
            text=read_material(root/relative,limit=MATERIAL_PREVIEW_PER_FILE).strip()
        except (OSError,UnicodeError,ValueError):
            continue
        if text: entries.append((relative,text))
    if not entries: raise ValueError('文件夹中没有可提取的文字')

    headers=['\n\n'+str(relative)+'\n' for relative,_ in entries]
    budget=MATERIAL_LIMIT-len(root.name)-sum(map(len,headers))
    if budget<len(entries): raise ValueError('文件路径过长，无法分配材料额度')
    allocations=[0]*len(entries)
    active=[i for i,(_,text) in enumerate(entries) if text]
    remaining=budget
    while active and remaining:
        share=max(1,remaining//len(active))
        unfinished=[]
        for i in active:
            take=min(len(entries[i][1])-allocations[i],share,remaining)
            allocations[i]+=take
            remaining-=take
            if allocations[i]<len(entries[i][1]): unfinished.append(i)
        if not unfinished: break
        active=unfinished

    parts=[root.name]
    for (relative,text),header,size in zip(entries,headers,allocations):
        if size: parts.append(header+text[:size])
    store=e.MaterialStore(entries,paths=paths,prefix=root.name,
                          loader=lambda relative:read_material(root/relative,limit=180000))
    return ''.join(parts),len(entries),store

class Grid(QWidget):
    def paintEvent(self,event):
        super().paintEvent(event)
        p=QPainter(self)
        p.setPen(QColor('#e2e5e9'))
        for x in range(0,self.width(),28):p.drawLine(x,0,x,self.height())
        for y in range(0,self.height(),28):p.drawLine(0,y,self.width(),y)

def reference_name(key,state):
    if key in state['sources']:
        source=state['sources'][key]
        title=source.get('title','')
        if key.startswith('U'): return '你的描述'
        if key.startswith('M'): return title if source.get('path') else '个人材料'
        return title[:24]+'…' if len(title)>24 else title or '网页依据'
    record=next((a for a in state['records'] if a['id']==key),None)
    if record:
        same=[a for a in state['records'] if a['role']==record['role']]
        return record['role']+' · 第'+str(same.index(record)+1)+'次意见'
    return '待核对依据'

def readable(text,state,links=False):
    pattern=r'(?<![A-Za-z0-9])(?:R\d+E\d+|R\d+|U\d+|M\d+(?:_\d+)*)(?![A-Za-z0-9])'
    def sub(m):
        title=reference_name(m[0],state)
        return f'[{title}](ref:{m[0]})' if links else title
    return re.sub(pattern,sub,str(text))

def render(text,state):
    text=str(text).replace('\\n','\n')
    text=re.sub(r'\[((?:R\d+E\d+|R\d+|U\d+|M\d+(?:_\d+)*))\]',r'\1',text)
    # Plain model paragraphs still receive readable breaks.
    if '\n' not in text and len(text)>160:
        text=re.sub(r'(?<=。)(?=事实|推断|建议|依据|预算|未核实|下一步|结论)', '\n\n',text)
    doc=QTextDocument()
    doc.setMarkdown(readable(html.escape(text),state,True))
    body=doc.toHtml().split('<body',1)[1].split('>',1)[1].rsplit('</body>',1)[0]
    return body

class Job(QThread):
    changed=Signal(str,object)
    def __init__(self,session,args,material_store):
        super().__init__()
        self.state=session
        self.args=args
        self.material_store=material_store
    def run(self):
        try:
            e.run(self.state,*self.args,emit=self.changed.emit,stop=self.isInterruptionRequested,
                  material_store=self.material_store)
        except Exception as err:
            self.changed.emit('error',str(err)[:180])

class MaterialJob(QThread):
    loaded=Signal(object)
    failed=Signal(str)
    def __init__(self,root):
        super().__init__()
        self.root=root
    def run(self):
        try:self.loaded.emit(read_folder_material(self.root))
        except Exception as err:self.failed.emit(str(err))

class Desk(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle('JNIT  /  职业协作工作台')
        self.resize(1440,900)
        self.setMinimumSize(1000,680)
        self.pending=[]
        self.job=None
        self.material_job=None
        self.attachment=''
        self.material_store=None
        self.material_parts=[]
        self.material_stores=[]
        self.material_keys=set()
        base=Grid()
        self.setCentralWidget(base)
        layout=QVBoxLayout(base)
        layout.setContentsMargins(18,12,18,12)
        layout.setSpacing(8)
        def row(parent):
            box=QHBoxLayout()
            parent.addLayout(box)
            return box
        def btn(label,slot,where,accent=False):
            b=QPushButton(label)
            if accent:b.setObjectName('action')
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(slot)
            where.addWidget(b)
            return b
        top=row(layout)
        top.addWidget(QLabel('<b style="font-family:Consolas;font-size:25px;letter-spacing:2px">JNIT.</b>　职业协作工作台'))
        top.addStretch()
        self.mode=QComboBox()
        self.mode.addItems(['动态调度','固定轮询'])
        top.addWidget(self.mode)
        self.export=btn('导出记录',self.save,top)
        self.fresh=btn('＋ 新会话',self.reset,top)
        self.reading=btn('专注阅读',self.toggle_reading,top)
        split=QSplitter()
        layout.addWidget(split,1)
        left=QWidget()
        col=QVBoxLayout(left)
        col.setContentsMargins(0,0,12,0)
        split.addWidget(left)
        self.chat=QTextBrowser()
        self.chat.document().setDefaultStyleSheet('p {line-height:155%;margin-top:8px;margin-bottom:12px} a {color:#456a96} li {margin-bottom:7px} h2,h3 {margin-top:15px;margin-bottom:9px}')
        self.chat.setOpenLinks(False)
        self.chat.anchorClicked.connect(self.jump)
        col.addWidget(self.chat,1)
        self.status=QLabel()
        self.status.setObjectName('status')
        self.status.setWordWrap(True)
        col.addWidget(self.status)
        self.input=QPlainTextEdit()
        self.input.setPlaceholderText('说说目标、经历和时间预算…  讨论中可随时补充条件')
        self.input.setFixedHeight(76)
        col.addWidget(self.input)
        controls=row(col)
        self.role=QComboBox()
        self.role.addItems(['群聊 · 全员']+['@'+x for x in e.ROLES])
        controls.addWidget(self.role)
        self.file=btn('添加文件',self.attach,controls)
        self.folder=btn('添加文件夹',self.attach_folder,controls)
        self.remove_material=btn('清空材料',lambda:self.clear_material(),controls)
        self.remove_material.setEnabled(False)
        controls.addStretch()
        self.stop=btn('停止',self.cancel,controls)
        self.send=btn('发送  Ctrl ↵',self.submit,controls,True)
        self.tabs=QTabWidget()
        self.trace=QTextBrowser()
        self.trace.setOpenLinks(False)
        self.trace.anchorClicked.connect(self.jump)
        self.log=QTextBrowser()
        self.tabs.addTab(self.trace,'查看依据')
        self.tabs.addTab(self.log,'协作进展')
        split.addWidget(self.tabs)
        split.setSizes([1000,360])
        bottom=row(layout)
        self.stats=QLabel()
        bottom.addWidget(self.stats)
        bottom.addStretch()
        self.hint=QLabel('材料仅由你主动选入 · 外部信息实时检索 · 关闭前请导出记录')
        self.hint.setObjectName('note')
        bottom.addWidget(self.hint)
        self.shortcut=QShortcut(QKeySequence('Ctrl+Return'),self)
        self.shortcut.activated.connect(self.submit)
        self.setStyleSheet("""
        QWidget {font:14px 'Microsoft YaHei UI';color:#27313c;background:#f1f3f5}
        QLabel {background:transparent}
        QTextBrowser,QPlainTextEdit {background:#ffffff;border:1px solid #27313c;border-radius:2px;padding:13px;selection-background-color:#b8cce5}
        QPushButton,QComboBox {padding:8px 12px;background:white;border:1px solid #27313c;border-bottom:3px solid #27313c;border-radius:2px}
        QPushButton:hover {background:#dee8f4}
        QPushButton#action {background:#456a96;color:white;font-weight:600}
        QPushButton:disabled {color:#9baeb6}
        QTabBar::tab {padding:9px 14px;background:#e2e7ee;border:1px solid #27313c}
        QTabBar::tab:selected {background:white;color:#456a96;border-bottom:3px solid #456a96;font-weight:bold}
        QTabWidget::pane {border:none}
        QLabel#status {color:#456a96;font-size:12px}
        QLabel#note {color:#627888;font-size:12px}
        QScrollBar:vertical {background:#edf0f4;width:9px}
        QScrollBar::handle:vertical {background:#a5b1c1;min-height:24px}
        QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0}
        QSplitter::handle {background:transparent;width:12px}
        """)
        self.reset()

    def toggle_reading(self):
        focused=not self.tabs.isHidden()
        self.tabs.setHidden(focused)
        self.hint.setHidden(focused)
        self.reading.setText('显示依据' if focused else '专注阅读')

    def reset(self):
        self.state=e.session()
        self.chat.setHtml('''<p style="font-family:Consolas;color:#456a96">01 / 开始一场讨论</p>
        <h1>先说说，你想去哪里。</h1>
        <p>从一段经历、一个目标，或一个拿不准的问题开始。</p>
        <p>四位顾问会共同核查岗位方向、行业变化、能力证据和阶段投入。<br>你可以比较未来数月的发展方向，并按周期规划学习、项目与复盘节点。</p>
        <hr><h3>从这个问题开始 ↗</h3>
        <p><a href="sample">做过 Python 和 Redis 课程项目，正在比较后端工程与数据工程。<br>未来 24 周，每周投入 8 小时，方向和学习路径怎么选？</a></p>
        <p style="color:#637083">选择下方角色可单独交流。点击发言中的来源名称，可以查看原文和判断依据。</p>''')
        self.trace.setText('每轮完成后，这里会展示原文、链接和未通过检查的依据。')
        self.log.clear()
        self.input.clear()
        self.clear_material()
        self.role.setCurrentIndex(0)
        self.status.setText('就绪')
        self.stop.setEnabled(False)
        self.refresh()

    def clear_material(self,clear_store=True):
        self.attachment=''
        self.material_parts=[]
        if clear_store:
            self.material_store=None
            self.material_stores=[]
            self.material_keys=set()
        self.remove_material.setEnabled(bool(self.material_stores))

    def use_material(self,text,status,store,key):
        if key in self.material_keys:
            self.status.setText('该文件或文件夹已在材料库中')
            return
        self.material_keys.add(key)
        self.material_parts.append(text)
        self.material_stores.append(store)
        self.attachment='\n\n'.join(self.material_parts)
        self.material_store=e.MaterialStore.combine(self.material_stores)
        self.remove_material.setEnabled(True)
        self.status.setText(status+f'；本次待提交 {len(self.material_parts)} 份材料，材料库共 {len(self.material_stores)} 个来源')
        if self.role.currentIndex()>1:self.role.setCurrentIndex(0)

    def attach(self):
        name,_=QFileDialog.getOpenFileName(self,'添加个人材料','','材料 (*.txt *.md *.py *.pdf *.json)')
        if not name:return
        try:
            p=Path(name)
            text=read_material(p)
            if not text.strip():raise ValueError('无可提取的文字')
            self.use_material(p.name+'\n'+text[:MATERIAL_LIMIT],
                p.name+' · 已选前 '+str(min(MATERIAL_LIMIT,len(text)))+' 字，PDF 最多取前十页',
                e.MaterialStore([(p.name,text)]),str(p.resolve()))
        except Exception as err:QMessageBox.warning(self,'读取失败',str(err))

    def attach_folder(self):
        if self.material_job:return
        name=QFileDialog.getExistingDirectory(self,'添加项目文件夹')
        if not name:return
        root=Path(name)
        self.status.setText('正在后台建立文件索引并生成概览，可以继续编辑问题…')
        for w in (self.file,self.folder,self.fresh,self.send):w.setEnabled(False)
        self.material_job=MaterialJob(root)
        self.material_job.loaded.connect(self.folder_loaded)
        self.material_job.failed.connect(self.folder_failed)
        self.material_job.finished.connect(self.folder_finished)
        self.material_job.start()

    def folder_loaded(self,result):
        text,count,store=result
        root=self.material_job.root
        self.use_material(text,root.name+f' · 概览包含 {count} 个文件，共 {len(text)} 字；全文将在定向核验时读取',
                          store,str(root.resolve()))

    def folder_failed(self,message):
        QMessageBox.warning(self,'读取失败',message)

    def folder_finished(self):
        self.material_job.deleteLater()
        self.material_job=None
        for w in (self.file,self.folder,self.send):w.setEnabled(True)
        self.fresh.setEnabled(self.job is None)

    def submit(self):
        text=self.input.toPlainText().strip()
        if not text:return
        r=self.role.currentText().lstrip('@') if self.role.currentIndex() else ''
        for name in e.ROLES:
            if text.startswith('@'+name):
                r=name
                text=text[len(name)+1:].strip()
        if not text:return
        if self.attachment and r and r!=e.P:
            self.status.setText('材料仅由个人分析读取，请选群聊或个人分析')
            return
        self.pending.append((text,r,self.mode.currentIndex()==1,self.attachment))
        self.input.clear()
        self.clear_material(clear_store=False)
        if self.job:
            self.job.requestInterruption()
            self.status.setText('已接收，当前请求返回后转入新条件')
        else:self.start()

    def start(self):
        args=self.pending.pop(0)
        self.card('你',('@'+args[1]+' ' if args[1] else '')+args[0])
        self.job=Job(self.state,args,self.material_store)
        self.job.changed.connect(self.receive)
        self.job.finished.connect(self.finish)
        for w in (self.mode,self.fresh,self.export):w.setEnabled(False)
        self.stop.setEnabled(True)
        self.job.start()

    def cancel(self):
        self.pending.clear()
        if self.job:self.job.requestInterruption()
        self.status.setText('正在停止，等待当前网络请求返回…')

    def finish(self):
        self.job.deleteLater()
        self.job=None
        if self.pending:
            self.start()
            return
        self.status.setText('本轮已结束，可继续追问')
        for w in (self.mode,self.fresh,self.export):w.setEnabled(True)
        self.stop.setEnabled(False)
        self.refresh()

    def card(self,speaker,text,rid=''):
        color=COLORS.get(speaker,'#456a96')
        link=f'　<a href="ref:{rid}">查看本次依据 ↗</a>' if rid else ''
        body=render(text,self.state)
        self.chat.append(f'<br><table width="100%" cellspacing="0" cellpadding="14" style="border:1px solid #27313c;background:#ffffff"><tr><td style="border-top:4px solid {color}"><b style="color:{color};font-size:16px">{esc(speaker)}</b>{link}</td></tr><tr><td>{body}</td></tr></table><table width="100%" height="4" bgcolor="#27313c"><tr><td></td></tr></table><br>')
        self.chat.verticalScrollBar().setValue(self.chat.verticalScrollBar().maximum())

    def receive(self,kind,x):
        if kind=='event':
            self.status.setText(readable(x,self.state)[:100])
            self.log.append('<p style="color:#456a96">'+esc(readable(x,self.state))+'</p>')
        elif kind=='turn':
            self.card(x['role'],x['answer'],x['id'])
            self.inspect(x)
        else:self.card('共同建议' if kind=='report' else '调用失败',x)
        self.refresh()

    def refresh(self):
        calls=list(self.state['calls'])
        ai=[a for a in calls if a['tool']=='chat/completions']
        inp,out=[sum(a.get('usage',{}).get(k,0) for a in ai) for k in ('prompt_tokens','completion_tokens')]
        self.stats.setText(f'模型请求 {len(ai)}　 ·　 搜索与抓取 {len(calls)-len(ai)}　 ·　 已返回 Token　输入 {inp:,}　输出 {out:,}　合计 {inp+out:,}')

    def jump(self,url):
        if url.toString()=='sample':
            self.input.setPlainText('我在课程项目里用过 Python 和 Redis，正在比较上海的后端工程与数据工程方向。未来 24 周，每周投入 8 小时。请结合岗位样本和行业变化，给出方向取舍、分阶段学习路径和复盘节点。')
            return
        key=url.toString().removeprefix('ref:')
        if self.tabs.isHidden(): self.toggle_reading()
        if key in self.state['sources']:
            s=self.state['sources'][key]
            self.trace.setHtml('<h2>'+esc(reference_name(key,self.state))+'</h2><p>'+esc(s['kind'])+'</p>'+
                 ('<p>本地课程快照 · 版本 '+esc(s.get('revision','')[:12])+'<br>'+esc(s.get('note',''))+'</p>' if s.get('origin')=='downloaded_reference' else '')+
                 ('<p><a href="'+esc(s['url'])+'">打开原始网页 ↗</a></p>' if s.get('url') else '')+
                 '<p>'+esc(s.get('date') or s.get('time',''))+'</p><hr><p>'+esc(s['text'])+'</p>')
            self.tabs.setCurrentIndex(0)
            return
        if url.scheme() in ('http','https'):
            QDesktopServices.openUrl(url)
            return
        for a in self.state['records']:
            if a['id']==key:
                self.inspect(a)
                self.tabs.setCurrentIndex(0)

    def inspect(self,a):
        parts=[f"<h2>{a['role']} · 本次判断依据</h2>",'<b>为什么请这位顾问参与</b><br>'+esc(readable(a['reason'],self.state)),
               '<b>需要解决的问题</b><br>'+esc(a['task'])]
        if 'superseded_by' in a:parts.append('已由 '+esc(readable(a['superseded_by'],self.state))+' 更新')
        if a.get('query'):parts.append('检索词 · '+esc(a['query']))
        retrieval=a.get('retrieval')
        if retrieval:
            parts.append(f"检索记录 · 联网 {retrieval['web_calls']} 次，本地 {retrieval['local_hits']} 项，缓存 {retrieval['cache_hits']} 次")
        for row in a.get('historical_hints',[]):
            parts.append('历史岗位样本 · '+esc(f"{row['title']} / {row['company']} / {row['city']}，采集期 {row['start']} 至 {row['end']}，台账行 {row['row']}"))
        plan=a.get('plan_validation')
        if plan and plan['errors']:parts.append('路径校验 · '+esc('；'.join(plan['errors'])))
        dispatch=a.get('dispatch',{})
        if dispatch.get('selection'):parts.append('派单方式 · '+esc(dispatch['selection']))
        if dispatch.get('reason'):parts.append('同级候选取舍 · '+esc(dispatch['reason']))
        if a.get('trigger') in {r['id'] for r in self.state['records']}:
            parts.append('触发回合 · <a href="ref:'+esc(a['trigger'])+'">'+esc(reference_name(a['trigger'],self.state))+'</a>')
        for x in a['accepted']+a['blocked']:
            item=self.state.get('claims',{}).get(x.get('claim_id'),{})
            label={'accepted':'当前采纳','rejected':'已拒绝','unknown':'待核实','stale':'依赖已失效',
                   'superseded':'已替换','disputed':'存在冲突'}.get(item.get('status'))
            related=[self.state.get('claims',{}).get(k,{}).get('round') for k in item.get('depends_on',[])+item.get('conflicts',[])]
            changed=item.get('changed_by')
            if changed: related.append(changed)
            links=' '.join('<a href="ref:'+esc(key)+'">'+esc(reference_name(key,self.state))+'</a>'
                           for key in dict.fromkeys(related) if key)
            source_link=(' <a href="ref:'+esc(x['id'])+'">查看原文</a>') if x['id'] in self.state['sources'] else ''
            parts.append('<b>'+esc(label or x['reason'])+'</b> · '+esc(x['reason'])+'<br>'+esc(x['fact'])+
                         source_link+'<blockquote>「'+esc(x['quote'])+'」</blockquote>'+links)
        for k in a.get('sources',[]):
            s=self.state['sources'][k]
            title=esc(s['title'])
            if s.get('url'):title='<a href="'+esc(s['url'])+'">'+title+'</a>'
            if k.startswith(('U','M')):title=esc(reference_name(k,self.state))
            parts.append(('本地课程快照' if s.get('origin')=='downloaded_reference' else s['kind'])+'　'+title+'<br>'+esc(s.get('date') or '记录于 '+s['time'])+'<br>'+esc(s['text'][:160])+
                         '<br><a href="ref:'+k+'">展开完整引用片段 ↗</a>')
        self.trace.setHtml('<p>'+'</p><p>'.join(parts)+'</p>')

    def save(self):
        path,_=QFileDialog.getSaveFileName(self,'记录包含选入材料及网页片段','JNIT.json','JSON (*.json)')
        if path:
            try:Path(path).write_text(json.dumps(self.state,ensure_ascii=False,indent=2),encoding='utf8')
            except OSError as err:QMessageBox.warning(self,'保存失败',str(err))

    def closeEvent(self,event):
        if self.material_job:
            self.status.setText('后台材料读取尚未结束，完成后即可关闭')
            event.ignore()
            return
        if self.job:
            self.cancel()
            self.status.setText('已请求停止，待请求返回后可关闭')
            event.ignore()
        else:event.accept()

if __name__=='__main__':
    app=QApplication(sys.argv)
    window=Desk()
    window.show()
    sys.exit(app.exec())
