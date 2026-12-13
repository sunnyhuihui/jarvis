"""Read-only event history reconstructed from Markdown and saved revisions."""

from os.path import commonprefix

import yaml

from .journal import _stamp
from .store import LAYERS, REVISIONS, Store


def _history(store, uid, warnings):
    # Store.history() revalidates an arbitrary caller-supplied ID via a full scan.
    # These IDs were just validated in one scan, so only read their own revisions.
    versions = []
    try:
        folder = store._path(REVISIONS / uid)
        paths = sorted(folder.glob("*.md"))
    except (OSError, ValueError):
        warnings.append(f"{uid} 的历史目录不可用")
        return []
    for path in paths:
        try:
            with store._lock:
                old = store._read(store._path(path.relative_to(store.root)))
            if (
                not old
                or old["id"] == uid
                or old.get("original_id") != uid
                or old["status"] != "superseded"
            ):
                raise ValueError
            when = _stamp(old.get("recorded_at")) or _stamp(old["modified"])
            if not when:
                raise ValueError
            # Older snapshots do not tell us whether the note was active at the time.
            old["status"] = old.get("original_status", "unknown")
            versions.append((when, old))
        except (ValueError, OSError, TypeError, RecursionError, yaml.YAMLError):
            warnings.append(f"{uid} 有一份历史版本无法核对，已跳过")
    return [old for _, old in sorted(versions, key=lambda item: item[0])]


def _known(note):
    return (
        note["status"] in ("active", "archived", "unknown")
        and not (note["status"] == "archived" and note.get("before_archive") == "needs-review")
        and not (note.get("capture_mode") == "suggested" and not note.get("reviewed_at"))
        and note["type"] not in ("index", "source")
    )


def _action(note, previous):
    if note["status"] == "archived" and (not previous or previous["status"] != "archived"):
        return "archived"
    if previous:
        if previous["status"] == "needs-review":
            return "confirmed"
        if previous["status"] == "archived" and note["status"] == "active":
            return "restored"
        if previous["body"] == note["body"] and previous["title"] == note["title"]:
            return "metadata"
        if note.get("fact_key") and previous["body"] != note["body"]:
            return "corrected"
    elif _stamp(note["modified"]) == _stamp(note["created"]):
        return "created"
    return "updated"


def _agent(note):
    if note.get("last_editor") in ("jarvis", "codex", "workbuddy", "claude", "other"):
        return note["last_editor"]
    agent = note.get("agent")
    if agent in ("codex", "workbuddy", "claude", "other"):
        return agent
    return "jarvis" if "user:jarvis" in note["sources"] else "unknown"


def _evidence(note, at, offset):
    start = max(0, offset - 80)
    body = note["body"]
    return {
        "version": note["id"],
        "at": at.isoformat(),
        "title": note["title"],
        "status": note["status"],
        "evidence": note["evidence"],
        "as_of": str(note.get("as_of") or "")[:100],
        "agent": _agent(note),
        "sources": [s[:240] for s in note["sources"][-4:]],
        "excerpt": body[start : start + 256],
        "truncated": start > 0 or len(body) > 256,
    }


def _events(note, history, warnings):
    base = {"id": note["id"], "sha256": note["sha256"]}
    created = _stamp(note["created"])
    previous = None
    for version in [*history, note]:
        at = _stamp(version["modified"])
        if not at:
            warnings.append(f"{note['id']} 的版本缺少有效修改时间，已跳过")
        elif _known(version):
            labels = {
                **base,
                "type": version["type"],
                "tags": version["tags"],
                "scope": version["scope"],
            }
            if previous is None and created and created < at:
                # A creation timestamp alone gives no evidence of the original text.
                yield {
                    **labels,
                    "version": None,
                    "at": created.isoformat(),
                    "title": version["title"],
                    "status": "unknown",
                    "evidence": "",
                    "as_of": "",
                    "agent": "unknown",
                    "sources": [],
                    "excerpt": "",
                    "truncated": False,
                    "action": "created",
                    "before": None,
                }

            before, offset = None, 0
            if previous and _known(previous) and (prior := _stamp(previous["modified"])):
                if previous["body"] != version["body"]:
                    offset = len(commonprefix([previous["body"], version["body"]]))
                before = _evidence(previous, prior, offset)
            yield {
                **labels,
                **_evidence(version, at, offset),
                "action": _action(version, previous),
                "before": before,
            }
        previous = version


def timeline(store: Store) -> dict:
    """Show recorded changes only. Never write a lock, index or activity file."""
    notes = store.all()
    warnings = list(store.warnings)
    events = []
    for note in notes:
        if note["path"].split("/", 1)[0] not in LAYERS or not _known(note):
            continue
        history = _history(store, note["id"], warnings)
        events.extend(_events(note, history, warnings))
    # Use parsed timestamps so a whole second precedes its fractional seconds.
    events.reverse()
    events.sort(key=lambda event: _stamp(event["at"]), reverse=True)
    return {"events": events, "warnings": warnings}
