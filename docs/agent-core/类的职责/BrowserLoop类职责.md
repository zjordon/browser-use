# `BrowserLoop` 类职责分析

> 源码位置: `browser_use/agent/loop.py` 第 427-546 行

---

## 📋 **类作用**

`BrowserLoop` 是 browser-use 挂在 Pydantic AI 上的第一个 capability，也是 1.0 里“循环控制”的实际所在。它不实现循环，只在循环的几个关键节点上介入，做四件事：

1. **控制上下文**: 裁剪旧截图（`before_model_request`）。
2. **预算与交付**: 判断是否进入交付轮，并在交付轮限制工具选择（`before_model_request`、`prepare_model_request`）。
3. **请求超时与恢复**: 给每次模型请求设上限，处理超时、provider 瞬时错误、拒绝强制工具选择（`prepare_model_request`、`on_model_request_error`）。
4. **工具调用的拦截**: 交付轮不执行普通工具；自定义工具的结果脱敏、异常转成返回值（`wrap_tool_validate`、`wrap_tool_execute`、`on_tool_execute_error`）。

类本身**没有状态**，全部状态都在 `ctx.deps`（`Session`）上。

---

## 🏗️ **类定义**

```mermaid
classDiagram
    direction TB

    class BrowserLoop {
        +before_model_request(ctx, request_context) ModelRequestContext
        +prepare_model_request(ctx, request_context) ModelRequestContext
        +on_model_request_error(ctx, request_context, error) None
        +wrap_tool_validate(ctx, call, tool_def, args, handler) Any
        +on_tool_execute_error(ctx, call, tool_def, args, error) Any
        +wrap_tool_execute(ctx, call, tool_def, args, handler) Any
    }

    BrowserLoop ..> Session : 通过 ctx.deps 读写
    BrowserLoop ..> RunRecorder : rec.retry / rec.delivery
    BrowserLoop ..> ActionResult : 自定义工具出错时的返回值
```

### 属性

| 属性 | 类型 | 访问 | 说明 | 行号 |
|------|------|------|------|------|
| （无实例属性） | — | — | 状态全部保存在 `Session` 上；类继承 `AbstractCapability[Session]` | L427 |

### 方法

| 方法 | 参数 | 返回值 | 说明 | 行号 |
|------|------|--------|------|------|
| `before_model_request` | `ctx: RunContext[Session], request_context: ModelRequestContext` | `ModelRequestContext` | 每个请求步一次：同步消息、裁剪图片、判断交付轮、限定工具选择 | L431-L451 |
| `prepare_model_request` | `ctx, request_context` | `ModelRequestContext` | 每次尝试一次：记录请求参数、设置单次请求超时 | L453-L462 |
| `on_model_request_error` | `ctx, *, request_context, error: Exception` | `None` | 请求失败时：超时转 `ModelRetry`、拒绝强制选择则改为不强制、瞬时错误重试一次 | L464-L503 |
| `wrap_tool_validate` | `ctx, *, call, tool_def, args, handler` | `Any` | 交付轮上的普通工具跳过参数校验 | L505-L510 |
| `on_tool_execute_error` | `ctx, *, call, tool_def, args, error: Exception` | `Any` | 自定义工具抛异常时，转成 `ActionResult(error=...)` | L512-L518 |
| `wrap_tool_execute` | `ctx, *, call, tool_def, args, handler` | `Any` | 交付轮拒绝执行普通工具；自定义工具的结果与重试消息脱敏 | L520-L546 |

---

## 🔍 **核心方法详解**

### `before_model_request()`（第 431-451 行）

**作用**: 每个请求步开始前执行一次，决定这一步是不是“交付轮”。

