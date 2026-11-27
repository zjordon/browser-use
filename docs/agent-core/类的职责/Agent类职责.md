# `Agent` 类职责分析

> 源码位置: `browser_use/agent/service.py` 第 221-1046 行

---

## 📋 **类作用**

`Agent` 是 browser-use 1.0 的公开入口，也是一次运行的生命周期管理者：它校验参数、解析模型、启动浏览器、创建 `Repl` 与 `Session`、把循环交给 `agent/loop.py`，最后收尾（关 REPL、停浏览器、judge、遥测）。

它自己**不跑循环**。真正的 Pydantic AI `Agent` 由 `_build()` 创建，保存在 `_agent` 里。同时它是 0.x API 的门面：旧名字全部保留，旧选项被映射成带迁移建议的错误。

---

## 🏗️ **类定义**

```mermaid
classDiagram
    direction TB

    class Agent {
        +str task
        +Any llm
        +Browser browser
        +Tools tools
        +bool use_vision
        +str mode
        +Any output_model_schema
        +dict sensitive_data
        +str extend_system_message
        +str reasoning
        +bool web_search
        +int max_context_chars
        +bool highlight_actions
        +bool judge
        +str judge_context
        +Path workspace
        -list _tasks
        -Path _workspace
        -Any _agent
        -ChatBrowserUse _gateway
        -bool _preflighted
        -Any _model
        -str _model_name
        -str _model_ref
        -str _provider
        -WebSearch _search
        -Repl _repl
        -list _history
        -dict _compacted
        -bool _continue
        -Runner _runner
        -bool _running
        -bool _custom_workspace
        -list _downloads
        -bool _sync
        -RunReports _reports
        -float _judge_cost
        -BinaryContent _final_page
        -tuple _judge_prefix

        +run(max_steps, timeout) AgentHistoryList
        +run_sync(max_steps, timeout) AgentHistoryList
        +add_new_task(task) None
        +close() None
        +close_sync() None
        +workspace() Path
        -_check_task() None
        -_build() None
        -_web_search() WebSearch
        -_run(max_steps, timeout) AgentHistoryList
        -_judge(result) None
        -_failed(error, started) AgentHistoryList
        -_launched() bool
        -_list_downloads() list
        -_shutdown() None
        -_config(max_steps, timeout) dict
        -_telemetry_started(run_id, rec, max_steps, timeout) None
        -_capture_gate(error, max_steps, timeout) None
        -_capture(result, session, error_type) None
    }

    Agent --> Browser : browser
    Agent --> Tools : tools
    Agent --> WebSearch : _search
    Agent --> Repl : _repl
    Agent ..> Session : 每次 run() 创建
    Agent ..> AgentHistoryList : run() 的返回值
```

### 属性

