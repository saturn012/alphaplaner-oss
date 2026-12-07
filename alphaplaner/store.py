"""Fail-closed, atomic and revision-aware JSON state file.

* every write goes to a temporary file, is fsynced and then renamed over the
  state file, so a crash never leaves half a file behind;
* writers take an exclusive ``flock`` plus a thread lock, so the web server,
  the CLI and the MCP server can share one file;
* each write bumps ``state_revision`` and appends an ``audit_log`` record
  (who, what, when); a client may send ``If-Match: <revision>`` to fail on a
  stale view instead of overwriting someone else's change;
* a corrupt file is never replaced: the write fails and the file stays as is;
* a backup copy is written at most every ``BACKUP_MIN_INTERVAL`` seconds and
  only the newest ``BACKUP_KEEP`` copies are kept.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import tempfile
import threading
import time

BACKUP_MIN_INTERVAL = 600
BACKUP_KEEP = 50
AUDIT_KEEP = 2000


class StateLoadError(RuntimeError):
    pass


class StateConflictError(RuntimeError):
    pass


_LOCKS_GUARD = threading.Lock()
_LOCKS = {}


def _thread_lock(path):
    key = str(Path(path).resolve())
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(key, threading.RLock())


def load_state_file(path):
    target = Path(path)
    try:
        raw = target.read_bytes()
    except FileNotFoundError:
        return {}
    except OSError as error:
        raise StateLoadError('state cannot be read') from error
    try:
        value = json.loads(raw.decode('utf-8'))
    except (UnicodeError, ValueError) as error:
        raise StateLoadError('state is not valid UTF-8 JSON') from error
    if not isinstance(value, dict):
        raise StateLoadError('state root must be an object')
    return value


def backup_copies(path):
    target = Path(path)
    return sorted(target.parent.glob(f'{target.name}.backup-*'))


def _prune_backups(target, keep=BACKUP_KEEP):
    copies = backup_copies(target)
    for entry in copies[:-keep] if len(copies) > keep else []:
        try:
            entry.unlink()
        except OSError:
            pass


def _backup_is_fresh(target, min_interval):
    if not min_interval:
        return False
    stamps = []
    for entry in backup_copies(target):
        try:
            stamps.append(entry.stat().st_mtime)
        except OSError:
            continue
    return bool(stamps) and time.time() - max(stamps) < min_interval


def _write_backup(target, raw):
    backup = target.with_name(f'{target.name}.backup-{time.time_ns()}')
    descriptor = os.open(backup, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, 'wb') as handle:
        handle.write(raw)
        handle.flush()
        os.fsync(handle.fileno())
    return backup


def atomic_write(target, state, backup_min_interval=BACKUP_MIN_INTERVAL):
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        existing = target.read_bytes()
        try:
            parsed = json.loads(existing.decode('utf-8'))
        except (UnicodeError, ValueError) as error:
            raise StateLoadError('refusing to replace a corrupt state file') from error
        if not isinstance(parsed, dict):
            raise StateLoadError('refusing to replace a non-object state file')
        if not _backup_is_fresh(target, backup_min_interval):
            _write_backup(target, existing)
            _prune_backups(target)
    descriptor, temporary_name = tempfile.mkstemp(prefix=f'.{target.name}.', dir=str(target.parent))
    temporary = Path(temporary_name)
    try:
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, 'w', encoding='utf-8') as handle:
            json.dump(state, handle, ensure_ascii=False, indent=1)
            handle.write('\n')
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, target)
        directory = os.open(target.parent, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    except BaseException:
        try:
            temporary.unlink()
        except OSError:
            pass
        raise


def mutate_state_file(path, mutation, *, expected_revision=None, operation='mutation', actor='system',
                      request_id=''):
    """Apply ``mutation(state) -> state`` under a lock and write the result atomically."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    lock_path = target.with_name(f'.{target.name}.lock')
    with _thread_lock(target):
        lock_descriptor = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(lock_descriptor, fcntl.LOCK_EX)
            before = load_state_file(target)
            before_revision = before.get('state_revision', 0)
            if not isinstance(before_revision, int) or before_revision < 0:
                before_revision = 0
            if expected_revision is not None and expected_revision != before_revision:
                raise StateConflictError(f'expected revision {expected_revision}, current revision {before_revision}')
            after = mutation(deepcopy(before))
            if not isinstance(after, dict):
                raise ValueError('state mutation must return an object')
            if after == before:
                return deepcopy(before)
            after['state_revision'] = before_revision + 1
            audit = list(after.get('audit_log') or [])
            audit.append({'timestamp': datetime.now(timezone.utc).isoformat(timespec='seconds'),
                          'operation': str(operation), 'actor': str(actor), 'request_id': str(request_id),
                          'before_revision': before_revision, 'after_revision': before_revision + 1})
            after['audit_log'] = audit[-AUDIT_KEEP:]
            atomic_write(target, after)
            return deepcopy(after)
        finally:
            try:
                fcntl.flock(lock_descriptor, fcntl.LOCK_UN)
            finally:
                os.close(lock_descriptor)
