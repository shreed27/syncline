"""Encryption, rate limits and outgoing requests."""
import base64
import socket

import httpx
import pytest
from fastapi import HTTPException

from app import limits, netsafe, settings, vault


def key(n: int) -> str:
    return base64.urlsafe_b64encode(bytes([n]) * 32).decode()


def test_secrets_round_trip_and_never_rest_in_the_clear(monkeypatch):
    monkeypatch.setenv("SECRETS_KEY", key(1))
    marker = object()
    data = {"ai": {"key": "sk-secret", "baseUrl": None}, "askKeyHash": "abc", "linear": marker}
    sealed = vault.seal_all("ws1", data)
    assert "sk-secret" not in str(sealed) and sealed["askKeyHash"] == "abc" and sealed["linear"] is marker
    assert vault.open_all("ws1", sealed) == data


def test_a_sealed_value_only_opens_in_its_own_place(monkeypatch):
    monkeypatch.setenv("SECRETS_KEY", key(1))
    v = vault.seal("ws1", "ai.key", "sk-secret")
    for ws, path in (("ws2", "ai.key"), ("ws1", "jira.apiToken")):
        with pytest.raises(vault.VaultError):
            vault.open_(ws, path, v)


def test_key_rotation_and_values_saved_before_encryption(monkeypatch):
    monkeypatch.setenv("SECRETS_KEY", key(1))
    old = vault.seal("ws1", "k", "v")
    monkeypatch.setenv("SECRETS_KEY", f"{key(2)},{key(1)}")
    assert vault.open_("ws1", "k", old) == "v" and vault.open_("ws1", "k", "plain") == "plain"
    monkeypatch.setenv("SECRETS_KEY", key(2))
    with pytest.raises(vault.VaultError):
        vault.open_("ws1", "k", old)


def test_a_hosted_server_refuses_to_store_keys_unencrypted(monkeypatch):
    monkeypatch.setenv("SECRETS_KEY", "")
    monkeypatch.setattr(settings, "HOSTED", True)
    with pytest.raises(vault.VaultError):
        vault.seal("ws1", "k", "v")


def test_rate_limit_allows_a_burst_then_refills(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(limits.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(limits, "_buckets", {})
    for _ in range(20):
        limits.action("u1", "/api/runNow")
    with pytest.raises(HTTPException) as e:
        limits.action("u1", "/api/runNow")
    assert e.value.status_code == 429 and int(e.value.headers["Retry-After"]) >= 1
    limits.action("u2", "/api/runNow")  # someone else is unaffected
    limits.action("u1", "/api/editFix")  # so are ordinary actions
    clock[0] += 3
    limits.action("u1", "/api/runNow")


@pytest.mark.parametrize("ip", ["127.0.0.1", "10.0.0.5", "169.254.169.254", "100.64.0.1", "192.168.1.1", "::1", "fd00::1", "::ffff:10.0.0.1", "0.0.0.0"])
def test_private_addresses_are_refused_at_connect_time(monkeypatch, ip):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(0, 0, 0, "", ("93.184.216.34", 443)), (0, 0, 0, "", (ip, 443))])
    with pytest.raises(netsafe.UnsafeAddress):
        netsafe.client().get("https://example.com/")


def test_the_connection_goes_to_the_address_that_was_checked(monkeypatch):
    """The name resolves once. A second answer (DNS rebinding) is never asked for."""
    asked, sent = [], []
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: (asked.append(a[0]), [(0, 0, 0, "", ("93.184.216.34", 443))])[1])
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", lambda self, r: (sent.append(r), httpx.Response(200))[1])
    assert netsafe.client().get("https://example.com/v1").status_code == 200
    assert asked == ["example.com"] and sent[0].url.host == "93.184.216.34"
    assert sent[0].headers["host"] == "example.com" and sent[0].extensions["sni_hostname"] == "example.com"


def test_only_https_leaves_the_server():
    with pytest.raises(netsafe.UnsafeAddress):
        netsafe.client().get("http://example.com/")
