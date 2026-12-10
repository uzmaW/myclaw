"""Storage abstraction for CLAW multi-tenant SaaS.

Supports multiple storage backends:
- Local filesystem (development)
- AWS S3 (production)
- Cloudflare R2 (production, S3-compatible)
"""

from __future__ import annotations

import os
from abc import ABC, abstractmethod
from pathlib import Path
from typing import BinaryIO

from .usage import track_usage, QuotaExceededError


class StorageBackend(ABC):
    """Abstract base class for storage backends."""

    @abstractmethod
    async def upload(self, tenant_id: str, path: str, file: BinaryIO, size_bytes: int) -> str:
        """Upload a file. Returns the storage path."""
        pass

    @abstractmethod
    async def download(self, tenant_id: str, path: str) -> bytes:
        """Download a file. Returns file content."""
        pass

    @abstractmethod
    async def delete(self, tenant_id: str, path: str) -> bool:
        """Delete a file. Returns True if successful."""
        pass

    @abstractmethod
    async def list(self, tenant_id: str, prefix: str = "") -> list[dict]:
        """List files. Returns list of {path, size, modified}."""
        pass

    @abstractmethod
    async def exists(self, tenant_id: str, path: str) -> bool:
        """Check if file exists."""
        pass


class LocalStorage(StorageBackend):
    """Local filesystem storage (for development)."""

    def __init__(self, root: str | Path = "data/tenants"):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def _tenant_path(self, tenant_id: str, path: str) -> Path:
        """Get full path for tenant file."""
        tenant_dir = self.root / tenant_id
        tenant_dir.mkdir(parents=True, exist_ok=True)
        
        # Security: prevent path traversal
        full_path = (tenant_dir / path).resolve()
        if not str(full_path).startswith(str(tenant_dir.resolve())):
            raise ValueError(f"Invalid path: {path}")
        
        return full_path

    async def upload(self, tenant_id: str, path: str, file: BinaryIO, size_bytes: int) -> str:
        """Upload file to local storage."""
        full_path = self._tenant_path(tenant_id, path)
        full_path.parent.mkdir(parents=True, exist_ok=True)
        
        # Check quota before upload
        size_mb = size_bytes / (1024 * 1024)
        await track_usage(tenant_id, "document_mb", size_mb)
        
        # Write file
        with full_path.open("wb") as f:
            f.write(file.read())
        
        return str(full_path.relative_to(self.root))

    async def download(self, tenant_id: str, path: str) -> bytes:
        """Download file from local storage."""
        full_path = self._tenant_path(tenant_id, path)
        
        if not full_path.exists():
            raise FileNotFoundError(f"File not found: {path}")
        
        with full_path.open("rb") as f:
            return f.read()

    async def delete(self, tenant_id: str, path: str) -> bool:
        """Delete file from local storage."""
        full_path = self._tenant_path(tenant_id, path)
        
        if full_path.exists():
            full_path.unlink()
            return True
        
        return False

    async def list(self, tenant_id: str, prefix: str = "") -> list[dict]:
        """List files in local storage."""
        tenant_dir = self.root / tenant_id
        
        if not tenant_dir.exists():
            return []
        
        files = []
        for path in tenant_dir.rglob("*"):
            if path.is_file():
                rel_path = str(path.relative_to(tenant_dir))
                if rel_path.startswith(prefix):
                    stat = path.stat()
                    files.append({
                        "path": rel_path,
                        "size": stat.st_size,
                        "modified": stat.st_mtime,
                    })
        
        return files

    async def exists(self, tenant_id: str, path: str) -> bool:
        """Check if file exists."""
        full_path = self._tenant_path(tenant_id, path)
        return full_path.exists()


