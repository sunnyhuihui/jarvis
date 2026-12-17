"""Run Jarvis, or use the same local engine from an agent or shell."""

import argparse
import json
import os
import sys
from pathlib import Path

from . import __version__, connections
from .engine import Engine, brief, detail, visible
from .ingest import MAX_BYTES
from .retrieval import find
from .semantic import SemanticIndex


def parser():
    p = argparse.ArgumentParser(prog="jarvis", description="贾维斯 · 本地 Markdown 知识库")
    p.add_argument("--version", action="version", version=__version__)
    p.add_argument("--vault", type=Path, default=Path(os.environ.get("JARVIS_VAULT", "~/Jarvis")))
    commands = p.add_subparsers(dest="command", required=True)

    def embeddings(cmd):
        cmd.add_argument(
            "--embeddings", type=Path, help="本地 ONNX 中文检索模型目录，需安装 semantic 扩展"
        )

    for name in ("serve", "demo"):
        cmd = commands.add_parser(name, help="本机客户端" if name == "serve" else "隔离的临时演示库")
        embeddings(cmd)
        cmd.add_argument("--port", type=int, default=7731)
        cmd.add_argument("--read-only", action="store_true")
        if name == "serve":
            cmd.add_argument("--watch", type=Path, help="自动导入独立收件目录的文件")
        cmd.add_argument("--model", help="本机 OpenAI 兼容模型 ID，用于问答、资料提炼和手动检查冲突")
        cmd.add_argument("--model-port", type=int, default=1234)
        cmd.add_argument("--open", action="store_true", help="打开默认浏览器")
    cmd = commands.add_parser("image-model", help="检查可选的本机 Chinese-CLIP 图像检索模型")
    cmd.add_argument(
        "--install", action="store_true", help="从 Hugging Face 下载并校验约 191 MB 的模型文件"
    )
    cmd = commands.add_parser("backup", help="在库外创建明文 ZIP 或加密备份")
    cmd.add_argument("destination", type=Path)
    cmd.add_argument("--encrypt", action="store_true", help="交互输入口令，创建加密备份")
    cmd = commands.add_parser("restore", help="将加密备份恢复至全新目录")
    cmd.add_argument("archive", type=Path)
    cmd.add_argument("destination", type=Path)
    cmd = commands.add_parser("mcp", help="本地助手工具，默认只读，需安装 mcp 扩展")
    embeddings(cmd)
    cmd.add_argument(
        "--access",
        choices=("read", "suggest", "capture"),
        default="read",
        help="默认只读，suggest 可提交候选，capture 还可保存、更正和执行可撤销治理",
    )
    for name in ("mcp", "capture", "correct"):
        if name == "mcp":
            agent = cmd.add_mutually_exclusive_group()
            agent.add_argument(
                "--config",
                choices=connections.CLIENT_IDS,
                help="仅打印客户端登记命令或 JSON，自动匹配来源，不修改配置或启动服务",
            )
        else:
            cmd = commands.add_parser(name, help="从标准输入读取 JSON，保存助手记录或更正")
            agent = cmd
        agent.add_argument("--agent", choices=("codex", "workbuddy", "claude", "other"), default="other")
        if name == "capture":
            cmd.add_argument("--confirmed", action="store_true", help="用户明确要求记住，直接保存")
        if name == "correct":
            cmd.add_argument("id")
            cmd.add_argument("--expected", required=True)
    cmd = commands.add_parser("context", help="接续项目或按当前任务召回长期记忆")
    embeddings(cmd)
    cmd.add_argument("query", nargs="?", default="")
    target = cmd.add_mutually_exclusive_group()
    target.add_argument("--scope")
    target.add_argument("--project", help="只传项目名称，与库中 scope 唯一匹配")
    cmd.add_argument("--limit", type=int, default=6)
    cmd = commands.add_parser("evaluate", help="本机评测已知问题的前 3 条记忆命中率")
    embeddings(cmd)
    cmd.add_argument("file", type=Path, help="含 cases 的 JSON 文件")
    cmd = commands.add_parser("timeline", help="查看历史事件与决策变更")
    cmd.add_argument("--scope")
    cmd.add_argument("--decisions", action="store_true")
    cmd.add_argument("--limit", type=int, default=30)
    commands.add_parser("today", help="查看今日回顾、近期活动和待复习笔记")
    cmd = commands.add_parser("growth", help="查看主题变化、常用方法、决定与待补充资料")
    cmd.add_argument("--scope")
    cmd.add_argument("--days", type=int, choices=(7, 30, 90), default=30)
    commands.add_parser("profile", help="查看个人事实、偏好及常写主题")
    cmd = commands.add_parser("govern", help="预览知识健康度，指定 --apply 运行可撤销治理")
    cmd.add_argument("--scope")
    mode = cmd.add_mutually_exclusive_group()
    mode.add_argument("--apply", action="store_true")
    mode.add_argument("--undo", metavar="BATCH")
    cmd = commands.add_parser("inspect", help="只读检查冲突、近似内容和时效")
    cmd.add_argument("--scope")
    cmd.add_argument("--days", type=int, default=180)
    embeddings(cmd)
    commands.add_parser("review", help="查看整理建议及文件告警")
    cmd = commands.add_parser("recall", help="搜索当前知识")
    embeddings(cmd)
    cmd.add_argument("query")
    cmd.add_argument("--scope")
    cmd.add_argument("--limit", type=int, default=6)
    commands.add_parser("read").add_argument("id")
    cmd = commands.add_parser("import")
    cmd.add_argument("file", type=Path)
    cmd.add_argument("--ocr", action="store_true", help="用本机 Vision 识别图片和扫描页")
    cmd.add_argument("--article", action="store_true", help="只提取离线 HTML 正文")
    cmd = commands.add_parser("remember")
    cmd.add_argument("title")
    cmd.add_argument("body")
    cmd.add_argument("--scope", default="global")
    cmd.add_argument("--tag", action="append", default=[])
    kind = cmd.add_mutually_exclusive_group()
    kind.add_argument("--fact", action="store_true")
    kind.add_argument("--personal", choices=("preference", "profile"), help="习惯偏好或个人背景")
    cmd.add_argument("--expected")
    cmd = commands.add_parser("update")
    cmd.add_argument("id")
    cmd.add_argument("body")
    cmd.add_argument("--expected", required=True)
    return p


