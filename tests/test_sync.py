from datetime import datetime, timezone

from adguard_sync.config import SyncState
from adguard_sync.sync import (
    CONFLICT,
    IN_SYNC,
    PULL,
    PUSH,
    decide_action,
    make_backup_name,
    parse_backup_time,
)


def test_backup_name_round_trip():
    now = datetime(2026, 7, 30, 12, 34, 56, tzinfo=timezone.utc)
    name = make_backup_name("macos", now)
    assert name == "adguard-macos-20260730-123456.zip"
    assert parse_backup_time(name) == now.timestamp()


def test_parse_rejects_other_names():
    assert parse_backup_time("random.zip") is None
    assert parse_backup_time("adguard-macos-2026.zip") is None
    assert parse_backup_time("pre-restore-20260730-123456.zip") is None


def test_first_backup_pushes():
    assert decide_action(1000.0, None, SyncState()) == PUSH


def test_empty_local_pulls():
    assert decide_action(None, 1000.0, SyncState()) == PULL


def test_nothing_anywhere_is_in_sync():
    assert decide_action(None, None, SyncState()) == IN_SYNC


def test_first_sync_with_both_sides_is_conflict():
    # 처음 동기화하는 기기에서 로컬/원격 모두 데이터가 있으면 방향을 추측하지 않는다
    assert decide_action(1000.0, 2000.0, SyncState()) == CONFLICT


def _synced_state(local=1000.0, remote=1000.0):
    return SyncState(
        last_backup_name="adguard-macos-20260101-000000.zip",
        last_local_mtime=local,
        last_remote_time=remote,
    )


def test_local_change_pushes():
    assert decide_action(1500.0, 1000.0, _synced_state()) == PUSH


def test_remote_change_pulls():
    assert decide_action(1000.0, 1500.0, _synced_state()) == PULL


def test_no_change_is_in_sync():
    assert decide_action(1000.0, 1000.0, _synced_state()) == IN_SYNC


def test_both_changed_is_conflict():
    assert decide_action(1500.0, 1500.0, _synced_state()) == CONFLICT


def test_margin_absorbs_clock_skew():
    # 1초 차이는 시계 오차로 보고 변경으로 치지 않는다
    assert decide_action(1001.0, 1000.0, _synced_state(), margin=2.0) == IN_SYNC
