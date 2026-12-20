"""Same-origin web API for a single trusted local user."""

import json
import os
import sqlite3
import sys
from contextlib import asynccontextmanager, nullcontext
from hashlib import sha256
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Literal
from urllib.parse import quote

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, SecretStr
from starlette.concurrency import run_in_threadpool

from . import (
    __version__,
    chat_files,
    clips,
    connections,
    digest,
    distill,
    governance,
    growth,
    insights,
    inspection,
    journal,
    library,
    materials,
    media,
    memory,
    organize,
    planner,
    tasks,
)
from .capture import _SECRET, Memory, capture
from .clients import Clients
from .conversations import Conversations
from .engine import Engine, detail, image_source, source_content, visible
from .ingest import EXTENSIONS, MAX_BYTES, image_preview
from .models import Models
from .passages import Evaluation, evaluate
from .passages import lookup as search_passages
from .retrieval import find
from .selection import Window
from .semantic import SemanticIndex
from .store import Conflict

STATIC = Path(__file__).parent / "static"


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Capture(Input):
    title: str
    body: str
    tags: list[str] = Field(default_factory=list)
    category_id: str | None = None
    scope: str = "global"
    source_ref: str | None = None
    expected: str | None = None
    fact: bool = False
    personal: Literal["preference", "profile"] | None = None


class Edit(Input):
    expected: str
    title: str | None = None
    body: str | None = None
    tags: list[str] | None = None
    category: str | None = None
    status: Literal["active", "archived"] | None = None
    starred: bool | None = None


class Preview(Window):
    auto_file: bool = False
    focus: str = Field(default="", max_length=600)


class Version(Input):
    expected: str


class ImageAction(Version):
    action: Literal["keep", "caption"]
    text: str = Field(default="", max_length=2000)


class SourceVersion(Input):
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{1,100}$")
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class SourceLink(Version):
    action: Literal["link", "unlink"]
    source: SourceVersion


class LibraryCursor(Input):
    offset: int = Field(ge=1, strict=True)
    snapshot: str = Field(pattern=r"^[0-9a-f]{64}$")


class LibraryQuery(Input):
    query: str = Field(default="", max_length=300)
    kind: Literal["all", "image", "audio", "document"] = "all"
    visual: bool = Field(default=True, strict=True)
    similar: SourceVersion | None = None
    cursor: LibraryCursor | None = None


class Recheck(Version):
    references: list[digest.Reference] = Field(min_length=1, max_length=100)


class GovernancePlan(Input):
    token: str = Field(pattern=r"^[0-9a-f]{64}$")
    scope: str | None = Field(default=None, min_length=1, max_length=120)


class GovernanceRun(GovernancePlan):
    rules: list[Literal["classify", "collapse", "extract", "file"]] = Field(
        default_factory=lambda: list(governance.AUTOMATIC), min_length=1, max_length=4
    )


class GovernanceReview(GovernancePlan):
    action: Literal["approve", "dismiss"]
    ids: list[str] = Field(min_length=1, max_length=100)


class Rating(Version):
    rating: Literal["again", "good", "easy"]


class Restore(Version):
    revision_id: str


class Decision(Input):
    left: str
    right: str
    expected_left: str
    expected_right: str
    keep: Literal["left", "right", "both"]


class Reconcile(Decision):
    keep: Literal["left", "right", "both", "merge"]
    title: str = Field(default="", max_length=180)
    body: str = Field(default="", max_length=1_000_000)


class ContextQuery(Input):
    scope: str = Field(default="global", min_length=1, max_length=120)
    query: str = Field(default="", max_length=500)
    limit: int = Field(default=6, ge=1, le=12)


class MemoryAction(Version):
    action: Literal["pin", "unpin", "mute", "resume", "verify", "schedule"]
    review_after: str | None = Field(default=None, max_length=10)


class Query(Input):
    query: str = Field(min_length=1, max_length=500, pattern=r"\S")


