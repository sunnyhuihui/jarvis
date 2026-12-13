"""Local chat history is private to one vault and never becomes retrieval input."""

import json
import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime
from uuid import uuid4

from .store import Conflict


class Conversations:
    def __init__(self, models):
        self.root = models.root
        self.path = models.path.parent.parent / "chats" / (models.account + ".sqlite3")

    @contextmanager
    def _connect(self):
        path = self.path
        if path.is_symlink() or path.resolve().is_relative_to(self.root):
            raise ValueError("请将会话记录放在知识库外")
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        path.touch(mode=0o600, exist_ok=True)
        conn = sqlite3.connect(path)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                conn.execute("PRAGMA foreign_keys=ON")
                conn.execute("""CREATE TABLE IF NOT EXISTS conversations (
                    id TEXT PRIMARY KEY, title TEXT NOT NULL, updated TEXT NOT NULL, count INTEGER NOT NULL
                )""")
                conn.execute("""CREATE TABLE IF NOT EXISTS turns (
                    chat TEXT REFERENCES conversations(id) ON DELETE CASCADE, position INTEGER,
                    question TEXT NOT NULL, result TEXT NOT NULL, created TEXT NOT NULL,
                    PRIMARY KEY (chat, position)
                )""")
                yield conn
        finally:
            conn.close()

    def summaries(self):
        with self._connect() as db:
            return [dict(row) for row in db.execute("SELECT * FROM conversations ORDER BY updated DESC")]

    def read(self, uid):
        with self._connect() as db:
            db.execute("BEGIN")
            summary = db.execute("SELECT * FROM conversations WHERE id=?", (uid,)).fetchone()
            if not summary:
                raise KeyError(uid)
            rows = db.execute("SELECT * FROM turns WHERE chat=? ORDER BY position", (uid,))
            turns = [
                {
                    "question": row["question"],
                    "result": json.loads(row["result"]),
                    "created": row["created"],
                }
                for row in rows
            ]
        return {**summary, "turns": turns}

    def previous(self, uid, count):
        if uid is None and not count:
            return ""
        with self._connect() as db:
            row = db.execute(
                """SELECT question FROM turns JOIN conversations ON chat=id AND position=count
                   WHERE id=? AND count=?""",
                (uid, count),
            ).fetchone()
            if not row:
                raise Conflict("会话已更改，请重新打开后再提问")
            return row["question"]

    def append(self, uid, count, question, result):
        now = datetime.now(UTC).isoformat()
        with self._connect() as db:
            if uid:
                updated = db.execute(
                    "UPDATE conversations SET count=count+1, updated=? WHERE id=? AND count=?",
                    (now, uid, count),
                )
                if not updated.rowcount:
                    raise Conflict("会话已更改，本轮未保存")
            else:
                uid = uuid4().hex
                db.execute("INSERT INTO conversations VALUES (?, ?, ?, 1)", (uid, question[:64], now))
            db.execute(
                "INSERT INTO turns VALUES (?, ?, ?, ?, ?)",
                (uid, count + 1, question, json.dumps(result, ensure_ascii=False), now),
            )
        return uid

    def rename(self, uid, title):
        with self._connect() as db:
            if not db.execute("UPDATE conversations SET title=? WHERE id=?", (title, uid)).rowcount:
                raise KeyError(uid)

    def delete(self, uid, count):
        with self._connect() as db:
            if not db.execute("DELETE FROM conversations WHERE id=? AND count=?", (uid, count)).rowcount:
                raise Conflict("会话已更改，请刷新后再删除")
