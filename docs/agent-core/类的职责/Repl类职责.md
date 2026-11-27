# `Repl` 类职责分析

> 源码位置: `browser_use/repl/session.py`（类定义第 304-595 行；它依赖的模块级常量与函数在同一文件第 40-301 行）
> 对端: `browser_use/repl/worker.py` 的 `main`（第 1223-1335 行）与 `_ask_parent`（第 942-960 行）

---

## 📋 **类作用**

`Repl` 是 REPL worker 的父进程一侧（模块 docstring 原话：`Parent side of the REPL worker (worker.py)`）。模型写的 Python 不在 agent 进程里执行，而是由 `Repl` 启动一个 worker 子进程去跑；`Repl` 负责这个子进程的启动、替换、关闭，以及两边之间的全部通信：

1. **进程隔离**：worker 只拿到白名单环境变量（`worker_env`，第 78-87 行）；cell 超时、运行被取消或 worker 退出时，杀掉整棵进程树再重启。Python 变量丢失，文件和浏览器状态保留。
2. **代答**：cell 里调用 `search()`、`downloads()`、`rotate_proxy()`、`report_issue()` 时，worker 发消息请父进程代为执行并回一行结果，搜索和换代理用到的 API key 因此不进入 worker。
3. **失联恢复**：cell 报 `BrowserConnectionLost` 时调用 `reattach` 重启 browser-harness daemon；浏览器换了一台就重启 worker。
4. **输出整修**：把域名拦截通知放到 cell 输出最前面，并把 `output`、`error`、`value`、`error_message` 里的密钥值替换成 `<secret:name>`。

与 worker 的 JSON 行协议（每条消息一行 JSON；worker 主动回连 `127.0.0.1` 临时端口，用随机 token 自证）：

| 方向 | 时机 | 消息 | 源码 |
|------|------|------|------|
| worker → `Repl` | 连接后第一行 | token | `worker.py` L1233；本文件 L371-L375 校验 |
| `Repl` → worker | 校验通过后 | `{"secrets", "search", "downloads", "rotate_proxy", "rotate_proxy_cdp"}` | L433-L441 |
| worker → `Repl` | 命名空间装好后 | `{"type": "ready"}` | `worker.py` L1262；本文件 L442-L443 只判非空 |
| `Repl` → worker | 每次 `call` | `{"op", "code", "n"}`，`op` 为 `exec` 或 `eval` | L553-L554 |
| worker → `Repl` | cell 执行中途 | `{"type": "search" 等四种, "args": {...}}` | `worker.py` L950；本文件 L561-L566 |
| `Repl` → worker | 代答 | `{"value": ...}` 或 `{"error": ...}` | L573-L574 |
| worker → `Repl` | cell 结束 | `{"type": "result", "n", "output", "error", "value", "images", ...}` | `worker.py` L1322-L1335；本文件 L576-L579 |

`worker.py` 的模块 docstring（L6-L8）只列了 `search`、`downloads`、`feedback` 三种中途消息；实际代码里还有 `rotate_proxy`（`worker.py` L1045、L1249-L1251），以代码为准。

---

## 🏗️ **类定义**

```mermaid
classDiagram
    class Repl {
        +Path workspace
        +dict env
        +str mode
        +list secrets
        +bool highlight_actions
        +bool rotate_proxy_cdp
        +Callable reattach
        +Callable after_cell
        +Callable search
        +Callable downloads
        +Callable rotate_proxy
        +Callable feedback
        +Path state
        +int n
        +int start_ns
        +Popen~bytes~ proc
        +int job
        +StreamReader reader
        +StreamWriter writer
        +AbstractEventLoop loop
        -finalize _reaper
        -Lock lock
        -AbstractEventLoop _lock_loop

        +__init__(workspace, env, mode, secrets, reattach, after_cell, search, downloads, rotate_proxy, rotate_proxy_cdp, highlight_actions, feedback) None
        +start() None
        +close() None
        +call(op, code, timeout) dict
        -_start() None
        -_call(op, code, timeout) dict
        -_search(args) dict
        -_downloads() dict
        -_rotate_proxy(args) dict
        -_feedback(args) dict
    }
```

