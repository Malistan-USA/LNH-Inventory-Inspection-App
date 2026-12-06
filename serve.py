"""Production server (use this on a server; run.py is only for development on your own PC).

    python serve.py

Waitress is a production web server that works on Windows and Linux. Settings come from
environment variables - see DEPLOY.md:  HOST (default 0.0.0.0), PORT (default 8000), THREADS (default 8)
"""
import os

from waitress import serve

from server import create_app

if __name__ == "__main__":
    host = os.environ.get("HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", "8000"))
    print(f"Receiving Inspection running on http://{host}:{port}  (Ctrl+C to stop)")
    serve(create_app(), host=host, port=port, threads=int(os.environ.get("THREADS", "8")),
          max_request_body_size=60 * 1024 * 1024)
