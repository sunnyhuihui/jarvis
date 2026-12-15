# 本地备份与恢复

需要密码保护时请用[加密备份和试恢复](encrypted.md)，创建时显式传入 `--encrypt`。

**本页的默认备份是未加密的 ZIP 文件，包含个人资料、历史版本和原件。** 已归档、已修正的内容也可能留在历史中。建议把备份放在自己控制的加密磁盘上，避免提交到 Git、附在问题报告中或随应用发布。

普通备份与加密备份都包含治理日志（如存在），有助于恢复折叠、展示分类、摘录和批次撤销记录。知识库备份不包含本机整理任务进度、[问答设置与密钥](models.md)、客户端 MCP 配置或外部助手日程。换目录恢复后，请重新核对库路径和授权。

## 创建与检查

将下列路径改为自己的库和备份位置。目标目录必须已存在，位于知识库外，且支持硬链接。每次使用新的文件名。

```bash
mkdir -p "$HOME/Jarvis-Backups"
archive="$HOME/Jarvis-Backups/vault-$(date +%Y%m%d-%H%M%S).zip"
jarvis --vault "$HOME/Jarvis" backup "$archive"
python3 -m zipfile -t "$archive"
```

命令返回文件总数 `files`、压缩前总字节数 `bytes`、其中原件数量 `originals` 和跳过的不安全候选文件数量 `skipped`。如果跳过数大于零，请检查库中是否使用了链接或特殊文件名。备份先写入目标目录中的私有临时文件，写完并刷新到磁盘后才创建最终文件名。已有目标不会被覆盖。

## 恢复到新位置

只解压可信的自有备份。先用空目录试恢复，勿直接覆盖当前库。以下命令假设 `archive` 仍指向刚才的备份。

```bash
restored="$(mktemp -d "$HOME/Jarvis-Restored-XXXXXX")"
python3 -m zipfile -e "$archive" "$restored"
jarvis --vault "$restored" review
jarvis --vault "$restored" serve --read-only
```

确认能打开笔记、历史和资料原件，再决定是否将该路径设为常用知识库。ZIP 仅包含内容和相对路径，恢复后需要另行安装 Jarvis。不同解压工具可能改变时间戳、权限等文件属性，手写笔记若缺少元数据，其推断时间可能随之变化。

## 备份范围与限制

- 包含根目录的 `HOME.md`，以及 `01-inbox`、`02-memory`、`03-knowledge`、`04-playbooks`、`05-projects`、`90-sources`、`99-archive` 内的 `.md` 文件，包括导航、来源全文和修订历史。直接按字节保存，保留暂时无法解析的 Markdown。
- `90-sources/originals` 仅打包该目录第一层按旧库或 Jarvis 方式命名的原件，即 12 位或 64 位小写十六进制前缀、连字符和文件名。原件可能包含作为资料导入的代码、图片或办公文档。
- 从 0.3 起，额外包含明文复习记录 `.jarvis/reviews.json`（如存在），详见[复习进度](journal.md)。这是唯一纳入的隐藏项。
- 不打包其他目录、应用代码、环境配置、缓存、其余隐藏项、符号链接、多重硬链接文件、特殊文件，以及含反斜杠、冒号或控制字符的路径。未纳入选择范围的文件或目录不会计入 `skipped`。手动拷入的其他附件需单独保留。
- 备份期间使用库内 `.cache/write.lock` 协调 Jarvis 和遵守同一锁的写入者。其他编辑器、文件同步工具或手工改动仍可能改变文件集合。复制单份文件时发现变更会中止，但无法保证外部并发编辑下的全库时间点一致性。重要备份前请暂停外部写入，并在完成后试恢复。