class PassageQuery(Query):
    scope: str | None = Field(default=None, min_length=1, max_length=120)
    ready: bool = Field(default=False, strict=True)


class Ask(Query):
    allow_cloud: bool = Field(default=False, strict=True)


class StreamAsk(Ask):
    query: str = Field(min_length=1, max_length=4000, pattern=r"\S")
    provider: Literal["extract", "local", "deepseek", "codex", "workbuddy"] = "extract"
    model: str = Field(default="", max_length=160)
    effort: str = Field(default="", pattern=r"^[a-z0-9_-]{0,32}$")
    allow_general: bool = Field(default=False, strict=True)
    conversation: str | None = Field(default=None, pattern="^[a-f0-9]{32}$")
    count: int = Field(default=0, ge=0, le=1_000_000)
    previous_question: str = Field(default="", max_length=4000)
    save: bool = Field(default=False, strict=True)
    files: list[Annotated[str, Field(pattern="^[a-f0-9]{32}$")]] = Field(
        default_factory=list, max_length=chat_files.MAX_FILES
    )
    include_notes: bool = Field(default=False, strict=True)
    allow_files: bool = Field(default=False, strict=True)
    preview_token: str = Field(default="", pattern="^[a-f0-9]{64}$")
    vision: bool = Field(default=False, strict=True)


class ChatTitle(Input):
    title: str = Field(min_length=1, max_length=100, pattern=r"\S")


class AnswerDraft(Input):
    title: str = Field(min_length=1, max_length=180)
    body: str = Field(min_length=1, max_length=64_000)
    scope: str = Field(min_length=1, max_length=120)


class ClientAction(Input):
    provider: Literal["codex", "workbuddy"]
    action: Literal["login", "cancel", "check"]
    method: Literal["iOA", "internal", "external"] = "internal"


Access = Literal["read", "suggest", "capture"]


class Registration(Input):
    client: Literal["codex", "workbuddy", "claude-code", "claude-desktop"]
    access: Access


class ModelConfig(Input):
    model_config = ConfigDict(strict=True, extra="forbid")
    cloud_enabled: bool
    cloud_model: str
    local_model: str
    local_port: int
    api_key: SecretStr | None = None
    clear_key: bool = False


class ModelTest(Input):
    provider: Literal["deepseek", "local"]


def error(code, message):
    return JSONResponse({"detail": message}, status_code=code)