| 属性 | 类型 | 访问 | 说明 | 行号 |
|------|------|------|------|------|
| `task` | `str` | public | 当前任务；`add_new_task()` 会覆盖它 | L311、L370 |
| `llm` | `Any` | public | `as_chat_model(llm)` 的结果：`ChatBrowserUse` 等适配器，或调用方给的模型对象 | L311 |
| `browser` | `Browser` | public | 未传时在构造函数里创建默认的 `Browser()`，此时并不启动 | L294、L311 |
| `tools` | `Tools \| None` | public | 自定义工具；`controller=` 是它的别名 | L297、L311 |
| `use_vision` | `bool` | public | 0.x 的 `use_vision` 只有 `False` 生效：截图不送给模型 | L270 |
| `mode` | `str` | public | `'default'` 或 `'ultrafast'`；`bu-fast`、`bu-ultrafast` 默认 `ultrafast` | L313-L315 |
| `output_model_schema` | `Any` | public | 结果类型，默认 `str` | L316 |
| `sensitive_data` | `dict` | public | `{'name': 'value'}`，或按域名限定的嵌套形式 | L324 |
| `extend_system_message` | `str` | public | 追加到系统提示词的文本，默认空串 | L325 |
| `reasoning` | `str \| None` | public | `'low'` / `'medium'` / `'high'` / `None` | L325 |
| `web_search` | `bool` | public | 是否开启 `search()` | L326 |
| `max_context_chars` | `int \| None` | public | 客户端压缩的字符预算 | L326 |
| `highlight_actions` | `bool` | public | 是否显示点击高亮 | L326 |
| `judge` | `bool` | public | 运行后是否让同一模型评判结果 | L327 |
| `judge_context` | `str \| None` | public | 给 judge 的评判标准 | L327 |
| `workspace` | `Path` | public（property） | 首次访问时创建临时目录；运行后保留 | L352-L358 |
| `_tasks` | `list[str]` | private | 这个 Agent 跑过的全部任务文本，只用于遥测脱敏 | L312、L371 |
| `_workspace` | `Path \| None` | private | 调用方指定的工作目录；`None` 表示用默认临时目录 | L334 |
| `_agent` | `Any` | private | `_build()` 创建的 Pydantic AI `Agent` | L335 |
| `_gateway` | `ChatBrowserUse \| None` | private | 模型走 Browser Use 网关时非空 | L336、L391 |
| `_preflighted` | `bool` | private | 本次进程内是否已做过模型预检 | L337、L513 |
| `_model` | `Any` | private | `resolve_model()` 返回的 Pydantic AI `Model` | L338、L382 |
| `_model_name` / `_model_ref` / `_provider` | `str` | private | 模型名、计费引用、provider 名 | L339、L383-L399 |
| `_search` | `WebSearch \| None` | private | `web_search=True` 时的搜索对象 | L331、L400 |
| `_repl` | `Repl \| None` | private | 当前存活的 REPL | L340 |
| `_history` | `list[ModelMessage] \| None` | private | 上一轮运行的原始对话，供后续任务续接 | L341、L568 |
| `_compacted` | `dict[str, Any]` | private | 上一次运行的压缩 checkpoint | L342、L580 |
| `_continue` | `bool` | private | 下一次 `run()` 是否续接对话 | L343、L370 |
| `_runner` | `asyncio.Runner \| None` | private | `run_sync()` 专用的事件循环，REPL 存活期间复用 | L344、L682 |
| `_running` | `bool` | private | 防止同一个 Agent 并发运行 | L345、L469 |
| `_custom_workspace` | `bool` | private | 调用方是否显式指定了 workspace（遥测用） | L346 |
| `_downloads` | `list[Path]` | private | 最近一次停浏览器时拉回的下载文件 | L347 |
| `_sync` | `bool` | private | 当前运行是否来自 `run_sync()` | L348 |
| `_reports` | `RunReports` | private | REPL 里 `report_issue()` 的接收方 | L349 |
| `_judge_cost` | `float \| None` | private | 最近一次 judge 的费用 | L328 |
| `_final_page` | `BinaryContent \| None` | private | 运行结束时的页面截图，仅供 judge 使用 | L329 |
| `_judge_prefix` | `tuple[list, Any]` | private | judge 复用的消息前缀与请求参数 | L330、L570 |

### 方法

| 方法 | 参数 | 返回值 | 说明 | 行号 |
|------|------|--------|------|------|
| `workspace` | — | `Path` | property；默认目录惰性创建 | L352-L358 |
| `__getattr__` | `name` | `Any` | 0.x 属性与方法 → 带迁移建议的 `AttributeError` | L360-L365 |
| `add_new_task` | `task: str` | `None` | 设新任务并置 `_continue`，下一次 `run()` 续接对话 | L367-L371 |
| `_check_task` | — | `None` | 云浏览器而任务提到本地地址时告警 | L373-L378 |
| `_build` | — | `None` | 解析模型并创建 Pydantic AI `Agent`，只在首次运行时执行 | L380-L435 |
| `_web_search` | — | `WebSearch \| None` | 按需创建搜索对象；与域名白名单互斥 | L437-L450 |
| `run` | `max_steps=100, timeout=1700` | `AgentHistoryList` | 异步运行的入口，做参数与并发校验 | L452-L473 |
| `_run` | `max_steps, timeout` | `AgentHistoryList` | 一次运行的完整生命周期 | L475-L630 |
| `_judge` | `result` | `None` | 运行后的评判；失败只记日志 | L632-L660 |
| `_failed` | `error, started` | `AgentHistoryList` | 循环之前失败时的结果对象，`status='error'`、`steps=0` | L662-L667 |
| `run_sync` | `max_steps=100, timeout=1700` | `AgentHistoryList` | `run()` 的同步包装 | L669-L690 |
| `_launched` | — | `bool` | 浏览器是否是这个 Browser 自己启动的本地浏览器 | L692-L695 |
| `_list_downloads` | — | `list[dict]` | REPL 里 `downloads()` 的后端 | L697-L701 |
| `_shutdown` | — | `None` | 先关 REPL，再停浏览器 | L703-L711 |
| `close` | — | `None` | 关闭；`keep_alive=True` 时只关 REPL | L713-L727 |
| `close_sync` | — | `None` | 在 `run_sync()` 的事件循环上执行 `close()` | L729-L738 |
| `__aenter__` / `__aexit__` | — | `Agent` / `None` | 支持 `async with`，退出时调用 `close()` | L740-L744 |
| `_config` | `max_steps, timeout` | `dict` | 遥测用的配置快照：只有计数、布尔、枚举和名字 | L746-L818 |
| `_telemetry_started` | `run_id, rec, max_steps, timeout` | `None` | 写崩溃标记，进程死亡也能上报 | L820-L837 |
| `_capture_gate` | `error, max_steps, timeout` | `None` | 缺 key 而未构建成功时，补一条 `agent_event` | L839-L878 |
| `_capture` | `result, session, error_type, …` | `None` | 组装并上报本次运行的 `agent_event` | L880-L1046 |

