# `RunRecorder` 类职责分析

> 源码位置: `browser_use/telemetry/recorder.py`（类定义第 107-322 行；内部数据结构 `Step` 第 43-104 行；模块级辅助函数第 325-433 行）

---

## 📋 **类作用**

`RunRecorder` 是一次 `Agent.run()` 的内存计时记录器。它在 agent 的执行路径上被各处钩子调用，每次只做 O(1) 的内存更新（记一个时间点、追加一个 `Step`、累加一个计数），记下“时间花在哪里、模型请求成败如何、每一步跑了哪些 cell、重试了多少次”；运行结束后，`build()` 在遥测线程里一次性把记录组装成 `agent_event` 的 v3 字段。它只记名字和数字——工具名、helper 名、主机名、异常类名、毫秒数——不记任何文本内容（模块 docstring 第 1-7 行）。

---

## 🏗️ **类定义**

```mermaid
classDiagram
    class RunRecorder {
        +int t0
        +frozenset known
        +str model
        +bool gateway
        +Counter ms
        +List~Step~ steps
        +Counter retries
        +List model_fails
        +List compactions
        +Counter response_models
        +int attempts
        +int length_finishes
        +int revisits
        +tuple first_nav
        +int first_ok_ms
        +str where
        +float cost_search
        +float cost_compaction
        -int _att
        -int _ttft
        -int _failed
        -int _pending_ev
        -int _delivery

        +attempt_start() None
        +first_event() None
        +attempt_ok(response, finalizing) None
        +attempt_failed(error) None
        +cell_start() None
        +cell(r, code, d, vision) None
        +retry(cause) None
        +compaction(kind, d, before, after, ok) None
        +phase(name, d) None
        +delivery() None
        +loop_ended() None
        +build(stats, total_ms, limit, top_n) dict
        -_models() Counter
        -_model_name(name) str
    }
```

### 属性

| 属性 | 类型 | 访问 | 说明 |
|------|------|------|------|
| `t0` | `int` | public | 记录起点（`perf_counter_ns` 纳秒），所有相对时间以它为基准 |
| `known` | `frozenset[str]` | public | browser-use 或开发者起的工具名: `DELIVER`、`python` 与自定义工具名；不在此集合的工具调用记为 `'invalid'` |
| `model` | `str` | public | 配置的模型名，供 `_model_name()` 判断响应自报的模型名 |
| `gateway` | `bool` | public | 是否经 bu-fast 网关；为真时响应的模型名原样保留 |
| `ms` | `Counter` | public | 阶段名 → 纳秒: model、ttft、cells、helpers、waits、cdp、compaction、retry_sleep、preflight、browser_start、repl_start、delivery、shutdown |
| `steps` | `list[Step]` | public | 每次成功的模型响应对应一条 |
| `retries` | `Counter` | public | 重试原因 → 次数 |
| `model_fails` | `list[list[Any]]` | public | `[步序号, 毫秒, 异常类, provider 错误码]`，至多 30 条；异常类留到 `build()` 再检查 |
| `compactions` | `list[list[int]]` | public | `[步序号, 类型, 毫秒, 压缩前 token, 压缩后 token, 是否成功]`，至多 20 条 |
| `response_models` | `Counter` | public | 响应自报的模型名 → 次数 |
| `attempts` | `int` | public | 模型请求尝试次数，成功与失败都计 |
| `length_finishes` | `int` | public | 结束原因为 `'length'` 的响应数 |
| `revisits` | `int` | public | 重复导航数之和（导航到 worker 已见过的 URL，忽略 `#` 片段），输出为 `revisit_navs` |
| `first_nav` | `tuple[int, int] \| None` | public | 第一次发生导航的 `(步序号, 毫秒)` |
| `first_ok_ms` | `int \| None` | public | 第一次“无错且有导航或交互”的 cell 的毫秒时刻 |
| `where` | `str \| None` | public | `'model'` 或 `'cell'`: 正在运行的是哪一个（run 异常结束时据此定位阶段），空闲为 `None` |
| `cost_search` | `float \| None` | public | 网页搜索费用（美元），由 `run()` 填入（`agent/loop.py` 第 1361 行） |
| `cost_compaction` | `float \| None` | public | 压缩摘要的费用（美元），由 `run()` 填入（`agent/loop.py` 第 1363 行） |
| `_att` | `int` | private | 当前这次模型请求尝试的起点 |
| `_ttft` | `int` | private | 当前这次尝试的首事件耗时（纳秒），`-1` 表示尚未收到 |
| `_failed` | `int` | private | 自上一次成功响应以来失败的尝试数 |
| `_pending_ev` | `int` | private | 留给下一条 `Step` 的事件位（例如这次请求之前发生的客户端压缩） |
| `_delivery` | `int \| None` | private | 交付轮开始的时刻，`loop_ended()` 用它结算 `ms['delivery']` |

