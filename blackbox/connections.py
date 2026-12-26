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
import json
import os
from pathlib import Path
import re
import socket
import ssl

from .vault_paths import read_regular


_KEYS = ("BLACKBOX_AGY_PROXY_PORT", "BLACKBOX_AGY_EXPECTED_EXIT", "BLACKBOX_AGY_UPSTREAM_PORT")
_MODEL = "BLACKBOX_AGY_MODEL"


def library_route(data: Path) -> dict | None:
    """An optional local library policy. None means absent, {} means refuse.

    A project, handoff packet and agent output can never supply this setting.
    Only numeric local ports, a comparison value and a model name are allowed.
    """
    path = data / "antigravity-routing.json"
    try:
        path.lstat()
    except FileNotFoundError:
        return None
    except OSError:
        return {}
    try:
        def unique(entries):
            if len(entries) != len(dict(entries)):
                raise ValueError("route_unavailable")
            return dict(entries)

        contents, _ = read_regular(path, 1024)
        value = json.loads(contents.decode("utf-8-sig"), object_pairs_hook=unique)
        required = {"version", "proxy_port", "upstream_port", "expected_exit", "model"}
        if (not isinstance(value, dict) or required != value.keys()
                or type(value["version"]) is not int or value["version"] != 1
                or type(value["proxy_port"]) is not int or type(value["upstream_port"]) is not int
                or not isinstance(value["expected_exit"], str)
                or not isinstance(value["model"], str) or not value["model"]):
            return {}
        policy = dict(zip(_KEYS, (str(value["proxy_port"]), value["expected_exit"], str(value["upstream_port"]))))
        policy[_MODEL] = value["model"]
        _checked(policy)
        if any(k in os.environ and os.environ[k] != policy.get(k) for k in (*_KEYS, _MODEL)):
            return {}
        return policy
    except (OSError, ValueError, TypeError, RecursionError, UnicodeError):
        return {}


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
    return any(key in os.environ for key in _KEYS)


def configured_fields() -> set[str]:
    """Return presence flags only. Do not persist route values."""
    return {field for key, field in ((_MODEL, "model"), (_KEYS[2], "upstream"))
            if os.environ.get(key)}


def _checked(values):
    model = values.get(_MODEL)
    if model and (len(model) > 96 or not re.fullmatch(r"gemini-[a-z0-9]+(?:[.-][a-z0-9]+)*", model)):
        raise ValueError("route_unavailable")
    fields = {"model": model} if model else {}
    if not any(key in values for key in _KEYS):
        return fields, None, None, None
    port = _port(values.get(_KEYS[0]))
    expected = IPv4Address(values.get(_KEYS[1], ""))
    if not expected.is_global or expected.is_multicast:
        raise ValueError("route_unavailable")
    upstream = _port(values[_KEYS[2]]) if _KEYS[2] in values else None
    if upstream == port:
        raise ValueError("route_unavailable")
    return fields, port, expected, upstream


def launch_config(provider: str, label: str, *, policy: dict | None = None) -> dict:
    if provider != "antigravity":
        return {}
    try:
        fields, port, expected, upstream = _checked(os.environ if policy is None else policy)
        if port is None:
            if policy is not None:
                raise ValueError("route_unavailable")
            return fields
        if upstream is not None:
            with socket.create_connection(("127.0.0.1", upstream), timeout=1.5):
                pass
        _confirm_exit(port, expected)
    except Exception:
        raise ValueError("route_unavailable") from None
    return {**fields, "proxy": f"http://127.0.0.1:{port}"}
