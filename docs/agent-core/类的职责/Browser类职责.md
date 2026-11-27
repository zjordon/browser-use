# `Browser` 类职责分析

> 源码位置: `browser_use/browser/browser.py`（`class Browser` 定义于第 549-1411 行；行号以提交 `b2a811157`、版本 1.0.9 为准）
>
> 标注约定：未加标注的结论均为**源码确认**。涉及 `browser_harness` 包（`admin.ensure_daemon`、`_ipc` 等）和云服务端的内容写作“外部依赖行为，未在本仓库确认”；由代码结构或源码注释推出、未经运行验证的写作“推断”。

---

## 📋 **类作用**

`Browser` 是 browser-use 1.0 里负责浏览器生命周期的类，0.x 的 `BrowserSession`、`BrowserProfile` 的启动配置被并入这一个类（`browser_use/__init__.py` L61-L62）。它不向 agent 提供页面操作——点击、输入、读 DOM 都在 REPL worker 里由 browser-harness helper 和原生 CDP 完成；它自己发出的 CDP 只用于生命周期管理（关掉多出来的空白页、让 daemon 重新附着 agent 的标签页、设置下载目录、把违规标签页导回 `about:blank`、给 judge 截图）。

职责有三：

1. **决定浏览器从哪来并接上它**：按构造参数分派到云浏览器、自启动的本地 Chrome/Chromium/Edge、用户已打开的 Chrome、任意 `cdp_url` 四种后端，拿到 WebSocket 地址后为它启动（或复用）一个 browser-harness daemon。
2. **给 REPL worker 交付“地址簿”**：`start()` 返回的 `dict[str, str]`（`BU_NAME`、`BU_DOMAINS` 等）是 `Repl` 启动 worker 的输入。
3. **收尾与兜底**：停止 daemon 和浏览器（云浏览器一停就结束计费）、把云下载复制到 workspace，并为进程的各种退出方式（正常 `stop()`、atexit、SIGTERM/SIGHUP、SIGKILL/OOM）各准备一条清理路径，以免留下计费中的浏览器或运行中的 worker。

此外它向 `Repl` 提供三个运行期回调：`after_cell`（域名限制）、`reattach`（daemon 掉线后重启）、`rotate_proxy`（换代理出口 IP）；并作为 0.x 门面保留 `from_system_chrome`、`list_chrome_profiles`、`close` 等名字，访问即抛出带迁移建议的错误。

---

## 🏗️ **类定义**

类图只列决定行为的公开成员和下文详解的私有方法；完整的 43 个实例属性（另含 property `cloud_id`）、43 个方法（另含别名 `close`）见下面两张表。

```mermaid
classDiagram
    direction TB

    class Browser {
        +str kind
        +DomainRules domains
        +bool local
        +str cdp_url
        +bool use_cloud
        +str chrome_profile
        +bool keep_alive
        +bool live_view
        +bool captcha_solver
        +str name
        +str id
        +bool stopped
        +str cloud_id

        +start() dict
        +stop(downloads_dir) List~Path~
        +kill() List~Path~
        +reattach() dict
        +after_cell() Tuple~list, int~
        +rotate_proxy(country) dict
        +list_downloads() List~dict~
        +download_files(dest, skip, out, browser_id, deadline) List~Path~
        +note_downloads(log) None
        +remember_tab() None
        +can_rotate_proxy() bool
        +has_rotate_key() bool

        -_start_locked(replace_gone_cloud) dict
        -_start() dict
        -_ensure_daemon() None
        -_reattach() None
        -_stop_now() bool
        -_stop(downloads_dir) List~Path~
    }

    Agent --> Browser : browser
    Browser --> DomainRules : domains
    Browser --> LocalBrowser : _local
    Browser --> Guard : _guard
    Repl ..> Browser : reattach 与 after_cell 回调
```

### 属性

| 属性 | 类型 | 访问 | 说明 |
|------|------|------|------|
| `kind` | `str` | public | 后端种类：`'cloud'` / `'chromium'` / `'chrome'` / `'cdp'`，由 `_kind()` 归一化（L605） |
| `domains` | `DomainRules` | public | 域名限制规则；为空表示不限制（L633） |
| `local` | `bool` | public | `kind in ('chromium', 'chrome')`，即本地浏览器（L666） |
| `cdp_url` | `str \| None` | public | 用户传入的 CDP 地址（L667） |
| `use_cloud` | `bool` | public | `kind == 'cloud'`（L668） |
| `chrome_profile` | `str \| None` | public | 要复制使用的 Chrome profile 名（L669） |
| `headless` | `bool \| None` | public | 是否无头；`None` 时由 `LocalBrowser` 按“有无显示器”决定（L669） |
| `user_data_dir` | `str \| Path \| None` | public | `'chromium'` 专属的 profile 目录（L669） |
| `executable_path` | `str \| None` | public | 浏览器可执行文件（L670） |
| `keep_alive` | `bool` | public | 为 True 时 `Agent.run()` 结束后不停止浏览器（L671） |
| `live_view` | `bool \| None` | public | 云浏览器 live 链接：`None` 打印、`True` 另外打开、`False` 隐藏（L671） |
| `captcha_solver` | `bool` | public | 云浏览器是否启用验证码求解器（L671） |
| `profile` | `str \| None` | public | 云 profile 的名字或 id（L673） |
| `proxy` | `str \| None` | public | 云代理国家码（小写）；默认 `'us'`，`None` 表示不用代理（L672-L673） |
| `timeout` | `int` | public | 云浏览器存活分钟数，默认 60（L673） |
| `name` | `str \| None` | public | 本实例拥有的 daemon 名；`None` 表示共享默认 daemon（L675） |
| `id` | `str \| None` | public | 云浏览器 id（L676） |
| `live_url` | `str \| None` | public | 云浏览器交互式 live 链接（L677） |
| `cloud_cdp_url` | `str \| None` | public | 云 API 返回的 CDP 地址（L678） |
| `stopped` | `bool` | public | 云浏览器是否已停止；每次启动时重置（L683） |
| `json_page_copies` | `set[str]` | public | 云端把“标签页展示过的 JSON 页面”另存的下载名；复制下载时跳过（L686-L687） |
| `cloud_id` | `str \| None` | public（property） | 云浏览器 id：自己创建的那个，或 `cdp_url` 主机名里的那个（L1273-L1276） |
| `_local` | `LocalBrowser \| None` | private | 本实例启动的 Chrome；运行期间非空（L674） |
| `_llm_key` | `str \| None` | private | 网关模型的 API key，由 `Agent._build` 写入（`agent/service.py` L398）；无其他 key 时用于云调用（L679） |
| `_cloud_key` | `tuple[str, ...]` | private | 创建云浏览器时实际用的 key；之后的 stop 沿用它（L682） |
| `_env` | `dict[str, str] \| None` | private | 已启动时 REPL worker 需要的环境变量；`None` 即未启动（L684） |
| `_daemon_env` | `dict[str, str]` | private | daemon 启动时用的环境；daemon 死掉后据此重启（L685） |
| `_download_records` | `list[dict]` | private | 用过该云会话的所有 Agent 的下载记录，按运行顺序追加（L688-L690） |
| `_download_lines` | `dict[Path, int]` | private | 每个 `downloads.jsonl` 已读到的行数（L691） |
| `_fetched` | `set[str]` | private | 已复制到 workspace 的远端下载路径（L692） |
| `_lock` | `asyncio.Lock` | private | 串行化 start 与 stop，二者绝不交错（L693） |
| `_creating` | `Future \| None` | private | 进行中的云创建 POST；start 被取消后它仍存活（L694） |
| `_create_deadline` | `float` | private | `start()` 与 `stop()` 等待该 POST 的单调时钟截止点（L695） |
| `_stopping` | `asyncio.Future \| None` | private | 被取消的 `stop()` 留下的停止线程（L696） |
| `_stop_mutex` | `threading.RLock` | private | 保证 `_stop_now` 不并发；可重入（L697-L699） |
| `_guard` | `Guard \| None` | private | 域名限制的浏览器级拦截器；运行期间非空（L700） |
| `_watchdog` | `subprocess.Popen \| None` | private | 兜底清理子进程（云或 `cdp_url`）：本进程异常死亡时善后（L701） |
| `_user_tabs` | `dict[str, str] \| None` | private | 首次启动时已显示违规 URL 的用户标签页；sweep 不动它们（L702-L705） |
| `_agent_tabs` | `set[str]` | private | `Browser('chrome')` 下 agent 创建或附着过的标签页 id（L706-L709） |
| `_tabs_file` | `str \| None` | private | 与 worker 共享上述标签页 id 的临时文件（L710） |
| `_user` | `object \| None` | private | 正在使用本实例的 Agent（一次只有一个），由 `Agent.run` 写入（L711） |
| `_agent_tab` | `str \| None` | private | 上次运行结束时 agent 所在的标签页；daemon 重启后重新附着（L712-L713） |
| `_downloads_dir` | `Path \| None` | private | `stop()` 默认复制下载的目录，由 `Agent._run` 写入（`agent/service.py` L517）（L714-L716） |
| `_downloads_session` | `str \| None` | private | 设置过下载目录的浏览器级 CDP session（L717） |

