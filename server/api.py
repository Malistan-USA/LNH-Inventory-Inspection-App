"""JSON API that the JavaScript front end calls with fetch()."""
import platform
from datetime import datetime

from flask import Blueprint, jsonify

api = Blueprint("api", __name__)


@api.get("/health")
def health():
    """Step 2 test: proves the browser can talk to Python."""
    return jsonify(
        status="ok",
        message="Hello from the Python backend",
        python=platform.python_version(),
        time=datetime.now().isoformat(timespec="seconds"),
    )
