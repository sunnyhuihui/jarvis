"""User-started organization with a per-vault lease and durable batch checkpoints."""

import fcntl
import threading
from hashlib import sha256
from typing import Literal
from uuid import uuid4

from pydantic import Field, ValidationError

from . import governance, materials, organize
from .clients import ClientError
from .materials import Input, Plan, Start
from .store import Conflict, _atomic_write, _now

State = Literal["running", "pausing", "paused", "failed", "changed", "done"]
_ACTIVE = ("running", "pausing")
_INTERRUPTED = "服务已中断。已保存完成的批次，继续时将重新核对资料。"


class Job(Input):
    id: str = Field(pattern="^[a-f0-9]{32}$")
    plan: Plan
    created: str
    updated: str
    state: State = "running"
    notice: str = ""
    total: int
    calls: int
    progress: int = 0
    read: int = 0
    duplicates: int = 0
    saved: dict[str, str] = Field(default_factory=dict)
    filed: int = 0
    batch: str = ""


class History(Input):
    jobs: list[Job] = Field(default_factory=list)


class Command(Input):
    action: Literal["pause", "resume", "forget"]
    allow_send: bool = False


class Tasks:
    def __init__(self, engine, models, clients):
        self.engine = engine
        self.clients = clients
        self.path = models.path.parent.parent / "tasks" / (models.account + ".json")
        self.lock = threading.RLock()
        self.current = None
        self.thread = None
        self.closing = False

    def _lease(self):
        path = self.path.with_suffix(".lock")
        if path.is_symlink() or path.resolve().is_relative_to(self.engine.store.root):
            raise ValueError("任务记录应位于知识库外")
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        stream = path.open("a")
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            stream.close()
            raise Conflict("已有整理任务在运行，请等当前批次完成") from None
        return stream

    def _load(self):
        path = self.path
        if path.is_symlink() or path.resolve().is_relative_to(self.engine.store.root):
            raise ValueError("请将任务记录放在知识库外")
        if not path.exists():
            return History(), None
        if not path.is_file() or path.stat().st_size > 16 * 1024**2:
            raise ValueError("整理任务文件异常")
        raw = path.read_bytes()
        try:
            history = History.model_validate_json(raw)
        except ValidationError:
            raise ValueError("本机任务记录损坏，未尝试继续或覆盖") from None
        return history, sha256(raw).hexdigest()

    def _save(self, history, version):
        raw = history.model_dump_json().encode()
        if len(raw) > 16 * 1024**2:
            raise ValueError("任务记录过多，请移除历史任务后重试")
        _atomic_write(self.path, raw, expected=version)

    def _checkpoint(self, job):
        job.updated = _now()
        history, version = self._load()
        history.jobs = [job] + [j for j in history.jobs if j.id != job.id][:99]
        self._save(history, version)

    def history(self):
        with self.lock:
            history, _ = self._load()
            if self.current is None and any(j.state in _ACTIVE for j in history.jobs):
                # No process holds this vault's lease: the previous app exited.
                try:
                    with self._lease():
                        self._recover(history)
                except Conflict:
                    pass
            return history

    @staticmethod
    def _recover(history):
        for job in history.jobs:
            if job.state in _ACTIVE:
                job.state = "paused"
                job.notice = _INTERRUPTED

    def start(self, data: Start):
        if not data.allow_send:
            raise ValueError("请先确认此次发送范围与所选模型")
        plan = Plan(**data.model_dump(exclude={"allow_send"}))
        return self._launch(plan=plan)

    def command(self, uid, command: Command):
        with self.lock:
            if command.action == "pause":
                if not self.current or self.current.id != uid:
                    raise Conflict("该任务未在本服务中运行")
                self._pause()
                return self.current.model_copy(deep=True)
            if command.action == "forget":
                with self._lease():
                    history, version = self._load()
                    self._recover(history)
                    item = next((j for j in history.jobs if j.id == uid), None)
                    if not item:
                        raise KeyError(uid)
                    history.jobs.remove(item)
                    self._save(history, version)
                    return item
            if not command.allow_send:
                raise ValueError("继续调用需要再次确认发送")
            return self._launch(uid=uid)

    def _launch(self, *, plan=None, uid=None):
        with self.lock:
            if self.closing or self.current:
                raise Conflict("已有任务运行或服务即将关闭")
            lease = self._lease()
            try:
                history, _ = self._load()
                self._recover(history)
                if uid:
                    job = next((j for j in history.jobs if j.id == uid), None)
                    if not job or job.state not in ("paused", "failed"):
                        raise Conflict("该任务不可继续，请刷新")
                    plan = job.plan
                    job.state, job.notice = "running", ""
                else:
                    if any(j.plan.token == plan.token for j in history.jobs):
                        raise Conflict("这次预览已提交，请查看任务进度")
                    job = None
                try:
                    view, batches = materials.prepare(self.engine, plan)
                    if job and (job.calls != len(batches) or job.total != view["eligible"]):
                        raise Conflict("任务分批方式已改变，请重新预览")
                except Conflict:
                    if job:
                        job.state = "changed"
                        job.notice = "预览已失效，未重新发送资料。请核对变化后重新创建任务。"
                        self._checkpoint(job)
                    raise
                if not batches:
                    raise ValueError("本次无适合发送的资料")
                if job is None:
                    job = Job(
                        id=uuid4().hex,
                        plan=plan,
                        created=_now(),
                        updated=_now(),
                        total=view["eligible"],
                        calls=len(batches),
                    )
                self._checkpoint(job)
                self.current = job
                self.thread = threading.Thread(
                    target=self._run, args=(job, lease), daemon=True, name="jarvis-organize"
                )
                result = job.model_copy(deep=True)
                self.thread.start()
                return result
            except BaseException:
                lease.close()
                self.current = None
                raise

    def _pause(self):
        self.current.state = "pausing"
        self.current.notice = "将完成正在处理的批次，之后不再调用模型。"
        self._checkpoint(self.current)

    def close(self):
        with self.lock:
            self.closing = True
            if self.current:
                self._pause()

    def _run(self, job, lease):
        plan = job.plan
        failure = ""
        changed = False
        try:
            while job.progress < job.calls:
                _, batches = materials.prepare(self.engine, plan)
                batch = batches[job.progress]
                with self.lock:
                    if job.state == "pausing":
                        break
                drafts = materials.suggest(self.clients, plan, batch)
                with self.lock, self.engine.store.transaction():
                    # Recheck after every remote call, including empty responses.
                    organize._selection(self.engine, plan.window, plan.snapshot)
                    for draft in drafts:
                        receipt = organize.save(
                            self.engine, plan.provider, plan.window, plan.snapshot, draft
                        )
                        uid = receipt["id"]
                        if receipt["action"] == "duplicate":
                            job.duplicates += int(uid not in job.saved)
                        else:
                            job.saved[uid] = receipt["sha256"]
                            self._checkpoint(job)
                    job.progress += 1
                    job.read += len(batch)
                    self._checkpoint(job)
            if job.progress == job.calls and plan.auto_file:
                result = governance.apply_new(
                    self.engine, job.saved, scope=plan.window.scope, actor=plan.provider
                )
                job.batch = result.get("id", "")
                job.filed = result["changed"]
        except Conflict:
            changed = True
            failure = "资料或任务记录已变化。保留已写入的建议，请重新预览后再整理。"
        except ClientError:
            failure = "助手未完成本批。请检查授权、模型与额度后继续。"
        except ValueError:
            failure = "输入或模型结果未通过校验，已停止。请检查资料或重试本批。"
        except Exception:  # noqa: BLE001 - isolate worker errors from private client payloads
            # Never log prompts, model output or provider exception bodies.
            failure = "整理中断。请检查本机服务、磁盘与助手连接后继续。"
        finally:
            with self.lock, lease:
                try:
                    if failure:
                        job.state = "changed" if changed else "failed"
                        job.notice = failure
                    elif job.progress == job.calls:
                        job.state, job.notice = "done", ""
                    else:
                        job.state, job.notice = "paused", "已暂停，可从下一批继续。"
                    self._checkpoint(job)
                finally:
                    self.current = None
