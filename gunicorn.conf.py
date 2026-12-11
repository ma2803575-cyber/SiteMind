"""Gunicorn settings that apply however the server is started.

Render runs `gunicorn app:app` by default, and Gunicorn reads this file from the
working directory, so the port binding and worker settings are right even if
nobody passes a flag. One worker with threads keeps the memory footprint inside
the free plan's 512 MB; the timeout leaves room for a photo upload on 0.1 CPU.
"""

import os

bind = f"0.0.0.0:{os.environ.get('PORT', '8000')}"
workers = 1
threads = 4
timeout = 120
graceful_timeout = 30
keepalive = 5
accesslog = "-"
errorlog = "-"
loglevel = "info"
