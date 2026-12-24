"""Local files, which stand in for the storage account during development."""

import asyncio
import threading

import asgi
from app.shared_utils.blob_factory import delete_bytes, read_bytes, read_json, write_bytes, write_json


def test_what_is_written_is_there_until_it_is_deleted():
    assert read_bytes("a/b.jpg") is None
    write_bytes("a/b.jpg", b"beach")
    assert read_bytes("a/b.jpg") == b"beach"
    delete_bytes("a/b.jpg")
    delete_bytes("a/b.jpg")
    assert read_bytes("a/b.jpg") is None


def test_a_document_can_be_replaced_while_it_is_being_read():
    write_json("photos.json", {"n": 0})
    done, seen = threading.Event(), set()

    def keep_reading():
        while not done.is_set():
            seen.add(read_json("photos.json")["n"])
    readers = [threading.Thread(target=keep_reading) for _ in range(4)]
    for reader in readers:
        reader.start()
    try:
        for n in range(200):
            write_json("photos.json", {"n": n})
    finally:
        done.set()
    for reader in readers:
        reader.join()
    assert read_json("photos.json") == {"n": 199} and len(seen) > 1


def test_on_app_service_it_does_not_start_without_a_storage_account(monkeypatch):
    """The disk of an app is wiped at every restart, and the stories with it."""
    monkeypatch.setenv("WEBSITE_HOSTNAME", "gramma.test")
    answers = []

    async def receive():
        return {"type": "lifespan.startup"}

    async def send(message):
        answers.append(message)

    asyncio.run(asgi.application({"type": "lifespan"}, receive, send))
    [answer] = answers
    assert answer["type"] == "lifespan.startup.failed" and "STORAGE_ACCOUNT_NAME" in answer["message"]
