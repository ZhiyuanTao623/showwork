"""Upload handling: enforce the per-file size limit while the request streams in."""

from __future__ import annotations

from django.conf import settings
from django.core.files.uploadhandler import FileUploadHandler, SkipFile


class SizeLimitUploadHandler(FileUploadHandler):
    """Skip any single file larger than ``PROOF_MAX_UPLOAD_BYTES``.

    Skipped field names are recorded on ``request.proof_oversize_uploads`` so
    views can report an accurate error instead of "no file received".
    """

    def __init__(self, request=None):
        super().__init__(request)
        self._received = 0

    def new_file(self, *args, **kwargs):
        super().new_file(*args, **kwargs)
        self._received = 0

    def receive_data_chunk(self, raw_data, start):
        self._received += len(raw_data)
        if self._received > settings.PROOF_MAX_UPLOAD_BYTES:
            if self.request is not None:
                skipped = getattr(self.request, "proof_oversize_uploads", set())
                skipped.add(self.field_name)
                self.request.proof_oversize_uploads = skipped
            raise SkipFile()
        return raw_data

    def file_complete(self, file_size):
        return None


def oversize_fields(request) -> set[str]:
    return getattr(request, "proof_oversize_uploads", set())


def human_size(num: int) -> str:
    size = float(num)
    for unit in ("bytes", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{int(size)} {unit}" if unit == "bytes" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{num} bytes"  # pragma: no cover
