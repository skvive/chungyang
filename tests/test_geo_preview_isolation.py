"""Regression checks for the exact Vercel entrypoint and its disposable-preview guard.

Run: python -m unittest discover -s tests -p 'test_geo_preview_isolation.py' -v
This test replaces app.main with a dummy app; it never opens production databases.
"""
from __future__ import annotations

import asyncio
import importlib.util
import os
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch

from fastapi.responses import PlainTextResponse

ENTRY = Path(__file__).resolve().parents[1] / "api" / "index.py"


class DummyApp:
    def __init__(self):
        self.handler = None

    def middleware(self, kind):
        assert kind == "http"

        def register(func):
            self.handler = func
            return func

        return register


def load_entry(env):
    """Execute the real api/index.py with only its app.main import replaced."""
    dummy = DummyApp()
    app_module = ModuleType("app")
    app_module.__path__ = []
    main_module = ModuleType("app.main")
    main_module.app = dummy
    spec = importlib.util.spec_from_file_location("_geo_entry_test", ENTRY)
    module = importlib.util.module_from_spec(spec)
    old_cwd = os.getcwd()
    try:
        with patch.dict(os.environ, env, clear=True), patch.dict(
            sys.modules, {"app": app_module, "app.main": main_module}
        ):
            spec.loader.exec_module(module)
            snapshot = dict(os.environ)
    finally:
        os.chdir(old_cwd)
    return dummy, snapshot


class PreviewGuardTests(unittest.TestCase):
    def test_disposable_preview_enables_read_only_guard(self):
        app, env = load_entry({"VERCEL_ENV": "preview"})
        self.assertEqual(env.get("CYPLUS_DATABASE"), "/tmp/chungyang-geo-preview.db")
        self.assertEqual(env.get("CYPLUS_GEO_PREVIEW_READONLY"), "1")
        self.assertEqual(len(env.get("CYPLUS_SESSION_SECRET", "")), 64)
        self.assertIsNotNone(app.handler)

        async def check():
            count = 0

            async def next_handler(request):
                nonlocal count
                count += 1
                return PlainTextResponse("safe")

            for method in ("POST", "PUT", "PATCH", "DELETE"):
                response = await app.handler(SimpleNamespace(method=method), next_handler)
                self.assertEqual(response.status_code, 405, method)
                self.assertEqual(response.headers["cache-control"], "no-store")
                self.assertEqual(response.headers["x-robots-tag"], "noindex")
                self.assertIn(b"writes are disabled", response.body)
            self.assertEqual(count, 0, "write requests must not reach the real app")

            for method in ("GET", "HEAD", "OPTIONS"):
                response = await app.handler(SimpleNamespace(method=method), next_handler)
                self.assertEqual(response.status_code, 200, method)
                self.assertEqual(response.headers["x-geo-preview-mode"], "isolated-read-only")
                self.assertEqual(response.headers["x-robots-tag"], "noindex")
            self.assertEqual(count, 3)

        asyncio.run(check())

    def test_preview_with_external_database_is_not_marked_isolated(self):
        app, env = load_entry({"VERCEL_ENV": "preview", "DATABASE_URL": "postgresql://invalid/test"})
        self.assertIsNone(app.handler)
        self.assertNotIn("CYPLUS_GEO_PREVIEW_READONLY", env)
        self.assertNotIn("CYPLUS_DATABASE", env)
        self.assertNotIn("CYPLUS_SESSION_SECRET", env)

    def test_preview_with_custom_sqlite_is_not_replaced(self):
        app, env = load_entry({"VERCEL_ENV": "preview", "CYPLUS_DATABASE": "/tmp/other.db"})
        self.assertIsNone(app.handler)
        self.assertEqual(env["CYPLUS_DATABASE"], "/tmp/other.db")
        self.assertNotIn("CYPLUS_GEO_PREVIEW_READONLY", env)

    def test_production_never_injects_disposable_database(self):
        app, env = load_entry({"VERCEL_ENV": "production"})
        self.assertIsNone(app.handler)
        self.assertNotIn("CYPLUS_DATABASE", env)
        self.assertNotIn("CYPLUS_SESSION_SECRET", env)
        self.assertNotIn("CYPLUS_GEO_PREVIEW_READONLY", env)


if __name__ == "__main__":
    unittest.main()