---

## 🔍 **核心方法详解**

### `__init__()`（第 244-349 行）

**作用**: 只做校验和赋值，不连接任何外部资源。

**逻辑流程：**
```
吸收 0.x 别名（use_judge、ground_truth）
  │
  ▼
use_vision：只有 False 生效
  │
  ▼
IGNORED 中的旧参数 ──▶ 告警并忽略
其余未知参数     ──▶ TypeError（点名参数，给出 1.0 写法）
  │
  ▼
逐项校验：task、web_search、highlight_actions、judge、judge_context、max_context_chars、reasoning
  │
  ▼
browser = browser or browser_session or Browser()
tools = tools or controller
  │
  ▼
校验 sensitive_data（过短的值只告警）
  │
  ▼
self.task / llm=as_chat_model(llm) / browser / tools
  │
  ├── mode：bu-fast、bu-ultrafast → ultrafast，其余 → default
  ├── output_model_schema：预先确认能生成 JSON schema
  └── 其余属性赋值（_agent=None、_repl=None、_history=None …）
```

**关键代码：**
```python
        if browser and browser_session:
            raise ValueError('Pass browser=... or browser_session=..., not both')
        browser = browser or browser_session or Browser()
        if not isinstance(browser, Browser):
            raise TypeError(f'browser must be browser_use.Browser, not {type(browser).__name__}. See MIGRATING.md.')
        tools = tools or controller
```

```python
        self.task, self.llm, self.browser, self.tools = task, as_chat_model(llm), browser, tools
        self._tasks = [task]  # every task this agent ran (follow-ups too): telemetry never sends their text
        # bu-fast and bu-ultrafast are evaluated in ultrafast mode (Google Flights: 0/3 in default mode, 3/3)
        fast = gateway_alias(self.llm) in ('bu-fast', 'bu-ultrafast')
        self.mode = check_mode(mode if mode is not None else 'ultrafast' if fast else 'default')
```

**设计要点：**
- **错误尽量前移**。一个拼错的 `reasoning` 会在构造时抛 `ValueError`，注释写明理由：否则会先启动（并计费）一个浏览器，再在第一次模型请求时收到 400（L290-L291）。
- **0.x 参数分两类**。在 `IGNORED` 里的只告警（L271-L274），其余一律 `TypeError`（L275-L276）；错误文本来自 `REMOVED` 字典（L81-L157）。
- **默认浏览器是惰性的**。L294 创建的 `Browser()` 对象要等到 `run()` 里的 `browser.start()` 才真正启动。

---

### `_build()`（第 380-435 行）

**作用**: 解析模型并创建 Pydantic AI `Agent`。只在首次 `run()` 且 `self._agent is None` 时执行（L478）。

**逻辑流程：**
```
resolve_model(self.llm)
  │  缺 key、多传参数在这里抛出，早于任何浏览器
  ▼
记录 _model_name、_model_ref、_provider
  │  自定义 base_url 的费用按该 provider 计价
  │  生产网关的 key 共享给 Browser
  ▼
_web_search()
  │
  ▼
build_agent(model, output_type, reasoning_effort, instructions, …)
  │  instructions 由以下几段拼接：云/本地提示、验证码提示、搜索提示、域名规则、用户扩展
  └── tools=self.tools.functions
```

