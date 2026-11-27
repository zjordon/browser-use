# 方案：本地构建 browser-use 1.0.9，用智谱 GLM-5.4（纯文本模式）+ 本地 Chrome 跑“抖音存草稿”示例

## Context

你希望在本仓库（browser-use 1.0.9）里做到四件事：① 用 uv 在本地把项目构建起来；② 模型走智谱 Coding Plan 的 Anthropic 兼容端点（`https://open.bigmodel.cn/api/anthropic`，`glm-5.4`）；③ 浏览器复用你手动启动的、开着 9222 调试端口的 Chrome，保留登录态；④ 用给定的提示词写一个示例。

已和你确认的五个决定：
- **先用 Coding Plan Key**：被拒绝就停下报告，不做任何请求头伪装。
- **验证通过后由我实际跑一次抖音任务**。
- **示例默认走纯文本模式**：截图不发给模型，不依赖图片输入。
- **不修改 browser-use 的代码**：遇到只能改库源码才能解决的问题，先停下来问你。
- **Key 用你已配置的环境变量 `ZHIPU_API_KEY`**，不建 `.env` 文件。

## 改动范围

| 项目 | 性质 |
|---|---|
| `examples/douyin_draft.py` | 新增，唯一的仓库文件改动 |
| `.venv/` | `uv sync --all-extras` 创建，已被 gitignore |
| `.env` | 不需要（你已配置环境变量） |
| 临时验证脚本 | 系统临时目录，不进仓库，用完删除 |
| `browser_use/` 源码、`pyproject.toml`、`uv.lock`、README、MIGRATING.md | 不动 |

模型参数的兼容问题用模型实例上的 `settings=` 解决，写在示例里，不动库代码。lint 和格式检查只对新文件执行（仓库的 ruff 配置了 `fix = true`，全仓库执行会自动改写别的文件）。

## 已核实的关键事实

**构建**
- 仓库没有 `.venv`，`.python-version` 是 3.12。AGENTS.md 规定 `uv sync --all-extras`。所有 extra 都是空列表（`pyproject.toml:38-43`），装的是核心依赖（browser-harness 0.1.13、pydantic-ai-slim 2.66.0、anthropic 2.6.0）加 dev 组。

**模型接入**
- `Agent(llm=...)` 对 pydantic-ai 的 `Model` 实例原样放行（`browser_use/llm/__init__.py:588-589`）。自带的 `ChatAnthropic` 没有 `base_url` 参数（`:361`），字符串 `'glm-5.4'` 会报 Unknown model。所以用 `AnthropicModel(MODEL, provider=AnthropicProvider(api_key=..., base_url=...))`，与 `:367-371` 和 `MIGRATING.md:123` 的写法一致。
- browser-use 默认会发送 `thinking: medium`（请求里是 `{"type":"enabled","budget_tokens":10000}`）和 `cache: True`（`cache_control`），`max_tokens` 16384，非流式（`browser_use/agent/loop.py:1189-1207`）。端点若拒绝其中某个，模型实例上有现成开关。
- 官方模型页写明 glm-5.4 “模型 API 将在完成安全评估后开放”：它目前只能通过 Coding Plan 使用，没有可替换的标准 API Key。

**Key 的读取**
- 示例直接读 `os.environ['ZHIPU_API_KEY']`。`.env` 只是 browser-use 的备用方式：导入时把工作目录的 `.env` 读进环境变量，已有的环境变量优先（`browser_use/config.py:9-14`）。

**纯文本模式**
- `use_vision=False` 被明确保留并有回归测试（`MIGRATING.md:28`、`service.py:269-270`、`loop.py:207-210`、`tests/ci/test_loop.py:131`）。关掉后截图不进请求，模型得到提示 "screenshot not shown: use_vision=False; read the page as text"。
- `mode='ultrafast'` 给模型 `bu` 系列辅助函数：`bu.state()` 输出 `[id] role "name" = value` 形式的页面文本，操作后自动打印；`bu.click(id)`、`bu.type(id, text)` 按编号操作（`browser_use/ax.py:93-103`）。对非官方网关模型默认不开，需显式指定（`service.py:313-315`）。
- judge 在纯文本模式下照常运行，只读文字（`service.py:572` 只管最终截图，`:637` 的评判条件不含视觉）。

**浏览器接入**
- `Browser(cdp_url='http://127.0.0.1:9222')` 可直接传 http 地址（`browser_use/browser/browser.py:348-355` 自己取 `/json/version`）；Chrome 没开时报错明确（`:358-366`）。
- 运行结束只停 browser-use 自己的守护进程、关掉它自己建的空白工作标签页，**不关闭你的 Chrome 和你自己的标签页**（`browser.py:1093-1142`）。Chrome 里只开着一个页面时，它直接在该页面工作（`browser.py:852-870`）；Agent 工作的标签页会被切到前台。`Browser('chrome')` 不适用：它只认默认配置目录的 Chrome。
- 上传文件可用 `cdp('DOM.setFileInputFiles', backendNodeId=id, files=[...])` 或 `upload_file(selector, path)`。

