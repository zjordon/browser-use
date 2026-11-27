# browser-use - Windows 兼容性分析

> 生成时间: 2026-11-27
> 分析对象: browser-use 1.0.9，HEAD `717694f63`。
> 方法: 技能脚本输出 + 全仓库平台相关构造的逐处阅读 + CI 工作流、脚本、测试夹具 + git 历史（130 条提交提及 Windows）+ 只读查看上游 `browser-harness` 的 `v0.1.13` 标签源码。
> **本报告是静态分析。没有在本机安装依赖，也没有运行测试套件。** 标注“未确认”的地方需要实际运行才能下结论。
> 模板的章节按 Node 项目命名（package.json scripts、child_process 等），这里保留骨架，各节换成对应的 Python 概念。

本机环境（Windows 10.0.26200，Git Bash）：Python 3.12.6（`C:\Python312`）与 3.13.0；uv 0.11.7；Chrome 158.0.8127.88 在 `C:\Program Files\Google\Chrome\Application\chrome.exe`，Edge 158.0.4370.45；项目目录下没有 `.venv`。

## 总体评估

| 指标 | 结果 |
|------|------|
| 总体评级 | ⚠️ 部分兼容 |
| 高危问题 | 0 |
| 中危问题 | 2 |
| 低危问题 | 14 |
| 已正确适配项 | 16 |

### 评级说明

| 等级 | 含义 |
|------|------|
| ✅ 完全兼容 | 项目可在 Windows 上正常构建和运行 |
| ⚠️ 部分兼容 | 可构建但部分功能不可用，需少量修复 |
| ❌ 不兼容 | 无法在 Windows 上构建或核心功能不可用 |

**为什么是“部分兼容”而不是更高**：Windows 不是事后移植，核心路径有专门实现，并且单元测试进了 CI。扣分的地方有三处：

1. **浏览器链路在 Windows 上没有 CI 保障**。Windows 只跑 `-m "not chrome"`；约 129 个依赖真实 Chrome 的测试、全部 lint 和类型检查只在 ubuntu。
2. **CLI 的文档化用法只有 bash 写法**（here-document），本机 PowerShell 5.1 实测解析报错。
3. **一项安全防护在 Windows 上被整体跳过**（残留调试端口文件，见 2.2 的中危项），另有两处隐式依赖没有声明。

## 1. 构建系统兼容性

### 1.1 入口脚本与命令

| 入口 | 定义位置 | Windows 支持 | 说明 |
|------|----------|-------------|------|
| `browser-use`、`browseruse` → `browser_use.cli:main` | `pyproject.toml:53-54` | ✓ | 纯 Python 入口，uv / pip 在 Windows 上生成启动器 |
| `browser-use-tui` → `browser_use_tui_main` | `pyproject.toml:55` | ✓ | 已弃用，只打印提示后转调 `main()`（`browser_use/cli.py:1277-1279`） |
| `python -m browser_use` | `browser_use/__main__.py` | ✓ | 提交 `f363b81b6` 专门修过“Windows 上的模块调用方式” |
| `python -m browser_use.mcp` | `browser_use/mcp/__main__.py` | ✓ | 以 `own_browser=True` 启动同一个 MCP server |
| `browser-use --cli-mcp` | `browser_use/cli.py:1210-1212` | ✓ | 退出时有 Windows 专门分支（见第 7 节第 12 项） |

CLI 顶层没有 argparse，靠 `sys.argv[1:]` 手工分发（`browser_use/cli.py:1166-1259`），不依赖 shell 特性。

### 1.2 安装期钩子

| 钩子 | 命令 | 问题 |
|------|------|------|
| 构建后端 | `hatchling==1.32.0` | 无。纯 Python 包，没有需要编译的扩展，也没有 postinstall 脚本 |
| 依赖里的原生组件 | pydantic-core、rpds-py、cryptography、pywin32、pillow | 无。PyPI 上都有 Windows 预编译 wheel |

### 1.3 构建工具链

| 工具 | Windows 支持 | 说明 |
|------|-------------|------|
| uv 0.11.7 | ✓ | 本机已安装；`uv tree --locked --outdated` 在本机正常运行 |
| hatchling | ✓ | — |
| ruff | ✓ | CI 只在 ubuntu 跑，但 ruff 本身跨平台 |
| pyright | ✓ | pip 包自带 Node 运行时 |
| pytest + pytest-asyncio | ✓ | 默认 Proactor 事件循环；全仓库没有 `set_event_loop_policy` 调用 |
| pre-commit | ⚠️ | 纯 Python 的 hook 可以运行，但部分官方 hook 需要 Git Bash；本机未验证 |

