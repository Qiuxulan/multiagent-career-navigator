# 历史归档

本文件保留旧版设计和交接背景，当前入口、命令和目录请以仓库 README 为准。

# JNIT 前端重构交接说明

给接手重构的 Gemini。请基于当前本地工作区重构前端，保留现有业务能力、接口语义、隐私边界和启动方式。完成后按文末清单验证，并说明改了什么、验证了什么、还有什么没验证。

## 1. 工作范围与交接文件

- 默认改动范围为 `web/` 及必要的前端测试。保留现有未提交改动。若确实依赖后端变更，单列原因和最小接口变更建议，先完成可以独立完成的部分。
- 角色提示词、任务调度、模型调用、检索、证据核验、学习成本计算和综合报告组装由 Python 后端负责。前端不直接调用 DeepSeek，不自行补写结论、生成评分或增设汇总 Agent。
- **请先确认拿到的是本地最新文件。** 本次交接时 `web/deliveries.js`、`web/deliveries.css`、`jnit/deliverables.py` 和 `jnit/schemas/` 等仍未被 Git 跟踪。仅下载远端仓库可能缺失功能。不要用远端版本覆盖本地文件。
- 如果通过外部工具交接源码，只提供核对过的代码、规范和合成测试数据。排除 `.env`、密钥、`runs/`、`personal_materials/`、`exports/`、真实会话、个人索引和数据库。不要上传整个工作目录。

| 需要核对的内容 | 本地文件 |
|---|---|
| 入口、事件、请求、轮询、历史、资料和私聊 | [web/index.html](../../web/index.html)、[web/app.js](../../web/app.js) |
| 单轮产物、综合报告、开发者数据、HTML 下载 | [web/deliveries.js](../../web/deliveries.js)、[web/deliveries.css](../../web/deliveries.css)、[web/style.css](../../web/style.css) |
| 路由、请求校验、并发、停止、会话继承 | [server.py](server.py) |
| 资料位置与检索范围 | [jnit/personal/materials.py](../../jnit/personal/materials.py)、[jnit/site_search.py](../../jnit/site_search.py) |
| 私聊和共享条件 | [jnit/clarifications.py](../../jnit/clarifications.py) |
| 调度、失败恢复、统计口径 | [jnit/scheduler.py](../../jnit/scheduler.py)、[jnit/coordinator.py](../../jnit/coordinator.py) |
| 消息校验与报告组装 | [jnit/deliverables.py](../../jnit/deliverables.py)、[公共消息规范](../../jnit/schemas/message.schema.json)、[四顾问角色与交付规范](../guides/四顾问角色与交付规范.md) |

当前 `app.js` 和 `deliveries.js` 共享全局变量与函数，前者先加载，后者提供 `delivery.attach` 和 `delivery.refresh`。拆分模块时要同步迁移依赖、事件注册和初始化顺序。下载逻辑还会读取 `deliveries.css` 的规则，改文件名或打包方式后要验证导出的文件可以独立打开。

## 2. 启动和接口

现有入口为 Flask 的 `/`，静态文件从 `/assets/` 提供。保留相对路径 `/api/...`。服务仅接受 `localhost` 或 `127.0.0.1`。浏览器 POST 的 Origin 必须与服务实际收到的协议、主机和端口一致。若使用独立开发服务器，验证代理后的 Host 和 Origin，保留后端来源检查。不要把某个演示端口写死在代码里。

请求体使用 JSON。后端请求体上限为 **80,000 字节**。接口出错通常返回 `{"error":"原因"}`，还需处理连接失败及非 JSON 响应。

| 方法与路径 | 关键行为 |
|---|---|
| `GET /api/status` | 返回 `configured`、`roles`、`site_groups`。配置存在不代表模型服务当前可用 |
| `POST /api/materials/pick` | 发送 `{"mode":"folder"}` 或 `{"mode":"files"}`。使用返回的 `paths[]`，兼容单个 `path`。取消时 `cancelled=true`，保留原清单 |
| `GET /api/runs` | 返回按新到旧排列的数组，每项有 `id/goal/status/created` |
| `POST /api/runs` | 明确开始分析后提交。成功为 HTTP 202 和 `{"id":"..."}`，随后查询该任务 |
| `GET /api/runs/{id}` | 返回当前讨论的完整快照，包括已完成轮次、公开提问和共享条件 |
| `POST /api/runs/{id}/stop` | 请求后端停止，保留已完成轮次。返回任务记录，必要时再 GET 核对最终状态和私聊问题 |
| `GET /api/runs/{id}/inbox` | 读取当前讨论的私聊数据，禁止缓存 |
| `POST /api/runs/{id}/inbox` | 仅回答或跳过指定问题。返回更新后的私聊数据。不要另外发起一场讨论 |

