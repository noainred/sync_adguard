"""adguard-sync 명령줄 인터페이스."""

from __future__ import annotations

import argparse
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from typing import List, Optional

from . import __version__
from .archive import create_backup_zip, dir_latest_mtime, extract_backup_zip
from .config import Config, SyncState
from .platforms import (
    current_platform,
    detect_settings_dir,
    settings_dir_candidates,
    start_adguard,
    stop_adguard,
)
from .sync import (
    CONFLICT,
    IN_SYNC,
    PULL,
    PUSH,
    decide_action,
    make_backup_name,
    parse_backup_time,
)

BACKUPS_FOLDER = "backups"
SHARED_FOLDER = "shared"
SAFETY_KEEP = 3


def _fmt_time(epoch: Optional[float]) -> str:
    if epoch is None:
        return "-"
    return datetime.fromtimestamp(epoch).strftime("%Y-%m-%d %H:%M:%S")


def _fmt_size(size) -> str:
    try:
        n = float(size)
    except (TypeError, ValueError):
        return "-"
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.1f}{unit}" if unit != "B" else f"{int(n)}B"
        n /= 1024
    return "-"


def _confirm(message: str, assume_yes: bool) -> bool:
    if assume_yes:
        return True
    try:
        answer = input(f"{message} [y/N] ").strip().lower()
    except EOFError:
        return False
    return answer in ("y", "yes")


def _resolve_settings_dir(config: Config, override: Optional[str]) -> Path:
    if override:
        return Path(override).expanduser()
    if config.settings_dir:
        return Path(config.settings_dir).expanduser()
    detected = detect_settings_dir()
    if detected:
        return detected
    candidates = "\n".join(f"  - {p}" for p in settings_dir_candidates())
    raise SystemExit(
        "AdGuard 설정 디렉터리를 찾지 못했습니다. 다음 후보를 확인했습니다:\n"
        f"{candidates}\n"
        "AdGuard가 설치되어 있다면 `adguard-sync init --settings-dir <경로>`로 직접 지정하세요."
    )


def _drive_client(config: Config):
    from .drive import DriveClient

    return DriveClient(config)


def _platform_backups_folder(drive, config: Config, platform: str) -> str:
    return drive.ensure_folder_path([config.drive_folder, BACKUPS_FOLDER, platform])


def _latest_backup(files: List[dict]) -> Optional[dict]:
    """이름 규칙에 맞는 파일 중 가장 최신 백업."""
    valid = [f for f in files if parse_backup_time(f["name"]) is not None]
    return valid[0] if valid else None  # list_files가 이름 내림차순 정렬


def _prune_backups(drive, files: List[dict], keep: int) -> int:
    valid = [f for f in files if parse_backup_time(f["name"]) is not None]
    removed = 0
    for f in valid[keep:]:
        drive.delete_file(f["id"])
        removed += 1
    return removed


def _safety_snapshot(config: Config, settings_dir: Path) -> Optional[Path]:
    """복원 전에 현재 설정을 로컬에 따로 백업해 둔다."""
    if dir_latest_mtime(settings_dir) is None:
        return None
    config.safety_dir.mkdir(parents=True, exist_ok=True)
    name = f"pre-restore-{datetime.now().strftime('%Y%m%d-%H%M%S')}.zip"
    dest = config.safety_dir / name
    create_backup_zip(settings_dir, dest, exclude=config.exclude)
    old = sorted(config.safety_dir.glob("pre-restore-*.zip"), reverse=True)
    for stale in old[SAFETY_KEEP:]:
        stale.unlink(missing_ok=True)
    return dest


def _record_state(config: Config, settings_dir: Path, backup_name: str) -> None:
    state = SyncState(
        last_backup_name=backup_name,
        last_local_mtime=dir_latest_mtime(settings_dir),
        last_remote_time=parse_backup_time(backup_name),
    )
    state.save(config.state_path)


# ---------- 명령 ----------


def cmd_init(args) -> int:
    config = Config.load()
    if args.settings_dir:
        path = Path(args.settings_dir).expanduser()
        if not path.is_dir():
            print(f"경고: 지정한 경로가 아직 존재하지 않습니다: {path}")
        config.settings_dir = str(path)
    if args.drive_folder:
        config.drive_folder = args.drive_folder
    if args.keep is not None:
        config.keep_versions = args.keep
    config.save()

    platform = current_platform()
    print(f"플랫폼: {platform}")
    print(f"설정 파일: {config.config_path}")
    try:
        settings_dir = _resolve_settings_dir(config, None)
        print(f"AdGuard 설정 디렉터리: {settings_dir}")
    except SystemExit as e:
        print(e)
    print(f"Google Drive 폴더: {config.drive_folder}")
    print(f"보관할 백업 개수: {config.keep_versions}")
    print()
    print("다음 단계:")
    print(f"  1. Google Cloud OAuth 클라이언트(credentials.json)를 "
          f"{config.resolved_credentials_file()} 에 두세요 (README 참고)")
    print("  2. `adguard-sync auth` 로 Google 계정에 로그인")
    print("  3. `adguard-sync backup` 으로 첫 백업")
    return 0


