## `Agent._run` 的循环之后与 `finally` 方法逻辑梳理

> 源码位置: `browser_use/agent/service.py`：循环之后第 568-590 行，`finally` 第 591-630 行；`_judge` 第 632-660 行，`_shutdown` 第 703-711 行。所属 Phase: [5-结果组装](../5-结果组装.md) 的子步骤 4。

### 📋 **方法作用**

`loop.run()` 返回 `AgentHistoryList` 之后，`Agent._run` 在它之上补几个字段，然后无论运行如何结束都执行收尾：关闭 REPL、停止浏览器、运行 judge、上报遥测。这是调用方拿到结果之前经过的最后一站。

---

### 🔄 **主要逻辑流程**

#### **1️⃣ 保存原始转录与 judge 的消息前缀（第 568-570 行）**

```python
			self._history = session.messages  # raw: result.messages has secrets redacted
			# the judge's turn resends what the run's last request sent, so the provider reads it from its prompt cache
			self._judge_prefix = (_projected(session, session.messages), session.request_params)
```

- `_history` 是未脱敏的转录。后续任务续接对话时用它，所以不能是脱敏过的版本。
- `_judge_prefix` 记下最后一次请求实际发送的消息（投影后）和请求参数。judge 重发同样的内容，provider 就能从提示缓存里读。

---

#### **2️⃣ 截取最终页面（第 571-579 行）**

```python
			# the judge sees the page as the run left it, before the browser stops
			judged = self.judge and self.use_vision and result.steps
			self._final_page = None
			if judged:
				with contextlib.suppress(TimeoutError):  # a slow page: the thread ends at its socket timeouts
					shot = await asyncio.wait_for(
						asyncio.to_thread(self.browser._screenshot, FINAL_SCREENSHOT_TIMEOUT_S), FINAL_SCREENSHOT_TIMEOUT_S
					)
					self._final_page = BinaryContent(shot, media_type='image/jpeg') if shot else None
```

- 条件：开了 judge、开着视觉、结果里有步骤。注释说明时机：必须在浏览器停止之前截，否则 judge 看不到任务结束时的页面。
- 截图失败或超时只是拿不到图，不影响运行。

---

#### **3️⃣ 记下压缩状态，补上 `output_schema`（第 580-586 行）**

```python
			self._compacted = {'checkpoint': session.checkpoint, 'covered': session.covered, 'usage_after': session.usage_after}
			result.output_schema = self.output_model_schema
			if result.status == 'error':
				logger.error(result.error)
			else:
				logger.info(f'{result.status} in {result.steps} steps, {result.duration_s:.0f}s')
			return result
```

- 压缩状态留给后续任务：下一次运行创建 `Session` 时把它带回去（`agent/service.py` 第 554-557 行）。
- `result.output_schema` 是第一个被补上的字段。之后 `return result`，但 `finally` 还会继续给这个对象补字段，因为对象是同一个引用。

---

#### **4️⃣ 异常的记录（第 587-590 行）**

```python
		except BaseException as e:
			error_type = type(e).__name__
			gate = e if isinstance(e, MissingAPIKeyError) else None
			raise
```

- 只记下异常类名就重抛。`CancelledError`、`KeyboardInterrupt` 因此照常传给调用方，而 `finally` 仍然执行。
- `gate` 记住“缺 key”的异常，遥测用它标记卡在哪一道门。

---

#### **5️⃣ `finally`：关闭 REPL、停止浏览器（第 591-600 行）**

```python
			phase = 'shutdown'
			self.browser.note_downloads(self.workspace / '.browser-use' / 'downloads.jsonl')
			if not self.browser.keep_alive:
				await self._shutdown()
			else:
				await asyncio.to_thread(self.browser.remember_tab)  # a daemon that dies before the next run reattaches it
```

**✅ 默认：**
- `_shutdown()` 先关 REPL，再停浏览器（第 703-711 行）。云浏览器到这里才停止计费。

**✅ `keep_alive=True`：**
- 不停浏览器，只记下 agent 所在的标签页，供下次运行重新附着。若正在被取消，还要在限时内把云浏览器里已完成的下载复制过来（第 601-608 行）。

---

#### **6️⃣ `finally`：补上 `downloads`（第 609-612 行）**

```python
				if result is not None:
					result.downloads = sorted(
						p for p in set((self.workspace / 'downloads').glob('*')) - before if p.suffix != '.crdownload'
					)
```

- 本次运行新增的下载文件：`downloads` 目录里现在有、运行开始前没有的那些，去掉还没下完的。

---

#### **7️⃣ `finally`：运行 judge（第 614-618 行）**

```python
			finally:
				rec.phase('shutdown', now() - t)
				try:  # after the browser stopped (a cloud browser bills until then); a cancelled judge still sends the event
					if error_type is None:
						await self._judge(result)
```

- 只在运行没有以异常结束时执行。顺序是刻意的：先停浏览器再评判，云浏览器不因为 judge 耽误而继续计费。
- `_judge()`（第 632-660 行）给结果补上 `judgement`，并把评判的 token 与费用累加进 `usage` 与 `cost_usd`。judge 失败只记日志。
- 细节见 [Judgement类职责](../../类的职责/Judgement类职责.md)。

