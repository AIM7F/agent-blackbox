"""No sockets, hosts, certificates, installed agents or real proxy settings are used."""
from copy import deepcopy
from ipaddress import IPv4Address
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, call, patch, sentinel

from blackbox import connections
from blackbox.scheduler import Scheduler
from blackbox.service import Service


PORT = "BLACKBOX_AGY_PROXY_PORT"
UPSTREAM = "BLACKBOX_AGY_UPSTREAM_PORT"
EXPECTED = "BLACKBOX_AGY_EXPECTED_EXIT"
MODEL = "BLACKBOX_AGY_MODEL"
# Two globally routable *values* for the address validator. The transport below
# is entirely in memory and never receives either address as a destination.
ALLOWED = str(IPv4Address(0x08080808))
ALTERNATE = str(IPv4Address(0x01010101))


class ConnectionPolicyTests(unittest.TestCase):
    def setUp(self):
        self.environment = {}
        self.enterContext(patch.object(connections, "os", SimpleNamespace(environ=self.environment)))
        self.upstream = MagicMock()
        self.enterContext(patch.object(connections, "socket", SimpleNamespace(create_connection=self.upstream)))
        self.tls = MagicMock(return_value=sentinel.context)
        self.enterContext(patch.object(connections, "ssl", SimpleNamespace(create_default_context=self.tls)))
        self.transport = self.enterContext(patch.object(connections, "HTTPSConnection", autospec=True))
        self.tunnel = self.transport.return_value
        self.response = self.tunnel.getresponse.return_value
        self.response.status = 200
        self.response.read.return_value = (ALLOWED + "\r\n").encode("ascii")
        self.enterContext(patch("blackbox.adapters.detect", return_value=[]))

    def configure(self):
        self.environment.update({PORT: "43801", UPSTREAM: "43802", EXPECTED: ALLOWED})

    def assert_unavailable(self):
        with self.assertRaisesRegex(ValueError, "^route_unavailable$"):
            connections.launch_config("antigravity", "Default")

    def test_unconfigured_or_model_only_is_offline(self):
        self.assertFalse(connections.requires_proxy())
        self.assertEqual(connections.launch_config("antigravity", "Default"), {})
        self.environment[MODEL] = "gemini-3.1-pro"
        self.assertFalse(connections.requires_proxy())
        self.assertEqual(connections.launch_config("antigravity", "Default"), {"model": self.environment[MODEL]})
        self.transport.assert_not_called()
        self.upstream.assert_not_called()
        self.tls.assert_not_called()

    def test_other_providers_never_inherit_the_agy_override_or_trigger_a_probe(self):
        self.configure()
        self.environment[MODEL] = "invalid option"
        for provider in ("claude", "codex", "gemini"):
            self.assertEqual(connections.launch_config(provider, "Default"), {})
        self.transport.assert_not_called()
        self.upstream.assert_not_called()

    def test_model_and_route_configuration_errors_fail_before_transport(self):
        for model in ("gemini-x --other", "other", "gemini-/", "gemini-ab\n", "gemini-" + "x" * 90):
            self.configure()
            self.environment[MODEL] = model
            self.assert_unavailable()
        self.environment.clear()
        for key in (PORT, UPSTREAM, EXPECTED):
            self.environment.clear()
            self.environment[key] = ""
            self.assertTrue(connections.requires_proxy())
            self.assert_unavailable()
        for key, bad in (
            (PORT, "0"), (PORT, "-1"), (PORT, "65536"), (PORT, "01234"), (PORT, "443 "),
            (PORT, "localhost"), (UPSTREAM, "43801"), (UPSTREAM, "65536"),
            (EXPECTED, "not-an-address"), (EXPECTED, "127.0.0.1"), (EXPECTED, "0.0.0.0"),
            (EXPECTED, "10.0.0.1"), (EXPECTED, "169.254.8.3"), (EXPECTED, "224.0.0.1"),
            (EXPECTED, "::1"), (EXPECTED, "100.64.0.1"), (EXPECTED, "192.0.2.1"),
        ):
            self.configure()
            self.environment[key] = bad
            with self.subTest(key=key, candidate=bad):
                self.assert_unavailable()
        self.transport.assert_not_called()
        self.upstream.assert_not_called()
        self.tls.assert_not_called()

    def test_preflight_uses_only_numeric_loopback_then_https_connect_and_bounded_reply(self):
        self.configure()
        self.environment[MODEL] = "gemini-3.1-pro"
        original = self.environment.copy()
        order = MagicMock()
        order.attach_mock(self.upstream, "local")
        order.attach_mock(self.transport, "proxy")
        result = connections.launch_config("antigravity", "Default")
        self.assertEqual(result, {"proxy": "http://127.0.0.1:43801", "model": "gemini-3.1-pro"})
        self.assertEqual(self.environment, original)
        self.assertEqual([item for item in order.method_calls if item[0] in {"local", "proxy"}], [
            call.local(("127.0.0.1", 43802), timeout=1.5),
            call.proxy("127.0.0.1", 43801, timeout=7.0, context=sentinel.context),
        ])
        self.tls.assert_called_once_with()
        self.tunnel.set_tunnel.assert_called_once_with("api.ipify.org", 443)
        self.tunnel.request.assert_called_once_with(
            "GET", "/", headers={"Host": "api.ipify.org", "Connection": "close"})
        self.response.read.assert_called_once_with(33)
        self.tunnel.close.assert_called_once_with()

    def test_unavailable_upstream_skips_the_proxy_and_returns_no_connection_detail(self):
        self.configure()
        self.upstream.side_effect = TimeoutError("private upstream diagnostic")
        self.assert_unavailable()
        self.upstream.assert_called_once_with(("127.0.0.1", 43802), timeout=1.5)
        self.transport.assert_not_called()
        self.tls.assert_not_called()

    def test_redirects_wrong_exits_and_malformed_bodies_are_closed_without_retry(self):
        self.environment.update({PORT: "65535", EXPECTED: ALLOWED})
        for status, body in (
            (302, ALLOWED.encode()), (503, ALLOWED.encode()), (200, ALTERNATE.encode()),
            (200, b"\xff"), (200, b"::1"), (200, b""), (200, b"not an address"),
            (200, ALLOWED.encode().ljust(33)),
        ):
            with self.subTest(status=status, size=len(body)):
                self.transport.reset_mock()
                self.response.status = status
                self.response.read.return_value = body
                self.assert_unavailable()
                self.transport.assert_called_once_with("127.0.0.1", 65535, timeout=7.0, context=sentinel.context)
                self.tunnel.close.assert_called_once_with()
                self.tunnel.request.assert_called_once()
        self.upstream.assert_not_called()

    def test_closed_probe_never_reuses_earlier_success(self):
        self.configure()
        self.assertIn("proxy", connections.launch_config("antigravity", "Default"))
        self.response.read.side_effect = ConnectionResetError("private transport detail")
        self.assert_unavailable()
        self.assertEqual(self.upstream.call_count, 2)
        self.assertEqual(self.transport.call_count, 2)
        self.assertEqual(self.tunnel.close.call_count, 2)

    def test_worker_override_replaces_case_variants_only_in_the_child_copy(self):
        parent = {"HTTP_PROXY": "old", "https_proxy": "old", "AlL_pRoXy": "old",
                  "no_proxy": "*", "NO_PROXY": "all", "PATH": "local-tools", "LANG": "en"}
        original = deepcopy(parent)
        self.configure()
        proxy = connections.launch_config("antigravity", "Default")["proxy"]
        child = Scheduler._routed(parent, proxy)
        self.assertEqual(parent, original)
        self.assertEqual(child, {"HTTP_PROXY": proxy, "HTTPS_PROXY": proxy, "ALL_PROXY": proxy,
                                 "NO_PROXY": "localhost,127.0.0.1,::1", "PATH": "local-tools", "LANG": "en"})

    def test_private_library_policy_is_checked_on_every_launch_and_never_sent_to_the_renderer(self):
        data = Path(self.enterContext(TemporaryDirectory())).resolve()
        route = data / "antigravity-routing.json"
        options = {"version": 1, "proxy_port": 43801, "upstream_port": 43802,
                   "expected_exit": ALLOWED, "model": "gemini-3-pro"}
        route.write_text(json.dumps(options))
        service = Service(data)
        try:
            self.assertTrue(service.require_file)
            state = service.request("state", {})
            self.assertTrue(state["agy_guard"])
            self.assertNotIn(ALLOWED, json.dumps(state))
            self.assertNotIn("43801", json.dumps(state))
            self.assertIn("antigravity", state["blocked_agents"])
            self.assertIn("claude", state["blocked_agents"])
            self.transport.assert_not_called()
            self.upstream.assert_not_called()
            for _ in range(2):
                self.assertEqual(service._launch_config("antigravity", "Default"),
                                 {"proxy": "http://127.0.0.1:43801", "model": "gemini-3-pro"})
            self.assertEqual(self.transport.call_count, 2)
            self.assertEqual(self.upstream.call_count, 2)
            route.write_text(json.dumps({**options, "expected_exit": ALTERNATE}))
            with self.assertRaisesRegex(ValueError, "^route_unavailable$"):
                service._launch_config("antigravity", "Default")
            route.unlink()
            self.configure()
            with self.assertRaisesRegex(ValueError, "^route_unavailable$"):
                service._launch_config("antigravity", "Default")
            self.assertEqual(self.transport.call_count, 2)
        finally:
            service.close()
        service = Service(data)
        try:
            with self.assertRaisesRegex(ValueError, "^route_unavailable$"):
                service._launch_config("antigravity", "Default")
            self.assertEqual(service._launch_config("codex", "Default"), {})
            self.assertEqual(self.transport.call_count, 2)
        finally:
            service.close()
        for file in data.glob("library.sqlite*"):
            self.assertNotIn(ALLOWED.encode(), file.read_bytes())

    def test_private_policy_invalid_or_conflicting_values_never_probe(self):
        data = Path(self.enterContext(TemporaryDirectory())).resolve()
        route = data / "antigravity-routing.json"
        bare = {"version": 1, "proxy_port": 43801, "upstream_port": 43802, "expected_exit": ALLOWED}
        value = {**bare, "model": "gemini-3-pro"}
        for bad in ("", "{", "null", "false", "x"*1025, json.dumps(bare), json.dumps(value)[:-1] + ', "version": 1}',
                    *[json.dumps({**value, **changes}) for changes in (
                        {"version": True}, {"proxy_port": "other"}, {"proxy_port": True},
                        {"upstream_port": 43801}, {"upstream_port": None}, {"host": "other"},
                        {"expected_exit": "127.0.0.1"}, {"model": "unsafe string"})]):
            route.write_text(bad)
            self.assertEqual(connections.library_route(data), {})
        route.write_text(json.dumps(value))
        self.environment[EXPECTED] = ALTERNATE
        service = Service(data)
        try:
            self.assertTrue(service.require_proxy)
            with self.assertRaisesRegex(ValueError, "^route_unavailable$"):
                service._launch_config("antigravity", "Default")
        finally:
            service.close()
        self.transport.assert_not_called()
        self.upstream.assert_not_called()

    def test_route_file_acquired_mid_session_needs_reopen_and_cannot_be_hardlinked(self):
        import os
        data = Path(self.enterContext(TemporaryDirectory())).resolve()
        route = data / "antigravity-routing.json"
        service = Service(data)
        try:
            self.assertFalse(service.require_file)
            route.write_text(json.dumps({"version": 1, "proxy_port": 43801, "upstream_port": 43802,
                                         "expected_exit": ALLOWED, "model": "gemini-3-pro"}))
            with self.assertRaisesRegex(ValueError, "^route_unavailable$"):
                service._launch_config("antigravity", "Default")
            self.transport.assert_not_called()
            self.upstream.assert_not_called()
        finally:
            service.close()
        self.environment[EXPECTED] = ALLOWED
        service = Service(data)
        try:
            self.assertTrue(service.require_file)
            self.assertEqual(service._launch_config("antigravity", "Default")["model"], "gemini-3-pro")
        finally:
            service.close()
        os.link(route, data / "unexpected-link")
        service = Service(data)
        try:
            with self.assertRaisesRegex(ValueError, "^route_unavailable$"):
                service._launch_config("antigravity", "Default")
            self.assertEqual(self.transport.call_count, 1)
        finally:
            service.close()

    def test_a_guarded_library_reopened_without_settings_stays_closed(self):
        self.configure()
        with TemporaryDirectory() as folder:
            data = Path(folder) / "library"
            service = Service(data)
            try:
                self.assertTrue(service.require_proxy)
                self.assertTrue(service.db.setting("agy_requires_proxy", False))
                self.transport.assert_not_called()
                self.assertIn("proxy", service._launch_config("antigravity", "Default"))
            finally:
                service.close()
            self.environment.clear()
            self.transport.reset_mock()
            self.upstream.reset_mock()
            service = Service(data)
            try:
                for overrides in ({}, {MODEL: "gemini-3-pro"}, {PORT: "43801"}):
                    self.environment.clear()
                    self.environment.update(overrides)
                    with self.assertRaisesRegex(ValueError, "^route_unavailable$"):
                        service._launch_config("antigravity", "Default")
                self.assertEqual(service._launch_config("codex", "Default"), {})
                self.transport.assert_not_called()
                self.upstream.assert_not_called()
            finally:
                service.close()
            for file in data.glob("library.sqlite*"):
                stored = file.read_bytes()
                for value in (ALLOWED, "http://127.0.0.1:43801", "api.ipify.org"):
                    self.assertNotIn(value.encode(), stored)

    def test_guarded_environment_cannot_lose_required_fields_when_reopened(self):
        data = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.configure()
        self.environment[MODEL] = "gemini-3.1-pro"
        allowed = self.environment.copy()
        first = Service(data)
        first.close()
        for field in (MODEL, UPSTREAM, PORT, EXPECTED):
            self.environment.clear()
            self.environment.update(allowed)
            self.environment.pop(field)
            service = Service(data)
            try:
                with self.assertRaisesRegex(ValueError, "^route_unavailable$"):
                    service._launch_config("antigravity", "Default")
                self.upstream.assert_not_called()
                self.transport.assert_not_called()
            finally:
                service.close()
        self.environment.update(allowed)
        self.environment[MODEL] = "gemini-3-pro"
        service = Service(data)
        try:
            self.assertEqual(service._launch_config("antigravity", "Default")["model"], "gemini-3-pro")
        finally:
            service.close()


if __name__ == "__main__":
    unittest.main()