### 方法

| 方法 | 参数 | 返回值 | 说明 |
|------|------|--------|------|
| `__init__` | `kind=None, *, profile, headless, user_data_dir, executable_path, local, use_cloud, cdp_url, keep_alive, cloud_profile_id, cloud_proxy_country_code, cloud_timeout, live_view, captcha_solver, allowed_domains, prohibited_domains, block_ip_addresses, **kwargs` | — | 校验参数、归一化后端、初始化全部状态（L575-L718） |
| `__getattr__` | `name: str` | `Any`（总是抛 `AttributeError`） | 拦截 0.x 的 `BrowserSession` 成员，给出 1.0 的替代写法（L566-L573） |
| `from_system_chrome` | `*args, **kwargs` | `Browser`（classmethod，总是抛错） | 0.x 门面，抛 `AttributeError`（L550-L553） |
| `list_chrome_profiles` | — | `list[dict[str, str]]`（classmethod，总是抛错） | 0.x 门面，抛 `AttributeError`（L555-L564） |
| `start` | — | `dict[str, str]` | 启动或复用 daemon，返回 worker 需要的环境变量；幂等（L720-L724） |
| `reattach` | — | `dict[str, str]` | cell 丢失 daemon 后在同一浏览器上重启；中途被 stop 则抛错（L795-L805） |
| `remember_tab` | — | `None` | keep_alive 运行结束时记下 agent 所在的标签页（L826-L830） |
| `after_cell` | — | `tuple[list[str], int]` | 每个 cell 后的域名限制：返回（给模型的通知，拦截数）（L1080-L1091） |
| `stop` | `downloads_dir: str \| Path \| None = None` | `list[Path]` | 停止 daemon 与浏览器，复制云下载（L1150-L1157） |
| `kill` | — | `list[Path]` | 0.x 门面，等同 `stop()`（L1159-L1162） |
| `close` | — | `list[Path]` | 类属性别名 `close = kill`（L1164） |
| `note_downloads` | `log: Path` | `None` | 读入某次运行的 `downloads.jsonl` 新增的行，更新下载记录（L1261-L1271） |
| `cloud_id` | — | `str \| None` | property：云浏览器 id（L1273-L1276） |
| `can_rotate_proxy` | — | `bool` | `rotate_proxy()` 在本浏览器上是否可用（L1278-L1286） |
| `has_rotate_key` | — | `bool` | REST 路径是否有可用的 API key（L1288-L1292） |
| `rotate_proxy` | `country: str \| None = None` | `dict` | 给同一个云浏览器换代理出口 IP（L1306-L1341） |
| `list_downloads` | — | `list[dict]` | REPL 的 `downloads()`：已完成的下载列表（L1343-L1361） |
| `download_files` | `dest, skip=None, *, out=None, browser_id=None, deadline=None` | `list[Path]` | 把云浏览器下载的文件复制到 `dest`（L1373-L1411） |
| `_start_locked` | `replace_gone_cloud: bool = False` | `dict[str, str]` | `start()` 的锁内实现：首次启动、重启死掉的 Chrome 或重连 daemon（L726-L756） |
| `_close_launch_tab` | — | `None` | 关掉 Chrome 启动时自带的 `about:blank` 标签页（L758-L774） |
| `_send_downloads` | `downloads: Path` | `None` | 让自启动的 Chrome 把下载放到指定目录（L776-L793） |
| `_reattach` | — | `None` | daemon 死掉或连接卡死时，在同一浏览器上重启它（L807-L824） |
| `_screenshot` | `timeout: float` | `bytes \| None` | 经 daemon 给 agent 标签页截一张 JPEG，供 judge 使用（L832-L850） |
| `_attach_open_page` | — | `None` | `cdp_url` 下恰有一个打开的页面时，让 daemon 附着它（L852-L870） |
| `_attach_agent_tab` | — | `None` | daemon 重启后附着 agent 原来的标签页，并关掉 daemon 新建的空白页（L872-L892） |
| `_ensure_daemon` | — | `None` | `admin.ensure_daemon(name, env)`，并把失败翻译成可读错误（L894-L909） |
| `_stopped` | — | `None` | 等待被取消的 `stop()` 留下的停止线程（L911-L916） |
| `_start` | — | `dict[str, str]` | 按后端分派：共享 daemon、`cdp_url`、云、本地启动（L918-L1017） |
| `_start_cloud` | — | `str` | `POST /browsers` 创建云浏览器，返回其 WebSocket 地址（L1019-L1031） |
| `_create` | `body: dict` | `None` | 在 `_POOL` 线程里执行创建 POST 并记录 id（L1033-L1041） |
| `_key` | `auto_login: bool = False` | `str` | 解析云调用使用的 API key（L1043-L1047） |
| `_model_key` | — | `tuple[str, ...]` | 网关模型的 key 可用时返回 `(key,)`，否则 `()`（L1049-L1053） |
| `_daemon_name` | — | `str` | 自己的 daemon 名；共享模式回退到环境变量或 `'default'`（L1055-L1056） |
| `_cdp` | — | `functools.partial[dict]` | 返回绑定到本 daemon 的 `_daemon_cdp`（L1058-L1059） |
| `_attached` | — | `bool` | 是否附着在用户已打开的 Chrome 上（L1061-L1063） |
| `_touched_tabs` | — | `set[str]` | agent 触碰过的标签页 id：tabs 文件里的加上 daemon 当前页（L1065-L1071） |
| `_sweep` | — | `list[str]` | 调用 `sweep()`，把仍显示违规页面的标签页导回 `about:blank`（L1073-L1075） |
| `_disallowed_tabs` | — | `dict[str, str]` | 当前显示违规 URL 的标签页快照（L1077-L1078） |
| `_stop_now` | — | `bool` | 同步停止：daemon、本地 Chrome、云浏览器；`False` 表示云浏览器没能停掉（L1093-L1142） |
| `_stop_late` | `creating: Future` | `None` | 超时的创建请求落地后补做一次停止（L1144-L1148） |
| `_stop` | `downloads_dir: str \| Path \| None = None` | `list[Path]` | `stop()` 的实现：等下载、复制，并在 `finally` 中保证执行 `_stop_now`（L1166-L1200） |
| `_finish_downloads` | — | `int` | 停止前等待进行中的下载结束，返回本会话完成的下载数（L1202-L1259） |
| `_fetch_downloads` | `dest, skip, out, browser_id, deadline=None` | `None` | 带截止时间地调用 `download_files`，失败只告警（L1363-L1371） |
| `_own_key` | — | `bool` | 是否有 `BROWSER_USE_API_KEY` 或已登录存储的 key（不记录鉴权事件）（L1294-L1304） |

