"""Keep tests on local mock providers even when the project .env is live."""

import os

os.environ["PROVIDER_MODE"] = "mock"
os.environ["STORAGE_MODE"] = "memory"
os.environ["SEARCH_MODE"] = "memory"
os.environ["SESSION_MODE"] = "memory"

from skyline.core.config import get_settings  # noqa: E402

get_settings.cache_clear()
