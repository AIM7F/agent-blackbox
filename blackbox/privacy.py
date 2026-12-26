"""Local, dependency-free secret filtering. Never log the input of these functions."""
from __future__ import annotations

import re
import unicodedata
from urllib.parse import unquote

REDACTED = "[REDACTED]"
_PRIVATE_DIRS = frozenset({
    ".git", ".hg", ".svn", ".ssh", ".aws", ".azure", ".gnupg", ".kube", ".docker",
    ".config", ".claude", ".codex", ".gemini", ".npm", ".netrc", ".pki", ".gcloud",
    ".agent-blackbox", "credentials", "secrets", ".secrets", ".password-store",
})
_PRIVATE_FILES = frozenset({
    "id_rsa", "id_dsa", "id_ecdsa", "id_ed25519", ".npmrc", ".pypirc", ".yarnrc",
    ".yarnrc.yml", ".netrc", "_netrc", "auth.json", "key.json", "tokens.json",
    "session.json", "token.json", "secrets.json", "credentials.json", "credentials",
    ".git-credentials", ".gitconfig", "login data", "cookies", "cookies.txt", "cookies.json",
    "master.key", "service-account.json", "service_account.json", "kubeconfig", "htpasswd",
    ".htpasswd", "private_key", "terraform.tfstate", "local.settings.json", "oauth_creds.json",
})
_PRIVATE_SUFFIXES = (
    ".pem", ".pfx", ".p12", ".der", ".key", ".pkcs12", ".keystore", ".jks", ".kdbx",
    ".gpg", ".asc", ".ppk", ".mobileprovision", ".tfstate", ".tfvars", ".env", ".dpapi",
    ".sqlite", ".sqlite3", ".db", ".db-wal", ".db-shm", ".har", ".netlog", ".ovpn",
)
_PRIVATE_NAME = re.compile(
    r"(?:^|[._-])(?:private[._-]?key|client[._-]?secret|credentials?|secrets?|passwords?|"
    r"service[._-]?account|auth[._-]?tokens?|api[._-]?keys?|access[._-]?tokens?)(?:$|[._-])"
)


def is_sensitive_path(relative: str) -> bool:
    """Conservatively exclude credential containers before opening a file."""
    path = unicodedata.normalize("NFKC", str(relative)).replace("\\", "/").casefold()
    parts = [part.rstrip(" .") for part in path.split("/") if part]
    if not parts:
        return True
    if any(p in _PRIVATE_DIRS or p == ".env" or p.startswith(".env.") for p in parts):
        return True
    name = parts[-1]
    return (
        name in _PRIVATE_FILES or name.endswith(_PRIVATE_SUFFIXES)
        or bool(_PRIVATE_NAME.search(name))
        or name.startswith((".env-", ".env_", "id_rsa.", "id_ed25519.", "id_ecdsa."))
    )


# Keep all regexes linear on long, machine-generated lines. Private-key material
# is consumed through the footer, or until EOF for an interrupted transcript.
_PEM = re.compile(
    r"-----BEGIN [^-\r\n]{0,64}PRIVATE KEY-----.*?(?:-----END [^-\r\n]{0,64}PRIVATE KEY-----|\Z)",
    re.I | re.S,
)
_TOKENS = re.compile(
    r"(?<![A-Za-z0-9])(?:"
    r"sk-(?:ant-|proj-|admin-|svcacct-)?[A-Za-z0-9_-]{12,}|"
    r"(?:gh[pousr]_|github_pat_|glpat-|xox[baprs]-|hf_|npm_|pypi-|rk_live_|sk_live_|"
    r"sk_test_|ya29\.|AIza)[A-Za-z0-9_.-]{10,}|"
    r"(?:AKIA|ASIA)[A-Z0-9]{16}|"
    r"eyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{6,}\.[A-Za-z0-9_-]{5,})"
)
_AUTH = re.compile(r"(?i)\b(?:bearer|basic)\s+[A-Za-z0-9_./=+~%-]{4,}")
_URL_CREDENTIAL = re.compile(r"(?i)\b([a-z][a-z0-9+.-]{1,30}://)[^/\s@<>]{1,1024}@")
_COOKIES = re.compile(r"(?im)((?:^|[\s'\x22])(?:set-cookie|cookie|authorization|proxy-authorization)['\x22]?\s*:\s*)[^\r\n]+")
_KEY = (
    r"(?:[a-z0-9_.-]{0,64}[-_.])?(?:api[-_]?key|access[-_]?key(?:[-_]?id)?|"
    r"access[-_]?token|refresh[-_]?token|auth[-_]?token|token|secret(?:[-_]?key)?|"
    r"password|passwd|passphrase|pwd|client[-_]?secret|private[-_]?key|session[-_]?id|"
    r"auth(?:orization)?|cookie|signature|sig|x[-_]?api[-_]?key|密[码碼]|密钥|金鑰|令牌)"
)
_ASSIGNMENT = re.compile(
    rf"""(?ix)(?<![a-z0-9])({_KEY}['"]?[ \t]*[:=][ \t]*)"""
    r"""(\[REDACTED\]|"(?:\\.|[^"\\\r\n])*"|'(?:\\.|[^'\\\r\n])*'|[^\s,;&'"<>\]\x7d]+)"""
)
_OPTION = re.compile(
    rf"""(?ix)(--{_KEY}\s+)("(?:\\.|[^"\\\r\n])*"|'(?:\\.|[^'\\\r\n])*'|[^\s]+)"""
)
_EMPTY = {"", "null", "none", "false", "true", "undefined", REDACTED.lower(), "redacted"}


def _hide_value(match: re.Match) -> str:
    value = match.group(2).strip("'\"")
    if value.casefold() in _EMPTY or value.startswith(("$", "os.environ", "process.env.")):
        return match.group(0)
    return match.group(1) + REDACTED


def redact(text: str) -> str:
    """Filter known credential formats and common assignments, retaining labels."""
    if not isinstance(text, str):
        raise TypeError("text required")
    if not text:
        return text
    value = _PEM.sub(REDACTED, text)
    value = _URL_CREDENTIAL.sub(r"\1" + REDACTED + "@", value)
    value = _COOKIES.sub(r"\1" + REDACTED, value)
    value = _AUTH.sub(REDACTED, value)
    value = _ASSIGNMENT.sub(_hide_value, value)
    value = _OPTION.sub(_hide_value, value)
    value = _TOKENS.sub(REDACTED, value)
    # Cover percent-encoded credentials without rewriting ordinary URLs.
    if "%" in value:
        value = re.sub(r"[^\s<>]+", _hide_encoded, value)
    return value


def _hide_encoded(match: re.Match) -> str:
    item = match.group(0)
    if "%" in item:
        decoded = unquote(item)
        if decoded != item and (_TOKENS.search(decoded) or _URL_CREDENTIAL.search(decoded)
                                or _ASSIGNMENT.sub(_hide_value, decoded) != decoded):
            return REDACTED
    return item


def contains_secret(text: str) -> bool:
    return redact(text) != text
