"""上傳檔案的安全處理（匯款截圖、商品圖片）。

- 只收 JPG／PNG，而且看檔案開頭的格式標記判斷，不相信副檔名與瀏覽器給的 Content-Type：
  改名成 .png 的 SVG 或 HTML 可能夾帶 JavaScript，被瀏覽器打開時就會執行。
- 檔名由系統隨機產生，不用顧客的檔名，避免 `../../` 之類的路徑跑到上傳資料夾外面。
- 邊讀邊算大小，超過上限立刻停止，不會先把超大檔案整個讀進記憶體。
- 讀取時再確認一次路徑在上傳資料夾裡（資料庫的路徑被改過也跑不出去）。
"""

import secrets
from pathlib import Path

from fastapi import UploadFile

from app.services.system2.errors import NotFound, ValidationFailed

# 檔案開頭的格式標記 → 副檔名
_SIGNATURES: dict[bytes, str] = {
    b"\x89PNG\r\n\x1a\n": "png",
    b"\xff\xd8\xff": "jpg",
}
MEDIA_TYPES = {"png": "image/png", "jpg": "image/jpeg"}
_CHUNK = 64 * 1024


def _detect(head: bytes) -> str | None:
    return next((ext for sig, ext in _SIGNATURES.items() if head.startswith(sig)), None)


async def save_image(
    upload: UploadFile, upload_dir: Path, subdir: str, max_bytes: int, label: str = "截圖"
) -> str:
    """檢查並存檔，回傳相對於 upload_dir 的路徑（存進資料庫用）。"""
    head = await upload.read(len(max(_SIGNATURES, key=len)))
    ext = _detect(head)
    if ext is None:
        raise ValidationFailed(f"{label}只接受 JPG 或 PNG 圖片")

    relative = f"{subdir}/{secrets.token_hex(16)}.{ext}"
    target = upload_dir / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    size = len(head)
    try:
        with target.open("xb") as f:
            f.write(head)
            while chunk := await upload.read(_CHUNK):
                size += len(chunk)
                if size > max_bytes:
                    raise ValidationFailed(f"{label}不能超過 {max_bytes // (1024 * 1024)} MB")
                f.write(chunk)
    except BaseException:
        target.unlink(missing_ok=True)
        raise
    return relative


def delete(upload_dir: Path, relative: str) -> None:
    resolve(upload_dir, relative).unlink(missing_ok=True)


def resolve(upload_dir: Path, relative: str) -> Path:
    """把資料庫裡的相對路徑轉成實際檔案，確認沒有跑出上傳資料夾。"""
    base = upload_dir.resolve()
    path = (base / relative).resolve()
    if not path.is_relative_to(base):
        raise NotFound("找不到這張截圖")
    return path


def media_type(path: Path) -> str:
    return MEDIA_TYPES.get(path.suffix.lstrip("."), "application/octet-stream")
