"""Native file and folder selection for the local web interface."""
import json
import subprocess
import sys

PICKER = '''import json,sys
import tkinter as tk
from tkinter import filedialog
root=tk.Tk();root.withdraw();root.attributes('-topmost',True)
try:
    if sys.argv[1]=='files':
        paths=list(filedialog.askopenfilenames(parent=root,title='选择个人资料',filetypes=[('常见资料','*.pdf *.docx *.md *.txt *.ipynb *.py *.html *.htm'),('所有文件','*.*')]))
    else:
        selected=filedialog.askdirectory(parent=root,title='选择资料文件夹',mustexist=True)
        paths=[selected] if selected else []
    print(json.dumps({'paths':paths},ensure_ascii=True))
finally:
    root.destroy()
'''


def choose_paths(mode='folder'):
    if mode not in ('folder','files'):raise ValueError('选择方式不正确')
    try:
        result=subprocess.run([sys.executable,'-X','utf8','-c',PICKER,mode],capture_output=True,
            text=True,encoding='utf8',timeout=180,creationflags=subprocess.CREATE_NO_WINDOW if sys.platform=='win32' else 0)
        if result.returncode:raise RuntimeError('无法打开系统窗口，也可以直接粘贴路径。')
        return json.loads(result.stdout)['paths']
    except subprocess.TimeoutExpired:
        raise RuntimeError('选择窗口等待超时，请重试。') from None
    except (ValueError,KeyError,OSError):
        raise RuntimeError('无法读取选择结果，也可以直接粘贴路径。') from None


def choose_directory():
    paths=choose_paths('folder')
    return paths[0] if paths else ''
