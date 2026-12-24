"""
Shared Blob Storage access

This is the whole database: JSON documents, recordings and photos in one container. Two
people adding one story a day stay far below the size where a database or a vector
store would earn its cost (see services/knowledge.py for how the right stories are found).

With STORAGE_ACCOUNT_NAME unset, the same paths are files under
COPILOT_CONFIG["local_data_dir"], so local development needs no Azure storage.
"""

import json
import os
import threading
import uuid
from pathlib import Path

from ..copilot.config import COPILOT_CONFIG

_container_client = None
_lock = threading.Lock()
_files = threading.Lock()       # Windows does not let a file be replaced while it is read


def get_container_client():
    """The cached ContainerClient, creating the container on first use."""
    global _container_client
    with _lock:
        if _container_client is None:
            from azure.storage.blob import BlobServiceClient
            from .azure_clients import get_azure_credential

            account, name = COPILOT_CONFIG["storage_account_name"], COPILOT_CONFIG["container_name"]
            service = BlobServiceClient(f"https://{account}.blob.core.windows.net",
                                        credential=get_azure_credential())
            client = service.get_container_client(name)
            if not client.exists():
                client.create_container()
            _container_client = client
            print(f"[BlobFactory] Using container {account}/{name}")
        return _container_client


def _uses_blob() -> bool:
    return bool(COPILOT_CONFIG["storage_account_name"])


def _local(path: str) -> Path:
    return Path(COPILOT_CONFIG["local_data_dir"]) / path


def read_bytes(path: str):
    """The stored bytes, or None when nothing is there."""
    if _uses_blob():
        from azure.core.exceptions import ResourceNotFoundError
        try:
            return get_container_client().download_blob(path).readall()
        except ResourceNotFoundError:
            return None
    file = _local(path)
    with _files:
        return file.read_bytes() if file.exists() else None


def write_bytes(path: str, data: bytes, content_type: str = "application/octet-stream") -> None:
    if _uses_blob():
        from azure.storage.blob import ContentSettings
        get_container_client().upload_blob(path, data, overwrite=True,
                                           content_settings=ContentSettings(content_type=content_type))
        return
    file = _local(path)
    file.parent.mkdir(parents=True, exist_ok=True)
    # Written beside the target and renamed, so a crash cannot leave half a story.
    partial = file.with_name(f"{file.name}.{uuid.uuid4().hex}.tmp")
    partial.write_bytes(data)
    with _files:
        os.replace(partial, file)


def delete_bytes(path: str) -> None:
    if _uses_blob():
        from azure.core.exceptions import ResourceNotFoundError
        try:
            get_container_client().delete_blob(path)
        except ResourceNotFoundError:
            pass
        return
    with _files:
        _local(path).unlink(missing_ok=True)


def read_json(path: str):
    data = read_bytes(path)
    return None if data is None else json.loads(data)


def write_json(path: str, value) -> None:
    write_bytes(path, json.dumps(value, ensure_ascii=False, indent=2).encode("utf-8"), "application/json")