def _password(*, confirm):
    import getpass
    import warnings

    if not sys.stdin.isatty():
        raise ValueError("请在交互式终端中输入备份口令")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            value = getpass.getpass("备份口令：")
            if not value.strip():
                raise ValueError("备份口令不能为空")
            if confirm and getpass.getpass("再次输入口令：") != value:
                raise ValueError("两次输入的口令不一致")
            return value
    except (EOFError, KeyboardInterrupt, getpass.GetPassWarning):
        raise ValueError("已取消输入，或无法隐藏口令") from None


def run(args):
    from contextlib import ExitStack
    from tempfile import TemporaryDirectory

    if args.command == "image-model":
        from . import image_model

        return image_model.install() if args.install else image_model.status(image_model.directory())

    e = Engine(args.vault)
    if args.command in ("serve", "demo"):
        import uvicorn

        from .api import create_app

        demo = args.command == "demo"
        with ExitStack() as stack:
            if demo:
                from .demo import showcase

                e = Engine(Path(stack.enter_context(TemporaryDirectory(prefix="jarvis-demo-"))))
                showcase(e)
            elif not args.read_only:
                e.store.root.mkdir(exist_ok=True, parents=True, mode=0o700)
            elif not e.store.root.is_dir():
                raise ValueError("只读知识库路径不存在")
            if not 1 <= args.port <= 65535 or not 1 <= args.model_port <= 65535:
                raise ValueError("端口号无效")
            app = create_app(
                e.store.root,
                read_only=args.read_only,
                model=args.model,
                model_port=args.model_port,
                demo=demo,
                embeddings=args.embeddings,
                watch=getattr(args, "watch", None),
            )
            url = f"http://127.0.0.1:{args.port}"

            class LocalServer(uvicorn.Server):
                # Only announce and open the URL after our own server has bound the port.
                async def main_loop(self):
                    label = "临时演示，退出后清空" if demo else e.store.root
                    print(f"Jarvis {label} · {url}", flush=True)
                    if args.open:
                        import threading
                        import webbrowser

                        threading.Thread(target=webbrowser.open, args=(url,), daemon=True).start()
                    await super().main_loop()

            server = LocalServer(
                uvicorn.Config(
                    app, host="127.0.0.1", port=args.port, access_log=False, proxy_headers=False
                )
            )
            try:
                server.run()
            except KeyboardInterrupt:
                pass
            except SystemExit:
                if not server.started:
                    print(
                        f"Jarvis 启动失败。若端口 {args.port} 已占用，请用 --port 指定其他端口。",
                        file=sys.stderr,
                    )
                raise
            return
    if args.command == "restore" or (args.command == "backup" and args.encrypt):
        from .encrypted import Argon2id, encrypt, restore

        if Argon2id is None:
            raise ValueError("请先安装 Jarvis 的 crypto 扩展")
        if args.command == "restore":
            return restore(args.archive, args.destination, _password(confirm=False))
        return encrypt(e.store, args.destination, _password(confirm=True))
    if args.command == "backup":
        from .backup import backup

        if args.destination.suffix.lower() == ".jarvis":
            raise ValueError("创建加密备份请加 --encrypt，明文备份请用 .zip 扩展名")

        return backup(e.store, args.destination)
    if args.command == "mcp":
        try:
            from .mcp_server import run as serve_mcp
        except ImportError:
            raise ValueError(
                "请在当前环境安装含 [mcp] 扩展的 Jarvis wheel，或在源码目录运行 uv sync --extra mcp"
            ) from None
        if not e.store.root.is_dir():
            raise ValueError(
                "知识库目录不存在，请核对 --vault 路径，或先用 jarvis --vault 目录 serve 创建"
            )
        if args.config:
            print(connections.registration(args.config, e.store.root, args.access, args.embeddings))
            return
        return serve_mcp(e.store.root, args.embeddings, access=args.access, agent=args.agent)
    if args.command in {"capture", "correct"}:
        from pydantic import ValidationError

        from .capture import Memory, Text, capture, correct

        raw = sys.stdin.buffer.read(512001)
        if len(raw) > 512000:
            raise ValueError("输入过长，请仅提交必要的摘要")
        try:
            if args.command == "capture":
                return capture(
                    e.store, args.agent, Memory.model_validate_json(raw), confirmed=args.confirmed
                )
            return correct(e.store, args.agent, args.id, args.expected, Text.model_validate_json(raw))
        except ValidationError as exc:
            fields = ", ".join(
                ".".join(map(str, e["loc"])) or "JSON"
                for e in exc.errors(include_input=False)[:4]
                if e["type"] != "extra_forbidden"
            )
            raise ValueError("无效的助手记录，请检查字段及日期 " + fields) from None
    if args.command == "context":
        from .memory import context

        if not e.store.root.is_dir():
            raise ValueError("知识库目录不存在")
        index = SemanticIndex(args.embeddings) if args.embeddings else None
        return context(
            e, args.query, scope=args.scope, project=args.project, limit=args.limit, index=index
        )
    if args.command == "evaluate":
        from .passages import Evaluation, evaluate

        if args.file.stat().st_size > 100_000:
            raise ValueError("评测文件过大")
        try:
            data = Evaluation.model_validate_json(args.file.read_bytes())
        except ValueError:
            raise ValueError("请提供 1 至 20 组 scope、query、expected") from None
        return evaluate(e, data, SemanticIndex(args.embeddings) if args.embeddings else None)
    if args.command == "timeline":
        from .timeline import timeline

        if not 1 <= args.limit <= 500:
            raise ValueError("请指定 1 到 500 条记录")
        data = timeline(e.store)
        data["events"] = [
            x
            for x in data["events"]
            if (not args.scope or x["scope"] == args.scope)
            and (not args.decisions or x["type"] == "decision")
        ][: args.limit]
        return data
    if args.command == "growth":
        from .growth import report

        return report(e, args.days, args.scope)
    if args.command in {"today", "profile"}:
        from . import journal

        if args.command == "today":
            data = journal.daily(e.store)
            keys = ("created", "recent", "queue", "reviewed")
        else:
            from .memory import available

            data = journal.profile(available(e))
            keys = ("facts", "preferences", "profiles")
        ids = {uid for key in keys for uid in data[key]}
        data["titles"] = {n["id"]: n["title"] for n in e.store.all() if n["id"] in ids}
        return data
    if args.command == "inspect":
        from . import inspection

        index = SemanticIndex(args.embeddings) if args.embeddings else None
        return inspection.scan(e, args.scope, args.days, index)
    if args.command == "govern":
        from . import governance

        if args.undo:
            if args.scope:
                raise ValueError("撤销按批次执行，请勿指定范围")
            return governance.undo(e, args.undo)
        result = governance.summary(e, args.scope)
        if args.apply:
            return governance.execute(e, result["token"], scope=args.scope, actor="cli")
        return result
    if args.command == "review":
        snap = e.snapshot()
        return {k: snap[k] for k in ("issues", "waiting", "warnings")}
    if args.command == "recall":
        notes = [n for n in e.store.all() if visible(n) and (not args.scope or n["scope"] == args.scope)]
        by_id = {n["id"]: n for n in notes}
        index = SemanticIndex(args.embeddings) if args.embeddings else None
        result = find(notes, args.query, index, args.limit)
        if result["warning"]:
            print(result["warning"], file=sys.stderr)
        exact = [brief(by_id[i]) for i in result["exact"]]
        return (
            exact
            + [
                dict(brief(by_id[h["id"]]), match="semantic", excerpt=h["excerpt"])
                for h in result["related"]
            ]
        )[: args.limit]
    if args.command == "read":
        return detail(e.store.get(args.id))
    if args.command == "update":
        return detail(e.edit(args.id, args.expected, {"body": args.body}))
    if args.command == "remember":
        n, action = e.capture(
            args.title,
            args.body,
            tags=args.tag,
            scope=args.scope,
            fact=args.fact,
            personal=args.personal,
            expected=args.expected,
        )
    else:
        if not args.file.is_file() or args.file.stat().st_size > MAX_BYTES:
            raise ValueError("请提供 20 MiB 以内的文件")
        n, action = e.ingest(args.file.name, args.file.read_bytes(), ocr=args.ocr, article=args.article)
    return dict(brief(n), action=action)


def main():
    args = parser().parse_args()
    try:
        result = run(args)
    except (OSError, KeyError, ValueError) as exc:
        sys.exit(f"Jarvis · {exc}")
    if result is not None:
        print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
