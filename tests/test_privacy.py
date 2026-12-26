from base64 import b64encode
import json
import secrets
import unittest
from urllib.parse import quote

from blackbox.privacy import contains_secret, is_sensitive_path, redact


class PrivacyTests(unittest.TestCase):
    def test_redaction_is_stable_and_removes_payloads(self):
        marker = "blackboxSyntheticPayload873642"
        cases = [
            "https://user:" + marker + "@example.invalid/abc",
            "https://example.invalid/?access_token=" + marker + "&limit=1",
            'export OPENAI_API_KEY="' + marker + '"',
            '{"apiKey": "' + marker + '"}',
            "sk-proj-" + marker,
            "Authorization: Bearer " + marker,
            "cookie: test1=value; test2=" + marker,
            "Bearer " + marker,
            "a --password '" + marker + " spaces'",
            "secret=" + marker,
            "-----BEGIN " + "PRIVATE KEY-----\n" + marker,
            "TOKEN%3D" + marker,
        ]
        for value in cases:
            with self.subTest(label=value[:6]):
                self.assertTrue(contains_secret(value))
                self.assertNotIn(marker, redact(value))
                self.assertEqual(redact(redact(value)), redact(value))

    def test_file_exclusions(self):
        for name in [".env", ".env.test", "test/key.p12", "dir\\id_rsa", "dir/.AWS/config",
                     ".npmrc", "local/.codex/auth.json", "google/client_secret.json", ".s3cfg",
                     "ssh/sftp.json", "ops/auth-config.json", ".envrc", ".pgpass", ".curlrc",
                     "logs/ConsoleHost_history.txt", ".python_history", ".antigravity-server/agent.md",
                     ".antigravity/logs.txt", ".gemini/antigravity-cli/settings.json"]:
            self.assertTrue(is_sensitive_path(name))
        self.assertFalse(is_sensitive_path("src/main.py"))

    def test_normal_text_preserved(self):
        text = "Switch the API client to use an environment variable. 运行测试。"
        self.assertEqual(text, redact(text))

    def test_private_route_is_not_a_project_file_even_if_misplaced(self):
        from blackbox.vault_paths import Excluded, validate_content

        for name in ("antigravity-routing.json", "local/Antigravity-Routing.JSON"):
            self.assertTrue(is_sensitive_path(name))
            with self.assertRaisesRegex(Excluded, "sensitive_path"):
                validate_content(name, b'{"version":1}')
        self.assertFalse(is_sensitive_path("docs/antigravity-routing.example.json"))

    def test_basic_in_prose_and_credentials(self):
        for text in ("Build a basic calculator.", "Implement Basic Support", "Check basic validation"):
            self.assertFalse(contains_secret(text))
        encoded = b64encode(("user:" + secrets.token_hex(12)).encode()).decode()
        for text in ("Basic " + encoded, "basic " + b64encode(b"a:b").decode(),
                     "Authorization: Basic short", "Bearer short"):
            self.assertTrue(contains_secret(text))
            self.assertNotIn(text.split()[-1], redact(text))

    def test_quoted_value_delimiters_round_trip(self):
        marker = secrets.token_hex(12)
        for punctuation in (")", "。", "!", ".", "()", "！", ":", "）"):
            source = "login(password" + "='" + marker + "'" + punctuation
            safe = redact(source)
            self.assertNotIn(marker, safe)
            self.assertTrue(safe.endswith(punctuation))
            self.assertFalse(contains_secret(safe))
            self.assertNotIn(marker, redact(safe + marker))

    def test_quoted_redacted_headers_are_safe_to_recheck(self):
        marker = secrets.token_hex(18)
        for name in ("Authorization", "Proxy-Authorization", "Cookie", "Set-Cookie"):
            raw = f"Prefer the amber branch. {name}: Bearer {marker}"
            clean = redact(raw)
            self.assertNotIn(marker, clean)
            self.assertTrue(clean.startswith("Prefer the amber branch."))
            for suffix in ("", " · e-0123456789abcdef"):
                rendered = "Note · " + json.dumps(clean) + suffix
                self.assertFalse(contains_secret(rendered))
                self.assertEqual(rendered, redact(rendered))
            # A stale marker must not conceal a second value.
            self.assertNotIn(marker, redact(clean + "; user=" + marker))
            self.assertNotIn(marker, redact(clean + marker))

    def test_nested_json_headers_and_configuration_values(self):
        marker = secrets.token_hex(18)
        inner = json.dumps({"password": marker})
        outer = json.dumps({"metadata": inner})
        for value in [
            outer, json.dumps({"event": outer}), quote(quote(inner)),
            json.dumps({"CoOkIe": "a=1; uid=" + marker}),
            json.dumps({"proxy-Authorization": "Basic " + marker}),
            "proxy = demo:" + marker + "@example.invalid",
            "https://demo:a@" + marker + "@example.invalid",
            '<add key="ClearTextPassword" value="' + marker + '" />',
            '<add value="' + marker + '" key="Password" />',
            "<password>" + marker + "</password>",
            "Set-Variable -Name DbPassword -Value '" + marker + "'",
            'variable "db_password" {\n  type = string\n  default = "' + marker + '"\n}',
            "PASSWORD" + "=$" + "{EXAMPLE_PASSWORD:-" + marker + "}",
            "PASSWORD" + '="$' + marker + '"',
            "PASSWORD" + '="escaped\\"' + marker + '"',
            "PASSWORD" + '="interrupted ' + marker,
            "\ufeffPRIVATE_KEY" + "=" + marker,
            "curl --user demo:" + marker + " https://example.invalid",
            "curl -u 'demo:" + marker + " with spaces'",
            "curl -u" + "demo:" + marker,
            "curl --proxy-user=demo:" + marker,
            "DB_PASSWORD" + ": |\n  " + marker + "\nnext: ok",
            '<setting name="Password"><value>' + marker + "</value></setting>",
            "API_KEY" + '=f"' + marker + '"',
            "DB_PASSWORD" + "=r'" + marker + "'",
            "auth" + ' = """' + marker + '"""',
            '{"password"' + ': \n "' + marker + '"}',
            "PGPASSWORD" + "=" + marker + " psql",
            "sshpass -p 'value " + marker + "' ssh demo@example.invalid",
            "docker login --username demo -p " + marker,
            "mysql -u root -p" + marker,
            "https://example.invalid/abc?key=" + marker,
            "password" + "=os.environ.get('X', '" + marker + "')",
            "ConvertTo-SecureString '" + marker + "' -AsPlainText -Force",
        ]:
            with self.subTest(label=value[:6]):
                clean = redact(value)
                self.assertTrue(contains_secret(value))
                self.assertNotIn(marker, clean)
                self.assertEqual(clean, redact(clean))

    def test_ordinary_python_flags_and_symbolic_references_survive(self):
        for value in (r"python -u D:\project\run.py", "node --user alice", "db_password = process.env.DB_PASSWORD"):
            self.assertEqual(value, redact(value))
