# `Compaction` 类职责分析

> 源码位置: `browser_use/agent/loop.py`：`Compaction` 第 772-834 行，`LazyCompaction` 第 720-737 行，配套的模块级函数第 837-1021 行

---

## 📋 **类作用**

这两个类负责在历史过长时**压缩上下文**，让长任务不至于撞上模型的上下文窗口。它们是同一种能力的两种形态：

| 类 | 适用模型 | 在哪里压缩 | 挂载位置 |
|----|---------|-----------|---------|
| `LazyCompaction` | OpenAI Responses 类（网关、api.openai.com） | 服务端 | `build_agent()` L1176 |
| `Compaction` | Chat Completions 与其他 provider | 客户端（本地摘要） | L1188、L1207 |
| `Compaction(overflow_only=True)` | OpenAI Responses 类 | 只在上下文溢出后补救 | L1173 |

设计上刻意模仿 bu-pi 的 `RunContext`：字符数超过 `max_chars` 的 75%，或 token 超过窗口的 65% 时，把最近两组“响应 + 工具结果”之前的全部内容换成一条 checkpoint 消息——由同一模型生成的摘要、一份脱敏的证据归档路径、以及逐字保留的用户消息（docstring，L774-L784）。

**只投影请求，不改写转录**：`Session.messages` 保留完整历史，压缩只作用于发出去的那一份（usage、后续任务都依赖完整历史）。

---

## 🏗️ **类定义**

```mermaid
classDiagram
    direction TB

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

    class OpenAICompaction {
        <<external>>
    }

    OpenAICompaction <|-- LazyCompaction
    Compaction ..> Session : 读写 checkpoint 与 covered
    LazyCompaction ..> Session : 读取 messages
    Compaction ..> RunRecorder : rec.compaction
    Compaction ..> StreamedRequest : 摘要请求走流式
```

### 属性

| 属性 | 类型 | 访问 | 说明 | 行号 |
|------|------|------|------|------|
| `token_threshold` | `int \| None` | public | 触发压缩的 token 阈值；给了它就取代下面两个触发条件 | L786 |
| `max_chars` | `int \| None` | public | 字符预算；`None` 时取窗口 token 数 × 4，窗口未知则 240,000 | L787、L824 |
| `overflow_only` | `bool` | public | 只在上下文窗口错误之后压缩（服务端已负责常规压缩的模型用） | L788 |

`LazyCompaction` 继承 `OpenAICompaction`（Pydantic AI 提供），自己只覆盖 `get_model_settings`。

### 方法

| 方法 | 参数 | 返回值 | 说明 | 行号 |
|------|------|--------|------|------|
| `Compaction.prepare_model_request` | `ctx, request_context` | `ModelRequestContext` | 判断是否到期并执行压缩；随后把投影后的消息写回请求 | L790-L807 |
| `Compaction._due` | `s: Session, request_context` | `bool` | 是否到了压缩阈值 | L809-L826 |
| `Compaction.on_model_request_error` | `ctx, *, request_context, error` | `None` | 上下文窗口超限时强制压缩并重试，每个请求步只做一次 | L828-L834 |
| `LazyCompaction.get_model_settings` | — | `Callable` | 返回一个设置函数：上一次请求的输入 token 过阈值时带上 `openai_context_management` | L726-L737 |

配套的模块级函数（不属于类，但压缩逻辑大半在这里）：

| 函数 | 作用 | 行号 |
|------|------|------|
| `_projected` | 有 checkpoint 时返回 `[checkpoint, *messages[covered:]]`，否则原样 | L837-L838 |
| `_plain` | 消息转成纯 JSON 数据（供归档）：去掉系统提示、推理、usage、图片 | L841-L864 |
| `_pi` | 把消息转成 bu-pi 的形状，用于估算体积 | L867-L936 |
| `_js` | 紧凑的 JSON 序列化，中文字符算 1 个 | L939-L940 |
| `_chars` | `JSON.stringify` 后的字符数（bu-pi 的 contextChars） | L943-L945 |
| `_estimate` | token 估算：每条消息的字符数除以 4，一张图片算 4800 字符 | L948-L963 |
| `_tokens` | 最近一次响应的实测 token 加上之后内容的估算 | L966-L974 |
| `_compact` | 真正执行一次客户端压缩 | L977-L1021 |

