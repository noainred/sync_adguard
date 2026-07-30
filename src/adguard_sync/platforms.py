"""플랫폼(맥/윈도우) 감지, AdGuard 설정 경로 탐색, 앱 중지/시작."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import List, Optional

MACOS = "macos"
WINDOWS = "windows"
LINUX = "linux"


def current_platform() -> str:
    if sys.platform == "darwin":
        return MACOS
    if sys.platform == "win32":
        return WINDOWS
    return LINUX


def settings_dir_candidates(platform: Optional[str] = None) -> List[Path]:
    """플랫폼별 AdGuard 설정 디렉터리 후보 (설치 버전에 따라 다를 수 있음)."""
    platform = platform or current_platform()
    home = Path.home()
    if platform == MACOS:
        return [
            home / "Library" / "Group Containers" / "TC3Q7MAJXF.com.adguard.mac",
            home / "Library" / "Application Support" / "com.adguard.mac.adguard",
            home / "Library" / "Application Support" / "AdGuard",
        ]
    if platform == WINDOWS:
        program_data = Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData"))
        return [
            program_data / "Adguard",
            program_data / "AdGuard",
        ]
    # 리눅스에는 AdGuard 데스크톱 앱이 없다 (개발/테스트 용도)
    return [home / ".config" / "adguard"]


def detect_settings_dir(platform: Optional[str] = None) -> Optional[Path]:
    """존재하는 첫 번째 후보 경로를 반환. 없으면 None."""
    for candidate in settings_dir_candidates(platform):
        if candidate.is_dir():
            return candidate
    return None


def _run_quiet(cmd: List[str]) -> bool:
    try:
        result = subprocess.run(
            cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60
        )
        return result.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def stop_adguard() -> bool:
    """AdGuard 앱/서비스를 최대한 정중하게 종료한다 (best effort)."""
    platform = current_platform()
    if platform == MACOS:
        return _run_quiet(["osascript", "-e", 'quit app "AdGuard"'])
    if platform == WINDOWS:
        # 서비스 중지에는 관리자 권한이 필요하다
        ok = _run_quiet(["net", "stop", "AdguardSvc"])
        _run_quiet(["taskkill", "/IM", "Adguard.exe", "/F"])
        return ok
    return False


def start_adguard() -> bool:
    platform = current_platform()
    if platform == MACOS:
        return _run_quiet(["open", "-a", "AdGuard"])
    if platform == WINDOWS:
        ok = _run_quiet(["net", "start", "AdguardSvc"])
        program_files = os.environ.get("PROGRAMFILES(X86)") or os.environ.get(
            "PROGRAMFILES", r"C:\Program Files"
        )
        exe = Path(program_files) / "Adguard" / "Adguard.exe"
        if exe.exists():
            try:
                subprocess.Popen([str(exe)])
            except OSError:
                pass
        return ok
    return False
