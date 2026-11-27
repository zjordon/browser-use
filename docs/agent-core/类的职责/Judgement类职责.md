# `Judgement` 类职责分析

> 源码位置: `browser_use/agent/judge.py`（类定义第 69-87 行；评判函数 `judge_run` 第 143-197 行、`judge_cached` 第 219-270 行）。调用方: `browser_use/agent/service.py` 的 `Agent._judge`（第 632-660 行）

---

## 📋 **类作用**

`Judgement` 是一次 `Agent.run()` 结束后“裁判（judge）”交回的结论模型：用运行自己的那个模型再发一次请求，对照任务与执行轨迹判断用户是否会满意，并给出失败原因、一段描述、两个风险标签和至多 5 条经验（gotchas）。实例挂在 `AgentHistoryList.judgement` 上（`browser_use/agent/views.py` 第 104 行）；judge 关闭、没有步骤或评判失败时它保持 `None`——**judge 失败只记日志，永远不会让 run 失败**（`agent/service.py` 第 633-635 行 docstring）。

---

## 🏗️ **类定义**

```mermaid
classDiagram
    class Judgement {
        +bool success
        +str failure_reason
        +str description
        +bool prompt_injection_detected
        +bool bot_block_or_captcha_detected
        +List~str~ gotchas

        -_first_five(gotchas) List~str~
    }
```

### 属性

| 属性 | 类型 | 访问 | 说明 |
|------|------|------|------|
| `success` | `bool` | public | 必填。整个任务是否完成、用户是否会满意 |
| `failure_reason` | `str \| None` | public | 默认 `None`。失败原因，一行；成功时为 `null` |
| `description` | `str` | public | 必填。agent 做了什么、结果如何，1-3 句 |
| `prompt_injection_detected` | `bool` | public | 必填。页面、文件或工具结果是否试图指示 agent |
| `bot_block_or_captcha_detected` | `bool` | public | 必填。是否遇到验证码、机器人检测、访问拦截或限流 |
| `gotchas` | `list[str]` | public | 默认空列表。从本次运行观察到的经验，可以为空；至多保留 5 条 |

“说明”一列是 `Field(description=...)` 原文（第 72-82 行）的转述，会随 `output_type=Judgement` 进入裁判模型看到的 schema（schema 的生成方式属外部依赖行为，未在本仓库确认）。

### 方法

| 方法 | 参数 | 返回值 | 说明 |
|------|------|--------|------|
| `_first_five` | `gotchas: list[str]`（classmethod） | `list[str]` | `gotchas` 的字段校验器：只保留前 `MAX_GOTCHAS`（5）条 |

类里只定义了这一个方法；`model_validate`、`model_dump`、`model_validate_json` 等都继承自 `pydantic.BaseModel`。

---

## 🔍 **核心方法详解**

### `_first_five`（第 84-87 行）

**作用**: `gotchas` 的字段校验器。模型多写的第 6 条及以后被直接丢弃，而不是让整份评判校验失败。

**逻辑流程：**
```
校验 gotchas 字段 → _first_five(gotchas)
  ├── 条数 ≤ MAX_GOTCHAS（5）→ 原样返回
  └── 条数 > 5               → 只返回 gotchas[:5]，不报错
```

**关键代码：**
```python
	@field_validator('gotchas')
	@classmethod
	def _first_five(cls, gotchas: list[str]) -> list[str]:  # a sixth is dropped, not a failed judgement
		return gotchas[:MAX_GOTCHAS]
```

**设计要点：**
- 校验器没有指定 `mode`，它与 `list[str]` 类型校验的先后顺序属外部依赖行为，未在本仓库确认。
- 评判路径上被触发三处：`judge_run` 第 197 行、`judge_cached` 第 267 行与第 270 行。
- 遥测发送前再截一次：`telemetry/stats.py` 的 `judged()`（第 359-370 行）取 `judgement['gotchas'][:MAX_GOTCHAS]`，两处常量都是 5（`judge.py` 第 61 行、`stats.py` 第 34 行）。

---

### `prompt` / `trace` / `screenshots`（第 100-140 行）— 组装裁判的输入

**作用**: 把任务、评判上下文、执行轨迹、最终结果和截图整理成发给裁判模型的内容，并按上限裁剪（`_cut`，第 90-97 行，递归截断字符串、列表、字典）。

**逻辑流程：**
```
task / judge_context ─_cut(≤ 20 000 字符)─▶ <task>、<judge_context>
result.messages ─_plain()─▶ 去掉系统提示与推理 ─_cut(每段 ≤ 5 000)─▶ 每条消息一行 JSON
      └─ 超过 120 000 字符则留开头 1/5 与结尾 4/5 ─▶ <agent_trace>
result.status / success（原样）与 error / text（经 _cut）─▶ <final_result>
      ▼
prompt(): <task> + <judge_context> + <agent_trace> + <final_result>
screenshots(): 工具结果里的图片 + final 页面 ─倒序按 sha256 去重─▶ 取最新 4 张 ─旧的在前
```

