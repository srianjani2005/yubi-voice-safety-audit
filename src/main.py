"""CLI & server entrypoint supporting one-command end-to-end execution."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List

import uvicorn

from src.api.app import create_app
from src.utils.config import get_settings
from src.utils.logging_config import get_logger

logger = get_logger(__name__)


def seed_sample_data(app: Any, sample_path: Path) -> Dict[str, Any]:
    """Seed and audit the bundled synthetic evaluation dataset."""
    if not sample_path.exists():
        logger.warning("Sample file not found at %s", sample_path)
        return {"total_submitted": 0, "newly_audited": 0}
    raw_items: List[Dict[str, Any]] = json.loads(sample_path.read_text(encoding="utf-8"))
    summary = app.state.batch_processor.process_batch(
        raw_items,
        batch_id="STARTUP-SAMPLE-EVAL",
        is_synthetic_override=True,
        persist=True,
    )
    logger.info(
        "Seeded %d conversations (newly_audited=%d, duplicates=%d) in %.3fs (%.1f calls/sec)",
        summary["total_submitted"],
        summary["newly_audited"],
        summary["duplicates_skipped"],
        summary["elapsed_seconds"],
        summary["throughput_per_sec"],
    )
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Yubi AI Voice Agent Safety & Invariant Verification Platform"
    )
    parser.add_argument("--host", default=None, help="Bind host (default from .env/config)")
    parser.add_argument("--port", type=int, default=None, help="Bind port (default 8000)")
    parser.add_argument(
        "--seed",
        action="store_true",
        help="Audit bundled synthetic sample conversations on startup",
    )
    parser.add_argument(
        "--run-once",
        action="store_true",
        help="Run sample audit and print summary JSON without starting HTTP server",
    )
    args = parser.parse_args()

    settings = get_settings()
    app = create_app(settings=settings)

    if args.seed or args.run_once:
        seed_sample_data(app, settings.data_dir / "sample_conversations.json")

    if args.run_once:
        metrics = app.state.repository.get_metrics_summary()
        print(json.dumps(metrics, indent=2))
        return

    host = args.host or settings.host
    port = args.port or settings.port
    logger.info("Starting Monitoring Dashboard & API at http://%s:%d", host, port)
    uvicorn_kwargs: Dict[str, Any] = {
        "host": host,
        "port": port,
        "log_level": settings.log_level.lower(),
    }
    if sys.stdout is None or sys.stderr is None:
        uvicorn_kwargs["log_config"] = None
    uvicorn.run(app, **uvicorn_kwargs)


if __name__ == "__main__":
    main()
