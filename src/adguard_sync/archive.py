"""설정 디렉터리 zip 백업 생성/복원."""

from __future__ import annotations

import fnmatch
import os
import zipfile
from pathlib import Path
from typing import Iterable, List, Optional, Tuple


def _is_excluded(rel_posix: str, exclude: Iterable[str]) -> bool:
    return any(fnmatch.fnmatch(rel_posix, pattern) for pattern in exclude)


def create_backup_zip(
    settings_dir: Path, dest_zip: Path, exclude: Iterable[str] = ()
) -> Tuple[int, List[str]]:
    """settings_dir 전체를 dest_zip으로 압축한다.

    잠겨 있거나 읽을 수 없는 파일은 건너뛰고 목록으로 돌려준다
    (AdGuard 실행 중에는 일부 DB 파일이 잠길 수 있다).
    반환: (압축된 파일 수, 건너뛴 상대 경로 목록)
    """
    settings_dir = Path(settings_dir)
    if not settings_dir.is_dir():
        raise FileNotFoundError(f"설정 디렉터리가 없습니다: {settings_dir}")

    dest_zip.parent.mkdir(parents=True, exist_ok=True)
    added = 0
    skipped: List[str] = []
    with zipfile.ZipFile(dest_zip, "w", zipfile.ZIP_DEFLATED) as zf:
        for root, _dirs, files in os.walk(settings_dir):
            for name in files:
                full = Path(root) / name
                rel = full.relative_to(settings_dir).as_posix()
                if _is_excluded(rel, exclude):
                    continue
                try:
                    zf.write(full, rel)
                    added += 1
                except (PermissionError, OSError):
                    skipped.append(rel)
    return added, skipped


def extract_backup_zip(zip_path: Path, settings_dir: Path) -> int:
    """백업 zip을 settings_dir 위에 풀어놓는다. 풀린 파일 수를 반환."""
    settings_dir = Path(settings_dir)
    settings_dir.mkdir(parents=True, exist_ok=True)
    base = settings_dir.resolve()
    with zipfile.ZipFile(zip_path) as zf:
        members = zf.infolist()
        for member in members:
            target = (base / member.filename).resolve()
            if not (target == base or target.is_relative_to(base)):
                raise ValueError(f"아카이브에 안전하지 않은 경로가 있습니다: {member.filename}")
        zf.extractall(base)
    return sum(1 for m in members if not m.is_dir())


def dir_latest_mtime(settings_dir: Path) -> Optional[float]:
    """디렉터리 안 파일들의 가장 최근 수정 시각(epoch). 파일이 없으면 None."""
    settings_dir = Path(settings_dir)
    if not settings_dir.is_dir():
        return None
    latest: Optional[float] = None
    for root, _dirs, files in os.walk(settings_dir):
        for name in files:
            try:
                mtime = (Path(root) / name).stat().st_mtime
            except OSError:
                continue
            if latest is None or mtime > latest:
                latest = mtime
    return latest