### 属性

| 属性 | 类型 | 访问 | 说明 |
|------|------|------|------|
| `workspace` | `Path` | public | 工作区目录，worker 的 `cwd`（第 404 行） |
| `env` | `dict[str, str]` | public | 传给 worker 的额外环境变量，来自 `Browser.start()`；换了浏览器时在 `call` 里被替换（第 479 行） |
| `mode` | `str` | public | `'default'` 或 `'ultrafast'`，由 `check_mode` 校验 |
| `highlight_actions` | `bool` | public | 是否给点击、输入加高亮括号，经 `BU_HIGHLIGHT_ACTIONS` 传给 worker |
| `rotate_proxy_cdp` | `bool` | public | worker 是否先走 CDP 的 `BrowserUse.setProxy`，再回退到父进程 |
| `reattach` | `Callable[[], Awaitable[Any]] \| None` | public | daemon 失联后的重启回调（`Browser.reattach`） |
| `after_cell` | `Callable[[], Awaitable[tuple[list[str], int]]] \| None` | public | 每个 `exec` 之后的回调（`Browser.after_cell`），返回通知与拦截数 |
| `search` | `web.WebSearch \| None` | public | 在父进程执行搜索的可调用对象，`None` 表示未开启 |
| `downloads` | `Callable[[], Awaitable[list[dict]]] \| None` | public | 列出已下载文件的回调 |
| `rotate_proxy` | `Callable[[str \| None], Awaitable[dict]] \| None` | public | 调云端 API 换代理的回调 |
| `feedback` | `Callable[[dict], str] \| None` | public | `report_issue()` 的处理方（`RunReports`） |
| `secrets` | `list[tuple[str, str, str \| None]]` | public | `scoped_secrets()` 的结果：`(name, value, domain 模式或 None)` |
| `proc` | `subprocess.Popen[bytes] \| None` | public | worker 进程；`None` 表示未启动或已关闭 |
| `job` | `int \| None` | public | Windows Job Object 句柄，非 Windows 为 `None` |
| `_reaper` | `weakref.finalize \| None` | private | `Repl` 没被 `close()` 就被回收时的兜底 |
| `loop` | `asyncio.AbstractEventLoop \| None` | public | 启动当前 worker 的事件循环，用来发现"换了事件循环" |
| `state` | `Path` | public | `workspace / '.browser-use'`，放 cell 输出、日志、checkpoint |
| `n` | `int` | public | cell 编号，从工作区已有文件的最大编号接续 |
| `lock` | `asyncio.Lock` | public | 让并行的 `call` 一次只跑一个 cell |
| `start_ns` | `int` | public | 启动 worker 的累计耗时（纳秒），供遥测 |
| `_lock_loop` | `asyncio.AbstractEventLoop \| None` | private | `lock` 所服务的事件循环，换循环时重建锁 |
| `reader` | `asyncio.StreamReader` | public | 与 worker 的通道，握手成功后才赋值（第 432 行） |
| `writer` | `asyncio.StreamWriter` | public | 同上；`close()` 用 `getattr(self, 'writer', None)` 判断是否存在 |

### 方法

| 方法 | 参数 | 返回值 | 说明 |
|------|------|--------|------|
| `__init__` | `workspace: Path, env: dict[str, str] \| None = None, mode: str \| None = 'default', secrets: Secrets \| None = None, reattach=None, after_cell=None, search=None, downloads=None, rotate_proxy=None, rotate_proxy_cdp=False, highlight_actions=False, feedback=None` | `None` | 登记配置与回调，不启动 worker |
| `start` | — | `None` | 在独立的 `contextvars.Context` 里跑 `_start`，并累计启动耗时 |
| `close` | — | `None` | 关通道、杀 worker 进程树；幂等 |
| `call` | `op: str, code: str, timeout: float` | `dict[str, Any]` | 公开入口：加锁、调 `_call`、失联重连、`after_cell`、脱敏 |
| `_start` | — | `None` | 启动 worker 子进程并完成握手 |
| `_call` | `op: str, code: str, timeout: float` | `dict[str, Any]` | 下发一个 cell，处理超时、代答、取消 |
| `_search` | `args: Any` | `dict[str, Any]` | 代答 `search()`，总时限 `web.SEARCH_TIMEOUT_S` |
| `_downloads` | — | `dict[str, Any]` | 代答 `downloads()`，60 秒时限 |
| `_rotate_proxy` | `args: Any` | `dict[str, Any]` | 代答 `rotate_proxy()`，60 秒时限 |
| `_feedback` | `args: Any` | `dict[str, Any]` | 代答 `report_issue()`，永不抛错；同步方法 |

