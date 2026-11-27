## `Repl.call`、`Repl._call` 与 worker 的 `main` 方法逻辑梳理

> 源码位置: `browser_use/repl/session.py`：`call` 第 470-501 行，`_call` 第 544-595 行，父进程代答的第 503-542 行，`clip` 第 208-210 行；`browser_use/repl/worker.py`：`main` 的 cell 循环第 1263-1335 行，`_pump` 第 1104-1121 行。所属 Phase: [4-工具执行](../4-工具执行.md) 的子步骤 3。

### 📋 **方法作用**

一次 cell 的完整往返：父进程把请求发给 worker 子进程，worker 执行代码并把输出落盘，再把结果送回来。它负责锁、时限、中途代答、超时后的清理，以及把浏览器失联转成给模型看的说明。

---

### 🔄 **主要逻辑流程**

#### **父进程：`call`**

**1️⃣ 加锁，并在换了事件循环时重建锁（第 471-474 行）**
```python
		if self._lock_loop is not (loop := asyncio.get_running_loop()):  # reused from a new loop (asyncio.run per run)
			self.lock, self._lock_loop = asyncio.Lock(), loop
		async with self.lock:
			r = await self._call(op, code, timeout)
```
- 同一时刻只有一个 cell 在执行。模型在一次响应里发出的多个 `python` 调用在这里排队。
- 这把锁服务于它第一次被使用时所在的事件循环。`run_sync()` 的多次运行复用同一个循环；换了循环时锁必须重建（源码注释：`asyncio.run per run`）。

**2️⃣ 调用 `_call`（第 474 行）**：见下面“父进程：`_call`”。

**3️⃣ 浏览器失联（第 475-491 行）**
```python
			if r.get('error_type') == 'BrowserConnectionLost' and self.reattach is not None:
				try:
					env = await self.reattach()
					if isinstance(env, dict) and env != self.env:  # another daemon (a new browser): the worker must use it
						self.env = env
						await self.close()
```
- worker 报告 `BrowserConnectionLost` 时调用 `reattach`（即 `Browser.reattach`）重启 daemon。
- 重启后换了一台浏览器（`env` 变了）：更新 `env` 并关闭 worker，下一次调用时用新的环境启动。
- 同一台浏览器：只在错误后面追加一句“daemon 已重启，请重试”。
- 重连本身抛异常：追加原因并置 `r['browser_gone'] = True`（第 489-491 行）。子步骤 2 据此写入 `budget_hit`，下一轮只交付。

**4️⃣ `after_cell`：域名限制的事后检查（第 492-500 行）**
```python
			if self.after_cell is not None and op == 'exec':
				notices, blocks = await self.after_cell()
				if notices:
```
- 只在 `exec` 之后调用（`Browser.after_cell`）。返回的通知放在 cell 输出的**最前面**。注释说明了原因：被拦截的点击之后，cell 自己的输出（标题是被拦域名的错误页）可能读起来像成功落地。
- 拦截数累加到 `stats.events.domain_blocked`。

**5️⃣ 脱敏后返回（第 501 行）**
```python
		return {**r, **{k: redact(r.get(k), self.secrets) for k in ('output', 'error', 'value', 'error_message')}}
```
- 四个文本字段都过 `redact()`。worker 已经脱敏过一遍，这里是第二道。

---

#### **父进程：`_call`**

**6️⃣ 启动检查（第 547-549 行）**
```python
			moved = self.proc is not None and self.loop is not asyncio.get_running_loop()
			if moved or self.proc is None or self.proc.poll() is not None:
				await self.start()
```
- 三种情况需要（重新）启动 worker：还没启动过、已经退出、是在别的事件循环上启动的。
- 整个方法包在一个 `try` 里，注释称之为“一个清理边界”：启动、发送、等待的任何一步被打断，都走 `close()`，不留一个用了一半的 worker（第 545 行）。

**7️⃣ 发送请求（第 550-554 行）**
```python
			self.n += 1
			n = self.n
			try:
				self.writer.write(json.dumps({'op': op, 'code': code, 'n': n}).encode() + b'\n')
				await self.writer.drain()
```
- `n` 是 cell 编号，每个结果都会带着它回来。

**8️⃣ 等待结果，中途代答（第 555-575 行）**
```python
				async with asyncio.timeout(timeout):
					while True:
						line = await self.reader.readline()
						if not line:
							raise ConnectionError('worker exited')
						msg = json.loads(line)
						if msg.get('type') in (
							'search',
							'downloads',
							'feedback',
							'rotate_proxy',
						):  # the cell called one: answered while it waits
```
- 整个等待受 `asyncio.timeout(timeout)` 约束，时限由子步骤 2 算出。
- 读到空行说明 worker 已退出。读到 `search`、`downloads`、`feedback`、`rotate_proxy` 四种消息时，调用对应的代答方法并写回一行结果（第 567-575 行）。这些操作需要 API key，而 key 不在 worker 的环境里。