**关键代码：**
```python
        model, settings = resolve_model(self.llm)  # raises here, before any browser: missing key or extra
```

```python
        self._agent = build_agent(
            model,
            output_type=self.output_model_schema,
            reasoning_effort=self.reasoning or (None if alias else 'medium'),
```

**设计要点：**
- **提示词在构建时固定**。`instructions` 里的云/本地、验证码、搜索、域名几段在首次运行后不再变化，所以需要换浏览器后端时应新建 `Agent`。
- **网关别名自带推理档位**。`bu-*` 模型不发送 `reasoning_effort`，由网关按别名决定（L409、L413）。

---

### `run()`（第 452-473 行）

**作用**: 异步运行的入口。校验参数、防止并发，然后调用 `_run()`。

**逻辑流程：**
```
kwargs 非空 ──▶ TypeError
max_steps 不是 >= 1 的整数 ──▶ ValueError
timeout 不是正数 ──▶ ValueError
  │
  ▼
_running 为真 ──▶ RuntimeError（两次运行会各起一个 REPL，并互相停掉对方的浏览器）
browser._user 非空 ──▶ RuntimeError（两个 Agent 共用一个 Browser）
  │
  ▼
标记 _running 与 browser._user
  │
  ▼
try: return await self._run(max_steps, timeout)
finally: 清除两个标记
```

**关键代码：**
```python
        self._running, self.browser._user = True, self
        try:
            return await self._run(max_steps, timeout)
        finally:
            self._running, self.browser._user = False, None
```

**设计要点：**
- **`timeout` 不包含浏览器的启动与停止**。docstring 写明它只计模型请求和 cell 的时间（L453-L455）。
- **`max_steps=1` 只会交付**，没有工作轮（L453-L454）。

---

### `_run()`（第 475-630 行）

**作用**: 一次运行的完整生命周期，是整个类最核心的方法。

**逻辑流程：**
```
_check_task()、raise_fd_limit()
  │
  ▼
_build()（仅首次）
  │  MissingAPIKeyError ──▶ 记遥测后重抛
  ▼
创建 RunRecorder、run_id；_telemetry_started() 写崩溃标记
  │
  ▼
仅当 _repl is None（新的一次运行，而不是续用 keep_alive 的 REPL）：
  ├── check_loop()：Windows 的 SelectorEventLoop 直接报错
  ├── 模型预检 ──失败──▶ _failed()，status=error
  └── 创建 workspace、.browser-use、downloads
  │
  ▼
env = await self.browser.start()
  │  MissingAPIKeyError、BrowserConfigError ──▶ 原样抛出
  │  其他异常 ──▶ _failed()
  ▼
_repl 为空，或 env 变了 ──▶ 新建 Repl(workspace, env, mode, secrets, …)
  │
  ▼
Session(repl=self._repl, timeout_s, max_steps, vision, rec, **compacted)
  │
  ▼
result = await run(self._agent, self.task, session, self._model_ref, …)
  │
  ▼
保存 _history、_judge_prefix、_compacted；需要 judge 时先截最终页面
  │
  ▼
finally（无论如何都执行）：
  ├── 非 keep_alive ──▶ _shutdown()；keep_alive ──▶ 记住标签页并拉取云端下载
  ├── result.downloads = 本次新增的下载文件
  ├── _judge(result)
  └── _capture()：上报 agent_event
```

**关键代码：**
```python
                env = await self.browser.start()  # also on a follow-up: a daemon that died since is started again
```

```python
                self._repl = Repl(
                    self.workspace,
                    env,
                    mode=self.mode,
                    secrets=self.sensitive_data,
                    reattach=self.browser.reattach,
```

```python
                result = await run(
                    self._agent,
                    self.task,
                    session,
                    self._model_ref,
                    message_history=history,
                    explain_error=self._gateway.explain_error if self._gateway else None,
                )
```

**设计要点：**
- **先失败、后花钱**。`_build()`、预检、workspace 创建都在 `browser.start()` 之前。
- **续用 REPL 的条件**。只有 `env` 与现有 REPL 的 `env` 相同才复用（L532）；浏览器重启后 `env` 会变，此时旧 REPL 先被关闭（L536）。
- **收尾顺序固定**。先停浏览器（云浏览器按秒计费），再 judge，最后遥测（L591-L630）。
- **取消也会收尾**。`except BaseException` 只记下 `error_type` 就重抛（L587-L590），`finally` 照常执行。

