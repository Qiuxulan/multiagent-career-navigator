# 开发工具

在仓库根目录执行。调用真实模型及搜索的工具会产生费用，输入与导出文件可能包含个人资料。

| 脚本 | 用途 |
| --- | --- |
| check_profile_live.py | 个人画像确认、群聊导入及复核回传的联机验收，保留队友过程实验 |
| compare_strategies.py | examples 三案例 dynamic 与 fixed 对照，导出 CSV 和 Markdown |
| benchmark_group.py | 以明确提供的会话文件重新执行当前群聊 |
| benchmark_site_search.py | 独立岗位、行业检索及网站限定实验 |
| benchmark_decision_cost.py | 以明确提供的会话比较决策上下文成本 |
| benchmark_steps.py | 从会话导出步骤、用量及派单，不调用模型 |

脚本通过入口参数接受材料和输出位置。一次性端口调试、旧会话回放，以及依赖已丢失注册资料的旧实验入口已删除。原有文档里的相关命令仅作为历史背景。
