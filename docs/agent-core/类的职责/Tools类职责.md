# `Tools` 类职责分析

> 源码位置: `browser_use/tools.py`（类定义第 156-222 行；关联模型 `RemovedField`、`ActionResult` 与辅助函数在同一文件第 51-131 行）

---

## 📋 **类作用**

`Tools` 是 1.0 里**自定义工具的注册表**。它与 0.x 的 `Tools` / `Controller` 同名（`Controller = Tools` 是别名，第 225 行），职责却完全不同：内置的浏览器动作全部取消，模型直接在 REPL 里写 Python 驱动浏览器。`Tools` 只剩一件事：把开发者写的普通函数包装成 Pydantic AI 的 `Tool`，存进 `functions`，由 `build_agent(tools=...)` 与 `python` 工具并列提供给模型（模块 docstring 第 1-10 行的示例）。

它同时是 0.x 的门面：0.x 的构造参数、方法和装饰器参数一使用就抛出带 1.0 替代写法的错误，不会被悄悄忽略。

| 0.x 写法 | 1.0 的结果 | 源码 |
|---------|-----------|------|
| `Tools(exclude_actions=...)`、`Tools(output_model=...)` 等构造参数 | `TypeError`，带 1.0 的替代写法 | `TOOLS_REMOVED`，L134-L142 |
| `tools.act(...)`、`tools.exclude_action(...)` 等方法 | `AttributeError`，带 1.0 的替代写法 | `TOOLS_METHODS_REMOVED`，L143-L148 |
| `@tools.action(..., page_filter=...)` 等 | `TypeError`，带 1.0 的替代写法 | `ACTION_REMOVED`，L149-L153 |
| `@tools.registry.action(...)` | 可用，`registry` 返回 `self` | L165-L167 |
| `from browser_use.tools import registry` | 模块级 `__getattr__` 给出迁移错误 | L228-L231 |

---

## 🏗️ **类定义**

```mermaid
classDiagram
    class Tools {
        +List~Tool~ functions

        +__init__(kwargs) None
        +registry() Tools
        +__getattr__(name) Any
        +action(description, param_model, domains, allowed_domains) Callable
    }

    class ActionResult {
        +str extracted_content
        +str error
        -_no_removed_fields(data) Any
    }

    RemovedField --|> TypeError
    Tools ..> ActionResult : action 函数的返回类型
    Tools ..> Tool : action 创建
```

### 属性

| 属性 | 类型 | 访问 | 说明 |
|------|------|------|------|
| `functions` | `list[Tool]` | public | 已注册的工具，按注册顺序排列；`build_agent(tools=...)` 的直接来源（第 163 行） |

### 方法

| 方法 | 参数 | 返回值 | 说明 |
|------|------|--------|------|
| `__init__` | `**kwargs: Any` | `None` | 拒绝全部 0.x 构造参数，初始化 `functions = []` |
| `registry`（property） | — | `Tools` | 返回 `self`，兼容 0.x 的 `@controller.registry.action(...)` |
| `__getattr__` | `name: str` | `Any` | 仅在常规属性查找失败时触发；0.x 方法名给出迁移错误 |
| `action` | `description: str = '', param_model: type[BaseModel] \| None = None, domains: list[str] \| None = None, allowed_domains: list[str] \| None = None, **kwargs: Any` | `Callable[[Callable], Callable]` | 装饰器工厂：校验后把函数注册为 `Tool` |

---

## 🔍 **核心方法详解**

### `action`（第 174-222 行）

**作用**: 装饰器工厂。先校验装饰器参数并返回 `decorator`；`decorator` 再校验函数，把它包装成 Pydantic AI 的 `Tool` 存入 `functions`，替换同名旧工具，并把函数原样返回。

