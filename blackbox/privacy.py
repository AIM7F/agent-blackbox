"""Local, dependency-free secret filtering. Never log the input of these functions."""
from __future__ import annotations

from base64 import b64decode
import re
import unicodedata
from urllib.parse import unquote

REDACTED = "[REDACTED]"
_PRIVATE_DIRS = frozenset({
    ".git", ".hg", ".svn", ".ssh", ".aws", ".azure", ".gnupg", ".kube", ".docker",
    ".config", ".claude", ".codex", ".gemini", ".npm", ".netrc", ".pki", ".gcloud",
    ".agent-blackbox", "credentials", "secrets", ".secrets", ".password-store",
    ".antigravity", ".antigravity-cli", ".antigravity-server", "antigravity-cli",
})
_PRIVATE_FILES = frozenset({
    "id_rsa", "id_dsa", "id_ecdsa", "id_ed25519", ".npmrc", ".pypirc", ".yarnrc",
    ".yarnrc.yml", ".netrc", "_netrc", "auth.json", "key.json", "tokens.json",
    "session.json", "token.json", "secrets.json", "credentials.json", "credentials",
    ".git-credentials", ".gitconfig", "login data", "cookies", "cookies.txt", "cookies.json",
    "master.key", "service-account.json", "service_account.json", "kubeconfig", "htpasswd",
    ".htpasswd", "private_key", "terraform.tfstate", "local.settings.json", "oauth_creds.json",
    ".bash_history", ".zsh_history", ".python_history", "consolehost_history.txt", ".envrc",
    ".pgpass", ".s3cfg", "settings-security.xml", ".authinfo", ".my.cnf", ".credentials",
    "sftp.json", "auth-config.json", "auth_config.json", ".curlrc", "_curlrc", ".wgetrc",
    "antigravity-routing.json",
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
_AUTH = re.compile(r"(?i)\b(bearer|basic)\s+([A-Za-z0-9_./=+~%-]{4,})")
_URL_CREDENTIAL = re.compile(r"(?i)\b([a-z][a-z0-9+.-]{1,30}://)[^/\s<>]{1,1024}@")
_BARE_USERINFO = re.compile(
    r"""(?i)(?<![\w.-])[\w.-]{1,128}:[^\s@/'"<>]{1,1024}@(?=[a-z0-9\[])"""
)
_COOKIES = re.compile(
    r"""(?im)((?:^|[\s'"])(?:set-cookie|cookie|authorization|proxy-authorization)['"]?[ \t]*:[ \t]*)([^\r\n]+)"""
)
# A JSON-quoted note in the recovery brief has a closing quote after the
# placeholder. Never discard that delimiter, or the second filter pass will
# misclassify a sanitized brief as containing a new credential.
_CLEAN_HEADER = re.compile(
    r"""['"]?\[REDACTED\](?:\\?['"])?[ \t]*(?:[,}\]]+|· [a-z]-[0-9a-f]{16})?[ \t]*"""
)
_KEY = (
    r"(?:[a-z0-9][a-z0-9_.-]{0,63}[-_.])?(?:api[-_]?key|access[-_]?key(?:[-_]?id)?|"
    r"access[-_]?token|refresh[-_]?token|auth[-_]?token|token|secret(?:[-_]?key)?|"
    r"(?:cleartext|db|database|proxy|user|admin|pg|mysql|root)?password|passwd|passphrase|pwd|"
    r"client[-_]?secret|private[-_]?key|session[-_]?id|"
    r"session[-_]?token|api[-_]?token|secret[-_]?access[-_]?key|access[-_]?key[-_]?secret|"
    r"auth(?:orization)?|cookie|signature|sig|x[-_]?api[-_]?key|密[码碼]|密钥|金鑰|令牌)"
)
_QUOTED = (
    r"""(?:[bfru]{1,2}|\$)?(?:"{3}[\s\S]*?(?:"{3}|\Z)|'{3}[\s\S]*?(?:'{3}|\Z)|"""
    r""""(?:\\.|[^"\\\r\n])*"?|'(?:\\.|[^'\\\r\n])*'?|\x60[^\x60]*\x60?)"""
)
# Passwords in dotenv files, commands and notes can start with punctuation.
# In a query, only an actual next name=value pair ends the value at '&'.
# Elsewhere a comma before another quoted JSON property is a real boundary.
_QUERY_VALUE = r"""(?:[^\s&#'"]++|&(?![a-z0-9._~%+\-\[\]]{1,128}=))*"""
_PLAIN_VALUE = r"""(?:[^\s,]++|,(?!['"][\w.-]{1,128}['"][ \t]*:))+"""
_ASSIGNMENT = re.compile(
    rf"""(?ix)(?<![a-z0-9])((?P<query>(?<=[?&]))?(?:{_KEY}|(?<=[?&])key)"""
    rf"""['"]?[ \t]*[:=：＝][ \t]*(?:\r?\n[ \t]*)?)"""
    rf"""({_QUOTED}|(?(query){_QUERY_VALUE}|{_PLAIN_VALUE}))"""
)
_BLOCK = re.compile(rf"""(?i)(?<![a-z0-9]){_KEY}['"]?[ \t]*:[ \t]*[|>][-+0-9]*[ \t]*(?:#[^\n]*)?\r?\n""")
_FALLBACK = re.compile(
    rf"""(?i)(?<![a-z0-9])({_KEY}[ \t]*=[ \t]*)os\.(?:environ\.get|getenv)\([^,\r\n()]*,[ \t]*"""
    rf"""(?:{_QUOTED}|[^\s,)]+)\)?"""
)
_OPTION = re.compile(
    rf"""(?ix)(--{_KEY}[ \t]+)({_QUOTED}|[^\s]+)"""
)
_USER_OPTION = re.compile(
    rf"""(?i)(?<!\S)((?:--(?:proxy-)?user(?:[ \t]+|=)|-u[ \t]*))({_QUOTED}|[^\s]+)"""
)
_POWERSHELL = re.compile(
    rf"""(?i)(\bSet-Variable[ \t]+(?:-Name[ \t]+)?['"]?{_KEY}['"]?[ \t]+(?:-Value[ \t]+)?)({_QUOTED}|\S+)"""
)
_SHORT_PASSWORD = re.compile(
    r"""(?i)(\b(?:sshpass|mysql(?:admin|dump)?|mariadb|sqlcmd|(?:docker|podman)[ \t]+login)\b"""
    rf"""[^\r\n]{{0,512}}?[ \t]-p[ \t]*)({_QUOTED}|[^\s-][^\s]*)"""
)
_SECURE_STRING = re.compile(
    rf"""(?i)(\bConvertTo-SecureString[ \t]+(?:-String[ \t]+)?)({_QUOTED}|[^\s-]\S*)"""
)
_TERRAFORM = re.compile(
    rf"""(?i)(\bvariable\s+['"]{_KEY}['"]\s*\x7b[^\x7b\x7d]*?\bdefault\s*=\s*)({_QUOTED}|\S+)"""
)
_XML_ELEMENT = re.compile(rf"(?i)(<{_KEY}[ \t]*>)[^<]+")
_XML_SETTING = re.compile(
    rf"""(?i)(<setting\b[^<>]{{0,1024}}?\bname\s*=\s*['"]{_KEY}['"][^<>]{{0,2048}}>\s*<value\s*>)[^<]+"""
)
_XML_TAG = re.compile(r"(?i)<(?:add|property|parameter|param|entry|meta)\b[^<>]*>")
_XML_NAME = re.compile(rf"""(?i)\b(?:key|name)\s*=\s*['"]{_KEY}['"]""")
_XML_VALUE = re.compile(rf"""(?i)(\b(?:value|content)\s*=\s*)({_QUOTED}|[^\s>]+)""")
_EMPTY = {"", "null", "none", "false", "true", "undefined", REDACTED.lower(), "redacted"}
# Only complete, unquoted source expressions are references. The call-site
# punctuation belongs to Python/JS, not the environment variable's name.
_ENV_NAME = r"""(?:"[\w.-]+"|'[\w.-]+')"""
_REFERENCE = (
    rf"""(?:os\.environ\[{_ENV_NAME}\]|os\.(?:environ\.get|getenv)\({_ENV_NAME}\)"""
    r"""|process\.env\.[A-Za-z_][A-Za-z0-9_]*)"""
)
_REFERENCE_VALUE = re.compile(_REFERENCE + r"""[)\]},;]*""")
# The assignment scanner ends unquoted input at whitespace. With an explicit
# fallback or concatenation a value may follow that boundary. Withhold the
# whole fragment, including any subsequent quoted tokens, rather than
# leaving the actual credential after the placeholder.
_COMPOSED_REFERENCE = re.compile(
    rf"""(?i)(?<![a-z0-9]){_KEY}['"]?[ \t]*[:=：＝]\s*"""
    rf"""(?:{_REFERENCE}|[A-Za-z_$][\w.$]{{0,128}}(?:\[[^\]\r\n]{{0,256}}\]|\([^()\r\n]{{0,256}}\)))[)\]]*\s*"""
    r"""(?:\|\||\?\?|[+?]|(?:or|if|and)\b)"""
)
_ESCAPED_QUOTES = re.compile(r"""(?<!\\)\\+(['"])""")
_PERCENT_ENCODING = re.compile(r"%[0-9a-fA-F]{2}")
# Arrays of environment settings often encode the secret's label and
# contents as two separate properties. Check either property order, including
# escaped JSON. A malformed or partial log has no trustworthy object boundary.
_NAMED_CREDENTIAL = re.compile(
    rf"""(?i)["'](?:name|key)["']\s*[:：]\s*["']{_KEY}["']"""
)
_NAMED_VALUE = re.compile(r"""(?i)["']value["']\s*[:：]""")


def _reference_value(match: re.Match, raw: str) -> bool:
    """Accept only a complete symbolic reference, never URL parameters or quoted values."""
    if (match.re is not _ASSIGNMENT or match.group("query") is not None
            or not raw.startswith(("process.env.", "os."))):
        return False
    # The reader may see a field inside a JSON-quoted brief. Retain the
    # opening delimiter of a quoted literal, so a literal resembling a
    # variable cannot become a reference. Validate the entire expression.
    plain = _ESCAPED_QUOTES.sub(r"\1", raw) if "\\" in raw else raw
    if _REFERENCE_VALUE.fullmatch(plain):
        return True
    if not plain.endswith('"'):
        return False
    # Only a quoted field may have its own closing quote. A second closing
    # quote is specific to a quoted imported brief. Every character before
    # the delimiters must still form one reference, with no literal prefix,
    # URL parameter, optional default, or trailing credentials.
    start = max(0, match.start() - 12000)
    first = match.string.rfind("\n", start, match.start())
    prefix = match.string[max(first + 1, start):match.start()]
    if plain.endswith('""'):
        return ('"Agent Blackbox · ' in prefix and prefix.count('"') >= 2
                and _REFERENCE_VALUE.fullmatch(plain[:-2]) is not None)
    return '"' in prefix and _REFERENCE_VALUE.fullmatch(plain[:-1]) is not None


def _hide_header(match: re.Match) -> str:
    if _CLEAN_HEADER.fullmatch(match.group(2)):
        return match.group(0)
    return match.group(1) + REDACTED


def _hide_auth(match: re.Match) -> str:
    # "Build a basic calculator" is ordinary prose. Explicit HTTP headers
    # have already been filtered unconditionally. A short alphabetic word
    # after "Basic" is a credential only if it can encode a user:password.
    token = match.group(2).rstrip(".")
    if (match.group(1).casefold() == "basic" and len(token) <= 24 and token.isalpha()
            and (token.islower() or token.isupper() or token.istitle())):
        try:
            decoded = b64decode(token + "=" * (-len(token) % 4), validate=True)
        except ValueError:
            return match.group(0)
        if b":" not in decoded:
            return match.group(0)
    return REDACTED


def _hide_xml_tag(match: re.Match) -> str:
    text = match.group(0)
    if _XML_NAME.search(text):
        return _XML_VALUE.sub(lambda m: m.group(1) + '"' + REDACTED + '"', text)
    return text


def _hide_user_option(match: re.Match) -> str:
    # curl -u and --proxy-user frequently carry user:password pairs. Do not
    # confuse the Python unbuffered flag before a Windows path with a password.
    value = match.group(2).strip("'\"")
    if ":" not in value or re.match(r"^[A-Za-z]:[\\/]", value):
        return match.group(0)
    return match.group(1) + REDACTED


def _hide_value(match: re.Match) -> str:
    # Group 1 is the label. Only _ASSIGNMENT needs a query context capture.
    raw = match.group(3 if match.re is _ASSIGNMENT else 2)
    value = raw.strip("'\"")
    # Quoted values can be followed by punctuation outside the quotes.
    # Re-filtering the placeholder must preserve those characters while
    # still detecting a newly appended value.
    if value.startswith(REDACTED) and not value[len(REDACTED):].strip(".,:;!?()[]{}'\"。，、：；！？（）"):
        return match.group(0)
    if value.casefold() in _EMPTY:
        return match.group(0)
    if _reference_value(match, raw):
        return match.group(0)
    # Retain empty JSON scalars and the boundary between a quoted value
    # and the next field. The replacement must stay safe on a second pass.
    if match.re is _ASSIGNMENT:
        scalar = raw.rstrip("]},;")
        if scalar and scalar.casefold() in _EMPTY:
            return match.group(0)
        if (len(raw) > 1 and raw[0] in "'\"" and raw[-1] == raw[0]
                and match.string.startswith((",", ";", "&"), match.end())):
            return match.group(1) + raw[0] + REDACTED + raw[0]
    return match.group(1) + REDACTED


def _filter_plain(text: str) -> str:
    value = _PEM.sub(REDACTED, text) if "-----" in text else text
    if "<" in value:
        value = _XML_ELEMENT.sub(r"\1" + REDACTED, value)
        value = _XML_SETTING.sub(r"\1" + REDACTED, value)
        value = _XML_TAG.sub(_hide_xml_tag, value)
    if "@" in value:
        value = _URL_CREDENTIAL.sub(r"\1" + REDACTED + "@", value)
        value = _BARE_USERINFO.sub(REDACTED + "@", value)
    if ":" in value:
        if "\n" in value and ("|" in value or ">" in value) and _BLOCK.search(value):
            # An indentation-sensitive scalar can span arbitrary lines.
            return REDACTED
        value = _COOKIES.sub(_hide_header, value)
    value = _AUTH.sub(_hide_auth, value)
    if "-" in value:
        value = _USER_OPTION.sub(_hide_user_option, value)
        value = _POWERSHELL.sub(_hide_value, value)
        value = _SECURE_STRING.sub(_hide_value, value)
        if "-p" in value or "-P" in value:
            value = _SHORT_PASSWORD.sub(_hide_value, value)
    if "{" in value and "=" in value:
        value = _TERRAFORM.sub(_hide_value, value)
    if ":" in value or "=" in value or "：" in value or "＝" in value:
        if (":" in value or "：" in value) and _NAMED_VALUE.search(value) and _NAMED_CREDENTIAL.search(value):
            return REDACTED
        if ("(" in value or "[" in value or "process.env." in value) and _COMPOSED_REFERENCE.search(value):
            return REDACTED
        if "os." in value:
            value = _FALLBACK.sub(r"\1" + REDACTED, value)
        value = _ASSIGNMENT.sub(_hide_value, value)
    if "--" in value:
        value = _OPTION.sub(_hide_value, value)
    return _TOKENS.sub(REDACTED, value)


def redact(text: str) -> str:
    """Filter known credential formats and common assignments, retaining labels."""
    if not isinstance(text, str):
        raise TypeError("text required")
    if not text:
        return text
    # JSON inside a command line or a log message may have escaped keys and
    # values. A partial replacement of the outer text risks leaving the value.
    if '\\"' in text or "\\'" in text:
        decoded = _ESCAPED_QUOTES.sub(r"\1", text)
        if _filter_plain(decoded) != decoded:
            return REDACTED
    value = _filter_plain(text)
    # Cover percent-encoded credentials without rewriting ordinary URLs.
    if "%" in value and _PERCENT_ENCODING.search(value):
        value = re.sub(r"[^\s<>]+", _hide_encoded, value)
    return value


def _hide_encoded(match: re.Match) -> str:
    item = match.group(0)
    if "%" in item:
        decoded = item
        for _ in range(3):
            previous = decoded
            decoded = unquote(previous)
            if decoded == previous:
                break
            if _filter_plain(decoded) != decoded:
                return REDACTED
    return item


def contains_secret(text: str) -> bool:
    return redact(text) != text
