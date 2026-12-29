import hashlib
import os
import tempfile
from pathlib import Path
from uuid import UUID, uuid4
from urllib.parse import urlencode

from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, require_workspace_member, require_workspace_role
from app.core.config import settings
from app.db.models import MediaAsset, User
from app.db.session import get_db

router = APIRouter(prefix="/workspaces/{workspace_id}/media", tags=["media"])

IMAGE_LIMIT = 20 * 1024 * 1024
ALLOWED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".mp4", ".mov"}


def detect_media_type(header: bytes) -> tuple[str, str] | None:
    if header.startswith(b"\xff\xd8\xff"):
        return "image/jpeg", ".jpg"
    if header.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png", ".png"
    if header.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif", ".gif"
    if len(header) >= 12 and header[:4] == b"RIFF" and header[8:12] == b"WEBP":
        return "image/webp", ".webp"
    if len(header) >= 12 and header[4:8] == b"ftyp":
        brand = header[8:12]
        if brand == b"qt  ":
            return "video/quicktime", ".mov"
        return "video/mp4", ".mp4"
    return None


def storage_path(storage_key: str) -> Path:
    root = Path(settings.media_storage_path).resolve()
    candidate = (root / storage_key).resolve()
    if candidate.parent != root:
        raise HTTPException(status_code=404, detail="Media file not found")
    return candidate


_PUBLIC_MEDIA_TOKEN_MAX_AGE = 7 * 24 * 60 * 60


def _public_media_serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(settings.app_secret_key, salt="anithium-public-media-v1")


def create_public_media_url(workspace_id: UUID, asset_id: UUID) -> str:
    """Create a short-lived signed URL that Meta can fetch without an app session."""
    base_url = settings.public_api_base_url.rstrip("/")
    if not base_url.startswith("https://"):
        raise HTTPException(
            status_code=503,
            detail="Public HTTPS media delivery is not configured. Set PUBLIC_API_BASE_URL.",
        )
    token = _public_media_serializer().dumps(
        {"workspace_id": str(workspace_id), "asset_id": str(asset_id)}
    )
    query = urlencode({"token": token})
    return (
        f"{base_url}/api/v1/workspaces/{workspace_id}/media/"
        f"{asset_id}/public?{query}"
    )


@router.api_route("/{asset_id}/public", methods=["GET", "HEAD"])
async def get_public_media_content(
    workspace_id: UUID,
    asset_id: UUID,
    token: str,
    db: AsyncSession = Depends(get_db),
) -> FileResponse:
    """Public, time-limited media URL for Meta's media fetcher; no session cookie required."""
    try:
        payload = _public_media_serializer().loads(token, max_age=_PUBLIC_MEDIA_TOKEN_MAX_AGE)
    except (BadSignature, SignatureExpired):
        raise HTTPException(status_code=403, detail="Media link is invalid or expired") from None

    if payload.get("workspace_id") != str(workspace_id) or payload.get("asset_id") != str(asset_id):
        raise HTTPException(status_code=403, detail="Media link is invalid or expired")

    result = await db.execute(
        select(MediaAsset).where(
            MediaAsset.id == asset_id,
            MediaAsset.workspace_id == workspace_id,
        )
    )
    asset = result.scalar_one_or_none()
    if asset is None:
        raise HTTPException(status_code=404, detail="Media file not found")
    path = storage_path(asset.storage_key)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Media file is missing from storage")
    return FileResponse(
        path=path,
        media_type=asset.content_type,
        headers={
            "Content-Disposition": "inline; filename=" + asset.storage_key,
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "public, max-age=300",
        },
    )


