# Agent 运行逻辑分析

> 源码入口: `browser_use/agent/service.py`（公开 API 与生命周期）、`browser_use/agent/loop.py`（循环引擎与钩子）
> 分析对象: browser-use 1.0.9。行号以源码提交 `717694f63` 为准；当前 HEAD `b2a811157` 只比它多出文档文件，`browser_use/` 等源码没有变化
> 依赖说明: 循环本身由 Pydantic AI 2.66.0 驱动。文中标注“框架行为”的描述取自 Pydantic AI `v2.66.0` 自带的钩子参考文档（`CAPABILITIES-AND-HOOKS.md`），不属于本仓库源码；其余结论都来自本仓库源码。

## 0. 阅读前须知 — 1.0 的结构与 0.x 完全不同

browser-use 1.0 重写了引擎。技能自带的示例（`demos/brwose-use/`）分析的是 0.x 的“感知-决策-执行”结构，其中的 `AgentOutput`、`MessageManager`、`multi_act()`、`AgentState` 在当前仓库里都不存在了。下表把通用的 Agent 术语对应到 1.0 的实际实现，后文一律使用右列：

| 通用术语 | browser-use 1.0 中的对应物 | 位置 |
|---------|---------------------------|------|
| Agent 主类 | `browser_use.agent.service.Agent`（公开 API，负责生命周期）；真正跑循环的是 `build_agent()` 创建的 Pydantic AI `Agent` | `agent/service.py` L221-L1046、`agent/loop.py` L1137-L1240 |
| 主循环 `run()` | `Agent.run()` → `_run()` → 模块函数 `run()` → Pydantic AI `agent.run()` | `agent/service.py` L452-L473、L475-L630；`agent/loop.py` L1314-L1374 |
| 单步 `step()` | 没有显式方法。一个“请求步”= 一次模型请求 + 它产生的工具调用，由 Pydantic AI 的运行图驱动；browser-use 通过 `BrowserLoop` 等 capability 钩子介入 | `agent/loop.py` L427-L546 |
| 动作执行 `act()` / `multi_act()` | `python` 工具 → `Repl.call('exec')` → REPL worker 执行 cell | `agent/loop.py` L176-L210；`repl/session.py` L470-L501、L544-L595；`repl/worker.py` L1263-L1335 |
| LLM 交互层 | `resolve_model()` + `ChatBrowserUse` / `ChatOpenAI` / `ChatAnthropic` / `ChatGoogle` 适配器 + `StreamResponses` | `llm/__init__.py`；`agent/loop.py` L592-L660 |
| 运行状态 `AgentState` | `Session`：每次运行一份，作为 Pydantic AI 的 `deps` | `agent/loop.py` L128-L173 |
| 历史记录 `AgentHistory` | `AgentHistoryList`（一次运行一个结果，不再逐步）+ `result.messages` | `agent/views.py` L84-L172 |
| 消息管理 `MessageManager` | Pydantic AI 的消息历史 + `Compaction` / `LazyCompaction` + 图片裁剪 | `agent/loop.py` L720-L836、L1056-L1081 |
| 循环检测、计划系统、`pause` / `resume` / `stop` | 已移除，访问即抛出带迁移建议的错误 | `agent/service.py` L132-L141、L182-L199 |

两个版本的循环对照：

| 维度 | 0.x | 1.0（当前仓库） |
|------|-----|----------------|
| 模型每轮输出什么 | 结构化的 `AgentOutput`：thinking、memory、next_goal、action 列表 | 一段 Python 代码，或一个交付结果 |
| 动作怎么执行 | 预定义动作模型 + `multi_act()` 逐个执行 | 单一 `python` 工具；代码里直接调用 browser-harness 的 helper 和原生 CDP |
| 循环写在哪 | `Agent` 自己的 while 循环 | Pydantic AI 的运行图；browser-use 只提供钩子 |
| 页面状态怎么来 | 每步由框架抓 DOM 快照喂给模型 | 由模型写的代码主动读取（`page_info()`、`screenshot()`、`cdp(...)`） |
| 失败次数上限 | 有（`max_failures`） | 没有，由 `max_steps` 和 `timeout` 约束 |

## 1. 📋 架构总览

browser-use 1.0 是一个建立在 Pydantic AI 之上的 **Tool-Use 型 agent**：模型每一轮只做一件事——写一段 Python，或者交付结果。这段代码在一个持久的 REPL worker 进程里执行，通过 browser-harness 与 CDP 操控真实浏览器。用 README 的话概括：`The model, a REPL and CDP. That's the whole agent.`

按 `AGENT_PATTERNS.md` 的分类，它属于 **Tool-Use**（LLM + 工具调用），而不是经典的 Sense-Think-Act：感知不再由框架在每步开头统一完成，而是交给模型在代码里按需完成。

核心设计原则：

- **代码即动作**：Pydantic AI `Agent` 的函数工具只有一个 `python`（`agent/loop.py` L1218），没有 DOM 快照，也没有动作模型。模型能做的事等于 Python 加 CDP 能做的事。
- **循环外包，钩子介入**：browser-use 不写 while 循环，只把四个 capability 挂到 Pydantic AI 上——`BrowserLoop`（预算、交付、重试、超时）、压缩、`StreamResponses`（流式请求）、`Recording`（遥测）（`agent/loop.py` L1174-L1207）。
- **进程隔离**：模型写的代码在 `subprocess.Popen` 启动的 worker 里运行，超时就杀掉整棵进程树；Python 变量丢失，文件和浏览器状态保留（`repl/session.py` L401-L415、L222-L237）。
- **预算有限，交付强制**：只有步数和时间两种预算，没有失败次数和费用上限；一组交付守卫保证模型最后一定交付一个结果，拿不到就给 partial（`agent/loop.py` L227-L289、L365-L388）。
- **密钥留在父进程**：worker 只拿到环境变量白名单；需要密钥的操作（搜索、换代理）由 worker 发消息请父进程代答（`repl/session.py` L78-L87、L561-L575）。
- **0.x 门面**：`Agent`、`Browser`、`Tools`、`run()`、`final_result()` 这些名字都保留，但内部全部换掉；无法兑现的 0.x 选项在构造时就抛 `TypeError` 并给出 1.0 的写法（`agent/service.py` L81-L218）。

## 2. 🏗️ 类图

