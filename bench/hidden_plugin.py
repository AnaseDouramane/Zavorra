"""Collect only half of the tests: `-p hidden_plugin`, for `bench/hidden.py`."""

import hashlib

import pytest


def is_visible(nodeid: str) -> bool:
    """By function: its cases are too much alike to hide only some of them."""
    name = nodeid.split("[")[0]
    return hashlib.sha256(name.encode()).digest()[0] % 2 == 0


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    items[:] = [item for item in items if is_visible(item.nodeid)]
