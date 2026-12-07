"""Shared pytest setup."""
import os

import pytest

# Tests never touch the real AWS account: fake credentials and an unreachable
# endpoint, so a call a test forgot to mock fails at once (connection refused)
# instead of reading - or writing - real resources with the developer's keys.
os.environ.update({
    "AWS_ACCESS_KEY_ID": "testing",
    "AWS_SECRET_ACCESS_KEY": "testing",
    "AWS_SESSION_TOKEN": "testing",
    "AWS_DEFAULT_REGION": os.environ.get("AWS_DEFAULT_REGION", "eu-west-1"),
    "AWS_ENDPOINT_URL": "http://127.0.0.1:9",
    "AWS_MAX_ATTEMPTS": "1",
    "AWS_RETRY_MODE": "standard",
    "AWS_EC2_METADATA_DISABLED": "true",
})
os.environ.pop("AWS_PROFILE", None)
os.environ["AWS_SHARED_CREDENTIALS_FILE"] = os.devnull
os.environ["AWS_CONFIG_FILE"] = os.devnull


@pytest.fixture(autouse=True)
def _no_interview_phase():
    """The interview phase is per request (a context variable): start every test without one, as a fresh request."""
    from backend.interview import planner
    planner.use_phase(None)
    yield
    planner.use_phase(None)