> 阶段二细化后的类图：补全了各类的属性与方法签名，修正了关系标注，加入了 `Usage`、`ActionResult`、`DomainRules` 等数据模型。每个类的逐方法分析见 `类的职责/` 目录下对应的文档。
> 标注 `<<external>>` 的类来自 Pydantic AI，不在本仓库；标注 `<<functions>>` 的是 `agent/loop.py` 的模块级函数。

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

        +run(max_steps, timeout) AgentHistoryList
        +run_sync(max_steps, timeout) AgentHistoryList
        +add_new_task(task) None
        +close() None
        +close_sync() None
        -_build() None
        -_web_search() WebSearch
        -_run(max_steps, timeout) AgentHistoryList
        -_judge(result) None
        -_failed(error, started) AgentHistoryList
        -_shutdown() None
        -_config(max_steps, timeout) dict
        -_capture(result, session, error_type) None
    }

    class PA_Agent~Session~ {
        <<external>>
        +run(prompt, deps, message_history, usage_limits)
        +instructions(fn) None
    }

    class Session {
        +Repl repl
        +float timeout_s
        +int max_steps
        +float cell_timeout_s
        +bool vision
        +float started
        +bool finalizing
        +str budget_hit
        +bool checked_delivery
        +int split_delivery_step
        +bool success
        +str finish_via
        +bool unforced
        +str error_type
        +bool provider_retried
        +List~ModelMessage~ messages
        +ModelRequest checkpoint
        +int covered
        +int usage_after
        +int overflowed_step
        +List~ModelResponse~ summaries
        +Callable after_tool
        +RunStats stats
        +RunRecorder rec
        +Any request_params

        +delivery_at() float
        +time_left() float
        +partial() Any
    }

    class BrowserLoop {
        +before_model_request(ctx, request_context) ModelRequestContext
        +prepare_model_request(ctx, request_context) ModelRequestContext
        +on_model_request_error(ctx, request_context, error) None
        +wrap_tool_validate(ctx, call, tool_def, args, handler) Any
        +wrap_tool_execute(ctx, call, tool_def, args, handler) Any
        +on_tool_execute_error(ctx, call, tool_def, args, error) Any
    }

    class Recording {
        +prepare_model_request(ctx, request_context) ModelRequestContext
        +after_model_request(ctx, request_context, response) ModelResponse
        +on_model_request_error(ctx, request_context, error) None
    }

    class Compaction {
        +int token_threshold
        +int max_chars
        +bool overflow_only
        +prepare_model_request(ctx, request_context) ModelRequestContext
        -_due(s, request_context) bool
        +on_model_request_error(ctx, request_context, error) None
    }

    class LazyCompaction {
        +get_model_settings() Callable
    }

    class StreamResponses {
        +get_wrapper_model(model) Model
    }

    class StreamedRequest {
        +Model wrapped
        +str model_name
        +request(messages, model_settings, params) ModelResponse
        -_request(messages, model_settings, params) ModelResponse
    }

    class LoopFunctions {
        <<functions>>
        +build_agent(model, output_type, instructions, mode, tools, model_settings) PA_Agent
        +run(agent, task, session, model_ref) AgentHistoryList
        +python(ctx, code) List
        +_outputs(output_type) List
        +_prune_images(messages) List
        +_compact(s, messages, request_context) None
        +usage_and_cost(messages, model_ref) Tuple
    }

    class AgentHistoryList {
        +str status
        +str text
        +Any output
        +int steps
        +float duration_s
        +Usage usage
        +float cost_usd
        +Any partial
        +str error
        +List~ModelMessage~ messages
        +bool success
        +Any output_schema
        +List~Path~ downloads
        +Judgement judgement

        +final_result() str
        +structured_output() Any
        +is_done() bool
        +is_successful() bool
        +errors() List~str~
        +has_errors() bool
        +number_of_steps() int
        +total_duration_seconds() float
        -__post_init__() None
        -__getattr__(name) Any
    }

    class Usage {
        +int input
        +int output
        +int cache_read
        +int cache_write
        +int requests
    }

    class Judgement {
        +bool success
        +str failure_reason
        +str description
        +bool prompt_injection_detected
        +bool bot_block_or_captcha_detected
        +List~str~ gotchas
    }

    class Repl {
        +Path workspace
        +dict env
        +str mode
        +list secrets
        +Callable reattach
        +Callable after_cell
        +WebSearch search
        -Popen proc
        -int job
        -asyncio lock
        -int n
        -Path state
        +start() None
        +close() None
        +call(op, code, timeout) dict
        -_start() None
        -_call(op, code, timeout) dict
    }

    class Browser {
        +str kind
        +DomainRules domains
        +bool use_cloud
        +str name
        +str id
        +str live_url
        +bool keep_alive
        +bool captcha_solver
        -LocalBrowser _local
        -Guard _guard
        -Popen _watchdog
        +start() dict
        +stop(downloads_dir) List~Path~
        +kill() List~Path~
        +reattach() dict
        +after_cell() Tuple
        +rotate_proxy(country) dict
        +list_downloads() List~dict~
        +download_files(dest, skip) List~Path~
        -_start() dict
        -_ensure_daemon() None
        -_stop_now() bool
    }

    class Tools {
        +List~Tool~ functions
        +registry() Tools
        +action(description, param_model) Callable
    }

    class ActionResult {
        +str extracted_content
        +str error
    }

    class WebSearch {
        +List~float~ charges
        +__call__(query, num_results, category) dict
        +preflight() str
    }

    class DomainRules {
        +Tuple~str~ allowed
        +Tuple~str~ prohibited
        +bool block_ips
        +of(allowed, prohibited, block_ips) DomainRules
        +blocked(url) str
        +prompt(browser_blocks) str
    }

    class RunRecorder {
        +attempt_start() None
        +attempt_ok(response, finalizing) None
        +attempt_failed(error) None
        +cell(r, code, d, vision) None
        +retry(cause) None
        +phase(name, d) None
        +delivery() None
        +loop_ended() None
        +build(stats, total_ms) dict
    }

    class RunStats {
        +int cells
        +int cell_errors
        +int images
        +int navigations
        +Counter helpers
        +Counter domains
        +List~str~ urls
        +add_cell(result, code, seconds) None
    }

    Agent --> Browser : browser
    Agent --> Tools : tools
    Agent --> PA_Agent : _agent
    Agent --> WebSearch : _search
    Agent --> Repl : _repl
    Agent ..> Session : 每次 run() 创建
    Agent ..> AgentHistoryList : run() 的返回值
    Session --> Repl : repl
    Session --> RunRecorder : rec
    Session --> RunStats : stats
    PA_Agent ..> Session : deps_type
    PA_Agent --> BrowserLoop : capabilities
    PA_Agent --> Compaction : capabilities
    PA_Agent --> LazyCompaction : capabilities
    PA_Agent --> StreamResponses : capabilities
    PA_Agent --> Recording : capabilities
    StreamResponses ..> StreamedRequest : 包装模型
    LoopFunctions ..> PA_Agent : build_agent() 创建
    LoopFunctions ..> Session : run() 使用
    Tools ..> ActionResult : action 的返回值
    Browser --> DomainRules : domains
    AgentHistoryList --> Usage : usage
    AgentHistoryList --> Judgement : judgement
