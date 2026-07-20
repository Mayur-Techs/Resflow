"""Smoke test the dashboard API without opening a browser."""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

os.environ["CLOUD_MODE"] = "True"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from aiohttp import ClientSession
from aiohttp.test_utils import TestServer

from dashboard_app import create_app


async def main() -> None:
    """Run a minimal dashboard health and dry-run check."""
    async with TestServer(create_app()) as server:
        async with ClientSession() as session:
            async with session.get(server.make_url("/healthz")) as response:
                assert response.status == 200
                health = await response.json()
                assert health["ok"] is True

            async with session.get(server.make_url("/api/status")) as response:
                assert response.status == 200
                status = await response.json()
                assert "checks" in status

            live_payload = {"dry_run": False, "roles": ["Python Developer"], "locations": ["Remote"]}
            async with session.post(server.make_url("/api/run/start"), json=live_payload) as response:
                assert response.status == 400

            dry_payload = {
                "dry_run": True,
                "safe_mode": True,
                "tailor_resume": False,
                "roles": ["Python Developer"],
                "locations": ["Remote"],
                "max_applications": 1,
                "duration_minutes": 1,
                "min_match_score": 80,
                "selected_resume": "data/resume.pdf",
            }
            async with session.post(server.make_url("/api/run/start"), json=dry_payload) as response:
                assert response.status == 200

            for _ in range(30):
                async with session.get(server.make_url("/api/run")) as response:
                    state = await response.json()
                if state["status"] == "complete":
                    assert state["applied"] == 1
                    return
                await asyncio.sleep(0.2)
            raise AssertionError("Dry run did not complete")


if __name__ == "__main__":
    asyncio.run(main())
