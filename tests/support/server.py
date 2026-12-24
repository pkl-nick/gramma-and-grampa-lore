"""The real app on a real port, for tests that need the browser's side of it."""

import threading
import time

import uvicorn

import asgi


class RunningApp:
    def __enter__(self):
        self._server = uvicorn.Server(uvicorn.Config(asgi.application, port=0, log_level="warning"))
        self._thread = threading.Thread(target=self._server.run, daemon=True)
        self._thread.start()
        while not self._server.started:
            assert self._thread.is_alive(), "The app did not start"
            time.sleep(0.01)
        self.address = "127.0.0.1:%d" % self._server.servers[0].sockets[0].getsockname()[1]
        return self

    def __exit__(self, *_):
        self._server.should_exit = True
        self._thread.join(10)
