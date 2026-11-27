# `StreamedRequest` 类职责分析

> 源码位置: `browser_use/agent/loop.py`：`StreamResponses` 第 592-600 行，`StreamedRequest` 第 603-660 行，配套函数第 663-717 行

---

## 📋 **类作用**

这一对类负责**把 OpenAI Responses 类模型的请求改成流式**，同时对外保持“一次普通的非流式调用”的样子。

- `StreamResponses` 是一个 capability，只实现 `get_wrapper_model`：凡是 `OpenAIResponsesModel`（Browser Use 网关、api.openai.com），都包一层 `StreamedRequest`。
- `StreamedRequest` 继承 Pydantic AI 的 `WrapperModel`，对外仍是普通的 `Model` 接口；内部改用 `request_stream`，把事件流组装成一个 `ModelResponse` 返回。

为什么要流式（docstring，L593-L597）：网关会在 300 秒处切断非流式请求，返回 HTTP 200 但 `status=failed request_timeout`，长回合因此结束；流式请求则能撑到网关自己的流上限。usage、网关计费、reasoning、压缩条目都从终止事件里取。对循环里的其他钩子来说，请求仍然是一次非流式调用，流中途的任何错误都能按“一次请求失败”重试。

---

## 🏗️ **类定义**

```mermaid
classDiagram
    direction TB

    class StreamResponses {
        +get_wrapper_model(model) Model
    }

    class StreamedRequest {
        +Model wrapped
        +str model_name
        +request(messages, model_settings, model_request_parameters) ModelResponse
        -_request(messages, model_settings, model_request_parameters) ModelResponse
    }

    class WrapperModel {
        <<external>>
    }

    WrapperModel <|-- StreamedRequest
    StreamResponses ..> StreamedRequest : 包装 OpenAIResponsesModel
    StreamedRequest ..> RunRecorder : first_event 与 retry
    StreamedRequest ..> BrowserLoop : 失败时抛出 ModelAPIError
```

### 属性

| 属性 | 类型 | 访问 | 说明 | 行号 |
|------|------|------|------|------|
| `wrapped` | `Model` | public（继承） | 被包装的原始模型；`_request()` 调用它的 `request_stream` | L638 |
| `model_name` | `str` | public（继承） | 用于日志与异常文本 | L621、L652、L659 |

两个属性都来自 Pydantic AI 的 `WrapperModel`（外部依赖，未在本仓库展开）。`StreamResponses` 自身没有属性。

### 方法

| 方法 | 参数 | 返回值 | 说明 | 行号 |
|------|------|--------|------|------|
| `StreamResponses.get_wrapper_model` | `model: Model` | `Model \| None` | 只包装 `OpenAIResponsesModel`，其他返回 `None` | L599-L600 |
| `StreamedRequest.request` | `messages, model_settings, model_request_parameters` | `ModelResponse` | 外层循环：遇到无法读取的压缩条目或推理条目时，去掉它再发一次 | L604-L627 |
| `StreamedRequest._request` | 同上 | `ModelResponse` | 一次流式请求：首事件超时、消费事件流、校验终止状态 | L629-L660 |

配套的模块级函数：

| 函数 | 作用 | 行号 |
|------|------|------|
| `_sealed_as_completed` | 把终止事件里的压缩条目并回响应，与非流式的响应体一致 | L663-L678 |
| `_unreadable_compaction` | 从 provider 的 400 里找出无法读取的压缩条目或推理条目的 id | L681-L692 |
| `_without_part` | 从一条响应里去掉指定 id 的条目 | L695-L697 |
| `_in_stream` | 包装事件流：流中抛出的 `ModelAPIError` 标记 `in_stream=True` | L700-L706 |
| `_deadlines` | 设置本次请求的 `request_timeout` 与 `first_event_timeout` | L709-L717 |

---

## 🔍 **核心方法详解**

### `StreamResponses.get_wrapper_model()`（第 599-600 行）