---

## 🔍 **核心方法详解**

### `__init__`（第 315-350 行）

**作用**: 登记配置、回调和密钥并初始化进程状态；此时 worker 还没有启动。

**逻辑流程：**
```
workspace、env（空则 {}）、mode（check_mode 校验）
  │
  ├── 保存回调与开关；secrets 经 scoped_secrets() 变成 (name, value, domain 模式或 None)
  ├── proc、job、_reaper、loop 置 None；state = workspace/.browser-use
  └── n = cells/*.txt 的最大编号；lock = asyncio.Lock()；start_ns = 0
```

**关键代码：**
```python
		self.secrets = scoped_secrets(secrets)  # (name, value, domain pattern or None)
# ……（第 335-345 行：Popen 的选型说明、进程字段与 state 目录，此处省略）……
		cells = (p.stem for p in (self.state / 'cells').glob('*.txt'))
		self.n = max((int(c) for c in cells if c.isdigit()), default=0)
```

**设计要点：**
- `reader`、`writer` 不在这里创建，`close()` 因此用 `getattr(self, 'writer', None)` 兼容从未启动成功的情况（第 454 行）。
- 用同步的 `subprocess.Popen` 而非 asyncio 子进程，避免 child watcher 绑定到某个事件循环（第 335-337 行注释）；`n` 接续已有编号，新 REPL 不覆盖早先 cell 的输出文件（第 344-345 行注释）。

---

### `_start`（第 361-451 行）

**作用**: 启动 worker 子进程并完成握手，建立 `reader` / `writer` 通道。

**逻辑流程：**
```
check_loop() ──▶ await self.close()：先杀上一个 worker 的进程组或 Job
  │
  ▼
监听 127.0.0.1:0 并生成 token；env = worker_env(self.env) + 端口、token、父 pid 等
  │
  ▼
Popen 启动 browser_use.repl.worker（独立进程组；Windows 另建 Job Object），登记进程并挂退出兜底
  │
  ├── 60 秒内没回连或没通过 token 校验 ──▶ RuntimeError('REPL worker failed to start ...')
  ▼
self.reader, self.writer = 连接；写一行 init；再读一行 ready，空则 ConnectionError
  │
  └── 任何 BaseException ──▶ await self.close() 后抛出
```

**关键代码：**
```python
		env = worker_env(self.env)
		env.update(BH_TAB_MARKER='0', BU_STATE_DIR=str(self.state), BU_REPL_PORT=str(port), BU_REPL_TOKEN=token)
# ……（第 383-402 行：其余环境变量、打开日志、self.proc = subprocess.Popen( 的起始行，此处省略）……
				[sys.executable, '-P', '-m', 'browser_use.repl.worker'],
				cwd=self.workspace,
# ……（第 405-408 行：stdin、stdout、stderr、env 四个参数，此处省略）……
				# Own process group, so a reset kills the cell's subprocesses too.
				**(
					{'creationflags': subprocess.CREATE_NEW_PROCESS_GROUP}  # type: ignore[attr-defined]
					if sys.platform == 'win32'
					else {'start_new_session': True}
				),
```