---

### `_judge()`（第 632-660 行）

**作用**: 用运行自己的模型评判结果。先走 `judge_cached`（把评判当作原对话的又一轮，以命中提示缓存），失败再回退 `judge_run`（独立的评判请求）。

**逻辑流程：**
```
judge=False，或 result 为空，或没有步骤 ──▶ 直接返回
  │
  ▼
脱敏 task 与 judge_context
  │
  ▼
judge_cached(...)  ──失败/无 schema 形状的回答──▶ judge_run(...)
  │
  ▼
把评判的 usage 与 cost 累加到 result.usage、result.cost_usd
  │
  ▼
result.judgement = 评判；写一行 INFO 日志
```

**关键代码：**
```python
        if not (self.judge and result is not None and result.steps and self._agent is not None):
            return
```

```python
        result.cost_usd = None if result.cost_usd is None or cost is None else result.cost_usd + cost
        result.judgement, self._judge_cost = judgement, cost
```

**设计要点：**
- **judge 永远不会让运行失败**。docstring 明确写 `the judge never fails a run`（L634-L635）；失败时 `result.judgement` 保持 `None`。
- **先停浏览器、后评判**。`_run()` 的 `finally` 里先 `_shutdown()` 再 `_judge()`（L597-L618），所以 judge 用的是循环结束时预先截好的页面截图 `_final_page`（L572-L579）。

---

### `run_sync()`（第 669-690 行）

**作用**: `run()` 的同步包装，给没有事件循环的代码使用。

**逻辑流程：**
```
已有一个事件循环在运行 ──▶ RuntimeError（提示改用 await agent.run()）
  │
  ▼
复用 self._runner（asyncio.Runner）
  │  REPL worker 的连接属于启动它的那个循环，所以 REPL 存活期间不能换循环
  ▼
return self._runner.run(self.run(...))
  │
  ▼
finally：REPL 已不存在时关闭并丢弃 _runner
```

**关键代码：**
```python
        self._runner = self._runner or asyncio.Runner()
        self._sync = True
        try:
            return self._runner.run(self.run(max_steps=max_steps, timeout=timeout))
        finally:
            self._sync = False
            if self._repl is None:
                self._runner.close()
                self._runner = None
```

**设计要点：**
- **一个循环服务多次 `run_sync()`**。`Browser(keep_alive=True)` 连续运行时复用同一个 `asyncio.Runner`，因为 worker 的管道绑定在启动它的循环上（docstring，L670-L671）。

---

### `_shutdown()` 与 `close()`（第 703-711、713-727 行）

**作用**: 释放资源。`_shutdown()` 先关 REPL、再停浏览器；`close()` 根据 `keep_alive` 决定走不走 `_shutdown()`。

**逻辑流程：**
```
_shutdown()
  ├── try: repl.close()
  └── finally: self._downloads = browser.stop(downloads_dir=workspace/downloads)

close()
  ├── keep_alive ──▶ 只关 REPL，浏览器留给下一次 run()
  └── 否则 ──▶ _shutdown()
        └── finally: 若 _runner 属于另一个循环，关闭它
```

**关键代码：**
```python
        try:
            if self._repl:
                repl, self._repl = self._repl, None
                await repl.close()
        finally:
            self._downloads = await self.browser.stop(downloads_dir=self.workspace / 'downloads') or []
```

**设计要点：**
- **浏览器一定会被停掉**。即使 `repl.close()` 失败或被取消，`finally` 里的 `browser.stop()` 仍会执行；取消异常照常向上抛（docstring，L704-L705）。

---

## 🎨 **设计亮点**

1. **门面模式**: `Agent` 保住了 0.x 的全部公开名字，内部实现完全替换；旧选项的错误信息直接给出 1.0 的写法（`REMOVED`、`IGNORED`、`REMOVED_ATTRS`、`REMOVED_METHODS`，L81-L199）。
2. **惰性初始化**: 构造函数零副作用，模型解析、浏览器启动、REPL 启动分别推迟到首次 `run()`、`_run()`、首次 `repl.call()`。
3. **生命周期集中在 `finally`**: 停浏览器、judge、遥测三步无论运行如何结束都会执行，云浏览器不会因为异常而一直计费。
4. **遥测永不拖累运行**: `_telemetry_started`、`_capture_gate`、`_capture` 都整体包在 `try/except Exception` 里，失败只写 debug 日志（L836-L837、L877-L878、L1041-L1042）。
5. **并发保护靠两个标记**: `_running` 与 `browser._user` 在 `run()` 入口设置、`finally` 清除，不需要锁（L462-L473）。