---

## 🔍 **核心方法详解**

### `__init__`（第 575-718 行）

**作用**: 只做配置校验与状态初始化，不启动任何进程；所有配置错误都在构造时抛出，早于任何会计费的动作。

**逻辑流程：**
```
未知 kwargs ──▶ TypeError（在 REMOVED 里的附上 1.0 的替代写法）
  ▼
_kind() 归一化后端 ──▶ 'cloud' / 'chromium' / 'chrome' / 'cdp'；选择器互相矛盾 ──▶ ValueError
  ▼
逐项校验 cloud_proxy_country_code、cloud_timeout、captcha_solver、环境变量 BROWSER_USE_ALLOWED_DOMAINS
  ▼
self.domains = DomainRules.of(...)
  ▼
“选项 × 后端”兼容性表（9 行）──▶ 给了该后端不接受的选项 ──▶ ValueError
  ▼
user_data_dir 不得是浏览器默认的 profile 目录 ──▶ 否则 ValueError
  ▼
写入 21 个公开属性、22 个私有状态字段 ──▶ _install_cleanup() 注册退出清理
```

**关键代码：**
```python
	if cdp_url:
		return 'cdp'
	return kind or ('chromium' if local or use_cloud is False else 'cloud')


	# 以下取自 Browser.__init__
		self.kind = _kind(kind, local, use_cloud, cdp_url)
		# ……
		for option, value, ok in (
			('headless', headless is not None, launches),
			# ……（L640-L643）
			('cloud_proxy_country_code', not isinstance(cloud_proxy_country_code, _Default), self.kind == 'cloud'),
			# ……（L645-L647）
		):
			if value and not ok:
				# ……（L650-L658：按选项拼接修复建议 fix）
				raise ValueError(f'{where} does not take {option}=: {fix}')
```

**设计要点：**
- 哨兵默认值：`cloud_proxy_country_code` 的默认值是模块级的 `US = _Default('us')`（L213），一个 `str` 子类实例，既区分“没传”与“显式传了 `'us'`”（L644），又能当普通的 `'us'` 用（L672）。
- 兼容性检查是一张数据驱动的三元组表 `(选项, 是否显式传入, 该后端是否接受)`，错误信息点名后端、选项和修法。
- 构造即注册退出清理（L718 调 `_install_cleanup`，L522-L535）：只在主线程且处理器仍为 `SIG_DFL` 时接管 SIGTERM / SIGHUP；此时实例尚未进入 `_LIVE`，钩子对它是空操作。
- 0.x 门面：`__getattr__`（L566-L573）只在常规查找失败时触发，命中 `REMOVED_METHODS` 或 `legacy.BROWSER_MEMBERS` 就抛出带迁移建议的 `AttributeError`。

---

### `start` / `_start_locked`（第 720-756 行）

**作用**: `Agent.run()` 的第一个浏览器动作（`agent/service.py` L520），返回 REPL worker 需要的环境变量；对已启动的浏览器幂等，对崩溃的 Chrome、掉线的 daemon 自动恢复。

**逻辑流程：**
```
async with self._lock ──▶ await self._stopped()（先等上一次被取消的 stop() 跑完）
  ▼
├── 未启动（_env is None，或 Browser('chrome') 的共享 daemon）──▶ _start() 按后端分派 ──▶ env
│       └── 有域名规则：写入 BU_DOMAINS；附着模式下另建 tabs 文件写入 BU_TABS_FILE
├── 自启动的 Chrome 进程已退出 ──▶ _stop()，再递归 _start_locked() 重新启动
└── 已启动（其余情况）──▶ _reattach()：daemon 健康则往下走
        └── 失败：start() 可把已消失的云浏览器换新（replace_gone_cloud=True）；reattach() 原样抛出
  ▼
自启动的 Chrome 且 Agent 指定过下载目录 ──▶ _send_downloads() ──▶ 返回 self._env
```

**关键代码：**
```python
		await self._stopped()
		if self._env is None or not self.name:  # Browser('chrome'): ensuring the shared daemon is idempotent
			env = await self._start()
			# ……（L732-L740：有域名规则时写入 BU_DOMAINS；附着模式下另建 tabs 文件并写入 BU_TABS_FILE）
			self._env = env
		elif self._local is not None and self._local.proc is not None and self._local.proc.poll() is not None:
			await self._stop()  # the Chrome this Browser launched died (crash, OOM, kill): launch a new one
			return await self._start_locked()
		else:
			try:
				await asyncio.to_thread(self._reattach)
			except RuntimeError:
				if not (replace_gone_cloud and self.use_cloud):
					raise
				# ……（L751：记录告警日志）
				await self._stop()  # every later start() raised until the caller ran browser.stop()
				return await self._start_locked()
```

