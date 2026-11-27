r"""
Setup:
1. uv sync --all-extras
2. export ZHIPU_API_KEY=<your Coding Plan key>   (or put it in a .env at the repo root; it is read when browser_use is imported)
3. Start Chrome with remote debugging, and log in to https://creator.douyin.com/ in it (PowerShell):
   & "C:\Program Files\Google\Chrome\Application\chrome.exe" --remote-debugging-port=9222 --remote-allow-origins=* --no-first-run --user-data-dir="C:\tmp\chrome-debug" --disable-background-timer-throttling --disable-backgrounding-occluded-windows --disable-renderer-backgrounding
4. uv run python examples/douyin_draft.py   (from the repo root)

GLM-5.4 on Zhipu's Anthropic-compatible endpoint. browser-use 1.0 defaults: the agent writes Python, reads the page
through the accessibility tree and js(), and sees the screenshots it takes. browser-use attaches to that Chrome
(Browser(cdp_url=...)): it uses your logins and never closes your Chrome or your own tabs. The video is saved as a draft,
never published.
"""

from __future__ import annotations

import io
import os
import sys

from pydantic_ai.models.anthropic import AnthropicModel
from pydantic_ai.providers.anthropic import AnthropicProvider

from browser_use import Agent, Browser

MODEL = 'glm-5.4'
BASE_URL = 'https://open.bigmodel.cn/api/anthropic'
CDP_URL = 'http://127.0.0.1:9222'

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
	# A console in a legacy encoding (a Chinese Windows one is GBK): a character it cannot show, as an emoji in the
	# result, replaces with '?' instead of raising UnicodeEncodeError after a long run
	stdout = sys.stdout
	if isinstance(stdout, io.TextIOWrapper):  # a replaced stdout (a test, an IDE) may not be one
		stdout.reconfigure(errors='replace')
	if not (api_key := os.environ.get('ZHIPU_API_KEY')):
		sys.exit('ZHIPU_API_KEY is not set: export it, or put it in .env at the repo root.')
	agent = Agent(
		TASK,
		llm=AnthropicModel(MODEL, provider=AnthropicProvider(api_key=api_key, base_url=BASE_URL)),
		browser=Browser(cdp_url=CDP_URL),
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
