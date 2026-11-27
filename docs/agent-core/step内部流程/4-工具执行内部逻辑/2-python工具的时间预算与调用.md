## `python` 工具 方法逻辑梳理

> 源码位置: `browser_use/agent/loop.py`：`python` 第 176-210 行，常量 `NO_TIME` 第 123 行，`Session` 的 `cell_timeout_s` 第 135 行、`delivery_at` 第 158-161 行；注册处在第 1218 行。所属 Phase: [4-工具执行](../4-工具执行.md) 的子步骤 2。

### 📋 **方法作用**

模型每轮写的 Python 代码的唯一入口。它自己不执行代码，只做三件事：算这次 cell 能跑多久、把代码交给 `Repl`、把 worker 的结果整理成模型能读的形式。

---

### 🔄 **主要逻辑流程**

#### **1️⃣ 计算剩余时间，不够就不跑（第 183-186 行）**

```python
	started, t0, repl = time.monotonic(), now(), ctx.deps.repl
	left = ctx.deps.delivery_at() - (started - ctx.deps.started)  # a cell never runs into the delivery turn's time
	if left <= 0:  # a later call of the same response, after an earlier one used the time up
		return [NO_TIME]
```

- `left` 是距离交付点还剩的秒数。注释写明：一个 cell 永远不会跑进交付轮的时间。
- 同一个响应里可能有多个 `python` 调用，它们串行执行。前一个把时间用完之后，后面的直接返回 `NO_TIME`（第 123 行），连 worker 都不碰。

---

#### **2️⃣ 开始计时（第 187-188 行）**

```python
	ctx.deps.rec.cell_start()
	starts = getattr(repl, 'start_ns', 0)  # test doubles have none
```

- `rec.cell_start()` 把记录器的 `where` 置为 `'cell'`：如果运行在这里异常结束，遥测知道当时在跑 cell。
- 记下 worker 的累计启动耗时，用来算这次调用里有多少时间花在启动上。

---

#### **3️⃣ 确定这次 cell 的时限（第 189-192 行）**

```python
	# Ultrafast prints the page state after the cell's code, so its cells get 10 s more (Pi src/runtime.ts:257), out of
	# the time left: added to it, a short run(timeout=...) lost the delivery turn (status timeout, no answer)
	grace = 10 if getattr(repl, 'mode', 'default') == 'ultrafast' else 0
	r = await repl.call('exec', code, min(ctx.deps.cell_timeout_s + grace, max(left, 1.0)))
```

| 量 | 默认值 | 含义 |
|----|--------|------|
| `cell_timeout_s` | 120 秒 | 一个 cell 的基准时限（`Session` 第 135 行） |
| `grace` | 10 秒，仅 ultrafast 模式 | ultrafast 模式会在代码之后打印页面状态，所以多给 10 秒 |
| `left` | 距交付点的剩余时间 | 上限 |

- 时限取“基准加宽限”与“剩余时间”中较小的那个。剩余时间设有 1 秒的下限。
- 注释解释了宽限为什么要“从剩余时间里出”：直接加在剩余时间上的话，短预算的运行会丢掉交付轮。

---

#### **4️⃣ 记录统计（第 193-195 行）**

```python
	ctx.deps.stats.add_cell(r, code, time.monotonic() - started)
	ctx.deps.rec.phase('repl_start', getattr(repl, 'start_ns', 0) - starts)
	ctx.deps.rec.cell(r, code, now() - t0, ctx.deps.vision)
```

- 同一份结果字典 `r` 喂给两处：`RunStats.add_cell()` 按 helper 名累计整个运行的计数；`rec.cell()` 把耗时与事件归到当前这一步。
- `rec.phase('repl_start', ...)` 记录本次调用花在启动 worker 上的时间。

---

#### **5️⃣ 浏览器丢失（第 196-197 行）**

```python
	if r.get('browser_gone'):  # a model left without a browser went looking for another one (the user's own Chrome)
		ctx.deps.budget_hit = 'browser_gone'
```

- `browser_gone` 由 `Repl.call()` 在重连失败时置位（`repl/session.py` 第 491 行）。
- 这里只记下 `budget_hit`。进入交付轮的动作留给下一个请求步的 Phase 1。注释说明了原因：没有浏览器的模型会去找另一个，比如用户自己开着的 Chrome。

---

#### **6️⃣ 组装文本（第 198-204 行）**

```python
	text = r['output']  # already cut to MAX_OUTPUT_CHARS by the worker
	if r['error']:
		text = f'{text}\nError: {r["error"]}'.strip()
```

- `output` 是 cell 的标准输出与末尾表达式的值，worker 已截到 12,000 字符。
- 有异常时把错误附在后面。cell 里的异常不会让运行失败，模型看到后自行修正。
- 随后写一行进度日志：代码的第一行与错误的最后一行，都限制长度并去掉终端转义序列（第 201-204 行）。

