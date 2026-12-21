# 工具参考

## 严格模式

只对独立工作区使用该模式。严格模式在文件审批前检查创建路径，拒绝在工作区外创建文件。它拒绝读取和替换有多个硬链接的文件。为使文本搜索也经过相同的读取检查，严格模式不启用 ripgrep 搜索后端。普通模式不受影响。

`--strict` 只允许 `list_directory`、`find_files`、`search_text`、`read_file`、`list_symbols`、`create_file`、`replace_text`、`apply_patch`。叠加 `--read-only` 时移除最后三项。白名单同时限制 schema 和实际分派，直接调用被禁工具返回 `PERMISSION_DENIED`。禁止读取工作区外的虚拟压缩日志。详情见[使用指南](usage.md#严格模式)。
