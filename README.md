<p align="center"><img src="web/public/jarvis.svg" alt="Jarvis" width="150"></p>
<h1 align="center">Jarvis</h1>

<p align="center">
  <a href="https://github.com/sunnyhuihui/jarvis/releases/tag/v0.19.0"><img src="https://img.shields.io/badge/release-v0.19.0-e96132" alt="v0.19.0"></a>
  <a href="https://github.com/sunnyhuihui/jarvis/actions/workflows/ci.yml"><img src="https://github.com/sunnyhuihui/jarvis/actions/workflows/ci.yml/badge.svg?branch=main" alt="Verify Jarvis"></a>
  <img src="https://img.shields.io/badge/Python-3.11%2B-3971a5" alt="Python 3.11+">
  <a href="docs/agents.md"><img src="https://img.shields.io/badge/MCP-stdio-7764b5" alt="MCP over stdio"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-348565" alt="MIT"></a>
</p>
<p align="center"><a href="#快速开始">快速开始</a>　·　<a href="#接入-agent">接入 Agent</a>　·　<a href="#试用演示库">试用演示库</a>　·　<a href="#使用手册">使用手册</a>　·　<a href="README.en.md">English</a></p>

## 我给自己手撸了一个贾维斯

**「就按上次的来。」**

我觉得，一个懂我的 AI 助理，至少得听懂这六个字。

看《钢铁侠》时，我特羡慕托尼。随口叫一声「贾维斯」，就能接着昨天的事往下干。轮到我用 AI，最怕昨天刚把事情讲明白，今天换个对话，又得从「事情是这样的……」开始。

我试过 Obsidian，喜欢它的双链和图谱，但自己一直用不惯。刚解决一个问题，我只想顺口说一句「帮我记下来」，然后赶紧下班。

于是我给自己写了个本地个人知识库，取名 **Jarvis（贾维斯）**。你可以把它理解成我心里那个顺手的 **Obsidian + LLM**。电影里最让我眼馋的那份默契，算是实现了一点。

**今天在 Codex 里说「帮我记住」，明天换到 WorkBuddy，也能问「上次怎么搞定的？」**

![临时演示库里的项目、学习、代码和生活笔记自动连成知识图谱](docs/graph.png)

## 0.19.0 · 让 Jarvis 自己检查更新

