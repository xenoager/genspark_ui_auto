from __future__ import annotations

import logging
from pathlib import Path

from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload


class DriveRepo:
    def __init__(self, drive_service, parent_folder_id: str):
        self.drive = drive_service
        self.parent = parent_folder_id
        self.log = logging.getLogger("genspark-auto")

    def _get_folder_meta(self, folder_id: str) -> dict:
        """Fetch minimal metadata for a folder ID and validate it exists."""
        try:
            return (
                self.drive.files()
                .get(
                    fileId=folder_id,
                    supportsAllDrives=True,
                    fields="id,name,mimeType,driveId,capabilities(canAddChildren,canEdit)",
                )
                .execute()
            )
        except HttpError as e:
            # Provide a clearer hint than the raw HttpError.
            self.log.error(
                "[DRIVE] 부모 폴더 메타데이터 조회 실패 folder_id=%s: %s", folder_id, e
            )
            raise

    def assert_can_upload_to_parent(self, folder_id: str):
        """Raise a helpful error early if the parent folder is not writable."""
        meta = self._get_folder_meta(folder_id)

        # Sanity check: must be a folder.
        if meta.get("mimeType") != "application/vnd.google-apps.folder":
            raise ValueError(
                f"drive_parent_folder_id={folder_id} 가 폴더가 아닙니다. "
                f"(mimeType={meta.get('mimeType')}, name={meta.get('name')})"
            )

        caps = meta.get("capabilities") or {}
        can_add = caps.get("canAddChildren")
        can_edit = caps.get("canEdit")

        # If the API returns capabilities, use them to guide the user.
        if can_add is False:
            drive_hint = "공유 드라이브" if meta.get("driveId") else "내 드라이브"
            raise PermissionError(
                "부모 폴더에 업로드 권한이 없습니다. "
                f"(folder='{meta.get('name')}', {drive_hint})\n"
                "해결: oauth_login 때 로그인한 Google 계정에 해당 폴더(또는 공유드라이브) '편집자/콘텐츠 관리자' 권한을 부여하세요."
            )

        # Some cases return no capabilities but still fail at create-time.
        self.log.info(
            "[DRIVE] parent ok: name='%s' canAddChildren=%s canEdit=%s driveId=%s",
            meta.get("name"),
            can_add,
            can_edit,
            meta.get("driveId"),
        )

    def ensure_id_folder(self, folder_name: str) -> str:
        q = (
            f"mimeType='application/vnd.google-apps.folder' and "
            f"name='{folder_name}' and "
            f"'{self.parent}' in parents and trashed=false"
        )
        res = self.drive.files().list(
            q=q,
            fields="files(id,name)",
            includeItemsFromAllDrives=True,
            supportsAllDrives=True,
        ).execute()
        files = res.get("files", [])
        if files:
            return files[0]["id"]

        meta = {
            "name": folder_name,
            "mimeType": "application/vnd.google-apps.folder",
            "parents": [self.parent],
        }
        created = self.drive.files().create(
            body=meta,
            fields="id",
            supportsAllDrives=True,
        ).execute()
        return created["id"]

    def upload_and_share(self, folder_id: str, local_path: Path) -> str:
        # Fail fast with a clearer message (instead of a late 403).
        self.assert_can_upload_to_parent(folder_id)

        meta = {"name": local_path.name, "parents": [folder_id]}
        media = MediaFileUpload(str(local_path), mimetype="image/jpeg")
        try:
            created = self.drive.files().create(
                body=meta,
                media_body=media,
                fields="id",
                supportsAllDrives=True,
            ).execute()
        except HttpError as e:
            msg = str(e)
            if "insufficientParentPermissions" in msg:
                raise PermissionError(
                    "Insufficient permissions for the specified parent. "
                    "(부모 폴더에 파일 생성 권한이 없습니다)\n"
                    "해결: oauth_login 때 로그인한 Google 계정에 해당 폴더 '편집자' 이상 권한을 부여하세요. "
                    "공유드라이브라면 공유드라이브 멤버로 추가(콘텐츠 관리자 이상)해야 합니다."
                ) from e
            raise
        file_id = created["id"]

        # 누구나 링크로 보기
        self.drive.permissions().create(
            fileId=file_id,
            body={"type": "anyone", "role": "reader"},
            fields="id",
            supportsAllDrives=True,
        ).execute()

        info = self.drive.files().get(
            fileId=file_id,
            fields="webViewLink",
            supportsAllDrives=True,
        ).execute()
        return info["webViewLink"]