**设计要点：**
- 返回值是 worker 的“地址簿”：专属 daemon 返回 `BU_NAME`、`BU_OWN_BROWSER`（云浏览器再加 `BU_REMOTE_BROWSER`，关掉求解器时加 `BU_CAPTCHA_SOLVER`），`Browser('chrome')` 返回 `BU_SHARED_DAEMON`。
- worker 拿不到浏览器的 WebSocket 地址：worker 的环境变量由 `Repl` 组装——父进程的 `os.environ` 只放行白名单与 `LC_`、`BU_`、`BH_` 前缀匹配的项，`BU_CDP_WS`、`BU_CDP_URL` 被拒绝；`Browser.start()` 返回的 env 原样叠加在上面，里面有 daemon 名而没有 `ws`。`Repl` 另设一个占位的 `BU_CDP_WS` 和 `BH_REQUIRE_EXISTING_DAEMON=1`（`repl/session.py` L52-L53、L78-L87、L385），所以模型写的代码只能连到本次运行的 daemon。
- `replace_gone_cloud` 区分“两次运行之间”与“运行途中”：运行途中换浏览器意味着标签页和登录态全没了，模型却不知情，所以 `reattach()` 不换（docstring L796-L798）。
- `Browser('chrome')` 的 `name` 始终为 `None`（`_start` 在 L944 提前返回），每次 `start()` 都重走 `_start()`，共享 daemon 的幂等由 `admin.ensure_daemon` 保证（外部依赖行为，未在本仓库确认）。

---

### `_start`（第 918-1017 行）

**作用**: 真正的启动逻辑：选后端、拿 WebSocket 地址、挂上 daemon、装配护栏与 watchdog，返回 env；任何一步失败都先回滚再抛出。

**逻辑流程：**
```
require_harness_dirs()：确认 browser-harness 能建自己的目录
  ▼
'chrome' 且无 profile（附着用户已打开的 Chrome）──▶ 前置检查 ──▶ admin.ensure_daemon(wait=120)
  │                                                  └── 返回 {'BU_SHARED_DAEMON': '1'}，name 保持 None
  ▼
云：先取 key（可能触发登录），并把上一只没停掉的云浏览器停掉（L950）
  ▼
申请专属 daemon：name = 'bu' + uuid 前 8 位；先校验 socket 路径 ──▶ _LIVE.add(self)
  ▼
取 ws：cdp_url ──▶ _ws_url()；云 ──▶ _start_cloud()；其余 ──▶ LocalBrowser().start()
  ▼
_ensure_daemon()：admin.ensure_daemon(name, env=_daemon_env)
  ▼
装配 watchdog、空白页处理、Guard、验证码开关
  ├── 任一步异常 ──▶ await self._stop() 回滚，再抛出
  ▼
云：按 live_view 打印 / 打开 / 隐藏 live 链接 ──▶ 返回 env
```

**关键代码：**
```python
			else:  # 'chromium', or 'chrome' with a profile: a browser of our own
				self._local = _local.LocalBrowser()
				ws = await asyncio.to_thread(
					self._local.start,
					executable_path=self.executable_path,
					headless=self.headless,
					user_data_dir=self.user_data_dir,
					profile=self.chrome_profile,
				)
			# BU_BROWSER_ID: the daemon knows the cloud browser is its own, so it attaches to its visible tab (a background
			# tab is hidden, and a cloud browser never answers a hidden tab's screenshot) and stops it when it shuts down.
			self._daemon_env = {'BU_CDP_WS': ws, 'BH_TAB_MARKER': '0', **({'BU_BROWSER_ID': self.id} if self.id else {})}
			await asyncio.to_thread(self._ensure_daemon)
			# ……（L985-L1000：watchdog、空白页与打开页面的附着、Guard、验证码开关）
		except BaseException:
			await self._stop()
			raise
```

四种配置在这套流程里的差别：

| 配置 | 取 `ws` 的方式 | daemon | watchdog | `Guard` |
|------|---------------|--------|----------|---------|
| `'chrome'` 且无 `profile` | 不需要（daemon 自己发现浏览器） | 共享默认 daemon | 无 | 无（L944 提前返回） |
| `cdp_url` | `_ws_url()`（L348-L355） | 专属 | `_watchdog` | 设了规则时有 |
| `'cloud'` | `_start_cloud()`（L1019-L1031） | 专属 | `_watchdog` | 设了规则时有 |
| `'chromium'`，或 `'chrome'` + `profile` | `LocalBrowser().start()`（`local.py` L395-L410） | 专属 | 由 `LocalBrowser.watch()` 启动 | 设了规则时有 |

**设计要点：**
- 计费安全优先：socket 路径检查（L475-L490）放在创建云浏览器之前；整段启动包在 `try / except BaseException` 里，中途失败不会留下计费中的浏览器。
- 云创建 POST 在 `_POOL` 线程里执行（L1023-L1029）：`start()` 被取消时它照常进行，`_creating` 记着它，之后由 `_stop_now` 停掉落地的那只浏览器。
- 可能耗时数秒的调用都进了 `asyncio.to_thread`（`ensure_daemon`、`LocalBrowser.start`、`Guard.start`、`_ws_url`、`_close_launch_tab`），事件循环不被子进程启动或 HTTP 请求卡住；留在事件循环上的只有 `LocalBrowser.watch()` 启动 watchdog 这类短操作（L990）。
- daemon 只认环境变量：`ws` 交给 daemon（`BU_CDP_WS`），`Browser` 自己要发 CDP 也经 daemon 转发（`Guard` 的独立连接除外）。`BU_BROWSER_ID` 的效果是外部依赖行为，未在本仓库确认。

---

### `_ensure_daemon`（第 894-909 行）

**作用**: 启动（或重启）本实例的专属 daemon，并把 browser-harness 的底层报错翻译成用户能据以行动的说明。

**逻辑流程：**
```
admin.ensure_daemon(name=self.name, env=self._daemon_env)      ← 外部依赖
  ├── 成功 ──▶ 返回
  └── 异常：自启动的 Chrome 已退出 ──▶ RuntimeError（“the local browser exited (code N)”）
            cdp_url 且报错含 'CDP WS handshake failed' ──▶ _unreachable()：只显示 scheme / host / port 与排查建议
            其他 ──▶ 原样抛出
```

**关键代码：**
```python
		try:
			admin.ensure_daemon(name=self.name, env=self._daemon_env)
		except Exception:
			proc = self._local and self._local.proc
			if proc and proc.poll() is not None:
				raise RuntimeError(
					f'the local browser exited (code {proc.returncode}): it crashed, was killed or closed'
				) from None
			if self.cdp_url and 'CDP WS handshake failed' in str(sys.exc_info()[1]):
				raise _unreachable(self.cdp_url, sys.exc_info()[1]) from None
			raise
```