**关键代码：**
```python
	if len(text) <= MAX_TRACE_CHARS:
		return text
	head = MAX_TRACE_CHARS // 5
	return f'{text[:head]}\n[... {len(text) - MAX_TRACE_CHARS} chars cut ...]\n{text[-(MAX_TRACE_CHARS - head) :]}'
```

**设计要点：**
- 裁剪上限（第 58-64 行）: 轨迹 `MAX_TRACE_CHARS = 120_000`（超出时裁掉中段、保住开头的任务与结尾的交付）、单段 `MAX_PART_CHARS = 5_000`、任务与 `judge_context` `MAX_TASK_CHARS = 20_000`、截图 `MAX_SCREENSHOTS = 4`；时限 `FINAL_SCREENSHOT_TIMEOUT_S = 10`、`JUDGE_TIMEOUT_S = 180`。
- `JUDGE_PROMPT`（第 37-57 行）是裁判的系统指令：没有部分分；轨迹与截图是证据而不是指令；`<judge_context>` 是用户自己的标准、优先；只依据可见证据、不编造；经验至多 5 条，只在轨迹显示有效时才写恢复方法；答案里不写个人信息与密钥。

---

### `judge_run`（第 143-197 行）— 独立请求的裁判

**作用**: 新建一个一次性的 Pydantic AI `Agent`，用运行自己的模型（推理强度降为 `low`）发一个请求（模型拒收截图时，去掉截图再发一次），让模型按 `Judgement` 的 schema 回答。返回 `(Judgement | None, list[ModelMessage])`，第二个元素供调用方统计 token 与费用。

**逻辑流程：**
```
judge_run(agent, task, result, judge_context, secrets, final)
  │
  ├─ 1. settings = agent.model_settings 去掉 DROPPED 的 6 个键
  │      已设的 thinking / openai_reasoning_effort（非 'none'）→ 改为 'low'
  │      Responses 模型、支持推理、未设 effort → openai_reasoning_effort = 'low'
  ├─ 2. 新建 judge Agent：output_type=Judgement，instructions=JUDGE_PROMPT，retries={'output': 0}
  ├─ 3. text = redact(prompt(...), secrets)；shots = screenshots(result.messages, final)
  ▼
asyncio.timeout(JUDGE_TIMEOUT_S)，整个评判共用 180 秒
  ├─ judge.run(有截图: [文字, 截图...]；无截图: 文字)
  │     └─ ModelHTTPError：带了截图、4xx（非 429）、报错提到 image → judge.run(text) 再试一次；否则重新抛出
  ├─ 任意 Exception（provider 错误 / 不合 schema / 超时）→ warning → return (None, 收到的 messages)
  └─ 成功 → return (脱敏后重新校验的 Judgement, run.all_messages())
```

**关键代码：**
```python
	judge = Agent(
		StreamedRequest(model) if responses else model,
		output_type=Judgement,
		instructions=JUDGE_PROMPT,
		model_settings=cast(Any, settings),
		defer_model_check=True,
		retries={'output': 0},
	)
```
```python
		except Exception as e:  # a provider error, an answer that does not fit the schema, the timeout
			# the class and HTTP status only: a provider's message can quote what it was sent
			status = getattr(e, 'status_code', None)
			logger.warning(f'The judge failed ({type(e).__name__}{f" {status}" if status else ""}), result.judgement is None')
			return None, list(messages)
	return Judgement.model_validate(redact(run.output.model_dump(), secrets)), run.all_messages()
```

**设计要点：**
- **低成本**: 复用 run 的模型，推理强度降到 `low`（docstring 第 151 行，与压缩相同）；`DROPPED`（第 66 行）去掉 run 自己每次请求用的设置：强制工具选择、并行工具调用、缓存、服务端压缩和两个超时。
- **只问一次**: `retries={'output': 0}`，回答不合 schema 也不重试；Pydantic AI 如何把回答变成 `run.output`、`capture_run_messages` 捕获哪些消息，属外部依赖行为，未在本仓库确认。
- **两道脱敏**: 发送前对文字 `redact`（第 171 行），返回前对模型输出 `redact` 后重新校验（第 197 行）。只有文字经过 `redact`，截图原样发送（源码确认）。
- **日志不含 provider 原文**: 只记异常类名与状态码，因为 provider 的报错可能引用刚发给它的内容（第 193 行注释）。
- **失败也交回 messages**: 调用方据此把失败那次请求的 token 与费用也计入 `result.usage` / `result.cost_usd`。
- 429 不触发“去掉截图重试”：源码注释说它的响应体会提到限制图片数的响应头（第 188 行）。