**设计要点：**
- **token 自证**：`on_connect` 等第一行最多 10 秒，`hmac.compare_digest` 不符就关连接（L371-L377）；不依赖继承的文件描述符，三个平台一致（模块 docstring L3-L4）。
- **失败不留半成品**：`except BaseException` 一律先 `close()`，并把 `TimeoutError`、`ConnectionError` 换成指向 `worker.log` 的 `RuntimeError`（L444-L448）。
- **三道退出兜底**：`weakref.finalize`（L420-L421）、`_install_cleanup()` 注册的退出清理（L422-L424）、worker 自己的 `_watch_parent`（`worker.py` L1176-L1195）。
- **未确认**：`check_loop` 的 docstring 说 Windows 的 `SelectorEventLoop` 起不了这个子进程（L69-L70），但实际用的是同步 `subprocess.Popen`（L401）；本模块内没有看到必须 `ProactorEventLoop` 的调用，这个检查在当前实现下是否仍然必要未确认。

---

### `call`（第 470-501 行）

**作用**: 公开入口。加锁调用 `_call`，然后处理失联重连、`after_cell` 通知和脱敏。

**逻辑流程：**
```
当前事件循环 ≠ _lock_loop ──▶ 新建 Lock
  │
  ▼
async with self.lock：r = await self._call(op, code, timeout)
  │
  ├── error_type == 'BrowserConnectionLost' 且有 reattach
  │     ├── reattach 返回的 env 与 self.env 不同 ──▶ 换了浏览器：self.env = env，close() 杀掉 worker
  │     ├── env 相同 ──▶ 只在 error 后追加"daemon 已重启，请重试"
  │     └── reattach 抛异常 ──▶ error 追加原因，browser_gone = True（下一轮只交付）
  ├── 有 after_cell 且 op == 'exec' ──▶ 通知插到 output 最前，拦截数累加到 stats.events
  ▼
返回 r，其中 output、error、value、error_message 经 redact() 脱敏
```

**关键代码：**
```python
			r = await self._call(op, code, timeout)
			if r.get('error_type') == 'BrowserConnectionLost' and self.reattach is not None:
				try:
					env = await self.reattach()
					if isinstance(env, dict) and env != self.env:  # another daemon (a new browser): the worker must use it
						self.env = env
						await self.close()
# ……（第 481-500 行：三种重连结果下往 r['error'] 追加说明，以及 after_cell 的通知与拦截计数，此处省略）……
		return {**r, **{k: redact(r.get(k), self.secrets) for k in ('output', 'error', 'value', 'error_message')}}
```

**设计要点：**
- `call` 自己不重试 cell：重连后只把说明追加到 `error` 返回，由模型决定是否重试（L485-L488 的文案 `retry; check the page state first`）。
- 通知放最前面：源码注释说明，被拦截的点击之后，cell 自己的输出（标题是被拦域名的错误页）可能读起来像成功落地（L495-L496）。
- `images` 不在这四个字段里。模块 docstring 明确：worker 返回的文本已脱敏，但截图和 `js()` 读取输入框都可能暴露已输入的密钥，这不是沙箱（L6-L12）。
- 并发有两层保证：`agent/loop.py` L1218 的 `Tool(python, ..., sequential=True)` 与这里的锁（L348 注释）。`sequential` 的确切语义属于 Pydantic AI，外部依赖行为，未在本仓库确认。

---

### `_call`（第 544-595 行）

**作用**: 下发一个 cell 并等它的结果；负责启动检查、cell 中途的代答、超时与取消。

**逻辑流程：**
```
worker 没启动、已退出，或在别的事件循环上启动的（moved）──▶ await self.start()
  │
  ▼
n += 1；写一行 {"op", "code", "n"}；在 asyncio.timeout(timeout) 内循环读行
  │
  ├── 空行 ──▶ ConnectionError('worker exited')
  ├── type 是 search / downloads / rotate_proxy / feedback ──▶ 父进程代答一行，继续读
  └── n 等于本次编号 ──▶ moved 时在 output 前加 RESTARTED 说明，返回 msg
        ▼
超时或 worker 退出 ──▶ await self.close()，读 cell 输出文件头部并 clip()
  │                    返回 error_type 为 CellTimeout 或 WorkerExited 的字典
  └── CancelledError ──▶ await self.close()，原样重抛
```

