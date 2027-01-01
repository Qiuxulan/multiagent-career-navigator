from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock,patch
from jnit.zhihu import search,supplement,attach,queries,select


class ZhihuTests(TestCase):
    def model(self):
        def ask(stage,system,data,small):
            if stage=="zhihu.select":
                return dict(items=[dict(id=p["id"],stance="条件",reason="提供具体限制",
                                       quote=p["text"]) for p in data["摘要"]])
            return {}
        return SimpleNamespace(calls=[],zhihu_enabled=True,zhihu_key="test-secret",
                               zhihu_cache={},site_settings={},ask_bounded=ask)

    def response(self,code=0):
        return Mock(status_code=200,json=lambda:dict(Code=code,Data=dict(Items=[
            dict(Title="开发经验",ContentText="这是作者对系统开发的个人实践经验。",
                 Url="https://www.zhihu.com/question/1/answer/2?utm_source=official",
                 AuthorName="作者",EditTime=1700000000),
            dict(Title="外部页面",ContentText="不可采纳",Url="https://invalid.example/") ])))

    @patch("jnit.zhihu.requests.get")
    def test_api_mapping_caching_and_no_secret_in_logs(self,get):
        get.return_value=self.response()
        m=self.model()
        rows=search(m,"软件开发 体验")
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]["evidence_type"],"community_opinion")
        self.assertIn("utm_source",rows[0]["url"])
        search(m,"软件开发 体验")
        get.assert_called_once()
        self.assertNotIn(m.zhihu_key,str(m.calls))

    @patch("jnit.zhihu.requests.get")
    def test_provider_error_is_not_evidence(self,get):
        get.return_value=self.response(20001)
        m=self.model()
        self.assertEqual(search(m,"软件开发"),[])
        self.assertEqual(m.calls[0]["error"],"provider_error")

    @patch("jnit.zhihu.requests.get")
    def test_official_or_custom_scope_does_not_expand(self,get):
        m=self.model();plan=[dict(terms=["系统开发"])]
        self.assertEqual(supplement(m,"行业分析","只查官方统计",plan,"D1",
                                   dict(source_type="official_statistics")),[])
        m.site_settings={"职业匹配":["example.com"]}
        self.assertEqual(supplement(m,"职业匹配","开发体验",plan,"D1"),[])
        get.assert_not_called()

    @patch("jnit.zhihu.requests.get")
    def test_query_uses_plan_and_evidence_is_attributed(self,get):
        get.return_value=self.response()
        m=self.model()
        pages=supplement(m,"行业分析","个人材料", [dict(terms=["软件开发"])],"D1")
        artifact={}
        attach(artifact,pages)
        self.assertIn("知乎作者",artifact["findings"][0]["statement"])
        self.assertEqual(artifact["findings"][0]["evidence_refs"],[pages[0]["id"]])
        self.assertNotIn("个人材料",get.call_args.kwargs["params"]["Query"])

    def test_planner_covers_opportunity_risk_and_neutral_without_worker_suffix(self):
        rows=queries(self.model(),"行业分析","讨论技术的未来",["公开主题"])
        self.assertEqual({kind for kind,_ in rows},{"neutral","opportunity","risk"})
        self.assertTrue(all("从业者" not in q and "实际体验" not in q for _,q in rows))

    def test_invented_quote_is_not_accepted(self):
        model=self.model()
        model.ask_bounded=lambda *args:dict(items=[dict(id="S1",quote="不存在的原句",stance="机会")])
        pages=[dict(id="S1",text="原始材料",title="行业讨论",date="")]
        self.assertEqual(select(model,"未来前景",pages),[])

    def test_failed_selection_keeps_lead_but_cannot_create_finding(self):
        pages=[dict(id="S1",text="原始材料",title="行业讨论",date="")]
        chosen=select(SimpleNamespace(),"未来前景",pages)
        artifact={}
        attach(artifact,chosen)
        self.assertFalse(artifact.get("findings"))


    @patch("jnit.zhihu.requests.get")
    def test_career_cannot_call_zhihu_even_with_enabled_credentials(self, get):
        m = self.model()
        m.ask_bounded = Mock(side_effect=AssertionError("must not plan career Zhihu search"))
        self.assertEqual(supplement(m, "职业匹配", "比较行业前景", [{"terms": ["后端开发"]}], "J1"), [])
        get.assert_not_called()
        m.ask_bounded.assert_not_called()
        self.assertEqual(m.calls, [])