---

#### **7️⃣ 观察者钩子（第 205-206 行）**

```python
	if ctx.deps.after_tool:
		await ctx.deps.after_tool('python', {'code': code}, r)
```

- `Session.after_tool` 是给评测用的观察者钩子（`Session` 第 143 行），默认为空。

---

#### **8️⃣ 处理截图（第 207-210 行）**

```python
	if r['images'] and not ctx.deps.vision:
		return [f'{text}\n(screenshot not shown: use_vision=False; read the page as text)'.strip()]
	shots = [BinaryContent(base64.b64decode(i['data']), media_type=i['media_type']) for i in r['images']]
	return [text or '(no output)', *shots]
```

**❌ `use_vision=False`：**
- 截图不送给模型，改成一句提示，让模型改读页面的文本。

**✅ 正常情况：**
- 把 worker 送来的 base64 图片解码成 `BinaryContent`，作为原生图片附在文本后面。worker 限制每个 cell 最多 4 张（`repl/worker.py` 第 62 行）。
- 没有输出时用 `(no output)` 占位，保证列表里总有一段文本。

---

### 🎯 **设计亮点**

1. **先看时间再动手**：剩余时间不足时连 worker 都不启动，省下一次可能白跑的 cell。
2. **宽限从预算里出**：给 ultrafast 的 10 秒不突破交付点，短预算的运行也能保住交付轮。
3. **异常是给模型的信息**：cell 出错只是输出里多一段文字，运行不中断。
4. **一份结果两处统计**：`RunStats` 看全局，`RunRecorder` 看单步，互不干扰。

---

### 📊 **返回值结构**

返回一个列表，框架把它作为工具结果写进历史：

| 元素 | 类型 | 说明 |
|------|------|------|
| 第一项 | `str` | 输出文本（可含错误），或 `(no output)`，或 `NO_TIME`，或“截图未显示”的提示 |
| 后续项 | `BinaryContent` | 截图，最多 4 张；`use_vision=False` 时没有 |

---

### 💡 **典型使用场景**

- 模型写一段代码打开页面并读取标题：cell 正常结束，返回标题文本；若代码里调用了 `screenshot()`，再附上一张图。
- 模型的代码抛出 `KeyError`：返回输出加 `Error: KeyError: ...`，模型下一轮修正。
- 同一个响应里的第三个 `python` 调用到来时交付点已过：返回 `NO_TIME`。

---

### 🔗 **与其他方法的协作**

```mermaid
sequenceDiagram
    participant PA as "Pydantic AI 运行图"
    participant PY as "python 工具"
    participant RP as "Repl"
    participant SES as "Session"

    PA->>PY: python(ctx, code)
    PY->>SES: delivery_at()、started
    alt 剩余时间不足
        PY-->>PA: NO_TIME
    else 执行
        PY->>SES: rec.cell_start()
        PY->>RP: call("exec", code, timeout)
        RP-->>PY: 结果字典
        PY->>SES: stats.add_cell、rec.cell
        PY->>SES: browser_gone 时写 budget_hit
        PY-->>PA: 文本加截图
    end
```

| 协作方 | 关系 | 说明 |
|--------|------|------|
| `Session.delivery_at()` | 依赖 | 计算剩余时间，第 158-161 行 |
| `Repl.call()` | 下游 | 真正执行 cell，子步骤 3 |
| `RunStats.add_cell()` | 下游 | `telemetry/stats.py` 第 581-606 行 |
| `RunRecorder` 的 `cell_start()`、`phase()`、`cell()` | 下游 | `telemetry/recorder.py` 第 185-245 行 |
| `Session.after_tool` | 下游 | 评测用的观察者 |
| `Repl.call()` 的 `browser_gone` | 上游写入 | 重连失败时置位，`repl/session.py` 第 491 行 |

```
python(ctx, code)
  │
  ├── left = delivery_at() - 已运行时长
  ├── left <= 0 ──▶ [NO_TIME]
  ├── rec.cell_start()
  ├── timeout = min(cell_timeout_s + grace, max(left, 1))
  ├── repl.call('exec', code, timeout) ──▶ r
  ├── stats.add_cell / rec.phase / rec.cell
  ├── r['browser_gone'] ──▶ budget_hit = 'browser_gone'
  ├── text = output 加 Error
  └── 返回 [text, *截图]
```

---

## 📂 **相关文件**

| 文件 | 作用 |
|------|------|
| `browser_use/agent/loop.py:123` | `NO_TIME` |
| `browser_use/agent/loop.py:135` | `cell_timeout_s` |
| `browser_use/agent/loop.py:158-161` | `delivery_at` |
| `browser_use/agent/loop.py:176-210` | `python` 工具 |
| `browser_use/agent/loop.py:1218` | 注册为串行的函数工具 |
| `browser_use/repl/session.py:491` | `browser_gone` 的置位 |