**9️⃣ 按编号取结果（第 576-579 行）**
```python
						if msg.get('n') == n:  # never hand one call another call's answer
							if moved:
								msg['output'] = f'[{RESTARTED.format(why="This run uses a new event loop")}]\n{msg["output"]}'
							return msg
```

**🔟 超时或 worker 退出（第 580-592 行）**
```python
			except (TimeoutError, ConnectionError) as e:
				await self.close()
				out = self.state / 'cells' / f'{n:04d}.txt'
				why = f'Cell timed out after {timeout:g}s' if isinstance(e, TimeoutError) else 'REPL worker exited'
```
- 先 `close()`：关通道，杀掉 worker 及其整棵进程树。
- 已经写到输出文件里的内容仍然有用：读文件开头（`_head()`，最多读 12,001 个字符）再 `clip()`。
- 返回的字典没有 `stats` 键，`error_type` 是 `CellTimeout` 或 `WorkerExited`，`error` 里是 `RESTARTED` 说明加一句“动作可能已经发生，重试前先检查”。

**1️⃣1️⃣ 取消（第 593-595 行）**
```python
		except asyncio.CancelledError:  # the whole run was cancelled or timed out: the cell may still be running
			await self.close()
			raise
```

---

#### **worker：`main` 的 cell 循环**

**1️⃣2️⃣ 收到请求，重定向输出（`repl/worker.py` 第 1263-1277 行）**
```python
		for line in rfile:
			msg = json.loads(line)
			images.clear()
			out_path = cells / f'{msg["n"]:04d}.txt'
```
- 每个请求一行 JSON。输出文件按 cell 编号命名，放在 `<workspace>/.browser-use/cells/`。
- 随后创建一个管道，启动 `_pump` 线程，并把标准输出与标准错误都重定向到管道的写端（`repl/worker.py` 第 1270-1277 行）。

**📝 `_pump` 边写边脱敏（`repl/worker.py` 第 1104-1121 行）：**
```python
def _pump(rfd: int, path: Path, secrets: list, mode: str = 'w') -> None:
	"""Copy a cell's output pipe into its file, redacting on the way, so secret values never reach the disk even
	when the cell is killed. Holds back only the tail that could be the start of a secret."""
```
- secret 的值不会落盘，即使 cell 中途被杀。cell 里启动的子进程的输出也经过这条管道。

**1️⃣3️⃣ 执行（`repl/worker.py` 第 1278-1292 行）**
```python
			try:
				_back_to_agent_tab()
				if msg['op'] == 'exec':
					_run(_compile(msg['code'], msg['n']), ns, loop)
```
- 先切回 agent 自己的标签页。`exec` 走 `_compile()` 加 `_run()`；`eval` 直接对表达式求值，供 `finish_from_repl` 使用。
- `_compile()` 把末尾的表达式改写成一次打印调用（`repl/worker.py` 第 1137-1145 行），所以 REPL 里“最后一个表达式的值会显示”。
- `_run()` 遇到协程时用事件循环跑完（`repl/worker.py` 第 1148-1151 行）。

```python
			except BaseException as e:  # - the agent sees every failure
				error_type = error_class(e)  # telemetry: a class the model's code defined is 'custom'
				if isinstance(e, (SystemExit, KeyboardInterrupt)):
					error = error_message = f'{type(e).__name__} ignored; the REPL keeps running.'
```
- 任何异常都被接住并记入结果。`SystemExit` 与 `KeyboardInterrupt` 被忽略，REPL 继续运行。

**1️⃣4️⃣ 收尾并回传（`repl/worker.py` 第 1293-1335 行）**
- 恢复标准输出：若 ultrafast 模式下 `bu` 做过动作，打印页面状态；报告验证码求解的结果；提示已开始的下载（`repl/worker.py` 第 1294-1309 行）。
- 等 `_pump` 线程最多 5 秒，读回输出文件的前 12,001 个字符，交给 `clip()` 截断（`repl/worker.py` 第 1314-1317 行）。
- 发送一行结果：`type`、`n`、`output`、`error`、`value`、`images`、`output_file`、`error_type`、`error_message`、`stats`（`repl/worker.py` 第 1322-1335 行）。

---

### 🎯 **设计亮点**

1. **输出走文件，不走管道回传**：worker 被杀之后，已写的输出仍在文件里，父进程能读回一部分。
2. **密钥不出父进程**：需要 key 的操作由父进程代答，worker 只收到结果。
3. **超时杀整棵树**：cell 里启动的子进程一并清理，不会留下一个还在操控浏览器的进程。
4. **编号防串线**：每个结果带着 cell 编号，被取消却没死透的旧 cell 迟到的结果不会交给下一次调用。
5. **两次脱敏**：worker 写文件时一次，父进程返回前一次。