**设计要点：**
- `_daemon_env` 在首次启动时保存（L983），`_reattach` 重启 daemon 时原样复用——浏览器地址不变，只是换了 daemon 进程。
- 与 daemon 的常规通信都经 `_daemon_request`（L369-L377）：每次建一条 `browser_harness._ipc` 连接、发一个字典。CDP 命令是 `{'method', 'params', 'session_id'}`（`_daemon_cdp`，L380-L385），控制指令是 `{'meta': ...}`（`shutdown`、`current_tab`、`set_session`、`drain_events`）；daemon 如何处理它们未在本仓库确认。
- 错误翻译依赖 browser-harness 的报错字符串，是跨仓库的隐式约定：对方改了文案，这里就退化为原始异常（仍然抛出，不会误判成功）。`admin.ensure_daemon` 的内部行为（spawn 锁、`wait` 的语义）未在本仓库确认。

---

### `reattach`（第 795-805 行）与 `_reattach`（第 807-824 行）

**作用**: worker 报告 `BrowserConnectionLost` 后，在同一只浏览器上把 daemon 重新拉起来，并让它重新附着 agent 原来的标签页。

**逻辑流程：**
```
Repl.call() 收到 BrowserConnectionLost（repl/session.py L475）──▶ Browser.reattach()
  │   锁内：await self._stopped()；_env is None ──▶ RuntimeError（不新建一只计费的浏览器）
  ▼
_start_locked(replace_gone_cloud=False) ──▶ _reattach()（线程中）
  ├── daemon 进程还在：健康 ──▶ 返回；不健康 ──▶ _kill_daemon()（直接杀，不发 shutdown）
  ▼
_ensure_daemon() ──▶ 失败 ──▶ RuntimeError（“The browser is gone: …”）
  ▼
_attach_agent_tab()：附着 _agent_tab，关掉 daemon 新建的空白页 ──▶ 返回 env
```

**关键代码：**
```python
		assert self.name
		if admin.daemon_alive(self.name):
			if daemon_healthy(self.name):
				return
			_kill_daemon(self.name)
		try:
			self._ensure_daemon()
		except Exception as e:
			raise RuntimeError(f'The browser is gone: its browser-harness daemon stopped and could not reattach: {e}') from None
		self._attach_agent_tab()
```

**设计要点：**
- “杀而不是关”（docstring L808-L810）：应答正常但浏览器连接卡死的 daemon 必须直接杀——云 daemon 的 shutdown 会顺手停掉它名下的云浏览器，而这里的目的恰恰是保住这只浏览器。
- 与 `start()` 共用 `_start_locked()` 和同一把 `_lock`，`_env` 的检查在锁内完成（L799 注释：持锁的 `stop()` 会在它查看之前清掉 `_env`）。
- `_agent_tab` 让 daemon 重启后 agent 看到的仍是原来那一页：keep_alive 运行结束时由 `remember_tab()` 记下（L826-L830），`cdp_url` 下恰有一个打开的页面时由 `_attach_open_page()` 记下（L868-L869）。
- 健康判定 `daemon_healthy`（`harness_cloud.py` L92-L101）是 `admin.require_existing_daemon` 加两次相隔 0.5 s 的探测；它与 `admin.daemon_alive` 的判定细节未在本仓库确认。

---

### `after_cell`（第 1080-1091 行）

**作用**: 每个 cell 之后（在父进程里、worker 之外）执行域名限制的“事后层”：收集 `Guard` 拦下的导航，并把仍显示违规页面的标签页导回 `about:blank`。

**逻辑流程：**
```
没有域名规则 ──▶ 返回 ([], 0)
  ▼
Guard.take()：取走自上个 cell 以来的拦截通知与计数
  ▼
_sweep()（线程中）──▶ sweep()：违规、且不在“用户原有标签页”豁免表里的标签页 ──▶ Page.navigate 到 about:blank
  │     附着模式（Browser('chrome')）只查 agent 触碰过的标签页（_touched_tabs()），其他后端查全部
  └── 抛异常（daemon 已死）──▶ 记 debug 日志，reset = []
  ▼
返回 (notices + reset, blocks + len(reset))
```

**关键代码：**
```python
		if not self.domains:
			return [], 0
		notices, blocks = self._guard.take() if self._guard else ([], 0)
		try:
			reset = await asyncio.to_thread(self._sweep)
		except Exception as e:  # - the daemon is gone; the next cell reports and reattaches it
			logger.debug('domain sweep failed: %s', e)
			reset = []
		return notices + reset, blocks + len(reset)
```

域名限制一共三层，`after_cell` 负责后两层：

| 层 | 在哪执行 | 拦什么 | 何时生效 |
|----|---------|--------|---------|
| `BU_DOMAINS` → worker 的 `check_url` | REPL worker | agent 代码发起的导航，发出前就拒绝（`repl/worker.py` L542、L545-L549） | 导航发出前 |
| `Guard` | 本进程的独立线程、独立 CDP 连接 | 主框架文档请求（浏览器级 `Fetch.enable`），请求不出浏览器（`domains.py` L281-L290） | 请求阶段 |
| `sweep()` | 本进程，经 daemon 发 CDP | 漏网且已提交的页面（预渲染、back-forward 缓存） | 每个 cell 之后 |

**设计要点：**
- 返回值直接进入模型的视野：`Repl.call` 把 notices 拼在 cell 输出最前面（被拦截后的错误页可能被读成“成功落地”），并计入 `stats.events.domain_blocked`（`repl/session.py` L492-L500）。
- 用户标签页保护：附着模式下没有 `Guard`（`_start` 在 L944 提前返回），只靠 sweep，且只动 agent 触碰过的标签页；首次启动时已显示违规 URL 的用户标签页记入 `_user_tabs`，只取一次（L702-L705）。
- `Guard` 自己持有 CDP 连接，agent 在 worker 里 `cdp('Fetch.disable')` 关不掉它（`domains.py` L288-L289）。

---

### `_stop_now`（第 1093-1142 行）

**作用**: 同步的停止过程，自己不开线程：`_stop` 用 `asyncio.to_thread` 把它放进线程池，超时创建的回调、atexit 与信号处理器则在各自线程直接调用；按“先本地、后云端”的顺序释放资源，返回是否完全停干净。

