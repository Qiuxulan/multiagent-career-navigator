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

可选知乎补充检索使用官方站内搜索接口。在本地 .env 填写 JNIT_ZHIHU_ACCESS_SECRET 并设置 JNIT_ZHIHU_ENABLED=1 后重启服务。仅行业分析任务根据当前问题生成现状、机会和风险三类公开查询，每任务最多3次知乎搜索、每次最多5条候选，每场最多9次，同一查询缓存；去重并核验引文后最多保留6条。指定仅查官网或其他不含知乎的来源时不调用。结果是作者观点摘要，保留作者、日期、溯源链接，不能替代招聘要求或行业统计。接口失败只影响补充材料，相关用量可在调用记录查看。免费额度和费用按知乎账户实际状态计算。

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

网页群聊出现新的用户问题后，会先等待最多30秒，收到回复后提前继续。超时后保持问题开放并恢复调度，在合议前收到的补充仍可进入任务队列。同一个未回答问题不重复计时。自动实验入口不启用人工等待。

## 从个人分析进入共同讨论

1. 在「个人分析」中写明本人分工或提交样本。结束后可继续提问，例如「只改写简历第二条」。点「编辑与确认」也能手动改一条简历、更正或补充能力，保存为新草稿。
2. 勾选愿意分享的能力，点「确认所选能力」，检查摘要中的姓名、项目和其他敏感信息。确认版不可原地覆盖。填写共同讨论目标，点「开始共同讨论」。群内按自述使用所选能力摘要，原独立对话、简历和资料清单不会一并导入。
3. 在该讨论最新一版点「单独复核」。复核只带入已共享摘要，可在独立任务中补充材料重新分析。点「返回原讨论」不会同步更改。复核后重新勾选要保留的全部能力，未勾选项将从新版移除。
4. 确认新版后点「预览同步」，检查新增、更正、移除和可沿用的公开引文。点「确认同步」后，系统用新版重新规划并合议。若开启手动合议，请按界面提示点「现在合议」。中断、未完成或原讨论已有更新时，不会用这次同步覆盖当前版本。

仅默认工作台中由确认版发起的共同讨论支持上述复核回传。原讨论版本和曾经共享的内容仍可在历史中查看。请将本机 `runs/rooms/profiles.sqlite3` 和讨论存档一起保管。运行 `python -m unittest tests.test_profile_bridge tests.test_profile_efficiency` 可离线验证接口和增量规划。已安装 Playwright 和 Edge 时，还可执行 `python web/tests/profile_flow.py` 验收界面，两项测试均使用模拟模型和检索。

预览同步会分别列出需要重排和可尝试沿用的路线。系统核对画像字段、目标、预算、共同任务和上游依据后决定是否复用，实际结果可在同步后的「查看依据」中查看。各候选路线单独核算共同任务和缓冲。超出预算时尝试缩小交付范围并标明推迟项，无法缩小时保留原估算和缺口。

DeepSeek 默认对检索规划、部分网页摘录和学习资源筛选先关闭思考，校验失败后按配置重试。个人归属、同伴补查规划、首批证据、路线设计及合议保留原推理配置。设置 `JNIT_ADAPTIVE_REASONING=0` 可关闭此策略。详见[三案例优化对比](docs/交叉使用优化对比.md)。

详见[个人分析与共同讨论联机验收](docs/交叉使用联机验收.md)和[调用明细](docs/交叉使用调用明细.csv)。联机脚本会调用付费模型和联网检索。选用新的批次名，按顺序执行以下步骤，任一步失败就停止。单独执行 `audit` 仅复查本地存档。

```powershell
foreach ($step in 'solo','group','review','sync','follow','audit') {
    python scripts/check_profile_live.py retail $step --batch mytest01
    if ($LASTEXITCODE -ne 0) { break }
}
```

可将 `retail` 换成 `booking` 或 `search`。验收记录保存在 `runs/profile-live/<批次>/<案例>/`，含模拟个人材料和实际模型返回内容。


职业匹配只负责岗位证据与个人适配，不直接调用知乎。群聊中需要行业前景信息时，提出带问题和依据的行业协作请求，行业分析返回后按动态调度修订相关结论。单独职业入口保留行业待核问题，不自动启动群聊。

当前群聊采用 coop-v10 问题驱动调度。具体协作请求直接入队，核查完成后返回请求方修订，队列空时检查用户目标是否还有关键缺口。学习规划可提前介入，不再自动补齐四角色、双人讨论或学习计划。流程说明见 [问题驱动调度](docs/guides/问题驱动调度.md)。