## 2. 源代码兼容性

### 2.1 子进程调用

全仓库**没有** `shell=True`、`preexec_fn`、`asyncio.create_subprocess_*`、`setsid`、`pty`。真正的调用点如下：

| 文件 | 行号 | 调用方式 | Windows 处理 |
|------|------|----------|--------------|
| `browser_use/repl/session.py` | 401-415 | `subprocess.Popen([sys.executable, '-P', '-m', 'browser_use.repl.worker'])` | ✓ `creationflags=CREATE_NEW_PROCESS_GROUP`；命令是列表，不经 shell |
| `browser_use/repl/session.py` | 222-237 | `subprocess.run(['taskkill', '/F', '/T', '/PID', …])` | ⚠ 低危：没有 `timeout`，且在事件循环线程内同步执行 |
| `browser_use/browser/local.py` | 444-451 | `subprocess.Popen([binary, *args])` 启动浏览器 | ✓ `start_new_session=sys.platform != 'win32'` + `CREATE_NEW_PROCESS_GROUP` |
| `browser_use/browser/local.py` | 562-570 | watchdog：`[sys.executable, '-P', '-c', WATCHDOG, …]` | ✓ 同上；⚠ 低危：没加 `CREATE_NO_WINDOW` |
| `browser_use/browser/local.py` | 522-533 | watchdog 内 `taskkill /F /T /PID` | ⚠ 低危：直接强杀，没有 POSIX 那样的“先 SIGTERM 等 3 秒”宽限 |
| `browser_use/browser/local.py` | 596-617 | `proc.send_signal(SIGTERM)` / `proc.kill()` | ⚠ 低危：Windows 没有进程组信号，`stop()` 固定等 5 秒再 `TerminateProcess` |
| `browser_use/telemetry/service.py` | 609-615 | 退出发送器 `[sys.executable, '-I', '-c', EXIT_SENDER, …]` | ✓ `DETACHED \| NEW_PROCESS_GROUP \| NO_WINDOW` |
| `browser_use/mcp/cli_mcp.py` | 931-946 | reaper 子进程 | ✓ 通过 WMI 拉到 Job Object 之外；不可用时回退到进程内 `Popen` |
| `browser_use/cli.py` | 319-322 | `uvx playwright install chromium` | ✓ `--with-deps` 只在 Linux 追加 |

### 2.2 平台相关代码

全仓库 `sys.platform` 36 处、`os.name` 4 处、`platform.system` 1 处。下面只列有实际影响的。