def create_app(
    root: Path, *, read_only=False, model=None, model_port=1234, demo=False, watch=None, embeddings=None
):
    engine = Engine(root)
    store = engine.store
    collection = library.Library(engine)
    private = not demo and not read_only
    models = Models(store.root, model, model_port)
    chats = Conversations(models) if private else None
    drafts = chat_files.Drafts(chats)
    providers = Clients() if private else None
    runner = tasks.Tasks(engine, models, providers) if private else None
    sandbox = TemporaryDirectory(prefix="jarvis-agenda-") if demo and not read_only else None
    agenda = None if read_only else planner.Agenda(engine, Path(sandbox.name) if sandbox else None)
    executable = Path(sys.executable).with_name("jarvis")
    can_connect = (
        private
        and executable.is_file()
        and os.access(executable, os.X_OK)
        and find_spec("mcp") is not None
    )
    index, semantic_warning = None, ""
    if embeddings:
        try:
            index = SemanticIndex(embeddings)
        except ValueError as exc:
            semantic_warning = str(exc)
    watcher = None
    if watch:
        if demo or read_only:
            raise ValueError("自动收件仅支持可写的独立知识库")
        from .watcher import Inbox

        watcher = Inbox(engine, watch)

    @asynccontextmanager
    async def lifespan(_):
        if watcher:
            watcher.start()
        try:
            with agenda.running() if agenda else nullcontext():
                yield
        finally:
            if sandbox:
                sandbox.cleanup()
            if watcher:
                watcher.stop()
            if runner:
                runner.close()
            if providers:
                for provider in ("codex", "workbuddy"):
                    providers.cancel(provider)

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)

    @app.middleware("http")
    async def guard(request, call_next):
        host = request.headers.get("host", "")
        if (
            host.split(":")[0] not in {"127.0.0.1", "localhost"}
            or request.headers.get("origin", f"http://{host}") != f"http://{host}"
        ):
            return error(403, "仅允许本机同源访问")
        if request.url.path.startswith("/api/"):
            if request.headers.get("x-jarvis") != "1":
                return error(403, "需要本机客户端标识")
            try:
                store.check_root()
            except Conflict as exc:
                return error(409, str(exc))
            except OSError:
                return error(503, "暂时无法访问知识库目录，请检查磁盘和文件权限")
            if request.method != "GET":
                chat_draft = (
                    request.method == "POST"
                    and (
                        request.url.path == "/api/chat/files"
                        or request.url.path.startswith("/api/chat/source/")
                    )
                ) or (request.method == "DELETE" and request.url.path.startswith("/api/chat/files/"))
                if (
                    read_only
                    and not chat_draft
                    and request.url.path
                    not in (
                        "/api/ask",
                        "/api/ask/stream",
                        "/api/dictate",
                        "/api/memory",
                        "/api/search",
                        "/api/library/search",
                        "/api/find",
                        "/api/passages",
                        "/api/recall/evaluate",
                        "/api/analyze",
                        "/api/organize/preview",
                        "/api/tasks/preview",
                    )
                ):
                    return error(403, "当前知识库为只读模式")
                size = request.headers.get("content-length", "0" if request.method == "DELETE" else "")
                limit = (
                    MAX_BYTES if request.url.path in ("/api/import", "/api/chat/files") else 6_000_000
                )
                if request.url.path == "/api/dictate":
                    limit = 4 * 1024 * 1024
                    if not size.isdecimal() or len(size) > 10 or int(size) > limit:
                        return error(413, "录音请控制在一分钟、4 MiB 以内")
                if request.url.path in ("/api/models", "/api/models/test", "/api/connections"):
                    if not private:
                        return error(403, "演示和只读模式不允许修改或测试连接")
                    if not size.isdecimal() or len(size) > 10 or int(size) > 8192:
                        return error(413, "配置过长")
                if not size.isdecimal() or len(size) > 10 or int(size) > limit:
                    return error(413, "请检查文件大小，单个文件上限为 20 MiB")
        res = await call_next(request)
        res.headers.update(
            {
                "Content-Security-Policy": "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' blob: data: https:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'; object-src 'none'",
                "X-Content-Type-Options": "nosniff",
                "Referrer-Policy": "no-referrer",
                "Cache-Control": "no-store",
            }
        )
        return res

    @app.exception_handler(ValueError)
    async def invalid(request, exc):
        return error(409 if isinstance(exc, Conflict) else 400, str(exc))

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request, exc):
        if request.url.path.startswith("/api/planner"):
            return error(422, "请核对提醒时间、重复规则和项目。使用单行标题，避免包含凭证。")
        return error(422, "请求参数不符合要求")

    @app.exception_handler(KeyError)
    async def missing(request, exc):
        return error(404, "找不到条目、历史版本或原件，请刷新后重试")

    @app.exception_handler(OSError)
    @app.exception_handler(sqlite3.Error)
    async def disk_error(request, exc):
        return error(500, "读写失败，请检查磁盘空间及知识库的文件权限")

    @app.get("/api/desktop")
    def desktop():
        return {
            "app": "jarvis-local-kb",
            "version": __version__,
            "vault_id": sha256(str(store.root.resolve()).encode()).hexdigest(),
            "demo": demo,
        }

    def view_version(watch_status):
        # Client upgrades and dashboard changes must invalidate open tabs even without a note edit.
        state = [
            __version__,
            str(memory._today()),
            store.governance_version,
            store.warnings,
            watch_status,
        ]
        return sha256(json.dumps(state, sort_keys=True).encode()).hexdigest()

    @app.get("/api/workspace")
    def workspace():
        watch_status = watcher.status() if watcher else None
        return dict(
            **engine.snapshot(),
            version=__version__,
            governanceVersion=view_version(watch_status),
            vault=store.root.name,
            readOnly=read_only,
            connectionsEnabled=can_connect,
            model=model,
            semantic=index is not None,
            semanticWarning=semantic_warning,
            imageModel=collection.status(),
            demo=demo,
            extensions=sorted(EXTENSIONS),
            media=media.capabilities(),
            watch=watch_status,
        )

    @app.get("/api/connections")
    def clients(access: Access = "read"):
        return {
            "clients": connections.connections(store.root, executable, access)
            if can_connect
            else connections.examples(access),
            "vault": str(store.root) if can_connect else "/absolute/path/to/vault",
            "dailyPrompt": digest.PROMPT,
        }

    @app.post("/api/connections")
    def register(data: Registration):
        if not can_connect:
            return error(403, "请先安装 Jarvis 命令和 MCP 扩展")
        connections.connect(store.root, executable, data.client, data.access)
        return clients(data.access)

    @app.get("/api/models")
    def model_status():
        return {**models.status(), "vault_id": models.account} if private else models.defaults()

    @app.post("/api/models")
    def settings(data: ModelConfig):
        return models.configure(
            **data.model_dump(exclude={"api_key"}),
            api_key=data.api_key.get_secret_value() if data.api_key else None,
        )

    @app.post("/api/models/test")
    def test_model(data: ModelTest):
        return models.test(data.provider)

    @app.get("/api/models/clients")
    def client_status():
        return providers.status() if providers else {}

    @app.post("/api/models/clients")
    def client_action(data: ClientAction):
        if not providers:
            return error(403, "请在可写的个人知识库中连接客户端")
        if data.action == "check":
            return providers.status(refresh=True, provider=data.provider)[data.provider]
        if data.action == "cancel":
            return providers.cancel(data.provider)
        return providers.login(data.provider, data.method)

    @app.post("/api/dictate")
    async def dictate(request: Request):
        audio = await request.body()
        if len(audio) > 4 * 1024 * 1024:
            return error(413, "录音请控制在一分钟、4 MiB 以内")
        return {"text": await run_in_threadpool(media.dictate, audio)}

    @app.get("/api/planner")
    def schedule():
        if not agenda:
            return {
                "now": planner.now().isoformat(timespec="minutes")[:16],
                "items": [],
                "runs": [],
                "warning": "",
            }
        return agenda.list()

    @app.get("/api/planner/project")
    def project(scope: str):
        if not 1 <= len(scope) <= 120:
            raise ValueError("请指定一个项目")
        if not agenda:
            return dict(memory.context(engine, scope=scope), todos=[], todos_truncated=False)
        return agenda.project(scope)

    @app.get("/api/planner/notifications")
    def notifications():
        return {
            "schedule": agenda.notifications() if private else [],
            "vault_id": models.account,
            "enabled": private,
        }

    @app.post("/api/planner")
    def add_plan(data: planner.Plan):
        return agenda.create(data)

    @app.post("/api/planner/batch")
    def add_batch(data: planner.Batch):
        return agenda.batch(data)

    @app.post("/api/planner/arrange")
    def arrange(data: planner.Arrange):
        return agenda.arrange(data)

    @app.get("/api/planner/report")
    def day_report(period: Literal["morning", "evening"]):
        if not agenda:
            return error(403, "只读模式不显示私人安排")
        return agenda.report(period)

    @app.post("/api/planner/{uid}")
    def update_plan(uid: str, data: planner.Change):
        return agenda.change(uid, data)

    @app.get("/api/timeline")
    def history_timeline():
        from .timeline import timeline

        return timeline(store)

    @app.get("/api/governance")
    def health(scope: str | None = None):
        return governance.report(engine, scope)

    @app.get("/api/governance/inspect")
    def inspect_notes(scope: str | None = None, days: int = 180):
        return inspection.scan(engine, scope, days, index)

    @app.get("/api/governance/pair")
    def compare_notes(left: str, right: str):
        return inspection.comparison(engine, left, right)

    @app.post("/api/governance/reconcile")
    def reconcile(data: Reconcile):
        return inspection.reconcile(engine, index=index, **data.model_dump())

    @app.post("/api/governance/run")
    def run_governance(data: GovernanceRun):
        return governance.execute(engine, **data.model_dump())

    @app.post("/api/governance/review")
    def bulk_review(data: GovernanceReview):
        return governance.review(engine, **data.model_dump())

    @app.post("/api/governance/{batch_id}/undo")
    def undo_governance(batch_id: str):
        return governance.undo(engine, batch_id)

    @app.get("/api/daily")
    def daily():
        return journal.daily(store)

    @app.post("/api/memory")
    def recall_context(data: ContextQuery):
        return memory.context(engine, **data.model_dump(), index=index, panel=True)

    @app.patch("/api/notes/{id}/memory")
    def manage_memory(id: str, data: MemoryAction):
        return detail(memory.manage(engine, id, **data.model_dump()))

    @app.get("/api/profile")
    def profile():
        return journal.profile(memory.available(engine))

    @app.get("/api/growth")
    def growth_report(days: int = 30, scope: str | None = None):
        return growth.report(engine, days, scope)

    @app.post("/api/notes/{id}/review")
    def review(id: str, data: Rating):
        return journal.review(store, id, data.expected, data.rating)

    @app.get("/api/changes")
    def changes(view: bool = False):
        versions = {n["id"]: n["sha256"] for n in store.all()}
        if view:
            versions["__governance"] = view_version(watcher.status() if watcher else None)
        return versions

    @app.post("/api/search")
    def search(data: Query):
        notes = [n for n in store.all() if n["status"] not in ("archived", "superseded")]
        return insights.search(notes, data.query, limit=100)

    @app.post("/api/library/search")
    def library_search(data: LibraryQuery):
        return collection.search(**data.model_dump())

    @app.post("/api/notes/{id}/sources")
    def source_link(id: str, data: SourceLink):
        return detail(
            library.associate(engine, id, data.expected, data.source.id, data.source.sha256, data.action)
        )

    @app.post("/api/find")
    def lookup(data: Query):
        notes = [n for n in store.all() if n["status"] not in ("archived", "superseded")]
        return find(notes, data.query, index)

    @app.post("/api/passages")
    def passages(data: PassageQuery):
        return search_passages(engine, data.query, index, scope=data.scope, ready=data.ready)

    @app.post("/api/recall/evaluate")
    def evaluation(data: Evaluation):
        return evaluate(engine, data, index)

    @app.post("/api/analyze")
    def analyze():
        return engine.analyze(model, model_port)

    @app.post("/api/notes/{id}/propose")
    def propose(id: str, data: Version):
        src = store.get(id)
        if src["status"] != "source" or src["sha256"] != data.expected:
            raise Conflict("资料已变更，请重新打开原件")
        return distill.propose(src, model, model_port)

    def question_context():
        snapshot = store.all()
        notes = memory.available(engine, snapshot=snapshot)
        pictures = {n["id"]: {"id": n["id"], "sha256": n["sha256"]} for n in snapshot if image_source(n)}
        return (
            notes,
            {
                "total": len(snapshot),
                "active": sum(map(visible, snapshot)),
                "ready": len(notes),
            },
            pictures,
        )

    @app.post("/api/ask")
    def ask(data: Ask):
        from .assistant import ask as answer

        notes, inventory, _ = question_context()
        if not private:
            return answer(notes, data.query, model, model_port, index, inventory=inventory)
        return models.ask(notes, data.query, index, allow_cloud=data.allow_cloud, inventory=inventory)

    @app.get("/api/conversations")
    def conversations():
        return chats.summaries() if chats else []

    @app.post("/api/chat/files")
    async def attach(request: Request, filename: str):
        content = await request.body()
        file = await run_in_threadpool(chat_files.prepare, filename, content)
        return drafts.add(file)

    @app.post("/api/chat/suggest")
    def suggest_answer(data: AnswerDraft):
        if not private:
            return error(403, "临时模式无法保存问答建议")
        item = Memory(**data.model_dump(), source="Jarvis 问答", tags=["问答摘录"])
        return capture(store, "other", item)

    @app.post("/api/chat/source/{uid}")
    def attach_source(uid: str, data: Version):
        return drafts.add(chat_files.from_source(store, uid, data.expected))

    @app.get("/api/chat/files/{uid}")
    def chat_file(uid: str, part: Literal["original", "preview", "text", "table"] = "original"):
        file = drafts.get(uid)
        if part == "table":
            return file.table()
        if part == "preview":
            if not file.preview:
                raise KeyError(uid)
            return Response(file.preview, media_type="image/jpeg")
        if part == "text":
            return Response(file.document["body"], media_type="text/plain")
        return Response(
            file.content,
            media_type="application/octet-stream",
            headers={"Content-Disposition": "attachment; filename*=UTF-8''" + quote(file.name, safe="")},
        )

    @app.delete("/api/chat/files/{uid}")
    def discard_file(uid: str):
        drafts.discard(uid)
        return {"ok": True}

    @app.post("/api/chat/files/{uid}/import")
    def import_file(uid: str):
        if not private:
            return error(403, "临时模式不允许将会话附件写入知识库")
        file = drafts.get(uid)
        if file.source:
            return error(409, "这份附件来自资料库，无需重复导入")
        note, action = engine._source(file.name, file.content, file.document)
        return imported(note, action, True)

    @app.get("/api/conversations/{uid}")
    def conversation(uid: str):
        if not chats:
            return error(403, "临时模式无法读取历史会话")
        return chats.read(uid)

    @app.patch("/api/conversations/{uid}")
    def rename_chat(uid: str, data: ChatTitle):
        if not chats:
            return error(403, "临时模式无法修改历史会话")
        if _SECRET.search(data.title):
            return error(400, "请移除标题中的疑似密钥")
        chats.rename(uid, data.title.strip())
        return {"ok": True}

    @app.delete("/api/conversations/{uid}")
    def delete_chat(uid: str, count: int):
        if not chats:
            return error(403, "临时模式无法删除历史会话")
        chats.delete(uid, count)
        return {"ok": True}

    def chat_input(data):
        files = drafts.select(data.files, data.conversation)
        if data.vision and (
            data.provider not in ("codex", "workbuddy", "local") or not any(f.preview for f in files)
        ):
            raise ValueError("请添加图片并选择支持看图的模型")
        context = question_context() if not files or data.include_notes else ([], {}, {})
        if not files:
            return context, files, None, ""
        evidence = chat_files.evidence(files, data.query.strip(), context[0], vision=data.vision)
        # Bind review to exactly what this turn can send, including order and retrieval results.
        settings = data.model_dump(
            include={"query", "provider", "model", "effort", "vision", "include_notes"}
        )
        digest = sha256(json.dumps([settings, evidence], ensure_ascii=False, sort_keys=True).encode())
        return context, files, evidence, digest.hexdigest()

    @app.post("/api/chat/preview")
    def preview_delivery(data: StreamAsk):
        if not private or not data.files or data.provider in ("local", "extract"):
            return error(403, "只在个人库使用外部模型发送附件前预览")
        _, files, evidence, token = chat_input(data)
        if (
            not data.vision
            and len(evidence["citations"]) == len(files)
            and not any(f["chars"] for f in evidence["files"])
        ):
            return error(400, "没有识别到文字。请选择支持看图的模型并勾选发送图片。")
        return {"token": token, "citations": evidence["citations"]}

    @app.post("/api/ask/stream")
    def stream_answer(data: StreamAsk):
        remote = data.provider not in ("extract", "local")
        if remote and not (private and data.allow_cloud):
            return error(403, "本次提问未授权使用外部模型")
        if remote and data.files and not (data.allow_files and data.preview_token):
            return error(403, "请预览并确认本次向外部模型发送的附件内容")
        (notes, inventory, pictures), files, evidence, token = chat_input(data)
        if remote and files and data.preview_token != token:
            return error(409, "本轮提问、模型或材料已变化。请重新预览后再发送。")
        previous = data.previous_question
        if data.save and chats:
            previous = chats.previous(data.conversation, data.count)
        query = data.query.strip()
        by_id = {n["id"]: n for n in notes}

        def events():
            chunks = models.stream(
                notes,
                query,
                index,
                provider=data.provider,
                model=data.model,
                effort=data.effort,
                inventory=inventory,
                allow_general=data.allow_general,
                allow_cloud=data.allow_cloud,
                previous_question=previous,
                clients=providers,
                defaults_only=not private,
                attachments=evidence,
                images=[f.preview for f in files if f.preview] if data.vision else (),
            )
            try:
                for event in chunks:
                    if event["type"] == "done":
                        result = event["result"]
                        for ref in [*result["citations"], *result.get("related", [])]:
                            if not ref.get("file") and (note := by_id.get(ref["id"])):
                                ref["sha256"] = note["sha256"]
                                # Local-only link, resolved after generation and never sent to the model.
                                if linked := library.linked_sources(note, pictures):
                                    ref["picture"] = linked[0]
                                    if len(linked) > 1:
                                        ref["pictures"] = linked
                        if data.save and chats:
                            if _SECRET.search(query) or _SECRET.search(
                                json.dumps(result, ensure_ascii=False)
                            ):
                                event["notice"] = "本轮疑似含密钥，未保存到历史会话"
                            else:
                                try:
                                    event["conversation"] = chats.append(
                                        data.conversation, data.count, query, result, files
                                    )
                                    for file in files:
                                        drafts.discard(file.id)
                                except (OSError, sqlite3.Error, ValueError):
                                    event["notice"] = "会话已变更或无法写入，本轮未保存"
                    yield json.dumps(event, ensure_ascii=False) + "\n"
            except (OSError, ValueError, sqlite3.Error):
                yield json.dumps({"type": "error", "message": "回答中断，请重新提问"}) + "\n"
            finally:
                chunks.close()

        return StreamingResponse(events(), media_type="application/x-ndjson")

    @app.get("/api/tasks")
    def task_history():
        return runner.history() if runner else {"jobs": []}

    @app.post("/api/tasks/preview")
    def task_preview(data: materials.Selection):
        return materials.prepare(engine, data)[0]

    @app.post("/api/tasks")
    def task_start(data: materials.Start):
        if not runner:
            return error(403, "演示与只读模式不允许调用助手整理知识")
        return runner.start(data)

    @app.post("/api/tasks/{uid}")
    def task_command(uid: str, data: tasks.Command):
        if not runner:
            return error(403, "当前知识库不允许运行助手任务")
        return runner.command(uid, data)

    @app.post("/api/organize/preview")
    def preview_organization(data: Preview):
        window = Window(**data.model_dump(exclude={"focus", "auto_file"}))
        return organize.preview(engine, window, data.focus, auto_file=data.auto_file)

    @app.post("/api/notes/{id}/apply-organization")
    def apply_organization(id: str, data: Version):
        return detail(organize.apply(engine, id, data.expected))

    @app.get("/api/notes/{id}")
    def read(id: str):
        note = store.get(id)
        result = detail(note)
        if memory.eligible(note) and (note.get("organize_key") or note.get("digest_day")):
            notes = [n for n in store.all() if n["scope"] == note["scope"] and memory.eligible(n)]
            record = memory._records(engine, notes, memory._today()).get(id, {})
            if record.get("sha256") != note["sha256"]:
                raise Conflict("笔记版本已变化，请刷新")
            result["reference_check"] = record.get("reference_check")
        return result

    @app.get("/api/notes/{id}/references/{source_id}")
    def compare_reference(id: str, source_id: str):
        return memory.compare_reference(engine, id, source_id)

    @app.post("/api/notes/{id}/recheck")
    def recheck(id: str, data: Recheck):
        return detail(memory.recheck(engine, id, data.expected, data.references))

    @app.post("/api/notes")
    def create(data: Capture):
        note, action = engine.capture(**data.model_dump())
        return {"note": detail(note), "action": action}

    @app.patch("/api/notes/{id}")
    def edit(id: str, data: Edit):
        changes = data.model_dump(exclude={"expected"}, exclude_unset=True)
        if not changes or any(v is None for k, v in changes.items() if k != "category"):
            raise ValueError("请提供有效的修改内容")
        return detail(engine.edit(id, data.expected, changes))

    @app.get("/api/notes/{id}/history")
    def history(id: str):
        return [detail(n) for n in store.history(id)]

    @app.post("/api/notes/{id}/restore")
    def restore(id: str, data: Restore):
        return detail(store.restore(id, data.expected, data.revision_id))

    @app.post("/api/resolve")
    def resolve(data: Decision):
        return detail(engine.resolve(**data.model_dump()))

    def imported(note, action, indexed):
        result = {"action": action}
        if indexed and action in ("imported", "recognized"):
            try:
                receipt = governance.apply_new(
                    engine, {note["id"]: note["sha256"]}, scope=note["scope"], actor="jarvis"
                )
                if receipt["changed"]:
                    note = store.get(note["id"])
            except (ValueError, OSError):
                result["warning"] = "已保存资料，自动提取未完成，请在治理中心重试"
        return {**result, "note": detail(note)}

    @app.post("/api/import")
    async def ingest(
        request: Request, filename: str, ocr: bool = False, article: bool = False, indexed: bool = False
    ):
        content = await request.body()
        note, action = await run_in_threadpool(
            engine.ingest, filename, content, ocr=ocr, article=article
        )
        return await run_in_threadpool(imported, note, action, indexed)

    @app.post("/api/clips")
    def save_clip(clip: clips.Clip, indexed: bool = True):
        note, action = engine.clip(clip)
        return imported(note, action, indexed)

    @app.post("/api/notes/{id}/recognize")
    def recognize(id: str, data: Version):
        return imported(engine.recognize(id, data.expected), "recognized", True)

    @app.get("/api/notes/{id}/preview")
    def preview_image(id: str, expected: str):
        content = source_content(store, store.get(id), expected)
        return Response(image_preview(content), media_type="image/jpeg")

    @app.post("/api/notes/{id}/image")
    def describe_image(id: str, data: ImageAction):
        note = engine.describe_image(id, **data.model_dump())
        return imported(note, "recognized" if data.action == "caption" else "kept", True)

    @app.get("/api/notes/{id}/original")
    def original(id: str):
        note = store.get(id)
        path = store.verify_original(note)
        return FileResponse(path, media_type="application/octet-stream", filename=path.name)

    @app.get("/")
    def client():
        if not (STATIC / "index.html").is_file():
            return Response(
                "先在 web 目录运行 npm ci && npm run build", media_type="text/plain", status_code=503
            )
        return FileResponse(STATIC / "index.html")

    if STATIC.exists():
        app.mount("/", StaticFiles(directory=STATIC))
    return app
