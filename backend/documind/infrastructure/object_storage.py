"""S3/MinIO adapter. boto3 calls run in worker threads and keys are server generated."""

import asyncio
import io
from typing import TYPE_CHECKING, Any, cast

import boto3  # type: ignore[import-untyped]
from botocore.exceptions import BotoCoreError, ClientError  # type: ignore[import-untyped]

from documind.application.documents import DocumentError
from documind.application.storage import ObjectStorage

if TYPE_CHECKING:
    from documind.infrastructure.settings import DocumentSettings


class S3ObjectStorage(ObjectStorage):
    def __init__(self, client: Any, bucket: str):
        self.client, self.bucket = client, bucket

    @classmethod
    def from_env(cls, settings: "DocumentSettings | None" = None) -> "S3ObjectStorage":
        from documind.infrastructure.settings import DocumentSettings

        settings = settings if settings is not None else DocumentSettings()
        access_key = settings.object_access_key_id
        secret_key = settings.object_secret_access_key
        client = boto3.client(
            "s3",
            endpoint_url=settings.object_endpoint,
            region_name=settings.object_region,
            aws_access_key_id=access_key.get_secret_value()
            if access_key
            else settings.minio_root_user,
            aws_secret_access_key=(
                secret_key.get_secret_value()
                if secret_key
                else settings.minio_root_password.get_secret_value()
            ),
        )
        return cls(client, settings.document_bucket)

    async def check_bucket(self) -> None:
        await asyncio.to_thread(self.client.head_bucket, Bucket=self.bucket)

    async def ensure_bucket(self) -> None:
        def create() -> None:
            try:
                self.client.head_bucket(Bucket=self.bucket)
            except ClientError:
                self.client.create_bucket(Bucket=self.bucket)

        try:
            await asyncio.to_thread(create)
        except (BotoCoreError, ClientError):
            raise DocumentError("object_storage_unavailable") from None

    async def put(self, key: str, content: bytes, media_type: str) -> None:
        try:
            await asyncio.to_thread(
                self.client.upload_fileobj,
                io.BytesIO(content),
                self.bucket,
                key,
                ExtraArgs={"ContentType": media_type, "ServerSideEncryption": "AES256"},
            )
        except (BotoCoreError, ClientError):
            raise DocumentError("object_storage_write_failed") from None

    async def get(self, key: str) -> bytes:
        def download() -> bytes:
            body = self.client.get_object(Bucket=self.bucket, Key=key)["Body"]
            try:
                return cast(bytes, body.read())
            finally:
                body.close()

        try:
            return await asyncio.to_thread(download)
        except (BotoCoreError, ClientError):
            raise DocumentError("object_storage_read_failed") from None

    async def delete(self, key: str) -> None:
        try:
            await asyncio.to_thread(self.client.delete_object, Bucket=self.bucket, Key=key)
        except (BotoCoreError, ClientError):
            raise DocumentError("object_storage_delete_failed") from None
