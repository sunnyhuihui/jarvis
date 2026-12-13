<p align="center"><img src="docs/cover.svg" alt="Jarvis · 你和 AI 助手共用的本地 Markdown 知识库" width="100%"></p>

<p align="center">
  <a href="https://github.com/sunnyhuihui/jarvis/releases/tag/v0.7.4"><img src="https://img.shields.io/badge/release-v0.7.4-e96132" alt="v0.7.4"></a>
  <a href="https://github.com/sunnyhuihui/jarvis/actions/workflows/ci.yml"><img src="https://github.com/sunnyhuihui/jarvis/actions/workflows/ci.yml/badge.svg?branch=main" alt="Verify Jarvis"></a>
  <img src="https://img.shields.io/badge/Python-3.11%2B-3971a5" alt="Python 3.11+">
  <a href="docs/agents.md"><img src="https://img.shields.io/badge/MCP-stdio-7764b5" alt="MCP over stdio"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-348565" alt="MIT"></a>
</p>
<p align="center"><a href="#快速开始">快速开始</a>　·　<a href="#接入-agent">接入 Agent</a>　·　<a href="#试用演示库">试用演示库</a>　·　<a href="#使用手册">使用手册</a>　·　<a href="README.en.md">English</a></p>

**上次决定了什么，为什么这样做？** 把决定写进一篇 Markdown，下一次在 Codex、Claude 或 WorkBuddy 里继续工作时，让助手找回原文、来源和日期。你也可以在本机浏览知识图谱，对比改动，决定哪些建议值得长期保留。

Jarvis 在 macOS 和 Linux 上运行，界面为简体中文。搜索、图谱和原文问答可以离线使用，无需账号、API Key 或模型权重。

![临时演示库里的四组笔记，以及连接项目、阅读、技术与日常生活的双链](docs/graph.png)

## 快速开始

需要 **Python 3.11+**。以下命令适用于 macOS 或 Linux 的 Bash 和 Zsh。安装包自带网页，已选中 MCP 和加密备份扩展。首次安装需要联网下载依赖。

```sh
python3 -m venv "$HOME/.jarvis-env"
source "$HOME/.jarvis-env/bin/activate"
python -m pip install 'jarvis-local-kb[mcp,crypto] @ https://github.com/sunnyhuihui/jarvis/releases/download/v0.7.4/jarvis_local_kb-0.7.4-py3-none-any.whl'
jarvis demo --open
```

