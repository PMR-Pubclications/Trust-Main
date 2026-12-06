import io
from typing import Optional
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseDownload, MediaIoBaseUpload


class GoogleDriveResearchStorage:
    """
    Connects Librarian to the user's Google Drive folders provisioned during
    Trust-Shell onboarding:
      - /trust-settings  (dynamic user preferences & learned weights)
      - /research        (saved primary-source research outputs)
    """

    def __init__(self, credentials) -> None:
        self.service = build("drive", "v3", credentials=credentials)
        self._folder_cache: dict[str, str] = {}

    def ensure_folder(self, folder_name: str) -> str:
        if folder_name in self._folder_cache:
            return self._folder_cache[folder_name]

        query = (
            f"name = '{folder_name}' and "
            "mimeType = 'application/vnd.google-apps.folder' and trashed = false"
        )
        res = self.service.files().list(q=query, fields="files(id, name)", pageSize=1).execute()
        files = res.get("files", [])
        if files:
            folder_id = files[0]["id"]
        else:
            meta = {
                "name": folder_name,
                "mimeType": "application/vnd.google-apps.folder",
            }
            created = self.service.files().create(body=meta, fields="id").execute()
            folder_id = created["id"]

        self._folder_cache[folder_name] = folder_id
        return folder_id

    def _find_file(self, folder_id: str, file_name: str) -> Optional[str]:
        query = (
            f"name = '{file_name}' and '{folder_id}' in parents and trashed = false"
        )
        res = self.service.files().list(q=query, fields="files(id, name)", pageSize=1).execute()
        files = res.get("files", [])
        return files[0]["id"] if files else None

    def read_text_file(self, folder_name: str, file_name: str) -> Optional[str]:
        folder_id = self.ensure_folder(folder_name)
        file_id = self._find_file(folder_id, file_name)
        if not file_id:
            return None

        request = self.service.files().get_media(fileId=file_id)
        buffer = io.BytesIO()
        downloader = MediaIoBaseDownload(buffer, request)
        done = False
        while not done:
            _, done = downloader.next_chunk()
        return buffer.getvalue().decode("utf-8")

    def write_text_file(
        self,
        folder_name: str,
        file_name: str,
        content: str,
        mime_type: str = "application/json",
    ) -> str:
        folder_id = self.ensure_folder(folder_name)
        existing_id = self._find_file(folder_id, file_name)
        media = MediaIoBaseUpload(
            io.BytesIO(content.encode("utf-8")),
            mimetype=mime_type,
            resumable=False,
        )

        if existing_id:
            updated = (
                self.service.files()
                .update(fileId=existing_id, media_body=media, fields="id")
                .execute()
            )
            return updated["id"]

        metadata = {"name": file_name, "parents": [folder_id]}
        created = (
            self.service.files()
            .create(body=metadata, media_body=media, fields="id")
            .execute()
        )
        return created["id"]
