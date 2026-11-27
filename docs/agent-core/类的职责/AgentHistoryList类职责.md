# `AgentHistoryList` 类职责分析

> 源码位置: `browser_use/agent/views.py` 第 83-172 行（`@dataclass`，类定义从第 84 行开始）；关联的 `Usage` 在第 20-37 行

---

## 📋 **类作用**

`AgentHistoryList` 是 `Agent.run()` 的返回值。名字沿袭自 0.x，但**它不再是“每步一条”的列表**，而是一个 dataclass：一次运行的状态、答案、token 与费用、部分结果、错误，以及完整的对话 `messages`。

它保留了 0.x 的常用方法名（`final_result()`、`is_done()`、`is_successful()`、`errors()` 等）以减少迁移成本；其余 0.x 的方法与属性通过 `__getattr__` 抛出带迁移建议的 `AttributeError`。

`Usage` 是它的 `usage` 字段的类型，是一个带五个固定键的 `dict` 子类。

---

## 🏗️ **类定义**

```mermaid
classDiagram
    direction TB

    class AgentHistoryList {
        +str status
        +str text
        +Any output
        +int steps
        +float duration_s
        +Usage usage
        +float cost_usd
        +Any partial
        +str error
        +List~ModelMessage~ messages
        +bool success
        +Any output_schema
        +List~Path~ downloads
        +Judgement judgement

        -__post_init__() None
        -__len__() int
        -__bool__() bool
        -__repr__() str
        +final_result() str
        +structured_output() Any
        +is_done() bool
        +is_successful() bool
        +errors() List~str~
        +has_errors() bool
        +number_of_steps() int
        +total_duration_seconds() float
        +load_from_file(args, kwargs) Any
        -__getattr__(name) Any
    }

    class Usage {
        +int input
        +int output
        +int cache_read
        +int cache_write
        +int requests
        -__getattr__(name) Any
    }

    class Judgement {
        +bool success
        +str failure_reason
        +List~str~ gotchas
    }

    AgentHistoryList --> Usage : usage
    AgentHistoryList --> Judgement : judgement
```

### 属性

| 属性 | 类型 | 访问 | 说明 | 行号 |
|------|------|------|------|------|
| `status` | `str` | public | `completed`、`timeout`、`max_steps`、`error` 四者之一 | L85-L89 |
| `text` | `str` | public | 答案文本，已脱敏；未完成时为空串或回退内容 | L90 |
| `output` | `Any` | public | 交付值本身；结构化输出时是 schema 的实例 | L91 |
| `steps` | `int` | public | 本次运行的模型请求数 | L92 |
| `duration_s` | `float` | public | 循环耗时（秒），不含浏览器的启动与停止 | L93 |
| `usage` | `dict[str, int]`（构造后是 `Usage`） | public | `input`、`output`、`cache_read`、`cache_write`、`requests` | L93、L109-L110 |
| `cost_usd` | `float \| None` | public | 模型与 web search 的费用；模型价格未知时为 `None`。云浏览器与代理的费用另计 | L94-L96 |
| `partial` | `Any` | public | 未完成时的部分结果：最后一次 `checkpoint(..., partial=True)` 的值 | L97 |
| `error` | `str \| None` | public | 结束本次运行的错误，一行可读说明 | L98 |
| `messages` | `list[ModelMessage]` | public | 完整对话转录，各 part 里的 secret 已替换成名字 | L99 |
| `success` | `bool \| None` | public | 模型在 `finish(..., success=...)` 里给出的自评；没给或未完成时为 `None` | L100 |
| `output_schema` | `Any` | public | `Agent(output_model_schema=...)` 的值；循环结束后由 `Agent` 补上 | L101 |
| `downloads` | `list[Path]` | public | 本次运行下载到 `agent.workspace/downloads` 的文件 | L102 |
| `judgement` | `Judgement \| None` | public | judge 的评判；未开、未运行或失败时为 `None` | L103-L104 |

### 方法

| 方法 | 参数 | 返回值 | 说明 | 行号 |
|------|------|--------|------|------|
| `__post_init__` | — | `None` | 未完成时把 `success` 清成 `None`；把普通 dict 转成 `Usage` | L106-L110 |
| `__len__` | — | `int` | 总是抛 `TypeError`：1.0 没有逐项历史，改用 `number_of_steps()` | L112-L114 |
| `__bool__` | — | `bool` | 恒为 `True`；没有它，真值测试会去调用 `__len__` 而抛错 | L116-L117 |
| `__repr__` | — | `str` | 不带 `messages` 的摘要（完整转录打印出来约 565 KB） | L119-L126 |
| `final_result` | — | `str \| None` | `completed` 时返回 `text`，否则 `None` | L128-L130 |
| `structured_output` | — | `Any` | property；结构化输出时返回 `output`，否则 `None` | L132-L138 |
| `is_done` | — | `bool` | 是否 `completed` | L140-L141 |
| `is_successful` | — | `bool \| None` | 返回模型的自评；未完成时为 `None` | L143-L147 |
| `errors` | — | `list[str]` | `[error]` 或空列表；只含结束运行的错误 | L149-L152 |
| `has_errors` | — | `bool` | 是否有结束运行的错误 | L154-L156 |
| `number_of_steps` | — | `int` | 返回 `steps` | L158-L159 |
| `total_duration_seconds` | — | `float` | 返回 `duration_s` | L161-L162 |
| `load_from_file` | `*args, **kwargs` | `Any` | 0.x 的类方法，总是抛 `AttributeError` | L164-L167 |
| `__getattr__` | `name: str` | `Any` | 0.x 的名字 → 带迁移建议的 `AttributeError` | L169-L172 |

