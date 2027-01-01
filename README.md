# JNIT 多智能体职业规划工作台

四位顾问共同分析个人经历、真实岗位、行业应用和中长期学习路线。支持独立任务、群聊、资料与署名管理、引用查看、历史续议和删除。服务只监听本机。

## 启动

建议使用 Python 3.13。在仓库目录执行。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
```

已有 .env 时保留原文件。填写 JNIT_LLM_API_KEY，按接口实际支持情况设置模型和地址。

```powershell
.\.venv\Scripts\python.exe server.py --port 8021
```

打开 [本机工作台](http://127.0.0.1:8021/)，选择材料、填写署名后点击开始分析。读取和模型调用从此时开始。配置存在不能证明网络、权限或余额正常。

.env、个人资料、索引、会话及导出结果均已加入 Git 忽略规则。不要提交密钥和真实学生材料，不要将本机服务直接暴露到公网。

## 目录

| 目录或入口 | 职责 |
| --- | --- |
| server.py | 网页 API、会话存档、后台任务 |
| cli.py | 命令行独立任务和群聊 |
| jnit/ | 模型、角色、调度、证据和报告 |
| jnit/personal/ | 本地资料解析、检索和画像 |
| web/ | 网页界面及前端测试 |
| tests/ | 后端回归测试 |
| scripts/ | 对照实验及可复用工具 |
| examples/ | retail、booking、search 虚构教学材料 |
| benchmarks/peer_v1/ | 独立证据质疑评测，不参与网页运行 |
| docs/guides/ | 使用与角色指南 |
| docs/archive/ | 旧交接与设计记录 |
| runs/ | 本地会话、索引和实验输出，不提交 Git |

网页群聊采用 Collaboration，由 scheduler.run 执行。命令行已统一到相同路径，可用 --strategy dynamic 或 --strategy fixed，参数见 python cli.py --help。旧策略兼容边界见 [维护说明](docs/维护说明.md)。

## 一键对照实验

以下命令跑三个案例的两种策略，共六场真实模型及联网任务，会产生费用。

```powershell
python scripts/compare_strategies.py --run
```

省略 --run 只生成实验清单，不加载密钥、不访问网络。正式报告建议增加重复次数。

```powershell
python scripts/compare_strategies.py --run --repeats 3 --max-turns 20 --token-limit 180000
```

输出位于 runs/comparison-时间/，包括输入清单、材料摘要、模型设置、原始记录以及 summary.md 和 summary.csv。场景、控制条件、指标和局限见 [对照实验说明](docs/对照实验.md)。

## 验证

以下测试不调用真实 API。

```powershell
python -B -m unittest discover -s tests -v
node --test web/tests/*.mjs
```

Node.js 仅用于前端测试，建议使用22或更新版本，正常启动不需要 Node.js。定向测试使用 python -m unittest tests.test_p0。

参见 [个人材料准备指南](docs/guides/个人材料准备指南.md)、[四顾问规范](docs/guides/四顾问角色与交付规范.md)、[P0验收说明](docs/P0验收说明.md)、[工具说明](scripts/README.md)。[历史验收记录](docs/验收记录.md)不代表本轮已完成新的联机实验。
