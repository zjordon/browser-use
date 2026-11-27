# `Recording` 类职责分析

> 源码位置: `browser_use/agent/loop.py` 第 549-565 行

---

## 📋 **类作用**

`Recording` 是一个很小的 capability，只做一件事：把每一次模型请求的**尝试**（attempt）记到 `RunRecorder` 上，供运行结束后生成遥测事件。它不改变请求，也不处理错误——出错时记一笔再把异常原样抛出。

它被刻意放在 capabilities 列表的**最后一位**。`Recording` 的 docstring 解释了原因：它的 prepare 钩子在压缩之后运行（这样计时能把压缩单独分开），它的 error 钩子最先看到 provider 抛出的原始异常（L549-L551）。

---

## 🏗️ **类定义**

```mermaid
classDiagram
    direction TB

    class Recording {
        +prepare_model_request(ctx, request_context) ModelRequestContext
        +after_model_request(ctx, request_context, response) ModelResponse
        +on_model_request_error(ctx, request_context, error) None
    }

    Recording ..> RunRecorder : attempt_start / attempt_ok / attempt_failed
    Recording ..> Session : 通过 ctx.deps
```

### 属性

| 属性 | 类型 | 访问 | 说明 | 行号 |
|------|------|------|------|------|
| （无实例属性） | — | — | 无状态；记录器在 `Session.rec` 上 | L549 |

### 方法

| 方法 | 参数 | 返回值 | 说明 | 行号 |
|------|------|--------|------|------|
| `prepare_model_request` | `ctx: RunContext[Session], request_context: ModelRequestContext` | `ModelRequestContext` | 每次尝试开始：`rec.attempt_start()` | L553-L555 |
| `after_model_request` | `ctx, *, request_context, response: ModelResponse` | `ModelResponse` | 请求成功：`rec.attempt_ok(response, finalizing)` | L557-L561 |
| `on_model_request_error` | `ctx, *, request_context, error: Exception` | `None` | 请求失败：`rec.attempt_failed(error)` 后重抛 | L563-L565 |

---

## 🔍 **核心方法详解**

### `prepare_model_request()`（第 553-555 行）

**作用**: 每次模型请求尝试开始前打点。

**逻辑流程：**
```
ctx.deps.rec.attempt_start()
  │
  ▼
原样返回 request_context
```

**关键代码：**
```python
    async def prepare_model_request(self, ctx: RunContext[Session], request_context: ModelRequestContext):
        ctx.deps.rec.attempt_start()
        return request_context
```

**设计要点：**
- **每次尝试都记**，而不是每个请求步只记一次。同一步内的 `RetryModelRequest` 会产生新的尝试，费用和等待时间都发生在尝试上。

---

### `after_model_request()`（第 557-561 行）

**作用**: 请求成功后记录响应。

**逻辑流程：**
```
rec.attempt_ok(response, ctx.deps.finalizing)
  │  记录 token、首 token 延迟、是否在交付轮
  ▼
原样返回 response
```

**关键代码：**
```python
        ctx.deps.rec.attempt_ok(response, ctx.deps.finalizing)
        return response
```

**设计要点：**
- 把 `finalizing` 一并传给记录器：模型这次响应是在正常轮还是交付轮发出的，由 `RunRecorder.attempt_ok()` 记录（其内部统计见 `RunRecorder类职责.md`）。

---

### `on_model_request_error()`（第 563-565 行）

**作用**: 请求失败时记录，然后原样抛出。

**逻辑流程：**
```
rec.attempt_failed(error)
  │
  ▼
raise error（交给列表里更靠前的 capability 处理，例如 BrowserLoop）
```

**关键代码：**
```python
    async def on_model_request_error(self, ctx: RunContext[Session], *, request_context: ModelRequestContext, error: Exception):
        ctx.deps.rec.attempt_failed(error)
        raise error
```

**设计要点：**
- **只记录，不恢复**。恢复逻辑在 `BrowserLoop.on_model_request_error`（L464-L503）；因为 error 钩子反向执行，`Recording` 排在最后意味着它先看到异常，记录到的是 provider 抛出的原始形态。

---

## 🎨 **设计亮点**

1. **职责单一**: 三个方法各一行有效代码，只做观测，不做决策，不会影响运行结果。
2. **用列表顺序控制计时**: 放在最后一位，使压缩耗时与模型请求耗时分开学记录。
3. **透传式钩子**: 每个方法都把入参原样返回或把异常原样抛出，不对框架隐瞒任何信息。

---

## 🔗 **与其他类的协作**

```mermaid
graph LR
    PA["Pydantic AI 运行图"] --> RC["Recording"]
    RC --> Session["Session"]
    RC --> RR["RunRecorder<br/>Session.rec"]
    RR --> RS["RunStats"]
    Agent["Agent._capture()"] --> RR
```

| 协作类 | 关系 | 协作方式 |
|--------|------|---------|
| Pydantic AI 运行图 | 被调用 | 框架在每次尝试的前、后、失败处调用（框架行为） |
| `Session` | 读取 | `ctx.deps.rec`、`ctx.deps.finalizing` |
| `RunRecorder` | 依赖 | `attempt_start()`、`attempt_ok()`、`attempt_failed()`（`telemetry/recorder.py` L134-L181） |
| `Agent._capture()` | 间接 | 运行结束后读取 `rec.build(...)` 生成 `agent_event` |

---

## 📊 **生命周期**

- **创建时机**: `build_agent()` 把它放在 capabilities 列表末尾（`agent/loop.py` L1180、L1188、L1207）。
- **使用场景**: 一次运行里的每一次模型请求尝试。
- **销毁时机**: 随 Pydantic AI `Agent` 一起回收；它写入的数据留在 `Session.rec`，由 `Agent._capture()` 在运行结束后取用。

---

## 📝 **总结**

| 钩子 | 触发时机 | 调用的 RunRecorder 方法 | 是否改变流程 |
|------|---------|------------------------|-------------|
| `prepare_model_request` | 每次尝试前 | `attempt_start()` | 否 |
| `after_model_request` | 请求成功后 | `attempt_ok(response, finalizing)` | 否 |
| `on_model_request_error` | 请求失败 | `attempt_failed(error)` | 否（记录后重抛） |
