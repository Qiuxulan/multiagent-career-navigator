"""System instructions shared by individual and group consultations."""
from functools import lru_cache
from pathlib import Path

ROLES = {"个人分析": "personal", "职业匹配": "career", "行业分析": "industry", "学习规划": "learning"}
TITLES = {"个人分析": "个人能力画像", "职业匹配": "岗位与能力差距", "行业分析": "行业应用与风险", "学习规划": "学习与实践计划"}
_PATH = Path(__file__).with_name("prompts")


@lru_cache(maxsize=4)
def instructions(role):
    return "\n".join((_PATH / f"{name}.md").read_text(encoding="utf8").strip()
                     for name in ("shared", ROLES[role])) + "\n"