| 文件 | 行号 | 问题类型 | 说明 |
|------|------|----------|------|
| `browser_use/browser/local.py` | 78-79 | **中危**：防护被跳过 | `_left_over()` 在 Windows 上直接返回 `False`（注释写明 `POSIX only (Windows has no SingletonLock)`）。后果是 `require_debug_port()`（`104-122`）里“残留的 `DevToolsActivePort` 指向了别的进程”这项检查永不触发。这项检查原本是为了防止 browser-harness 附着到冒充浏览器的进程上（agent 会把 secret 输进去）。Windows 上是否由 browser-harness 自己兜底，**未确认** |
| `browser_use/browser/browser.py` | 516-535 | 低危：信号处理器不触发 | 注册了 `SIGTERM` / `SIGHUP` 处理器，但 Windows 不投递这两个信号（本机确认没有 `signal.SIGHUP` 属性）。清理只剩 `atexit`、REPL 的 Job Object 和 watchdog；任务管理器结束进程、`taskkill /F`、直接关闭控制台都不走 `atexit` |
| `browser_use/browser/browser.py` | 460-461、482-483 | 低危：检查被跳过 | Windows 上跳过 runtime 目录的属主/权限检查和 socket 路径长度检查。安全性依赖目录 ACL 和 browser-harness 的 token 校验（上游确有实现，见 6.1） |
| `browser_use/harness_cloud.py` | 63-69 | 低危：权限位 | `os.fchmod(…, 0o600)` 被 `os.name != 'nt'` 守卫，Windows 上 `.cloud` 标记文件不设权限位 |
| `browser_use/repl/session.py` | 68-75 | 已适配 | `check_loop()`：`SelectorEventLoop` 上给出明确报错 |
| `browser_use/repl/session.py` | 71、412 | 已适配 | `sys.platform == 'win32'` 分支 |
| `browser_use/repl/worker.py` | 1224-1228 | 已适配 | worker 给自己建 Job Object |
| `browser_use/repl/worker.py` | 1176-1195 | 已适配 | `_watch_parent()`：Windows 用 `OpenProcess` + `WaitForSingleObject` |
| `browser_use/browser/local.py` | 172-187 | 已适配 | `find_binary()` 的 darwin / win32 / Linux 三分支 |
| `browser_use/browser/local.py` | 354-357 | 无影响 | `--no-sandbox` 仅在 Linux 以 root 或在容器中追加；短路保护，Windows 不会调用 `os.geteuid` |
| `browser_use/cli.py` | 1148-1163 | 已适配 | 终端判定：`msvcrt.get_osfhandle` + `GetConsoleMode` |
| `browser_use/mcp/cli_mcp.py` | 107-133 | 已适配 | `_REAPER` 用 `GetProcessTimes` 校验 pid 是否被复用 |
| `browser_use/mcp/cli_mcp.py` | 1077-1094 | 已适配 | Windows 上退出前主动停掉云浏览器 |
| `browser_use/mcp/cli_mcp.py` | 174-179 | 已适配 | 把 `EINVAL` 当作管道已关闭处理 |
| `browser_use/telemetry/service.py` | 164-191 | 已适配 | 不用 `os.kill(pid, 0)` 探测进程（注释写明这在 Windows 上会**终止**进程），改用 `OpenProcess` + `GetExitCodeProcess` |
| `browser_use/utils.py` | 106-116 | 已适配 | `import resource` 失败即空操作 |
| `browser_use/auth.py` | 34-73、149-164 | 已适配 | 桌面判定含 win32；`SIGINT` 处理器只在主线程注册 |

### 2.3 Unix 专用 API

| API | 文件:行号 | Windows 替代方案 |
|-----|-----------|-----------------|
| `fcntl.flock` | `browser_use/browser/local.py:279-281` | `msvcrt.locking`（`295-308`），按平台二选一 |
| `resource`（RLIMIT） | `browser_use/utils.py:106-116`；调用点 `browser_use/agent/service.py:477` | 导入失败即 no-op |
| `os.killpg` | `browser_use/repl/session.py:233-237`；`browser_use/browser/local.py:607-617` | 仅在 POSIX 分支内；Windows 用 Job Object + `TerminateProcess` |
| `signal.SIGHUP`、`SIGKILL` | `browser_use/browser/browser.py:533`、`388-396` | `getattr(signal, 'SIGHUP', None)` 兜底，不会抛 `AttributeError` |
| `os.geteuid` | `browser_use/browser/local.py:354-357`；`browser_use/mcp/cli_mcp.py:279-282` | `sys.platform.startswith('linux') and …` 短路保护 |
| `os.fchmod` | `browser_use/harness_cloud.py:63-69` | `os.name != 'nt'` 守卫 |
| `ps`、`/proc`、`/dev/fd`、`os.fork` | 只出现在测试里 | 对应测试在 Windows 上跳过（见 5.2） |
| `AF_UNIX` | 本仓库不直接使用 | 在 browser-harness 内；上游在 Windows 改用 TCP loopback + token（见 6.1） |

## 3. 文件系统兼容性

### 3.1 路径处理

