"""Google Drive 연동 (OAuth 인증, 폴더/파일 업로드·다운로드).

google 라이브러리는 함수 안에서 지연 임포트한다.
(테스트나 --help 실행에 라이브러리 설치가 필요 없도록)
"""

from __future__ import annotations

import io
from pathlib import Path
from typing import Dict, List, Optional

from .config import Config

SCOPES = ["https://www.googleapis.com/auth/drive.file"]
FOLDER_MIME = "application/vnd.google-apps.folder"


class AuthRequired(Exception):
    """저장된 토큰이 없거나 만료됨. `adguard-sync auth` 필요."""


class DriveClient:
    def __init__(self, config: Config):
        self.config = config
        self._service = None

    # ---------- 인증 ----------

    def _load_credentials(self):
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials

        token_path = self.config.token_path
        if not token_path.exists():
            raise AuthRequired("Google 인증이 필요합니다. 먼저 `adguard-sync auth`를 실행하세요.")
        creds = Credentials.from_authorized_user_file(str(token_path), SCOPES)
        if creds.expired and creds.refresh_token:
            creds.refresh(Request())
            token_path.write_text(creds.to_json(), encoding="utf-8")
        if not creds.valid:
            raise AuthRequired("토큰이 만료되었습니다. `adguard-sync auth`를 다시 실행하세요.")
        return creds

    def authenticate(self, no_browser: bool = False) -> None:
        """OAuth 로그인 플로우를 실행하고 토큰을 저장한다."""
        from google_auth_oauthlib.flow import InstalledAppFlow

        credentials_file = self.config.resolved_credentials_file()
        if not credentials_file.exists():
            raise FileNotFoundError(
                f"OAuth 클라이언트 파일이 없습니다: {credentials_file}\n"
                "Google Cloud Console에서 '데스크톱 앱' OAuth 클라이언트를 만들어 "
                "credentials.json을 위 경로에 두세요. (자세한 방법은 README 참고)"
            )
        flow = InstalledAppFlow.from_client_secrets_file(str(credentials_file), SCOPES)
        creds = flow.run_local_server(port=0, open_browser=not no_browser)
        self.config.config_dir.mkdir(parents=True, exist_ok=True)
        self.config.token_path.write_text(creds.to_json(), encoding="utf-8")

    def is_authenticated(self) -> bool:
        try:
            self._load_credentials()
            return True
        except Exception:
            return False

    def service(self):
        if self._service is None:
            from googleapiclient.discovery import build

            creds = self._load_credentials()
            self._service = build("drive", "v3", credentials=creds, cache_discovery=False)
        return self._service

    # ---------- 폴더 / 파일 ----------

    @staticmethod
    def _escape(name: str) -> str:
        return name.replace("\\", "\\\\").replace("'", "\\'")

    def _find_child(
        self, name: str, parent_id: str, folder: bool = False
    ) -> Optional[Dict]:
        query = (
            f"name = '{self._escape(name)}' and '{parent_id}' in parents "
            "and trashed = false"
        )
        if folder:
            query += f" and mimeType = '{FOLDER_MIME}'"
        result = (
            self.service()
            .files()
            .list(q=query, fields="files(id, name, mimeType, modifiedTime, size)", pageSize=1)
            .execute()
        )
        files = result.get("files", [])
        return files[0] if files else None

    def ensure_folder_path(self, parts: List[str]) -> str:
        """루트부터 parts 순서대로 폴더를 찾거나 만들고 마지막 폴더 id를 반환."""
        parent_id = "root"
        for part in parts:
            found = self._find_child(part, parent_id, folder=True)
            if found:
                parent_id = found["id"]
                continue
            created = (
                self.service()
                .files()
                .create(
                    body={"name": part, "mimeType": FOLDER_MIME, "parents": [parent_id]},
                    fields="id",
                )
                .execute()
            )
            parent_id = created["id"]
        return parent_id

    def upload_file(self, local_path: Path, parent_id: str, name: str) -> str:
        """새 파일로 업로드. 같은 이름이 이미 있으면 내용을 갱신한다."""
        from googleapiclient.http import MediaFileUpload

        media = MediaFileUpload(str(local_path), resumable=True)
        existing = self._find_child(name, parent_id)
        if existing:
            updated = (
                self.service()
                .files()
                .update(fileId=existing["id"], media_body=media, fields="id")
                .execute()
            )
            return updated["id"]
        created = (
            self.service()
            .files()
            .create(
                body={"name": name, "parents": [parent_id]},
                media_body=media,
                fields="id",
            )
            .execute()
        )
        return created["id"]

    def list_files(self, parent_id: str) -> List[Dict]:
        """폴더 안 파일 목록 (이름 내림차순 = 최신 백업이 먼저)."""
        files: List[Dict] = []
        page_token = None
        while True:
            result = (
                self.service()
                .files()
                .list(
                    q=f"'{parent_id}' in parents and trashed = false "
                    f"and mimeType != '{FOLDER_MIME}'",
                    fields="nextPageToken, files(id, name, modifiedTime, size)",
                    orderBy="name desc",
                    pageSize=100,
                    pageToken=page_token,
                )
                .execute()
            )
            files.extend(result.get("files", []))
            page_token = result.get("nextPageToken")
            if not page_token:
                return files

    def download_file(self, file_id: str, dest_path: Path) -> None:
        from googleapiclient.http import MediaIoBaseDownload

        request = self.service().files().get_media(fileId=file_id)
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        with io.FileIO(str(dest_path), "wb") as fh:
            downloader = MediaIoBaseDownload(fh, request)
            done = False
            while not done:
                _status, done = downloader.next_chunk()

    def delete_file(self, file_id: str) -> None:
        self.service().files().delete(fileId=file_id).execute()