```

图中的实线 `-->` 表示持有或组合，虚线 `..>` 表示创建、返回或依赖。依赖层级最多三层：`Agent` → `PA_Agent` / `Session` → `BrowserLoop`、`Recording`、`Compaction`、`LazyCompaction`、`StreamResponses` → `StreamedRequest`；`Agent` → `AgentHistoryList` → `Usage`、`Judgement`。更深的依赖（例如 `Repl` 与 worker 进程、`Browser` 与 daemon）是跨进程的协作，不在这张图里展开。

相对阶段一初稿的修正：

- 去掉了 `Compaction ..> LazyCompaction` 这条并不存在的关系——`LazyCompaction` 继承的是 Pydantic AI 的 `OpenAICompaction`，与 `Compaction` 只是同为压缩能力的两种形态。
- 去掉了外部类 `PA_Agent.run()` 的返回类型标注，该类型属于 Pydantic AI，未在本仓库核实。
- `Agent` 的属性与方法按源码补全，包括遥测相关的 `_config`、`_capture` 等；`Session` 补全了全部 25 个字段。

各类的职责文档：

| 类 | 文档 | 一句话职责 |
|----|------|-----------|
| `Agent` | [Agent类职责.md](类的职责/Agent类职责.md) | 公开入口与一次运行的生命周期 |
| `Session` | [Session类职责.md](类的职责/Session类职责.md) | 一次运行的全部可变状态 |
| `BrowserLoop` | [BrowserLoop类职责.md](类的职责/BrowserLoop类职责.md) | 预算、交付轮、请求恢复、工具拦截 |
| `Recording` | [Recording类职责.md](类的职责/Recording类职责.md) | 记录每次模型请求的尝试 |
| `Compaction` / `LazyCompaction` | [Compaction类职责.md](类的职责/Compaction类职责.md) | 客户端与服务端的上下文压缩 |
| `StreamedRequest` / `StreamResponses` | [StreamedRequest类职责.md](类的职责/StreamedRequest类职责.md) | 把 Responses 请求改为流式 |
| `AgentHistoryList` | [AgentHistoryList类职责.md](类的职责/AgentHistoryList类职责.md) | `run()` 的返回值 |
| `Repl` | [Repl类职责.md](类的职责/Repl类职责.md) | REPL worker 的父进程一侧 |
| `Browser` | [Browser类职责.md](类的职责/Browser类职责.md) | 浏览器与 daemon 的生命周期 |
| `Tools` | [Tools类职责.md](类的职责/Tools类职责.md) | 自定义工具的注册 |
| `Judgement` | [Judgement类职责.md](类的职责/Judgement类职责.md) | judge 的评判结果 |
| `RunRecorder` | [RunRecorder类职责.md](类的职责/RunRecorder类职责.md) | 运行过程的逐步记录 |

---

## 3. 🔄 核心运行流程 — 时序图

### 3.1 `Agent.run()` 主循环时序图

```mermaid
sequenceDiagram
    participant User
    participant Agent
    participant PA as "Pydantic AI 运行图"
    participant BR as "Browser"
    participant RP as "Repl"
    participant LLM
    participant WK as "REPL worker"
    participant TM as "遥测"

    User->>Agent: run(max_steps=100, timeout=1700)
    Agent->>Agent: 参数校验，标记 _running 与 browser._user

    Note over Agent: === 阶段 A — 构建与预检（L478-L516） ===
    opt 首次运行
        Agent->>Agent: _build()：resolve_model + build_agent
    end
    opt 尚未预检过
        Agent->>LLM: 模型预检（网关 GET /models）
    end
    Agent->>Agent: 创建 workspace、.browser-use、downloads

    Note over Agent,RP: === 阶段 B — 启动浏览器与 REPL（L518-L557） ===
    Agent->>BR: await browser.start()
    BR-->>Agent: env（BU_NAME、BU_OWN_BROWSER 等）
    Agent->>RP: Repl(workspace, env, mode, secrets, …)
    Agent->>Agent: Session(repl, timeout_s, max_steps, vision, rec)

    Note over Agent,PA: === 阶段 C — 主循环（L559-L567） ===
    Agent->>PA: run(agent, task, session, model_ref)
    loop 每个请求步，至多 max_steps + 1 次
        PA->>LLM: 模型请求（先过 BrowserLoop 等钩子）
        LLM-->>PA: 文本，或 tool_call
        opt tool_call 是 python
            PA->>RP: await repl.call("exec", code, timeout)
            opt worker 尚未启动
                RP->>WK: Popen 启动，worker 回连并发送 token
            end
            RP->>WK: 一行 JSON：op=exec、code、n=N
            WK-->>RP: 一行 JSON：type=result
            RP-->>PA: 域名检查、脱敏后的结果
        end
    end
    PA-->>Agent: AgentHistoryList
    Agent->>Agent: 保存 _history 与压缩状态，截取最终页面（L568-L580）

    Note over Agent,TM: === 阶段 D — 收尾，在 finally 里（L591-L630） ===
    Agent->>RP: repl.close()（keep_alive=True 时跳过，只记标签页）
    Agent->>BR: browser.stop(downloads_dir)
    Agent->>Agent: _judge(result)
    Agent->>TM: _capture() 上报 agent_event
    Agent-->>User: result
```

要点：

- **阶段 A 先失败、后花钱**。`_build()`、预检和 workspace 创建都在浏览器启动之前；缺 key、多传参数、模型不可用都在这里暴露（`agent/service.py` L381 的注释 `raises here, before any browser`）。
- **阶段 B 的 `Repl` 只是登记配置**。worker 是惰性启动的，第一次 `repl.call()` 时才真正 `Popen`（`repl/session.py` L547-L549）。
- **阶段 C 的循环归 Pydantic AI**。browser-use 的 `run()` 只做三件事：套上 `asyncio.timeout`（L1330、L1334）、调用 `agent.run(...)` 并给出 `UsageLimits(request_limit=session.max_steps + 1)`（L1335-L1337）、把结果或异常翻译成 `AgentHistoryList`（L1338-L1374）。
- **阶段 D 的顺序有讲究**。先停浏览器（云浏览器按秒计费），再 judge，最后遥测。

### 3.2 单步执行（一个请求步）内部流程

一个请求步由 Pydantic AI 的运行图驱动，browser-use 的介入点全部是钩子。钩子的触发规则是框架行为：`before_model_request` 每个请求步运行一次；`prepare_model_request` 在每次尝试之前运行；`wrap_*` 链包住核心操作和 `on_*_error` 恢复逻辑。同一阶段有多个 capability 时，prepare 类钩子按列表顺序执行、error 类钩子反向执行——这一点依据的是 `Recording` 的 docstring（`agent/loop.py` L549-L551）和 capabilities 列表顺序（L1174-L1180）。

```mermaid
sequenceDiagram
    participant RN as "loop.run()"
    participant PA as "Pydantic AI 运行图"
    participant BL as "BrowserLoop"
    participant CP as "Compaction"
    participant LC as "LazyCompaction"
    participant RC as "Recording"
    participant SR as "StreamedRequest"
    participant LLM
    participant TL as "python / finish / 自定义工具"
    participant RP as "Repl"

    RN->>PA: agent.run(task, deps=session, …)

    Note over PA,BL: === Phase 1 — 请求前准备（每个请求步一次，L431-L451） ===
    PA->>BL: before_model_request(ctx, request_context)
    BL->>BL: 保存 s.messages，裁剪旧截图
    opt 达到 max_steps 或交付点，或 budget_hit 已置位
        BL->>BL: finalizing=True，rec.delivery()
        BL->>PA: ctx.enqueue(DELIVER_NOW)，把 tool_choice 限定为交付工具
    end

    Note over PA,RC: === Phase 2 — 每次尝试的准备（L453-L462、L790-L807、L553-L555） ===
    PA->>BL: prepare_model_request：记录请求参数，设置单次请求超时
    opt Responses 模型，且上一次请求的输入 token 过阈值
        PA->>LC: get_model_settings：带上服务端压缩指令（L726-L737）
    end
    opt 需要客户端压缩，或上一次尝试因上下文超限失败
        PA->>CP: prepare_model_request：生成摘要、归档证据、组装 checkpoint（L977-L1021）
    end
    PA->>RC: prepare_model_request：rec.attempt_start()

    Note over PA,LLM: === Phase 3 — 模型请求（L603-L660） ===
    PA->>SR: request(messages, settings, params)
    SR->>LLM: request_stream（流式）
    alt 请求成功
        LLM-->>SR: 首个事件，之后直到终止事件
        SR->>SR: rec.first_event()，并回终止事件里的压缩条目（L663-L678）
        SR-->>PA: ModelResponse
        PA->>RC: after_model_request：rec.attempt_ok()
    else provider 读不懂历史里的加密条目
        SR->>SR: 去掉该条目后重发，次数有限（L610-L627）
    else 请求抛出其他异常
        PA->>RC: on_model_request_error：rec.attempt_failed() 后重抛
        PA->>CP: on_model_request_error：上下文超限则强制压缩并重试（L828-L834）
        PA->>BL: on_model_request_error（L464-L503）
        BL-->>PA: 超时转 ModelRetry / 瞬时错误等待后 RetryModelRequest / 其余原样抛出
    end

    Note over PA,RP: === Phase 4 — 工具执行（L505-L546） ===
    loop 响应里的每个 tool_call（python 之间串行）
        PA->>BL: wrap_tool_validate（交付轮上的普通工具跳过校验）
        PA->>BL: wrap_tool_execute
        alt 交付轮里的普通工具
            BL-->>PA: NOT_RUN，不执行（L523-L526）
        else python
            TL->>TL: 剩余时间不足则返回 NO_TIME（L184-L186）
            BL->>TL: handler(args) → python(ctx, code)
            TL->>RP: await repl.call("exec", code, timeout)
            RP-->>TL: 结果字典
            TL-->>BL: 文本，或 (no output)，加最多 4 张截图
        else finish 或 finish_from_repl
            BL->>TL: handler(args)
            opt 与其他调用同批，或是空占位，或引用了不存在的文件
                TL-->>PA: ModelRetry 要求重交，每类每次运行一次（L227-L289）
            end
            TL-->>BL: 交付值，经 clean() 脱敏
        else 自定义工具
            BL->>TL: handler(args)，参数含 secret 占位符时拒绝执行
            TL-->>BL: 返回值脱敏，异常转成 ActionResult(error=...)
        end
    end

    Note over PA,RN: === Phase 5 — 结果组装（L1314-L1374） ===
    PA-->>RN: 返回或抛出异常
    alt 正常返回
        RN->>RN: status=completed
    else 超时、请求数上限、其他异常
        RN->>RN: status=timeout、max_steps 或 error
    end
    RN->>RN: 输出回退到 partial 或最后一段文本，usage_and_cost 结算，messages 脱敏
    RN-->>RN: AgentHistoryList