### 方法

| 方法 | 参数 | 返回值 | 说明 |
|------|------|--------|------|
| `__init__` | `tools: frozenset[str] = frozenset()`、`model: str = ''`、`gateway: bool = False` | `None` | 记下起点 `t0`，初始化全部计数器、列表与状态位（第 111-130 行） |
| `attempt_start` | 无 | `None` | 一次模型请求开始：记起点，`where = 'model'`（第 134-135 行） |
| `first_event` | 无 | `None` | 流式请求的首事件到达：只记第一次（第 137-140 行） |
| `attempt_ok` | `response: ModelResponse`、`finalizing: bool` | `None` | 请求成功：计时、新建 `Step`、解析工具调用与服务端压缩项（第 142-172 行） |
| `attempt_failed` | `error: BaseException` | `None` | 请求失败：计时、计失败、留下异常类与错误码（第 174-181 行） |
| `cell_start` | 无 | `None` | 一个 cell 开始：`where = 'cell'`（第 185-186 行） |
| `cell` | `r: dict`、`code: str`、`d: int`、`vision: bool = True` | `None` | 一个 cell 结束：把它的统计并入当前这一步（第 188-245 行） |
| `retry` | `cause: str` | `None` | 某次重试的原因计数加一（第 249-250 行） |
| `compaction` | `kind: str`、`d: int`、`before: int`、`after: int`、`ok: bool` | `None` | 记一次压缩的耗时与前后 token 估计（第 252-256 行） |
| `phase` | `name: str`、`d: int` | `None` | 给某个阶段累加耗时（第 258-259 行） |
| `delivery` | 无 | `None` | 标记交付轮开始，只记第一次（第 261-263 行） |
| `loop_ended` | 无 | `None` | 循环结束：结算交付轮耗时（第 265-267 行） |
| `build` | `stats: RunStats`、`total_ms: int`、`limit: int = MAX_STEPS`、`top_n: int = 50` | `dict[str, Any]` | 在遥测线程里把记录组装成事件字段（第 271-308 行） |
| `_models` | 无 | `Counter` | 响应模型名经 `_model_name()` 归并后的计数（第 310-314 行） |
| `_model_name` | `name: str` | `str` | 判断响应自报的模型名是否可信，不可信归为 `'other'`（第 316-322 行） |

### 内部数据结构 `Step`

`Step`（第 43-104 行）是用 `__slots__` 固定 25 个字段的普通类，由 `attempt_ok()` 在每次成功响应时创建并追加到 `steps`；`_arrays()`（第 410-433 行）把保留下来的 `Step` 展开成 21 个并行数组 `s_*`。