**逻辑流程：**
```
s.messages = ctx.messages
  │
  ▼
_prune_images(ctx.messages)：带图的工具结果超过 20 个时只留最近 2 个的图片
  │  有变化 ──▶ 同时替换 ctx.messages 与 request_context.messages
  ▼
尚未处于交付轮？
  ├── run_step >= max_steps ──────────▶ budget_hit = 'max_steps'
  ├── 已运行时长 >= delivery_at() ───▶ budget_hit = 'timeout'
  └── budget_hit 已被置位（browser_gone）
          │
          ▼
      finalizing = True；rec.delivery()；ctx.enqueue(DELIVER_NOW)
  │
  ▼
处于交付轮 ──▶ tool_choice = UNFORCED（模型拒绝过强制）或 delivery_tool_choice(model, settings)
  │
  ▼
返回 request_context
```

**关键代码：**
```python
        if not s.finalizing:
            if ctx.run_step >= s.max_steps:  # 0.x: the last step is the forced done
                s.budget_hit = 'max_steps'
            elif time.monotonic() - s.started >= s.delivery_at():
                s.budget_hit = 'timeout'
            if s.budget_hit:
                s.finalizing = True
                s.rec.delivery()
                ctx.enqueue(DELIVER_NOW)
```

**设计要点：**
- **三选一的触发条件**。`max_steps` 和 `timeout` 互斥地写入 `budget_hit`；`browser_gone` 由 `python` 工具提前写入（L196-L197），在这里被 `if s.budget_hit:` 接住。
- **`ctx.enqueue(DELIVER_NOW)`** 把“预算将尽，立即交付”的提示同时写进本次请求和对话历史（框架行为）。
- **图片裁剪只在有变化时替换**。`_prune_images()` 无变化时返回 `None`，历史与 provider 的缓存前缀保持逐字节一致（L1056-L1058）。

---

### `prepare_model_request()`（第 453-462 行）

**作用**: 每次尝试之前执行，为这一次请求设置超时。

**逻辑流程：**
```
s.request_params = request_context.model_request_parameters
  │
  ▼
_deadlines(s, settings, model, MODEL_TIMEOUT_S)
  │  request_timeout = min(已有值或 300 秒, 剩余时间)
  │  Responses 模型另有 first_event_timeout
  ▼
交付轮且模型拒绝过强制 ──▶ tool_choice = UNFORCED
  │
  ▼
写回 request_context.model_settings 并返回
```

**关键代码：**
```python
        ctx.deps.request_params = request_context.model_request_parameters
        settings: dict[str, Any] = dict(request_context.model_settings or {})
        _deadlines(ctx.deps, settings, request_context.model, MODEL_TIMEOUT_S)
```

**设计要点：**
- **超时按尝试计算**。docstring 解释了原因：按 provider 的 Retry-After 睡眠后重试时，之前算出的截止时间会让请求越过交付点（L454-L455）。
- **保存请求参数**是为了 judge：评判时重发同样的工具定义，以命中提示缓存（`Session.request_params` 的注释，L154）。

---

### `on_model_request_error()`（第 464-503 行）

**作用**: 模型请求失败后的恢复策略，按错误类型分四条路。

**逻辑流程：**
```
error 是 ModelRequestTimeout？
  └── 是 ──▶ rec.retry('model_timeout')；抛 ModelRetry（新的请求步）
  │
交付轮、未改为不强制、error 是 ModelRequestRejectedError 且提到 tool_choice？
  └── 是 ──▶ unforced = True；抛 RetryModelRequest（同一步重试）
  │
本运行的瞬时错误重试额度已用，或 error 不是 ModelAPIError？
  └── 是 ──▶ 原样抛出
  │
transient（限流、过载、5xx、断连，或 HTTP 200 里的瞬时失败码）
且 SDK 没有自己重试过？
  └── 否 ──▶ 原样抛出
  └── 是 ──▶ provider_retried = True；按 retry_after 等待（至多 60 秒、不越过交付点）；
             抛 RetryModelRequest()
```

**关键代码：**
```python
        if isinstance(error, ModelRequestTimeout):  # a new request step: the delivery turn when its time has come
            s.rec.retry('model_timeout')
            logger.warning(f'{error.model_name}: no answer within {error.timeout:.1f} s; asking again')
            raise ModelRetry(f'The model request got no answer within {error.timeout:.1f} s.')
```

