# JNIT 2.0

面向 IT 职业方向、行业方向与中长期学习路径规划的桌面工作台。先读[框架方案](JNIT-2.0-框架方案.md)，工程契约和方法索引见[详细设计](JNIT-2.0-系统设计方案.md)。

## 本地运行

1. 安装 Python 3.11+，执行 `python -m pip install -r requirements.txt`。
2. 在项目根目录的本机 `.env` 设置 `JNIT_LLM_API_KEY`，可选 `JNIT_LLM_MODEL`。环境变量优先。迁移环境也可读取相邻 `jnit2/.env`。
3. 双击 `start.cmd` 或执行 `python -B desktop.py`。
4. 可以选入文件夹，或在对话里单独写 `个人主页：https://example.com/profile`、`项目主页：https://example.com/project`。网页由服务提供方抓取，授权材料的命中片段用于模型分析。普通 URL 不会自动抓取。
5. `python -B -m unittest -v` 运行冻结和界面测试，测试无需 API 密钥。

## 数据与对照

- `python -B download_resources.py` 获取已启用的本地课程快照并建立目录索引，所需资料放在本机 `data/learning`。各来源的使用和分发限制分别审核。
- 历史 JD 可选导入。拿到原文件后，先核对实际字段，再执行 `python -m jnit.job_history path/to/jobs_ledger.jsonl.gz --start 2026-11-10 --end 2026-12-09 --title-field title --company-field company --city-field city`。导入只保存标题、公司、地域、原行号和历史区间。在桌面「判断依据」可查看历史候选。
- 设置 `JNIT_RETRIEVAL_MODE=single` 使用单查询对照。默认 adaptive，保留本地优先和岗位有限扩搜。设置 `JNIT_SCHEDULER_MODE=rules` 关闭动态模式的同级模型排序。固定轮询可在桌面切换。
- 可在群聊尝试比较后端和数据工程，输入「未来 24 周，每周投入 8 小时」，再发送「规划周期改为 16 周」观察失效范围。


执行 `python -B -X utf8 replay_strategies.py` 可运行三场景 × 三种派单策略的冻结回放，输出逐例 JSON。
