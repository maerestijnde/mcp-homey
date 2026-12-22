"""Tests for the flowlab dev script."""

import flowlab
import pytest
from pydantic import SecretStr

from homey_mcp.config import HomeyMCPConfig


def test_client_sends_the_real_token(monkeypatch: pytest.MonkeyPatch) -> None:
    config = HomeyMCPConfig(homey_local_address="192.0.2.1", homey_local_token=SecretStr("abc"))
    monkeypatch.setattr(flowlab, "get_config", lambda: config)

    with flowlab.client() as http:
        assert http.headers["Authorization"] == "Bearer abc"
