"""Regression cases for learning-source boundaries, evidence and time accounting."""
import json
import time
from unittest import TestCase
from unittest.mock import Mock, patch

from jnit.learning import learning
from jnit.learning_catalog import INDEX, SEARCH, catalog, courses
from jnit.model import Model

DOCS = [
    dict(location="db/sql/", title="SQL lab", text=""),
    dict(location="db/sql/#intro", title="课程简介",
         text="<ul><li>先修要求：无</li><li>预计学时：80 小时</li></ul><p>如何编写 SQL 查询？</p>"),
]


def repo(name, stars, **extra):
    return dict(full_name=name, html_url="https://github.com/"+name,
                stargazers_count=stars, description="SQL exercises for beginners", **extra)


def public_data(url, query, window):
    if url == INDEX:
        items = DOCS
    elif url == SEARCH:
        items = [repo("a/operations", 50000), repo("b/sql-exercises", 2200),
                 repo("c/sql", 5000, archived=True), repo("a/sql", 400), repo("d/sql", 2)]
    else:
        items = [dict(name="data.sql", type="file")]
    return items, "2027-01-01", time.monotonic()


class CatalogTests(TestCase):
    def setUp(self):
        self.model = Model.__new__(Model)
        self.model.name = "deepseek-flash"
        self.model.key, self.model.url = "fixture", "https://example.org"
        self.model.calls, self.model.site_settings = [], {}

    @patch("jnit.learning_catalog.download", side_effect=public_data)
    def test_course_only_search_and_ranking(self, net):
        reply = learning(self.model, "帮我找 SQL 课程与参考项目，私人文件 abc123", {}, None)
        course, project = reply.artifact["resources"]
        self.assertIn("80 小时", course["chapter"])
        self.assertIsNone(course["hours"])
        self.assertIn("如何编写 SQL", course["quote"])
        self.assertEqual(project["title"], "b/sql-exercises")
        self.assertIn("2,200", project["chapter"])
        self.assertIn("data.sql", project["use"])
        self.assertNotIn("abc123", str(net.call_args_list))
        self.assertEqual(net.call_count, 3)

    @patch("jnit.learning_catalog.download", side_effect=public_data)
    def test_domain_override_and_no_network(self, net):
        self.model.site_settings = {"学习规划":["csdiy.wiki"]}
        reply = learning(self.model, "帮我找 SQL 课程", {}, None)
        self.assertEqual(len(reply.artifact["resources"]), 1)
        self.assertEqual(net.call_args.args[0], INDEX)
        net.reset_mock()
        learning(self.model, "帮我找 SQL 课程，不联网", {}, None)
        net.assert_not_called()
        self.model.site_settings = {"学习规划":["github.com"]}
        reply = learning(self.model, "推荐 SQL 练习项目", {}, None)
        self.assertEqual(len(reply.artifact["resources"]), 1)
        self.assertNotIn("csdiy.wiki", str(net.call_args_list))

    def test_course_lists_are_not_evidence(self):
        for doc in (dict(DOCS[1], text="<ul>先修要求：SQL</ul><p>讲授前端开发</p>"),
                    dict(DOCS[1], location="//other.org/x/#intro")):
            self.assertEqual(list(courses([dict(DOCS[0], title="Web"), doc], "SQL")), [])

    @patch("jnit.learning_catalog.download")
    def test_repository_failure_keeps_course_and_week(self, net):
        def request(url, query, window):
            if url != INDEX:
                raise ValueError("HTTP 403")
            return public_data(url,query,window)
        net.side_effect = request
        task = dict(name="分组统计", id="A3", output="对照表", gate="核对计数", fail="手算")
        route = dict(tasks=[task], cost=dict(schedule=[dict(week=3, parts=[dict(id="A3")])]))
        plan = dict(skills=[dict(state="补练", name="SQL")], routes=[route], pick=0, shared=[])
        rows, sources, trace = catalog(self.model, plan, [], "demo", "", [])
        self.assertEqual(trace["queries"][1]["http_status"], 403)
        self.assertEqual(sources[0]["text"], rows[0]["quote"])
        self.assertIn("第3周 A3", rows[0]["use"])
        self.assertIn("对照表", rows[0]["use"])

    @patch("jnit.model.requests.post")
    def test_solo_plan_length_retry_reserves_output(self, post):
        def response(reason, body):
            res = Mock(ok=True,status_code=200)
            res.json.return_value = {"choices":[dict(finish_reason=reason,message=dict(content=body))]}
            return res
        post.side_effect = [response("length", ""), response("stop", json.dumps({"routes":[{}]}))]
        self.model.ask_bounded("path.design", "plan", {"本次预算":{}}, {})
        self.assertEqual([c["reasoning_effort"] for c in self.model.calls], ["high","disabled"])