@router.get("")
async def list_media(
    workspace_id: UUID,
    limit: int = 50,
    offset: int = 0,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, object]]:
    await require_workspace_member(workspace_id, user, db)
    if limit < 1 or limit > 100 or offset < 0:
        raise HTTPException(status_code=422, detail="Invalid pagination parameters")
    result = await db.execute(
        select(MediaAsset)
        .where(MediaAsset.workspace_id == workspace_id)
        .order_by(MediaAsset.created_at.desc(), MediaAsset.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return [
        {
            "id": asset.id,
            "workspace_id": asset.workspace_id,
            "original_filename": asset.original_filename,
            "content_type": asset.content_type,
            "size_bytes": asset.size_bytes,
            "sha256": asset.sha256,
            "created_at": asset.created_at,
            "content_url": f"/api/v1/workspaces/{workspace_id}/media/{asset.id}/content",
        }
        for asset in result.scalars().all()
    ]


@router.post("", status_code=status.HTTP_201_CREATED)
async def upload_media(
    workspace_id: UUID,
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    await require_workspace_role(workspace_id, user, db, {"owner", "editor"})

    original_name = Path(file.filename or "upload").name
    original_name = "".join(ch for ch in original_name if ch.isprintable())[:255] or "upload"
    supplied_extension = Path(original_name).suffix.lower()
    if supplied_extension not in ALLOWED_EXTENSIONS:
        raise HTTPException(status_code=415, detail="Only JPG, PNG, GIF, WebP, MP4 and MOV files are supported")

    root = Path(settings.media_storage_path).resolve()
    root.mkdir(parents=True, exist_ok=True)
    temp_path: str | None = None
    digest = hashlib.sha256()
    total = 0
    header = b""

    try:
        with tempfile.NamedTemporaryFile(mode="wb", dir=root, prefix=".upload-", delete=False) as temporary:
            temp_path = temporary.name
            while chunk := await file.read(1024 * 1024):
                total += len(chunk)
                if total > settings.media_max_file_size_bytes:
                    raise HTTPException(status_code=413, detail="File exceeds the configured upload size limit")
                if len(header) < 32:
                    header += chunk[: 32 - len(header)]
                digest.update(chunk)
                temporary.write(chunk)

        detected = detect_media_type(header)
        if detected is None:
            raise HTTPException(status_code=415, detail="The uploaded file content is not a supported image or video")
        content_type, extension = detected
        if supplied_extension not in {extension, ".jpeg" if extension == ".jpg" else extension}:
            raise HTTPException(status_code=415, detail="File extension does not match its actual content")
        if content_type.startswith("image/") and total > IMAGE_LIMIT:
            raise HTTPException(status_code=413, detail="Images must be 20 MiB or smaller")

        asset_id = uuid4()
        storage_key = f"{asset_id.hex}{extension}"
        final_path = storage_path(storage_key)
        os.replace(temp_path, final_path)
        temp_path = None

        asset = MediaAsset(
            id=asset_id,
            workspace_id=workspace_id,
            uploaded_by=user.id,
            original_filename=original_name,
            storage_key=storage_key,
            content_type=content_type,
            size_bytes=total,
            sha256=digest.hexdigest(),
        )
        db.add(asset)
        try:
            await db.commit()
            await db.refresh(asset)
        except Exception:
            await db.rollback()
            final_path.unlink(missing_ok=True)
            raise

        return {
            "id": asset.id,
            "workspace_id": asset.workspace_id,
            "original_filename": asset.original_filename,
            "content_type": asset.content_type,
            "size_bytes": asset.size_bytes,
            "sha256": asset.sha256,
            "created_at": asset.created_at,
            "content_url": f"/api/v1/workspaces/{workspace_id}/media/{asset.id}/content",
        }
    finally:
        await file.close()
        if temp_path:
            Path(temp_path).unlink(missing_ok=True)


@router.get("/{asset_id}/content")
async def get_media_content(
    workspace_id: UUID,
    asset_id: UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> FileResponse:
    await require_workspace_member(workspace_id, user, db)
    result = await db.execute(
        select(MediaAsset).where(
            MediaAsset.id == asset_id,
            MediaAsset.workspace_id == workspace_id,
        )
    )
    asset = result.scalar_one_or_none()
    if asset is None:
        raise HTTPException(status_code=404, detail="Media file not found")
    path = storage_path(asset.storage_key)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Media file is missing from storage")
    return FileResponse(
        path=path,
        media_type=asset.content_type,
        headers={
            "Content-Disposition": "inline; filename=" + asset.storage_key,
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


@router.delete("/{asset_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_media(
    workspace_id: UUID,
    asset_id: UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    await require_workspace_role(workspace_id, user, db, {"owner", "editor"})
    result = await db.execute(
        select(MediaAsset).where(
            MediaAsset.id == asset_id,
            MediaAsset.workspace_id == workspace_id,
        )
    )
    asset = result.scalar_one_or_none()
    if asset is None:
        raise HTTPException(status_code=404, detail="Media file not found")
    path = storage_path(asset.storage_key)
    await db.delete(asset)
    await db.commit()
    path.unlink(missing_ok=True)
