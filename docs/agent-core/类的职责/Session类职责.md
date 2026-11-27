# `Session` 类职责分析

> 源码位置: `browser_use/agent/loop.py` 第 128-173 行（`@dataclass`，类定义从第 129 行开始）

---

## 📋 **类作用**

`Session` 是**一次运行的全部可变状态**。`Agent._run()` 每次运行新建一份（`agent/service.py` L555-L557），作为 Pydantic AI 的 `deps` 传进循环；此后所有钩子（`BrowserLoop`、`Recording`、`Compaction`）和三个工具函数（`python`、`finish`、`finish_from_repl`）都通过 `ctx.deps` 读写它。

它是 1.0 里最接近 0.x `AgentState` 的东西，但不承载“暂停 / 停止”标志——1.0 没有暂停，停止靠取消 asyncio 任务。`Session` 自己几乎不含行为，只有三个只读的辅助方法。

---

## 🏗️ **类定义**

```mermaid
classDiagram
    direction TB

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

    Session --> Repl : repl
    Session --> RunStats : stats
    Session --> RunRecorder : rec
```

### 属性

| 属性 | 类型 | 访问 | 说明 | 行号 |
|------|------|------|------|------|
| `repl` | `Repl` | public | 本次运行使用的 REPL；`python` 工具通过它调用 worker | L132 |
| `timeout_s` | `float` | public | 总时间预算（秒），`Agent.run()` 传入 1700；dataclass 默认值 1700 | L133 |
| `max_steps` | `int` | public | 模型请求数上限；dataclass 默认 1000，实际由 `Agent.run()` 传 100 | L134 |
| `cell_timeout_s` | `float` | public | 单个 cell 的时间上限，120 秒 | L135 |
| `vision` | `bool` | public | `Agent(use_vision=False)` 时为 `False`，截图不送给模型 | L136 |
| `started` | `float` | public | 运行起点（`time.monotonic`），创建 `Session` 时取值 | L137 |
| `finalizing` | `bool` | public | 是否处于“交付轮” | L138 |
| `checked_delivery` | `bool` | public | 交付守卫是否已经触发过；第二次相同交付直接接受 | L139 |
| `split_delivery_step` | `int \| None` | public | 被 `check_split_delivery` 拒绝过的请求步号，每次运行只拒一次 | L140 |
| `success` | `bool \| None` | public | 模型在 `finish(..., success=...)` 里给出的自评；纯文本交付时为 `None` | L141 |
| `messages` | `list[ModelMessage]` | public | `before_model_request` 里从 `ctx.messages` 同步来的消息历史 | L142 |
| `after_tool` | `Callable \| None` | public | 观察者钩子（评测用），`python` 工具每执行完一次就调用 | L143 |
| `stats` | `RunStats` | public | 遥测用的计数统计 | L144 |
| `finish_via` | `str \| None` | public | 结果是怎么交付的：`finish`、`finish_from_repl` 或 `text` | L145 |
| `budget_hit` | `str \| None` | public | 是什么迫使进入交付轮：`max_steps`、`timeout` 或 `browser_gone` | L146 |
| `error_type` | `str \| None` | public | 结束本次运行的异常类名 | L147 |
| `checkpoint` | `ModelRequest \| None` | public | 压缩后顶替 `messages[:covered]` 的那条消息 | L148 |
| `covered` | `int` | public | 已被 checkpoint 覆盖的消息数 | L149 |
| `usage_after` | `int` | public | 压缩前的响应数，用于之后的 token 估算 | L150 |
| `overflowed_step` | `int \| None` | public | 因上下文窗口错误而强制压缩的那个请求步 | L151 |
| `provider_retried` | `bool` | public | 本次运行的“provider 瞬时错误重试一次”额度是否已用 | L152 |
| `unforced` | `bool` | public | 模型拒绝了强制的交付工具选择，之后的交付请求都不再强制 | L153 |
| `request_params` | `Any` | public | 最近一次请求的工具定义；judge 会重发它以命中缓存前缀 | L154 |
| `summaries` | `list[ModelResponse]` | public | 压缩时摘要模型的响应，计入 usage 与费用 | L155 |
| `rec` | `RunRecorder` | public | 逐步的遥测记录器 | L156 |

### 方法

| 方法 | 参数 | 返回值 | 说明 | 行号 |
|------|------|--------|------|------|
| `delivery_at` | — | `float` | 运行开始后第几秒进入交付轮 | L158-L161 |
| `time_left` | — | `float` | 距离交付轮（或交付轮里距离运行结束）还剩多少秒 | L163-L165 |
| `partial` | — | `Any` | 读取 `partial.json` 并脱敏；读不到返回 `None` | L167-L173 |

---

## 🔍 **核心方法详解**

### `delivery_at()`（第 158-161 行）

**作用**: 计算交付轮的起点，保证交付请求至少有 30 秒可用。

**逻辑流程：**
```
timeout_s = 1700
  │
  ▼
max(10% × timeout_s, min(30, 0.5 × timeout_s))
  │  = max(170, 30) = 170
  ▼
1700 - 170 = 1530（预算的 90%）

timeout_s = 25（短预算）
  │
  ▼
max(2.5, min(30, 12.5)) = 12.5
  │
  ▼
25 - 12.5 = 12.5（给交付请求留下一半时间）
```

**关键代码：**
```python
    def delivery_at(self) -> float:
        """Seconds into the run at which the delivery-only turn starts: 90% of the budget, or earlier on a short budget
        so the delivery request has up to 30 s (timeout=25 left it 2.5 s: the run ended empty)."""
        return self.timeout_s - max(0.1 * self.timeout_s, min(30.0, 0.5 * self.timeout_s))
```