```python
        s.provider_retried = True
        s.rec.retry('provider_transient')
        delay = min(error.retry_after or 0, 60, max(s.time_left(), 0))  # a wait never runs into the delivery turn
```

**设计要点：**
- **只重试推理**。docstring 强调：失败的请求没有返回任何工具调用，重发同一个请求是安全的；SDK 已重试过的不重复重试（L465-L472）。
- **`ModelRetry` 与 `RetryModelRequest` 语义不同**。前者让模型看到一个重试提示并开启新的请求步；后者同一步再试一次，模型看不到提示、`usage.requests` 只计一次（框架行为）。
- **HTTP 200 里的失败也算瞬时错误**：Responses 的 `status=failed`、流中途断开，SDK 都不会重试（`_cut_after_response`，L581-L589）。

---

### `wrap_tool_validate()`（第 505-510 行）

**作用**: 交付轮上的普通工具不执行，所以连参数校验也跳过。

**逻辑流程：**
```
处于交付轮，且 tool_def.kind == 'function'
  ├── 是 ──▶ 直接返回未校验的 args
  └── 否 ──▶ return await handler(args)
```

**关键代码：**
```python
        if ctx.deps.finalizing and tool_def.kind == 'function':
            return args
        return await handler(args)
```

**设计要点：**
- **省一次重试轮**。如果照常校验，被拒绝的调用会让模型再请求一轮，而不是直接拿到“交付轮不执行”的拒绝（docstring，L506-L507）。

---

### `on_tool_execute_error()`（第 512-518 行）

**作用**: 自定义工具抛了异常时，把异常变成给模型看的返回值。

**逻辑流程：**
```
工具是 python，或不是 function 工具，或异常是 RemovedField？
  ├── 是 ──▶ 原样抛出
  └── 否 ──▶ rec.retry('custom_tool')
             return ActionResult(error='异常类名: 消息')
```

**关键代码：**
```python
        if call.tool_name == 'python' or tool_def.kind != 'function' or isinstance(error, RemovedField):
            raise error
        ctx.deps.rec.retry('custom_tool')
        return ActionResult(error=f'{type(error).__name__}: {error}')
```

**设计要点：**
- **延续 0.x 的行为**：失败的动作让模型看到 `ActionResult(error=...)` 并自行恢复，运行不会因此结束（docstring，L513-L514）。
- **控制流异常不会到这里**。`ModelRetry` 与 Pydantic AI 自己的控制流在更早的环节就被处理了（docstring，L514）。

---

### `wrap_tool_execute()`（第 520-546 行）

**作用**: 工具执行的统一包装：交付轮拒绝普通工具，自定义工具的结果与重试消息先脱敏再交给模型。

**逻辑流程：**
```
处于交付轮，且是 function 工具
  └── 是 ──▶ return NOT_RUN
  │
工具是 python，或不是 function 工具
  └── 是 ──▶ return await handler(args)（worker 一侧已经脱敏）
  │
没有配置 secret
  └── return _sendable(await handler(args))
  │
参数里出现了 secret 占位符 <secret:name>
  └── 是 ──▶ 不执行，返回 ActionResult(error=...)，提示改用 type_secret()
  │
执行 handler(args)
  ├── ToolRetryError ──▶ 脱敏重试消息后重抛
  └── 结果 ──▶ 脱敏；有变化才返回脱敏后的值
```

**关键代码：**
```python
        if ctx.deps.finalizing and tool_def.kind == 'function':
            # The delivery-only turn withholds python where it cannot force finish (Claude), yet Claude still called it
            # (2/2 runs, one ended empty): refuse it instead of running more browser actions.
            return NOT_RUN
        secrets = ctx.deps.repl.secrets
        if call.tool_name == 'python' or tool_def.kind != 'function':
            return await handler(args)
```

```python
        forms = secret_forms(secrets)
        try:
            result = _sendable(await handler(args))
        except ToolRetryError as e:  # the tool's ModelRetry, already turned into the retry part
            raise ToolRetryError(replace(e.tool_retry, content=redact_forms(e.tool_retry.content, forms))) from None
```