| 问题 | 文件:行号 | 说明 |
|------|-----------|------|
| 配置与 skill 目录沿用 XDG 约定 | `browser_use/config.py:53-58`；`browser_use/cli.py:164`；`browser_use/skills/install.py:14-45` | 低危。Windows 上是 `~\.config\browseruse`、`~\.claude\skills\…`，能用，但不符合 `%APPDATA%` 的惯例 |
| 硬编码路径分隔符 | 无 | 全部用 `pathlib`；`split(':')` 的 10 处都在切 URL scheme 或模型字符串，没有按冒号切 `PATH` |
| worker 环境白名单不全 | `browser_use/repl/session.py:43-51` | 低危。含 `SYSTEMROOT`、`WINDIR`、`COMSPEC`、`PATHEXT`、`PROGRAMFILES`，但缺 `PROGRAMFILES(X86)` 和 `PROGRAMW6432` |
| 下载文件名未净化 | `browser_use/utils.py:172-213`；`browser_use/browser/browser.py:254-286`、`1396-1406` | 低危。只按 255 字节截断，不过滤 `:`、`?`、`*`、`"` 等非法字符和保留设备名。云浏览器返回的文件名含这些字符时抛 `OSError`，代码只告警并丢弃该文件。本地 Chrome 会自行净化，不受影响 |
| 可能超过 MAX_PATH | `browser_use/utils.py:14`；`browser_use/agent/service.py:357`；`browser_use/browser/local.py:385` | 未确认。临时工作区加长文件名可能超过 260 字符，代码里没有 `\\?\` 前缀 |
| 路径含空格 | `browser_use/update_check.py:67` | 已适配：`C:\Program Files\…` 会被加引号 |
| 日志里的路径脱敏 | `browser_use/telemetry/stats.py:167`、`220`、`346`、`395-403` | 已适配：正则覆盖盘符路径，比较前先 `normcase` |

### 3.2 文件锁、原子写与权限

| 文件:行号 | 操作 | Windows 处理 |
|-----------|------|--------------|
| `browser_use/browser/local.py:295-308` | profile 目录互斥锁 | ✓ `msvcrt.locking(LK_NBLCK)`，失败即说明另一进程在用 |
| `browser_use/browser/local.py:487-493` | 删除临时 profile | ✓ 针对文件锁延迟重试 20 次 |
| `browser_use/telemetry/service.py:98-119` | 设备 id 落盘 | ✓ `os.link` 失败回退 `os.replace` |
| `browser_use/repl/worker.py:1101`；`repl/captcha.py:74`；`utils.py:204`；`auth.py:300`；`auth_events.py:145`；`telemetry/service.py` 多处 | `os.replace` | ⚠ 低危：目标被杀毒软件或别的进程打开时抛 `PermissionError`，没有重试；多数调用点有 try/except 兜底 |
| `browser_use/repl/worker.py:1111` | cell 输出文件 `newline=''` | ✓ 保留 cell 的原始字节，避免 `\r\r\n`（提交 `84281c8fb`） |
| `browser_use/agent/loop.py:1011-1015` | 压缩归档 `0o600` | Windows 上不设权限位，依赖目录 ACL |

## 4. Shell 和脚本兼容性

### 4.1 Shell 脚本

| .sh 文件 | 对应 .ps1 | 对应 .cmd | 说明 |
|----------|-----------|-----------|------|
| `bin/lint.sh` | ✗ | ✗ | bash 专有语法（`${BASH_SOURCE[0]}`、数组、`local`、`trap`）。并行跑 ruff、pyright、pre-commit；Windows 上非必需，CI 直接调用各工具 |
| `bin/setup.sh` | ✗ | ✗ | `curl -LsSf https://astral.sh/uv/install.sh \| sh`。非必需 |
| `bin/test.sh` | ✗ | ✗ | 只有一行 `exec uv run pytest tests/ci "$@"`，Git Bash 下应该可用（未验证） |
| `scripts/sync_browser_harness_skill.py` | — | — | 纯 Python，可用 |

仓库里没有任何 `.ps1`、`.bat`、`.cmd`。另外 `.gitattributes` 只有 LFS 规则，没有 `*.sh text eol=lf`：在 `core.autocrlf=true` 的检出里，`bin/*.sh` 会变成 CRLF，Git Bash 无法执行（本机是 `input`，未复现）。

### 4.2 环境变量

| 变量 / 问题 | 文件:行号 | 说明 |
|-------------|-----------|------|
| `HOME` 与 `USERPROFILE` | `browser_use/repl/session.py:44` | ✓ 白名单两者都包含；代码统一用 `Path.home()` / `expanduser()` |
| 变量名大小写 | `browser_use/repl/session.py:83-84` | ✓ 用 `k.upper()` 比较，Windows 的大小写不敏感不会漏掉 |
| `XDG_CONFIG_HOME` | `browser_use/config.py:53-58` | Windows 上没有这个变量，回退到 `~/.config` |
| 子进程编码 | `browser_use/repl/session.py:394`；`browser_use/repl/worker.py:1239-1240` | ✓ `PYTHONUTF8=1`、`PYTHONIOENCODING=utf-8`，并在 worker 里 `reconfigure`，避开默认的 cp1252 |
| 管道输入编码 | `browser_use/cli.py:1222-1224`、`499-500` | ✓ `sys.stdin.reconfigure(encoding='utf-8-sig', errors='replace')`，兼容 PowerShell 的 BOM |
| 非控制台环境 | `browser_use/repl/session.py:401-415`；`browser_use/browser/local.py:562-570` | ⚠ 低危、未确认：worker 与 watchdog 只加了 `CREATE_NEW_PROCESS_GROUP`。父进程没有控制台时（pythonw、GUI 宿主）可能闪出控制台窗口。遥测的退出发送器和 MCP 的 reaper 都加了 `NO_WINDOW`，这两处没有 |
| `uv tool dir` 的输出解码 | `browser_use/skills/install.py:69` | ⚠ 低危：`subprocess.run([…], text=True)` 没指定 `encoding`，非 ASCII 路径可能解码失真 |