def cmd_auth(args) -> int:
    config = Config.load()
    drive = _drive_client(config)
    drive.authenticate(no_browser=args.no_browser)
    print("Google Drive 인증이 완료되었습니다.")
    print(f"토큰 저장 위치: {config.token_path}")
    return 0


def cmd_backup(args) -> int:
    config = Config.load()
    platform = current_platform()
    settings_dir = _resolve_settings_dir(config, args.settings_dir)
    drive = _drive_client(config)

    backup_name = make_backup_name(platform)
    with tempfile.TemporaryDirectory(prefix="adguard-sync-") as tmp:
        zip_path = Path(tmp) / backup_name
        print(f"백업 생성 중: {settings_dir}")
        added, skipped = create_backup_zip(settings_dir, zip_path, exclude=config.exclude)
        if added == 0:
            print("백업할 파일이 없습니다. 설정 디렉터리를 확인하세요.")
            return 1
        if skipped:
            print(f"주의: {len(skipped)}개 파일이 잠겨 있어 건너뛰었습니다 "
                  "(AdGuard 실행 중이면 정상일 수 있습니다):")
            for rel in skipped[:10]:
                print(f"  - {rel}")
            if len(skipped) > 10:
                print(f"  ... 외 {len(skipped) - 10}개")

        folder_id = _platform_backups_folder(drive, config, platform)
        print(f"Google Drive 업로드 중: {config.drive_folder}/{BACKUPS_FOLDER}/{platform}/{backup_name}")
        drive.upload_file(zip_path, folder_id, backup_name)

    removed = _prune_backups(drive, drive.list_files(folder_id), config.keep_versions)
    if removed:
        print(f"오래된 백업 {removed}개를 정리했습니다 (보관 개수: {config.keep_versions})")

    _record_state(config, settings_dir, backup_name)
    print(f"완료: {backup_name} ({added}개 파일)")
    return 0


def cmd_restore(args) -> int:
    config = Config.load()
    platform = current_platform()
    settings_dir = _resolve_settings_dir(config, args.settings_dir)
    drive = _drive_client(config)

    folder_id = _platform_backups_folder(drive, config, platform)
    files = drive.list_files(folder_id)
    valid = [f for f in files if parse_backup_time(f["name"]) is not None]

    if args.list:
        if not valid:
            print(f"{platform} 백업이 아직 없습니다.")
            return 0
        print(f"{platform} 백업 목록 (최신순):")
        for f in valid:
            ts = parse_backup_time(f["name"])
            print(f"  {f['name']}  ({_fmt_time(ts)}, {_fmt_size(f.get('size'))})")
        return 0

    if not valid:
        print(f"복원할 {platform} 백업이 없습니다. 다른 기기에서 먼저 `adguard-sync backup`을 실행하세요.")
        return 1

    if args.version:
        chosen = next((f for f in valid if f["name"] == args.version), None)
        if not chosen:
            print(f"해당 이름의 백업이 없습니다: {args.version}")
            print("`adguard-sync restore --list` 로 목록을 확인하세요.")
            return 1
    else:
        chosen = valid[0]

    ts = parse_backup_time(chosen["name"])
    if not _confirm(
        f"'{chosen['name']}' ({_fmt_time(ts)}) 백업을 {settings_dir} 에 복원할까요?\n"
        "현재 설정은 복원 전에 로컬 안전 백업으로 보관됩니다.",
        args.yes,
    ):
        print("복원을 취소했습니다.")
        return 1

    snapshot = _safety_snapshot(config, settings_dir)
    if snapshot:
        print(f"현재 설정을 안전 백업했습니다: {snapshot}")

    stopped = False
    if not args.no_stop:
        print("AdGuard 종료 시도 중...")
        stopped = stop_adguard()
        if not stopped:
            print("주의: AdGuard를 종료하지 못했습니다. (Windows에서는 관리자 권한이 필요합니다)")

    try:
        with tempfile.TemporaryDirectory(prefix="adguard-sync-") as tmp:
            zip_path = Path(tmp) / chosen["name"]
            print("다운로드 중...")
            drive.download_file(chosen["id"], zip_path)
            print("복원 중...")
            count = extract_backup_zip(zip_path, settings_dir)
    finally:
        if stopped:
            print("AdGuard 재시작 중...")
            start_adguard()

    _record_state(config, settings_dir, chosen["name"])
    print(f"완료: {count}개 파일을 복원했습니다.")
    print("AdGuard를 다시 시작해 설정이 적용됐는지 확인하세요.")
    return 0


