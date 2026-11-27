## `finish_from_repl`、`finish` 与交付守卫 方法逻辑梳理

> 源码位置: `browser_use/agent/loop.py`：`as_text` 第 213-215 行，`_holds_nothing` 第 218-224 行，`check_split_delivery` 第 227-250 行，`check_delivery` 第 253-289 行，`_unquoted` 第 292-304 行，`_outputs` 第 317-424 行（其中 `clean` 第 320-335 行，`finish_from_repl` 第 337-357 行，`finish` 第 359-363 行）。所属 Phase: [4-工具执行](../4-工具执行.md) 的子步骤 5。

### 📋 **方法作用**

模型交付结果的两个工具。它们是本次运行唯一的正常出口：返回的值成为 `AgentHistoryList.output`。交付不是无条件接受的，两道守卫会把不合规的交付退回去重交一次。

两个工具都定义在 `_outputs()` 内部，所以能用到闭包里的 `adapter`（结果 schema 的 `TypeAdapter`）和 `output_type`。

---

### 🔄 **主要逻辑流程**

#### **1️⃣ `finish_from_repl`：第一道守卫，拆分交付（第 337-338 行）**

```python
	async def finish_from_repl(ctx: RunContext[Session], expression: str, success: bool | None = None):
		check_split_delivery(ctx)
```

```python
	s = ctx.deps
	if s.finalizing or s.split_delivery_step not in (None, ctx.run_step):
		return
	response = next((m for m in reversed(ctx.messages) if isinstance(m, ModelResponse)), None)
	calls = [p for p in response.parts if isinstance(p, ToolCallPart)] if response else []
```

- 从 `ctx.messages` 里找最新一条模型响应，列出它的全部工具调用，再定位当前这个交付调用在其中的位置。
- 交付轮里不检查：交付轮里别的工具根本不会执行。
- 每次运行只拒绝一次：`split_delivery_step` 记着是在哪个请求步拒绝过。

```python
	others = [p.tool_name for i, p in enumerate(calls) if i > at or (i < at and p.tool_name in DELIVERY_TOOLS)]
	if not others:
		return
	s.split_delivery_step = ctx.run_step
	s.rec.retry('delivery_split')
	raise ModelRetry(
```

**✅ 可以接受：**
- 交付调用之后没有别的调用，并且它前面也没有另一个交付调用。注释说明：交付之前的 `python` 调用没问题，它们先执行完，然后交付。

**❌ 拒绝：**
- 交付之后还有调用，或者前面还有另一个交付调用。抛 `ModelRetry`，并在消息里列出那些调用。
- docstring 记录了起因：模型先发了一个占位的 `finish(success=False)`，再发真正的 `finish_from_repl`，而框架以第一个为准，运行以占位结果结束。

---

#### **2️⃣ `finish_from_repl`：让 worker 求值（第 339-342 行）**

```python
		r = await ctx.deps.repl.call('eval', expression, ctx.deps.cell_timeout_s)
		if r['error']:
			ctx.deps.rec.retry('finish_expr_error')
			raise ModelRetry(f'Expression failed: {r["error"][-2000:]}')
```

- 用 `eval` 而不是 `exec`：只取一个已有表达式的值，不执行语句。
- 表达式出错时抛 `ModelRetry`，带上错误文本。

---

#### **3️⃣ `finish_from_repl`：按 schema 取值（第 343-355 行）**

```python
		if output_type is str:
			value = _unquoted(r['value'], expression)
			check_delivery(ctx, value)
		else:
			try:
				value = adapter.validate_json(r['value'])
```

**✅ 字符串结果：**
- worker 把值转成了 JSON 文本（字符串会带上引号）。`_unquoted()` 把它还原成文本本身：条件是两头确实是引号，并且表达式是 `json.dumps(...)` 或值里含有转义（第 292-304 行）。docstring 记录过 `result.text` 以引号开头、换行显示成 `\n` 的问题。

**✅ 结构化结果：**
- `adapter.validate_json()` 按 `Agent(output_model_schema=...)` 校验。JSON 解析不行时再试 `validate_python()`，照顾 `Literal` 与 `StrEnum` 这类交付值本身是字符串的情况。
- 两次都失败则抛 `ModelRetry`。

```python
		check_delivery(ctx, value)  # as finish: an empty structured value or links to unwritten files get the repair
		ctx.deps.success, ctx.deps.finish_via = success, 'finish_from_repl'
		return clean(ctx, value)
```

