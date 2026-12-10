# Repo Map（代码库地图）

`repo_map` 是只读工具。它用 Python 标准库的 `ast`（抽象语法树）提取文件路径、顶层类和函数、类的方法及起始行号。如果源码已有 docstring（文档字符串），地图会摘取最多 100 字符的首个非空行。构建地图不运行源码、不写索引文件，也不调用模型或网络。

| 参数 | 用法 |
| --- | --- |
| `path` | 相对于 Agent 当前工作目录的目录，默认 `.`。 |
| `max_chars` | 整份输出的字符上限，默认 6,000，可设为 256–12,000。 |

例如 `repo_map(path="src/python_agent", max_chars=3000)` 可能返回：

```text
src/python_agent/config.py
  L40 class Settings
  L95 def Settings.load
```

路径仍相对于 Agent 的当前工作目录，因此可以直接传给 `read_file`。行号从 1 开始，传给 `read_file` 的 `offset` 从 0 开始，例如查看第 95 行可用 `offset=94`。

## 扫描范围

- 第一版仅列出 `.py` 源码。Git 工作区通过只读的 `git ls-files` 列出已跟踪文件和未被 Git 忽略的新文件。普通目录使用本地目录扫描和内置排除规则。
- 跳过隐藏目录、常见环境和构建目录、已知敏感配置文件名、链接及越界条目。指定路径也必须位于 Agent 当前工作目录内。
- 优先列出浅层文件。单次最多解析 256 个文件，每个文件读取上限为 256 KiB，最多列出 30 条定义。超过大小或无法解析的文件只显示路径和状态。总输出达到上限时会提示缩小 `path`。

可以在终端对 Agent 说「先用 `repo_map` 查看 `src/python_agent`，再定位配置加载入口」。地图一旦被放入模型上下文，会按普通工具结果计入输入 token（词元）。本地生成地图不产生模型请求。

```powershell
.\.venv\Scripts\python.exe -m examples.repo_map
```