def cmd_sync(args) -> int:
    config = Config.load()
    platform = current_platform()
    settings_dir = _resolve_settings_dir(config, args.settings_dir)
    drive = _drive_client(config)
    state = SyncState.load(config.state_path)

    folder_id = _platform_backups_folder(drive, config, platform)
    latest = _latest_backup(drive.list_files(folder_id))
    remote_time = parse_backup_time(latest["name"]) if latest else None
    local_mtime = dir_latest_mtime(settings_dir)

    action = decide_action(local_mtime, remote_time, state, margin=config.clock_margin_sec)
    if action == CONFLICT and args.prefer:
        action = PUSH if args.prefer == "local" else PULL

    print(f"로컬 최근 변경: {_fmt_time(local_mtime)}")
    print(f"원격 최신 백업: {latest['name'] if latest else '없음'} ({_fmt_time(remote_time)})")
    print(f"판정: {action}")

    if args.dry_run:
        return 0

    if action == IN_SYNC:
        print("이미 동기화되어 있습니다.")
        return 0
    if action == CONFLICT:
        print(
            "로컬과 원격이 모두 변경되어 방향을 자동으로 결정할 수 없습니다.\n"
            "  로컬 설정을 올리려면:   adguard-sync sync --prefer local\n"
            "  원격 백업을 받으려면:   adguard-sync sync --prefer remote"
        )
        return 1
    if action == PUSH:
        return cmd_backup(argparse.Namespace(settings_dir=args.settings_dir))
    # PULL
    return cmd_restore(
        argparse.Namespace(
            settings_dir=args.settings_dir,
            list=False,
            version=None,
            yes=args.yes,
            no_stop=False,
        )
    )


def cmd_status(args) -> int:
    config = Config.load()
    platform = current_platform()
    print(f"플랫폼: {platform}")
    print(f"설정 파일: {config.config_path} ({'있음' if config.config_path.exists() else '없음'})")

    try:
        settings_dir = _resolve_settings_dir(config, None)
        local_mtime = dir_latest_mtime(settings_dir)
        print(f"AdGuard 설정 디렉터리: {settings_dir}")
        print(f"로컬 최근 변경: {_fmt_time(local_mtime)}")
    except SystemExit:
        print("AdGuard 설정 디렉터리: 감지 실패 (init --settings-dir 로 지정)")

    drive = _drive_client(config)
    if not drive.is_authenticated():
        print("Google Drive: 미인증 (`adguard-sync auth` 필요)")
        return 0
    print("Google Drive: 인증됨")

    state = SyncState.load(config.state_path)
    print(f"마지막 동기화 백업: {state.last_backup_name or '-'}")

    folder_id = _platform_backups_folder(drive, config, platform)
    valid = [f for f in drive.list_files(folder_id) if parse_backup_time(f["name"]) is not None]
    print(f"{platform} 원격 백업: {len(valid)}개")
    for f in valid[:5]:
        print(f"  {f['name']}  ({_fmt_time(parse_backup_time(f['name']))}, {_fmt_size(f.get('size'))})")
    return 0


def cmd_share_put(args) -> int:
    config = Config.load()
    source = Path(args.file).expanduser()
    if not source.is_file():
        print(f"파일이 없습니다: {source}")
        return 1
    drive = _drive_client(config)
    folder_id = drive.ensure_folder_path([config.drive_folder, SHARED_FOLDER])
    drive.upload_file(source, folder_id, source.name)
    print(f"업로드 완료: {config.drive_folder}/{SHARED_FOLDER}/{source.name}")
    print("다른 기기에서 `adguard-sync share get` 으로 받은 뒤 AdGuard의 '설정 가져오기'로 적용하세요.")
    return 0


def cmd_share_get(args) -> int:
    config = Config.load()
    drive = _drive_client(config)
    folder_id = drive.ensure_folder_path([config.drive_folder, SHARED_FOLDER])
    files = drive.list_files(folder_id)
    if not files:
        print("공유된 파일이 없습니다. 다른 기기에서 `adguard-sync share put <파일>` 을 먼저 실행하세요.")
        return 1
    files.sort(key=lambda f: f.get("modifiedTime", ""), reverse=True)

    if args.name:
        chosen = next((f for f in files if f["name"] == args.name), None)
        if not chosen:
            print(f"해당 이름의 파일이 없습니다: {args.name}")
            return 1
    else:
        chosen = files[0]

    dest = Path(args.output).expanduser() if args.output else Path.cwd() / chosen["name"]
    if dest.is_dir():
        dest = dest / chosen["name"]
    drive.download_file(chosen["id"], dest)
    print(f"다운로드 완료: {dest}")
    print("AdGuard 설정 화면의 '설정 가져오기'에서 이 파일을 선택하세요.")
    return 0