## 5. 测试和 CI/CD 兼容性

### 5.1 CI 配置

| 工作流 | Runner | Windows 支持 | 说明 |
|--------|--------|--------------|------|
| `test.yaml` | `unit`：ubuntu / macOS / Windows × Python 3.11，另 ubuntu × 3.12–3.14；`chrome`：仅 ubuntu | ✓ 但只跑 `-m "not chrome"` | `uv sync --locked --dev --all-extras`；`uv run --no-sync pytest tests -m "not chrome"`。Windows 上未指定 shell，命令都是单行，不受影响 |
| `lint.yml` | 三个 job，均 ubuntu-latest | — | ruff、pre-commit、pyright |
| `package.yaml` | `build`：ubuntu；`build_test`：三系统 × Python 3.11 / 3.13 | ✓ | `uv build` 后安装 wheel 冒烟；全仓库唯一的 `if [[ "$RUNNER_OS" == "Windows" ]]` 分支在这里，用来激活 `Scripts\activate` |
| `install-script.yml` | 前三个 job ubuntu；`test-pip-install` 三系统 | ✓ | skill 同步检查、uvx 运行、pip 安装冒烟；PATH 同时追加 `bin` 和 `Scripts` |
| `docker.yml` | ubuntu，`linux/amd64` 与 `linux/arm64` | — | 只有 Linux 容器 |
| `publish.yml` | ubuntu | — | 测试、构建、PyPI 可信发布 |
| `claude.yml`、`stale-bot.yml` | ubuntu | — | 机器人 |

`tests/ci/test_workflows.py` 对工作流文件做了断言（action 固定到 40 位 commit、没有 `curl | sh`、dev 工具在标准依赖组等），但**没有任何断言涉及 Windows**。

### 5.2 测试覆盖

| 测试类型 | Windows 是否覆盖 | 说明 |
|----------|-----------------|------|
| 单元测试 `-m "not chrome"` | ✓ | 三系统 × Python 3.11 |
| Chrome 端到端 `-m chrome` | ✗ | 仅 ubuntu。静态统计 815 个测试函数里约 129 个直接或间接依赖真实 Chrome |
| lint、pyright、pre-commit | ✗ | 仅 ubuntu |
| wheel 构建与安装冒烟 | ✓ | `package.yaml`、`install-script.yml` |
| Docker 冒烟 | ✗ | 仅 Linux 容器 |
| 发布 | ✗ | 仅 ubuntu |

测试的 Chrome 发现（`tests/ci/conftest.py:55-62`）依次查 `$CHROME`、macOS 路径、`C:\Program Files\Google\Chrome\Application\chrome.exe`，再用 `shutil.which` 找 5 个名字。Windows 路径只硬编码了这一个，比产品代码的 `find_binary()` 窄（不看 `Program Files (x86)`、`%LOCALAPPDATA%` 和 Edge）。

Windows CI 上会被跳过的非 chrome 测试（依赖 `ps`、`/dev/fd`、`os.fork`、`SIGKILL`、`SIGHUP`、`RLIMIT`）：`test_agent.py:1122, 1172`、`test_compat.py:993`、`test_repl.py:72, 709`、`test_browser.py:1132, 1557`、`test_login.py:156`、`test_missing_key.py:356`、`test_harness_cloud.py:775`、`test_workflows.py:83, 128`、`test_telemetry.py:2150`。其中 `test_local_browser.py` 的 15 个 `posix_only` 测试包含“Python 被强杀后的清理”，Windows 上没有等价测试。

反过来，也有 Windows 专属的测试：`test_harness_cloud.py:549, 566`；`test_browser.py:1168-1183` 在所有平台上用 monkeypatch 验证 `check_loop()`。

## 6. 依赖兼容性