```

五个 Phase 各自的职责边界（每个 Phase 的逐子步骤展开见 3.4 节）：

| Phase | 归属 | 做什么 | 对应源码 |
|------|------|--------|---------|
| 1 请求前准备 | `BrowserLoop.before_model_request` | 裁剪旧截图；判断是否进入“交付轮”；交付轮限定工具选择 | `agent/loop.py` L431-L451、L1056-L1081、L1024-L1041 |
| 2 尝试前准备 | `BrowserLoop` → `LazyCompaction` / `Compaction` → `Recording` | 设置本次请求的超时；服务端或客户端压缩历史；开始计时。顺序即 capabilities 列表顺序 | L453-L462、L726-L737、L790-L807、L553-L555 |
| 3 模型请求 | `StreamedRequest` 包装 `Model` | 流式发出请求并组装响应；首事件超时与流中断检测；不可读条目的重发 | L592-L697 |
| 4 工具执行 | `BrowserLoop.wrap_tool_*` + 各工具 | 交付轮拦截；执行 cell；自定义工具脱敏；交付守卫 | L505-L546、L176-L210、L227-L424 |
| 5 结果组装 | `loop.run()`（框架先判定有无 output 返回） | 映射状态、回退输出、结算费用、脱敏并构造 `AgentHistoryList` | L1314-L1374 |

### 3.3 动作执行流程（`python` 工具）

```mermaid
sequenceDiagram
    participant TL as "python 工具"
    participant RP as "Repl"
    participant WK as "REPL worker"
    participant DM as "browser-harness daemon"
    participant CH as "浏览器"

    TL->>TL: 计算剩余时间 left，不足则直接返回 NO_TIME（L184-L186）
    TL->>RP: await repl.call("exec", code, timeout)（L192）
    RP->>RP: 取 asyncio.Lock，并行的 python 调用在此排队（L471-L473）
    opt worker 未启动、已退出，或换了事件循环
        RP->>WK: _start()：Popen，worker 回连并发送 token（L361-L451）
    end
    RP->>WK: 一行 JSON：op=exec、code、n=N（L553）
    WK->>WK: 重定向 stdout 与 stderr，_compile 改写末尾表达式（L1270-L1281）
    WK->>DM: helpers 与 cdp() 经 IPC
    DM->>CH: CDP 命令
    CH-->>DM: 结果与事件
    DM-->>WK: 返回值
    opt cell 中途调用 search()、downloads()、rotate_proxy()、report_issue()
        WK->>RP: 一行 JSON：type=search 等（L947-L958）
        RP-->>WK: value，或 error（L561-L575）
    end
    WK-->>RP: 一行 JSON：type=result，含 output、error、value、images、stats（L1322-L1335）
    RP->>RP: 只认带本次编号 n 的结果，迟到的旧结果不交给下一次调用（L576-L579）
    alt 超时或 worker 退出
        RP->>WK: close()：杀整棵进程树（L580-L592）
        RP-->>TL: RESTARTED 说明，error_type=CellTimeout 或 WorkerExited
    else 正常返回
        RP->>RP: after_cell（域名检查），脱敏 output、error、value（L492-L501）
        RP-->>TL: 结果字典
    end
    TL->>TL: 记录统计，base64 解码截图（L193-L209）
    TL-->>TL: 返回文本加截图，use_vision=False 时不带图（L207-L210）
```

动作执行的四个特点：

- **一次只跑一个 cell**：`Tool(python, sequential=True)`（`agent/loop.py` L1218）加上 `Repl` 内部的 `asyncio.Lock`（`repl/session.py` L473）。
- **输出走文件**：worker 把 cell 的 stdout/stderr 重定向到管道，由 `_pump` 线程边脱敏边写入 `workspace/.browser-use/cells/NNNN.txt`；回到模型的内容截断到 12,000 字符（`repl/worker.py` L1104-L1121、L1266-L1317；`repl/session.py` L42）。
- **失联自动重连**：`call()` 发现 `BrowserConnectionLost` 且配置了 `reattach` 时会重启 daemon；换成了另一台浏览器就重启 worker（`repl/session.py` L475-L491）。重连失败则置 `budget_hit='browser_gone'`，下一轮只交付（`agent/loop.py` L196-L197）。
- **交付也走 REPL**：`finish_from_repl` 用 `op='eval'` 让 worker 对表达式求值，所以模型可以直接交付已经算好的变量（`agent/loop.py` L337-L357）。

### 3.4 各 Phase 的详细展开

阶段三把 3.2 节的每个 Phase 拆成子步骤逐一展开。每个 Phase 有一份概述文档，概述里列出的每个子步骤各有一份详细文档，放在同名加“内部逻辑”的子目录里。

| Phase | 概述文档 | 子步骤数 | 详细文档目录 |
|------|---------|---------:|------------|
| 1 请求前准备 | [1-请求前准备](step内部流程/1-请求前准备.md) | 3 | `step内部流程/1-请求前准备内部逻辑/` |
| 2 尝试前准备 | [2-尝试前准备](step内部流程/2-尝试前准备.md) | 4 | `step内部流程/2-尝试前准备内部逻辑/` |
| 3 模型请求 | [3-模型请求](step内部流程/3-模型请求.md) | 3 | `step内部流程/3-模型请求内部逻辑/` |
| 4 工具执行 | [4-工具执行](step内部流程/4-工具执行.md) | 6 | `step内部流程/4-工具执行内部逻辑/` |
| 5 结果组装 | [5-结果组装](step内部流程/5-结果组装.md) | 4 | `step内部流程/5-结果组装内部逻辑/` |

## 4. 🔄 状态图

### 4.1 Agent 生命周期状态图

```mermaid
stateDiagram-v2
    state "已创建" as Created
    state "构建中" as Building
    state "预检" as Preflight
    state "启动浏览器" as BrowserStart
    state "运行中" as Running
    state "收尾" as ShuttingDown
    state "completed" as Completed
    state "timeout" as TimedOut
    state "max_steps" as MaxSteps
    state "error" as Errored

    [*] --> Created : "Agent(task, llm, browser, …)"
    Created --> Building : "run() 或 run_sync()"
    Building --> Errored : "缺 key，直接抛出"
    Building --> Preflight : "_build() 完成"
    Preflight --> Errored : "预检失败，_failed()"
    Preflight --> BrowserStart : "创建 workspace"
    BrowserStart --> Errored : "浏览器启动失败，_failed()"
    BrowserStart --> Running : "Session 创建，进入循环"
    Running --> Completed : "finish / finish_from_repl / 合格文本"
    Running --> TimedOut : "总时间用尽且未交付"
    Running --> MaxSteps : "超出 request_limit 且未交付"
    Running --> Errored : "其他异常"
    Running --> ShuttingDown : "CancelledError（task.cancel）"
    Completed --> ShuttingDown
    TimedOut --> ShuttingDown
    MaxSteps --> ShuttingDown
    Errored --> ShuttingDown
    ShuttingDown --> [*] : "关 REPL、停浏览器、judge、遥测"
