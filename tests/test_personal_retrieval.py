"""Offline checks for scoped retrieval and evidence diversity."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from jnit.personal import PersonalSession
from jnit.personal.limits import Limits
from jnit.personal.retrieval import first_pass, roles


class RetrievalTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.root = self.base / "docs"
        self.root.mkdir()
        cfg = patch.object(Limits, "load", return_value=Limits())
        cfg.start()
        self.addCleanup(cfg.stop)
        for path, text in {
            "课程/lab2/分析报告.md": "推荐模型测试集准确率达到0.81。候选策略对照。",
            "课程/lab2/code/train.py": "def train_model(data):\n    return fit(data) # 推荐模型训练",
            "课程/lab2/grid_a.csv": "k,score\n2,0.2\n4,0.7",
            "课程/lab2/grid_b.csv": "k,score\n4,0.4\n8,0.8",
            "课程/lab2/仅供参考/code.py": 'def train_model(): return "推荐模型框架"',
            "课程/lab2/套磁.txt": "推荐模型个人成绩不传递",
            "课程/lab1/无关.md": "其他作业的工作记录和模型",
        }.items():
            p = self.root / path
            p.parent.mkdir(exist_ok=True, parents=True)
            p.write_text(text, "utf8")

    def read(self, mode, q="推荐模型实现、测试结果与两个模型调参记录", warm=True):
        a = PersonalSession(
            self.root, cache_dir=self.base / "cache", retrieval_mode=mode
        )
        a.prepare()
        if warm:
            a.index.expand([q], overview=True)
        trace = {"opened": a.index.expand([q])}
        sources = first_pass(a.index, [q], a.limits, "", False, mode, trace)
        for s in sources:
            self.assertIn(
                s["text"], (self.root / s["path"].split("/", 1)[1]).read_text("utf8")
            )
            self.assertNotIn("套磁", s["path"])
            self.assertNotIn("仅供参考", s["path"])
        self.assertLessEqual(sum(len(s["text"]) for s in sources), 4200)
        self.assertLessEqual(len(sources), 4)
        return sources, trace

    def test_budgets_and_scope(self):
        for m in ("R1", "R2", "R3"):
            sources, _ = self.read(m, "课程/lab2/分析报告.md 的推荐模型测试结果")
            self.assertTrue(sources)
            self.assertTrue(
                all(s["path"].endswith("lab2/分析报告.md") for s in sources)
            )

    def test_companions_and_cold_start(self):
        for warm in (False, True):
            rows, t = self.read("R3", warm=warm)
            self.assertCountEqual(
                [roles(s["path"]) for s in rows], ["code", "report", "table", "table"]
            )
            self.assertEqual(t["unfilled_roles"], [])
        rows, _ = self.read("R2")
        self.assertTrue(rows)

    def test_missing_is_recorded(self):
        _rows, t = self.read("R3", "推荐模型实现和测试脚本")
        self.assertIn("test", t["unfilled_roles"])

    def test_no_cross_assignment_author(self):
        for name, body in [
            ("lab7", "图书馆项目。我负责借阅数据库设计。"),
            ("lab8", "问卷项目。我负责数据库设计。"),
        ]:
            p = self.root / "课程" / name / "个人贡献说明.md"
            p.parent.mkdir(exist_ok=True)
            p.write_text(body, "utf8")
        rows, _t = self.read("R3", "图书馆项目中的个人贡献和分工")
        self.assertTrue(any("借阅" in x["text"] for x in rows))
        self.assertFalse(any("问卷" in x["text"] for x in rows))

    def test_config(self):
        with self.assertRaises(ValueError):
            PersonalSession(
                self.root, cache_dir=self.base / "cache", retrieval_mode="invalid"
            )


class OverviewCoverageTests(unittest.TestCase):
    def test_nested_project_does_not_displace_sibling_courses(self):
        from jnit.personal.index import representative_files
        files = [dict(path=f"root/career-project/module{i}/README.md") for i in range(50)]
        files += [dict(path="root/operating-systems/report.md"),
                  dict(path="root/statistics/report.md")]
        picked = representative_files(files, 3)
        self.assertEqual(len(picked), 3)
        self.assertTrue(any("operating-systems" in f["path"] for f in picked))
        self.assertTrue(any("statistics" in f["path"] for f in picked))

    def test_overview_preserves_more_than_eight_valid_claims(self):
        from jnit.personal.grounding import prepare_claims
        from jnit.personal.evidence import EvidenceLedger
        sources = {f"S{i}": dict(id=f"S{i}", kind="local_file", path=f"course{i}/report.md",
                    text=f"课程知识与实验记录{i}", revision="v1", category="mixed") for i in range(12)}
        claims = [dict(source=k, fact=v["text"], quote=v["text"], dimension="知识",
                       basis="material", status="supported") for k,v in sources.items()]
        prepared = prepare_claims(claims, sources, {})
        self.assertEqual(len(prepared), 12)
        accepted, rejected = EvidenceLedger().accept(prepared, sources, "职业规划")
        self.assertEqual(len(accepted), 12)
        self.assertEqual(rejected, [])
