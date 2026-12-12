"""Payload storage with traversal-proof, ownership-checked references.

Reference format v2 (the ONLY format written now):
    {"__loop_ref_v2__": {"v": 2, "ns": "project:<id>", "sha256": "<64hex>", "size": <int>}}

Rules:
- References are created ONLY by server-side maybe_offload(); user payloads
  containing reserved ref fields are rejected at ingestion (quarantine).
- Every key/namespace is strictly validated before any filesystem or S3 op.
- Local files live under a resolved trusted root: <root>/<ns>/<sha[:2]>/<sha>.json
  Writes are atomic (temp file + fsync + replace, 0600, no overwrite).
  Symlinked targets are rejected; resolved paths must stay inside the
  namespace directory; content digest is verified on every read.
- Legacy v1 refs ({"__loop_ref__": "<64hex>", ...}) are read-only supported
  with the same hex validation, and only for the legacy default namespace.
- Errors never expose filesystem paths; failures surface as controlled
  StorageError / generic markers.
"""
from __future__ import annotations
import hashlib, json, os, re, tempfile
from pathlib import Path

MAX_BLOB_BYTES = 64 * 1024 * 1024
_SHA_RE = re.compile(r"^[0-9a-f]{64}$")
_NS_RE = re.compile(r"^project:[A-Za-z0-9_-]{1,64}$")
RESERVED_KEYS = {"__loop_ref__", "__loop_ref_v2__", "__loop_ref_error__", "__loop_ref_invalid__"}


class StorageError(RuntimeError):
    """Controlled storage error — messages never contain filesystem paths."""


def _valid_sha(key) -> bool:
    return isinstance(key, str) and bool(_SHA_RE.fullmatch(key))


def _valid_ns(ns) -> bool:
    return isinstance(ns, str) and bool(_NS_RE.fullmatch(ns))


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def contains_reserved_ref(obj, depth: int = 0) -> bool:
    if depth > 40:
        return False
    if isinstance(obj, dict):
        if any(k in RESERVED_KEYS for k in obj):
            return True
        return any(contains_reserved_ref(v, depth + 1) for v in obj.values())
    if isinstance(obj, list):
        return any(contains_reserved_ref(v, depth + 1) for v in obj)
    return False


class LocalFileStorage:
    def __init__(self, root: str):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _path_for(self, ns: str, key: str) -> Path:
        if not _valid_ns(ns):
            raise StorageError("invalid storage namespace")
        if not _valid_sha(key):
            raise StorageError("invalid storage key")
        # ':' is illegal in Windows path components — map to a safe dir name.
        ns_root = (self.root / ns.replace(":", "_")).resolve()
        candidate = ns_root / key[:2] / f"{key}.json"
        resolved = candidate.resolve()
        if not resolved.is_relative_to(ns_root):
            raise StorageError("invalid storage reference")
        return resolved

    def _legacy_path_for(self, key: str) -> Path:
        if not _valid_sha(key):
            raise StorageError("invalid storage key")
        candidate = self.root / key[:2] / f"{key}.json"
        resolved = candidate.resolve()
        if not resolved.is_relative_to(self.root):
            raise StorageError("invalid storage reference")
        return resolved

    def put(self, data: bytes, ns: str = "project:default") -> str:
        if not _valid_ns(ns):
            raise StorageError("invalid storage namespace")
        if len(data) > MAX_BLOB_BYTES:
            raise StorageError("payload too large for storage")
        key = _sha256(data)
        final = self._path_for(ns, key)
        final.parent.mkdir(parents=True, exist_ok=True)
        if final.exists() and not final.is_symlink():
            if final.stat().st_size == len(data):
                return key
        fd, tmp = tempfile.mkstemp(dir=str(final.parent), prefix=".tmp-", suffix=".part")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            if final.exists():
                os.unlink(tmp)
            else:
                os.replace(tmp, final)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        return key

    def _read_path(self, path: Path) -> bytes:
        if path.is_symlink():
            raise StorageError("invalid storage reference")
        flags = os.O_RDONLY
        if hasattr(os, "O_NOFOLLOW"):
            flags |= os.O_NOFOLLOW
        try:
            fd = os.open(str(path), flags)
        except OSError:
            raise StorageError("stored payload unavailable")
        try:
            st = os.fstat(fd)
            if st.st_size > MAX_BLOB_BYTES:
                raise StorageError("stored payload too large")
            with os.fdopen(fd, "rb", closefd=False) as f:
                data = f.read(MAX_BLOB_BYTES + 1)
        finally:
            os.close(fd)
        if len(data) > MAX_BLOB_BYTES:
            raise StorageError("stored payload too large")
        return data

    def get(self, key: str, ns: str = "project:default") -> bytes:
        path = self._path_for(ns, key)
        data = self._read_path(path)
        if _sha256(data) != key:
            raise StorageError("stored payload integrity check failed")
        return data

    def get_legacy(self, key: str) -> bytes:
        path = self._legacy_path_for(key)
        data = self._read_path(path)
        if _sha256(data) != key:
            raise StorageError("stored payload integrity check failed")
        return data

    def delete(self, key: str, ns: str = "project:default") -> bool:
        path = self._path_for(ns, key)
        try:
            if path.is_symlink():
                path.unlink()  # removes the link itself, never the target
                return True
            path.unlink()
            return True
        except FileNotFoundError:
            return False
        except OSError:
            raise StorageError("stored payload delete failed")