---

### 📊 **返回值结构**

`call()` 返回一个字典：

| 字段 | 类型 | 说明 |
|------|------|------|
| `output` | `str` | cell 的输出，已脱敏并截断到 12,000 字符；域名拦截的通知放在最前面 |
| `error` | `str \| None` | 异常的文本；超时或退出时是 `RESTARTED` 说明 |
| `value` | `Any` | 仅 `eval` 有：表达式的值 |
| `images` | `list[dict]` | 截图，每项含 `data`（base64）与 `media_type` |
| `output_file` | `str` | 输出文件的路径 |
| `error_type` | `str \| None` | 异常类名，或 `CellTimeout`、`WorkerExited` |
| `error_message` | `str \| None` | 给遥测用的一行说明 |
| `stats` | `dict` | helper 与 CDP 调用的计数、事件；超时返回时没有这个键 |
| `browser_gone` | `bool` | 仅重连失败时出现 |

---

### 💡 **典型使用场景**

- 模型写的代码正常结束：worker 回传输出与截图，`Repl.call()` 脱敏后交给 `python` 工具。
- cell 里的死循环跑过了 120 秒：父进程杀掉 worker，读回已写的输出，返回 `CellTimeout`；下一次调用时 worker 重新启动。
- cell 里调用 `search()`：worker 发出请求并等待，父进程用自己的 key 完成搜索后写回结果，cell 继续。

---

### 🔗 **与其他方法的协作**

```mermaid
sequenceDiagram
    participant PY as "python 工具"
    participant RP as "Repl"
    participant WK as "REPL worker"
    participant CB as "父进程回调"

    PY->>RP: call(op, code, timeout)
    RP->>RP: 加锁
    opt worker 未启动或已退出
        RP->>WK: start()：Popen 与 token 握手
    end
    RP->>WK: 一行 JSON：op、code、n
    WK->>WK: 执行 cell，输出经 _pump 脱敏落盘
    opt cell 中途调用 search 等
        WK->>RP: type=search 等四种消息
        RP->>CB: search、downloads、rotate_proxy、feedback
        CB-->>RP: 结果
        RP-->>WK: value 或 error
    end
    WK-->>RP: type=result
    opt 超时或 worker 退出
        RP->>WK: close()：杀进程树
    end
    RP->>CB: after_cell（仅 exec）
    RP-->>PY: 脱敏后的结果字典
```

| 协作方 | 关系 | 说明 |
|--------|------|------|
| `python` 工具 / `finish_from_repl` | 调用方 | 子步骤 2、5 |
| `Repl.start()` / `_start()` | 依赖 | 启动 worker 并握手，`repl/session.py` 第 352-451 行 |
| `Repl.close()` | 依赖 | 关通道、杀进程树，第 453-468 行 |
| `Browser.reattach` | 回调 | 失联时重启 daemon，`browser/browser.py` 第 795-805 行 |
| `Browser.after_cell` | 回调 | 域名限制的事后检查，`browser/browser.py` 第 1080-1091 行 |
| `Repl._search` 等四个代答方法 | 依赖 | 第 503-542 行 |
| worker 的 `main`、`_pump`、`_compile`、`_run` | 跨进程对端 | `repl/worker.py` |
| `redact()`、`clip()`、`_head()` | 依赖 | 脱敏与截断 |

```
python 工具
  │
  └── Repl.call(op, code, timeout)
        ├── 加锁
        ├── Repl._call
        │     ├── 需要时 start()
        │     ├── 写请求行
        │     ├── asyncio.timeout 内读行：代答 / 按编号取结果
        │     └── 超时或退出 ──▶ close() ──▶ 读输出文件开头 ──▶ 说明字典
        ├── BrowserConnectionLost ──▶ reattach
        ├── after_cell（仅 exec）
        └── redact 四个字段 ──▶ 返回
```

---

## 📂 **相关文件**

| 文件 | 作用 |
|------|------|
| `browser_use/repl/session.py:208-219` | `clip`、`_head` |
| `browser_use/repl/session.py:352-468` | `start`、`_start`、`close` |
| `browser_use/repl/session.py:470-501` | `call` |
| `browser_use/repl/session.py:503-542` | 四个代答方法 |
| `browser_use/repl/session.py:544-595` | `_call` |
| `browser_use/repl/worker.py:1104-1121` | `_pump` |
| `browser_use/repl/worker.py:1137-1151` | `_compile`、`_run` |
| `browser_use/repl/worker.py:1263-1335` | `main` 的 cell 循环 |