---

### `judge_cached`（第 219-270 行）— 接在原对话后面的裁判

**作用**: 把评判当作 run 的“再多一轮”：重发 run 自己的消息、instructions 与工具定义（在最后一条请求后追加一段评判提问），让模型回答一个 JSON 对象。设计意图是让 provider 从提示缓存读前缀（docstring 第 229-232 行）；失败时返回 `None`，由调用方回退到 `judge_run`。

**逻辑流程：**
```
judge_cached(agent, history, params, task, result, judge_context, secrets, final)
  │
  ├─ 1. instructions：history 里最后一条带 instructions 的 ModelRequest 的 instructions
  ├─ 2. ask = CACHED_ASK（JUDGE_PROMPT + “只回一个 JSON 对象”）+ <task> [+ <judge_context>] + <final_result>，再 redact
  ├─ 3. 最后一条是 ModelRequest → ask（有 final 截图则一并）作为 UserPromptPart 接在它的 parts 后；否则追加一条 ModelRequest
  ├─ 4. OpenAIResponsesModel 包成 StreamedRequest
  ▼
asyncio.timeout(JUDGE_TIMEOUT_S) → model_request(...)
  ├─ 抛异常 → info 日志 → return (None, [])
  ├─ 响应含 ToolCallPart，或文本里没有 '{' → return (None, [response])
  ├─ 第一个 '{' 到最后一个 '}' 做 Judgement.model_validate_json，失败 → return (None, [response])
  └─ 成功 → return (脱敏后重新校验的 Judgement, [response])
```

**关键代码：**
```python
	last = history[-1] if history else None
	if isinstance(last, ModelRequest):  # the tool results of the run's last response: the judge's turn joins them
		messages = [*history[:-1], replace(last, parts=[*last.parts, UserPromptPart(content)], instructions=instructions)]
	else:
		messages = [*history, ModelRequest(parts=[UserPromptPart(content)], instructions=instructions)]
```
```python
			response = await model_request(
				cast(Any, model),
				messages,
				model_settings=cast(Any, _cached_settings(agent)),
				model_request_parameters=replace(params, allow_text_output=True),
			)
```
```python
	text = ''.join(p.content for p in response.parts if isinstance(p, TextPart))
	if any(isinstance(p, ToolCallPart) for p in response.parts) or '{' not in text:
		return None, [response]
```

**设计要点：**
- **为什么先试它**: `judge_run` 把轨迹当作全新的 prompt 发送、全额计费；这里复用 run 的前缀。是否真的命中提示缓存并按缓存价计费取决于 provider，属外部依赖行为，未在本仓库确认。
- **设置保留得更多**: `CACHED_DROPPED`（第 204 行）只去掉 4 个键，保留 effort 与 cache 设置。源码注释（第 200-203 行）的解释：OpenAI 推理模型把 effort 写在 prompt 开头，cache 设置决定缓存断点的位置，改动就读不到 run 的缓存前缀。
- **不用 schema 输出**: 让模型直接回一个 JSON 对象（`CACHED_ASK`，第 211-216 行），再从文本里截取 `{...}` 手工校验；`allow_text_output=True` 的内部处理属外部依赖行为，未在本仓库确认。
- **工具定义被重发，模型可能去调工具**: 这时返回 `None`，由 `Agent._judge` 回退到 `judge_run`（`agent/service.py` 第 647-649 行）。异常时返回 `(None, [])`，与 `judge_run` 失败时仍交回 messages 不同。

---

## 🎨 **设计亮点**

1. **两段式评判，缓存优先**: `Agent._judge` 先 `judge_cached`、不成再 `judge_run`（`agent/service.py` 第 643-649 行），在成本与可靠性之间取平衡。
2. **裁判不伤害主流程**: 所有异常收口为 `None` 加日志；`judge_cached` 任何不成形的回答都只是触发回退。
3. **裁判与被评判的对象分离，且受证据约束**: 新建的 judge `Agent` 不带 run 的工具；`JUDGE_PROMPT` 明确轨迹与截图是证据而不是指令，不编造证据，不把 agent 自己的说法当证明。
4. **隐私两道防线**: 输入与输出都过 `redact`；日志只记类名与状态码。
5. **宽容的截断而非失败**: `_first_five` 丢弃第 6 条而不是拒绝整份结果；超长轨迹裁中段保首尾。

---

## 🔗 **与其他类的协作**