**设计要点：**
- **自定义工具在父进程里运行**，不经 worker 的脱敏管道，所以这里补上（docstring，L521-L522）。
- **占位符不会被替换成真值**。0.x 会把 `<secret>name</secret>` 换成实际值；1.0 拒绝执行并提示用 `type_secret()`，避免工具把占位符当成密码发出去（L532-L538）。
- **结果没变化就原样返回**，图片和特殊类型不会被转成脱敏后的纯数据（L546）。

---

## 🎨 **设计亮点**

1. **无状态 capability**: 全部状态放在 `Session` 上，同一个 `BrowserLoop` 实例可以服务多次运行，也便于测试时替换 `deps`。
2. **“一次性”额度集中管理**: provider 重试、交付修复、上下文溢出恢复都各有本运行只给一次的额度，字段都在 `Session` 上，一目了然。
3. **恢复手段分级**: 超时用 `ModelRetry`（新请求步）、瞬时错误用 `RetryModelRequest`（同步重试）、拒绝强制选择则永久退让为不强制，三种手段对应三种失败形态。
4. **脱敏在边界上补齐**: worker 负责 cell 输出的脱敏，这里负责自定义工具这条旁路。

---

## 🔗 **与其他类的协作**

```mermaid
graph LR
    PA["Pydantic AI 运行图"] --> BL["BrowserLoop"]
    BL --> Session["Session"]
    BL --> RC["RunRecorder"]
    BL --> PAI["prune_images<br/>delivery_tool_choice<br/>_deadlines"]
    BL --> ActionResult["ActionResult"]
    PY["python 工具"] -.->|置位 budget_hit| Session
```

| 协作类 | 关系 | 协作方式 |
|--------|------|---------|
| Pydantic AI 运行图 | 被调用 | 框架在请求前、尝试前、请求失败、工具校验与执行五个节点调用它的钩子（框架行为） |
| `Session` | 读写 | 全部状态：`finalizing`、`budget_hit`、`unforced`、`provider_retried`、`messages`、`request_params` |
| `RunRecorder` | 依赖 | `rec.retry(原因)`、`rec.delivery()`、`rec.phase('retry_sleep', …)` |
| `_prune_images()` / `delivery_tool_choice()` / `_deadlines()` | 依赖 | 同模块的辅助函数（L1056-L1081、L1024-L1041、L709-L717） |
| `ActionResult` | 创建 | 自定义工具出错或参数含占位符时的返回值 |
| `python` 工具 | 协作 | `python` 工具在浏览器失联时写入 `budget_hit='browser_gone'`，由 `before_model_request` 接住 |

---

## 📊 **生命周期**

- **创建时机**: `build_agent()` 在每种模型配置下都把它放在 capabilities 列表的第一位（L1175、L1188、L1207）。
- **使用场景**: 一次运行的每个请求步；同一实例可跨多次运行复用。
- **销毁时机**: 随 Pydantic AI `Agent` 一起被回收，自身没有需要释放的资源。

---

## 📝 **总结**

| 钩子 | 触发时机 | 读取的 Session 字段 | 写入的 Session 字段 | 结果 |
|------|---------|--------------------|--------------------|------|
| `before_model_request` | 每个请求步 | `max_steps`、`started`、`finalizing`、`unforced`、`budget_hit` | `messages`、`budget_hit`、`finalizing` | 可能进入交付轮并限定 `tool_choice` |
| `prepare_model_request` | 每次尝试 | `finalizing`、`unforced` | `request_params` | 设置本次请求的超时 |
| `on_model_request_error` | 请求失败 | `finalizing`、`unforced`、`provider_retried` | `unforced`、`provider_retried` | `ModelRetry` / `RetryModelRequest` / 原样抛出 |
| `wrap_tool_validate` | 工具校验 | `finalizing` | — | 交付轮跳过校验 |
| `wrap_tool_execute` | 工具执行 | `finalizing`、`repl.secrets` | — | `NOT_RUN` / 脱敏后的结果 |
| `on_tool_execute_error` | 工具抛异常 | — | — | `ActionResult(error=...)` |