**设计要点：**
- 常规预算下是 90%；短预算下交付请求可以拿到最多一半的时间。docstring 记录了修正前的现象：`timeout=25` 时交付请求只剩 2.5 秒，运行以空结果结束。

---

### `time_left()`（第 163-165 行）

**作用**: 距离交付轮还剩多少秒；已经进入交付轮后，改成距离运行结束还剩多少秒。

**逻辑流程：**
```
finalizing 为假 ──▶ delivery_at() - 已运行时长
finalizing 为真 ──▶ timeout_s    - 已运行时长
```

**关键代码：**
```python
    def time_left(self) -> float:
        """Seconds until the delivery-only turn starts, or on that turn until the run's end."""
        return (self.timeout_s if self.finalizing else self.delivery_at()) - (time.monotonic() - self.started)
```

**设计要点：**
- 单元格与模型请求的超时都由它封顶（`python` 工具 L184-L192、`_deadlines()` L713-L717），所以任何一次等待都不会越过交付点。

---

### `partial()`（第 167-173 行）

**作用**: 取回模型用 `checkpoint(..., partial=True)` 保存的部分结果。

**逻辑流程：**
```
读取 repl.state / 'partial.json'，取其中的 value
  │
  ├── OSError / ValueError / KeyError / TypeError ──▶ 返回 None
  ▼
redact(value, repl.secrets) 后返回
```

**关键代码：**
```python
        try:
            value = json.loads((self.repl.state / 'partial.json').read_text(encoding='utf-8'))['value']
        except (OSError, ValueError, KeyError, TypeError):  # recovery data must never turn a timeout into a crash
            return None
        return redact(value, self.repl.secrets)
```

**设计要点：**
- **恢复数据绝不能把超时变成崩溃**。任何读取或解析失败都静默返回 `None`（注释原文）。
- `loop.run()` 在循环开始前会先删掉这个文件，因为 partial 只属于一次运行（`agent/loop.py` L1327）。

---

## 🎨 **设计亮点**

1. **纯数据 + 极少量行为**: 一个 dataclass 承载全部运行状态，没有隐藏的副作用；三个方法都是只读计算。
2. **“一次性”守卫用字段表达**: `checked_delivery`、`split_delivery_step`、`provider_retried`、`overflowed_step` 各自记录某类修复是否已用掉本运行的额度，不需要额外的计数器。
3. **时间基准统一**: 只有 `started` 一个时间戳，交付点、剩余时间都由它推导。

---

## 🔗 **与其他类的协作**

```mermaid
graph LR
    AgentRun["Agent._run()"] --> Session["Session<br/>每次运行创建"]
    Session --> Repl["Repl"]
    Session --> RunStats["RunStats"]
    Session --> RunRecorder["RunRecorder"]
    BL["BrowserLoop"] --> Session
    RC["Recording"] --> Session
    CP["Compaction"] --> Session
    PY["python 工具"] --> Session
    FIN["finish / finish_from_repl"] --> Session
    LR["loop.run()"] --> Session
```

| 协作类 | 关系 | 协作方式 |
|--------|------|---------|
| `Agent._run()` | 创建者 | 每次运行新建，并传入 `timeout_s`、`max_steps`、`vision`、`rec` 与上次的压缩 checkpoint |
| `Repl` | 组合 | `python` 与 `finish_from_repl` 通过 `repl.call()` 执行代码；`partial()` 读 `repl.state` |
| `BrowserLoop` | 被读写 | 每个钩子读写 `finalizing`、`budget_hit`、`unforced`、`provider_retried`、`messages`、`request_params` |
| `Recording` | 被读写 | 调用 `rec.attempt_*()` |
| `Compaction` | 被读写 | 读写 `checkpoint`、`covered`、`usage_after`、`overflowed_step`、`summaries` |
| `python` / `finish` / `finish_from_repl` / `on_text` | 被读写 | 读写 `stats`、`rec`、`success`、`finish_via`、`budget_hit` |
| `RunStats` / `RunRecorder` | 组合 | 遥测计数与逐步记录 |
| `loop.run()` | 读取 | 循环结束后读 `partial()`、`budget_hit`、`messages`、`summaries` 组装结果 |

---

## 📊 **生命周期**

- **创建时机**: `Agent._run()` 在浏览器与 `Repl` 就绪之后创建（`agent/service.py` L555-L557）。
- **使用场景**: 整个循环期间作为 Pydantic AI 的 `deps`；循环结束后 `loop.run()` 仍会读取它的若干字段来组装 `AgentHistoryList`。
- **销毁时机**: `run()` 返回后随结果一起被丢弃；跨运行保留的内容（`checkpoint`、`covered`、`usage_after`）由 `Agent` 存进 `_compacted`，在下一次创建 `Session` 时带回来。

---

## 📝 **总结**

| 字段组 | 字段 | 谁写 | 谁读 |
|--------|------|------|------|
| 运行输入 | `repl`、`timeout_s`、`max_steps`、`cell_timeout_s`、`vision` | `Agent._run()` | 全部钩子与工具 |
| 预算与交付 | `started`、`finalizing`、`budget_hit`、`checked_delivery`、`split_delivery_step`、`success`、`finish_via`、`unforced` | `BrowserLoop`、交付守卫 | `BrowserLoop`、`loop.run()` |
| 结束与重试 | `error_type`、`provider_retried`、`overflowed_step` | `BrowserLoop`、`Compaction` | `BrowserLoop`、`loop.run()` |
| 消息与压缩 | `messages`、`checkpoint`、`covered`、`usage_after`、`summaries` | `BrowserLoop`、`Compaction` | `Compaction`、judge、`loop.run()` |
| 观测 | `after_tool`、`stats`、`rec`、`request_params` | `python` 工具、`Recording` | 遥测、judge |