**逻辑流程：**
```
with self._stop_mutex（RLock，可重入）
  ├── _env = None（第一时间标记为已停止）；杀掉并回收 watchdog；关闭 Guard；读出并删除 tabs 文件
  ├── name、_agent_tab 置 None ──▶ _shutdown_daemon(name)
  │       └── 得到确认且 daemon 环境里的 BU_BROWSER_ID 就是本云浏览器 ──▶ stopped = True
  ├── launched.stop()：停掉自启动的 Chrome（放在 daemon 之后，避免 daemon 重连）
  ├── 仍在途的云创建 POST：等到 _create_deadline 还没结束 ──▶ 挂 _stop_late 回调，return False
  ├── 云浏览器未停：PATCH /browsers/{id} {'action': 'stop'}，最多 3 次 ──▶ 全失败则 return False
  ▼
清空 _creating、_cloud_key、live_url、cloud_cdp_url；_LIVE.discard(self)；return True
```

**关键代码：**
```python
			name, self.name, self._agent_tab = self.name, None, None
			if name and _shutdown_daemon(name) and self.id and self._daemon_env.get('BU_BROWSER_ID') == self.id:
				self.stopped = True  # the daemon stopped it before it acknowledged
			launched, self._local = self._local, None
			if launched is not None:  # after the daemon: it never reconnects to a Chrome that is going away
				launched.stop()
			# ……（L1119-L1125：等待在途的云创建 POST，超时则挂 _stop_late 并 return False）
			if self.use_cloud and self.id and not self.stopped:
				error: Exception | None = None
				for attempt in range(3):
					try:
						_cloud(f'/browsers/{self.id}', 'PATCH', {'action': 'stop'}, *self._cloud_key)
						self.stopped = True
						break
```

**设计要点：**
- 返回值是“所有权凭证”：返回 `False` 时实例仍留在 `_LIVE` 里，`id` 与 `stopped = False` 保留，下一次 `stop()`、下一次 `start()`（L950 先再试一次）或进程退出时的 `_stop_all()`（L508-L513）都会重试。
- 发 shutdown 而不等进程退出：`_shutdown_daemon`（L402-L425）的 docstring 写明，0.1.13 的 daemon 确认后约 20 s 才退出，而 `admin.restart_daemon` 要等 15 s。时间数据来自源码注释，未在本仓库验证；回退路径 `admin.restart_daemon` 的行为未在本仓库确认。
- 顺序即正确性：watchdog 先杀，否则它会抢着清理；本地 Chrome 在 daemon 之后停；云浏览器在创建请求落地之后再停，这样才知道要停哪一只。

---

### `stop` / `kill`（第 1150-1162 行）与 `_stop`（第 1166-1200 行）

**作用**: 对外的停止入口：先等下载收尾并复制云下载，再保证（即使任务被取消）执行 `_stop_now`，返回复制到本地的文件路径。`kill()` 与别名 `close` 都只是 `stop()`。

**逻辑流程：**
```
stop(downloads_dir) ──▶ 锁内：await self._stopped() ──▶ _stop(downloads_dir or self._downloads_dir)
  ├── ending（本次停止会结束的浏览器）且未取消且 Chrome 没死 ──▶ _finish_downloads()：等在途下载，上限 300 s
  ├── 云浏览器且有目标目录 ──▶ 反复 _fetch_downloads()，直到列齐或到截止时间
  ├── finally（无论是否被取消）：_stopping = ensure_future(to_thread(_stop_now))；await asyncio.shield(_stopping)
  ├── 停完后再复制一轮（浏览器停止期间完成的下载）
  └── stopped 且 id 没变 ──▶ id = None，清空下载记录 ──▶ 返回 files
```

**关键代码：**
```python
			ending = self.name and (self.use_cloud or self._local is not None)  # a browser this stop ends
			# ……（L1172-L1173）
			cancelled = (task := asyncio.current_task()) is not None and task.cancelling() > 0
			# ……（L1175-L1176）
			cancel_deadline = time.monotonic() + CANCEL_DOWNLOADS_TIMEOUT_S if cancelled else None
			# ……（L1178-L1189）
		finally:  # even when cancelled mid-download: the stop always starts, and its thread always finishes
			self._stopping = asyncio.ensure_future(asyncio.to_thread(self._stop_now))
			stopped = await asyncio.shield(self._stopping)
			self._stopping = None
```

```mermaid
sequenceDiagram
    autonumber
    participant agent_run as "Agent._shutdown"
    participant browser as "Browser"
    participant pool as "线程池"
    participant daemon as "browser-harness daemon"
    participant cloud_api as "Browser Use Cloud"

    Note over agent_run,cloud_api: === 阶段一：下载收尾 ===
    agent_run->>browser: stop(downloads_dir)
    browser->>browser: async with _lock
    opt 浏览器归本实例所有，未被取消，自启动的 Chrome 没有死
        browser->>pool: to_thread 执行 _finish_downloads
        pool->>daemon: meta 为 drain_events
    end
    opt 云浏览器且指定了下载目录（被取消时只有 10 s）
        browser->>cloud_api: GET 下载列表
        browser->>pool: _download 逐个下载
    end
    Note over agent_run,cloud_api: === 阶段二：无论是否被取消都执行 ===
    browser->>pool: ensure_future 包住 to_thread 的 _stop_now
    browser->>browser: await asyncio.shield(_stopping)
    pool->>daemon: meta 为 shutdown
    pool->>cloud_api: PATCH 停止浏览器
    pool-->>browser: True 或 False
    Note over agent_run,cloud_api: === 阶段三：停完后再复制一轮 ===
    browser->>cloud_api: GET 下载列表
    browser-->>agent_run: 返回本地路径列表
```

**设计要点：**
- 取消安全：下载等待可能很长，而 Ctrl-C 时“停止必须迅速，云浏览器在计费”（L1172 注释），所以停止动作放在 `finally`，并用 `asyncio.shield` 保护。
- 若等待本身又被取消，`_stopping` 不会置回 `None`，下一次 `start()` / `stop()` 开头的 `_stopped()`（L911-L916）会先等它结束。这是对源码注释与 `asyncio` 语义的推断，未运行验证。
- 被取消时所有复制轮次共用 10 s（`CANCEL_DOWNLOADS_TIMEOUT_S`），没复制完的留给下一次运行或 `browser.stop()`（`agent/service.py` L601-L608）。
- `Browser('chrome')` 附着模式下 `name` 为 `None`，`ending` 为假：`stop()` 不等下载，也从不触碰用户自己打开的 Chrome（docstring L1151-L1152）。

---

### `rotate_proxy`（第 1306-1341 行）

**作用**: 给同一只在线的云浏览器换一个代理出口 IP，标签页、cookie、登录态都保留；等到云端报告新 IP 后才返回。