| 分组 | 字段 | 含义 | 对应输出 |
|------|------|------|------|
| 时间 | `t` / `model_ms` / `ttft` | 本次请求相对 `t0` 的起点、耗时、首事件耗时（毫秒；首事件未知为 `-1`） | `s_t` / `s_model_ms` / `s_ttft_ms` |
| 用量 | `inp` / `out` / `cached` / `reason` | 输入、输出、缓存读取 token 数；推理 token 数（未知为 `-1`） | `s_in` / `s_out` / `s_cached` / `s_reason` |
| 响应 | `finish` / `tools` / `ev` | 结束原因；工具名列表（不在 `known` 的记 `'invalid'`）；事件位 | `s_finish` / `s_tools` / `s_ev` |
| cell | `cells` / `cell_ms` / `out_chars` / `imgs` | cell 数、总耗时（毫秒）、输出字符数、图片数（`vision=False` 时记 0） | `s_cells` / `s_cell_ms` / `s_out_chars` / `s_imgs` |
| 耗时细分 | `wait_ms` / `cdp_ms` | 等待类 helper 的耗时、CDP 调用的耗时（毫秒） | `s_wait_ms` / `s_cdp_ms` |
| helper | `helpers` / `checkpoint` | 至多 6 个 helper 名；本步是否调用过 `checkpoint` | `s_helpers`；并决定 `s_kind` 与 `last_progress_step` |
| 页面 | `host` / `nav` / `captchas` / `blocks` / `nav_fails` | 最后所在主机名；导航数；验证码、域名拦截、导航失败的次数 | `s_host` / `s_nav`；其余并入 `host_stats` |
| 错误与比较 | `err` / `code` | 本步最后一个出错 cell 的异常类名（截到 64 字符）；各 cell 代码的滚动哈希，只用于比较、从不发送（第 82 行注释） | `s_err`；`code` 影响 `EV_SAME_CODE` 与 `repeat_code_steps` |

`kind()`（第 85-104 行）按优先级把这一步归类: deliver → captcha → nav → interact → search → files → wait → read → compute → none；没有工具调用的纯文本回复也算 `deliver`（第 88 行注释）。输出为 `s_kind`。

事件位 `ev`（第 35-37 行）: 服务端压缩 1、客户端压缩 2、重试后成功 4、交付轮 8、验证码 16、域名拦截 32、输出被截断 64、新页面 128、与上一步代码相同 256、worker 重启 512、导航失败 1024。

---

## 🔍 **核心方法详解**

### `__init__`（第 111-130 行）

**作用**: 记下起点 `t0`，初始化全部计数器、列表和几个私有状态位；三个参数只服务于“名字是否可信”的判断。

**逻辑流程：**
```
Agent._run()（`agent/service.py` 第 486-487 行）
  │  tools = 自定义工具名集合；model = 配置的模型名；gateway = 是否经 bu-fast 网关
  ▼
__init__: t0 = now()；known = DELIVER | {'python'} | tools；其余计数器、列表与状态位清零
```

**关键代码：**
```python
	def __init__(self, tools: frozenset[str] = frozenset(), model: str = '', gateway: bool = False) -> None:
		self.t0 = now()
		self.known = DELIVER | {'python'} | tools  # tool names browser-use or the developer chose
		self.model, self.gateway = model, gateway
```

**设计要点：**
- `tools` 决定 `known`（工具名白名单），`model` / `gateway` 供 `_model_name()` 判断响应自报的模型名。
- `Session.rec` 自带默认工厂（`agent/loop.py` 第 156 行 `rec: RunRecorder = field(default_factory=RunRecorder)`）: 不传 `rec` 直接调 `run()` 时，得到的是一个不含自定义工具名、模型名为空的记录器。
- 遥测是否开启不影响构造：`Agent._run()` 总是创建它，关闭遥测只是让 `_capture()` 提前返回（`agent/service.py` 第 914-915 行）。

---

### `attempt_ok`（第 142-172 行）

**作用**: 一次模型请求成功后调用：结算这次尝试的耗时，新建一条 `Step`，并把响应里的用量、结束原因、工具调用和服务端压缩项记进去。