---

## 🔍 **核心方法详解**

### `Compaction.prepare_model_request()`（第 790-807 行）

**作用**: 每次尝试前判断是否需要压缩，需要就压缩，然后把投影后的消息交给本次请求。

**逻辑流程：**
```
overflowed = 本请求步刚发生过上下文窗口错误
  │
  ▼
overflowed，或（不是 overflow_only 且 _due() 为真）？
  ├── 否 ──▶ 跳过压缩
  └── 是 ──▶ 记录压缩前的估算体积
             ├── _compact() 成功 ──▶ 记录压缩后的体积，rec.compaction(…)
             └── _compact() 抛异常 ──▶ 只告警，本次请求继续用完整历史
  │
  ▼
request_context.messages = _projected(s, messages)
  │
  ▼
返回 request_context
```

**关键代码：**
```python
        s, messages = ctx.deps, request_context.messages
        overflowed = s.overflowed_step == ctx.run_step  # this attempt follows a context-window error
        if overflowed or (not self.overflow_only and self._due(s, request_context)):
            started, covered, summaries, failed = now(), s.covered, len(s.summaries), False
            before = _estimate(_projected(s, messages))
            try:
                await _compact(s, messages, request_context)
            except Exception as e:
                failed = True
```

```python
        request_context.messages = _projected(s, messages)
        return request_context
```

**设计要点：**
- **压缩失败不致命**。失败时本次请求照常用完整历史，下一次请求再试（docstring，L778-L779）。
- **两条触发路径用同一个入口**：常规到期（`_due()`）和溢出补救（`overflowed`），后者对 `overflow_only=True` 的实例同样生效。
- **投影而非改写**：`_projected()` 只影响 `request_context.messages`，`ctx.messages` 不动。

---

### `Compaction._due()`（第 809-826 行）

**作用**: 判断当前历史是否到了压缩阈值。

**逻辑流程：**
```
system = 指令部分的字符数之和
tools  = 工具定义的 JSON 长度
tokens = _tokens(s, messages, system + tools)
  │
  ▼
设了 token_threshold ──▶ 返回 tokens >= token_threshold
  │
  ▼
max_chars = self.max_chars 或（窗口 token × 4，未知则 240000）
chars     = 投影后消息的 _chars 加上 system
  │
  ▼
返回 chars > 0.75 × max_chars，或（窗口已知且 tokens > 0.65 × 窗口）
```

**关键代码：**
```python
        if self.token_threshold is not None:
            return tokens >= self.token_threshold
        max_chars = self.max_chars or (window * 4 if window else 240_000)
        chars = _chars(_projected(s, messages)) + system
        return chars > 0.75 * max_chars or bool(window and tokens > 0.65 * window)
```

**设计要点：**
- **两个触发条件取或**：字符数（bu-pi 的做法）和 token 估算（对应 provider 的窗口限制），任一超限都触发。
- **工具定义也算在预算里**，因为它们同样占用上下文。

---

### `Compaction.on_model_request_error()`（第 828-834 行）

**作用**: provider 报上下文窗口超限时，强制压缩一次再重发同一个请求。

**逻辑流程：**
```
error 不是 ModelContextWindowExceededError，或本请求步已经强制压缩过？
  └── 是 ──▶ 原样抛出（同一请求步第二次溢出就结束运行）
  │
  ▼
s.overflowed_step = ctx.run_step
  │
  ▼
抛 RetryModelRequest()：同一步再试，下一次 prepare_model_request 会看到 overflowed
```

**关键代码：**
```python
        s = ctx.deps
        if not isinstance(error, ModelContextWindowExceededError) or s.overflowed_step == ctx.run_step:
            raise error
        s.overflowed_step = ctx.run_step
        logger.warning(f'{error.model_name}: the request is over the context window; compacting and sending it again')
        raise RetryModelRequest()
```

