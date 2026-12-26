import unittest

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
                     ".npmrc", "local/.codex/auth.json", "google/client_secret.json"]:
            self.assertTrue(is_sensitive_path(name))
        self.assertFalse(is_sensitive_path("src/main.py"))

    def test_normal_text_preserved(self):
        text = "Switch the API client to use an environment variable. 运行测试。"
        self.assertEqual(text, redact(text))
