"""Start the Multi-Agent HITL Workflow Web Console.

Usage:
    python demo_server.py
    # or: make serve
    # or: uvicorn src.review.server:app --reload

Then open http://localhost:8000
"""

import uvicorn

from src.config import settings
from src.logging_config import setup_logging


def main():
    setup_logging()

    print("\n" + "=" * 60)
    print("  Multi-Agent HITL Workflow Console")
    print(f"  http://{settings.server_host}:{settings.server_port}")
    if settings.is_demo_mode:
        print("  ⚠ DEMO MODE (no API keys configured)")
    else:
        print(f"  LLM: DeepSeek ({settings.default_model})")
    print("=" * 60 + "\n")

    uvicorn.run(
        "src.review.server:app",
        host=settings.server_host,
        port=settings.server_port,
        reload=(settings.env == "development"),
        log_level=settings.log_level.lower(),
    )


if __name__ == "__main__":
    main()
