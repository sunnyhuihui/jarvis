# 加密备份和试恢复

从 Jarvis 0.6 起，命令行可生成带口令的备份。原来的 [ZIP 备份](backup.md) 仍可使用。只有显式传入 `--encrypt` 才会加密。加密只覆盖本次生成的备份，已写入磁盘的 Markdown、历史版本、附件、旧 ZIP 和恢复后的目录依然是明文。

## 安装与创建

在源码仓库中启用可选扩展。如果还需要语义检索或 MCP，请在同一条 `uv sync` 命令中加上相应的 `--extra semantic` 或 `--extra mcp`。

```sh
uv sync --locked --no-editable --extra crypto
source .venv/bin/activate
mkdir -p "$HOME/Jarvis-Backups"
archive="$HOME/Jarvis-Backups/vault-$(date +%Y%m%d-%H%M%S).jarvis"
jarvis --vault "$HOME/Jarvis" backup "$archive" --encrypt
```

请在交互式终端按提示输入独立的长口令，保存在可信的密码管理器中。请勿把真实口令写进命令、环境变量、笔记或聊天记录。**遗失口令无法找回。** 口令按输入的 UTF-8 字节使用，首尾空格也计入。空口令和纯空白口令会被拒绝。

内容选择和并发写入限制与[常规备份](backup.md)相同。备份文件必须放在知识库外，父目录需已存在并支持硬链接。已有文件和目录不会被覆盖。检查返回的 `files`、`bytes`、`originals` 和 `skipped`。若跳过了文件，请核对源库中的链接、特殊文件和异常路径。

## 恢复到新目录

只恢复自己创建且来源可信的备份。下面沿用上方的 `archive`，也可以换成已保存的文件路径。目标目录必须尚不存在，父目录需已存在。请先核对路径，特别是父目录别名最终指向的位置。

```sh
restored="$HOME/Jarvis-Restored-$(date +%Y%m%d-%H%M%S)"
jarvis restore "$archive" "$restored"
jarvis --vault "$restored" review
jarvis --vault "$restored" today
jarvis --vault "$restored" serve --read-only
```

恢复会先验证整个文件的认证标签，检查路径和文件类型，然后在私有临时目录解包并检查各成员的 CRC。口令错误、数据损坏、截断或目标已存在时，命令会报错。成功后核对文件数、原件数、字节数、几篇重要笔记的修订历史和复习进度。恢复结果中的 `skipped` 固定为零，创建时已跳过的内容没有写入备份。切换常用库前请保留原库。

## 容量、隐私与格式

- 单份备份的 ZIP 大小和未压缩文件总大小分别不超过 32 GiB，最多 10 万个文件，路径最多 128 层。备份仅保存文件内容和相对路径。恢复后文件的系统时间可能变化。
- 备份时 ZIP 数据直接进入加密器。恢复时目标所在磁盘需要容纳一份匿名临时 ZIP 和一份解压后的库。临时 ZIP 会随文件句柄关闭而释放。正常报错会清理暂存目录。若断电或进程被强制终止，请检查恢复位置旁的 `.jarvis-restore-*` 目录是否留有明文，建议使用加密磁盘。系统快照、交换分区或其他程序的副本不在 Jarvis 的清理范围内。
- 第一版文件头为 8 字节 `JARVIS\x00\x01`、16 字节随机盐和 12 字节随机 nonce。文件头以附加认证数据参与校验，后接加密的 ZIP 和 16 字节认证标签。版本与文件总长度可见。
- 使用 [Argon2id](https://cryptography.io/en/latest/hazmat/primitives/key-derivation-functions/#argon2id) 派生 32 字节密钥。参数固定为 64 MiB 内存、3 次迭代、4 路并行，采用 [RFC 9106 §7.4](https://datatracker.ietf.org/doc/html/rfc9106#section-7.4) 的低内存方案。加密采用 [AES-256-GCM](https://cryptography.io/en/latest/hazmat/primitives/symmetric-encryption/#cryptography.hazmat.primitives.ciphers.modes.GCM)。文件格式由 Jarvis 定义，恢复请使用支持该版本的 Jarvis。
