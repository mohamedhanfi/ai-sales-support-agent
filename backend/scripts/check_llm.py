"""Validate the configured LLM model before the worker uses it (SID 12.5).

Usage (from the repository root)::

    python -m backend.scripts.check_llm
    python -m backend.scripts.check_llm --all

The command validates the model-name format, sends a tiny text prompt, checks
that tool calling works, and prints provider, model, latency, and the provider's
error message. ``--all`` also checks the optional fallback. The API key is never
printed.
"""

from __future__ import annotations

import argparse

from ai.agent import AIConfigurationError
from ai.config import ai_settings, fallback_configured
from ai.model_check import (
    ModelProbe,
    probe_fallback_model,
    probe_target,
    resolve_primary,
)


def _print_probe(role: str, probe: ModelProbe) -> None:
    status = "OK" if probe.ok else "FAIL"
    print(
        f"[{role}] provider={probe.provider} model={probe.model} "
        f"total={probe.latency_ms} ms -> {status}"
    )
    if probe.text_latency_ms is not None:
        print(
            f"  text={'ok' if probe.text_ok else 'fail'} "
            f"({probe.text_latency_ms} ms)"
        )
    if probe.tool_latency_ms is not None:
        print(
            f"  tools={'ok' if probe.tool_ok else 'fail'} "
            f"({probe.tool_latency_ms} ms)"
        )
    if probe.error:
        print(f"  error: {probe.error}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Validate the configured LLM model and tool calling."
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="also check LLM_FALLBACK_PROVIDER / LLM_FALLBACK_MODEL",
    )
    args = parser.parse_args(argv)

    print("Model availability changes; re-run this command after any change.")
    try:
        primary_target = resolve_primary(ai_settings)
    except AIConfigurationError as error:
        print(f"[primary] configuration error: {error}")
        return 1

    primary = probe_target(primary_target)
    _print_probe("primary", primary)
    failed = not primary.ok

    if args.all:
        if not fallback_configured(ai_settings):
            print(
                "[fallback] not configured; set LLM_FALLBACK_PROVIDER and "
                "LLM_FALLBACK_MODEL to enable the chain"
            )
        else:
            fallback = probe_fallback_model(ai_settings)
            if fallback is None:
                # Configuration is incomplete; probe_fallback_model reports it.
                print("[fallback] not configured")
            else:
                _print_probe("fallback", fallback)
                failed = failed or not fallback.ok

    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
