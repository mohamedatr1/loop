"""Payload storage abstraction.

Large payloads (serialized > threshold) are offloaded to content-addressed
storage; the DB keeps a small reference {"__loop_ref__", "sha256", "size"}.
LocalFileStorage is fully implemented. S3StorageBackend works when boto3 is
installed and LOOP_S3_BUCKET is set; otherwise it fails loudly (never silently
falls back to local storage).
"""
from __future__ import annotations
import hashlib, json, os


class StorageError(RuntimeError):
    pass


class LocalFileStorage:
    def __init__(self, root: str):
        self.root = root
        os.makedirs(root, exist_ok=True)

    def put(self, data: bytes) -> str:
        key = hashlib.sha256(data).hexdigest()
        path = os.path.join(self.root, key[:2], key + ".json")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if not os.path.exists(path):
            with open(path, "wb") as f:
                f.write(data)
        return key

    def get(self, key: str) -> bytes:
        path = os.path.join(self.root, key[:2], key + ".json")
        with open(path, "rb") as f:
            return f.read()

    def delete(self, key: str) -> None:
        path = os.path.join(self.root, key[:2], key + ".json")
        try:
            os.remove(path)
        except FileNotFoundError:
            pass


class S3StorageBackend:
    def __init__(self, bucket: str):
        try:
            import boto3  # type: ignore
        except ImportError as e:
            raise StorageError("S3 storage requires boto3: pip install boto3") from e
        self._s3 = boto3.client("s3")
        self.bucket = bucket

    def put(self, data: bytes) -> str:
        key = hashlib.sha256(data).hexdigest()
        self._s3.put_object(Bucket=self.bucket, Key=key + ".json", Body=data)
        return key

    def get(self, key: str) -> bytes:
        return self._s3.get_object(Bucket=self.bucket, Key=key + ".json")["Body"].read()

    def delete(self, key: str) -> None:
        self._s3.delete_object(Bucket=self.bucket, Key=key + ".json")


def make_storage(settings) -> LocalFileStorage | S3StorageBackend:
    bucket = getattr(settings, "s3_bucket", "") or os.environ.get("LOOP_S3_BUCKET", "")
    if bucket:
        return S3StorageBackend(bucket)
    return LocalFileStorage(settings.storage_dir)


def maybe_offload(payload, storage, threshold: int):
    """Return offloaded reference dict if payload exceeds threshold, else payload unchanged."""
    if not threshold or threshold <= 0 or payload is None:
        return payload
    try:
        blob = json.dumps(payload, default=str).encode()
    except Exception:
        return payload
    if len(blob) <= threshold:
        return payload
    key = storage.put(blob)
    return {"__loop_ref__": key, "sha256": key, "size": len(blob)}


def resolve(payload, storage):
    """Transparently load offloaded payloads back."""
    if isinstance(payload, dict) and "__loop_ref__" in payload and len(payload) <= 4:
        try:
            return json.loads(storage.get(payload["__loop_ref__"]).decode())
        except Exception:
            return {"__loop_ref_missing__": payload["__loop_ref__"]}
    return payload