**关键代码：**
```python
			moved = self.proc is not None and self.loop is not asyncio.get_running_loop()
			if moved or self.proc is None or self.proc.poll() is not None:
				await self.start()
# ……（第 550-575 行：编号加一、写请求行、循环读行与四种代答，此处省略）……
						if msg.get('n') == n:  # never hand one call another call's answer
							if moved:
								msg['output'] = f'[{RESTARTED.format(why="This run uses a new event loop")}]\n{msg["output"]}'
							return msg
# ……（第 580-592 行：超时或 worker 退出时 close() 并返回说明字典，此处省略）……
		except asyncio.CancelledError:  # the whole run was cancelled or timed out: the cell may still be running
			await self.close()
			raise
```

**设计要点：**
- **一个清理边界**：启动、发送、等待任何一步被打断都走 `close()`，不留"半用"的 worker（L545 注释）。
- **超时的输出仍然有用**：cell 的 stdout/stderr 由 worker 落到 `cells/NNNN.txt`，超时后父进程用 `_head()` 只读开头 `MAX_OUTPUT_CHARS + 1` 个字符再 `clip()`（L208-L219、L580-L592）；这个返回值没有 `stats` 键，`call` 用 `r.setdefault('stats', {})` 兼容（L499）。
- **代答计入 cell 时限**：代答发生在 `asyncio.timeout(timeout)` 块内（L555-L575），cell 里的一次慢搜索会吃掉自己的 cell 预算；`_search` 另有总时限 `web.SEARCH_TIMEOUT_S`（`search.py` L22，25 秒）。
- **编号防串线**：worker 的每个结果都带回 `n`，父进程只认本次编号（L576 注释），被取消却没死透的旧 cell 迟到的答案不会交给下一次调用。

---

## 🎨 **设计亮点**

1. **回连加 token 的传输**: worker 主动连临时端口并用 `hmac.compare_digest` 校验 token，不继承文件描述符，Windows、macOS、Linux 行为一致（模块 docstring L3-L4、L366-L379）。
2. **杀整棵进程树**: POSIX 杀进程组（`start_new_session=True`），Windows 用 `KILL_ON_JOB_CLOSE` 的 Job Object 加 `taskkill /T`（L222-L237、L261-L301），cell 起的子进程不会比 worker 活得久。Windows 这部分行为取自源码注释，本次只读分析未实际验证。
3. **密钥留在父进程**: 环境变量白名单（L43-L53、L78-L87）加代答协议（L561-L575）；返回的文本按密钥的多种编码形式脱敏（`secret_forms`，L158-L183）。
4. **换循环就重建**: 锁和流绑定在创建它们的事件循环上；`call` 换了循环就换锁（L471-L472），`_call` 发现 worker 来自别的循环就重启它并在输出前加说明（L547-L549、L577-L578）。
5. **启动不拖住调用方**: `start()` 在全新的 `contextvars.Context` 里跑 `_start`，避免 socket 读取器持有的上下文让已被丢弃的 `Agent` 无法回收（L353-L357）。
6. **工作区隔离**: worker 用 `-P` 启动并把 `BH_AGENT_WORKSPACE` 指向本次运行的状态目录，工作区里的 `json.py` 不会遮蔽标准库，用户全局的 `agent_helpers.py` 也不会被执行（L386-L388、L402-L403）。

---

## 🔗 **与其他类的协作**

```mermaid
graph LR
    PY["python 工具与 finish_from_repl"] -->|call| RP["Repl"]
    AG["Agent"] -->|创建与关闭| RP
    SS["Session"] -->|deps 里的 repl| RP
    RP -->|Popen 与 JSON 行协议| WP["REPL worker 子进程"]
    RP -->|reattach 与 after_cell| BR["Browser"]
    RP -->|search downloads rotate_proxy feedback| CB["父进程内的回调"]
    WP -.->|cell 结果| RP
```

