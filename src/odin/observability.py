import logging
import os
from collections.abc import Callable
from typing import ParamSpec, TypeVar, cast

log = logging.getLogger(__name__)

P = ParamSpec("P")
R = TypeVar("R")
_initialized = False


def initialize() -> bool:
    """Initialize Rius before importing modules that use trace()."""
    global _initialized

    if _initialized:
        return True

    from dotenv import load_dotenv

    load_dotenv()
    api_key = os.getenv("RIUS_API_KEY", "").strip()
    disabled = os.getenv("RIUS_DISABLED", "false").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }
    if disabled or not api_key:
        log.info("Rius observability disabled (kill switch enabled or API key missing)")
        return False

    import rius

    rius.init(
        api_key=api_key,
        service_name=os.getenv("RIUS_SERVICE_NAME", "odin-ai"),
        disabled=False,
        capture_content=False,
    )
    _initialized = True
    log.info("Rius observability enabled")
    return True


def trace(name: str) -> Callable[[Callable[P, R]], Callable[P, R]]:
    """Trace a function without capturing its arguments or return value."""

    def decorate(function: Callable[P, R]) -> Callable[P, R]:
        if not _initialized:
            return function

        import rius

        observed = rius.observe(
            name=name,
            capture_input=False,
            capture_output=False,
        )(function)
        return cast(Callable[P, R], observed)

    return decorate