```

说明：

- **没有 Paused / Stopped 状态**。`pause()`、`resume()`、`stop()` 在 1.0 中已移除（`agent/service.py` L182-L199），停止运行的唯一方式是取消 asyncio 任务。
- **到达 `max_steps` 或超时并不直接结束**。运行会先得到一个“交付轮”（3.2 的 Phase 1），交付成功仍然是 `completed`；只有什么都没交付时才是 `max_steps` 或 `timeout`，这时应读 `result.partial`（`agent/views.py` L85-L87）。
- **“缺 key”和“配置错误”不产生结果对象**，直接抛给调用方（`agent/service.py` L481-L483、L523-L524）；预检失败和浏览器启动失败则返回 `status='error'` 的结果（L507-L512、L525-L531、L662-L667）。

### 4.2 单步内状态转换

```mermaid
stateDiagram-v2
    state "请求前准备" as BeforeRequest
    state "尝试前准备" as Preparing
    state "请求中" as Requesting
    state "本次尝试失败" as AttemptFailed
    state "已收到响应" as Responded
    state "校验工具参数" as Validating
    state "执行工具" as Executing

    [*] --> BeforeRequest
    BeforeRequest --> Preparing : "before_model_request 返回"
    Preparing --> Requesting : "prepare_model_request 返回"
    Requesting --> AttemptFailed : "请求抛出异常"
    AttemptFailed --> Preparing : "RetryModelRequest，同一步再试一次"
    AttemptFailed --> BeforeRequest : "ModelRetry，开启新的请求步"
    AttemptFailed --> [*] : "其他错误向上抛出"
    Requesting --> Responded : "after_model_request"
    Responded --> Validating : "响应里有 tool_call"
    Validating --> Executing : "参数校验通过"
    Executing --> Responded : "工具结果写入历史"
    Validating --> Responded : "交付轮上的普通工具，直接返回 NOT_RUN"
    Responded --> [*] : "output 返回，或 request_limit 用尽"
```

### 4.3 交付轮状态机

1.0 没有计划系统（`enable_planning` 等选项已移除，见 `agent/service.py` L132-L134），取而代之、并且真正决定运行如何收尾的是“交付轮”状态机。它由 `Session` 上的三个标志表达：`finalizing`、`budget_hit`、`unforced`（`agent/loop.py` L138-L153）。

```mermaid
stateDiagram-v2
    state "正常轮" as Normal
    state "交付轮" as Finalizing
    state "不强制工具选择" as Unforced
    state "已交付" as Delivered

    [*] --> Normal
    Normal --> Finalizing : "run_step 达到 max_steps"
    Normal --> Finalizing : "到达交付点 delivery_at()"
    Normal --> Finalizing : "浏览器失联，budget_hit=browser_gone"
    Normal --> Finalizing : "结构化任务收到纯文本，或文本里写了 tool_call"
    Finalizing --> Delivered : "finish / finish_from_repl / 合格文本"
    Finalizing --> Unforced : "provider 拒绝强制的 tool_choice"
    Unforced --> Delivered : "不强制选择，再请求一次"
    Finalizing --> [*] : "仍未交付，status 为 timeout 或 max_steps"
