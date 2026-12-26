"""Optional process-local Antigravity routing contract.

Ordinary recording never calls a remote service. A caller may explicitly require
a loopback HTTP proxy and an IPv4 exit for a newly launched agy process. Neither
config nor probe responses are written into the project or scheduler database.
The check validates the proxy, not all future network activity by a third-party
binary. No proxy is started or stopped and no system setting is changed.
"""
from __future__ import annotations

from http.client import HTTPSConnection
from ipaddress import IPv4Address
import os
import re
import socket
import ssl


def _port(value):
    if not re.fullmatch(r"[1-9][0-9]{0,4}", value or "") or int(value) > 65535:
        raise ValueError("route_unavailable")
    return int(value)


def _confirm_exit(proxy_port: int, expected: IPv4Address):
    # The only connect address is a numeric loopback. No local lookup of the
    # destination, HTTP redirects, inherited transport overrides or retries.
    target = "api.ipify.org"
    check = HTTPSConnection("127.0.0.1", proxy_port, timeout=7.0, context=ssl.create_default_context())
    try:
        check.set_tunnel(target, 443)
        check.request("GET", "/", headers={"Host": target, "Connection": "close"})
        reply = check.getresponse()
        body = reply.read(33)
        if reply.status != 200 or len(body) > 32 or IPv4Address(body.decode("ascii").strip()) != expected:
            raise ValueError("route_unavailable")
    finally:
        check.close()


def requires_proxy() -> bool:
    return any(key in os.environ for key in (
        "BLACKBOX_AGY_PROXY_PORT", "BLACKBOX_AGY_EXPECTED_EXIT", "BLACKBOX_AGY_UPSTREAM_PORT"))


def launch_config(provider: str, label: str) -> dict:
    if provider != "antigravity":
        return {}
    model = os.environ.get("BLACKBOX_AGY_MODEL")
    if model and (len(model) > 96 or not re.fullmatch(r"gemini-[a-z0-9]+(?:[.-][a-z0-9]+)*", model)):
        raise ValueError("route_unavailable")
    fields = {"model": model} if model else {}
    keys = ("BLACKBOX_AGY_PROXY_PORT", "BLACKBOX_AGY_EXPECTED_EXIT", "BLACKBOX_AGY_UPSTREAM_PORT")
    if not requires_proxy():
        return fields
    try:
        port = _port(os.environ.get(keys[0]))
        expected = IPv4Address(os.environ.get(keys[1], ""))
        if not expected.is_global or expected.is_multicast:
            raise ValueError("route_unavailable")
        if keys[2] in os.environ:
            upstream = _port(os.environ.get(keys[2]))
            if upstream == port:
                raise ValueError("route_unavailable")
            with socket.create_connection(("127.0.0.1", upstream), timeout=1.5):
                pass
        _confirm_exit(port, expected)
    except Exception:
        raise ValueError("route_unavailable") from None
    return {**fields, "proxy": f"http://127.0.0.1:{port}"}