### 创建讨论的请求样例

以下为合成示例。向真实服务提交可能产生费用。

```json
{
  "start_analysis": true,
  "goal": "我想找实习，能帮我比较后端开发和数据分析吗？",
  "role": null,
  "parent_id": null,
  "max_turns": 20,
  "resources": [],
  "names": "",
  "site_settings": {
    "职业匹配": [],
    "行业分析": [],
    "学习规划": []
  }
}
```

- `role` 为 `null` 表示群聊。单角色使用中文原值 `个人分析`、`职业匹配`、`行业分析`、`学习规划`。不要把消息中的英文 `agent` 值传入此字段。
- `goal` 为非空字符串，最多 6,000 字符。`names` 是可选的姓名或署名字符串，最多 500 字符。`max_turns` 使用整数，群聊 11–40，单角色 1–40，默认 20。单角色实际只执行一轮。
- 新讨论使用 `parent_id: null`，追问传原讨论 ID。追问会返回一个**新 ID**。后端继承最多 60 条历史消息。不要把整段历史拼进 `goal`，也不要把 `context` 与 `turns` 重复追加。
- 检索设置只接受示例中的三个角色。每个角色最多 24 个域名，单个最长 180 字符，不传协议、路径或查询表达式。非空名单限定该域及其子域，空数组恢复默认，追问省略整个 `site_settings` 会继承旧设置。不能擅自扩大检索范围。

## 3. 四处最容易引入回归的行为

### 3.1 资料清单就是本次读取范围

添加文件、文件夹、网址或从问题中识别地址时只登记位置。保留去重、移除、取消和重新添加。文件选择由本机后端完成，浏览器不要读取或上传正文。用户确认开始后才允许发送 `start_analysis: true`。

每次提交显式发送用户确认的 `resources`，最多 100 项。每项示例为 `{"location":"D:\\示例资料\\项目","label":"项目","category":"project"}`。必需字段为 `location`，最长 2,000 字符。可选分类值为 `project/course/profile/paper/mixed`。兼容旧记录的 `materials`，新请求不需要再并传旧路径。

**清空资料后必须发送 `resources: []`。** 省略该字段可能继承原资料并从问题里再次提取地址。用户移除的地址即使仍在问题中，也不能自动加回。移除资料只改变后续读取范围，不会删除历史中已有的内容。

### 3.2 群聊是异步任务，停止和恢复由服务端决定

- 同一服务一次只接受一个运行中的讨论。提交期间防止双击。创建请求超时后先查历史核对，避免自动重复发起付费任务。
- 当前客户端约每秒查询一次运行快照。每个任务只保留一个有效轮询，按任务 ID 和请求版本丢弃过期响应。切换会话、停止、离开页面时清理定时器。中止浏览器请求不会停止后端任务。
- `running` 才继续轮询。`completed`、`single_completed`、`stopped`、`turn_limit`、`insufficient_work`、`needs_revision`、`error` 都是终态。保留已有内容，区分完成、主动停止、达到上限、工作不足、待修订和失败。查询失败不等于后端已停止。
- 后续快照可能修订早先的转交对象或判断。用最新快照校正已有轮次，不能只比较数组长度。遇到 `initial_next_dispatch`、`superseded` 或 `replaced_by` 时，保留历史并以最终有效判断为准。
- 历史保存在当前服务进程，最多 30 次讨论。重启或记录淘汰后可能返回 404。400 处理参数错误，403 检查来源，409 核对正在运行的任务或文件选择窗口，413 提示请求过大，503 保留服务端错误原因。

### 3.3 私聊与公开讨论分别保存

私聊不阻塞群聊。以讨论 ID 和问题 `key` 共同标识一次提问。问题状态为 `open/private/shared/skipped`。刷新时保留尚未提交的回答，避免串到另一场讨论。每个问题只能提交一次，文本去除首尾空白后为 1–400 字符。

| 用户操作 | POST 请求体示例 |
|---|---|
| 仅回复提问顾问 | `{"key":"time","text":"每周 8 小时","shared":false}` |
| 明确同步到共同讨论 | `{"key":"time","text":"6 周，每周 8 小时","shared":true}` |
| 跳过 | `{"key":"time","skip":true}` |