```

| 触发条件 | 置位 | 位置 |
|---------|------|------|
| `ctx.run_step >= max_steps` | `budget_hit='max_steps'` | `agent/loop.py` L439-L440 |
| 运行时长到达 `delivery_at()` | `budget_hit='timeout'` | L441-L442 |
| 浏览器重连失败 | `budget_hit='browser_gone'`，下一次 `before_model_request` 时进入交付轮 | L196-L197、L443-L446 |
| 结构化任务收到纯文本，或文本含 `<tool_call>` | `finalizing=True`，抛 `ModelRetry` 要求重交 | L371-L379 |
| provider 拒绝强制工具选择 | `unforced=True`，`RetryModelRequest()` | L478-L484 |

`delivery_at()` 的取值是 `timeout - max(10% × timeout, min(30, 0.5 × timeout))`，即 1700 秒预算下的第 1530 秒（L158-L161）。

## 5. 🔍 关键子系统详解

### 5.1 🎨 LLM 交互层

**模型解析**（`llm/__init__.py` L568-L601）。`Agent._build()` 第一步调用 `resolve_model(self.llm)`：

| 输入 | 处理 |
|------|------|
| `None` | `ChatBrowserUse()`，默认模型 `bu-4.0`，走 Browser Use 网关（L30、L33） |
| `ChatBrowserUse` / `ChatOpenAI` / `ChatAnthropic` / `ChatGoogle` 实例 | 调用其 `pydantic_model()` 和 `model_settings()`（L586-L587） |
| Pydantic AI `Model` 实例 | 原样使用（L588-L589） |
| 模型字符串 | `infer_model(model_ref(llm))`（L590-L596） |
| 其他对象（如 LangChain 模型） | `TypeError`（L601） |

四个适配器类（`_Chat` 的子类，L96-L111）：`ChatBrowserUse`（L164-L282）、`ChatOpenAI`（L285-L355，按 `base_url` 分四条路径：网关、OpenRouter、官方 Responses、兼容 Chat）、`ChatAnthropic`（L358-L374）、`ChatGoogle`（L377-L394）。

**按模型种类装配**（`agent/loop.py` L1084-L1091、L1158-L1207）。`build_agent()` 用 `model_kind()` 把模型分成三类，各自的设置与 capabilities 不同：

| 种类 | 判定 | 设置要点 | capabilities |
|------|------|---------|-------------|
| `responses` | `OpenAIResponsesModel`（网关、api.openai.com） | `openai_store=False`、reasoning 摘要、`max_tokens` | `BrowserLoop`、`LazyCompaction`、`StreamResponses`、`Compaction(overflow_only=True)`、`Recording` |
| `chat` | `OpenAIChatModel`（DeepSeek、vLLM、Ollama 等） | 不发 OpenAI 专有参数 | `BrowserLoop`、`Compaction`、`Recording` |
| `other` | Anthropic、Google 等 | 统一的 `thinking` 设置；Google 加 `max_retries=2` | `BrowserLoop`、`Compaction`、`Recording` |

**请求与超时**。Responses 类请求一律流式发出，由 `StreamedRequest` 组装成一个普通响应（L592-L660）。单次请求的上限是 300 秒；流式请求在收到首事件后放宽到 930 秒；两者都不会越过交付点（`MODEL_TIMEOUT_S`、`STREAM_TIMEOUT_S`，L112、L117、L709-L717）。

**预检**。首次运行时在浏览器启动前做一次：网关上是 `GET {base_url}/models`，其他 provider 是 `provider_preflight()`（`agent/service.py` L501-L513；`llm/__init__.py` L250-L282、L474-L526）。

### 5.2 🎨 动作执行层

动作执行只有一条链：`python` 工具 → `Repl.call()` → worker。worker 的命名空间由两部分组成（`repl/worker.py` L495-L939、L1242-L1252）：

| 来源 | 名称 |
|------|------|
| browser-harness helper（`from browser_harness.helpers import *`） | `new_tab`、`goto_url`、`js`、`cdp`、`click_at_xy`、`type_text`、`press_key`、`wait_for_element`、`upload_file` 等 |
| browser-use 注入 | `screenshot`、`show_image`、`checkpoint`、`type_secret`、`secret_names`、`solve_captcha`、`http_get`、`wait_for_network_idle`、`page_info`、`report_issue` |
| 按开关注入 | `bu`（ultrafast 模式的可访问性树 helper，`ax.py`）、`search`、`downloads`、`rotate_proxy` |

与 0.x 的 `multi_act()` 相比，有三处本质变化：

- **不再有“动作列表”**。一次 `python` 调用就是一个 cell，模型可以在里面做任意多步操作；并行的多个 `python` 调用串行执行。
- **不再有页面变化检测和 `terminates_sequence`**。模型在同一个 cell 里自己观察结果；系统提示词要求“每次变更后验证实际结果”（`agent/prompt.py` L22）。
- **异常不会中断运行**。cell 里的异常被 worker 捕获，作为 `error` 文本回传给模型（`repl/worker.py` L1286-L1292）；`SystemExit` 和 `KeyboardInterrupt` 被忽略，REPL 继续运行。

### 5.3 🎨 消息管理

1.0 没有逐步拼装状态消息的 `MessageManager`。消息历史由 Pydantic AI 维护，browser-use 在三个位置改写它：

| 机制 | 触发 | 做法 | 位置 |
|------|------|------|------|
| 图片裁剪 | 带图的工具结果超过 20 个 | 只保留最近 2 个的图片，其余替换成 `[older screenshot removed]`；无变化时返回 `None`，保持缓存前缀逐字节不变 | `agent/loop.py` L87-L88、L1056-L1081 |
| 服务端压缩 | Responses 类模型，且上一次请求的输入 token 超过阈值 | 在请求设置里带 `openai_context_management` | L720-L737 |
| 客户端压缩 | 字符数超过 `max_chars` 的 75%，或 token 超过窗口的 65% | 用同一模型生成摘要，保留最近两组响应，证据脱敏后归档到 `workspace/.browser-use/context/` | L773-L834、L977-L1021 |
| 动态指令 | 每次请求 | 注入 workspace 路径；有 secret 时追加 secret 提示 | L1231-L1238 |
| 脱敏 | 结果返回前 | 把 `output`、`error`、`text` 以及各消息 part 里的 secret 替换成 `<secret:name>` | L1331、L1355-L1357、L1370-L1373 |

系统提示词分两段：静态的 `SYSTEM_PROMPT`（`agent/prompt.py` L5-L42，ultrafast 模式追加 `AX_PROMPT`），加上构建时拼接的 `instructions`（云/本地/验证码/搜索/域名规则/用户扩展，`agent/service.py` L414-L430）。

后续任务（`add_new_task()` 之后的 `run()`）会带着 `_history` 和 `_compacted` 继续同一段对话（`agent/service.py` L553-L557、L568-L580）。

### 5.4 🎯 预算与交付守卫（取代 0.x 的循环检测）

| 限制 | 默认值 | 超限后的行为 | 位置 |
|------|--------|-------------|------|
| 步数 | `max_steps=100` | 最后一个请求变成交付轮；再超则 `status='max_steps'` | `agent/service.py` L452；`agent/loop.py` L439-L446、L1336 |
| 总时间 | `timeout=1700` 秒 | `status='timeout'` | `agent/loop.py` L1330、L1334 |
| 交付点 | 预算的 90% | 强制进入交付轮 | L158-L161、L441-L442 |
| 单个 cell | 120 秒，ultrafast 再加 10 秒 | 剩余时间不足直接返回 `[NO_TIME]`；超时则杀掉 worker | L135、L184-L192 |
| 单次模型请求 | 300 秒；流式 930 秒 | 转成 `ModelRetry` | L112、L117、L474-L477 |
| provider 瞬时错误 | 每次运行重试一次 | `RetryModelRequest`，等待不超过 60 秒 | L464-L503 |
| 交付修复 | 每次运行一次 | `ModelRetry` 并附上修复说明 | L94-L98、L227-L289、L365-L388 |
| 上下文溢出 | 每个请求步一次 | 强制压缩后重发 | L828-L834 |
| 失败次数、token、费用 | 无上限 | 由 `max_steps` 和 `timeout` 兜底 | `agent/service.py` L107、L167；`agent/loop.py` L1227 |

四个交付守卫，全部是“抛 `ModelRetry` 让模型重做”，不会让运行失败：

| 守卫 | 规则 | 位置 |
|------|------|------|
| `check_split_delivery` | 交付调用不能和其他交付调用、或排在它后面的工具调用出现在同一个响应里；Pydantic AI 会以第一个为准 | `agent/loop.py` L227-L250 |
| `check_delivery` | 交付值不能是空占位；引用的文件必须真实存在于 workspace | L253-L289 |
| `on_text` | 文本里出现 `<tool_call>` 标记，或结构化任务用纯文本回答，都退回重交 | L365-L388 |
| 交付轮的工具限制 | `finalizing` 时普通工具不再执行，返回 `NOT_RUN` | L122、L505-L526 |

**部分结果**：模型可以在 cell 里调用 `checkpoint(filename, value, partial=True)`，worker 把它写到 `partial.json`（`repl/worker.py` L743-L752）。运行没有正常交付时，`output` 依次回退到这个 partial、再到模型的最后一段文本（`agent/loop.py` L1351-L1355）。

### 5.5 🎨 浏览器后端与域名护栏

`Browser._start()`（`browser/browser.py` L918-L1017）按配置分派到三种后端：

| 后端 | 触发条件 | 做法 |
|------|---------|------|
| 云浏览器 | `Browser()`，默认 | `POST /api/v4/browsers` 创建，拿到 CDP 地址（L1019-L1036） |
| 自启动的本地浏览器 | `Browser('chromium')`，或 `'chrome'` 带 `profile` | `LocalBrowser().start()` 用 `Popen` 启动（`browser/local.py` L444-L451） |
| 已打开的 Chrome | `Browser('chrome')` | 共用默认 daemon，需要用户在 Chrome 里允许远程调试（L922-L944） |

前两种和 `cdp_url` 会各自起一个专属 daemon：`admin.ensure_daemon(name, env={'BU_CDP_WS': ws, …})`（L983-L984、L894-L900）。

域名限制由 `DomainRules`（`domains.py` L198-L278）和 `Guard`（L281-L439）实现：`Guard` 用一条独立的 WebSocket 连接开启 `Fetch.enable`，拦截主框架的文档请求。源码明确写它是“对齐模型的护栏，不是沙箱”（L16-L19）。设置了域名规则时，`Repl` 会在每个 cell 之后调用 `Browser.after_cell()`，把被拦截的通知追加到输出里（`repl/session.py` L492-L500；`browser/browser.py` L1080-L1091）。

### 5.6 🎨 Judge 评估

运行结束后，`_judge()` 用同一个模型给结果打分（`agent/service.py` L632-L660）。条件是 `judge=True`、结果里有步骤、且循环已构建。它先尝试 `judge_cached`——把评判当作原对话的又一轮，复用原来的消息和工具定义以命中提示缓存；失败再回退到独立的 `judge_run`（`agent/judge.py` L219-L270、L143-L197）。输出是 `Judgement`（L69-L87）：`success`、`failure_reason`、`description`、`prompt_injection_detected`、`bot_block_or_captcha_detected`、`gotchas`。评判的 token 和费用计入 `result.usage` 与 `result.cost_usd`。judge 失败只记日志，`result.judgement` 保持 `None`。

### 5.7 🎨 遥测

`RunRecorder`（`telemetry/recorder.py` L107-L322）由 `Recording` 和各个钩子逐步记录：每次模型请求的尝试、每个 cell、每次重试的原因、每个阶段的耗时。`RunStats`（`telemetry/stats.py` L558-L623）统计 cell 数、helper 与 CDP 方法的使用次数、访问的域名等。运行结束时 `Agent._capture()` 把它们组装成 `agent_event`，交给后台线程发送到 PostHog（`agent/service.py` L620-L630；`telemetry/service.py` L310-L339）。`ANONYMIZED_TELEMETRY=false` 可以关闭。

### 5.8 ❌ 循环检测与计划系统

1.0 没有这两个子系统。`loop_detection_window`、`loop_detection_enabled`、`enable_planning`、`planning_*` 都在 `REMOVED` 字典里，传了会抛 `TypeError`（`agent/service.py` L132-L134、L140-L141）；`max_failures` 只告警并忽略（L107、L167）。它们的职责被“预算 + 交付轮”和“模型在代码里自己观察结果”取代。

## 6. ⚠️ 错误处理策略

| 异常或情形 | 处理方式 | 位置 |
|-----------|---------|------|
| 未知的 0.x 参数 | 构造时抛 `TypeError`，点名该参数并给出 1.0 的写法 | `agent/service.py` L210-L218、L275-L276 |
| `MissingAPIKeyError` | 记一条遥测后原样抛出，此时还没有浏览器 | L481-L483、L523-L524 |
| `BrowserConfigError` | 原样抛出 | L523-L524 |
| 模型预检失败 | 返回 `status='error'` 的结果，`steps=0` | L507-L512、L662-L667 |
| 浏览器启动时的其他异常 | 同上，`finally` 里停掉已创建的浏览器 | L525-L531 |
| `ModelRequestTimeout` | 抛 `ModelRetry`，开启新的请求步；交付点已到则直接进入交付轮 | `agent/loop.py` L474-L477 |
| provider 拒绝强制的 `tool_choice` | 置 `unforced=True`，`RetryModelRequest()` | L478-L484 |
| provider 瞬时错误（限流、过载、5xx、断连） | 每次运行重试一次，按 Retry-After 等待，至多 60 秒；SDK 已经重试过的不再重试 | L464-L503 |
| 上下文窗口超限 | 标记 `overflowed_step`，强制压缩后 `RetryModelRequest()`；同一请求步第二次则结束 | L828-L834 |
| 流在终止事件前断开 | 抛 `ModelConnectionError(in_stream=True)`，按瞬时错误处理 | L656-L659 |
| 压缩项无法读取（400） | 去掉该条目后重发请求 | L604-L627 |
| 压缩本身失败 | 记告警，用完整历史继续本次请求，下次再试 | L796-L802 |
| 交付不合规（拆分交付、空占位、文件不存在、文本里的 tool_call） | 抛 `ModelRetry`，每次运行修复一次 | L227-L289、L365-L388 |
| `finish_from_repl` 的表达式报错或不符合 schema | 抛 `ModelRetry` | L339-L354 |
| 自定义工具抛异常 | 不中断，返回 `ActionResult(error='Type: message')` 给模型 | L512-L518 |
| cell 里的异常 | worker 捕获，作为 `error` 文本回传；`SystemExit`、`KeyboardInterrupt` 被忽略 | `repl/worker.py` L1286-L1292 |
| cell 超时、worker 退出 | 杀整棵进程树，返回 `RESTARTED` 说明，`error_type` 为 `CellTimeout` 或 `WorkerExited` | `repl/session.py` L580-L592 |
| `BrowserConnectionLost` | 调用 `reattach` 重启 daemon；失败则 `browser_gone`，下一轮只交付 | `repl/session.py` L475-L491；`agent/loop.py` L196-L197 |
| 运行总时间用尽 | `status='timeout'` | `agent/loop.py` L1339-L1342 |
| 某个工具自身的超时 | `status='error'`，不误判为总预算 | L1343-L1345 |
| `UsageLimitExceeded` | `status='max_steps'` | L1346-L1348 |
| 其他 `Exception` | `status='error'`，`error` 是一行可读说明 | L1346-L1349 |
| `CancelledError`、`KeyboardInterrupt` | 向上抛出；`Repl._call` 先关掉 worker 再重抛 | `agent/service.py` L587-L590；`repl/session.py` L593-L595 |
| judge 失败 | 只记日志，`result.judgement` 为 `None` | `agent/service.py` L634-L635 |

循环层的 `run()` 对外的承诺是“agent 或 provider 的失败不会抛出”（`agent/loop.py` L1322 的 docstring `Never raises for agent/provider failures`），只有取消类异常例外。

**终止条件**：

1. 任一 output 返回——`finish`、`finish_from_repl` 或合格的文本，`status='completed'`。
2. 总时间预算用尽且没有交付，`status='timeout'`。
3. 超出 `request_limit` 且没有交付，`status='max_steps'`。
4. 其他 `Exception`，`status='error'`。
5. asyncio 任务被取消，抛出 `CancelledError`。

## 7. 🏗️ 初始化流程

```
import browser_use                                   (browser_use/__init__.py L8-L20)
  ├── 设 PYDANTIC_AI_NO_BANNER=1                       (L11)
  ├── setup_logging()，可用 BROWSER_USE_SETUP_LOGGING=false 关闭   (L13-L16)
  └── 安装 0.x 模块路径的导入报错钩子                     (L18-L20)

