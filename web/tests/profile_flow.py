"""Run with python web/tests/profile_flow.py (Playwright and Edge required)."""
import logging
import os
from pathlib import Path
import sys
import tempfile
import threading
from unittest.mock import patch

from playwright.sync_api import sync_playwright, expect
from werkzeug.serving import make_server

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import server
from tests.test_profile_bridge import offline_app, research


def check(directory):
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    models = []
    session = server.PersonalSession
    app = offline_app(directory / "rooms", models)
    with (patch.object(server, "PersonalSession",
                       side_effect=lambda **kw: session(cache_dir=directory / "personal", **kw)),
          patch("jnit.site_search.run_research", research),
          patch("jnit.discourse.spontaneous", lambda *_: False),
          sync_playwright() as pw):
        srv=make_server('127.0.0.1',0,app,threaded=True)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        b=pw.chromium.launch(channel="msedge",headless=True,env={k:v for k,v in os.environ.items() if k.upper()!="SSLKEYLOGFILE"})
        page=b.new_page(viewport={'width':1366,'height':900})
        page.set_default_timeout(12000)
        errors=[]
        page.on("pageerror",lambda e:errors.append(str(e)))
        page.on("response",lambda r: print("HTTP",r.status,r.url) if r.status>=400 else None)
        def button(name):
            page.get_by_role("button",name=name,exact=True).first.click()
        try:
            page.goto('http://127.0.0.1:'+str(srv.server_port))
            page.locator('[data-role="个人分析"]').click()
            page.locator('#question').fill('本人负责接口测试，私人讨论')
            page.locator('#send').click()
            button('编辑与确认')
            button('修改简历')
            page.locator('#profile-dialog textarea').fill("负责回归测试")
            button("保存为新草稿")
            button("编辑与确认")
            expect(page.locator("#profile-dialog")).to_contain_text("负责回归测试")
            page.locator('.profile-check input').first.check()
            button('确认所选能力')
            page.locator('#profile-dialog textarea').fill("比较后端与算法，四周每周六小时，不联网")
            button("开始共同讨论")
            button("现在合议")
            button("单独复核")
            button("返回原讨论")
            button("单独复核")
            page.set_viewport_size({'width':390,'height':844})
            button("编辑与确认")
            button("修改能力")
            page.locator('#profile-dialog textarea').fill("只负责响应码检查")
            button("保存为新草稿")
            button("编辑与确认")
            page.locator('.profile-check input').first.check()
            button('确认所选能力')
            page.locator("#profile-dialog").get_by_role("button",name="预览同步",exact=True).click()
            expect(page.locator("#profile-dialog")).to_contain_text("只负责响应码检查")
            expect(page.locator("#profile-dialog")).to_contain_text("需要重新规划")
            assert page.locator("#profile-dialog").evaluate("(d)=>d.scrollWidth<=d.clientWidth")
            button("确认同步")
            button("现在合议")
            expect(page.locator('#profile-bar')).to_contain_text('画像 V2',timeout=18000)
            button("查看依据")
            expect(page.locator("#profile-dialog")).to_contain_text("重新规划")
            expect(page.locator("#profile-dialog")).to_contain_text("只负责响应码检查")
            print("PASS desktop + mobile",len(models),"page errors",errors)
            assert not errors,errors
        except Exception:
            print("ERROR",errors,page.locator('#profile-bar').inner_text(),page.locator('#profile-error').text_content(),page.locator('#error-text').text_content())
            print(page.locator('body').inner_text()[-640:])
            raise
        finally:
            b.close()
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        check(Path(tmp))
