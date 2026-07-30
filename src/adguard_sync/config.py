"""설정 파일 및 상태 파일 관리."""

from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Optional

APP_NAME = "adguard-sync"


def app_config_dir() -> Path:
    """OS별 설정 디렉터리 (토큰, 상태, 안전 백업 저장 위치)."""
    override = os.environ.get("ADGUARD_SYNC_CONFIG_DIR")
    if override:
        return Path(override)
    if sys.platform == "win32":
        base = os.environ.get("APPDATA", str(Path.home() / "AppData" / "Roaming"))
        return Path(base) / APP_NAME
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_NAME
    return Path.home() / ".config" / APP_NAME


@dataclass
class Config:
    # AdGuard 설정 디렉터리. None이면 플랫폼별 기본 경로를 자동 감지한다.
    settings_dir: Optional[str] = None
    # Google Drive에 만들 최상위 폴더 이름
    drive_folder: str = "AdGuard Sync"
    # 플랫폼별로 보관할 백업 개수 (오래된 것부터 삭제)
    keep_versions: int = 10
    # Google OAuth 클라이언트 파일 경로 (없으면 <설정 디렉터리>/credentials.json)
    credentials_file: Optional[str] = None
    # 동기화 판정 시 허용할 시계 오차(초)
    clock_margin_sec: float = 2.0
    # 백업에서 제외할 경로 패턴 (fnmatch, 아카이브 내 상대 경로 기준)
    exclude: list = field(default_factory=lambda: ["*.log", "Logs/*", "logs/*", "*.tmp"])

    @property
    def config_dir(self) -> Path:
        return app_config_dir()

    @property
    def config_path(self) -> Path:
        return self.config_dir / "config.json"

    @property
    def token_path(self) -> Path:
        return self.config_dir / "token.json"

    @property
    def state_path(self) -> Path:
        return self.config_dir / "state.json"

    @property
    def safety_dir(self) -> Path:
        return self.config_dir / "safety-backups"

    def resolved_credentials_file(self) -> Path:
        if self.credentials_file:
            return Path(self.credentials_file).expanduser()
        return self.config_dir / "credentials.json"

    def save(self) -> None:
        self.config_dir.mkdir(parents=True, exist_ok=True)
        data = asdict(self)
        self.config_path.write_text(
            json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8"
        )

    @classmethod
    def load(cls) -> "Config":
        path = app_config_dir() / "config.json"
        if not path.exists():
            return cls()
        data = json.loads(path.read_text(encoding="utf-8"))
        known = {f for f in cls.__dataclass_fields__}  # type: ignore[attr-defined]
        return cls(**{k: v for k, v in data.items() if k in known})


@dataclass
class SyncState:
    """마지막 동기화 시점 기록. push/pull 판정에 사용된다."""

    last_backup_name: Optional[str] = None
    # 마지막 동기화 직후 로컬 설정 디렉터리의 최신 mtime (epoch)
    last_local_mtime: Optional[float] = None
    # 마지막으로 동기화한 원격 백업의 타임스탬프 (epoch)
    last_remote_time: Optional[float] = None

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> "SyncState":
        if not path.exists():
            return cls()
        data = json.loads(path.read_text(encoding="utf-8"))
        known = {f for f in cls.__dataclass_fields__}  # type: ignore[attr-defined]
        return cls(**{k: v for k, v in data.items() if k in known})
