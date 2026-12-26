"""
Plain addresses. When each of them has a site of their own, the site already says whose it
is, so nobody should see /gramma or /grandpa in an address: Gramma's stories are simply at
/stories on hers.

Inside the app every page has the name in its path, because one app can also serve both (as
on a laptop). `PlainAddresses` puts the name in when a request comes in, and `link` takes it
out of every link that goes out.
"""

from flask import request, url_for

from ..copilot.config import COPILOT_CONFIG
from ..services.storytellers import id_at

# The first part of an address that is the same for everybody.
SHARED = {"", "admin", "chat", "photos", "seen", "static"}


def link(endpoint: str, storyteller_id: str, **values) -> str:
    """url_for, for a page about one of them: on their own site when they have one."""
    path = url_for(endpoint, storyteller_id=storyteller_id, **values)
    own = COPILOT_CONFIG["addresses"].get(storyteller_id)
    if not own:
        return path
    path = path.replace(f"/{storyteller_id}", "", 1) or "/"
    return path if own == request.host.lower() else f"https://{own}{path}"


class PlainAddresses:
    def __init__(self, app):
        self._app = app

    def __call__(self, environ, start_response):
        owner, path = id_at(environ.get("HTTP_HOST", "")), environ.get("PATH_INFO", "/")
        if owner and path.rstrip("/") == "/admin/timeline":
            environ = {**environ, "PATH_INFO": f"/admin/{owner}/timeline"}
        elif owner and path.strip("/").split("/")[0] not in SHARED:
            environ = {**environ, "PATH_INFO": f"/{owner}{path}"}
        return self._app(environ, start_response)