| 协作类/函数 | 关系 | 协作方式 |
|-----------|------|---------|
| `browser_use.repl.worker`（`main`，`worker.py` L1223-L1335） | 跨进程对端 | `Repl` 用 `Popen` 启动它，双方按 JSON 行协议通信；`_ask_parent`（L942-L960）是 `_call` 代答逻辑的对端，只允许主线程调用 |
| `python` 工具、`finish_from_repl`（`agent/loop.py` L176-L210、L337-L357） | 调用方 | `repl.call('exec', ...)` 与 `repl.call('eval', ...)`；另外读取 `repl.workspace`、`repl.state`、`repl.secrets`、`repl.search`、`repl.mode`、`repl.start_ns` |
| `Session`（`agent/loop.py` L128-L173） | 持有 | `Session.repl: Repl`，作为 Pydantic AI 的 `deps` 下发给各工具 |
| `Agent`（`agent/service.py` L532-L552） | 创建与关闭 | 构造时注入回调：`Browser` 的 `reattach`、`after_cell`、`rotate_proxy`，以及 `Agent` 自己的 `_search`、`_list_downloads`、`_reports`（L544、L551）；`_shutdown()` 与 `close()` 里 `await repl.close()`（L703-L722） |
| `Browser`（`browser/browser.py`） | 回调注入 | `reattach()`（L795-L805）、`after_cell()`（L1080-L1091）、`rotate_proxy`（L1306）；`_stop_all()` 先调 `kill_workers()`（L508-L511） |
| 模块级函数 | 依赖 | `check_loop`、`worker_env`、`scoped_secrets`、`redact`（经 `secret_forms` 与 `redact_forms`）、`clip`、`_head`、`_exited`、`_kill_tree`、`_end_worker`、`_job_for`、`kill_workers` |

---

## 📊 **生命周期**

- **创建时机**: `Agent._run()` 在浏览器启动之后，`self._repl is None or env != self._repl.env` 时新建（`agent/service.py` L532-L552），替换旧实例前先 `await self._repl.close()`（L536）。此时只是登记配置，worker 还没启动。
- **使用场景**: 第一次 `call()` 时由 `_call` 触发 `_start()`（L548-L549）。之后 `python` 工具每个 cell 调一次 `call('exec', ...)`（`agent/loop.py` L192），`finish_from_repl` 调 `call('eval', ...)`（L339）。`Browser(keep_alive=True)` 时同一个 `Repl` 跨多次 run 复用。
- **worker 级别的销毁与重建**: cell 超时、`CancelledError`、worker 退出、换了事件循环、失联后换了浏览器，都会 `close()` 杀掉 worker，下一次 `call` 再启动；`Repl` 对象本身不变。
- **销毁时机**: `Agent._shutdown()` 或 `Agent.close()` 调 `await repl.close()`（`agent/service.py` L703-L722）；进程退出时 `atexit` 注册的 `_stop_all` 先调 `kill_workers()`（`browser/browser.py` L508-L511）；`Repl` 没被 `close()` 就被回收时由 `_reaper` 结束 worker（L340、L420-L421）。
---

## 📝 **总结**

| 方法 | 触发条件 | 目的 | 核心机制 |
|------|---------|------|---------|
| `__init__` | `Agent._run()` 新建 `Repl` | 登记配置 | 校验 `mode`、整理 secrets、接续 cell 编号；不启动 worker |
| `start` / `_start` | 首次 `call()`，或 worker 已死、换了事件循环 | 启动 worker 并握手 | 监听 `127.0.0.1` 临时端口加 token；`Popen` 独立进程组；60 秒超时 |
| `call` | `python` / `finish_from_repl` | 执行一个 cell | 加锁 → `_call` → 失联重连 → `after_cell` → 脱敏 |
| `_call` | `call` | 下发请求并等待结果 | `asyncio.timeout`；中途代答；超时或取消时 `close()` |
| `_search` / `_downloads` / `_rotate_proxy` / `_feedback` | cell 中途的 `ask()` | 父进程代答 | 密钥不出父进程；各自带时限 |
| `close` | 超时、取消、`Agent._shutdown()`、GC 兜底 | 结束 worker | 杀整棵进程树（进程组，或 Job Object 加 `taskkill /T`） |
