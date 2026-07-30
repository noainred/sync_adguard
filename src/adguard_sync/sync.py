"""백업 이름 규칙과 push/pull 판정 로직 (순수 함수 위주)."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Optional

from .config import SyncState

BACKUP_NAME_RE = re.compile(
    r"^adguard-(?P<platform>[a-z]+)-(?P<ts>\d{8}-\d{6})\.zip$"
)
TS_FORMAT = "%Y%m%d-%H%M%S"

# 판정 결과
PUSH = "push"          # 로컬 → Drive 백업
PULL = "pull"          # Drive → 로컬 복원
IN_SYNC = "in-sync"    # 변경 없음
CONFLICT = "conflict"  # 양쪽 모두 변경 → 사용자가 선택해야 함


def make_backup_name(platform: str, now: Optional[datetime] = None) -> str:
    """백업 파일 이름. 타임스탬프는 UTC 기준 (기기 간 시간대 차이 방지)."""
    now = now or datetime.now(timezone.utc)
    return f"adguard-{platform}-{now.astimezone(timezone.utc).strftime(TS_FORMAT)}.zip"


def parse_backup_time(name: str) -> Optional[float]:
    """백업 이름에서 UTC epoch 타임스탬프를 추출. 형식이 다르면 None."""
    match = BACKUP_NAME_RE.match(name)
    if not match:
        return None
    dt = datetime.strptime(match.group("ts"), TS_FORMAT).replace(tzinfo=timezone.utc)
    return dt.timestamp()


def decide_action(
    local_mtime: Optional[float],
    remote_time: Optional[float],
    state: SyncState,
    margin: float = 2.0,
) -> str:
    """로컬/원격 변경 여부를 비교해 동기화 방향을 결정한다.

    - local_mtime: 로컬 설정 디렉터리의 최신 파일 mtime (없으면 None)
    - remote_time: Drive의 최신 백업 타임스탬프 (없으면 None)
    - state: 이 기기에서 마지막으로 동기화한 시점 기록
    """
    if remote_time is None:
        if local_mtime is None:
            return IN_SYNC  # 양쪽 다 아무것도 없음
        return PUSH

    if local_mtime is None:
        return PULL

    never_synced = state.last_remote_time is None or state.last_local_mtime is None
    if never_synced:
        # 첫 동기화인데 양쪽 모두 데이터가 있으면 방향을 추측하지 않는다
        return CONFLICT

    local_changed = local_mtime > state.last_local_mtime + margin
    remote_changed = remote_time > state.last_remote_time + margin

    if local_changed and remote_changed:
        return CONFLICT
    if local_changed:
        return PUSH
    if remote_changed:
        return PULL
    return IN_SYNC
