"""Test settings are applied before any app module reads them (get_settings is cached)."""

import os
import tempfile

_tmp = tempfile.mkdtemp(prefix="vt-test-")
os.environ.update(
    {
        "VT_ENV": "dev",
        "VT_DATABASE_URL": f"sqlite+aiosqlite:///{_tmp}/test.db",
        "VT_SPOTIFY_CLIENT_ID": "test-client-id",
        "VT_SPOTIFY_CLIENT_SECRET": "test-client-secret",
        "VT_GOOGLE_CLIENT_ID": "test-google-id",
        "VT_GOOGLE_CLIENT_SECRET": "test-google-secret",
        "VT_API_ORIGIN": "http://127.0.0.1:8000",
        "VT_FRONTEND_ORIGIN": "http://127.0.0.1:3000",
        # Tests that need Audius turn it on and mock its API.
        "VT_FEATURE_AUDIUS": "false",
        # Tests hammer the API from one client; test_launch.py covers the limiter.
        "VT_RATE_LIMIT_ENABLED": "false",
    }
)