---

#### **4️⃣ `finish`：同样的两道守卫（第 359-363 行）**

```python
	def finish(ctx: RunContext[Session], result, success: bool | None = None):
		check_split_delivery(ctx)
		check_delivery(ctx, result)
		ctx.deps.success, ctx.deps.finish_via = success, 'finish'
		return clean(ctx, result)
```

- `result` 的类型由 `output_type` 决定：`finish.__annotations__` 在 `_outputs()` 末尾被动态设置（第 397 行），框架据此校验参数。
- 工具描述建议：数据已经在 REPL 里时优先用 `finish_from_repl`，免得重写一遍（第 410-414 行）。

---

#### **5️⃣ 第二道守卫 `check_delivery`：空占位与不存在的文件（第 253-289 行）**

```python
	s = ctx.deps
	text = as_text(value)
	if s.checked_delivery:
		return
	problem = None  # (what is wrong, the retry's stats cause)
```

- 每次运行只修复一次：`checked_delivery` 为真就直接放行。第二次相同的交付被接受。

**✅ 检查一：空占位（第 264-265 行）**
```python
	if not re.search(r'[^\W_]', text) or (not isinstance(value, str) and _holds_nothing(json.loads(text))):
		problem = (f'The result {text[:20]!r} is a placeholder, not the answer.', 'delivery_placeholder')
```
- 文本里没有任何字母或数字（例如 `'...'`、空串）。一个字符的答案如 `'7'` 没问题。
- 结构化结果里没有任何值：`_holds_nothing()` 递归检查，空的列表、对象、字符串和 `null` 都算空，数字与布尔值算有值（第 218-224 行）。注释记录了模型交付 `{"authors": []}` 而 REPL 里实际有 34 个作者的例子。

**✅ 检查二：引用了不存在的文件（第 266-277 行）**
```python
		missing = sorted(
			{
				t
				for t in LINK.findall(text) + FILE.findall(text)
				if not re.match(r'^([a-z][\w+.-]*:|#|//)', t, re.I)
```
- 从文本里找出 Markdown 链接的目标（`LINK`，第 124 行）和反引号里的文件名（`FILE`，第 125 行），去掉带协议的网址、锚点和协议相对地址。
- 剩下的路径如果在 workspace 或 `workspace/downloads` 里找不到，就是问题。

**❌ 修复还是放行（第 278-289 行）**
```python
	if ctx.run_step > s.max_steps:
		logger.warning(printable(f'Delivered as it is on the last request: {redact(what, s.repl.secrets)}'))
		return
	s.checked_delivery = True
	s.rec.retry(cause)
	raise ModelRetry(
```
- 在运行的最后一个请求上（交付轮之后的那次修复）：只告警，照常交付。docstring 说明，之后不会再有请求了，拒绝只会丢掉结果。
- 其余情况置 `checked_delivery`，抛 `ModelRetry` 要求重交。

---

#### **6️⃣ `clean`：交付值脱敏（第 320-335 行）**

```python
		secrets = ctx.deps.repl.secrets
		if not secrets:
			return value
		if isinstance(value, str):
			return redact(value, secrets)
		plain = adapter.dump_python(value, mode='json')
		redacted = redact(plain, secrets)
		if redacted == plain:
			return value
		try:
			return adapter.validate_python(redacted)
		except ValidationError:  # a schema constraint rejects '<secret:name>': deliver the redacted plain data
			return redacted
```

| 情形 | 处理 |
|------|------|
| 没有 secret | 原样返回 |
| 字符串 | 直接 `redact()` |
| 结构化值，脱敏后有变化 | 把脱敏后的纯数据重新校验成 schema 的实例 |
| 重新校验失败 | 返回脱敏后的纯数据（注释举例：某个约束条件不接受 `<secret:name>` 这种值） |
| 脱敏后无变化 | 原样返回 |

- docstring 强调是“在序列化之前逐字段脱敏”。结果对象本身就是脱敏过的，`result.output` 不会带出 secret。

---

#### **7️⃣ 两个工具的注册（第 390-424 行）**

- `success` 参数的类型是 `verdict`：`bool | None`，描述要求模型只在每个值都在本次会话里实际观察到时才给 `true`（第 390-396 行）。
- 注册为 `ToolOutput`：`finish_from_repl`（第 407-415 行）与 `finish`（第 416-423 行）。它们的返回即结束运行（框架行为）。

---

### 🎯 **设计亮点**

