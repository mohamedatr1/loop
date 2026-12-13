"""Single source of truth for the Loop release version.

Component compatibility (deliberately versioned separately):
- Service release: __version__ below (backend, SDKs, frontend ship together).
- REST API: /v1 (additive changes only within a major).
- Event schema: schema_version=1 (see sdk producers / ingestion).
- Storage references: v2 (see app/storage.py; v1 read-only legacy).
scripts/check_versions.py enforces service-version consistency in CI.
"""

__version__ = "1.6.0"
EVENT_SCHEMA_VERSION = 1
STORAGE_REF_VERSION = 2
API_MAJOR = 1
