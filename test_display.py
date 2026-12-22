import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QUrl
import engine as e
from desktop import (Desk,MaterialJob,render,read_folder_material,
                     MATERIAL_LIMIT,MATERIAL_PREVIEW_PER_FILE)

app=QApplication.instance() or QApplication(['test','-platform','offscreen'])

class DisplayTests(unittest.TestCase):
    def test_readable_links_and_markdown(self):
        w=Desk()
        w.state['sources']['R1E1']=dict(kind='正文',title='课程原文',text='课程章节',time='test')
        w.card('学习规划','## 建议\n\n- 第一项\n- 第二项\n\n依据 [R1E1]')
        text=w.chat.toPlainText()
        self.assertIn('课程原文',text)
        self.assertNotIn('R1E1',text)
        self.assertIn('<ul',render('- 第一项\n- 第二项',w.state))
        w.toggle_reading()
        self.assertTrue(w.tabs.isHidden())
        self.assertTrue(w.hint.isHidden())
        w.jump(QUrl('ref:R1E1'))
        self.assertFalse(w.tabs.isHidden())
        self.assertIn('课程章节',w.trace.toPlainText())
        w.state['sources']['M2_1_1']=dict(kind='个人材料定向检索',title='docs/debug.md · 命中第2行',
                                          path='docs/debug.md',text='复测记录',time='test')
        w.card('个人分析','新增依据 [M2_1_1]')
        self.assertIn('docs/debug.md',w.chat.toPlainText())
        w.close()

    def test_folder_material(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)/'demo'
            (root/'src').mkdir(parents=True)
            (root/'README.md').write_text('项目说明',encoding='utf-8')
            (root/'src'/'main.py').write_text('def cache_key():\n    return "user"',encoding='utf-8')
            (root/'bad.txt').write_bytes(b'\xff\xfe')
            (root/'node_modules').mkdir()
            (root/'node_modules'/'ignored.js').write_text('ignored',encoding='utf-8')
            (root/'.private').mkdir()
            (root/'.private'/'ignored.md').write_text('ignored',encoding='utf-8')
            text,count,_=read_folder_material(root)
        self.assertEqual(count,2)
        self.assertIn('项目说明',text)
        self.assertIn(str(Path('src')/'main.py'),text)
        self.assertIn('cache_key',text)
        self.assertNotIn('ignored',text)
        self.assertLessEqual(len(text),MATERIAL_LIMIT)

    def test_folder_budget_is_shared(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)/'large-project'
            root.mkdir()
            for name in 'abcd':
                (root/f'{name}.md').write_text(name.upper()*20000,encoding='utf-8')
            text,count,_=read_folder_material(root)
        self.assertEqual(count,4)
        self.assertLessEqual(len(text),MATERIAL_LIMIT)
        for name in 'abcd':
            self.assertIn(f'{name}.md',text)
            self.assertIn(name.upper()*100,text)

    def test_file_and_folder_can_be_combined(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)/'project'
            root.mkdir()
            (root/'cache.md').write_text('本人实现缓存穿透复测',encoding='utf-8')
            _,_,folder_store=read_folder_material(root)
            file_store=e.MaterialStore([('resume.md','本人完成接口压测')])
            combined=e.MaterialStore.combine([folder_store,file_store])
            folder_hits=combined.search('缓存穿透')
            file_hits=combined.search('接口压测')

            w=Desk()
            w.use_material('文件夹概览','添加文件夹',folder_store,'folder-key')
            w.use_material('文件概览','添加文件',file_store,'file-key')
            self.assertIn('文件夹概览',w.attachment)
            self.assertIn('文件概览',w.attachment)
            self.assertEqual(len(w.material_stores),2)
            w.clear_material(clear_store=False)
            self.assertEqual(w.attachment,'')
            self.assertEqual(len(w.material_stores),2)
            w.clear_material()
            self.assertIsNone(w.material_store)
            w.close()
        self.assertEqual(folder_hits[0]['path'],'project/cache.md')
        self.assertEqual(file_hits[0]['path'],'resume.md')

    def test_folder_full_text_is_loaded_only_for_search(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)/'lazy-project'
            root.mkdir()
            marker='本人修改了缓存击穿复测脚本'
            (root/'big.md').write_text('A'*MATERIAL_PREVIEW_PER_FILE+'\n'+marker,encoding='utf-8')
            job=MaterialJob(root)
            loaded=[]
            errors=[]
            job.loaded.connect(loaded.append)
            job.failed.connect(errors.append)
            job.run()
            self.assertFalse(errors)
            text,count,store=loaded[0]
            self.assertNotIn(marker,text)
            matches=store.search('核验缓存击穿')
        self.assertEqual(count,1)
        self.assertEqual(matches[0]['path'],'lazy-project/big.md')
        self.assertIn(marker,matches[0]['text'])

if __name__=='__main__':
    unittest.main()