1. **交付必须干净**：拆分交付和空占位是实测中让运行以错误结果结束的两类原因，各有针对性地拦截。
2. **修复只有一次**：两类守卫各给一次机会，避免模型在交付上来回打转耗尽预算。
3. **最后一次请求放行**：明知不会再有请求时不拒绝，宁可带着瑕疵交付也不丢结果。
4. **优先复用 REPL 里的数据**：`finish_from_repl` 让模型直接交付已算好的变量，减少重写出错的机会。
5. **脱敏在序列化之前**：结构化值逐字段处理，实例本身就是安全的。

---

### 📊 **返回值结构**

两个工具返回交付值本身，类型由 `output_model_schema` 决定，默认 `str`。它成为 `AgentHistoryList.output`；`AgentHistoryList.text` 是它的文本形式。同时写入：

| `Session` 字段 | 含义 |
|------|------|
| `success` | 模型给出的自评，`True`、`False` 或 `None` |
| `finish_via` | `'finish'` 或 `'finish_from_repl'` |
| `checked_delivery` | 是否已经因占位或缺失文件修复过 |
| `split_delivery_step` | 在哪个请求步拒绝过拆分交付 |

被拒绝时抛 `ModelRetry`，框架把它作为重试提示交回模型。

---

### 💡 **典型使用场景**

- 模型在 REPL 里算出了 `records`，调用 `finish_from_repl('json.dumps(records)')`：守卫通过，结果脱敏后交付。
- 模型在同一个响应里先调用 `finish` 再调用 `python`：交付被拒绝，模型收到“哪些调用与交付挤在一起”的提示。
- 模型交付了 `'...'`：被识别为占位，要求重交；它再交付 `'...'` 时被接受。

---

### 🔗 **与其他方法的协作**

```mermaid
flowchart TD
    FIN["finish 或 finish_from_repl"] --> CS{"check_split_delivery"}
    CS -->|与别的调用同批| MR1["ModelRetry：delivery_split"]
    CS -->|通过| EV{"finish_from_repl？"}
    EV -->|是| RP["Repl.call('eval', ...)"]
    RP -->|出错| MR2["ModelRetry：finish_expr_error"]
    RP -->|成功| AD{"按 schema 校验"}
    AD -->|不符| MR3["ModelRetry：finish_schema"]
    EV -->|否| CD
    AD -->|通过| CD{"check_delivery"}
    CD -->|占位或文件不存在，且可修复| MR4["ModelRetry：delivery_placeholder 或 delivery_missing_files"]
    CD -->|通过或已修复过| CL["clean：脱敏"]
    CL --> OUT["交付值，写入 Session.success 与 finish_via"]
```

| 协作方 | 关系 | 说明 |
|--------|------|------|
| `Repl.call('eval', ...)` | 下游 | 子步骤 3 |
| `as_text()`、`_holds_nothing()`、`_unquoted()` | 依赖 | 结果的文本化与检查 |
| `redact()` | 依赖 | `clean` 与告警文本 |
| `LINK`、`FILE`、`DELIVERY_TOOLS` | 依赖 | 正则与交付工具名单，第 99 行、第 124-125 行 |
| `RunRecorder.retry()` | 下游 | 记录三类修复原因 |
| Phase 5 | 下游 | 读取 `success`、`finish_via` 组装结果 |
| 子步骤 6 | 并列 | 文本回答走同一套 `check_delivery` 与 `clean` |

```
finish / finish_from_repl
  │
  ├── check_split_delivery ──同批还有别的调用──▶ ModelRetry（每运行一次）
  ├── [仅 finish_from_repl] Repl.call('eval') ──▶ 按 schema 校验
  ├── check_delivery ──占位 / 文件不存在──▶ 最后一次请求：放行；否则 ModelRetry（每运行一次）
  └── clean ──▶ 交付值
        └── Session.success、Session.finish_via
```

---

## 📂 **相关文件**

| 文件 | 作用 |
|------|------|
| `browser_use/agent/loop.py:99` | `DELIVERY_TOOLS` |
| `browser_use/agent/loop.py:124-125` | `LINK`、`FILE` |
| `browser_use/agent/loop.py:213-224` | `as_text`、`_holds_nothing` |
| `browser_use/agent/loop.py:227-304` | 两道守卫与 `_unquoted` |
| `browser_use/agent/loop.py:317-424` | `_outputs`：`clean`、两个交付工具及其注册 |
