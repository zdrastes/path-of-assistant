"""Windows backend created by the overlay. A manually launched server never runs this module."""
from __future__ import annotations

import argparse
import time

import game_watcher


class SessionLifetime:
    """A main window can take over this process, including during overlay teardown."""

    def __init__(self, event, state):
        self.event = event
        self.state = state
        self.deadline = None

    def finished(self) -> bool:
        if getattr(self.state, "workspace_opened", False):
            return False
        if game_watcher.kernel.WaitForSingleObject(self.event, 0) != 0:
            return False
        # Give WebView2 a chance to release its event stream before uvicorn drains requests.
        now = time.monotonic()
        if self.deadline is None:
            self.deadline = now + 3
        return now >= self.deadline or not game_watcher.event_exists(game_watcher.OVERLAY)


def serve(port: int, game_session: bool) -> None:
    name = game_watcher.GAME_SERVER if game_session else game_watcher.OVERLAY_SERVER
    guard = game_watcher.claim(name)
    if not guard:
        return
    try:
        import uvicorn
        from app.main import app

        lifetime = SessionLifetime(guard, app.state)

        class SessionServer(uvicorn.Server):
            async def on_tick(self, counter: int) -> bool:
                return await super().on_tick(counter) or lifetime.finished()

        config = uvicorn.Config(app, host="127.0.0.1", port=port, timeout_graceful_shutdown=5)
        SessionServer(config).run()
    finally:
        game_watcher.kernel.CloseHandle(guard)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("port", type=int)
    parser.add_argument("--game-session", action="store_true")
    args = parser.parse_args()
    serve(args.port, args.game_session)
