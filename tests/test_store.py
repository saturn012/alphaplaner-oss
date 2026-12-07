import json
import threading

import pytest

from alphaplaner.store import (StateConflictError, StateLoadError, atomic_write, backup_copies, load_state_file,
                               mutate_state_file)


def add(key):
    def mutation(state):
        state.setdefault('items', []).append(key)
        return state
    return mutation


def test_revision_and_audit(tmp_path):
    path = tmp_path / 'state.json'
    state = mutate_state_file(path, add('a'), operation='test', actor='owner')
    assert state['state_revision'] == 1 and state['audit_log'][-1]['actor'] == 'owner'
    with pytest.raises(StateConflictError):
        mutate_state_file(path, add('b'), expected_revision=0)
    assert mutate_state_file(path, add('b'), expected_revision=1)['state_revision'] == 2


def test_noop_does_not_bump_revision(tmp_path):
    path = tmp_path / 'state.json'
    mutate_state_file(path, add('a'))
    assert mutate_state_file(path, lambda state: state)['state_revision'] == 1


def test_corrupt_file_is_never_replaced(tmp_path):
    path = tmp_path / 'state.json'
    path.write_text('{broken')
    with pytest.raises(StateLoadError):
        load_state_file(path)
    with pytest.raises(StateLoadError):
        mutate_state_file(path, add('a'))
    assert path.read_text() == '{broken'


def test_backup_is_written_before_overwrite(tmp_path):
    path = tmp_path / 'state.json'
    atomic_write(path, {'v': 1})
    atomic_write(path, {'v': 2})
    copies = backup_copies(path)
    assert len(copies) == 1 and json.loads(copies[0].read_text()) == {'v': 1}
    assert oct(path.stat().st_mode)[-3:] == '600'


def test_parallel_writers_do_not_lose_updates(tmp_path):
    path = tmp_path / 'state.json'
    threads = [threading.Thread(target=mutate_state_file, args=(path, add(index))) for index in range(20)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    state = load_state_file(path)
    assert sorted(state['items']) == list(range(20)) and state['state_revision'] == 20