- 默认仅回复提问顾问。使用服务端实际返回的 `key`，不能只支持时间问题。时间由后端本地重算，其他私聊可能异步调用模型。等待单独回复时只刷新私聊接口，不重复提交。
- 公开任务只接收 `questions` 和 `shared_updates`。**禁止把整个 inbox 响应合并到公开任务。** `private[key].text` 和 `private[key].reply` 不得进入群聊、追问请求、报告、开发者 JSON、日志、浏览器持久缓存或第三方统计。
- 共享时采用服务端返回的 `shared_updates[].text` 和可选 `update`，不要把用户原始输入再次转发。新条件供后续轮次或追问使用，不改写已结束的发言。

### 3.4 单轮消息、最终产物和开发记录不能混用

| 数据来源 | 用途与边界 |
|---|---|
| `turn.message` | 已通过规范处理的本轮交付。读取 `summary`、`title`、`findings`、`sources`、`limitations`、`changes`、`review_requests`、`data`。`done/partial/blocked` 只表示本轮状态 |
| `turn.answer`、`turn.personal`、`turn.artifact` | 本轮详细回复、个人材料原句与定位、证据和检索记录。旧记录缺失 `message` 时仍能读 `answer` |
| `run.report` | 由后端组装。以 `sections` 为准，保留 `missing` 缺席角色、`incomplete` 格式异常轮次及 `reviews` 审查意见。单角色可能只有一份产物，运行中、停止或失败时可能没有报告 |
| `dispatch/next_dispatch/coordination` | 实际派单、后续转交和调度决策。审查提议不等于已执行任务。顺序由后端决定，同一顾问可能多次出现 |
| `recoveries/attempts/metrics/calls` | 失败和恢复、每次尝试、总量及调用明细。按任务 ID 识别 `deferred/recovered/failed`。失败尝试不计为成功轮次 |

个人、职业、行业产物的 `data` 多为分组后的判断编号，按 ID 关联 `findings` 和 `sources`。学习规划另含预算、路线、诊断、任务、排期、资源和复验。注意 `minutes`、`work`、`slack` 以分钟计，`hours`、`available`、`shortfall` 以小时计。未知值保留未知。不要根据数组位置猜测含义，或用最后一条发言覆盖整份报告。

保留单轮与单顾问产物导出、综合 HTML 导出及开发者完整讨论 JSON 导出。综合报告只取公开报告字段，可离线打开。开发记录可能包含资料原文与本机路径，仅供本地排查。将用户文本、模型输出及网页片段当作不可信文本，渲染和导出都要转义，外部链接仅允许 HTTP(S)。

统计优先使用后端 `metrics`。单轮含角色执行 `actor` 和后续调度 `dispatch`，不要再叠加同批 `calls`。无用量的搜索不虚构 Token。总耗时采用后端实测值。保留依据等级、估算条件与证据引用，不自行生成匹配率或置信度。

## 4. 合并前验收

先使用合成响应和离线测试。真实分析及非时间类私聊可能产生费用，未经授权不要用真实个人资料发起测试。运行命令时工作目录为项目根目录。

```powershell
python -B -X utf8 -m unittest discover -q
node --check web/app.js
node --check web/deliveries.js
git diff --check
```

如更换前端入口，提供等价的语法检查与构建命令。本地联调可用 `python -B -X utf8 server.py --port 8000`，如端口占用则改用空闲端口，保留已有会话。Python 测试不能替代浏览器验证。

- [ ] 群聊和四种单角色均能提交。连续点击只生成一条创建请求，202 后使用返回的新 ID。
- [ ] 文件和目录选择、取消、手动输入、问题内地址识别、去重、移除均可用。移除最后一项后检查请求确实包含 `resources: []`。
- [ ] 指定域名、恢复默认、继承历史设置均正常。非法域名被拒绝，不自动扩大搜索范围。
- [ ] 启动、停止、断线恢复查询、历史重开、新讨论和追问都能工作。旧响应不会覆盖新任务，恢复后的实际转交能更新。
- [ ] 分别测试跳过、仅回复、同步和讨论结束后回答。用唯一测试字符串作私聊内容，检查公开任务、HTML 和开发者 JSON 都找不到它。
- [ ] 验证旧记录、无报告、缺失角色、部分交付、已撤回判断和失败恢复。来源链接、原文、学习计划、引用编号与后端一致。
- [ ] 分别下载单轮、单顾问、综合 HTML 和开发者 JSON。断开本地服务后，已下载的报告仍可独立读取。确认测试文本中的 HTML 标签不会执行。
- [ ] 交付改动文件清单、启动和构建步骤、验证结果、未验证项、遗留问题及确需后端配合的事项。明确区分模拟接口验证与真实联网验证。