---

## 🔍 **核心方法详解**

### `__post_init__()`（第 106-110 行）

**作用**: dataclass 构造后的两处归一化。

**逻辑流程：**
```
status != 'completed' ──▶ success = None
usage 不是 Usage 实例 ──▶ usage = Usage(usage)
```

**关键代码：**
```python
    def __post_init__(self) -> None:
        if self.status != 'completed':
            self.success = None
        if not isinstance(self.usage, Usage):
            self.usage = Usage(self.usage)
```

**设计要点：**
- **未完成的运行不可能“成功”**。即使模型在超时前的自评是 `True`，只要状态不是 `completed`，`success` 一律清空，避免调用方误判。
- `loop.run()` 和 `Agent._failed()` 传入的都是普通 dict，由这里统一成 `Usage`。

---

### `final_result()`（第 128-130 行）

**作用**: 取答案文本，是调用方最常用的方法。

**逻辑流程：**
```
status == 'completed' ──▶ 返回 text
否则                ──▶ 返回 None
```

**关键代码：**
```python
    def final_result(self) -> str | None:
        """The answer text, or None when the run did not complete."""
        return self.text if self.status == 'completed' else None
```

**设计要点：**
- **没有交付就没有 `final_result()`**。`timeout` 与 `max_steps` 表示什么都没交付，这时应去读 `partial`（类定义处的注释，L85-L87）。
- 到达 `max_steps` 或超时的运行会先得到一个交付轮，交付成功仍然算 `completed`，所以“用了完全部预算”不等于“拿不到结果”。

---

### `structured_output()`（第 132-138 行）

**作用**: property，结构化输出时返回 schema 的实例。

**逻辑流程：**
```
status != 'completed' ──▶ None
  │
  ▼
output_schema 已知 ──▶ 是否结构化 = output_schema is not str
output_schema 未知 ──▶ 是否结构化 = output 不是 str
  │
  ▼
结构化 ──▶ output；否则 ──▶ None
```

**关键代码：**
```python
    @property
    def structured_output(self) -> Any:
        """The output_model_schema instance, or None. A Literal or StrEnum schema delivers a str: still structured."""
        if self.status != 'completed':
            return None
        structured = self.output_schema is not str if self.output_schema is not None else not isinstance(self.output, str)
        return self.output if structured else None
```

**设计要点：**
- **`Literal` 与 `StrEnum` 也算结构化**。它们交付的是 `str`，但只要 `output_schema` 不是 `str`，`structured_output` 就返回它（docstring，L134）。
- `output_schema` 由 `Agent._run()` 在循环结束后补上（`agent/service.py` L581）；为 `None` 时退回按 `output` 的类型判断。

---

### `is_successful()`（第 143-147 行）

**作用**: 返回模型的自评，而不是“运行是否成功”。

**逻辑流程：**
```
status == 'completed' ──▶ 返回 success（True / False / None）
否则                ──▶ None
```

**关键代码：**
```python
    def is_successful(self) -> bool | None:
        """The agent's verdict: True / False from finish(..., success); None when there is no verdict: the run did not
        finish, or the agent answered in plain text or gave no success (0.x done defaulted it to True). For the 0.x
        default use `is_done() and success is not False`. is_done() only says the run completed."""
        return self.success if self.status == 'completed' else None
```

**设计要点：**
- **与 0.x 的默认值不同**。0.x 的 `done` 默认 `success=True`；1.0 里模型用纯文本回答、或没给 `success` 时返回 `None`。想要 0.x 的语义，用 `is_done() and success is not False`（docstring）。
- 自评是模型的说法，独立的评估在 `judgement` 字段里。

---

### `__getattr__()`（第 169-172 行）

**作用**: 拦截 0.x 的方法与属性名，给出迁移建议。

**逻辑流程：**
```
name 在 REMOVED 里（L41-L68）
  └── 是 ──▶ AttributeError(removed('AgentHistoryList.<name>', 替代写法))
                替代写法取 ALTERNATIVES（L69-L76），没有则用 HISTORY_ALTERNATIVE（L77-L80）
  └── 否 ──▶ 普通的 AttributeError
```