**逻辑流程：**
```
Recording.after_model_request(response, session.finalizing)
  │
  ├─ 1. d = now() - _att → ms['model'] += d；attempts += 1；where = None
  ├─ 2. 收到过首事件（_ttft ≥ 0）→ ms['ttft'] += _ttft；否则该步 ttft 记 -1
  ├─ 3. 新建 Step(起点偏移, 耗时, 首事件耗时)，填入 usage 与 finish；finish == 'length' → length_finishes += 1
  ├─ 4. ev = _pending_ev，遍历 response.parts：
  │      ToolCallPart → 工具名在 known 里记原名，否则记 'invalid'
  │      CompactionPart → 置 EV_SERVER_COMPACTION，compactions 追加一条（至多 20）
  ├─ 5. 期间有失败尝试 → 置 EV_RETRIED；finalizing → 置 EV_DELIVERY
  └─ 6. s.ev = ev；_pending_ev 与 _failed 清零；response_models[模型名] += 1；steps.append(s)
```

**关键代码：**
```python
		ev = self._pending_ev
		for p in response.parts:
			if isinstance(p, ToolCallPart):
				s.tools.append(p.tool_name if p.tool_name in self.known else 'invalid')
			elif isinstance(p, CompactionPart) and not ev & EV_SERVER_COMPACTION:
				ev |= EV_SERVER_COMPACTION
				if len(self.compactions) < 20:
					self.compactions.append([len(self.steps) + 1, COMPACTION_KIND['server'], 0, s.inp, -1, 1])
		if self._failed:
			ev |= EV_RETRIED
		if finalizing:
			ev |= EV_DELIVERY
		s.ev, self._pending_ev, self._failed = ev, 0, 0
		self.response_models[response.model_name or ''] += 1
		self.steps.append(s)
```

**设计要点：**
- 只有成功的请求才产生 `Step`；失败尝试不建 `Step`，但耗时已进 `ms['model']`、次数已进 `attempts`。
- 步序号从 1 起，指向同一条 `Step`: 响应到来之前的记录（`attempt_failed()`、`compaction()`）用 `len(self.steps) + 1`，响应之后的 `cell()` 用 `len(self.steps)`。
- `_pending_ev` 暂存“两次响应之间”发生的事件（客户端压缩），在下一条 `Step` 创建时结算。
- 工具名在这里就过白名单，因为 `s_tools` 数组会直接发送；响应的模型名先原样记下，归并推迟到 `build()`。
- 这些钩子“每次尝试各调用一次”是 `Recording` 的设计前提（其 docstring，`agent/loop.py` 第 550-551 行）；Pydantic AI 的钩子触发时机属外部依赖行为，未在本仓库确认。

---

### `attempt_failed`（第 174-181 行）

**作用**: 一次模型请求失败后调用：计入耗时与次数，并留下这次失败的异常类与错误码，供 `build()` 生成 `model_fails`。

**逻辑流程：**
```
Recording.on_model_request_error(error)
  │
  ├─ d = now() - _att → ms['model'] += d；attempts += 1；_failed += 1
  └─ model_fails 不足 30 条 → 追加 [len(steps) + 1, d // MS, type(error), code]
        code：先取 provider_error_code，没有再取 status_code（调用方随后原样 raise error）
```

**关键代码：**
```python
		self._failed += 1
		if len(self.model_fails) < 30:
			code = getattr(error, 'provider_error_code', None) or getattr(error, 'status_code', None)
			self.model_fails.append([len(self.steps) + 1, d // MS, type(error), code])
```

**设计要点：**
- 不建 `Step`，只让下一条成功的 `Step` 带上 `EV_RETRIED`；超过 30 条的失败只计数。
- 存的是异常**类**而不是消息，遥测里不会有错误文本；`build()` 时用 `error_class()` 判断它是否来自 Python、标准库或已安装的包，否则记 `'custom'`（`telemetry/stats.py` 第 467-475 行）。
- 不重置 `where`（保持 `'model'`）；`Agent._capture()` 用 `rec.where` 决定 `error_phase`（`agent/service.py` 第 944 行）。

---

### `cell`（第 188-245 行）

**作用**: `python` 工具每跑完一个 cell 调用一次：把 `Repl.call` 结果里的统计并入当前这条 `Step`（`steps[-1]`），并更新 helper / CDP / 等待耗时和几个“第一次”指标。