**逻辑流程：**
```
action(description='', param_model=None, domains=None, allowed_domains=None, **kwargs)
  │
  ├── description 本身是函数（裸写 @tools.action）──▶ TypeError
  ├── domains 或 allowed_domains ──▶ TypeError，指向 Browser(allowed_domains=...)
  └── 其他关键字参数 ──▶ ACTION_REMOVED 里的给迁移错误，其余报"不是 1.0 选项"
  ▼
decorator(fn)
  │
  ├── 形参名命中 INJECTED ──▶ TypeError：动作只拿模型传的参数
  ├── 函数名是 python / finish / finish_from_repl ──▶ ValueError
  ├── 函数名不匹配 TOOL_NAME ──▶ ValueError（字母、数字、_、-，最多 64 个）
  ├── _check_done_results(fn)：源码里返回 ActionResult(is_done=真值) 等 ──▶ TypeError
  ├── param_model 且函数有形参 ──▶ 第一个形参的注解设为 param_model
  └── 移除同名旧 Tool，追加 Tool(fn, takes_ctx=False, name=..., max_retries=TOOL_RETRIES)
        ▼
return fn
```

**关键代码：**
```python
		if callable(description):  # @tools.action without parentheses registered nothing
			raise TypeError("Use @tools.action('what the action does') with parentheses; @tools.action alone registers nothing")
# ……（第 184-211 行：域名参数、其他关键字参数、注入形参、保留名与工具名的检查，此处省略）……
			_check_done_results(fn)
			if param_model is not None and params:  # 0.x: def action(params, ...) with param_model=Model; it wins
				fn.__annotations__[params[0]] = param_model
			# 0.x kept actions by name: registering one again (a notebook cell run twice) replaces it
			self.functions = [t for t in self.functions if t.name != fn.__name__]
			self.functions.append(
				Tool(fn, takes_ctx=False, name=fn.__name__, description=description or None, max_retries=TOOL_RETRIES)
			)
			return fn
```

**设计要点：**
- **错误尽量提前**：能在注册时发现的 0.x 写法（注入形参、保留名、返回 `is_done=True`）都在 `@tools.action` 这一行抛出，而不是等到浏览器已启动、开始计费之后（`_check_done_results` 的 docstring，第 104-106 行）。
- **读不到源码就不拦**：`exec` 里定义的函数、编译过的代码没有 `inspect.getsource`，`_check_done_results` 直接返回（第 107-110 行）；运行时返回 `is_done=True` 仍会被 `ActionResult` 的校验器拒绝并结束运行（`tests/ci/test_compat.py` L617-L623）。
- **同名替换**：与 0.x 一致，再次注册同名动作会替换旧的（第 215-216 行注释），`build_agent` 因此不会碰到 Pydantic AI 的工具重名错误（这是 `tests/ci/test_compat.py` L534-L546 的测试 docstring 的说法，重名报错本身属于 Pydantic AI 的行为，未在本仓库确认）。
- **`Tool(...)` 的内部行为**：参数 schema 如何从函数签名生成、`max_retries` 与 `takes_ctx=False` 的确切语义、返回值如何渲染给模型，都属于 Pydantic AI，外部依赖行为，未在本仓库确认。`ActionResult` 的 docstring 称 `The model sees it as JSON`（第 72 行），这是源码的说法。

---

### `registry` 与 `__getattr__`（第 165-172 行）

**作用**: 兼容 0.x 的两种用法：`@tools.registry.action(...)` 继续可用；0.x 的 `Tools` 方法一访问就得到带 1.0 替代写法的错误。

**逻辑流程：**
```
tools.registry ──▶ 返回 self（property）
tools.<名字>
  │
  ├── 常规属性查找成功 ──▶ 正常返回，__getattr__ 不触发
  └── 查找失败 ──▶ __getattr__(name)
        ├── name 在 TOOLS_METHODS_REMOVED 里 ──▶ AttributeError(removed('Tools.name()', 替代写法))
        └── 否则 ──▶ AttributeError("'Tools' object has no attribute ...")
```

**关键代码：**
```python
	@property
	def registry(self) -> Tools:  # 0.x: @controller.registry.action(...)
		return self

	def __getattr__(self, name: str) -> Any:
		if name in TOOLS_METHODS_REMOVED:
			raise AttributeError(removed(f'Tools.{name}()', TOOLS_METHODS_REMOVED[name]))
		raise AttributeError(f'{type(self).__name__!r} object has no attribute {name!r}')
```