**其他**
- `examples/` 已存在（只有 `simple.py`），受 ruff 和 pyright 检查（`pyproject.toml:94`）；风格是 Tab 缩进、单引号、LF。
- 素材（视频 3.4 MB、横封面、竖封面）、Chrome 可执行文件、`C:\tmp\chrome-debug` 目录都存在。

## 实施步骤

### 0. 前置检查
- 确认 `ZHIPU_API_KEY` 在运行示例的 shell 里可见（只判断是否存在，不打印值）。如果不可见（例如变量是在 ZCode 启动之后才添加的），我会停下来说明，等重启 ZCode 或你另行提供。
- 请求 `http://127.0.0.1:9222/json/version`，确认你的 Chrome 已启动。

### 1. 构建
```
uv sync --all-extras
uv run python -c "import browser_use, browser_harness, pydantic_ai; print(browser_use.__version__)"
uv run browser-use --version
```
之后检查 `git status`，确认 `uv.lock` 和 `pyproject.toml` 没被改动。若 uv 提示锁文件需要更新，我会停下报告，不擅自重新锁定。

### 2. 模型连通性冒烟
用系统临时目录里的一次性脚本（用完删除），按 browser-use 实际的请求形态发两个极小的请求：纯文本应答，以及一次函数工具调用。验证鉴权、模型名、额度。
- 出现 401 / 403 / 额度类错误：停下报告（按你的决定，不绕过）。
- `thinking` 或 `cache_control` 被端点拒绝：定位后在模型实例上关掉它，写进示例：`settings={'thinking': False}` 或 `settings={'cache': False}`。

### 3. 写示例：`examples/douyin_draft.py`（唯一新增的仓库文件）

```python
"""
Setup:
1. uv sync --all-extras
2. export ZHIPU_API_KEY=<your Coding Plan key>   (or put it in a .env at the repo root; it is read when browser_use is imported)
3. Start Chrome with remote debugging, and log in to https://creator.douyin.com/ in it (PowerShell):
   & "C:\Program Files\Google\Chrome\Application\chrome.exe" --remote-debugging-port=9222 --remote-allow-origins=* --no-first-run --user-data-dir="C:\tmp\chrome-debug" --disable-background-timer-throttling --disable-backgrounding-occluded-windows --disable-renderer-backgrounding
4. uv run python examples/douyin_draft.py   (from the repo root)

GLM-5.4 on Zhipu's Anthropic-compatible endpoint. browser-use attaches to that Chrome (Browser(cdp_url=...)): it uses your
logins and never closes your Chrome or your own tabs. The video is saved as a draft, never published.
"""

from __future__ import annotations

import os
import sys

from browser_use import Agent, Browser
from pydantic_ai.models.anthropic import AnthropicModel
from pydantic_ai.providers.anthropic import AnthropicProvider

MODEL = 'glm-5.4'
BASE_URL = 'https://open.bigmodel.cn/api/anthropic'
CDP_URL = 'http://127.0.0.1:9222'
# False: a text-only model. No screenshot reaches it; it reads the page as text. True: it also sees screenshots
USE_VISION = False

# A raw string: in a normal one \test, \final and \browser-use would turn \t, \f and \b into control characters
TASK = r"""帮我到抖音创作者中心发一个视频，信息如下，先暂存为草稿不要直接发布，发布完后回到发布视频界面就算完成了不要再点继续编辑进去重复编辑
```
抖音创作者中心网址:https://creator.douyin.com/
我要发的视频在'D:\Videos\test\final\2026-04-29-20-41-59.mp4'
作品描述中的主标题为：ai浏览器第五期-browse-use,副标题为:'browse-use体验及技术原理'
添加合集到'AI浏览器合集'
自主声明选择'无需添加自主声明'
横封面图片在'D:\dev\git\claude\skills-deom\ppt\browser-use\heng.png'
竖封面图片在'D:\Videos\browser-harness\png\browser-harness-shu.png'
```"""


def main() -> None:
	if not (api_key := os.environ.get('ZHIPU_API_KEY')):
		sys.exit('ZHIPU_API_KEY is not set: export it, or put it in .env at the repo root.')
	agent = Agent(
		TASK,
		llm=AnthropicModel(MODEL, provider=AnthropicProvider(api_key=api_key, base_url=BASE_URL)),
		browser=Browser(cdp_url=CDP_URL),
		mode='ultrafast',  # bu.state() prints the page as text; bu.click(id), bu.type(id, text) act on it
		use_vision=USE_VISION,
	)
	result = agent.run_sync(timeout=3600)  # the default 1700 s is tight with thinking and file uploads
	print(f'status={result.status} steps={result.steps} duration={result.duration_s:.0f}s cost_usd={result.cost_usd}')
	print('usage:', dict(result.usage))
	print('final:', result.final_result())
	if result.error:
		print('error:', result.error)
	if result.judgement:
		print('judgement:', result.judgement)


if __name__ == '__main__':
	main()
```