[下载 v0.19.0 完整包](https://github.com/sunnyhuihui/jarvis/releases/download/v0.19.0/Jarvis-0.19.0-release.zip) · [安装与升级](docs/desktop.md#安装和升级) · [关闭自动检查或手动更新](docs/desktop.md#软件更新)

**正在使用 0.18 或更早版本？** 请先手动升级一次，安装同版本的 Python wheel 和 Mac 桌面包。安装后应用固定叫 `Jarvis.app`，版本号可以在「关于 Jarvis」里查看。

此后 Mac 版每次启动会向 GitHub 检查一次正式版。如果有新版，Jarvis 会下载并校验完整包，显示版本说明，由你选择「安装并重启」或「稍后」。在「Jarvis → 启动时自动检查更新」可以关闭，随时可点「检查更新…」。服务只在本机运行，无需自建更新服务器。

## 0.18.0 · 让 Jarvis 帮你操作 Mac

输入「先打开日历，然后打开下载文件夹，最后让 Safari 和 Jarvis 分屏」。Jarvis 会把动作按顺序列出来。你可以修改目标、调序或删掉某一步，核对后在 Mac 上确认。运行时点浮窗的「停止」即可取消后续步骤。

![核对一次跨应用操作的顺序和分屏目标](docs/mac-actions.png)

在「个人助理 → 操作 Mac → 窗口与截图」里，可以选一个窗口或一张截图。默认在本机识别文字，选中几行就能生成私人待办或问答草稿。想问界面布局或图表细节时，选择「带图提问」，预览后决定是否附上完整画面。[操作说明和隐私范围](docs/assistant.md#操作-mac)

## 0.17.0 · 把一句话排进日程

在快速添加栏输入「明天九点写提纲，十点半开会，下午三点校对」。预览中可以逐项修改、移除和检查时间。已有未排期的待办，点「智能排期」找空档。「晨晚报」可随时查看，要定时收到提醒再订阅。

侧栏保留五个入口。在「知识库」下切换笔记、资料、图谱和分类，在「智能整理」里处理助手建议，在「长期记忆」里回顾时间线和个人画像。原有的页面链接继续可用。

在「个人助理」里说「明天下午三点提醒我开项目评审会」。核对时间和所属项目，再保存。打开右上角的铃铛，可以选择把提醒交给 macOS。想知道进度，试试「每周五下午四点生成项目简报」。

![在夜间模式下管理虚构的项目待办与依据](docs/assistant-dark.png)

- **本地运行**。一台 Mac 即可。桌面应用启动本地 Python 服务，笔记存为 Markdown，日程和会话使用内嵌 SQLite。无需部署远程服务器或另装数据库服务。
- **项目交接**。在右侧选项目，点「交接」。下一位助手可以用 `project_brief` 取回最新的有效依据和你选择共享的待办。私人待办默认不共享。
- **在 Mac 上动手**。可以口述问题、打开应用和文件夹、查找文件、并排窗口。语音先填草稿，每组动作执行前需要确认。定时检查只在本机做统计。

[个人助理使用说明](docs/assistant.md) · [Mac 安装与升级](docs/desktop.md) · [语音组件](docs/import.md)

## 0.15.0 · 找到那张图，对照几份文件

只记得一张图里有月亮和山？在「资料库」搜图注或已识别的文字。启用可选的 [Chinese-CLIP 画面检索](docs/multimodal.md#启用本机画面检索)，没有文字的图片也能用中文描述来找。选一张图找相似画面，或者把它关联到笔记，下次问到这篇笔记时就能看到原图。

![资料库里的图片、文档与对比提问，使用虚构资料](docs/materials.png)

试试把 [完整包](https://github.com/sunnyhuihui/jarvis/releases/download/v0.19.0/Jarvis-0.19.0-release.zip) 里的 `观测计划.txt` 和 `变更通知.txt` 一起拖进「知识问答」。选择「本地摘录」，问「集合有什么变化？」。两份文件的时间和入口不同，地点相同。点表格里的取值就能核对那一行。[对照表、引用和隐私说明](docs/multimodal.md#对比多份资料)

## 0.14.0 · 把需要你判断的区别标出来

两份行程里，集合时间一个写 18:30，一个写 19:30。打开「智能整理 → 深度检查」，核对原句和日期，再决定分开保留、选一份或编辑合并稿。也能找不同标题下的重复笔记，设置 30 到 365 天的时效提醒。合并后可在「操作记录」撤销。[检查范围与本机语义查重](docs/governance.md#深度检查)

![对照两篇笔记并编辑合并稿](docs/governance-merge.png)

## 0.13.0 · 把截图和文件贴进聊天框

一张活动海报、一份行程表，直接问「几点集合？这两份资料有什么出入？」。点编号回到原文，再点「用附件追问」，让模型做一张可以分享的 HTML 行程卡。

![聊天里的 HTML 行程卡、原始海报和行程依据，来自虚构资料与模拟视觉模型](docs/chat-html.png)

附件默认只用于本轮。想一起查旧笔记，勾选「结合知识库」。发送给外部模型前可以展开核对材料。觉得回答值得留，就编辑后「存为建议」。支持[本地摘录、截图识别、看图问答与静态网页预览](docs/multimodal.md)。

## 从一堆笔记到可以复用的经验

**[下载 v0.19.0 完整包](https://github.com/sunnyhuihui/jarvis/releases/download/v0.19.0/Jarvis-0.19.0-release.zip)** · [更新说明](https://github.com/sunnyhuihui/jarvis/releases/tag/v0.19.0) · [macOS 安装与升级](docs/desktop.md)

打开[智能整理](docs/governance.md)，看哪些资料还没整理、哪些原文已变化、哪些记忆能用于问答。点「一键治理」在本机摘录原句、收纳参考稿、调整展示分类、折叠副本。觉得不合适，到「操作记录」撤销本批。

![知识治理中心，虚构库示例](docs/governance.png)

「让 Agent 整理」可用所选 Codex 或 WorkBuddy 模型建立导航、按时段总结或全量重构。先预览实际发送的笔记，再同意运行。可在批次之间暂停、恢复，用上次的截止时间补漏。只想在助手里运行，也可以复制提示词。涉及事实确认、原文改写和冲突时，由你对照依据决定。

## 一条笔记，两个助手

拿 Jarvis 自己的一个 Bug 举例。演示端口被占用时，浏览器竟然打开了另一个知识库。修好后，我可以直接跟 Codex 说这句话。

> 把这次出错的原因、最后管用的修法和验证步骤，整理成一条 Jarvis 笔记，先给我确认。

我在 Jarvis 里核对后保存。哪怕过了两周，换到 WorkBuddy 碰到类似的问题，也可以这样问。

> 帮我从 Jarvis 翻一下，上次这个项目端口被占用，为什么会打开别的知识库？后来是怎么修的？把原文也找出来。

这就是我说的「懂我」。**我只要记得当时遇到了什么，文件名、存在哪儿、那天跟哪个 AI 聊的，都可以忘掉。**

两个助手要[接上同一个库](#接入-agent)。默认只读，想让助手交草稿就选「可提交建议」。你也可以直接在 Jarvis 网页里记、搜、问，完全不用装 AI 助手。

## 哪些东西可以丢给它

| 你在忙什么 | 随手留下什么 | 下次可以怎么问 |
| --- | --- | --- |
| 日常生活 | 旅行攻略、家长会通知、做饭时改过的配方 | 「上次那份六寸蛋糕，糖减到了多少克？」 |
| 会计、财务 | 脱敏的月结清单、报销流程、常见退单原因 | 「上个月关账前，有哪几张表要再核对？」 |
| 金融研究 | 公开研报摘录、访谈要点、自己写的研究笔记 | 「上次做这份分析，用了哪几个假设？出处呢？」 |
| 自由职业、独立创作 | 报价说明、需求变更、每轮修改意见 | 「客户最后拍板的是哪一版？还差什么没交？」 |
| 写代码 | 排错记录、SQL、上线和回滚步骤 | 「上次踩过这个坑，最后是哪一步解决的？」 |

### 丢进去，提炼出来，用的时候直接问

1. **随手收。** 把 PDF、Word、Excel、PPT、Markdown 或代码文件拖到侧栏导入区，或用命令行导入，保留原件并提取文字。拖进问答区只添加到本轮。[支持的格式](docs/import.md)
2. **文件改了，自动收新版本。** 开启[自动收件](docs/watch.md)后，服务运行期间，把文件放进指定文件夹就行。同样的内容会去重，改过的文件另存一版，旧资料依然能翻出来。
3. **把长文变短。** 打开「资料库」，点[提炼笔记](docs/distill.md)。一份几千字的会议纪要，可以先挑出决定、适用条件和待确认事项。你对照原文看一眼，保存后就能用来问答。
4. **问一句，拿回原文。** 默认在本机查找相关段落，点引用就能看出处。想让 AI 帮你把几篇笔记提取成清单，可以[选择问答模型](docs/models.md)，也可以直接让接入的 Agent 来做。
5. **让助手定期整理。** 在「整理任务 → [复制给 Agent](docs/journal.md#让助手定时总结)」生成提示词。回看时间默认近 7 天，频率和模型由你在助手里选择。已有的每日小结任务可以继续使用。

**想立刻试试？** 演示库里有两条互相打架的评审时间。问「原型评审什么时候？」亲手核对一次，再问一遍，就知道 Jarvis 是怎么记住新决定的。

## 快速开始

Jarvis 支持 **macOS 和 Linux**，界面为简体中文。搜索、图谱和原文问答可以离线用，无需注册、API Key 或下载模型。

准备 **Python 3.11+**，解压 [Jarvis 0.19.0 完整包](https://github.com/sunnyhuihui/jarvis/releases/download/v0.19.0/Jarvis-0.19.0-release.zip)，进入含有 `SHA256SUMS` 的目录。以下命令会校验包内文件，安装自带网页的 wheel、MCP 和加密备份扩展，并启动临时演示库。首次安装需要联网下载依赖。

```sh
shasum -a 256 -c SHA256SUMS
python3 -m venv "$HOME/.jarvis-env"
source "$HOME/.jarvis-env/bin/activate"
python -m pip install './jarvis_local_kb-0.19.0-py3-none-any.whl[mcp,crypto]'
jarvis demo --open
```

浏览器会打开 [127.0.0.1:7731](http://127.0.0.1:7731)。如果端口已占用，试试 `jarvis demo --port 7732 --open`。演示库有 64 篇虚构笔记、2 份资料和 1 篇待收纳导航，可直接试一键治理。**在终端按 Ctrl+C 停止，演示数据随之清空。**

要保存自己的内容，请启动独立的可写库。新开终端时先激活上面的环境。

```sh
source "$HOME/.jarvis-env/bin/activate"
jarvis --vault "$HOME/Jarvis" serve --open
```

<details>
<summary><strong>习惯用命令行？试试记一条、查一条、导入一份资料</strong></summary>

在已激活的环境里运行。最后一行把路径换成你自己的文件。导入的文档可以在「资料库」里提炼成笔记。

```sh
jarvis --vault "$HOME/Jarvis" remember "六寸蛋糕" "上次用了 35 克糖，家里人觉得刚好。"
jarvis --vault "$HOME/Jarvis" recall "六寸蛋糕"
jarvis --vault "$HOME/Jarvis" import "./会议纪要.docx"
```

</details>

<details>
<summary><strong>从本地安装包或源码运行</strong></summary>

升级已有安装时，请先[备份知识库](docs/backup.md)，退出桌面端和服务，激活原来的虚拟环境，在解压后的完整包目录中运行以下命令。以下以本地 0.19.0 完整包为例。重启服务后，在助手中重新加载 MCP 工具，核对新增的 `project_brief`。

```sh
shasum -a 256 -c SHA256SUMS
python -m pip install './jarvis_local_kb-0.19.0-py3-none-any.whl[mcp,crypto]'
```

从源码构建需要 [uv](https://docs.astral.sh/uv/)、Node.js 24 和 npm。源码压缩包不含编译后的网页，请先构建前端。

```sh
# 在包含 pyproject.toml 的源码目录运行
npm --prefix web ci
npm --prefix web test
npm --prefix web run build
uv sync --locked --no-editable --extra mcp --extra crypto
source .venv/bin/activate
jarvis demo --open
```

[macOS 桌面预览](docs/desktop.md)随完整包提供，也可从源码构建。它依赖同版本的命令行工具，采用临时签名，尚未经过 Apple 公证。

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
| `capture` | 仅供可信助手直接保存、更正、按版本管理记录和执行可撤销治理 |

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

![点击左上角 Jarvis 打开使用指南、助手接入、整理和问答模型设置](docs/guide.png)
</details>

## 使用手册

| 目标 | 从这里开始 |
| --- | --- |
| 粘贴截图、上传文件、读图、预览 HTML | [多模态问答与附件隐私](docs/multimodal.md) |
| 找图片、对比文档、在图谱里打开原件 | [资料库与跨文档问答](docs/multimodal.md#查找资料与关联笔记) |
| 检查健康度、让助手归纳 | [一键治理、批量撤销、助手任务](docs/governance.md) · [定时整理](docs/journal.md#让助手定时总结) |
| 记笔记、整理双链 | ⌘/Ctrl + J 新建，⌘/Ctrl + K 搜索。了解[分类与问答](docs/insights.md)、[文件格式和迁移](docs/storage.md) |
| 把资料变成可引用的笔记 | [导入文档、图片、录音或剪藏网页](docs/import.md) · [核对提炼稿](docs/distill.md) · [自动收件](docs/watch.md) |
| 在网页里使用生成模型 | [本机模型、DeepSeek、Codex、WorkBuddy](docs/models.md) · [可选的离线语义检索](docs/semantic.md) |
| 保留修订与原件 | [ZIP 备份](docs/backup.md) · [加密备份与隔离恢复](docs/encrypted.md) · [时间线](docs/timeline.md) |
| 参与开发 | [设计与取舍](docs/design.md) · [贡献指南](CONTRIBUTING.md) · [发布检查](docs/release.md) · [更新日志](CHANGELOG.md) |

### 第一次打开已有笔记

先备份，在副本上运行 `jarvis --vault "/path/to/vault" serve --read-only --open`。Jarvis 只扫描[约定的分层目录](docs/storage.md)，普通 Markdown 或其他 Obsidian 库可以先导入少量文件试用。知识库请放在代码仓库外。

### 数据在哪里

只在可信的个人设备上使用。本机网页没有账号认证，请勿转发端口或部署到公网。Markdown、普通 ZIP 及可写库的本地问答历史都是明文。问答历史保存在库外。选用外部模型时，问题和入选摘录可能离开设备。详见[安全说明](SECURITY.md)。

[MIT License](LICENSE) · [第三方图标许可](web/public/LOBE_ICONS_LICENSE.txt) · 完整前端依赖许可随安装包分发。