**逻辑流程：**
```
cell 里的 rotate_proxy(country)：先试 CDP 的 BrowserUse.setProxy（不需要 key），再请父进程代劳（repl/worker.py L1014-L1047）
  ▼
Repl._rotate_proxy ──▶ Browser.rotate_proxy(country)（wait_for 60 s，repl/session.py L525-L533）
  ├── cloud_id 为空 ──▶ RuntimeError；country 不是两个字母 ──▶ ValueError
  ▼
GET /browsers/{id}/proxy ──▶ before（记下旧的 exitIp）
  ▼
PATCH /browsers/{id}/proxy，{'rotate': True} 加可选的 'country' ──▶ 报错含 ' 409' ──▶ RuntimeError
  ▼
每 0.5 s 轮询 GET，直到 exitIp 与旧值不同 ──▶ 最多等 10 s（PROXY_WAIT_S），超时抛 RuntimeError
  ▼
返回 {'mode', 'country', 'exitIp'}
```

**关键代码：**
```python
		deadline = time.monotonic() + PROXY_WAIT_S
		while not after.get('exitIp') or after.get('exitIp') == before.get('exitIp'):
			if time.monotonic() > deadline:
				raise RuntimeError(
					f'rotate_proxy(): the cloud reported no new exit IP within {PROXY_WAIT_S:g}s; the old one may still be in use'
				)
			await asyncio.sleep(0.5)
			after = await asyncio.to_thread(_cloud, path, 'GET', None, *key)
		return {k: after.get(k) for k in ('mode', 'country', 'exitIp')}
```

**设计要点：**
- key 不进 worker：worker 只发一个 `rotate_proxy` 请求，REST 调用与 key 都留在父进程（`repl/worker.py` L1015-L1017 的 docstring）。
- “新 IP 出现”才算成功：PATCH 返回不代表切换完成，轮询到 `exitIp` 变了才返回，避免模型在旧 IP 上继续操作。
- `Browser()`（云）在启动前 `can_rotate_proxy()` 就返回 True，因为 `Agent` 要在浏览器有 id 之前构建系统提示（docstring L1279-L1281）；`cdp_url` 形式的云浏览器走 CDP，不需要 key（`CDP_ROTATE_SHIPPED = True`，L215-L217）。`BrowserUse.setProxy` 是 Browser Use 云浏览器的自定义 CDP 方法，未在本仓库确认。

---

## 🎨 **设计亮点**

1. **门面 + 单一职责**: `Browser` 不实现任何面向 agent 的页面操作，只回答“浏览器从哪来、怎么连、何时停”。0.x `BrowserSession` 的大量方法被压缩成一个返回环境变量的 `start()`，页面操作整体移交给了 REPL worker。
2. **daemon 是默认控制通道**: `Browser` 要发 CDP（关空白页、设下载目录、sweep、给 judge 截图）时一律经 `_daemon_cdp` 转发，不自己连浏览器；只有两处例外，而且都是有意的——`Guard` 的独立连接（为了不被 agent 关掉），以及 `LocalBrowser.stop()` 关闭自己启动的 Chrome 时直接发 `Browser.close`（`local.py` L576-L589）。
3. **耗时调用进线程**: `ensure_daemon`、`LocalBrowser.start`、`Guard.start`、`_ws_url`、`_stop_now` 和所有云 API 请求都包在 `asyncio.to_thread` 里；留在事件循环上的只有 `os.stat`、启动 watchdog 子进程、扫描本地下载目录这类短操作。
4. **取消安全**: 停止逻辑放在 `finally` 并用 `asyncio.shield` 保护；被取消的 stop 留下的线程记在 `_stopping`，由 `_stopped()` 收尾；在途的云创建 POST 由 `_stop_late` 兜底。
5. **多层退出兜底**: 正常 `stop()` → atexit → SIGTERM / SIGHUP → watchdog 子进程（应对 SIGKILL、OOM）→ 云端的 `cloud_timeout`，每一层只依赖比它更“底层”的机制；最后一层是模块 docstring（L8-L9）对服务端行为的陈述，未在本仓库确认。
6. **错误信息面向行动**: 每个错误都带修法，并复用 `removed()` 统一 0.x 迁移提示；涉及端点时只显示 scheme / host / port，不泄露 path 或 query 里可能有的 token（`_unreachable`，L358-L366）。
7. **敏感值不落日志**: live 链接与完整的云浏览器 id 不写日志（L1037 注释）；watchdog 需要的云浏览器 id 走环境变量而不是 argv，避免被本机其他用户的 `ps` 看到（`local.py` L552-L553）。

---

## 🔗 **与其他类的协作**

```mermaid
flowchart LR
    subgraph parent [本进程 父进程]
        Agent["Agent（agent/service.py）"]
        Browser["Browser"]
        Repl["Repl（repl/session.py）"]
        Guard["Guard（domains.py）"]
        LocalB["LocalBrowser（browser/local.py）"]
    end
    Worker["REPL worker 子进程"]
    Daemon["browser-harness daemon"]
    Watchdog["watchdog 子进程"]
    Chrome["本地 Chrome 或 Chromium 或 Edge"]
    Cloud["Browser Use 云浏览器 与 API"]

    Agent -->|start 与 stop 与 reattach 等回调| Browser
    Browser -->|start 返回的 env| Repl
    Repl -->|Popen 并传入白名单环境变量| Worker
    Browser -->|组合| Guard
    Browser -->|组合| LocalB
    Worker -->|browser-harness IPC| Daemon
    Browser -->|_daemon_cdp 与 meta 请求| Daemon
    Browser -->|创建 停止 换代理 列下载| Cloud
    Browser -->|start_watchdog| Watchdog
    LocalB -->|Popen 启动| Chrome
    Guard -->|独立的 CDP 连接| Chrome
    Guard -->|独立的 CDP 连接| Cloud
    Daemon -->|CDP| Chrome
    Daemon -->|CDP| Cloud
```