### 6.1 含原生或平台代码的依赖

| 依赖 | 是否需要编译 | Windows 支持 |
|------|-------------|--------------|
| browser-harness 0.1.13 | 否（纯 Python，含 ctypes） | ✓ 上游有显式的 Windows 分支，见下表 |
| pydantic-core 2.50.4、rpds-py、cryptography 50.0.2 | 是（Rust / C） | ✓ PyPI 有预编译 wheel |
| pillow 12.3.0 | 是 | ✓ 预编译 wheel |
| pywin32 312 | 是 | ✓ 由 `mcp` 以 `sys_platform == 'win32'` 标记引入 |
| websockets 15.0.1 | 可选加速 | ✓ 纯 Python 回退 |

browser-harness 是实际拉起 daemon 和浏览器的包，本机没有它的源码，所以只读地查看了上游 `v0.1.13` 标签：

| 位置（browser-harness `v0.1.13`） | Windows 处理 |
|-----------------------------------|--------------|
| `src/browser_harness/_ipc.py:1, 7, 72-93` | IPC 在 POSIX 用 `AF_UNIX`，在 Windows 用 TCP loopback + token（注释：uv 安装的 Python 在 Windows 上没有 `socket.AF_UNIX`）；daemon 启动用 `CREATE_NEW_PROCESS_GROUP \| CREATE_NO_WINDOW` |
| `src/browser_harness/daemon.py:63-74, 102-106` | Chrome profile 候选目录在 `%LOCALAPPDATA%` 下（Chrome、Chrome SxS/Beta/Dev、Chromium、Edge、Brave） |
| `src/browser_harness/daemon.py:208-215` | Windows 上用命名互斥体判断浏览器是否在运行，检查 `chrome.exe`、`msedge.exe`、`chromium.exe`、`brave.exe`、`helium.exe` |
| `src/browser_harness/daemon.py:666-668` | TCP loopback 的 token 校验（任何本地进程都能连回环端口，所以每个请求都要带 token） |
| `src/browser_harness/admin.py:58-98` | 用 ctypes 调 `GetProcessTimes` 读进程创建时间，防止 pid 复用 |
| `src/browser_harness/admin.py:271-281` | 文件锁：Windows `msvcrt.locking`，其他平台 `fcntl.flock` |
| `src/browser_harness/admin.py:148-154` | Windows 上用 PowerShell 的 `Get-CimInstance Win32_Process` 读命令行 |
| `src/browser_harness/admin.py:579-582, 1203-1216, 1320-1323` | daemon 的命令行是 `[sys.executable, "-m", "browser_harness.daemon"]`；用 `tasklist` 查浏览器进程；用 `cmd /c start` 经由 App Paths 启动浏览器 |

### 6.2 可疑依赖

| 依赖 | 问题 | 替代方案 |
|------|------|----------|
| pywin32（`pythoncom`、`win32com`） | `browser_use/mcp/cli_mcp.py:141-142` 直接使用，但 `pyproject.toml` 没有声明。目前靠 `mcp` 的 Windows 标记带进来。如果 `mcp` 以后不再依赖它，`_spawn_outside_job()` 会返回 `False`：reaper 留在 MCP 客户端的 Job Object 里，客户端被杀时 reaper 也随之被杀，云浏览器会一直计费到超时（正常关闭仍由 `cli_mcp.py:1087-1094` 兜底） | 在 `pyproject.toml` 里声明 `pywin32; sys_platform == 'win32'` |
| truststore、certifi | `browser_use/utils.py` 直接使用，同样未声明。由 `httpx2` 带入；缺失时回退 certifi | 同上，或保留现有的回退并写明 |

没有发现 Windows 上装不上的依赖。

## 7. 已正确处理的适配

