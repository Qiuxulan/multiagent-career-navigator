"""Privacy filters for project/course materials, before snippets reach a model."""

import re

IDENTITY_FILE = re.compile(
    r"outreach[_ -]?email|student[_ -]?profile|套磁|推荐信|自荐信|申请信|身份核对|名单|通讯录|"
    r"个人陈述|奖学金|身份证|学生信息表|个人信息表|简历原文|identity_batch|/signers/",
    re.I,
)
PROFILE_LINE = re.compile(
    r"(?:[我本]\s*叫|姓\s*名\s*[:：]|(?:个人|专业|年级)排名\s*[:：为0-9]|"
    r"\bgpa\s*[：:=为0-9]|(?:我是|我系).{0,22}(?:学院|大学|本科生|大三学生)|"
    r"(?:项目成员|队员|指导老师|组员|队长|组长|队伍成员|成员姓名|负责人员|学生姓名)\s*[:：]|"
    r"1[3-9]\d{9}\b|(?<!\d)10[12]\d{8}(?!\d)|[\w.+-]+@[\w.-]+\.\w{2,}|"
    r"(?:sk-|ghp_|AKIA)[a-zA-Z0-9_-]{14,}|BEGIN [A-Z ]*PRIVATE KEY)",
    re.I,
)


def metric_spacing(text):
    # A Chinese decimal following a metric can resemble an email. Do not exempt real addresses.
    return re.sub(r"(?<![A-Za-z0-9_])((?:NDCG|HitRate|Recall|Precision|MRR)@\d+)(?=\s*[为由是达]\d+\.\d+)",r"\1 ",text,flags=re.I)


def public_candidate(row):
    path = str(row.get("display_path") or row.get("path", "")).replace("\\", "/")
    return not IDENTITY_FILE.search(path) and (
        row.get("category") == "profile"
        or not PROFILE_LINE.search(metric_spacing(str(row.get("text", ""))))
    )