说明：
- **提示词逐字保留**：我理解为“首行的任务要求 + 一个信息代码块”，上面 `TASK` 里就是原文。如果你的原意不同，告诉我改。
- **`TASK` 用原始字符串**：否则路径里的 `\t`、`\f`、`\b` 会被转义。
- **`timeout=3600`**：默认 1700 秒。GLM 每步最多 1 万 token 思考，上传和封面设置也耗时，所以给一小时上限；`max_steps` 保持默认 100。想省额度可以加 `reasoning='low'`。
- 写完后只对新文件运行 `uv run ruff check examples/douyin_draft.py`、`uv run ruff format --check examples/douyin_draft.py`、`uv run pyright examples/douyin_draft.py`。
- 不改任何现有文件。

### 4. 无副作用端到端验证
用一次性脚本（不进仓库），模型和浏览器配置与示例完全相同，只把任务换成：“打开 https://creator.douyin.com/ ，用 bu.state() 读取页面标题和主要可见文字，判断是否已登录，然后 finish；不要点击任何按钮、不要填写或提交任何内容。” 这一步验证 REPL worker、守护进程、CDP 接入、`bu` 辅助函数、思考参数的全链路，也能看出纯文本方式在抖音页面上读到了多少内容。验证时设置 `ANONYMIZED_TELEMETRY=false`，避免替你发送使用统计。

### 5. 真实运行（你已确认由我执行）
`uv run python examples/douyin_draft.py`，后台运行并记录日志，最长 3600 秒。结束后向你报告：`status`、步数、耗时、token 用量、费用、`error`、模型的最终回复和 judge 的判定。你的 Chrome 保持打开。

如果中途失败且可能已经存了草稿，我不会自动重跑（避免重复草稿），先向你报告。

## 需要你做的事（最晚在第 4 步之前）

用你给的命令启动 Chrome，并在这个 Chrome 里登录抖音创作者中心。验证和真实运行都用它。

## 风险与应对

| 风险 | 应对 |
|---|---|
| Coding Plan 额度政策：官方写明“在除规定工具外调用 API 不可享有 Coding 套餐的额度” | 第 2 步最先验证；被拒即停并报告 |
| glm-5.4 的标准 API 尚未开放，Key 被拒时没有可替换的 Key 类型 | 停下报告，由你决定换模型（需要别的 Key）或等待 |
| 环境变量对当前 ZCode 会话的 shell 不可见（启动后才添加的变量） | 第 0 步检查；不可见就停下说明 |
| 端点不接受 `thinking` 的预算形态或 `cache_control` | 用 `settings={'thinking': False}` / `{'cache': False}` 关掉 |
| 纯文本模式没有评测数据；抖音的封面裁剪、预览偏视觉 | 第 4 步先看能读到多少；真实运行后报告 judge 判定，请你在“作品管理 → 草稿”里核对 |
| 系统代理没有绕过 `127.0.0.1`，连不上 9222 | 报错会指向 `could not connect to a browser`；届时检查 `NO_PROXY` |
| 模型可能失败、打转或误点“发布” | 你已知悉并确认；我不自动重跑 |
| 一次运行消耗较多套餐额度（每步带页面文本和思考） | 结束后报告 `usage`，供你决定是否改用 `reasoning='low'` |
| 出现只能改库源码才能解决的问题 | 停下来先问你，不自行修改 |

## 不在本次范围

- 不提交 git，不改库源码，不打包 wheel（`uv build`），不运行完整测试套件，不创建 `.env`。
- 仓库规则写着 "Never create example files to show off a feature"。本示例是你的明确需求，不属于炫技示例；如果不想让它进入版本库，可以改名为 `examples/private_example.py`（这个名字已被 gitignore）。

## 参考来源

- https://docs.bigmodel.cn/cn/guide/models/glm-5.4
- https://docs.bigmodel.cn/cn/coding-plan/overview
- https://docs.bigmodel.cn/cn/coding-plan/tool/claude
- https://docs.bigmodel.cn/cn/guide/develop/claude/introduction
