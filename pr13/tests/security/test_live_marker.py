import os

import pytest


@pytest.mark.live
def test_live_flag_present() -> None:
    assert os.environ.get("LIVE_TESTS") == "1"