**关键代码：**
```python
    def __getattr__(self, name: str) -> Any:
        if name in REMOVED:
            raise AttributeError(removed(f'AgentHistoryList.{name}', ALTERNATIVES.get(name, HISTORY_ALTERNATIVE)))
        raise AttributeError(f'{type(self).__name__!r} object has no attribute {name!r}')
```

`Usage.__getattr__`（第 34-37 行）同理，把 0.x `UsageSummary` 的属性名映射到 1.0 的键：

```python
    def __getattr__(self, name: str):
        if name in self.ALTERNATIVES:
            raise AttributeError(removed(f'result.usage.{name}', self.ALTERNATIVES[name]))
        raise AttributeError(f'{type(self).__name__!r} object has no attribute {name!r}')
```

**设计要点：**
- **有直接等价物的给专门提示**。例如 `total_input_tokens` → `result.usage['input']`，`history` → `result.messages` 与 `result.number_of_steps()`（L69-L76）；其余统一指向 `final_result()`、`.messages` 与 workspace 里的文件（L77-L80）。
- **类方法要单独处理**。`load_from_file` 写成了真实方法，因为 `__getattr__` 不会在类上触发（注释，L166）。

---

## 🎨 **设计亮点**

1. **名实分离的迁移策略**: 名字不变，语义变了，但通过 `__getattr__` 让每一次误用都附带正确的写法，比直接删掉名字友好得多。
2. **不可变的事实 + 可追加的字段**: 循环结束时由 `loop.run()` 组装主体（`agent/loop.py` L1374），`Agent` 随后补上 `output_schema`、`downloads`、judge 的 `usage` / `cost_usd` / `judgement`（`agent/service.py` L581、L609-L612、L652-L656）。
3. **保守的默认值**: 未完成即 `success=None`，价格未知即 `cost_usd=None`，不替调用方做乐观假设。
4. **可用性细节**: `__bool__` 恒真、`__repr__` 不带转录、`__len__` 明确报错，都是针对真实使用痛点的小修。

---

## 🔗 **与其他类的协作**

```mermaid
graph LR
    LoopRun["loop.run()"] --> AHL["AgentHistoryList"]
    Failed["Agent._failed()"] --> AHL
    Agent["Agent._run()"] -->|补 output_schema、downloads、judgement| AHL
    AHL --> Usage["Usage"]
    AHL --> Judgement["Judgement"]
    Caller["调用方"] --> AHL
```

| 协作类 | 关系 | 协作方式 |
|--------|------|---------|
| `loop.run()` | 创建者 | 循环结束后组装：状态、脱敏后的文本与输出、步数、耗时、usage、费用、partial、error、`messages`（`agent/loop.py` L1326-L1374） |
| `Agent._failed()` | 创建者 | 预检或浏览器启动失败时的 `status='error'`、`steps=0` 的结果（`agent/service.py` L662-L667） |
| `Agent._run()` / `_judge()` | 修改者 | 循环后补 `output_schema`、`downloads`；judge 后累加 `usage`、`cost_usd`，写入 `judgement` |
| `Usage` | 组合 | `usage` 字段的类型，五个固定键 |
| `Judgement` | 组合 | `judgement` 字段，可为 `None` |
| `removed()` | 依赖 | `browser_use/exceptions.py` L91-L97，生成统一的“已在 1.0 移除”错误文本 |

---

## 📊 **生命周期**

- **创建时机**: `loop.run()` 在循环结束时（`agent/loop.py` L1374）；或 `Agent._failed()` 在循环之前失败时（`agent/service.py` L667）。
- **使用场景**: `run()` / `run_sync()` 返回给调用方；`Agent` 在返回前还会补几个字段，judge 读取它的 `text`、`output`、`steps`。
- **销毁时机**: 由调用方持有，随作用域回收。注意 `messages` 里含有截图等二进制内容，长期持有会占用内存。

---

## 📝 **总结**

| 想知道什么 | 用什么 | 备注 |
|-----------|--------|------|
| 运行是否完成 | `status` 或 `is_done()` | 四种状态 |
| 答案文本 | `final_result()` | 未完成时为 `None` |
| 结构化结果 | `structured_output` | schema 不是 `str` 时可用 |
| 模型对结果的自评 | `is_successful()` 或 `success` | 可能为 `None` |
| 独立评估 | `judgement` | 需 `judge=True` |
| 没完成时拿到了什么 | `partial` | `checkpoint(..., partial=True)` 保存的值 |
| 为什么结束 | `error`、`errors()` | 只含结束运行的错误 |
| 花了多少 | `usage`、`cost_usd`、`steps`、`duration_s` | 价格未知时 `cost_usd` 为 `None` |
| 过程细节 | `messages`、`agent.workspace` 里的文件 | cell 输出在 `.browser-use/cells/` |