class S3StorageBackend:
    """S3-compatible backend. Keys are always derived server-side as
    `<ns>/<sha256>.json` after strict ns+sha validation — caller-supplied
    arbitrary keys are never used."""

    def __init__(self, bucket: str):
        try:
            import boto3  # type: ignore
        except ImportError as e:
            raise StorageError("S3 storage requires boto3: pip install boto3") from e
        self._s3 = boto3.client("s3")
        self.bucket = bucket

    def _s3_key(self, ns: str, key: str) -> str:
        if not _valid_ns(ns) or not _valid_sha(key):
            raise StorageError("invalid storage reference")
        return f"{ns}/{key}.json"

    def put(self, data: bytes, ns: str = "project:default") -> str:
        if not _valid_ns(ns):
            raise StorageError("invalid storage namespace")
        if len(data) > MAX_BLOB_BYTES:
            raise StorageError("payload too large for storage")
        key = _sha256(data)
        self._s3.put_object(Bucket=self.bucket, Key=self._s3_key(ns, key), Body=data)
        return key

    def get(self, key: str, ns: str = "project:default") -> bytes:
        try:
            data = self._s3.get_object(Bucket=self.bucket, Key=self._s3_key(ns, key))["Body"].read(MAX_BLOB_BYTES + 1)
        except StorageError:
            raise
        except Exception:
            raise StorageError("stored payload unavailable")
        if len(data) > MAX_BLOB_BYTES or _sha256(data) != key:
            raise StorageError("stored payload integrity check failed")
        return data

    def delete(self, key: str, ns: str = "project:default") -> bool:
        self._s3.delete_object(Bucket=self.bucket, Key=self._s3_key(ns, key))
        return True


def make_storage(settings):
    bucket = getattr(settings, "s3_bucket", "") or os.environ.get("LOOP_S3_BUCKET", "")
    if bucket:
        return S3StorageBackend(bucket)
    return LocalFileStorage(settings.storage_dir)


def maybe_offload(payload, storage, threshold: int, ns: str = "project:default"):
    """Offload oversized payloads to a v2 reference. Server-generated only:
    callers must reject user payloads containing reserved ref fields first."""
    if not threshold or threshold <= 0 or payload is None:
        return payload
    try:
        blob = json.dumps(payload, default=str).encode()
    except Exception:
        return payload
    if len(blob) <= threshold:
        return payload
    key = storage.put(blob, ns=ns)
    return {"__loop_ref_v2__": {"v": 2, "ns": ns, "sha256": key, "size": len(blob)}}


def _error_marker() -> dict:
    return {"__loop_ref_error__": "invalid_or_inaccessible_reference"}


def resolve(payload, storage, expected_ns: str | None = None):
    """Resolve a SERVER-CREATED v2 (or strictly-validated legacy v1) reference.
    Anything else — malformed, wrong tenant, tampered — becomes an error
    marker. Never raises, never reads outside the expected namespace."""
    if not isinstance(payload, dict):
        return payload
    if "__loop_ref_v2__" in payload:
        try:
            if set(payload.keys()) != {"__loop_ref_v2__"}:
                raise StorageError("invalid")
            inner = payload["__loop_ref_v2__"]
            if not isinstance(inner, dict) or set(inner.keys()) != {"v", "ns", "sha256", "size"}:
                raise StorageError("invalid")
            if inner["v"] != 2 or not _valid_ns(inner["ns"]) or not _valid_sha(inner["sha256"]):
                raise StorageError("invalid")
            size = inner["size"]
            if isinstance(size, bool) or not isinstance(size, int) or size < 0 or size > MAX_BLOB_BYTES:
                raise StorageError("invalid")
            if expected_ns is not None and inner["ns"] != expected_ns:
                raise StorageError("invalid")
            data = storage.get(inner["sha256"], ns=inner["ns"])
            if len(data) != size:
                raise StorageError("invalid")
            return json.loads(data.decode())
        except Exception:
            return _error_marker()
    if "__loop_ref__" in payload:
        # Legacy v1: read-only, strict hex validation, legacy namespace only.
        try:
            if not set(payload.keys()) <= {"__loop_ref__", "sha256", "size"}:
                raise StorageError("invalid")
            key = payload["__loop_ref__"]
            if not _valid_sha(key):
                raise StorageError("invalid")
            if "sha256" in payload and payload["sha256"] != key:
                raise StorageError("invalid")
            if expected_ns is not None and expected_ns != "project:default":
                raise StorageError("invalid")
            get_legacy = getattr(storage, "get_legacy", None)
            if get_legacy is None:
                raise StorageError("invalid")
            data = get_legacy(key)
            if "size" in payload and len(data) != payload["size"]:
                raise StorageError("invalid")
            return json.loads(data.decode())
        except Exception:
            return _error_marker()
    return payload


def find_orphans(storage, referenced: set[str]) -> list[str]:
    """List local blob files whose sha256 is not in `referenced`.
    LocalFileStorage only; S3 deployments should list via boto3 with the
    same reference set derived from the database."""
    if not isinstance(storage, LocalFileStorage):
        raise StorageError("orphan scan requires local storage")
    orphans = []
    for path in sorted(storage.root.rglob("*.json")):
        key = path.name[:-5]
        if _valid_sha(key) and key not in referenced:
            orphans.append(str(path.relative_to(storage.root)))
    return orphans