| # | 适配项 | 文件:行号 | 处理方式 |
|---|--------|-----------|----------|
| 1 | REPL worker 的启动标志 | `browser_use/repl/session.py:401-415` | Windows 用 `CREATE_NEW_PROCESS_GROUP`，其他平台用 `start_new_session=True` |
| 2 | 进程树终止 | `browser_use/repl/session.py:222-237, 261-301` | Job Object（`KILL_ON_JOB_CLOSE`）+ `TerminateJobObject` + `taskkill /T` |
| 3 | worker 自建 Job | `browser_use/repl/worker.py:1224-1228` | cell 里启动的进程随 worker 一起结束，无论 worker 怎么退出 |
| 4 | 父进程存活探测 | `browser_use/repl/worker.py:1176-1195` | `OpenProcess(SYNCHRONIZE)` + `WaitForSingleObject` |
| 5 | 事件循环检查 | `browser_use/repl/session.py:68-75` | 在任何浏览器（包括按秒计费的云浏览器）启动之前，对 `SelectorEventLoop` 给出明确报错 |
| 6 | 传输方式 | `browser_use/repl/session.py:366-379`；`browser_use/repl/worker.py:1231-1234` | worker 回连 `127.0.0.1` 并发送 token，不依赖文件描述符传递 |
| 7 | 浏览器查找 | `browser_use/browser/local.py:172-187, 210-235` | `chrome.exe`、`msedge.exe`；根目录取 `PROGRAMFILES`、`PROGRAMFILES(X86)`、`LOCALAPPDATA`；能找到 Playwright 缓存里的 `chrome-win*/chrome.exe` |
| 8 | 文件锁 | `browser_use/browser/local.py:295-308` | `msvcrt.locking` / `fcntl.flock` 二选一 |
| 9 | 浏览器与 watchdog 的启动 | `browser_use/browser/local.py:444-451, 562-570` | 与第 1 项相同的双分支 |
| 10 | 删除临时 profile | `browser_use/browser/local.py:487-493` | 针对文件锁延迟重试 20 次 |
| 11 | 终端判定与编码 | `browser_use/cli.py:1148-1163, 1222-1224, 499-500`；`browser_use/repl/session.py:394`；`browser_use/repl/worker.py:1111, 1239-1240` | `GetConsoleMode`；stdin 用 `utf-8-sig`；`PYTHONUTF8`；输出文件 `newline=''` |
| 12 | MCP 的退出清理 | `browser_use/mcp/cli_mcp.py:107-133, 931-946, 1077-1094` | reaper 用 `GetProcessTimes` 校验 pid；通过 WMI 把 reaper 拉到 Job Object 之外；退出前停掉云浏览器 |
| 13 | 信号兜底 | `browser_use/browser/browser.py:388-396, 533` | `getattr(signal, 'SIGKILL' / 'SIGHUP', …)`；`atexit` 注册 `_stop_all` |
| 14 | 遥测的进程探测与退出发送 | `browser_use/telemetry/service.py:164-191, 609-615` | 不用 `os.kill(pid, 0)`；启动标志含 `NO_WINDOW` |
| 15 | TLS 信任系统证书 | `browser_use/utils.py:23-51` | truststore 优先，兼容 `SSL_CERT_FILE`；针对 Windows 上 `CERTIFICATE_VERIFY_FAILED` 的修复 |
| 16 | 其余跨平台处理 | `browser_use/utils.py:102-116, 135-141`；`auth.py:34-73, 149-164`；`harness_cloud.py:202`；`update_check.py:67`；`telemetry/stats.py:167, 220, 346, 395-403`；`mcp/cli_mcp.py:174-179, 263-268, 373-394`；`telemetry/service.py:98-119` | `resource` no-op、显示器判定、`SIGINT` 处理、带空格的路径加引号、路径脱敏、非 UTF-8 控制台下替换 `open`、`os.link` 回退 |

git 历史也印证了这是一次有计划的适配：1.0.0 前后有一整批 Windows 专项提交，例如 `7237bb5d6`（SelectorEventLoop 上提前报错）、`4831f842f`（Windows job object）、`baf4c4f5e`（worker 加入 kill-on-close job）、`84281c8fb`（避免 `\r\r\n`）、`86bdc127a`（MCP server 在客户端死掉后停云浏览器）、`f0b0c1076`（CLI 在 Windows 上不自替换）。

## 8. 修复建议

### 8.1 必须修复 (HIGH)

无。没有发现会让安装或导入在 Windows 上失败的问题。

### 8.2 建议修复 (MEDIUM)

**M1. 补上 Windows 上的残留调试端口检查**（`browser_use/browser/local.py:78-79`）

`_left_over()` 的目的，是防止 browser-harness 附着到一个“占着旧端口、却不是浏览器”的进程。Windows 上它直接返回 `False`，这层保护就没有了。可以考虑的方向：Windows 上不走 `SingletonLock` 的 mtime 比较，而是复用同文件里已有的 `_holder_wrote_it()`（`local.py:88-101`）——它跨平台地读取 `DevToolsActivePort` 里的端口和路径，再向 `/json/version` 确认监听方的 `webSocketDebuggerUrl` 是否与文件一致。按项目约定，修复需要配一个先失败后通过的回归测试。改动前应先确认 browser-harness 0.1.13 在 Windows 上是否有自己的兜底（本次未能在运行时确认）。