**作用**: 告诉框架要不要包装这个模型。

**逻辑流程：**
```
model 是 OpenAIResponsesModel？
  ├── 是 ──▶ 返回 StreamedRequest(model)
  └── 否 ──▶ 返回 None（不包装）
```

**关键代码：**
```python
    def get_wrapper_model(self, model: Model) -> Model | None:
        return StreamedRequest(model) if isinstance(model, OpenAIResponsesModel) else None
```

**设计要点：**
- **只对 Responses 生效**。Chat Completions 与其他 provider 不受影响，`build_agent()` 也只在 `responses` 分支把它放进 capabilities（L1177）。

---

### `StreamedRequest.request()`（第 604-627 行）

**作用**: 带自愈的外层循环：provider 读不懂历史里的某个加密条目时，去掉它重发。

**逻辑流程：**
```
循环：
  ├── 尝试 _request(...) ──成功──▶ 返回 ModelResponse
  └── 捕获 ModelAPIError
        ├── 不是“无法读取的条目” ──▶ 原样抛出
        ├── rec.retry('compaction_unreadable')
        ├── 条目是推理条目（rs_ 开头）──▶ 就地从历史里去掉
        └── 否则是压缩条目 ──▶ 只在本次请求的消息副本里去掉；下次压缩条目会取代它
              └── 继续循环
```

**关键代码：**
```python
        guessed = False
        while True:
            try:
                return await self._request(messages, model_settings, model_request_parameters)
            except ModelAPIError as e:
                if not (item := _unreadable_compaction(e, messages, guessed)):
                    raise
```

**设计要点：**
- **历史里仍然保有被压缩掉的消息**。流式压缩产生的条目一旦无法读取，去掉它之后服务端会对那段历史再压缩一次，所以不会丢信息（docstring，L605-L609）。
- **网关不说是哪个条目**。它把所有 provider 400 都答成 `invalid_request`，所以只能猜“最新的一条”，而且只猜一次（`guessed`，L617、L690-L691）。

---

### `StreamedRequest._request()`（第 629-660 行）

**作用**: 执行一次流式请求并组装结果。

**逻辑流程：**
```
wait = model_settings 里的 first_event_timeout
  │
  ▼
asyncio.timeout(wait) 内打开流、读到第一个事件
  ├── 超时且确实是 first_event 到期 ──▶ 抛 ModelRequestTimeout(…, setting='first_event_timeout')
  ├── 打开成功 ──▶ rec.first_event()
  ▼
消费剩余的事件流（async for）
  │  流中途抛出的 ModelAPIError 被 _in_stream 标记 in_stream=True
  ▼
response = stream.get()
  │
  ▼
response.state != 'complete'
  └── 是 ──▶ 抛 ModelConnectionError(…, 'The response stream ended before the response did.', in_stream=True)
  │
  ▼
返回 _sealed_as_completed(response, terminal[-1])，没有终止事件则返回 response
```

**关键代码：**
```python
            first_event = asyncio.timeout(wait)
            try:
                async with first_event:  # opening the stream counts, as in Pydantic AI
                    stream = await stack.enter_async_context(
                        self.wrapped.request_stream(messages, model_settings, model_request_parameters)
                    )
```

```python
            except TimeoutError:
                if not first_event.expired():
                    raise
                raise ModelRequestTimeout(self.model_name, cast(float, wait), setting='first_event_timeout') from None
            async for _ in events:
                pass
        response = stream.get()
```

```python
        if response.state != 'complete':
            raise ModelConnectionError(self.model_name, 'The response stream ended before the response did.', in_stream=True)
        return _sealed_as_completed(response, terminal[-1]) if terminal else response
```