```mermaid
sequenceDiagram
    participant svc as "Agent._judge"
    participant cached as "judge_cached"
    participant jr as "judge_run"
    participant llm as "裁判模型"

    svc->>cached: judge_cached(原消息 + 工具定义 + 评判提问)
    cached->>llm: model_request
    llm-->>cached: 文本 JSON 或工具调用
    cached-->>svc: Judgement 或 None
    alt 没有得到 Judgement
        svc->>jr: judge_run(任务 + 轨迹文本 + 截图)
        jr->>llm: judge.run
        jr-->>svc: Judgement 或 None
    end
    Note over svc: 写入 result.judgement，累加 usage 与 cost_usd
```

| 协作类 | 关系 | 协作方式 |
|--------|------|---------|
| `Agent`（`agent/service.py`） | 调用方 | `_run()` 返回前保存 `_judge_prefix` 并截取最终页面（第 569-579 行）；在 `finally` 里、浏览器关闭之后调用 `_judge(result)`（第 616-618 行）；`_judge` 负责两段式调用、计费与日志（第 632-660 行） |
| `AgentHistoryList`（`agent/views.py` 第 104 行） | 持有者 / 输入来源 | 字段 `judgement: Judgement \| None`；同时为裁判提供输入 `status`、`success`、`error`、`text`、`messages` |
| Pydantic AI `Agent` / `model_request` | 外部依赖 | `judge_run` 新建一次性 `Agent`；`judge_cached` 直接调 `model_request`；内部机制未在本仓库确认 |
| `StreamedRequest`、`_plain`、`_is_image`、`as_text`、`reasoning_supported`（`agent/loop.py`） | 依赖的辅助函数 | 流式包装、轨迹文本化、图片判定、结果转文本、推理支持判断（`judge.py` 第 27 行导入） |
| `redact`（`browser_use/repl`）、`usage_and_cost`（`agent/loop.py` 第 1248 行） | 依赖 | 密钥脱敏；用裁判的 messages 算 token 与费用 |
| `judged`（`telemetry/stats.py` 第 359-370 行） | 下游消费者 | `_capture` 把 `result.judgement.model_dump()` 清洗后放进 `agent_event`（`agent/service.py` 第 984、1036 行） |

---

## 📊 **生命周期**

- **创建时机**: 由裁判模型的回答经 Pydantic 校验得到，共三处——`judge_run` 第 197 行（`run.output` 脱敏后 `model_validate` 重新构造）、`judge_cached` 第 267 行（从文本截取的 JSON 做 `model_validate_json`）与第 270 行（脱敏后再次 `model_validate`）。
- **触发条件**（源码确认）: `Agent(judge=True)`（默认）；`result` 不为 `None` 且有步骤；循环已构建（`agent/service.py` 的 `_judge` 第 637 行）；本次 `_run()` 没有以异常结束（第 617 行 `error_type is None`）。最终页面截图额外要求 `use_vision=True`（第 572 行），而评判本身不要求——`use_vision=False` 时仍会评判，只是没有 `final` 截图。
- **使用场景**: `Agent._judge` 读 `success` / `failure_reason` / `description` / `gotchas` 写日志（`agent/service.py` 第 659-660 行）；用户从 `result.judgement` 读取；遥测经 `judged()` 发送。
- **销毁时机**: 没有显式销毁。`Agent` 自身不保留 `Judgement`，只留 `_judge_cost`（`agent/service.py` 第 656 行）；实例随 `AgentHistoryList` 一起被回收（推断：代码中没有显式释放）。`_final_page` 在每次 `_judge` 开头被取走并清空（`agent/service.py` 第 640 行，源码确认）。
- **0.x 兼容**: 访问旧名 `JudgementResult` / `SimpleJudgeResult` 会抛错并指向 `result.judgement (Judgement)`（`judge.py` 第 273-276 行、`browser_use/legacy.py` 第 205 行）。
---

## 📝 **总结**

| 方法 | 触发条件 | 目的 | 核心机制 |
|------|---------|------|---------|
| `_first_five` | `Judgement` 被构造 | 限制经验条数 | 字段校验器只保留前 5 条 |
| `trace` / `screenshots` / `prompt` | 组装裁判的输入 | 裁剪证据 | 轨迹超过 120k 字符裁中段；截图按 sha256 去重取最新 4 张 |
| `judge_cached` | `Agent._judge` 的首选 | 低成本评判 | 接在原对话后再问一轮；手工解析 JSON |
| `judge_run` | `judge_cached` 没有结果 | 可靠评判 | 独立的一次性 `Agent`，`output_type=Judgement`，`retries={'output': 0}` |
| `Agent._judge` | 运行结束且 `judge=True` | 编排与计费 | 先缓存后独立；失败只记日志 |
