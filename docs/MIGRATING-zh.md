# 从 browser-use 0.x 迁移到 1.0

> 本文是仓库根目录 [`MIGRATING.md`](../MIGRATING.md)（browser-use 1.0.9）的中文翻译。代码标识符、参数名、命令、环境变量和程序输出的原文保留英文，以便与代码和报错对照；中英文如有出入，以英文原文为准。

1.0 更换了引擎。Agent 不再每一步从 DOM 摘要里挑选一个动作，而是在一个持久 REPL 里编写 Python，使用 [browser-harness](https://github.com/browser-use/browser-harness) 的辅助函数和原生 CDP，底层基于 [Pydantic AI](https://ai.pydantic.dev)。0.x 常用的接口（`Agent`、`Browser`、`Tools`、`run()`、`final_result()`）仍然可用。凡是 1.0 无法兑现的用法，都会在浏览器启动或产生任何费用之前抛出明确的错误，绝不悄悄变成空操作。0.x 有而 1.0 去掉的功能会抛出同一个错误："`<feature>` was removed in browser-use 1.0. Open an issue at https://github.com/browser-use/browser-use/issues if you need it. In 1.0: `<the alternative>` Migration guide: https://github.com/browser-use/browser-use/blob/main/MIGRATING.md"（有替代方案时才带 "In 1.0" 那部分）；[1.0 中移除的内容](#10-中移除的内容)和[其他已移除的模块](#其他已移除的模块)列出了全部条目。

需要继续用 0.x？锁定版本：`pip install 'browser-use<1'`。

## 默认行为的变化

| | 0.x | 1.0 |
|---|---|---|
| 模型（`llm=None`） | 必填 | `bu-4.0`（BU 4.0，高推理强度，每 100 万输入/输出 token 收费 $1.80/$9.00），运行在 Browser Use 网关上；另有 `bu-4.0-mini` 和 `bu-4.0-pro`。`bu-fast`（`gpt-6-luna`，中等推理强度，$0.12/$0.60）和 `bu-ultrafast`（同一个模型，低推理强度，走优先级通道）仍然可用 |
| 浏览器（`Browser()`） | 本地 Chromium | Browser Use 云浏览器（`Browser('chromium')` / `local=True` 表示用本地浏览器） |
| Key | 每家提供商各用一个 | 统一使用一个 Browser Use Key：`browser-use login`（保存在 `~/.config/browser-harness/auth.json`，与 CLI、MCP 服务器和 browser-harness 共用），或者用 `BROWSER_USE_API_KEY`（设置后以它为准）。工作目录里的 `.env` 会在导入时读取，与 0.x 相同。没有 Key 时，在交互式终端（不是 CI、notebook 或管道输入）里运行会先登录一次然后继续：桌面环境下打开登录页，通过 SSH 或在没有桌面的 Linux 上则打印一个链接和一个验证码（容器里不会，除非设置 `BROWSER_USE_AUTO_LOGIN=true`）。按 Ctrl-C 仍像以前一样抛出 `MissingAPIKeyError`；`BROWSER_USE_AUTO_LOGIN=false` 关闭自动登录 |
| Python | >= 3.11 | >= 3.11 |
| 访问 localhost / 内网 IP 的任务 | 可用 | 云浏览器访问不到它们：给一条警告，改用 `Browser('chromium')` |
| 云代理 | API 的默认值 `us` | `us`（`cloud_proxy_country_code=None` 关闭代理） |
| 云实时视图 | | 把链接打印到 stderr；`live_view=True` 还会打开它，`live_view=False` 隐藏它 |

## Agent(...) 的参数

**保留**：行为与 0.x 相同。`use_vision=False` 保留：不会有截图发给模型。1.0 用不上的 0.x 调参项（`use_vision=True` / `'auto'`、`vision_detail_level`、`llm_screenshot_size`、`max_actions_per_step`、`flash_mode`、`use_thinking`、`max_failures`、`final_response_after_failure`、`calculate_cost`、`highlight_elements`：改用 `highlight_actions`）各记录一条警告后忽略。其余所有 0.x 参数都会在 `Agent(...)` 里抛出 `TypeError` 并点名该参数（列在[1.0 中移除的内容](#10-中移除的内容)里）；0.x 从没有过的参数会提示它不是 1.0 的选项（`Agent(max_steps=...)` 会指向 `agent.run(max_steps=...)`）。

| 0.x 参数 | 1.0 |
|---|---|
| `task` | 保留 |
| `llm` | 保留：`ChatBrowserUse`、`ChatOpenAI`、`ChatAnthropic`、`ChatGoogle`，或者 Pydantic AI 的模型字符串或 Model。默认 `bu-4.0` |
| `browser`、`browser_session` | 保留：传入 `Browser(...)` |
| `tools`、`controller` | 保留：传入 `Tools()`（见下文） |
| `output_model_schema` | 保留：`result.structured_output` |
| `sensitive_data` | 保留：`{'name': 'value'}` 可在任何页面输入；限定域名的 `{'https://site.com' or '*.site.com': {'name': 'value'}}` 只在匹配的页面上输入（0.x 的写法：不带协议表示仅 https）。模型用 `type_secret('name')` 输入值；名字以 `bu_2fa_code` 结尾的条目存放 TOTP 种子，输入当前的 6 位验证码，与 0.x 相同；0.x 的 `<secret>name</secret>` 占位符不再被替换：单元格若把它（或 `<secret:name>`）发给页面，会抛出错误并提示 `type_secret('name')`，且什么都不发送；在单元格输出、检查点、工具结果、任务和结果里，值都被替换成 `<secret:name>`。这不是沙箱：具体哪些地方会脱敏见[机密信息的信任模型](#机密信息的信任模型) |
| `extend_system_message` | 保留 |
| `use_judge`、`ground_truth` | 保留，改名为 `judge` 和 `judge_context`（见下） |
| 0.x 接受的其他所有参数 | 已移除：[1.0 中移除的内容](#10-中移除的内容) |
| 新增：`judge`、`judge_context` | `judge=True`（默认）：每次有步骤的运行结束后，向 Agent 自己的模型再发一次请求，以低强度依照任务评判这次运行的记录（12 万字符的文本，机密已脱敏）；开启视觉时（`use_vision=False` 只发文本）还会附上本次运行最后 4 张不重复的图片，包括最终页面，原样发送（不脱敏）。模型拒绝图片时，会再单独发一次纯文本。`result.judgement` 包含 `success`、`failure_reason`、`description`、`prompt_injection_detected`、`bot_block_or_captcha_detected` 和 `gotchas`（给下一个 Agent 的、关于这些网站的简短通用经验，成功时也有：Agent 不得不重试或绕过的地方）；它消耗的 token 和费用计入 `result.usage` 和 `result.cost_usd`。评判失败会记录一条警告，`result.judgement` 保持为 `None`。`judge_context` 是你的评判标准或期望答案，judge 会把它放在最前面。开启使用统计时，`agent_event` 会带上评判结果，其中每段文本都像错误信息一样经过清洗。`judge=False` 不发送评判请求 |
| 新增：`reasoning`、`mode`、`workspace`、`web_search`、`max_context_chars`、`highlight_actions` | `reasoning='medium'`（适用于 OpenAI 推理模型、网关、Anthropic、Google；在网关上 bu-* 别名使用自身的强度，列出的 OpenAI 模型为 'medium'；OpenAI 兼容的聊天后端会忽略它并给出警告：改用 `ChatOpenAI(..., reasoning_effort=...)`）；`mode='ultrafast'`（`bu-fast` 和 `bu-ultrafast` 的默认值；`mode='default'` 表示退出）；`workspace` 存放 Agent 的文件（默认是新建的临时目录 `browser-use-*`，运行后保留：里面有页面文本、截图和单元格输出，用完请删除，或者传入你自己的 `workspace=`）；`web_search=True` 给 Agent 提供 `search()`（Browser Use 网页搜索，走网关主机，`POST /api/v4/search`，使用网关模型的 Key 或 Browser Use Key；按搜索次数计费；响应里报告的每一笔费用（`browser_use.charge_usd`）都会加到 `result.cost_usd`，没有报告费用的响应不加，未知模型的费用保持 `None`），默认关闭；没有 Browser Use Key 或设置了 `allowed_domains` 时传 `True` 会抛错。关闭时系统提示词不变；`max_context_chars`：对话超过这个字符数的 75% 时，Agent 会把历史压缩成一个摘要检查点（默认是模型上下文窗口每 token 对应 4 个字符，与 Browser Use Pi 一致；pydantic-ai 不知道窗口大小时为 240k；在提供商做服务端压缩的地方不起作用：OpenAI Responses、网关）；`highlight_actions=False` 关闭 Agent 点击或输入位置的橙色角括号（默认开启） |

## Agent 的方法

| 0.x | 1.0 |
|---|---|
| `await agent.run(max_steps=...)` | 保留，但默认值从 500 改为 100：一步是一次模型请求（一个 Python 单元格，或一次交付）。另有 `timeout=1700`：Agent 循环的秒数（模型请求和单元格）。之前的浏览器启动和之后的浏览器停止 / 云端下载收集不计入。与 0.x 相同，第 `max_steps` 次请求是仅交付的一轮（强制结束），所以 `max_steps=N` 留给浏览器 `N - 1` 步；其后可能跟一次交付修复请求（针对占位回答，或本该结构化的 `output_model_schema` 结果却被用纯文本回答的情况；`str` 任务用纯文本回答就算结果）。`max_steps < 1` 或 `timeout <= 0` 在任何浏览器启动之前抛出 `ValueError`，`task` 不是非空字符串时也一样。在运行中的事件循环里调用 `run_sync()` 会抛错：改用 `await agent.run()`。配置错误（缺少 Key、已移除的选项、错误的参数）在任何浏览器启动之前抛出；此后 `run()` 不再抛错：Key 或模型被拒（预检）、浏览器启动失败（云端创建返回 402/5xx/超时，守护进程无法接入）以及运行过程中的失败，都返回 `status='error'` 并带上 `result.error`（取消任务仍然抛出 `CancelledError`）。`on_step_start` / `on_step_end`：已移除 |
| `agent.run_sync()` | 保留 |
| `agent.add_new_task(task)` | 保留：下一次 `run()` 接着同一段对话继续 |
| `await agent.close()`、`async with Agent(...)` | 保留；`run_sync()` 之后用 `agent.close_sync()` |
| `run()` 结束时浏览器停止 | 保留，除非设置了 `Browser(keep_alive=True)` |
| `pause()`、`resume()`、`stop()`、`step()`、`multi_act()`、`save_history()`、`load_and_rerun()`、`rerun_history()`、`detect_variables()` | 已移除：[1.0 中移除的内容](#10-中移除的内容) |

## 返回结果（AgentHistoryList）

| 0.x | 1.0 |
|---|---|
| `final_result()`、`is_done()`、`structured_output`、`total_duration_seconds()`、`number_of_steps()` | 保留 |
| `errors()`、`has_errors()` | 行为变化：只有结束本次运行的那个错误（`result.error`）。0.x 每一步列一条；Agent 自己恢复的单元格错误现在在 `result.messages` 里 |
| `is_successful()` | 保留：运行未完成时为 `None`，否则是 Agent 的判定（`result.success`）。这只是 Agent 自己的说法。`finish(result, success)` 里的判定是可选的（0.x 的 `done` 默认为 `True`）：模型没给，或者用纯文本回答而没有调用 `finish` 时为 `None`，所以缺少判定绝不会被当成成功。`is_done()` 只说明运行已完成。要得到 0.x 的默认行为，用 `r.is_done() and r.success is not False` |
| `history`、`urls()`、`screenshots()`、`screenshot_paths()`、`action_names()`、`action_history()`、`action_results()`、`model_thoughts()`、`model_outputs()`、`model_actions()`、`model_actions_filtered()`、`extracted_content()`、`agent_steps()`、`last_action()`、`save_to_file()`、`load_from_file()`、`get_structured_output()`、`add_item()`、`is_judged()`、`is_validated()`（`result.judgement`）、`load_from_dict()`、`save_as_playwright_script()`、`input_token_usage()`（`result.usage['input']`） | 已移除（`AttributeError`）：不再有按步划分的动作。改用 `result.messages`、`result.status`、`result.partial` 和 `agent.workspace` 里的文件 |
| 新增 | `status`（`completed`、`max_steps`、`timeout`、`error`；达到 `max_steps` 或超时的运行会得到一次强制的交付轮，仍然返回 `completed`，Agent 报告任务未完成时为 `success=False`；`max_steps` 和 `timeout` 表示什么都没有交付：读取 `partial`）、`success`、`partial`（最后一次 `checkpoint(..., partial=True)`；普通的 `checkpoint()` 只是草稿，不会设置它，所以需要时在任务里点名这个标志："after each page, save the titles with checkpoint('titles.json', titles, partial=True)"）、`judgement`（judge 的判定、标签和 gotchas；`judge=False` 时为 `None`）、`usage`、`cost_usd`（只含模型、judge 和网页搜索的费用：云浏览器及其代理另行计费，见 `GET /api/v4/browsers/{browser.id}` 返回的 `browserCost` 和 `proxyCost`）、`messages` |

## Browser(...)

| 0.x | 1.0 |
|---|---|
| `Browser()` / `BrowserSession()` | `Browser()` 现在是云浏览器；导入 `BrowserSession` 和 `BrowserProfile` 会抛错 |
| `Browser(use_cloud=True)` | 保留（现在是默认） |
| `Browser(use_cloud=False)` | `Browser('chromium')`（`Browser(local=True)` 等价）：新启动一个本地 Chrome/Chromium/Edge，使用它自己的临时配置文件，启动方式与 0.x 相同，停止时删除 |
| `headless`、`executable_path` | 对 1.0 自己启动的浏览器保留（`'chromium'`，带 `profile=` 的 `'chrome'`）。`headless=None`（默认）表示只在没有显示器时无头运行 |
| `user_data_dir` | 搭配 `Browser('chromium', user_data_dir=...)` 保留：一个在多次运行之间保留的专用配置目录。Chrome 自己的默认目录会抛错：Chrome 136+ 拒绝在它上面做远程调试 |
| `Browser.from_system_chrome()`、`profile_directory` | `Browser('chrome')` 接入你已经打开的 Chrome（启用一次 chrome://inspect/#remote-debugging，点击 Allow）。`Browser('chrome', profile='Work')` 基于该配置文件的临时副本启动一个新 Chrome（显示名或目录名，例如 `'Profile 1'`）：带你已有的登录，Chrome 同步关闭，不回写任何内容。你的 Chrome 可以保持打开（Windows 上要先把 Chrome 退出，Chrome 在那里锁住了它的 Cookie） |
| `keep_alive=True` | 保留；在两次运行之间结束的云浏览器（`cloud_timeout` 到期、在控制台被停止）会在下一次运行时被替换成新的，并给出警告 |
| `await browser.close()`、`await browser.kill()` | 保留：它们会停止浏览器，和 `await browser.stop()` 一样（`keep_alive=True` 的浏览器也会被停）。`stop_session()` 会抛错：改用 `stop()`。除非 `keep_alive=True`，`Agent.run()` 会停止浏览器 |
| `cdp_url` | 保留。`headers`（0.x：随 `cdp_url` 的连接请求发送，例如用于 AWS Bedrock AgentCore SigV4）会抛错，直到浏览器守护进程能够在 WebSocket 握手时发送它们为止：改用不需要请求头的 `cdp_url` |
| `cloud_profile_id`、`cloud_proxy_country_code`、`cloud_timeout` | 保留（0.x 的别名 `profile_id`、`proxy_country_code`、`timeout` 和 `cloud_browser=True` 会抛错并指出这些名称） |
| `cloud_browser_params` | 抛错：改用 `cloud_profile_id`、`cloud_proxy_country_code`、`cloud_timeout` |

在 1.0 的预发布版本里，`Browser(local=True)` 表示“你的 Chrome”；现在它等价于 `Browser('chromium')`。要用你自己的 Chrome，写 `Browser('chrome')`。不适用于该浏览器的选项（云浏览器上的 `headless`、`'chromium'` 上的 `profile`、本地浏览器上的 `cloud_profile_id` 等）会抛出 `ValueError` 并给出正确的写法。

`Browser('chrome')` 的接入位置与 browser-harness 一致：优先接入正在运行的默认守护进程，否则接入第一个开着远程调试的浏览器，Google Chrome 优先。同时开着多个且都不是 Google Chrome 时，它会抛错而不是猜。

其余所有 0.x 的 `BrowserProfile` / `BrowserSession` 选项都会抛出 `TypeError` 并点名该选项；其余所有 0.x 的 `BrowserSession` / `BrowserContext` 方法或属性（0.1 到 0.13：`get_current_page`、`navigate_to`、`get_tabs`、`take_screenshot`、`get_state_summary`、`get_or_create_cdp_session`、`new_context`、`cookies` 等）都会抛出 `AttributeError` 并给出 1.0 的替代做法：Agent 用 Python 操作页面（browser-harness 辅助函数和原生 CDP）。这些选项的替代做法如下：

| 0.x 选项 | 1.0 |
|---|---|
| 其他启动选项：`channel`、`args`、`ignore_default_args`、`env`、`chromium_sandbox`、`devtools`、`enable_default_extensions`、`disable_security`、`is_local` | 抛错。`channel`：改传 `executable_path=`。以 root 身份或在容器里的 Linux 上会加上 `--no-sandbox`；如果 Chrome 报告没有可用的沙箱，还会再加一次 |
| 服务器 / Docker / CI（`browser-use install`、0.x 的 Dockerfile） | `Browser('chromium')` 在这些环境下默认无头运行（没有显示器）；或者用 `Browser()`（云浏览器）。`browser-use install` 仍然会下载 Playwright 的 Chromium（Linux 上连同系统依赖），在没有安装 Chrome 时 `Browser('chromium')` 会找到它；也可以把 `BH_CHROME_PATH` / `CHROME_PATH` 指向一个浏览器可执行文件 |
| 窗口与身份：`window_size`、`window_width`、`window_height`、`window_position`、`viewport`、`no_viewport`、`screen`、`device_scale_factor`、`user_agent`；0.6 Playwright 时期的 `locale`、`timezone_id`、`color_scheme`、`contrast`、`forced_colors`、`reduced_motion`、`is_mobile`、`has_touch`、`extra_http_headers`、`offline`、`java_script_enabled`、`bypass_csp`、`ignore_https_errors`、`service_workers`、`base_url` | 在任务里说明：Agent 可以自己发送 `Emulation.setUserAgentOverride`，在本地浏览器上还可以发送 `Emulation.setDeviceMetricsOverride`。无头启动使用 1440x900 的窗口。云浏览器接受 `Emulation.setDeviceMetricsOverride` 和 `Network.setUserAgentOverride`，但不产生任何改变：页面保持它自己的视口和用户代理。在云浏览器上用 `Emulation.setUserAgentOverride`；需要别的视口时用 `Browser('chromium')` |
| 下载：`downloads_path`、`accept_downloads`、`auto_download_pdfs` | 云浏览器：浏览器下载的文件在运行结束时被复制到 `agent.workspace/downloads`（`keep_alive=True` 时也是）。`Browser('chromium')` 和 `Browser('chrome', profile=...)`：下载直接落在 `agent.workspace/downloads`。`result.downloads` 列出本次运行在其中新增的文件。运行过程中 Agent 用 `downloads()` 查看已完成的下载（云浏览器：API 的列表）。`Browser('chrome')`（你的 Chrome）和 `cdp_url`：使用浏览器自己的下载目录，没有 `downloads()` |
| `permissions` | 在任务里说明：Agent 可以发送 `Browser.grantPermissions` |
| `proxy`（`server`、`bypass`、`username`、`password`） | 云浏览器：`cloud_proxy_country_code`。本地：暂不支持 |
| `storage_state`、`cookie_whitelist_domains` | 云浏览器：`cloud_profile_id` 保留登录状态。本地：`Browser('chrome')` / `Browser('chrome', profile=...)` 使用你已有的登录；`Browser('chromium', user_data_dir=...)` 保留它自己的 |
| 录制：`record_video_dir`、`record_video_size`、`record_video_framerate`、`record_har_path`、`record_har_content`、`record_har_mode`、`record_har_omit_content`、`record_har_url_filter`、`traces_dir` | 已移除。`result.messages` 就是完整记录；`live_view=True` 实时显示云浏览器 |
| `highlight_elements`、`interaction_highlight_color`、`interaction_highlight_duration` | 已移除：默认对操作加高亮（橙色角括号显示 1 秒，从不出现在 Agent 自己的截图里）；`Agent(highlight_actions=False)` 关闭它 |
| 0.x 引擎调参：`dom_highlight_elements`、`filter_highlight_ids`、`paint_order_filtering`、`cross_origin_iframes`、`max_iframes`、`max_iframe_depth`、`minimum_wait_page_load_time`、`wait_for_network_idle_page_load_time`、`wait_between_actions`、`deterministic_rendering`、`demo_mode`；0.1/0.6 的 `maximum_wait_page_load_time`、`viewport_expansion`、`include_dynamic_attributes`、`cached_state`、`default_timeout`、`default_navigation_timeout`、`slow_mo`、`strict_selectors` | 已移除：它们是用来调 0.x DOM 引擎的。删掉即可 |
| 0.6 的 `handle_sigint`、`handle_sigterm`、`handle_sighup`；`stealth`；`cookies_file`；`context` | 已移除：1.0 启动的浏览器在进程退出时被停止；云浏览器以隐蔽设置运行（`Browser()`）；`cookies_file` 的用法同 `storage_state`；`context`：把选项传给 `Browser(...)` |
| `allowed_domains`、`prohibited_domains`、`block_ip_addresses` | 保留，在所有模式下都可用，沿用 0.x 的写法：见[域名限制](#域名限制) |
| `captcha_solver` | 对云浏览器保留：它们会自动解验证码；`Browser(captcha_solver=False)` 在浏览器启动时关闭求解器并保持关闭（会告知 Agent 自己处理验证码；`solve_captcha()` 报告求解器不可用）。其他浏览器没有求解器：`captcha_solver=False` 抛出 `ValueError` |

并行 Agent（0.x 的 `parallel_agents.py` 模式）：给每个 Agent 各自的 `Browser()` 或 `Browser('chromium')`；每个都有自己独立的浏览器和守护进程。一个 `Browser` 已有 Agent 正在运行时，另一个 Agent 对它调用 `run()` 会抛出 `RuntimeError`；一个 `Browser(keep_alive=True)` 可以依次服务多个 Agent。`Browser('chrome')` 一次只能一个：同一进程里的所有实例共用 browser-harness 的默认守护进程和它唯一接入的标签页，两个同时运行会互相挪动对方的标签页。服务端（FastAPI）要为每个请求创建一个 `Browser()`，不要在模块级别只建一个。

## 模型

| 0.x | 1.0 |
|---|---|
| `ChatBrowserUse(model=...)` | 保留：`bu-4.0`（默认）、`bu-4.0-mini`、`bu-4.0-pro`、`bu-fast`、`bu-ultrafast`、`bu-smart`，或新网关上列出的 OpenAI 模型，走无状态的 Responses API，带服务端压缩。0.x 的网关模型 `bu-2-0`、`bu-2-0-mini-preview`、`bu-1-0` 和 `bu-latest` 会被拒绝：要用它们请继续使用 `browser-use<1.0`，或改用 `bu-fast`。0.x 的网关还提供别家的模型（`'anthropic/claude-sonnet-4-6'`、`'google/gemini-3-pro'`）：预检错误会提示用你自己的 Key 配合 `ChatAnthropic(...)` / `ChatGoogle(...)`。`'openai/gpt-5.5'` 会按 `gpt-5.5` 发送。浏览器启动之前，Agent 会读取网关的模型列表（免费）：网关不可达、Key 被拒或模型不在列表里，都会以 `result.error` 结束运行，且不创建浏览器。网关错误（400/401/402/403/404）在 `result.error` 里是一行可以照着处理的说明；`result.cost_usd` 是网关实际收取的费用。其他网关地址：`ChatBrowserUse(base_url=...)`（0.x 的 `BROWSER_USE_LLM_URL` 不再读取） |
| `ChatOpenAI(model, api_key, base_url, temperature, reasoning_effort)` | 保留。api.openai.com 使用 Responses API；网关地址（`https://api.browser-use.com/api/v4/llm/v1`）按 `ChatBrowserUse` 处理（Key：`api_key`，否则 `OPENAI_API_KEY` 里 `bu_` 开头的 Key，否则 Browser Use Key）；其他任何 `base_url` 使用普通的聊天补全接口。其余 0.x 参数抛出 `TypeError` |
| `ChatAnthropic(model, api_key)`、`ChatGoogle(model, api_key)` | 保留，内置（不需要 extra）。其余 0.x 参数抛出 `TypeError` 并给出替代做法：`ChatAnthropic(temperature=...)`：删掉它（Anthropic 的 API 对 Claude 4.x 模型遇到 `temperature` 返回 400）；其余情况：改用带 `settings=` 的 Pydantic AI 模型，例如 `GoogleModel('gemini-flash-latest', settings={'temperature': 0.5})`（`from pydantic_ai.models.google import GoogleModel`）或 `AnthropicModel('claude-...', settings={'max_tokens': 8000})` |
| LangChain 聊天模型（`langchain_openai.ChatOpenAI`、`langchain_anthropic.ChatAnthropic` 等） | 不支持：`Agent(llm=...)` 抛出 `TypeError`。改用 `from browser_use import ChatOpenAI`（`model=` 的写法相同），或者 Pydantic AI 的模型字符串，如 `'openai:gpt-4o'` |
| OpenAI、Anthropic 或 Google 上 Key 被拒或模型不存在 | 在任何浏览器启动之前，Agent 会向提供商查询模型（免费）：Key 被拒或返回 404 时，以 `result.error` 结束运行，且不创建浏览器 |
| `ChatAzureOpenAI(model, api_key, azure_endpoint, api_version)` | 已移除（导入即抛错）：设置 `AZURE_OPENAI_ENDPOINT`、`AZURE_OPENAI_API_KEY` 和 `OPENAI_API_VERSION` 后用 `llm='azure:<deployment>'`。0.x 的 `AZURE_OPENAI_KEY` 不再读取（已改名为 `AZURE_OPENAI_API_KEY`），`OPENAI_API_VERSION` 现在是必填（0.x 默认：`2024-12-01-preview`） |
| `ChatAWSBedrock`、`ChatAnthropicBedrock` | 已移除：`pip install 'pydantic-ai-slim[bedrock]'` 之后用 `llm='bedrock:<model id>'`（例如 `'bedrock:us.anthropic.claude-...'`）；需要 AWS 凭据和 `AWS_DEFAULT_REGION` |
| `ChatDeepSeek`、`ChatOpenRouter`、`ChatCerebras`、`ChatVercel` | 已移除：设置 `DEEPSEEK_API_KEY`、`OPENROUTER_API_KEY`、`CEREBRAS_API_KEY` 或 `VERCEL_AI_GATEWAY_API_KEY` 后，用 `llm='deepseek:deepseek-chat'`、`'openrouter:<vendor>/<model>'`、`'cerebras:<model>'`、`'vercel:<vendor>/<model>'` |
| `ChatGroq`、`ChatMistral` | 已移除：`pip install 'pydantic-ai-slim[groq]'`（或 `[mistral]`）之后用 `llm='groq:<model>'` 或 `'mistral:<model>'`；需要 `GROQ_API_KEY` 或 `MISTRAL_API_KEY` |
| `ChatOllama` | 已移除：`ChatOpenAI('<model>', base_url='http://localhost:11434/v1', api_key='ollama')` |
| `ChatLiteLLM`、`ChatOCIRaw`、`ChatOrcaRouter` | 已移除：在其 OpenAI 兼容端点上用 `ChatOpenAI(model, base_url=...)` |

## 工具

| 0.x | 1.0 |
|---|---|
| `tools = Tools()`、`Controller()` | 保留（0.x 的方法 `act()`、`exclude_action()`、`get_output_model()`、`use_structured_output_action()`、`set_coordinate_clicking()` 会抛错并给出替代做法）。`Tools(exclude_actions=...)`（不带内置动作）、`Tools(output_model=...)`（`Agent(output_model_schema=...)`）、`display_files_in_done_text` 以及 0.1 的 `Controller(headless=..., keep_open=..., disable_security=..., cookies_path=..., browser_config=...)` 会抛错并给出替代做法 |
| 在普通函数上使用 `@tools.action('description')` | 保留：该函数成为模型可调用的工具 |
| `param_model=Model` | 保留 |
| 返回 `ActionResult(extracted_content=...)` 或任意值 | 保留：模型能看到它 |
| 抛出异常的动作 | 保留：模型得到 `ActionResult(error='<Type>: <message>')` 并可以恢复；运行继续（`ModelRetry` 要求模型再调用一次） |
| 注入的参数（`browser_session`、`page_extraction_llm`、`file_system`、`available_file_paths`、`has_sensitive_data`、`cdp_client`、`page_url` 等） | 已移除：动作只能拿到模型传入的参数；浏览器由模型自己操作 |
| `domains=`、`allowed_domains=`、`page_filter=` | 已移除：`Browser(allowed_domains=...)` 限制整个浏览器的导航范围 |
| `requires_browser=`、`terminates_sequence=` | 已移除：动作只能拿到模型传入的参数，并且每一步是一个 Python 单元格。删掉即可 |
| 动作参数中的 `<secret>name</secret>`，被替换为值 | 已移除：该动作不会运行，模型得到一个错误；机密在浏览器里用 `type_secret(name)` 输入 |
| `ActionResult(is_done=True, ...)`、`attachments=[...]`、`images=[...]` | 已移除：模型用 `finish(result)` 结束运行（可选的 `success`）；文件保存到工作区；截图由 Agent 自己拍。源码返回这些内容的动作，在 `@tools.action` 注册时就抛出 `TypeError`，早于任何浏览器启动；没有可读源码的动作在返回它们时抛错，运行随之结束。0.x 的默认值（`is_done=False`、不带 `is_done=True` 的 `success=...`、`attachments=None`）被丢弃 |
| `ActionResult(include_in_memory=...)`、`ActionResult(include_extracted_content_only_once=...)` | 忽略（警告一次）：每个结果都留在对话里；`long_term_memory` 会紧挨着 `extracted_content` 传给模型 |

## 1.0 中移除的内容

每一项都抛出上文那个统一的错误（标为“忽略”的调参项改为警告；参数抛 `TypeError`，`Agent` 和结果对象的方法抛 `AttributeError`，导入抛 `ImportError`，旧工具名抛 MCP 工具错误），并且都发生在任何浏览器启动之前。

| 0.x | 状态 | 1.0 中的做法 |
|---|---|---|
| 步骤回调：`register_new_step_callback`、`register_done_callback`、`register_external_agent_status_raise_error_callback`、`register_should_stop_callback`、`run(on_step_start=...)`、`run(on_step_end=...)` | 已移除 | 实时进度：每一步向 `logging.getLogger('browser_use')` 记录一行 INFO（`step N: <first line of the cell> -> <error>`），位于 `Task: ... (workspace ...)` 这行之后、`completed in N steps` 之前；给它加一个 `logging.Handler` 就能把进度推送给 MCP 客户端或 Web 界面（`BROWSER_USE_LOGGING_LEVEL=warning` 可让它静默）。运行结束后：`result.messages`；`run()` 返回的结果；要提前停止，取消等待 `run()` 的任务，或者传 `run(timeout=...)` |
| `agent.pause()`、`resume()`、`stop()`、`step()`、`take_step()`、`multi_act()` | 已移除 | `task = asyncio.create_task(agent.run())`，然后 `task.cancel()`（在另一个线程里：`loop.call_soon_threadsafe(task.cancel)`）；`run()` 抛出 `CancelledError`，浏览器随之停止。需要部分结果时，给运行加上界限：`run(timeout=..., max_steps=...)` |
| 历史回放：`save_history()`、`load_and_rerun()`、`rerun_history()`、`detect_variables()`、`AgentHistoryList.save_to_file()` / `load_from_file()` | 已移除 | `result.messages` 保存了完整记录；重新运行任务 |
| judge：`judge_llm`、`AgentHistoryList.judgement()` / `is_judged()` / `is_validated()` | 已移除 | judge 使用 Agent 自己的 `llm`；`result.judgement`（`use_judge` 和 `ground_truth` 保留为 `judge` 和 `judge_context`） |
| `generate_gif`、`demo_mode` | 已移除 | 无（`live_view=True` 实时显示云浏览器） |
| 规划器与视觉调参：`use_vision=True` / `'auto'`（忽略；`False` 保留）、`vision_detail_level`（忽略）、`llm_screenshot_size`（忽略）、`sample_images`、`enable_planning`、`planning_replan_on_stall`、`planning_exploration_limit`、`planner_llm`、`planner_interval`、`is_planner_reasoning`、`extend_planner_system_message`、`use_vision_for_planner`、`max_actions_per_step`（忽略）、`flash_mode`（忽略） | 已移除 | Agent 需要时自己截图；每一步是一个 Python 单元格；`mode='ultrafast'` |
| 其他 0.x 循环调参：`loop_detection_window`、`loop_detection_enabled`、`message_compaction`、`max_history_items`、`include_attributes`、`max_clickable_elements_length`、`include_recent_events`、`include_tool_call_examples`、`display_files_in_done_text`、`injected_agent_state`、`source`、`task_id`、`enable_signal_handler`、`_url_shortening_limit`、`max_failures`（忽略）、`final_response_after_failure`（忽略） | 已移除 | 失败的单元格由模型在 `max_steps` 之内重试 |
| `use_thinking` | 忽略 | `reasoning='low' / 'medium' / 'high'` |
| `override_system_message` | 已移除 | `extend_system_message` |
| 0.1 到 0.8 的参数：`browser_context`、`context`、`page`、`validate_output`、`system_prompt_class`、`message_context`、`enable_memory`、`memory_config`、`memory_interval`、`max_input_tokens`、`images_per_step`、`retry_delay`、`save_playwright_script_path`、`cloud_sync`、`preload`、`max_error_length`、`tool_calling_method`、`tool_call_in_content` | 已移除 | 前三个改用 `browser=Browser(...)`；`result.success`；`extend_system_message` / 任务；历史会自动压缩（`max_context_chars`）；其余的删掉即可 |
| Agent 内部成员：`set_task()`、`wait_until_resumed()`、`get_next_action()`、`get_model_output()`、`set_tool_calling_method()`、`create_history_gif()`、`get_trace_object()`、`authenticate_cloud_sync()`、`save_file_system_state()`、`log_completion()`、`logger`、`current_llm_model`、`is_using_fallback_llm`、`browser_context` | 已移除（`AttributeError`） | `add_new_task(task)`；取消任务；`logging.getLogger('browser_use')`；`agent.llm`；`agent.browser` |
| `browser_profile` | 已移除 | 把选项传给 `Browser(...)` |
| `page_extraction_llm`、`extraction_schema` | 已移除 | Agent 用 Python 提取 |
| `file_system_path`、`available_file_paths`、`upload_file` 动作 | 已移除，不再有文件白名单 | `workspace=`：把文件放进去，并在任务里写出文件名；Agent 调用 `upload_file(selector, path)`，云浏览器上也一样。你的用户能读的文件，Agent 都能读取和上传（见[机密信息的信任模型](#机密信息的信任模型)）；不受信任的任务请在容器或虚拟机里运行 |
| `initial_actions`、`directly_open_url` | 已移除 | 在任务里说明 |
| `llm_timeout`、`step_timeout` | 已移除 | `agent.run(timeout=seconds)` 限制 Agent 循环（模型请求和单元格；浏览器启动和停止不计入） |
| `fallback_llm` | 已移除 | 无 |
| `save_conversation_path`、`save_conversation_path_encoding` | 已移除 | `result.messages` |
| `calculate_cost`（忽略）、`pricing_url` | 已移除 | 价格已知时计算 `result.cost_usd`（否则为 `None`）；它只包含模型和网页搜索的费用，不含云浏览器或代理 |
| `skill_ids`、`skills`、`skill_service`（Cloud Skills） | 已移除 | 无 |
| 工具的注入参数（`browser_session`、`page_url`、`cdp_client` 等） | 已移除 | 动作只能拿到模型传入的参数 |
| `@tools.action(domains=...)`、`@tools.action(allowed_domains=...)` | 已移除 | `Browser(allowed_domains=...)` |
| `ChatAzureOpenAI`、`ChatAWSBedrock`、`ChatDeepSeek`、`ChatGroq`、`ChatOllama` 以及其他提供商类 | 已移除 | 每个导入错误都会给出替代做法：见[模型](#模型) |
| `browser-use --mcp` 的工具名（`browser_navigate`、`browser_click`、`browser_type`、`browser_get_state`、`browser_extract_content`、`browser_get_html`、`browser_scroll`、`browser_go_back`、`browser_list_tabs`、`browser_switch_tab`、`browser_close_tab`、`retry_with_browser_use_agent`、`browser_list_sessions`、`browser_close_session`、`browser_close_all`） | 已移除 | `browser_exec`（带 browser-harness 辅助函数的 Python）和 `browser_screenshot` |

## 域名限制

`Browser(allowed_domains=[...])`、`Browser(prohibited_domains=[...])` 和 `Browser(block_ip_addresses=True)` 在所有模式下都可用，写法沿用 0.x。0.x 的 `BROWSER_USE_ALLOWED_DOMAINS` 环境变量不再读取：只要它被设置，`Browser()` 就会抛错。

| 写法 | 匹配范围 |
|---|---|
| `'example.com'` | example.com 和 www.example.com（www 仅限单点域名），http 和 https，任意端口。在 `prohibited_domains` 里还包括所有子域名（新增：0.x 会放过 `en.example.com`） |
| `'mail.example.com'` | 仅该主机 |
| `'*.example.com'` | example.com 和所有子域名，http 和 https |
| `'https://example.com'` | 默认端口上的该协议和主机（在 `prohibited_domains` 里：任意端口）；写法里的路径是路径前缀 |
| `'https://*.example.com'`、`'http*://example.com/*'`、`'brave://*'` | 对协议、主机和路径做通配匹配 |
| `'localhost:8080'` | 该主机和端口（新增：0.x 从不匹配端口） |

与 0.x 相同：`about:blank`、新标签页、`data:` 和 `blob:` URL 始终允许；没有主机的 URL（`file:`、`javascript:`）被拦截；主机名比较不区分大小写，`user@host` 形式的 URL 按真实主机处理；两个列表同时设置时 `prohibited_domains` 被忽略（会有警告说明）；`block_ip_addresses` 会拦截 IP 字面量形式的主机（包括 `http://0x7f.1/` 这类写法），即使它在允许列表里；`[]` 表示不做限制。1.0 中修正的问题：带协议的写法会比较解析后的主机和端口，所以 `'https://example.com'` 不再放行 `https://example.com.evil.com` 或 `https://example.com@evil.com`；国际化域名两种写法都能匹配，按 Chrome 的方式转换（`münchen.de` = `xn--mnchen-3ya.de`，`faß.de` = `xn--fa-hia.de`，全角句点视同句点）；0.x 针对 100 项以上列表（仅精确主机名）的快速通道取消了：任意长度的列表都按写法规则匹配。

执行方式如下：

1. REPL 辅助函数在任何导航发生之前拒绝不允许的 URL：`goto_url`、`new_tab`、`http_get`（以及它跟随的每一次重定向），以及 Agent 直接调用的 `cdp('Page.navigate')` / `cdp('Target.createTarget')`。模型会看到 `PermissionError: blocked: evil.com is not in allowed_domains (example.com)`。
2. 浏览器拦截每一个发往不允许主机的主体框架导航，不论由谁发起：点击链接、重定向、`target=_blank`、`window.open`、meta refresh、JavaScript 修改 `location`、`Target.createTarget(url=...)`。browser-use 持有自己的一条 CDP 连接，对文档请求开启浏览器级的 `Fetch.enable` 并让这些请求失败（`net::ERR_BLOCKED_BY_CLIENT`）；请求根本不会离开浏览器，它留下的错误页面被替换成 `about:blank`。有些页面不经请求就提交，Chrome 不让拦截这类请求（speculation-rules 预取或预渲染，Chrome 在单独的网络上下文里获取它们；前进/后退缓存），这种页面在标签页显示它的那一刻被兜住：同一条连接把该标签页导航到 `about:blank`（本地 Chrome 上约 50 毫秒）。Agent 的 `cdp('Fetch.disable')` 关不掉它（那不是 Agent 的连接）。下一个单元格的输出以被拦截的内容开头。
3. 每个单元格结束后，browser-use 检查所有标签页（在 `Browser('chrome')` 里：只检查 Agent 创建的、切换到的或从它弹出过窗口的标签页；绝不检查你自己打开的标签页）：仍显示不允许页面的标签页会被导航到 `about:blank`，单元格输出里会说明。`Browser` 首次启动时就已经停在不允许页面上的标签页，只要它还显示那个页面就不动它（在 `Browser('chrome')` 里指你的标签页）；一旦它发生导航，就和其他标签页一样被重置。
4. 系统提示词里加一行列出这些域名（仅在设置了的情况下）。

| 模式 | 辅助函数拒绝（1） | 浏览器拦截（2） | 每个单元格后重置标签页（3） |
|---|---|---|---|
| `Browser()`（云浏览器） | 是 | 是 | 是 |
| `Browser('chromium')`、`Browser('chrome', profile=...)` | 是 | 是 | 是 |
| `Browser(cdp_url=...)` | 是 | 是（另开一条到该端点的 CDP 连接；这些规则作用于该浏览器里的所有标签页） | 是（所有标签页） |
| `Browser('chrome')`（你打开的 Chrome） | 是 | 否：再开一条连接会再次弹出 Chrome 的 "Allow remote debugging?" 提示 | 是（仅 Agent 的标签页） |

以下情况不拦截（这是给行为端正的模型设的护栏，不是沙箱）：

- 子资源：允许的页面从其他主机加载的 `fetch()`/XHR、图片、脚本、iframe 和 websocket。页面需要它们的 CDN；允许域名上的页面仍然可以把数据发往任何地方。
- REPL 自己的 Python 网络访问（`requests`、socket、`subprocess curl`）：只有 `http_get` 会被检查（它的 URL 和每一次重定向）；直接使用 `urllib.request.urlopen` 时只检查重定向，不检查第一个 URL。
- 预测性请求：页面对不允许 URL 的 speculation-rules 预取/预渲染（以及 `<link rel=prefetch>`）会照常发出；如果 Agent 随后打开它，第 2 层会在它提交后立即重置该标签页。
- 允许页面里嵌着的不允许站点的 iframe，包括 Agent 自己的代码注入的：它会加载，并且可以被读取。
- Agent 的 Python 代码绕过辅助函数发起的导航（用 `Runtime.evaluate` 设置 `location`、一次点击）由第 2 层兜住，`Browser('chrome')` 除外：那里只有单元格结束后的重置（3）能兜住，而且发生在页面已加载、可在该单元格内被读取之后。这种情况下系统提示词会如实说明，而不是声称浏览器会拦截。
- 模型代码故意绕开 browser-use：关闭或弄崩浏览器、自己另开一条 CDP 连接。不受信任的任务请在容器或虚拟机里运行。
- 第 2 层让每个文档请求多一次到 browser-use 的往返（云浏览器上，取决于你的网络到它的延迟）。它的连接断开会重连；期间只有第 1 层和第 3 层生效。如果它启动不了，`Browser.start()` 会抛错，而不是在无防护的状态下运行。

限定域名的 `sensitive_data` 仍然限制每个机密能在哪里输入，与这些列表无关。

## 其他已移除的模块

1.0 里不存在的每一个 0.x 模块路径（0.1 到 0.13），以及 1.0 保留的模块中属于 0.x 的每一个公开名称，都会抛出“已移除”的错误并给出替代做法（模块抛 `ModuleNotFoundError`，名称抛 `ImportError`；两者都是 `ImportError`，所以 `except ImportError` 的回退代码仍然有效）。以属性形式读取（`browser_use.BrowserSession`）时，同样的文字以 `AttributeError` 抛出，所以 `hasattr()` 和 `getattr(module, name, default)` 这类特性检测会走回退分支。请从顶层导入：`from browser_use import Agent, Browser, Tools, ActionResult, ChatBrowserUse, ChatOpenAI, ChatAnthropic, ChatGoogle`。

| 0.x | 1.0 |
|---|---|
| `browser_use.llm.openai`、`.anthropic`、`.google`、`.browser_use`（`.chat`） | `from browser_use import ChatOpenAI, ChatAnthropic, ChatGoogle, ChatBrowserUse` |
| `browser_use.llm.aws`（`ChatAWSBedrock`、`ChatAnthropicBedrock`）、`.azure`、`.deepseek`、`.groq`、`.mistral`、`.openrouter`、`.cerebras`、`.vercel`、`.ollama`、`.litellm`、`.oci_raw`、`.orcarouter` | 每个错误都会给出对应的模型字符串，见[模型](#模型)：例如 `llm='bedrock:<model id>'`、`llm='azure:<deployment>'` |
| `browser_use.llm.messages`（`UserMessage`、`SystemMessage` 等）、`.base`（`BaseChatModel`）、`.views`、`.schema`、`.exceptions`、`llm.ainvoke(...)`、`llm.get_client()` | 由 Agent 自己调用模型。要直接调用：`await pydantic_ai.Agent(llm.pydantic_model()).run(prompt)`（结构化输出用 `output_type=YourModel`）。`llm.model_name` / `llm.name`：`llm.model` |
| `browser_use.llm.models`、0.x 的模型实例 `browser_use.llm.openai_gpt_4o`、`.google_gemini_2_5_flash`、`.anthropic_claude_sonnet_4_0`、`.azure_*`、`.mistral_*`、`.cerebras_*`、`.bu_*`、`get_llm_by_name()` | Pydantic AI 的模型字符串，如 `llm='openai:gpt-6-luna'`，或者对应的 Chat 类：每个错误都会给出它（`openai_gpt_4o` 对应 `ChatOpenAI('gpt-4o')`） |
| `browser_use.browser.session`、`.profile`、`.views`、`.watchdogs`、`.session_manager`、`.context`（`BrowserContext`、`BrowserContextConfig`）、`ProxySettings` | `from browser_use import Browser`，选项传给 `Browser(...)`；代理在云浏览器上是 `cloud_proxy_country_code`（`Browser('chromium')` 暂不支持代理） |
| `Browser.list_chrome_profiles()` | `Browser('chrome', profile='Work')` 接受配置文件的显示名或目录名；没有任何匹配的名称会抛错并列出你的配置文件 |
| `browser_use.browser.events`（`ScreenshotEvent` 等）、`agent.service.AgentHookFunc` | 每一步向 `logging.getLogger('browser_use')` 记录一行 INFO；加一个 `logging.Handler` 来推送进度，运行结束后读取 `result.messages` |
| `browser_use.browser.cloud` | `Browser()` 就是云浏览器（`cloud_profile_id=`、`cloud_proxy_country_code=`、`cloud_timeout=`） |
| `browser_use.controller`、`browser_use.tools.service`、`.registry`、`.views` | `from browser_use import Tools, ActionResult`（`Controller` 是同一个类） |
| `browser_use.agent.views`：`AgentOutput`、`AgentBrain`、`AgentState`、`AgentHistory`、`AgentStepInfo`、`StepMetadata`、`AgentError`、`AgentStructuredOutput` | `AgentHistoryList` 和 `ActionResult` 保留。其余的：`run()` 返回的结果（`status`、`text`、`output`、`error`、`usage`、`number_of_steps()`、`messages`）；结构化输出用 `Agent(output_model_schema=...)` |
| `CodeAgent`、`browser_use.code_use` | `Agent(...)`：1.0 的 Agent 自己写 Python |
| 顶层的 `ActionModel`、`DomService`、`SystemPrompt` | 在普通函数上用 `@tools.action(...)`；Agent 用 Python 读取页面；`Agent(extend_system_message=...)` |
| `browser_use.skill_cli` | `browser-use` CLI（把 Python 管道给 browser-harness）和 `browser-use --cli-mcp` |
| `browser_use.agent.prompts`、`.message_manager`、`.memory`、`.gif`、`.variable_detector` | 已移除：0.x 循环的内部模块。`Agent(extend_system_message=...)` 在固定的提示词之后追加内容；`result.success` 是 Agent 的判定 |
| `browser_use.agent.judge`：`JudgementResult`、`SimpleJudgeResult` | `result.judgement`，类型是 `browser_use.agent.judge.Judgement` |
| `browser_use.observability`（`observe`、`observe_debug`、Laminar） | 见[可观测性](#可观测性) |
| `browser_use.mcp.client`（`MCPClient`）、`browser_use.mcp.controller` | 在一个普通的 `@tools.action` 函数里调用 MCP 服务器 |
| `browser_use.mcp.server`（`BrowserUseServer`） | `browser-use --cli-mcp`（见 [CLI 与 MCP](#cli-与-mcp)） |
| `browser_use.dom`、`browser_use.actor`（`Page`、`Element`、`Mouse`） | Agent 在它的 REPL 里用 Python 和原生 CDP 操作页面 |
| `browser_use.filesystem` | `Agent(workspace=...)`，一个普通目录 |
| `browser_use.tokens` | `result.usage` 和 `result.cost_usd` |
| `browser_use.exceptions.LLMException` | `result.error`：提供商出故障时 `run()` 返回 `status='error'`，不再抛出异常 |
| `browser_use.config`（`load_browser_use_config` 等）、`browser_use.utils`（`time_execution_async` 等）、`browser_use.logging_config`（`addLoggingLevel` 等） | 0.x 的内部模块：改用 `Agent(...)` / `Browser(...)` 的参数和 `BROWSER_USE_LOGGING_LEVEL`；需要的辅助函数请自己复制一份 |
| `browser_use.beta`、`browser_use.sandbox`、`browser_use.sync`、`browser_use.screenshots`、`browser_use.skills.service`、`browser_use.init_cmd` | 已移除（Agent REPL 里的 `screenshot()` 取代 `screenshots`） |
| `browser_use.integrations`（Anthropic / OpenAI 的托管浏览器工具、Gmail） | 暂无：后续版本会在新的 `Browser` 上把它们加回来 |

### 可观测性

0.x 用 Laminar 追踪自己的函数（`browser_use.observability.observe`）。1.0 运行在 Pydantic AI 上，开启埋点后，它会为每次模型请求和工具调用（`invoke_agent`、`chat <model>`、`execute_tool python`）产生 OpenTelemetry span：`pydantic_ai.Agent.instrument_all()` 把它们发给全局的 OpenTelemetry tracer provider（Laminar、Langfuse、Datadog 等都接受 OTLP），`logfire.instrument_pydantic_ai()` 把它们发给 Logfire。span 里带有提示词和单元格输出；传入 `InstrumentationSettings(include_content=False)` 可以不带这些内容。

## CLI 与 MCP

`browser-use` CLI（把 Python 管道给 browser-harness）、`browser-use skill install` 和 `browser-use --cli-mcp` 的用法不变。新增：`browser-use login` / `logout`（等同于 `browser-use auth login` / `logout`），以及一个 `browser_login` MCP 工具，它会打开浏览器完成授权并保存同一个 Key。通过 SSH 或在没有显示器的 Linux 上，`browser-use login` 用设备码登录（负责授权的浏览器访问不到这台机器的回环回调）；此时带 `--json` 的输出包含 `verification_uri` 和 `user_code`，而不是 `auth_url` 和 `callback`（传 `--device-code` 始终得到这种形式，传 `--no-open` 保留链接形式）。旧的 `browser-use --mcp` 服务器（`browser_navigate`、`browser_click` 等工具）运行的是已被移除的引擎：`--mcp` 现在打印一条弃用提示，并提供 `--cli-mcp` 的工具（`browser_exec`、`browser_screenshot`）。调用旧工具名会返回“已移除”的错误并给出 `browser_exec` 这个替代；请把这些客户端切换到 `--cli-mcp`。在本地，`--mcp` 仍然像 0.x 那样用临时配置文件运行它自己的 Chromium，而 `--cli-mcp` 操作的是你自己的 Chrome（或 Brave、Arc、Edge），带着你的登录状态。在后一种方式行不通的地方（没有显示器的 Linux，或者没有安装 Chromium 系浏览器），`--cli-mcp` 自 1.0.1 起在该服务器进程的剩余生命周期里也会运行它自己的 Chromium。两者都会在第一次 `browser_exec` 调用时、机器没有显示器且没有安装 Chromium 的情况下安装 Playwright 的 Chromium（在 Linux 上以 root 运行时还包括它的系统库，用 `apt-get install libatomic1`）。第一个接入了本地浏览器的 `browser_exec` 结果会在第二个文本块里报出这个浏览器，排在代码输出之后（云浏览器的 `start_remote_daemon()` 结果自己会报出它）。CLI 和 `--cli-mcp` 里的 `http_get()` 是从本机发出的普通 HTTP，和 Agent 里一样：设置了 `BROWSER_USE_API_KEY` 时它不再经过 fetch-use 代理（URL 和请求头留在本地；localhost 和内网 URL 可用）。`--mcp`（以及 `python -m browser_use.mcp`）保留了 0.x `config.json` 里默认 `browser_profile` 的 `allowed_domains` / `prohibited_domains` 以及 `BROWSER_USE_ALLOWED_DOMAINS`（设置了其中任何一个时，`start_remote_daemon()` 被关闭：否则云浏览器可以打开任何网站）；配置了代理（`proxy`、`BROWSER_USE_PROXY_*`）时以退出码 2 结束，而不是悄悄丢弃。`browser-use init` 的模板已移除。

`bu` 和 `browser` 这两个命令别名已移除（`uv tool install` 在别的工具已占用某个名称时会中止）：请运行 `browser-use` 或 `browseruse`。Extras：`browser-use[cli]`、`[mcp]`、`[anthropic]`、`[google]` 和 `[all]` 仍然可以解析（它们以前额外装的东西现在都是核心依赖）。`[core]`、`[aws]`、`[oci]`、`[cli-oci]`、`[video]`、`[examples]`、`[eval]` 和 `[openai-tools]` 已移除：pip 和 uv 会警告该 extra 不存在，然后不带它安装 browser-use。Bedrock 请安装 `pydantic-ai-slim[bedrock]`（见[模型](#模型)）。

CLI 和 MCP 服务器里的云浏览器：调用 `start_remote_daemon(name)` 之后（代码里任何位置），该次调用的剩余部分以及之后的每次 MCP 调用，操作的都是那个云浏览器。运行过云浏览器的守护进程名称，在云浏览器结束后绝不会回退到你本地的 Chrome：调用会失败，并提示启动一个新的（`BU_NAME=<name> browser-use --reload` 可以让这个名称重新操作本地 Chrome）。MCP 服务器退出时（被杀掉时也一样）会停止它启动的云浏览器，并且除非传了 `timeout=`，启动它们时使用 30 分钟超时。除非设置 `BH_OPEN_LIVE_URL=1`，实时视图链接和 CDP URL（每一个都相当于交出浏览器的控制权）既不会被打开也不会被返回，云浏览器的标签页也没有标题标记。在云浏览器上，`upload_file` 通过页面发送文件的字节。即使守护进程已被杀掉，`stop_remote_daemon(name)` 也能停止云浏览器（对已停止的再调用一次：无操作）；新的 `start_remote_daemon(name)` 会先停掉记录里仍然存在的那个。

## 机密信息的信任模型

REPL worker 以你的用户身份运行模型写的 Python。1.0 对它默认能看到的东西做了限制：

- 它的环境变量是一份白名单（`PATH`、`HOME`、区域设置、临时目录、`BU_*` / `BH_*` 的 harness 设置，以及 `http_get()` 需要的代理和 CA 设置 `HTTP_PROXY`、`HTTPS_PROXY`、`ALL_PROXY`、`SSL_CERT_FILE` 等，包括代理 URL 里带的任何密码）。名称里含有 `KEY`、`TOKEN`、`SECRET`、`PASSW`、`CREDENTIAL` 或 `AUTH` 的变量不在它的环境里。白名单能做的只有这些：worker 仍然能怎样拿到你的 Key，见下面最后几条。
- 它有自己的 browser-harness agent 工作区（`workspace/.browser-use/agent-workspace`）：全局的 `agent_helpers.py` 和领域技能（`~/.config/browser-harness/agent-workspace`，或者设置了 `BH_AGENT_WORKSPACE` 时用它）不会被加载进来，包括之前某次运行的单元格写在那里的一份。CLI 和 `--cli-mcp` 仍然会加载它们。
- `search()`（`web_search`）和 `downloads()` 通过控制通道询问父进程；请求由父进程发出，所以 Browser Use 的 Key 永远不会进入 worker。
- `sensitive_data` 的值通过控制通道发给 worker。模型只知道它们的名字，并用 `type_secret(name)` 输入某个值。
- 限定域名的机密（`{'https://site.com': {...}}`）只在接收这段文字的框架（获得焦点的框架，会一路跟进 iframe 和 shadow root）的 URL 匹配时才输入，这个 URL 以浏览器的报告为准（而不是页面 JavaScript）；无法确定那个框架时不输入。被提示注入的页面无法让它在别的网站上输入，也无法在正确的页面里输入到别的网站的 iframe 中。页面仍然可以在这次检查和按键事件之间移动焦点。

脱敏会把机密的值，以及它的 JSON 转义形式、`repr()` 形式、HTML 转义形式、小写和大写形式、反转形式、base64 形式（也包括它在更长的 base64 字符串内部的情况，例如 Basic 认证头）、十六进制形式和 URL 编码形式，替换成 `<secret:name>`，并且恰好只发生在下面这些地方（不足 4 个字符的值只在它单独出现时替换，不在更长的单词或数字内部替换；`Agent` 会对这样的值给出警告）：

- 单元格返回给模型的内容：它的 stdout/stderr（包括子进程的）、它的错误、`finish_from_repl` 的值，以及这个单元格在 `workspace/.browser-use/cells/` 里的输出文件
- `checkpoint()` 写入的文件（以及部分结果）
- 你自己的 `Tools` 动作的结果和重试消息
- 任务、后续任务（`add_new_task`）和 `extend_system_message`，在模型看到之前
- `result.final_result()`、`result.output` / `result.structured_output`（逐字段）、`result.partial`、`result.error`，以及 `Agent.run` 记录到日志的错误
- 匿名化的使用遥测：模型、步数、费用、耗时、辅助函数名称、Agent 自己的标签页访问过的 URL（不含端口、查询字符串，也不含重置链接或邀请链接的路径令牌之类）、错误信息（模型自己的代码抛出的错误只记录其类名：它的消息会引用页面内容）和最终结果，其中电子邮件、API Key、bearer 令牌、`password=...` 的值以及连续 6 位以上的数字（电话、银行卡、账号、一次性验证码）也都会被替换。绝不发送任务文本、输入的文字、代码或机密。提供商打码后露出的 Key 片段（`sk-...***...eeb`、`Incorrect API key provided: ...`）也会被替换。`ANONYMIZED_TELEMETRY=false` 关闭它
- `result.messages`：模型的文本、思考内容和工具调用参数，以及引用了它们的重试消息（后续任务续接的是未脱敏的对话记录，因为提供商会拒绝被改动过的带签名思考内容；其中的截图不脱敏）

除此之外都不脱敏。这不是沙箱：

- 这些值就在 worker 进程里，所以模型写的 Python 可以读到它们。脱敏不认识的变换方式（rot13、把值拆开）能通过上面所有通道，而且代码自己写的文件（`open()`、pandas 等）从不脱敏。
- 截图是图片，不脱敏：可见输入框里输入的值（电子邮件、令牌、勾选了“显示密码”的输入框）会随截图到达模型。模型写的 `js()` 可以把输入框的值读回来。
- 云浏览器的实时视图（`live_view=True`，或者任何拿到那个链接的人）以及会话的任何录制都能看到输入过的内容，任何浏览器都是如此。
- worker 可以读取你的用户能读的文件（例如 `~/.config/browser-harness/auth.json`，以及父进程从它的工作目录加载的 `.env`）。
- worker 可以读取你的用户运行的其他进程的环境变量，包括运行 Agent 的 Python 进程和 browser-harness 守护进程（macOS 上用 `ps -E -p <pid>`，Linux 上读 `/proc/<pid>/environ`）。设置在那里的每一个提供商 Key 和 Browser Use Key（`OPENAI_API_KEY`、`BROWSER_USE_API_KEY` 等）都能这样读到。

不受信任的任务请在容器或虚拟机里运行。

`Browser('chrome')` 和 `Browser('chrome', profile=...)` 操作的是你真实的登录状态：模型写的 CDP 可以读取它们的 Cookie，（接入后）也可以读取你打开的标签页。`Browser('chromium')` 和云浏览器启动时没有任何 Cookie。模型代码仍然以你的用户身份运行，可以接入本机上任何开着调试端口的浏览器：接入其他运行的 `Browser('chromium')` 不需要批准，接入你的 Chrome 时会弹出 "Allow remote debugging?" 询问。浏览器一旦消失且无法重新接入，Agent 不再运行单元格，并把已有的结果交付出来。

同一台机器上的其他用户也能接入：`Browser('chromium')` 和 `Browser('chrome', profile=...)` 监听的 127.0.0.1 调试端口没有身份验证，所以任何本地账号都能接入那个浏览器，读取它的 Cookie 并在它运行期间操作它（`keep_alive=True` 时，运行结束后也是）。在共享机器上，请使用容器、虚拟机或 Browser Use Cloud。