Agent.__init__(task, llm, browser, tools, …)          (agent/service.py L244-L349)
  ├── 吸收 0.x 别名：use_judge → judge，ground_truth → judge_context   (L266-L268)
  ├── use_vision：只有 False 生效                                       (L269-L270)
  ├── IGNORED 里的 0.x 参数：告警并忽略                                  (L271-L274)
  ├── 其余未知参数：TypeError                                           (L275-L276)
  ├── 校验 task、web_search、highlight_actions、judge、judge_context、max_context_chars   (L277-L287)
  ├── DEFAULT_LLM 只告警；校验 reasoning 取值                            (L288-L291)
  ├── browser = browser or browser_session or Browser()                 (L292-L296)
  ├── tools = tools or controller                                        (L297-L299)
  ├── 校验 sensitive_data，过短的值告警                                   (L300-L310)
  ├── self.task、llm=as_chat_model(llm)、browser、tools                  (L311)
  ├── mode：bu-fast、bu-ultrafast 默认 ultrafast，其余 default            (L313-L315)
  ├── 预先校验 output_model_schema 能生成 JSON schema                     (L316-L323)
  └── 赋值其余属性：_workspace、_agent=None、_repl=None、_history=None …   (L324-L349)

首次 run() 时才做的惰性初始化
  └── Agent._build()                                    (L380-L435)
      ├── resolve_model(self.llm)                         (L381)
      ├── 记录 _model_ref；生产网关的 key 共享给 Browser    (L382-L398)
      ├── _web_search()                                   (L400)
      └── build_agent(model, output_type, instructions, …)  (L410-L435)
          └── loop.build_agent()                          (agent/loop.py L1137-L1240)
              ├── model_kind(model)：选设置与 capabilities   (L1155-L1207)
              ├── Pydantic AI Agent(tools=[python, *tools], output_type=_outputs(...), capabilities=…)   (L1209-L1229)
              └── 动态 instructions：workspace 路径与 secrets 提示   (L1231-L1238)

运行期才创建的对象
  ├── workspace：首次访问时 tempfile.mkdtemp              (agent/service.py L352-L358)
  ├── Session：每次 run() 一份                            (L555-L557)
  ├── Repl：没有或 env 变化时新建                         (L532-L552)
  └── REPL worker：首次 repl.call() 时 Popen              (repl/session.py L547-L549、L361-L451)
```

构造函数里只做校验和赋值，不连接任何外部资源：默认的 `Browser()` 对象在 L294 创建但不启动，模型解析推迟到首次 `run()`。

## 8. 🎮 控制流 — 暂停/恢复/停止

1.0 **没有暂停和恢复**。`pause`、`resume`、`stop`、`step`、`take_step` 都在 `REMOVED_METHODS` 里（`agent/service.py` L182-L199），访问 `agent.pause()` 会抛 `AttributeError`，并提示 1.0 的做法（`_CANCEL`，L76-L79）：`task = asyncio.create_task(agent.run())`，之后 `task.cancel()`。

```
                      调用方
                        │
      ┌─────────────────┼──────────────────────────┐
      │                 │                          │
  task.cancel()     agent.close()              进程退出 / SIGTERM
      │                 │                          │
      ▼                 ▼                          ▼
 CancelledError     close() 或 close_sync()   kill_workers()
      │                 │                      _stop_all()
      │           ┌─────┴─────┐              (atexit 注册；Windows 上
      │           │           │               SIGTERM 处理器不会触发)
      │      keep_alive?     否                   │
      │           │           │                    ▼
      │          是           ▼               杀掉所有 worker、
      │           │      _shutdown()          停掉所有浏览器
      │           │           │
      │           ▼      ┌────┴─────────────┐
      │     只关 REPL     │                  │
      │     浏览器留给     ▼                  ▼
      │     下一次 run()  repl.close()   browser.stop(
      │                   │               downloads_dir=…)
      │                   ▼
      │             杀 worker 及其
      │             子进程树
      ▼
 Repl._call 捕获 CancelledError
      │  └─▶ repl.close() 后重新抛出          (repl/session.py L593-L595)
      ▼
 Agent._run 的 except BaseException 记下 error_type 后重抛   (agent/service.py L587-L590)
      ▼
 finally：非 keep_alive 时 _shutdown()                        (L597-L598)
      │
      ▼
 judge 与遥测 _capture(cancelled) 仍会执行                     (L616-L630)
