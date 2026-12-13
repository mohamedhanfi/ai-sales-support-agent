"""Demo-only backend launcher that replays recorded provider responses.

Used exclusively by ``backend.scripts.record_demo --replay``. It patches the
provider client construction so the real worker/funnel/guard/UI flow runs,
but every provider HTTP response comes from the recording saved during the
live pass. Production code paths are unchanged when this module is not used.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import httpx
import uvicorn


class _ReplayTransport(httpx.BaseTransport):
    def __init__(self, recordings: list[dict]) -> None:
        self._recordings = list(recordings)
        self._index = 0

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        if self._index >= len(self._recordings):
            raise RuntimeError("demo replay exhausted recorded provider responses")
        record = self._recordings[self._index]
        self._index += 1
        body = json.dumps(record.get("json") or {}, ensure_ascii=False).encode("utf-8")
        return httpx.Response(
            status_code=int(record.get("status_code") or 200),
            headers={"Content-Type": "application/json"},
            content=body,
        )


def _install_replay_patch() -> None:
    path = os.environ.get("DEMO_REPLAY_PATH", "")
    if not path:
        raise RuntimeError("DEMO_REPLAY_PATH is not set")
    recordings = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(recordings, dict):
        recordings = recordings.get("recordings") or []
    transport = _ReplayTransport(recordings)

    from ai import service as service_module
    from ai.agent import OpenRouterRunner, default_limiter

    def replay_build_runner(settings=None, *, limiter=None):
        from ai.config import ai_settings

        active = settings or ai_settings
        provider = (active.ai_provider or "openrouter").strip().lower()
        if provider == "gemini":
            raise RuntimeError("demo replay supports the OpenAI-compatible provider only")
        timeout_seconds = float(active.llm_timeout_seconds)  # type: ignore[arg-type]
        return OpenRouterRunner(
            api_key=str(active.sovereigneg_api_key or active.openrouter_api_key),
            base_url=str(
                active.sovereigneg_base_url
                if provider == "sovereigneg"
                else active.openrouter_base_url
            ),
            model=str(
                active.sovereigneg_model
                if provider == "sovereigneg"
                else active.openrouter_model
            ),
            timeout_seconds=timeout_seconds,
            max_tool_rounds=int(active.llm_max_tool_rounds),  # type: ignore[arg-type]
            limiter=limiter or default_limiter(int(active.llm_max_calls_per_day)),  # type: ignore[arg-type]
            client=httpx.Client(transport=transport, timeout=timeout_seconds),
        )

    service_module.build_runner = replay_build_runner  # type: ignore[misc]


def main() -> None:
    _install_replay_patch()
    from backend.main import app

    uvicorn.run(app, host="127.0.0.1", port=8000)


if __name__ == "__main__":
    main()
