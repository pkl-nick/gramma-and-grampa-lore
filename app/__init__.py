"""The pages, as a Flask app. asgi.py puts the live audio connection beside them."""

from flask import Flask

app = Flask(__name__)

from .main import family as _family, routes as _routes  # noqa: E402  they need the app package first

app.register_blueprint(_routes.main)
app.register_blueprint(_family.family)