**M2. 给 CLI 补 PowerShell 用法**

`browser-use <<'PY' … PY` 是 CLI 在文档里唯一的用法（`README.md`、`skills/browser-use/SKILL.md:38-44, 124-132`、`browser_use/cli.py:1001-1096` 的帮助文本）。本机 PowerShell 5.1 实测把它解析成重定向并报“重定向运算符后面缺少文件规范”。建议：

- 在 README、SKILL.md 和 `--help` 里加等价的管道写法，例如 `"print(page_info())" | browser-use`（这种写法本次没有实测；PowerShell 5.1 向原生命令传非 ASCII 内容前还需要把 `$OutputEncoding` 设为 UTF-8）。
- 或者让 CLI 检测到 PowerShell 时直接提示改用 Git Bash / WSL。
- `browser-use skill install` 支持 `~/.copilot`、`~/.cursor` 等目录，说明项目是面向 Windows 上的编码代理的，这个缺口值得补。

### 8.3 可选改进 (LOW)

1. **声明隐式依赖**：`pywin32; sys_platform == 'win32'`，以及 `truststore`（或保留回退并写明）。
2. **给 `taskkill` 调用加 `timeout=`**，并放到线程里执行，避免阻塞事件循环（`repl/session.py:232`、`browser/local.py:525`）。
3. **worker 和 watchdog 加 `CREATE_NO_WINDOW`**，与遥测退出发送器、MCP reaper 保持一致。
4. **净化下载文件名**：过滤 Windows 非法字符和保留设备名（`con`、`nul` 等）。
5. **`os.replace` 遇到 `PermissionError` 时短暂重试**，应对杀毒软件和索引服务的占用。
6. **环境白名单补 `PROGRAMFILES(X86)` 和 `PROGRAMW6432`**。
7. **`.gitattributes` 加一行 `*.sh text eol=lf`**；或者给 `bin/` 下的脚本提供 `uv run` 等价的跨平台入口。
8. **配置目录**：考虑在 Windows 上用 `%APPDATA%\browseruse`，或在文档里说明现在用的是 `~\.config`。
9. **Windows CI 加一个带 Chrome 的任务**（本机这类环境是存在的），至少覆盖 `Browser('chromium')` 的启动与停止。
10. **文档**：README 目前没有 Windows 小节，唯一的功能性说明是 `README.md:169` 的半句话（profile 副本模式下需要先退出 Chrome）。

## 9. 兼容性流程图

```mermaid
flowchart TD
    A["在 Windows 上启动"] --> B{"入口"}
    B -- "Python 库" --> C["check_loop()"]
    C --> D{"事件循环是 Proactor？"}
    D -- "否，SelectorEventLoop" --> E["RuntimeError，提示去掉 WindowsSelectorEventLoopPolicy"]
    D -- 是 --> F["browser.start()"]
    B -- "CLI 或 MCP server" --> F
    F --> G{"浏览器后端"}
    G -- "Browser()，云浏览器" --> H["POST /api/v4/browsers<br/>daemon 走 TCP loopback 加 token"]
    G -- "chromium，自启动" --> I["find_binary()<br/>chrome.exe 或 msedge.exe<br/>PROGRAMFILES、LOCALAPPDATA"]
    G -- "chrome，已打开的 Chrome" --> J["共用默认 daemon<br/>Chrome 需允许远程调试<br/>profile 副本模式下要先退出 Chrome"]
    G -- "cdp_url" --> K["连接现成的 CDP 端点"]
    H --> L["worker：Popen 加 CREATE_NEW_PROCESS_GROUP<br/>加入 KILL_ON_JOB_CLOSE 的 Job Object"]
    I --> L
    J --> L
    K --> L
    L --> M["运行结束：Repl.close()<br/>TerminateJobObject 加 taskkill /T"]
    M --> N["停浏览器：先发 CDP Browser.close<br/>失败则等 5 秒后强杀"]

    O["已知缺口"] -.-> J
    O -.-> P["残留 DevToolsActivePort 的检查被跳过"]
    O -.-> Q["SIGTERM 与 SIGHUP 处理器不触发"]
    O -.-> R["CLI 文档只有 bash 写法"]
```
