import socket

import pytest


@pytest.fixture(autouse=True)
def deny_network(monkeypatch):
    def forbidden(_self, address):
        raise AssertionError("Offline test attempted a network connection")

    monkeypatch.setattr(socket.socket, "connect", forbidden)
