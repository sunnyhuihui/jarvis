<p align="center"><img src="web/public/jarvis.svg" alt="Jarvis" width="150"></p>
<h1 align="center">Jarvis</h1>

<p align="center"><a href="README.md">简体中文</a> · <a href="#quick-start">Quick start</a> · <a href="#connect-an-agent">Connect an agent</a> · <a href="#try-it-from-source">Build from source</a> · <a href="https://github.com/sunnyhuihui/jarvis/releases/tag/v0.19.0">Releases</a></p>

## I built the part of Jarvis I wanted most

**“Let's do it the way we did last time.”**

That’s a simple thing to ask an assistant. Try saying it in a fresh chat, especially after switching from Codex to WorkBuddy. Suddenly you’re explaining the whole project again.

Watching *Iron Man*, I always wanted to be able to pick up a conversation with Jarvis right where I left off. I liked the idea of Obsidian’s local files, links and graph, but I never got comfortable with the routine of organizing notes. So I built my own take on **Obsidian + an LLM**. The notes live on my computer, and the assistants I choose can work from the same Markdown files.

![Graph of fictional product, engineering, reading and daily-life notes](docs/graph.png)

## Desktop updates in 0.19.0

[Download the complete bundle](https://github.com/sunnyhuihui/jarvis/releases/download/v0.19.0/Jarvis-0.19.0-release.zip). Upgrade both the Python wheel and the Mac app manually once if coming from 0.18 or earlier. The application is now always named `Jarvis.app`.

On each launch, the Mac app checks the signed update feed on GitHub Releases. It downloads a newer stable bundle, verifies it and shows the release notes. Installation and restart require confirmation. In the Jarvis menu, uncheck **启动时自动检查更新** to disable automatic requests, or use **检查更新…** at any time. [Installation and limits](docs/desktop.md#软件更新)

## Work across Mac apps in 0.18.0

Type “打开日历，然后打开下载文件夹，最后让 Safari 和 Jarvis 分屏” to open Calendar and Downloads, then tile Safari next to Jarvis. Edit and reorder up to six steps. Review the complete list in a native confirmation sheet. The floating Stop button cancels remaining steps. Actions already requested from macOS cannot be undone automatically.

![Review a three-step sequence in the Mac app](docs/mac-actions.png)

Open **个人助理 → 操作 Mac → 窗口与截图** to select a single window on macOS 14 or later, or choose a screenshot on macOS 13 or later. By default, Vision reads the text locally. Select lines to draft private tasks or a question. Choose **带图提问** to preview the entire frame and explicitly attach it to a chat draft. Review the recipient and image settings before sending. [Mac controls and privacy](docs/assistant.md#操作-mac)

## Plan your day in 0.17.0

Preview a list of tasks from spoken Chinese or pasted lines. Jarvis proposes open times around existing reminders, including recurring items from other projects. Select which suggestions to apply. Open a morning or evening brief at any time, or opt in to scheduled reminders. Five sidebar entries group the existing pages without changing their URLs.

Jarvis runs on a single Mac. The desktop app starts a local Python service bound to loopback. Markdown notes stay in your vault. Embedded SQLite databases hold conversations and your agenda separately. You do not need a hosted server or a separate database process.

![Assistant in dark mode with a fictional project](docs/assistant-dark.png)

- Open **个人助理**, type or dictate “明天下午三点提醒我开会”, check the time and project, then save. Times use UTC+8. The bell lets you opt in to Mac notifications with generic text. Schedule local project counts and knowledge health checks without an LLM.
- Use **交接** to pass the project scope to another assistant. The `project_brief` tool returns current evidence and only those unfinished tasks you explicitly share.
- Dictation produces an editable draft. The desktop app asks before opening a listed app, opening a folder, searching for files or tiling windows. It does not grant an agent general control of the Mac.

See the [assistant guide](docs/assistant.md) for storage, limits and permissions.

## Find a picture and compare documents in 0.15.0

Search **资料库** for file names, text, captions and linked notes. Enable [optional Chinese-CLIP search](docs/multimodal.md#启用本机画面检索) to find uncaptioned pictures with a Chinese description. Search runs on your device. Link source files to a note and follow them in the graph or alongside answers that cite it.

Try dropping `观测计划.txt` and `变更通知.txt` from the release bundle into **知识问答**. Select **本地摘录** and ask which details changed. The table compares matching fields in the excerpts. Click a value to check its line in the original. [See the example](docs/multimodal.md#对比多份资料).

![Selecting files from a fictional collection](docs/materials.png)

## Compare and reconcile notes in 0.14.0

Open **智能整理 → 深度检查** to compare conflicting passages, check for duplicates in the same project and revisit older notes. With a local BGE model, Jarvis also surfaces paraphrases. Keep both versions, choose one or edit a combined draft. You can undo the decision in **操作记录**. [Details in Chinese](docs/governance.md#深度检查).

## Ask about a screenshot or file in 0.13.0

Paste a screenshot into **知识问答**, drop in a document or choose a file from the vault. Ask a vision-capable model to compare the sources and produce an HTML itinerary. Inspect citations, zoom into the image, switch between source and static preview, or export the sanitized page. The screenshot below uses fictional data and a simulated model.

![Jarvis showing a static itinerary, its source image and a CSV excerpt](docs/chat-html.png)

By default, attached files are used for one turn. **结合知识库** adds matching notes. Review text and image previews before sending to an external model. The local extractor works offline. Saved chat files live in a separate local SQLite database in plaintext. Save important originals to the vault to include them in vault backups. [Details in Chinese](docs/multimodal.md).

## A shorter review queue in 0.12.0

Open **智能整理** to check a project or your whole vault. **一键治理** extracts quotes, files cited drafts as references, applies unambiguous display categories and folds identical copies. These local changes can be undone in batches. Jarvis asks you to resolve conflicting facts and approve edits to the original text. When evidence changes, open the side-by-side version check before using a conclusion again.

![Governance dashboard for a fictional vault](docs/governance.png)

## One note, more than one assistant

After fixing a bug in Codex, I can ask it to draft a note with the cause, the fix and the test that proved it worked. I review it in Jarvis. Two weeks later, I can ask WorkBuddy to find that fix and show me the original note. Both assistants need to [connect to the same vault](#connect-an-agent). Access starts read-only. Choose `suggest` to let an assistant submit drafts.

The same trick works for a recipe you tweaked, a month-end checklist, research assumptions you want to revisit, or the version of a design your client approved.

- **Collect.** Drop a document into the web app or import it from the terminal. An optional [watched folder](docs/watch.md) picks up new and revised files while the server runs, keeping earlier versions.
- **Distill.** [Extract the key sentences](docs/distill.md), check dates and open questions against the original, then save a note for future answers.
- **Ask.** Look up a passage and open its source. Connect a model or ask an agent to turn several notes into a checklist. You can also [schedule a daily review draft](docs/journal.md#让助手定时总结) in a connected assistant.

Jarvis runs on macOS and Linux. The UI is in Simplified Chinese. Search, the graph and source excerpts work offline without an account, API key or model download.

The optional [macOS desktop preview](docs/desktop.md) requires macOS 13+ and a matching Jarvis CLI installation. It is ad hoc signed and has not been notarized.

## Quick start

Use Python 3.11 or later on Linux or macOS. Download the [v0.19.0 release bundle](https://github.com/sunnyhuihui/jarvis/releases/download/v0.19.0/Jarvis-0.19.0-release.zip), extract it and open the directory containing `SHA256SUMS`. The commands below verify the files and install the web client, MCP and encrypted backups. You can also [build from source](#try-it-from-source).

```sh
shasum -a 256 -c SHA256SUMS
python3 -m venv "$HOME/.jarvis-env"
source "$HOME/.jarvis-env/bin/activate"
python -m pip install './jarvis_local_kb-0.19.0-py3-none-any.whl[mcp,crypto]'
jarvis demo --open
```

**Upgrading?** Back up your vault, quit the desktop app and stop the local service. Activate the existing environment, verify the files and run the pip command above. Restart the service and reload the MCP tools in your agents to enable `knowledge_health` and `govern_knowledge`.

Ask **用户访谈如何招募？** to see a source excerpt and a linked note about recruiting people for an interview. Ask **原型评审什么时候？** to see how conflicting dates are handled. Open **对比原文**, keep **评审改期** and archive the older entry. Ask again to see Thursday at 10:00 with a source. Stop with Ctrl+C. This removes all demo data. If the default port is busy, run `jarvis demo --port 7732 --open`.

![Local answer with the evidence graph, quoted notes and further reading](docs/answer.png)

## Connect an agent

Use a dedicated directory for notes you are willing to share. In the same terminal, create one sample note and preview a read-only MCP registration.

```sh
VAULT="$HOME/Jarvis-Sandbox"
jarvis --vault "$VAULT" remember "Release checklist" "Restore the backup first, then count the files." --scope studio
jarvis --vault "$VAULT" context --scope studio "Release checklist"
jarvis --vault "$VAULT" mcp --config codex
```

The last command only prints a configuration. Choose `codex` or `claude-code` for a command to review and run, or `workbuddy` or `claude-desktop` for a JSON entry to merge into `mcpServers`. Keep any existing registration. Restart the assistant and ask in a new chat.

> Use Jarvis recall_context with scope “studio” and query “Release checklist”. Which step comes first? Give the note ID. Tell me if the tool or the note is unavailable.

Expect “Restore the backup first” and the ID from the terminal. Point another assistant at the same folder and compare IDs. There is no need to keep the web app running. For a terminal-capable assistant you can also give it this setup prompt.

> Check my Jarvis version and MCP support. Only use ~/Jarvis-Sandbox. Generate a read-only configuration with mcp --config codex. Show me the vault and permissions before registering. Preserve existing entries. Tell me how to verify the note ID from a fresh chat.

Read-only access still permits repeated reads of every eligible note in the vault. Scope filters searches. It does not limit access. Use `--access suggest` for drafts you review, or `--access capture` for direct changes from trusted clients. See the [agent guide](docs/agents.md) and [optional Skill](skills/jarvis/SKILL.md).

## Try it from source

Install Node.js 24, npm and [uv](https://docs.astral.sh/uv/), then run these commands in the repository.

```sh
# From the directory containing pyproject.toml
npm --prefix web ci
npm --prefix web test
npm --prefix web run build
uv sync --locked --no-editable --extra mcp --extra crypto
source .venv/bin/activate
jarvis demo --open
```

The demo uses 64 fictional notes, two documents and a draft guide. It disappears when the server exits. Stop it with Ctrl+C. To keep your data, start a separate vault outside the repository.

```sh
jarvis --vault "$HOME/Jarvis" serve --open
```

Click **Jarvis** in the upper left to open the guide. Use a writable vault to register assistants and configure models. Demo and read-only sessions offer sample connection snippets.

- **连接助手** connects [Codex, WorkBuddy, Claude Code or Claude Desktop](docs/agents.md) over local MCP. Review the vault, access level and user-level configuration path before confirming. Restart the assistant and ask it to call `recall_context`. The assistant uses its own model and may share returned text with its provider.
- **整理任务** lets you preview and exclude notes before sharing their full text with your chosen Codex or WorkBuddy model. You can pause between batches, resume and file new drafts automatically as references. You can also copy an [organization prompt](docs/journal.md#让助手定时总结) for Codex or WorkBuddy. Map an existing vault, propose a full restructure, or summarize a rolling window (default 7 days) or a fixed date range. Choose the schedule and model in the agent. Review proposals in Jarvis before applying them. Existing 24-hour daily tasks still work.
- **问答模型** configures [Q&A](docs/models.md). By default Jarvis shows source excerpts. When you choose a model, the web client can send the question and up to three relevant excerpts even if a direct match is missing. Enable **仅依据笔记回答** to require direct evidence. Inventory counts are computed locally. Choose **本地摘录** for local search. You can also use a local OpenAI-compatible service, Codex or WorkBuddy. The graph composer opens a streaming conversation with citations. Manage saved conversations in **历史会话**. Keys use macOS Keychain or server memory on Linux.

## Explore your vault

- Explore a global graph or one note’s neighbors. Solid edges come from wiki links. Dashed edges represent shared tags or text similarity.
- Drop in PDF, Office, Markdown, text, source code and image files. Originals are preserved and deduplicated. Review extracted text before promoting it to a note. On macOS, local Vision can extract text from images and scanned PDF pages. Import an HTML file or paste a web selection without fetching the URL. Optional audio transcription requires the `voice` extra and a local Whisper model.
- Search with Ctrl/Cmd+K, capture with Ctrl/Cmd+J. Archive and restore notes. Writes use optimistic concurrency and save prior revisions. Ambiguous conflicts go to a review queue.
- MCP defaults to read-only. Opt into `--access suggest` to queue review drafts, or `--access capture` for explicit saves, version-checked corrections and reversible governance from trusted clients.
- [Long-term memory](docs/memory.md) resumes one project at a time. Try `jarvis --vault "$HOME/Jarvis-Sandbox" context --scope studio` or the read-only `recall_context` tool. Review deadlines, pin or pause notes and inspect recurring practices with dated evidence.
- Check paragraph positions, run `jarvis evaluate cases.json` against expected note IDs, and use `jarvis growth --days 30` to inspect changes in topics, methods and decisions. See the [guide in Chinese](docs/governance.md).
- [Timeline](docs/timeline.md) traces decisions and corrections across versions. Linked excerpts supplement direct citations without sending extra text to a model.
- [Daily review and personal profile](docs/journal.md) show up to five reviews a day and separate explicit statements from topic counts. Try `jarvis today` and `jarvis profile`. Backups include progress from `.jarvis/reviews.json`.
- [Semantic retrieval](docs/semantic.md) is optional. Install the `semantic` extra, then pass `--embeddings /path/to/local-bge` to demo, serve, recall, or mcp. No model files are bundled or downloaded.
- [Drafts and contradiction checks](docs/distill.md) quote the original text. Review the draft before saving. The local model can select sentence numbers, with offline extraction as a fallback.
- Use `jarvis backup /path/outside/vault.zip` for an unencrypted content backup. [Storage conventions](docs/storage.md) apply. Only recognized directories are scanned.

The web server listens on [127.0.0.1:7731](http://127.0.0.1:7731). Use a trusted single-user computer. The vault and default ZIP backups are plaintext. Use the optional `crypto` extra for [encrypted backups](docs/encrypted.md). The server provides no authentication or remote access control. Avoid port forwarding. Local models and MCP clients can receive sensitive data.

See the [Chinese guide](README.md), [security notes](SECURITY.md), and [MIT license](LICENSE).
