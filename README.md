# adguard-sync

Mac과 Windows에 설치된 **AdGuard**(데스크톱 광고 차단 앱)의 설정을 **Google Drive**로 백업하고 기기 간에 동기화하는 CLI 도구입니다.

## 동작 방식

- `backup` — AdGuard 설정 폴더 전체를 zip으로 묶어 Google Drive에 업로드합니다. 백업은 버전별로 보관되며(기본 10개), 오래된 백업은 자동 정리됩니다.
- `restore` — Drive의 백업을 내려받아 복원합니다. 복원 전에 현재 설정을 로컬에 안전 백업해 두고, AdGuard 앱을 잠시 종료했다가 다시 시작합니다.
- `sync` — 로컬 설정과 Drive 백업의 변경 시각을 비교해 자동으로 백업(push) 또는 복원(pull)을 결정합니다. 양쪽이 모두 바뀐 경우에는 `--prefer local|remote`로 방향을 직접 선택합니다.
- `share` — 플랫폼 간(Mac ↔ Windows) 설정 이동용. AdGuard 앱의 **"설정 내보내기"** 파일을 Drive로 주고받습니다.

Drive에는 다음 구조로 저장됩니다:

```
AdGuard Sync/
├── backups/
│   ├── macos/      adguard-macos-20260730-123456.zip ...
│   └── windows/    adguard-windows-20260730-123456.zip ...
└── shared/         (설정 내보내기 파일 — 플랫폼 간 공유)
```

> **왜 전체 백업은 플랫폼별로 나뉘나요?**
> AdGuard for Windows와 AdGuard for Mac은 내부 설정 저장 형식이 서로 다릅니다. Windows의 설정 폴더를 Mac에 그대로 덮어쓰면 앱이 망가질 수 있어서, 전체 백업/복원은 같은 플랫폼끼리만 이뤄집니다. 플랫폼을 건너서 옮길 때는 AdGuard가 공식 지원하는 "설정 내보내기/가져오기" 파일을 `share` 명령으로 주고받는 방식을 사용합니다.

## 설치

Python 3.9 이상이 필요합니다.

```bash
git clone https://github.com/noainred/sync_adguard.git
cd sync_adguard
pip install .
```

## Google Drive 연동 준비 (최초 1회)

이 도구는 사용자 본인의 Google 계정으로 OAuth 인증합니다. 권한은 `drive.file`(이 앱이 만든 파일만 접근)로 최소화되어 있습니다.

1. [Google Cloud Console](https://console.cloud.google.com/)에서 프로젝트를 만듭니다.
2. **API 및 서비스 → 라이브러리**에서 **Google Drive API**를 사용 설정합니다.
3. **API 및 서비스 → 사용자 인증 정보 → 사용자 인증 정보 만들기 → OAuth 클라이언트 ID**에서 애플리케이션 유형을 **데스크톱 앱**으로 선택해 생성합니다. (처음이라면 OAuth 동의 화면을 먼저 구성하고, 본인 계정을 테스트 사용자로 추가합니다.)
4. 생성된 클라이언트의 JSON을 내려받아 아래 경로에 `credentials.json`으로 저장합니다.
   - macOS: `~/Library/Application Support/adguard-sync/credentials.json`
   - Windows: `%APPDATA%\adguard-sync\credentials.json`
5. 각 기기에서 로그인합니다:

```bash
adguard-sync init    # 경로 감지 및 설정 저장
adguard-sync auth    # 브라우저에서 Google 로그인
```

같은 `credentials.json`을 Mac과 Windows 양쪽에 복사해서 사용하면 됩니다.

## 사용법

```bash
# 현재 상태 확인
adguard-sync status

# 백업 (현재 기기 → Drive)
adguard-sync backup

# 백업 목록 확인 / 복원 (Drive → 현재 기기, 같은 플랫폼 백업만)
adguard-sync restore --list
adguard-sync restore                                   # 최신 백업 복원
adguard-sync restore --version adguard-macos-20260730-123456.zip

# 자동 동기화 (변경된 쪽을 감지해서 push/pull)
adguard-sync sync
adguard-sync sync --dry-run          # 어떤 동작을 할지 판정만 확인
adguard-sync sync --prefer local     # 충돌 시 로컬 우선(백업)
adguard-sync sync --prefer remote    # 충돌 시 원격 우선(복원)
```

### Mac ↔ Windows 간 설정 옮기기

1. 보내는 기기의 AdGuard에서 **설정 → 일반 → 설정 내보내기**로 파일을 저장합니다.
2. 파일을 Drive에 올립니다: `adguard-sync share put <내보낸 파일>`
3. 받는 기기에서 내려받습니다: `adguard-sync share get`
4. 받는 기기의 AdGuard에서 **설정 가져오기**로 해당 파일을 선택합니다.

> 플랫폼 간 가져오기는 필터 목록, 사용자 규칙 등 공통 설정 위주로 적용되며, AdGuard 버전에 따라 일부 항목은 제외될 수 있습니다.

### 자동 백업 걸어두기

- **macOS** — `crontab -e`:
  ```
  0 * * * * /usr/local/bin/adguard-sync sync --prefer local --yes >> ~/Library/Logs/adguard-sync.log 2>&1
  ```
- **Windows** — 작업 스케줄러에서 `adguard-sync sync --prefer local --yes` 를 원하는 주기로 등록합니다. (복원이 일어날 수 있으므로 관리자 권한으로 실행 권장)

## AdGuard 설정 폴더 위치

기본적으로 아래 순서로 자동 감지하며, `adguard-sync init --settings-dir <경로>`로 직접 지정할 수도 있습니다.

| 플랫폼 | 후보 경로 |
| --- | --- |
| macOS | `~/Library/Group Containers/TC3Q7MAJXF.com.adguard.mac`<br>`~/Library/Application Support/com.adguard.mac.adguard`<br>`~/Library/Application Support/AdGuard` |
| Windows | `%PROGRAMDATA%\Adguard`<br>`%PROGRAMDATA%\AdGuard` |

AdGuard 버전에 따라 실제 경로가 다를 수 있습니다. `adguard-sync status`로 감지된 경로를 확인하고, 다르면 직접 지정하세요.

## 주의 사항

- **Windows에서 복원은 관리자 권한 터미널에서 실행하세요.** 설정 폴더(`%PROGRAMDATA%\Adguard`)와 서비스 제어에 관리자 권한이 필요합니다.
- 백업 중 AdGuard가 실행 중이면 일부 잠긴 파일(로그, DB 등)은 건너뜁니다. 완전한 백업이 필요하면 AdGuard를 종료한 뒤 백업하세요.
- 복원 직전의 설정은 로컬 안전 백업(`safety-backups/`, 최근 3개)으로 보관되므로 문제가 생기면 되돌릴 수 있습니다.
- `credentials.json`과 `token.json`은 Google 계정 접근 정보이므로 절대 저장소에 커밋하거나 공유하지 마세요.

## 개발

```bash
pip install -e ".[dev]"
pytest
```