```

- **取消是唯一的“停止”**。取消后 `run()` 抛出 `CancelledError`，不返回结果；浏览器照常停止。
- **想要部分结果而不是异常**，用预算把运行框住：`run(timeout=…, max_steps=…)`，然后读 `result.partial`。
- **`keep_alive=True`** 时 `run()` 结束和 `close()` 都不停浏览器，只关 REPL，浏览器留给下一次 `run()`（L597-L608、L716-L721）。
- **三道兜底保证 worker 不会比父进程活得久**：`Repl` 被 GC 回收时的 `weakref.finalize`（`repl/session.py` L340、L420-L421）、`atexit` 的 `kill_workers()`（L254-L258、L422-L424）、worker 自己的 `_watch_parent` 线程（`repl/worker.py` L1176-L1195）。Windows 上额外用 `KILL_ON_JOB_CLOSE` 的 Job Object（`repl/session.py` L261-L301）。

## 9. 📊 关键数据流

```
 任务文本 (str)
   │  redact()：把 secret 换成它的名字
   ▼
 ┌───────────────────────────────────────────────────────┐
 │ Pydantic AI 运行图 —— 每个请求步重复一次                  │
 │   deps = Session                                        │
 │   before_model_request                                  │
 │     └─▶ prepare_model_request（每次尝试）                 │
 │           └─▶ 模型请求 ──▶ ModelResponse                 │
 └──────────────┬────────────────────────┬────────────────┘
                │                        │
        文本回答 │                        │ tool_call
                ▼                        ▼
     ┌──────────────────┐     ┌───────────────────────────┐
     │ on_text()        │     │ python                     │
     │ 合格则直接作为结果 │     │ finish / finish_from_repl  │
     └────────┬─────────┘     │ 自定义工具                  │
              │               └──────┬──────────────┬──────┘
              │                      │              │
              │           ┌──────────┘              └───────────┐
              │           ▼                                     ▼
              │   ┌─────────────────┐               ┌─────────────────────┐
              │   │ Repl.call()     │               │ 交付守卫              │
              │   │ JSON 行协议      │               │ check_*() + clean()  │
              │   └────────┬────────┘               └──────────┬──────────┘
              │            ▼                                   │
              │   ┌─────────────────┐   helpers / cdp()         │
              │   │ REPL worker     │───────────┐               │
              │   │ 执行 cell        │           │               │
              │   └────────┬────────┘           ▼               │
              │            │          ┌──────────────────┐     │
              │            │          │ browser-harness  │     │
              │            │          │ daemon           │     │
              │            │          └────────┬─────────┘     │
              │            │                   │ CDP WebSocket │
              │            │                   ▼               │
              │            │              ┌─────────┐          │
              │            │              │ 浏览器   │          │
              │            │              └─────────┘          │
              │            ▼                                   │
              │   cells/NNNN.txt（已脱敏，至多 12000 字符）        │
              │   截图，至多 4 张                                 │
              │            │                                   │
              └──────┬─────┴───────────────┬───────────────────┘
                     ▼                     ▼
           工具结果写回消息历史        交付值写入 output
                     │                     │
                     ▼                     ▼
              下一个请求步          AgentHistoryList
                                   status / text / output
                                   usage / cost_usd
                                   partial / judgement / messages
```

一次运行里被反复转换的几份数据：

| 数据 | 产生 | 变换 | 落点 |
|------|------|------|------|
| 任务文本 | 调用方 | `redact()` 替换 secret | 第一条 `ModelRequest` |
| `code`（模型写的 Python） | `ModelResponse` 的 `tool_call` | 作为一行 JSON 发给 worker | `cells/NNNN.txt` 的内容来源 |
| cell 输出 | worker 的 stdout/stderr 与末尾表达式 | `_pump` 边写边脱敏；`clip()` 截断 | `cells/NNNN.txt`，再回到工具结果 |
| 截图 | `screenshot()` 或 `Page.captureScreenshot` | 缩到 2048 像素以内、转 JPEG | `.browser-use/screenshots/`，并作为原生图片进工具结果 |
| 消息历史 | Pydantic AI | 裁剪图片、压缩、脱敏各 part | `result.messages` |
| 交付值 | `finish` / `finish_from_repl` / 文本 | `clean()` 逐字段脱敏 | `result.output` 与 `result.text` |
| 运行统计 | 各个钩子 | `RunRecorder` + `RunStats` | 遥测的 `agent_event` |

## 10. 📝 总结

| 对象 | 触发条件 | 目的 | 核心机制 |
|------|---------|------|---------|
| `Agent.__init__()` | 构造 | 校验与赋值 | 0.x 参数映射；默认 `Browser()`；惰性，不连外部资源 |
| `Agent._build()` | 首次 `run()` | 解析模型、装配循环 | `resolve_model()` + `build_agent()` |
| `Agent._run()` | `run()` / `run_sync()` | 一次运行的生命周期 | 预检 → 起浏览器 → 建 Repl/Session → 循环 → 收尾 |
| `BrowserLoop.before_model_request` | 每个请求步 | 预算与交付轮 | 裁剪图片；`max_steps` / 交付点；限定 `tool_choice` |
| `BrowserLoop.prepare_model_request` | 每次尝试 | 请求超时 | `_deadlines()` |
| `BrowserLoop.on_model_request_error` | 请求失败 | 恢复 | 超时转 `ModelRetry`；瞬时错误重试一次；拒绝强制选择则改为不强制 |
| `BrowserLoop.wrap_tool_*` | 工具调用 | 交付轮限制与脱敏 | 普通工具返回 `NOT_RUN`；自定义工具结果脱敏；异常转 `ActionResult(error)` |
| `python()` | 模型请求执行代码 | 动作执行 | `Repl.call('exec')` → worker → daemon → 浏览器 |
| `finish()` / `finish_from_repl()` / `on_text()` | 模型交付结果 | 结束运行 | 交付守卫 + `clean()` |
| `Compaction` / `LazyCompaction` | 历史过长 | 控制上下文 | 客户端摘要 / 服务端压缩；溢出后强制压缩 |
| `Repl.call()` / `_call()` | 每个 cell | 进程间调用 | 锁、超时、代答、脱敏、超时后杀进程树 |
| `Agent._judge()` | 运行结束 | 评估结果 | 同一模型，优先走缓存路径 |
| `Agent._shutdown()` | `run()` 的 `finally` | 收尾 | 先关 REPL，再停浏览器 |

📂 相关文件：`agent/service.py`、`agent/loop.py`、`agent/views.py`、`agent/judge.py`、`agent/prompt.py`、`repl/session.py`、`repl/worker.py`、`browser/browser.py`、`llm/__init__.py`、`tools.py`、`domains.py`、`telemetry/recorder.py`。

🔗 同一仓库的概览级分析见 `out/架构分析.md`、`out/运行机制分析.md`，可交互的架构图见 `.archify/architecture-browser-use-20261127-080457/browser-use-architecture.html`。