浏览器会打开 [127.0.0.1:7731](http://127.0.0.1:7731)。如果端口已占用，试试 `jarvis demo --port 7732 --open`。演示库有 64 条虚构记录，其中 2 条是待核实建议。**在终端按 Ctrl+C 停止，演示数据随之清空。**

要保存自己的内容，请启动独立的可写库。新开终端时先激活上面的环境。

```sh
source "$HOME/.jarvis-env/bin/activate"
jarvis --vault "$HOME/Jarvis" serve --open
```

<details>
<summary><strong>从本地安装包或源码运行</strong></summary>

可从 [GitHub Releases](https://github.com/sunnyhuihui/jarvis/releases/tag/v0.7.4) 下载 wheel 和 SHA256SUMS。在同一目录核验后，用已激活的虚拟环境安装。

```sh
shasum -a 256 -c SHA256SUMS
python -m pip install './jarvis_local_kb-0.7.4-py3-none-any.whl[mcp,crypto]'
```

从源码构建需要 [uv](https://docs.astral.sh/uv/)、Node.js 24 和 npm。源码压缩包不含编译后的网页，请先构建前端。

```sh
git clone https://github.com/sunnyhuihui/jarvis.git
cd jarvis
npm --prefix web ci
npm --prefix web run build
uv sync --locked --no-editable --extra mcp --extra crypto
source .venv/bin/activate
jarvis demo --open
```

[macOS 桌面预览](docs/desktop.md)可从源码构建，依赖同版本的命令行工具，尚未经过 Apple 公证。

</details>

## 接入 Agent

已经安装 Jarvis 的话，可以把这段话交给能使用终端的助手。也可以在可写库的左上角点 **Jarvis → 连接助手**。

> 帮我把本机 Jarvis 以只读 MCP 接入 Codex。只用 ~/Jarvis-Sandbox 做验证。在 studio 范围记一条虚构笔记「海鸥发布清单」，内容是「先恢复备份，再核对文件数量。」记录笔记 ID，用 mcp --config codex 生成配置。展示库路径和权限，确认后再登记。已有同名服务时保留原配置。告诉我如何在新会话里核对刚才的 ID。

### 自己动手接入

在安装 Jarvis 的终端执行，最后一行按客户端选择。**命令只打印登记方式，不改写助手配置。**

```sh
VAULT="$HOME/Jarvis-Sandbox"
jarvis --vault "$VAULT" remember "海鸥发布清单" "先恢复备份，再核对文件数量。" --scope studio
jarvis --vault "$VAULT" context --scope studio "发布清单"
jarvis --vault "$VAULT" mcp --config codex
```

| 客户端 | 替换最后一个参数 | 核对后怎么做 |
| --- | --- | --- |
| Codex | `codex` | 执行输出的命令，再运行 `codex mcp get jarvis` |
| Claude Code | `claude-code` | 执行输出的命令，再运行 `claude mcp get jarvis` |
| WorkBuddy | `workbuddy` | 将 JSON 中的 jarvis 项合入 MCP 配置 |
| Claude Desktop | `claude-desktop` | 在开发者设置中合入 JSON，重启客户端 |

**新开一轮对话验证**，也可以让第二个助手接入同一目录再问一遍。

> 请调用 Jarvis 的 `recall_context`，范围为 `studio`，关键词为「发布清单」。海鸥发布前要做哪两件事？请列出笔记 ID，没有证据就说明没找到。

答案应包含「先恢复备份，再核对文件数量」，ID 应与终端一致。MCP 直接读取 Markdown，关闭网页后依然能用。

| 权限 | 适合的用法 |
| --- | --- |
| `read`（默认） | 在不同对话中找回有效的决定和原文 |
| `suggest` | 把复用方法提交到「助手记录」，由你审核后才生效 |
| `capture` | 仅供可信助手直接保存、更正，并按版本管理记录 |

[完整配置与排查](docs/agents.md) · [通用 Agent Skill](skills/jarvis/SKILL.md) · [安排每日总结](docs/journal.md#让助手定时总结)

> [!IMPORTANT]
> 即使是只读，助手也能反复读取已授权库中的有效笔记。`scope` 只筛选项目。把可共享资料放在单独的库里，确认客户端如何处理发往模型的内容。

## 试用演示库

**1 · 从问题追到原文。** 在图谱底部问「用户访谈如何招募？」右侧会列出直接引用的《用户访谈》和补充招募细节的《试用招募》。点开原文，可以区分本次回答的依据和延伸阅读。

![问答页左侧是本地摘录，右侧是引用关系和延伸阅读](docs/answer.png)

**2 · 亲手解决一次冲突。** 问「原型评审什么时候？」两条记录互相矛盾，Jarvis 会暂时排除它们。点「对比原文」核对《原型走查》和《评审改期》。保留《评审改期》、归档旧记录，再提问就能看到「周四 10:00」及其来源。

**3 · 检查助手留下的内容。** 打开「助手记录」查看待确认建议，再到「长期记忆」检查下次接续项目时会召回什么。暂停、到期和未解决的冲突会退出自动召回。

| [按项目召回](docs/memory.md) | [审核助手建议](docs/agents.md) |
| --- | --- |
| ![长期记忆](docs/memory.png) | ![助手记录](docs/agents.png) |
| [追溯决策变化](docs/timeline.md) | [安排每日复习](docs/journal.md) |
| ![时间线](docs/timeline.png) | ![每日回顾](docs/daily.png) |

<details>
<summary>查看应用内使用指南</summary>

![点击左上角 Jarvis 打开使用指南、助手接入、每日整理和问答模型设置](docs/guide.png)
</details>

## 使用手册

| 目标 | 从这里开始 |
| --- | --- |
| 记笔记、整理双链 | ⌘/Ctrl + J 新建，⌘/Ctrl + K 搜索。了解[分类与问答](docs/insights.md)、[文件格式和迁移](docs/storage.md) |
| 把资料变成可引用的笔记 | [拖入 Markdown、PDF、Office 或图片](docs/import.md) · [核对提炼稿](docs/distill.md) · [自动收件](docs/watch.md) |
| 在网页里使用生成模型 | [本机模型、DeepSeek、Codex、WorkBuddy](docs/models.md) · [可选的离线语义检索](docs/semantic.md) |
| 保留修订与原件 | [ZIP 备份](docs/backup.md) · [加密备份与隔离恢复](docs/encrypted.md) · [时间线](docs/timeline.md) |
| 参与开发 | [设计与取舍](docs/design.md) · [贡献指南](CONTRIBUTING.md) · [发布检查](docs/release.md) · [更新日志](CHANGELOG.md) |

### 第一次打开已有笔记

先备份，在副本上运行 `jarvis --vault "/path/to/vault" serve --read-only --open`。Jarvis 只扫描[约定的分层目录](docs/storage.md)，普通 Markdown 或其他 Obsidian 库可以先导入少量文件试用。知识库请放在代码仓库外。

### 数据在哪里

只在可信的个人设备上使用。本机网页没有账号认证，请勿转发端口或部署到公网。Markdown、普通 ZIP 及可写库的本地问答历史都是明文。问答历史保存在库外。选用外部模型时，问题和入选摘录可能离开设备。详见[安全说明](SECURITY.md)。

[MIT License](LICENSE) · [第三方图标许可](web/public/LOBE_ICONS_LICENSE.txt) · 完整前端依赖许可随安装包分发。