**设计要点：**
- `TOOLS_METHODS_REMOVED`（第 143-148 行）列出五个 0.x 方法：`act`、`exclude_action`、`get_output_model`、`use_structured_output_action`、`set_coordinate_clicking`。
- `__getattr__` 只在常规查找失败时由 Python 调用，未知的名字必须抛 `AttributeError`；这里保留了这个约定，所以 `hasattr(tools, 'act')` 仍然是 `False`。
- 构造函数同理：`__init__`（第 157-163 行）对 `TOOLS_REMOVED` 里的名字抛带替代写法的 `TypeError`，其余参数报"不是 1.0 选项"，然后 `self.functions` 置空。这符合 `AGENTS.md` 的约定：1.0 无法兑现的 0.x 选项要在任何浏览器启动之前抛 `TypeError` 并点名该选项。
- 模块级还有一层：`from browser_use.tools import registry`（0.x 的子模块写法）由模块 `__getattr__` 转给 `removed_names`（第 228-231 行），答案同样指向 `Tools`（`legacy.py` L132-L135）。

---

### 关联数据模型 `ActionResult`（第 71-92 行）

**作用**: 0.x 的动作返回类型，保留下来让已有动作能跑。只有两个正式字段，其余靠 `extra='allow'` 放行；已删除的字段由校验器 `_no_removed_fields` 拦下。

**逻辑流程：**
```
ActionResult(...)：mode='before' 校验器先于字段解析运行
  │
  ├── 输入不是 dict ──▶ 原样返回，不做检查
  ├── _without_0x_defaults(data)：is_done 为真值 ──▶ 原样保留，下一步报错
  │     否则丢掉 is_done、success，以及值为假的 REMOVED_FIELDS 键（attachments=None、images=[]）
  ├── 仍有 REMOVED_FIELDS 的键 ──▶ RemovedField(TypeError)，结束运行
  ├── IGNORED_FIELDS 的键 ──▶ 每个名字只 warning 一次，然后丢掉
  └── 返回 data，交给 BaseModel 正常校验
```

**关键代码：**
```python
	extracted_content: str | None = None
	error: str | None = None

	@model_validator(mode='before')
	@classmethod
	def _no_removed_fields(cls, data: Any) -> Any:
		if isinstance(data, dict):
			data = _without_0x_defaults(data)
		if isinstance(data, dict) and (name := next((k for k in data if k in REMOVED_FIELDS), None)):
			raise RemovedField(removed(f'ActionResult({name}=...)', REMOVED_FIELDS[name]))
# ……（第 98-100 行：_without_0x_defaults 的核心一行）……
	return {k: v for k, v in data.items() if not (k in REMOVED_FIELDS and (k in ('is_done', 'success') or not v))}
```

**设计要点：**
- **校验入口的键**：`REMOVED_FIELDS`（第 56-62 行）是 `is_done`、`images`、`success`、`attachments`；`IGNORED_FIELDS`（第 65-67 行）是 `include_in_memory`、`include_extracted_content_only_once`。
- **为什么先丢默认值**：0.x 代码常把默认值写全，如 `ActionResult(extracted_content=..., is_done=False, success=True)`，这些在 0.x 里不起作用，不该让一次已计费的运行因此结束（`_without_0x_defaults` 的 docstring，第 96-97 行）。
- **`RemovedField` 会结束运行**：`BrowserLoop.on_tool_execute_error` 对 `RemovedField` 直接重抛，不像其他自定义工具异常那样转成 `ActionResult(error=...)` 交给模型（`agent/loop.py` L512-L518），目的是让开发者看见（`RemovedField` 的 docstring，第 52-53 行）。

---

## 🎨 **设计亮点**