| 协作类 / 模块 | 关系 | 协作方式 |
|-------------|------|---------|
| `Agent`（`agent/service.py`） | 拥有者、调用方 | 未传 browser 时默认构造 `Browser()`（L294）；`_run` 调 `start()`（L520）并把 env 交给 `Repl`；结束时 `_shutdown` 调 `stop(downloads_dir=...)`（L711），keep_alive 时改为 `remember_tab()`（L600）。此外写入 `_llm_key`（L398）、`_downloads_dir`（L517）、`_user`（L469-L473），judge 前调 `_screenshot`（L577） |
| `Repl`（`repl/session.py`） | 回调持有者 | 构造时接收 `reattach`、`after_cell`、`rotate_proxy` 三个绑定方法（`agent/service.py` L542-L548）；`call()` 在 `BrowserConnectionLost` 时调 `reattach`、每个 exec cell 后调 `after_cell`（`repl/session.py` L475-L500）；`_rotate_proxy` 调 `rotate_proxy`（L525-L533） |
| REPL worker（`repl/worker.py`） | 环境变量消费者 | 读取 `BU_SHARED_DAEMON`（L530）、`BU_REMOTE_BROWSER`（L541）、`BU_DOMAINS`（L542）、`BU_TABS_FILE`（L543）、`BU_CAPTCHA_SOLVER`（L711）、`BU_OWN_BROWSER`（L918）；把 agent 创建或附着过的标签页 id 追加到 tabs 文件（L673-L675） |
| browser-harness daemon（外部进程） | 依赖 | `admin.ensure_daemon` 启动；`_ipc` 收发 CDP 与 `meta` 请求；`admin.daemon_alive`、`ipc.identify`、`ipc.ping` 查询状态 |
| `LocalBrowser`（`browser/local.py` L379-L493） | 组合（`_local`） | `Browser('chromium')` 或 `Browser('chrome', profile=...)` 时由 `_start` 创建，`start()` 返回 ws（L395-L410）；`stop()` 杀 Chrome 并删除临时 profile（L473-L485）。职责是“本进程启动的那一只 Chrome”：找可执行文件、复制 profile、`Popen`、等 DevTools 端口 |
| `DomainRules` / `Guard` / `sweep`（`domains.py`） | 值对象（`domains`）、组合（`_guard`）、函数 | `DomainRules.of` 在构造时校验规则（L197-L278）；`Guard(ws, domains)` 在自己的线程里拦截导航（L281-L439），`after_cell` 用 `take()` 取回通知；`sweep` / `disallowed_tabs` 做标签页级清理（L442-L475） |
| `harness_cloud.daemon_healthy`（`harness_cloud.py` L92-L101） | 依赖（函数） | `_reattach` 用它判断 daemon 是否仍能到达浏览器；该模块其余部分服务于 CLI / MCP 的云端 daemon，`Browser` 类不使用 |
| 本文件模块级函数 | 辅助 | `_cloud`（云 REST，L235-L251）、`_ws_url`（L348-L355）、`_daemon_request` / `_daemon_cdp`（L369-L385）、`_shutdown_daemon` / `_kill_daemon`（L402-L425、L388-L399）、`_stop_all` / `_install_cleanup`（L508-L535）、`_kind`（L538-L546）及各前置检查 |
| Browser Use Cloud API（`CLOUD_API`，L49） | 外部服务 | `POST /browsers` 创建、`PATCH /browsers/{id}` 停止、`GET` / `PATCH /browsers/{id}/proxy` 换代理、`GET /browsers/{id}/downloads` 列下载 |

---

## 📊 **生命周期**

```mermaid
stateDiagram-v2
    state "已配置，未启动" as Created
    state "启动中" as Starting
    state "运行中" as Running
    state "停止中" as Stopping
    state "已停止" as Stopped

    [*] --> Created : "Browser(...)"
    Created --> Starting : "start()"
    Starting --> Running : "daemon 已挂上"
    Starting --> Stopping : "启动失败，回滚"
    Running --> Running : "再次 start：重连 daemon，或重启崩溃的 Chrome"
    Running --> Stopping : "stop 或 kill 或 close"
    Running --> Stopping : "atexit 或 SIGTERM 或 SIGHUP"
    Stopping --> Stopped : "_stop_now 返回 True"
    Stopping --> Stopped : "_stop_now 返回 False"
    Stopped --> Starting : "再次 start"
    Stopped --> [*] : "进程退出"

    note right of Running
        keep alive 为 True 时，运行结束不离开此状态，只记下当前标签页
    end note
    note right of Stopped
        返回 False 进入时云浏览器可能仍在计费，实例留在存活集合里，等待下一次停止或进程退出时重试
    end note
```

- **创建时机**: 用户代码 `Agent(task, browser=Browser(...))`；未传时 `Agent.__init__` 默认构造 `Browser()`（`agent/service.py` L294），也就是一只计费的云浏览器在配置层面就选定了，但此时没有任何进程被启动。`--cli-mcp` 自己构造 `Browser('chromium')`（`mcp/cli_mcp.py` L482）。
- **使用场景**: 每次 `Agent.run()` 开头 `await self.browser.start()`（`agent/service.py` L520）；运行中充当 `Repl` 的三个回调；结束时 `stop()`。`keep_alive=True` 时同一个 `Browser` 可以先后服务多个 `Agent`，一次只允许一个，由 `_user` 把关（`agent/service.py` L464-L469）。
- **销毁时机**:
  - `Agent.run()` 的 `finally` → `_shutdown()` → `browser.stop()`（非 keep_alive，`agent/service.py` L597-L598、L711）；或用户显式 `await browser.stop()` / `kill()` / `close()`。
  - 进程正常退出：`atexit` 注册的 `_stop_all()`（L508-L513、L529）先 `kill_workers()`，再对 `_LIVE` 里每个实例调 `_stop_now()`。
  - 收到 SIGTERM / SIGHUP：`_on_signal` 先 `_stop_all()`，再恢复默认处理器并重发同一信号（L516-L519）。
  - 进程被 SIGKILL / OOM：watchdog 子进程在 stdin 管道读到 EOF 后清理——停云浏览器、结束 daemon、结束 Chrome 进程组、删除临时 profile（`local.py` L496-L545）。
  - 以上都没发生：服务端在 `cloud_timeout` 分钟后停止云浏览器（模块 docstring 的陈述，未在本仓库确认）。

| 方法 | 触发条件 | 目的 | 核心机制 |
|------|---------|------|---------|
| `__init__` | 用户或 `Agent` 构造 `Browser` | 校验配置、初始化状态 | 归一化后端 + 选项兼容性表 + 注册退出清理 |
| `start` / `_start_locked` | 每次 `Agent.run()` 开头 | 拿到 worker 的环境变量 | 锁内三态分支：首次启动、Chrome 崩溃后重启、daemon 健康检查 |
| `_start` | 首次启动（`Browser('chrome')` 为每次启动） | 选后端并挂上 daemon | 四种配置取 ws → `admin.ensure_daemon` → 护栏、watchdog、验证码开关 |
| `_ensure_daemon` | `_start` 与 `_reattach` | 启动或重启专属 daemon | `admin.ensure_daemon(name, env)` + 错误翻译 |
| `reattach` | worker 报 `BrowserConnectionLost` | 在同一浏览器上恢复 daemon | 锁内检查 `_env` → `_reattach` → 重新附着 agent 标签页 |
| `after_cell` | 每个 exec cell 之后 | 域名限制的事后清理 | `Guard.take()` + `sweep()` |
| `stop` / `kill` | `Agent.run()` 结束、用户显式调用 | 停止并收集下载 | 下载收尾 → `finally` 中 `shield(_stop_now)` → 再复制一轮 |
| `_stop_now` | `stop`、`start`、atexit、信号 | 真正释放资源 | 串行停止 watchdog → Guard → daemon → 本地 Chrome → 云浏览器 |
| `rotate_proxy` | cell 里的 `rotate_proxy()` | 换代理出口 IP | REST GET / PATCH + 轮询 `exitIp` 变化 |