**逻辑流程：**
```
python 工具: cell_start() → repl.call() → RunStats.add_cell() → phase('repl_start') → cell(r, code, d, vision)
  │
  ├─ 1. where = None；ms['cells'] += d；还没有 Step → 直接返回
  ├─ 2. s = steps[-1]；s.cells += 1；s.cell_ms += d // MS
  ├─ 3. 遍历 stats['helper_t']（每项 [调用数, 错误数, 纳秒总耗时, 纳秒峰值]）：累加 helper 耗时；
  │      WAITS 里的名字计入 waits；INTERACT 里的置 interacted；'checkpoint' 置 s.checkpoint；helper 名至多记 6 个
  ├─ 4. stats['cdp_t'] 求和 → ms['cdp'] 与 s.cdp_ms
  ├─ 5. r['error'] → s.err = 异常类名（截 64 字符）；属于 RESTARTS（CellTimeout / WorkerExited）→ 置 EV_RESTART
  ├─ 6. 导航数、主机名、输出字符数、图片数（vision 为假记 0）
  ├─ 7. events: 验证码 / domain_blocked / nav_failed → 置事件位并累加；cut、new_pages → 置事件位
  └─ 8. revisits 累加；滚动哈希 s.code；记 first_nav 与 first_ok_ms
```

**关键代码：**
```python
		for name, t in (stats.get('helper_t') or {}).items():
			helper_ns += t[2]
			if name in WAITS:
				wait_ns += t[2]
			interacted = interacted or name in INTERACT
			s.checkpoint = s.checkpoint or name == 'checkpoint'
			if name not in s.helpers and len(s.helpers) < 6:
				s.helpers.append(name)
```
```python
		s.code = hash(code) if s.code is None else hash((s.code, code))
		at = (now() - self.t0) // MS
		if nav and self.first_nav is None:
			self.first_nav = (len(self.steps), at)
		if self.first_ok_ms is None and not r.get('error') and (nav or interacted):
			self.first_ok_ms = at
```

**设计要点：**
- 同一个结果字典 `r` 同时喂给 `RunStats.add_cell()`（`agent/loop.py` 第 193 行）和 `rec.cell()`（第 195 行）: 前者按 helper 名累计整个 run 的计数，后者把耗时与事件归到当前这一步。
- 一次模型响应里的多个 `python` 调用落在同一条 `Step` 上，`s.code` 是它们代码的滚动哈希。
- `python` 工具在 `left <= 0` 时先于 `cell_start()` 返回（`agent/loop.py` 第 185-187 行），这种“没时间跑”的调用不被记录。
- 只留 helper 的名字与耗时，不留参数与代码；`vision=False` 时图片数记 0——此时 `screenshot()` 的图片本来也不会发给模型（`agent/loop.py` 第 136、207-208 行）。

---

### `build`（第 271-308 行）

**作用**: 运行结束后在遥测线程里调用，把整个记录转成 `agent_event` 的 v3 字段：耗时、计数、映射和逐步并行数组。

**逻辑流程：**
```
遥测线程 ProductTelemetry._event()：按 LEVELS 逐级尝试 (200 步, 50 键) → (100, 50) → (50, 20) → (0, 20)，直到事件 ≤ 64 KiB
  │
  ▼
Agent._capture 的 build 闭包 → rec.build(stats, total_ms, steps, keys)
  │
  ├─ 1. ms: 纳秒 → 毫秒
  ├─ 2. _hosts(steps): 补全每步的主机名，并按主机聚合
  ├─ 3. 组装字段: ms_*（ms_other = 总时长 − 已知阶段之和，下限 0）、model_attempts、response_models（_models()）、
  │      retries、model_fails（error_class + _code）、compactions、first_*、nav_*、delivery_turn、
  │      helper_stats / cdp_stats（_timings，取自 RunStats）、host_stats、_struggle(steps)
  ├─ 4. kept: 步数 ≤ limit 时全部；否则前 limit//4 条 + 后 3·limit//4 条；limit == 0 时为空
  └─ 5. tel_steps_dropped = 总步数 − len(kept)；_arrays(kept) 展开成 21 个 s_* 数组
```