**设计要点：**
- **只救一次**。`Session.overflowed_step` 记录强制压缩发生在哪个请求步；同一请求步再溢出说明压缩也没能救回来，直接结束。
- 对 `overflow_only=True` 的实例这是唯一的压缩入口：服务端无法压缩一个已经超出窗口的请求（docstring，L782-L784）。

---

### `LazyCompaction.get_model_settings()`（第 726-737 行）

**作用**: 为服务端压缩生成设置函数：只有上一次请求确实超过阈值时，才在请求里带压缩指令。

**逻辑流程：**
```
调用方自己已经设了 openai_context_management ──▶ 返回空设置
  │
  ▼
threshold = token_threshold，否则 min(150000, 窗口 × 65%)，窗口未知则 150000
last      = 最近一条 ModelResponse 的 input_tokens
  │
  ▼
last < threshold ──▶ 返回空设置
  │
  ▼
返回 openai_context_management = [{'type': 'compaction', 'compact_threshold': threshold}]
```

**关键代码：**
```python
            window = ctx.model.context_window
            threshold = self.token_threshold or (min(150_000, int(0.65 * window)) if window else 150_000)
            last = next((m.usage.input_tokens for m in reversed(ctx.messages) if isinstance(m, ModelResponse)), 0)
            if last < threshold:
                return {}
            return {'openai_context_management': [{'type': 'compaction', 'compact_threshold': threshold}]}
```

**设计要点：**
- **延迟启用**。每个请求都带 `context_management` 会让每次调用慢约 0.8 秒（45k token 时），所以只在真正过阈值后才带（docstring，L721-L722）。
- **阈值随窗口缩放**。固定的 150k 在 128k 窗口的模型上会让每个请求都被拒绝（docstring，L722-L724）。

---

### `_compact()`（第 977-1021 行）

**作用**: 执行一次客户端压缩：切分历史、请求摘要、写归档、组装 checkpoint。

**逻辑流程：**
```
找出 covered 之后的所有 ModelResponse 位置 starts
  │  不足 3 条，或可压缩的部分不足 ──▶ 直接返回（不压缩）
  ▼
cut = starts[-2]：保留最近两组“响应 + 工具结果”
  │
  ▼
plain = 脱敏后的 _plain(checkpoint + messages[covered:cut])
  │
  ▼
用同一个模型、低推理档位、max_tokens=12000、120 秒上限，请求摘要
  │  Responses 模型走 StreamedRequest
  ├── 响应为空 ──▶ ValueError('the summary is empty')
  ▼
归档写入 workspace/.browser-use/context/<uuid4>.json（0o600）
  │  内容：version、summary、covered_messages、脱敏后的消息
  ▼
checkpoint = ModelRequest(UserPromptPart(CHECKPOINT 模板填好的文本))
  │
  ▼
压缩后体积 >= 压缩前体积？
  └── 是 ──▶ ValueError('it did not reduce the context…')，保留原证据
  │
  ▼
s.checkpoint、s.covered、s.usage_after 更新
```

**关键代码：**
```python
    starts = [i for i, m in enumerate(messages) if isinstance(m, ModelResponse) and i >= s.covered]
    # Keep the last two assistant/tool groups (no tool result is orphaned) and summarize at least one more: with only
    # the task before them, the checkpoint repeats the task and cannot be smaller.
    if len(starts) < 3 or starts[-2] <= s.covered:
        return
    cut = starts[-2]
```

```python
    path = s.repl.workspace / '.browser-use' / 'context' / f'{uuid.uuid4()}.json'
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    path.touch(mode=0o600, exist_ok=False)
```

```python
    if _chars([checkpoint, *messages[cut:]]) >= _chars(_projected(s, messages)):
        raise ValueError('it did not reduce the context; the original evidence was retained')
    s.checkpoint, s.covered, s.usage_after = checkpoint, cut, len(messages)
```

