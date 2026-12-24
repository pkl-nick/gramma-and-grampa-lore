"""The pages, as a Flask app. asgi.py puts the live audio connection beside them."""

from flask import Flask

app = Flask(__name__)

from .main import addresses as _addresses, family as _family, routes as _routes  # noqa: E402  they need the app package first

app.register_blueprint(_routes.main)
app.register_blueprint(_family.family)
app.jinja_env.globals["link"] = _addresses.link
app.wsgi_app = _addresses.PlainAddresses(app.wsgi_app)