**关键代码：**
```python
		head = limit // 4  # 200: the first 50 and the last 150
		kept = steps if len(steps) <= limit else steps[:head] + steps[len(steps) - (limit - head) :] if limit > 0 else []
		out['tel_steps_dropped'] = len(steps) - len(kept)
		out.update(_arrays(kept))
		return out
```

**设计要点：**
- **可重复调用**: `build` 可能被调用多次（上面的 LEVELS 循环，`telemetry/service.py` 第 360-364 行），所以它只读 `self`、每次返回新字典；副作用只有两处且幂等——`_hosts()` 把空的 `host` 补成上一步的 `host`，`_struggle()` 给步骤补上 `EV_SAME_CODE` 位。
- **聚合计全量，逐步数组截断**: `_hosts()`、`_struggle()` 作用于全部 `steps`；只有 `s_*` 并行数组按 `limit` 截断，保留前 1/4 与后 3/4（第 23 行注释；推断：分别对应任务的开头与交付的结尾）。
- **重活离开 agent 路径**: 异常类名检查、provider 错误码规范化、模型名归并、“挣扎”指标计算都放在这里，钩子里只存原始对象。
- 模块级辅助函数（第 325-433 行）: `_code()` 把错误码转成小写，整体匹配 1-40 个 `[a-z0-9_.]` 字符才保留，否则记 `'other'`；`_timings()` 取总耗时最长的前 n 个 `{名: [调用数, 错误数, 毫秒总, 毫秒峰值]}`；`_hosts()` 产出 `{主机: [步数, 出错步数, cell 毫秒, 验证码, 拦截, 导航, 失败导航]}`；`_struggle()` 产出最长连续出错、重复失败 / 重复代码、同主机连续步数、最后一次有进展的步与之后的“浪费步数”；`_arrays()` 展开并行数组。

---

## 🎨 **设计亮点**

1. **O(1) 钩子 + 一次性构建**: agent 路径上只做追加与累加；需要判断与聚合的工作都推迟到遥测线程的 `build()`。
2. **事件位**: 一条 `Step` 用一个整数 `ev` 表达 11 种事件，并行数组 `s_ev` 每步只占一个整数。
3. **隐私内建**: 只记 browser-use、Python 或已安装的包给出的名字；模型编造的工具名记 `'invalid'`，可能是本地路径或自定义端点文本的模型名归为 `'other'`；异常消息与 cell 代码从不进入记录。
4. **分级缩量**: 逐步数组保留前 1/4 与后 3/4，映射取前 n 个键，由 `LEVELS` 逐级下调直到事件装进 64 KiB。
5. **时间线可定位**: `where` 记录 run 结束时正在运行的是模型请求还是 cell，`_capture` 据此给出 `error_phase`。

---

## 🔗 **与其他类的协作**

```mermaid
graph LR
    svc["Agent._run"]
    sess["Session.rec"]
    hooks["Recording / BrowserLoop / Compaction / python 工具"]
    rec["RunRecorder"]
    step["Step"]
    stats["RunStats"]
    cap["_capture 的 build 闭包"]
    ev["AgentTelemetryEvent"]

    svc -->|"创建"| rec
    sess -->|"持有"| rec
    hooks -->|"attempt_* / cell / retry / phase"| rec
    rec -->|"steps 列表"| step
    hooks -->|"add_cell"| stats
    cap -->|"build(stats, total_ms, steps, keys)"| rec
    stats --> cap
    cap -->|"v3 字段"| ev
```

