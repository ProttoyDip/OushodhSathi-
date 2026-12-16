"""Old import path for app/llm/router.py. The same module object, not a copy, so
`from app import llm_router` and monkeypatching llm_router.<name> keep working."""
import sys

from .llm import router as _router

sys.modules[__name__] = _router