---

#### **8️⃣ `finally`：上报遥测（第 619-630 行）**

```python
				finally:
					meta = {
						'run_id': run_id,
						'rec': rec,
						'phase': phase,
						'number': number,
						'concurrent': concurrent,
						'gate': gate,
					}
					self._capture(
						result, session, error_type, max_steps, timeout, prior, browser_s, time.monotonic() - started, meta
					)
```

- 最内层的 `finally`：连 judge 自己出错也会执行。被取消的运行同样上报。
- `_capture()` 组装并提交 `agent_event`；它内部整体包在 `try/except` 里，遥测失败不影响运行。

---

#### **9️⃣ 结果字段的补全一览**

| 字段 | 谁补 | 何时 |
|------|------|------|
| `output_schema` | `_run` 循环之后 | 第 581 行 |
| `downloads` | `_run` 的 `finally` | 第 609-612 行 |
| `judgement` | `_judge` | 浏览器停止之后 |
| `usage`、`cost_usd` 的 judge 部分 | `_judge` | 同上 |

---

### 🎯 **设计亮点**

1. **先停浏览器，再评判**：计费优先结束，judge 用的是预先截好的页面。
2. **多层 `finally`**：停浏览器、judge、遥测各自有一层保证，上一层出错不影响下一层。
3. **同一个结果对象贯穿始终**：循环里构造，收尾时补全，调用方拿到的是完整的。
4. **为续接做好准备**：原始转录、judge 前缀、压缩状态三样东西都留在 `Agent` 上。

---

### 📊 **返回值结构**

`Agent.run()` 返回的 `AgentHistoryList`，在 `loop.run()` 构造的基础上多了：

| 字段 | 类型 | 说明 |
|------|------|------|
| `output_schema` | `Any` | `Agent(output_model_schema=...)` 的值，默认 `str` |
| `downloads` | `list[Path]` | 本次运行下载到 `workspace/downloads` 的文件 |
| `judgement` | `Judgement \| None` | judge 的评判；未开、未运行或失败时为 `None` |
| `usage`、`cost_usd` | | 已包含 judge 的部分 |

---

### 💡 **典型使用场景**

- 默认配置的一次运行：循环结束后 REPL 与云浏览器被关闭，judge 评判并写入 `result.judgement`，遥测上报。
- `Browser(keep_alive=True)` 连续跑多个任务：每次运行结束只关 REPL，浏览器与压缩状态留给下一次。

---

### 🔗 **与其他方法的协作**

```mermaid
sequenceDiagram
    participant LR as "loop.run"
    participant AR as "Agent._run"
    participant BR as "Browser"
    participant JS as "_judge"
    participant TM as "_capture"

    LR-->>AR: AgentHistoryList
    AR->>AR: 保存 _history、_judge_prefix、_compacted
    AR->>BR: _screenshot（需要 judge 时）
    AR->>AR: result.output_schema
    AR->>BR: note_downloads
    opt 非 keep_alive
        AR->>BR: _shutdown：停 REPL、停浏览器
    end
    AR->>AR: result.downloads
    AR->>JS: _judge(result)
    JS-->>AR: result.judgement、usage、cost_usd
    AR->>TM: _capture()
    AR-->>AR: 返回 result
```

| 协作方 | 关系 | 说明 |
|--------|------|------|
| `loop.run()` | 上游 | 构造结果，子步骤 1-3 |
| `Agent._judge()` | 下游 | 评判并补字段，第 632-660 行 |
| `Agent._shutdown()` | 下游 | 关 REPL、停浏览器，第 703-711 行 |
| `Agent._capture()` | 下游 | 遥测，第 880-1046 行 |
| `Browser._screenshot()` | 依赖 | 最终页面截图，`browser/browser.py` 第 832-850 行 |
| `Browser.remember_tab()` | 依赖 | keep_alive 时记标签页，`browser/browser.py` 第 826-830 行 |
| `_projected()` | 依赖 | 投影后的消息，`agent/loop.py` 第 837-838 行 |

```
loop.run() 返回 result
  │
  ├── _history、_judge_prefix、_compacted
  ├── 最终页面截图 ──▶ _final_page
  ├── result.output_schema
  ├── return result
  └── finally
        ├── 停 REPL 与浏览器（或 keep_alive 的处理）
        ├── result.downloads
        ├── finally: _judge(result) ──▶ judgement、usage、cost_usd
        └── finally: _capture()
```

---

## 📂 **相关文件**

| 文件 | 作用 |
|------|------|
| `browser_use/agent/service.py:554-557` | 下一次运行带回压缩状态 |
| `browser_use/agent/service.py:568-630` | 循环之后与 `finally` |
| `browser_use/agent/service.py:632-660` | `_judge` |
| `browser_use/agent/service.py:703-711` | `_shutdown` |
| `browser_use/agent/service.py:880-1046` | `_capture` |
| `browser_use/agent/loop.py:837-838` | `_projected` |
