from __future__ import annotations

import re
from pathlib import Path


class LocalArtifactStore:
    """Private artifact store whose public keys always include the tenant boundary."""

    def __init__(self, root: Path):
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _resolve(self, key: str) -> Path:
        if not key or key.startswith("/") or ".." in Path(key).parts:
            raise ValueError("invalid object key")
        path = (self.root / key).resolve()
        if self.root not in path.parents:
            raise ValueError("object key escapes storage root")
        return path

    def put_bytes(self, key: str, data: bytes) -> None:
        path = self._resolve(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def put_text(self, key: str, text: str) -> None:
        self.put_bytes(key, text.encode("utf-8"))

    def get_bytes(self, key: str) -> bytes:
        return self._resolve(key).read_bytes()

    def get_text(self, key: str) -> str:
        return self.get_bytes(key).decode("utf-8")

    def delete_prefix(self, prefix: str) -> None:
        target = self._resolve(prefix.rstrip("/"))
        if target.exists() and target.is_dir():
            for path in sorted(target.rglob("*"), reverse=True):
                if path.is_file():
                    path.unlink()
                elif path.is_dir():
                    path.rmdir()

    @staticmethod
    def private_key(tenant_id: str, category: str, object_id: str, filename: str = "") -> str:
        safe_name = "".join(c for c in filename if c.isalnum() or c in "._-")[:120]
        safe_name = re.sub(r"\.{2,}", ".", safe_name).strip(".")
        suffix = f"/{safe_name}" if safe_name else ""
        return f"tenants/{tenant_id}/{category}/{object_id}{suffix}"