class S3Storage(StorageBackend):
    """AWS S3 or S3-compatible storage (Cloudflare R2)."""

    def __init__(
        self,
        bucket: str,
        access_key: str | None = None,
        secret_key: str | None = None,
        endpoint_url: str | None = None,
        region: str = "us-east-1",
    ):
        """
        Initialize S3 storage.
        
        For AWS S3:
            bucket="my-bucket", region="us-east-1"
            
        For Cloudflare R2:
            bucket="my-bucket",
            endpoint_url="https://<account-id>.r2.cloudflarestorage.com",
            access_key="<R2 access key>",
            secret_key="<R2 secret key>"
        """
        import boto3

        self.bucket = bucket
        
        self.s3 = boto3.client(
            "s3",
            aws_access_key_id=access_key or os.getenv("AWS_ACCESS_KEY_ID"),
            aws_secret_access_key=secret_key or os.getenv("AWS_SECRET_ACCESS_KEY"),
            endpoint_url=endpoint_url,
            region_name=region,
        )

    def _s3_key(self, tenant_id: str, path: str) -> str:
        """Get S3 object key for tenant file."""
        # Prefix all paths with tenant_id for isolation
        return f"{tenant_id}/{path}"

    async def upload(self, tenant_id: str, path: str, file: BinaryIO, size_bytes: int) -> str:
        """Upload file to S3."""
        # Check quota before upload
        size_mb = size_bytes / (1024 * 1024)
        await track_usage(tenant_id, "document_mb", size_mb)
        
        # Upload to S3
        key = self._s3_key(tenant_id, path)
        self.s3.upload_fileobj(file, self.bucket, key)
        
        return key

    async def download(self, tenant_id: str, path: str) -> bytes:
        """Download file from S3."""
        from botocore.exceptions import ClientError
        import io

        key = self._s3_key(tenant_id, path)
        
        try:
            buffer = io.BytesIO()
            self.s3.download_fileobj(self.bucket, key, buffer)
            return buffer.getvalue()
        except ClientError as e:
            if e.response["Error"]["Code"] == "404":
                raise FileNotFoundError(f"File not found: {path}")
            raise

    async def delete(self, tenant_id: str, path: str) -> bool:
        """Delete file from S3."""
        key = self._s3_key(tenant_id, path)
        
        try:
            self.s3.delete_object(Bucket=self.bucket, Key=key)
            return True
        except Exception:
            return False

    async def list(self, tenant_id: str, prefix: str = "") -> list[dict]:
        """List files in S3."""
        s3_prefix = self._s3_key(tenant_id, prefix)
        
        response = self.s3.list_objects_v2(
            Bucket=self.bucket,
            Prefix=s3_prefix,
        )
        
        files = []
        for obj in response.get("Contents", []):
            # Remove tenant_id prefix from key
            path = obj["Key"][len(tenant_id) + 1:]
            files.append({
                "path": path,
                "size": obj["Size"],
                "modified": obj["LastModified"].timestamp(),
            })
        
        return files

    async def exists(self, tenant_id: str, path: str) -> bool:
        """Check if file exists in S3."""
        from botocore.exceptions import ClientError

        key = self._s3_key(tenant_id, path)
        
        try:
            self.s3.head_object(Bucket=self.bucket, Key=key)
            return True
        except ClientError:
            return False


# Global storage instance
_storage: StorageBackend | None = None


def get_storage() -> StorageBackend:
    """Get the configured storage backend."""
    global _storage
    
    if _storage is not None:
        return _storage
    
    # Determine storage backend from environment
    storage_type = os.getenv("CLAW_STORAGE", "local")
    
    if storage_type == "s3":
        # AWS S3
        _storage = S3Storage(
            bucket=os.getenv("CLAW_S3_BUCKET", "claw-storage"),
            region=os.getenv("AWS_REGION", "us-east-1"),
        )
    elif storage_type == "r2":
        # Cloudflare R2
        _storage = S3Storage(
            bucket=os.getenv("CLAW_R2_BUCKET", "claw-storage"),
            access_key=os.getenv("CLAW_R2_ACCESS_KEY"),
            secret_key=os.getenv("CLAW_R2_SECRET_KEY"),
            endpoint_url=os.getenv("CLAW_R2_ENDPOINT"),
        )
    else:
        # Local filesystem
        _storage = LocalStorage(
            root=os.getenv("CLAW_STORAGE_ROOT", "data/tenants")
        )
    
    return _storage


# Convenience functions
async def upload_file(tenant_id: str, path: str, file: BinaryIO, size_bytes: int) -> str:
    """Upload a file for a tenant."""
    storage = get_storage()
    return await storage.upload(tenant_id, path, file, size_bytes)


async def download_file(tenant_id: str, path: str) -> bytes:
    """Download a file for a tenant."""
    storage = get_storage()
    return await storage.download(tenant_id, path)


async def delete_file(tenant_id: str, path: str) -> bool:
    """Delete a file for a tenant."""
    storage = get_storage()
    return await storage.delete(tenant_id, path)


async def list_files(tenant_id: str, prefix: str = "") -> list[dict]:
    """List files for a tenant."""
    storage = get_storage()
    return await storage.list(tenant_id, prefix)