| 协作类 | 关系 | 协作方式 |
|--------|------|---------|
| `Agent`（`agent/service.py`） | 创建者 / 消费者 | `_run()` 第 487 行创建并传入 `Session`；`rec.phase()` 记 preflight / browser_start / shutdown（第 506、522、526、615 行）；`_telemetry_started()` 把 `len(rec.steps)` 交给崩溃标记（第 835 行）；`_capture()` 用 `rec.where` 定 `error_phase`（第 944 行）、用 `rec.known` 过滤工具名（第 986 行）、调用 `rec.build()`（第 996 行） |
| `Session`（`agent/loop.py` 第 156 行） | 持有者 | 字段 `rec: RunRecorder`，作为 Pydantic AI 的 deps 传到各钩子；`run()` 在第 1332 行把它放进 `CURRENT`，第 1350 行复位 |
| `Recording`（`agent/loop.py` 第 549-565 行） | 调用方 | 三个钩子分别调 `attempt_start()`、`attempt_ok()`、`attempt_failed(error)`，后者记完原样 `raise error`；在能力列表里排最后（第 1179、1188、1207 行） |
| `python` 工具（`agent/loop.py` 第 176-210 行） | 调用方 | `cell_start()` → `Repl.call()` → `cell()`，中间 `phase('repl_start', ...)`（第 187-195 行） |
| `BrowserLoop` / `Compaction` / `StreamedRequest`（`agent/loop.py`） | 调用方 | `retry(原因)`、`delivery()`、`phase('retry_sleep', ...)`、`compaction(...)`；`StreamedRequest` 经模块级 `CURRENT`（ContextVar，`recorder.py` 第 40 行）调 `first_event()`（`loop.py` 第 647-648 行） |
| `Step`（`recorder.py` 第 43-104 行） | 组合 | 内部数据结构，`steps` 的元素 |
| `RunStats`（`telemetry/stats.py` 第 558-623 行） | 协作者 | `build()` 读它的 `nav_errors`、`helper_t`、`cdp_stats()`；两者由同一个 cell 结果字典分别喂入 |
| `ProductTelemetry` / `Job`（`telemetry/service.py`） | 消费者 | 遥测线程按 `LEVELS` 调用 `_capture` 的 build 闭包，直到事件不超过 `MAX_BYTES`（第 360-364 行） |
| `AgentTelemetryEvent`（`telemetry/views.py` 第 129-202 行） | 输出目标 | `ms_*`、`s_*` 等字段与 `build()` 的键对应（`agent/service.py` 第 1010 行 `**v3`） |

---

## 📊 **生命周期**

- **创建时机**: `Agent._run()` 开头（`agent/service.py` 第 487 行）`rec = RunRecorder(tools, self._model_name, bool(self._gateway))`，早于模型预检与浏览器启动；随后 `_telemetry_started()`（第 493 行）与 `Session(..., rec=rec, ...)`（第 555-557 行）拿到它。
- **使用场景**: 整个 run 期间在 agent 路径上被各钩子更新（见上表）。遥测关闭时钩子照常运行，只是 `_capture()` 提前返回、`build()` 不会被调用（`agent/service.py` 第 914-915 行）。
- **销毁时机**: 没有显式销毁，`Agent` 实例上不保留 `rec`。`_capture` 把它放进 `meta` 字典、被 `Job` 的 build 闭包捕获（第 620-630、990-1040 行），在遥测线程构建完成后随 `Job` 一起释放（推断：遥测线程对 `Job` 的持有周期未在本次阅读范围内确认）。
---

## 📝 **总结**

| 方法 | 触发条件 | 目的 | 核心机制 |
|------|---------|------|---------|
| `attempt_start` / `attempt_ok` / `attempt_failed` | 每次模型请求尝试 | 记录请求成败与耗时 | 成功才建 `Step`；失败只留异常类与错误码 |
| `cell_start` / `cell` | 每个 `python` 调用 | 把 cell 统计并入当前 `Step` | helper 耗时、CDP 耗时、事件位、滚动哈希 |
| `retry` / `compaction` / `phase` / `delivery` | 各钩子 | 计数与计时 | O(1) 累加 |
| `loop_ended` | 循环结束 | 结算交付轮耗时 | 用 `_delivery` 起点 |
| `build` | 遥测线程里，运行结束后 | 组装 `agent_event` 的 v3 字段 | 只读 `self`；聚合计全量，逐步数组按 `limit` 截断 |