---

## 🔗 **与其他类的协作**

```mermaid
graph LR
    Caller["调用方"] --> Agent
    Agent --> Browser["Browser<br/>启动、停止"]
    Agent --> Repl["Repl<br/>创建、关闭"]
    Agent --> Session["Session<br/>每次运行创建"]
    Agent --> Tools["Tools<br/>自定义工具"]
    Agent --> WebSearch["WebSearch<br/>可选"]
    Agent --> PA["Pydantic AI Agent<br/>由 build_agent 创建"]
    Agent --> AgentHistoryList["AgentHistoryList<br/>run 的返回值"]
    Agent --> Judgement["Judgement<br/>judge 的产物"]
    Agent --> RunRecorder["RunRecorder<br/>运行统计"]
    LoopMod["agent/loop.py"] -.-> Agent
```

| 协作类 | 关系 | 协作方式 |
|--------|------|---------|
| `Browser` | 组合 | 构造时创建或接收；`_run()` 里 `start()`、收尾时 `stop()`；`keep_alive` 决定是否停 |
| `Repl` | 组合 | `_run()` 创建，`_shutdown()` / `close()` 关闭 |
| `Session` | 创建 | 每次 `run()` 新建一份，作为 Pydantic AI 的 `deps` 传给循环 |
| Pydantic AI `Agent` | 创建并持有 | `_build()` 调 `build_agent()` 创建，存入 `_agent` |
| `agent/loop.py` 的 `run()` | 依赖 | `_run()` 调用它执行循环并得到 `AgentHistoryList` |
| `Tools` | 聚合 | 其 `functions` 在 `_build()` 里交给 `build_agent()` |
| `WebSearch` | 聚合 | `_web_search()` 创建，交给 `Repl` 由父进程代答 |
| `Judgement` | 依赖 | `_judge()` 的产物，写入 `result.judgement` |
| `RunRecorder` | 创建 | `_run()` 创建，交给 `Session.rec` 与 `_capture()` |
| `resolve_model()` / `as_chat_model()` | 依赖 | `llm/__init__.py`，负责模型解析 |

---

## 📊 **生命周期**

- **创建时机**: 调用方执行 `Agent(task, llm=…, browser=…)`；只做校验，不连接外部资源。
- **使用场景**: `await agent.run()`、`agent.run_sync()`、`async with Agent(...) as agent`；可以 `add_new_task()` 后再次 `run()` 续接对话，也可以让 `Browser(keep_alive=True)` 连续服务多次运行。
- **销毁时机**: 每次 `run()` 结束都会在 `finally` 里关掉 REPL，并（默认）停掉浏览器；工作目录不删除，交付的文件留在里面。`close()` / `close_sync()` 用于显式收尾。对象本身没有 `__del__`，worker 的兜底清理在 `Repl` 一侧。

---

## 📝 **总结**

| 方法 | 触发条件 | 目的 | 核心机制 |
|------|---------|------|---------|
| `__init__()` | 构造 | 校验与赋值 | 0.x 参数映射；默认 `Browser()`；零副作用 |
| `_build()` | 首次 `run()` | 解析模型、装配循环 | `resolve_model()` + `build_agent()` |
| `run()` | 调用方 | 入口与并发保护 | `_running`、`browser._user` 两个标记 |
| `_run()` | `run()` / `run_sync()` | 一次运行的生命周期 | 预检 → 起浏览器 → 建 Repl/Session → 循环 → `finally` 收尾 |
| `_judge()` | 运行结束 | 评估结果 | 缓存优先，独立请求兜底 |
| `run_sync()` | 调用方 | 同步入口 | 复用 `asyncio.Runner` |
| `_shutdown()` / `close()` | `finally` 或调用方 | 释放资源 | 先关 REPL，再停浏览器 |
| `_capture()` 等 | 运行开始与结束 | 遥测 | 崩溃标记 + `agent_event`，失败不影响运行 |