1. **门面加迁移错误**: 0.x 的构造参数、方法、装饰器参数都在最早的那一刻抛错，错误文本统一由 `removed()` 生成并带上 1.0 的写法（`exceptions.py` L91-L97）。
2. **注册时静态检查**: `_check_done_results`（第 103-122 行）用 AST 扫描函数源码，在注册时拒绝"用 `is_done=True` 结束运行"的 0.x 动作。
3. **参数只来自模型**: `takes_ctx=False`，`INJECTED` 里的 0.x 注入名一出现就报错（第 38-48 行、第 196-204 行）。
4. **同名替换**: 按函数名去重，notebook cell 重复运行不会留下两个同名工具（第 215-216 行）。
5. **运行期兜底**: 注册时拦不住的（没有源码的函数），由 `ActionResult` 的校验器在运行时拦（第 79-92 行）。

---

## 🔗 **与其他类的协作**

```mermaid
graph LR
    US["使用方 Agent(task, tools=...)"] -->|action 注册| T["Tools"]
    T -.->|校验类型| SV["Agent"]
    SV -->|functions 交给 build_agent| PA["Pydantic AI Agent"]
    T -->|Tool 包装| TL["pydantic_ai.Tool"]
    PA --> BL["BrowserLoop 钩子"]
    BL --> AR["ActionResult"]
    AR --> RF["RemovedField"]
```

| 协作类/函数 | 关系 | 协作方式 |
|-----------|------|---------|
| `Agent`（`agent/service.py`） | 持有 | `Agent(task, ..., tools=tools)`，构造时校验必须是 `Tools` 实例（L297-L299）；`_build()`（L380-L435）把 `tools.functions` 传给 `build_agent`（L433）；遥测读取工具名（L486、L769） |
| `build_agent` / Pydantic AI `Agent`（`agent/loop.py`） | 消费 | `tools=[Tool(python, ...), *tools]`（L1218），自定义工具与 `python` 工具并列，共用 `TOOL_RETRIES` |
| `BrowserLoop`（`agent/loop.py` L427 起，钩子在 L505-L546） | 结果处理 | `wrap_tool_execute` 给自定义工具的结果脱敏、交付轮拒绝执行；`on_tool_execute_error` 把异常转成 `ActionResult(error=...)`，`RemovedField` 除外 |
| `Tool`（`pydantic_ai`） | 创建 | `action` 的唯一产物；内部行为属外部依赖 |
| `ActionResult`、`RemovedField`、`_check_done_results` | 关联模型 | 自定义函数的返回类型，以及注册期、运行期的两道检查 |
| `browser_use.exceptions.removed` | 依赖 | 生成"已移除并给出 1.0 替代写法"的统一错误文本 |
| `browser_use.legacy.removed_names` | 模块级兜底 | `from browser_use.tools import registry` 等 0.x 写法的迁移错误（`tools.py` L228-L231） |

---

## 📊 **生命周期**

- **创建时机**: 开发者在创建 `Agent` 之前写 `tools = Tools()`，用 `@tools.action('...')` 注册函数，再 `Agent(task, llm, browser, tools=tools)`（模块 docstring 第 1-10 行的示例）。
- **使用场景**: `Agent._build()` 取 `tools.functions` 交给 `build_agent`（`agent/service.py` L410-L435）；运行时由 Pydantic AI 在 agent 进程内调用这些工具，不在 REPL worker 里，所以结果走 `BrowserLoop.wrap_tool_execute` 单独脱敏（`agent/loop.py` L520-L546）。
- **销毁时机**: 没有需要释放的资源，`functions` 随 `Agent` 对象回收。装饰器返回的是原函数（第 220 行），注册不改变函数本身。
---

## 📝 **总结**

| 方法 | 触发条件 | 目的 | 核心机制 |
|------|---------|------|---------|
| `__init__` | `Tools()` | 初始化 | 拒绝 0.x 构造参数 |
| `action` | `@tools.action(...)` | 注册自定义工具 | 四道注册期检查；包装成 Pydantic AI `Tool`；同名替换 |
| `registry` / `__getattr__` | 0.x 写法 | 迁移提示 | `registry` 返回 `self`；旧方法名抛出带替代写法的错误 |
| `_check_done_results` | 注册时 | 静态检查 | AST 扫描源码里的 `ActionResult(is_done=...)` |
| `ActionResult._no_removed_fields` | 自定义工具返回时 | 运行期兜底 | 先丢弃 0.x 的默认值，再拒绝已删除的字段 |