**设计要点：**
- **首事件超时自己管**。框架看到的是非流式请求，不会执行 `first_event_timeout`，所以这里手动实现（注释，L631）。
- **半截响应绝不当作结果**。流在终止事件之前关闭时抛 `ModelConnectionError(in_stream=True)`；注释写明理由：半个答案被当成结果、半个摘要被当成 checkpoint，而且没有 usage 和计费（L656-L659）。`BrowserLoop` 会把这种错误当作瞬时错误重试一次（L491-L493）。
- **终止事件里的压缩条目才是有效的**。条目自己的事件里可能带一个临时的加密内容，只有 `response.completed` 携带的那份才该发回去（`_sealed_as_completed` 的 docstring，L664-L666）。

---

## 🎨 **设计亮点**

1. **包装而非替换**: 用 `WrapperModel` 包一层，循环里的其他代码完全不知道请求是流式的，钩子的语义不变。
2. **失败形态统一**: 首事件超时 → `ModelRequestTimeout`；流中断 → `ModelConnectionError(in_stream=True)`；都与非流式请求的错误类型一致，`BrowserLoop.on_model_request_error` 不需要为流式单写逻辑。
3. **对 provider 的缺陷做有界自愈**: 无法读取的加密条目最多重发有限次（条目数量有限，网关的猜测只做一次），不会无限循环。

---

## 🔗 **与其他类的协作**

```mermaid
graph LR
    PA["Pydantic AI 运行图"] --> SRC["StreamResponses"]
    SRC --> SR["StreamedRequest"]
    SR --> Wrapped["被包装的 Model<br/>OpenAIResponsesModel"]
    SR -.-> BL["BrowserLoop<br/>on_model_request_error"]
    SR --> RC["RunRecorder"]
    CP["_compact"] --> SR
    DL["_deadlines"] -.->|设置 first_event_timeout| SR
```

| 协作类 | 关系 | 协作方式 |
|--------|------|---------|
| Pydantic AI 运行图 | 被调用 | 框架通过 `get_wrapper_model` 取得包装后的模型，并对它调用 `request()`（框架行为） |
| `WrapperModel` | 继承 | 外部基类，提供 `wrapped`、`model_name` 与 `request_stream` 的转发 |
| `OpenAIResponsesModel` | 被包装 | 真正发出请求的模型（外部依赖） |
| `BrowserLoop` | 协作 | 它抛出的 `ModelRequestTimeout`、`ModelConnectionError` 由 `BrowserLoop.on_model_request_error` 处理（L464-L503） |
| `RunRecorder` | 依赖 | `rec.first_event()`、`rec.retry('compaction_unreadable')`（通过 `CURRENT` 这个 ContextVar 取到本次运行的记录器） |
| `_compact()` | 被调用 | 客户端压缩对 Responses 模型的摘要请求也走 `StreamedRequest`（L1003-L1007） |
| `_deadlines()` | 协作 | 在请求设置里写入 `first_event_timeout` 与 `request_timeout`，由这里执行（L709-L717） |

---

## 📊 **生命周期**

- **创建时机**: `build_agent()` 为 `responses` 类模型挂上 `StreamResponses`（L1177）；每个被包装的模型在 `get_wrapper_model` 被调用时得到一个 `StreamedRequest` 实例。`_compact()` 也会临时创建一个用于摘要请求（L1004）。
- **使用场景**: 每次 Responses 类模型请求，包括压缩时的摘要请求。
- **销毁时机**: 无需清理；`AsyncExitStack` 在每次请求结束时关闭流与事件迭代器（L633、L645）。

---

## 📝 **总结**

| 情形 | 检测 | 结果 |
|------|------|------|
| 首事件在 `first_event_timeout` 内未到 | `first_event.expired()` | `ModelRequestTimeout`，`BrowserLoop` 转成 `ModelRetry` |
| 流在终止事件前断开 | `response.state != 'complete'` | `ModelConnectionError(in_stream=True)`，按瞬时错误重试一次 |
| 历史里有无法读取的加密条目 | `_unreadable_compaction()` 找到 id | 去掉该条目后重发 |
| 正常结束 | `response.state == 'complete'` | 返回组装好的 `ModelResponse` |