def cmd_share_list(args) -> int:
    config = Config.load()
    drive = _drive_client(config)
    folder_id = drive.ensure_folder_path([config.drive_folder, SHARED_FOLDER])
    files = drive.list_files(folder_id)
    if not files:
        print("공유된 파일이 없습니다.")
        return 0
    files.sort(key=lambda f: f.get("modifiedTime", ""), reverse=True)
    print("공유 파일 목록 (최신순):")
    for f in files:
        print(f"  {f['name']}  ({f.get('modifiedTime', '-')}, {_fmt_size(f.get('size'))})")
    return 0


# ---------- 파서 ----------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="adguard-sync",
        description="Mac/Windows AdGuard 설정을 Google Drive로 백업하고 동기화합니다.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("init", help="초기 설정 (경로 감지, 옵션 저장)")
    p.add_argument("--settings-dir", help="AdGuard 설정 디렉터리 직접 지정")
    p.add_argument("--drive-folder", help="Google Drive 폴더 이름 (기본: 'AdGuard Sync')")
    p.add_argument("--keep", type=int, help="플랫폼별 보관할 백업 개수 (기본: 10)")
    p.set_defaults(func=cmd_init)

    p = sub.add_parser("auth", help="Google Drive OAuth 로그인")
    p.add_argument("--no-browser", action="store_true",
                   help="브라우저를 자동으로 열지 않고 URL만 출력")
    p.set_defaults(func=cmd_auth)

    p = sub.add_parser("backup", help="현재 설정을 zip으로 묶어 Drive에 업로드")
    p.add_argument("--settings-dir", help="AdGuard 설정 디렉터리 직접 지정")
    p.set_defaults(func=cmd_backup)

    p = sub.add_parser("restore", help="Drive 백업을 현재 기기에 복원")
    p.add_argument("--settings-dir", help="AdGuard 설정 디렉터리 직접 지정")
    p.add_argument("--list", action="store_true", help="백업 목록만 출력")
    p.add_argument("--version", dest="version", metavar="NAME", help="복원할 백업 파일 이름")
    p.add_argument("--yes", "-y", action="store_true", help="확인 없이 진행")
    p.add_argument("--no-stop", action="store_true", help="AdGuard 종료/재시작을 시도하지 않음")
    p.set_defaults(func=cmd_restore)

    p = sub.add_parser("sync", help="로컬/원격을 비교해 자동으로 백업 또는 복원")
    p.add_argument("--settings-dir", help="AdGuard 설정 디렉터리 직접 지정")
    p.add_argument("--dry-run", action="store_true", help="판정만 출력하고 실행하지 않음")
    p.add_argument("--prefer", choices=["local", "remote"],
                   help="충돌 시 우선할 쪽 (local=백업, remote=복원)")
    p.add_argument("--yes", "-y", action="store_true", help="확인 없이 진행")
    p.set_defaults(func=cmd_sync)

    p = sub.add_parser("status", help="현재 설정과 백업 상태 출력")
    p.set_defaults(func=cmd_status)

    p = sub.add_parser("share", help="플랫폼 간 공유용 AdGuard 내보내기 파일 주고받기")
    share_sub = p.add_subparsers(dest="share_command", required=True)

    sp = share_sub.add_parser("put", help="AdGuard '설정 내보내기' 파일을 Drive에 업로드")
    sp.add_argument("file", help="업로드할 파일 경로")
    sp.set_defaults(func=cmd_share_put)

    sp = share_sub.add_parser("get", help="공유된 파일 다운로드 (기본: 최신 파일)")
    sp.add_argument("name", nargs="?", help="다운로드할 파일 이름 (생략 시 최신)")
    sp.add_argument("--output", "-o", help="저장할 경로")
    sp.set_defaults(func=cmd_share_get)

    sp = share_sub.add_parser("list", help="공유 파일 목록 출력")
    sp.set_defaults(func=cmd_share_list)

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except KeyboardInterrupt:
        print("\n중단되었습니다.")
        return 130
    except FileNotFoundError as e:
        print(e)
        return 1
    except Exception as e:  # noqa: BLE001 - CLI 최상위에서 사용자에게 메시지로 전달
        from .drive import AuthRequired

        if isinstance(e, AuthRequired):
            print(e)
            return 1
        raise


if __name__ == "__main__":
    sys.exit(main())