**设计要点：**
- **摘要只是一份“可能出错的参考”**。`CHECKPOINT` 模板（L760-L769）开头就声明它不是新指令，并给出归档路径，让模型需要时回去查原始证据；用户消息逐字保留，优先级高于摘要。
- **压缩必须真的变小**，否则放弃并保留原证据。
- **归档先脱敏**，secret 的值不会写进文件（L984、L1015）。
- **保留两组而不是一组**，避免最近一轮的工具结果变成孤儿（注释，L979-L980）。

---

## 🎨 **设计亮点**

1. **同一接口的两种后端**: 服务端压缩和客户端压缩都挂在 `prepare_model_request` / 模型设置上，`build_agent()` 按模型种类选一个，其余代码无感知。
2. **溢出恢复是独立的一条路**: `overflowed_step` 让“已经超窗的请求”也能被救回，而不是只能报错结束。
3. **证据不丢**: 被压缩掉的原文进归档文件，摘要里明确指引模型去归档里查，降低“摘要失真导致胡编”的风险。
4. **体积度量贴近 provider**: `_estimate()` 沿用 bu-pi 的算法，`_tokens()` 优先采用 provider 实测的 token 数，避免只靠字符估算失准。

---

## 🔗 **与其他类的协作**

```mermaid
graph LR
    PA["Pydantic AI 运行图"] --> CP["Compaction"]
    PA --> LC["LazyCompaction"]
    CP --> Session["Session"]
    LC --> Session
    CP --> RR["RunRecorder"]
    CP --> SR["StreamedRequest"]
    CP --> Archive["context/<uuid4>.json<br/>证据归档"]
    Session --> Repl["Repl<br/>workspace 与 secrets"]
```

| 协作类 | 关系 | 协作方式 |
|--------|------|---------|
| Pydantic AI 运行图 | 被调用 | 框架在每次尝试前调用 `prepare_model_request`，在请求失败时调用 `on_model_request_error`（框架行为） |
| `Session` | 读写 | 读写 `checkpoint`、`covered`、`usage_after`、`overflowed_step`、`summaries`、`messages`；读 `repl.secrets`、`repl.workspace`、`rec` |
| `RunRecorder` | 依赖 | `rec.compaction(kind, 耗时, 压缩前, 压缩后, 是否生效)` |
| `StreamedRequest` | 依赖 | `_compact()` 对 Responses 模型的摘要请求走流式包装（L1003-L1007） |
| `OpenAICompaction` | 继承 | `LazyCompaction` 的外部基类，提供 `token_threshold` 等接口（外部依赖，未在本仓库展开） |
| 文件系统 | 写入 | 证据归档 `workspace/.browser-use/context/<uuid4>.json` |

---

## 📊 **生命周期**

- **创建时机**: `build_agent()` 创建 Pydantic AI `Agent` 时构造：Responses 模型得到 `LazyCompaction` 加一个 `Compaction(overflow_only=True)`；其他模型得到一个普通的 `Compaction`（L1173-L1180、L1188、L1207）。
- **使用场景**: 一次运行的每次模型请求尝试。
- **销毁时机**: 随 Pydantic AI `Agent` 回收。跨运行保留的状态（`checkpoint`、`covered`、`usage_after`）由 `Agent` 存进 `_compacted`，下次运行带回来（`agent/service.py` L580、L553-L557）。

---

## 📝 **总结**

| 触发路径 | 判定 | 动作 | 失败时 |
|---------|------|------|--------|
| 客户端到期 | `chars > 0.75 × max_chars` 或 `tokens > 0.65 × 窗口` | `_compact()`：本地摘要 + 归档 + checkpoint | 告警，用完整历史继续 |
| 服务端到期 | 上一次请求的 `input_tokens >= threshold` | 请求里带 `openai_context_management` | 由 provider 处理 |
| 上下文溢出 | `ModelContextWindowExceededError`，且本请求步未救过 | 标记 `overflowed_step`，`RetryModelRequest()` 后再压缩 | 同一请求步第二次溢出则结束 |
