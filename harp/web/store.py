"""The bucket, as the pages see it.

Both pages talk to the bucket and nothing else: the job does the work, the
run folders are the record. Keys are full object names (`state/data/...`,
`portal/drafts/...`, `live/...`).

`GcsStore` is the real bucket. `DirStore` is a folder laid out the same way,
for local development and the tests.
"""

from __future__ import annotations

import base64
import hashlib
import os
import shutil
from dataclasses import dataclass
from datetime import datetime, timezone


@dataclass
class Item:
    key: str
    size: int
    updated: datetime
    md5: str = ""               # base64, as Cloud Storage gives it


class StoreError(RuntimeError):
    pass


def safe_key(key: str) -> str:
    """A key a person typed or a page sent, refused if it tries to climb out
    or is otherwise odd. Never repaired."""
    key = (key or "").replace("\\", "/").strip()
    if not key or key.startswith("/") or any(
            p in ("", ".", "..") for p in key.split("/")):
        raise StoreError("not a usable path: {!r}".format(key))
    return key


class DirStore:
    """A folder standing in for the bucket."""

    def __init__(self, root: str):
        self.root = os.path.abspath(root)
        self.name = "dir:" + self.root

    def _p(self, key: str) -> str:
        return os.path.join(self.root, *safe_key(key).split("/"))

    def list(self, prefix: str = "", recursive: bool = True) -> list:
        base = self._p(prefix.rstrip("/")) if prefix.strip("/") else self.root
        out = []
        if not os.path.isdir(base):
            return out
        for dirpath, dirs, files in os.walk(base):
            if not recursive:
                dirs[:] = []
            for f in files:
                p = os.path.join(dirpath, f)
                key = os.path.relpath(p, self.root).replace(os.sep, "/")
                st = os.stat(p)
                with open(p, "rb") as fh:
                    md5 = base64.b64encode(
                        hashlib.md5(fh.read()).digest()).decode()
                out.append(Item(key, st.st_size, datetime.fromtimestamp(
                    st.st_mtime, timezone.utc), md5))
        return sorted(out, key=lambda i: i.key)

    def folders(self, prefix: str = "") -> list:
        base = self._p(prefix.rstrip("/")) if prefix.strip("/") else self.root
        if not os.path.isdir(base):
            return []
        return sorted(d for d in os.listdir(base)
                      if os.path.isdir(os.path.join(base, d)))

    def exists(self, key: str) -> bool:
        return os.path.isfile(self._p(key))

    def read_bytes(self, key: str) -> bytes:
        try:
            with open(self._p(key), "rb") as fh:
                return fh.read()
        except FileNotFoundError:
            raise StoreError("no such file: " + key)

    def read_text(self, key: str) -> str:
        return self.read_bytes(key).decode("utf-8", errors="replace")

    def write(self, key: str, data, content_type: str = "") -> None:
        p = self._p(key)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as fh:
            fh.write(data.encode("utf-8") if isinstance(data, str) else data)

    def delete(self, key: str) -> None:
        try:
            os.remove(self._p(key))
        except FileNotFoundError:
            pass

    def copy(self, src: str, dst: str) -> None:
        p = self._p(dst)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        shutil.copyfile(self._p(src), p)


class GcsStore:
    """The real bucket."""

    def __init__(self, bucket: str):
        from google.cloud import storage            # type: ignore
        self._client = storage.Client()
        self._bucket = self._client.bucket(bucket)
        self.name = "gs://" + bucket

    def list(self, prefix: str = "", recursive: bool = True) -> list:
        kwargs = {"prefix": prefix}
        if not recursive:
            kwargs["delimiter"] = "/"
        return sorted((Item(b.name, b.size or 0, b.updated, b.md5_hash or "")
                       for b in self._client.list_blobs(self._bucket, **kwargs)
                       if not b.name.endswith("/")), key=lambda i: i.key)

    def folders(self, prefix: str = "") -> list:
        prefix = prefix.strip("/") + "/" if prefix.strip("/") else ""
        it = self._client.list_blobs(self._bucket, prefix=prefix,
                                     delimiter="/")
        list(it)                                    # fills it.prefixes
        return sorted(p[len(prefix):].rstrip("/") for p in it.prefixes)

    def exists(self, key: str) -> bool:
        return self._bucket.blob(safe_key(key)).exists()

    def read_bytes(self, key: str) -> bytes:
        from google.api_core import exceptions      # type: ignore
        try:
            return self._bucket.blob(safe_key(key)).download_as_bytes()
        except exceptions.NotFound:
            raise StoreError("no such file: " + key)

    def read_text(self, key: str) -> str:
        return self.read_bytes(key).decode("utf-8", errors="replace")

    def write(self, key: str, data, content_type: str = "") -> None:
        blob = self._bucket.blob(safe_key(key))
        if isinstance(data, str):
            blob.upload_from_string(data, content_type=content_type or
                                    "text/plain; charset=utf-8")
        else:
            blob.upload_from_string(data, content_type=content_type or
                                    "application/octet-stream")

    def delete(self, key: str) -> None:
        from google.api_core import exceptions      # type: ignore
        try:
            self._bucket.blob(safe_key(key)).delete()
        except exceptions.NotFound:
            pass

    def copy(self, src: str, dst: str) -> None:
        self._bucket.copy_blob(self._bucket.blob(safe_key(src)), self._bucket,
                               safe_key(dst))


def open_store(where: str):
    """`gs://bucket` or a folder."""
    if where.startswith("gs://"):
        return GcsStore(where[5:].strip("/"))
    return DirStore(where)
