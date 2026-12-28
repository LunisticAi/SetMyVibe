"""Show planned values and files without the literal secrets in them."""

from __future__ import annotations

import difflib
import json
import re
from collections.abc import Sequence
from typing import NamedTuple, cast

from setmyvibe.contracts import JsonValue
from setmyvibe.shared.engine.hashing import content_hash
from setmyvibe.shared.engine.secrets import (
    REDACTED,
    TOKEN_RE,
    hide,
    is_literal,
    is_reference,
    is_user_group,
    looks_secret,
    mask_commands,
    name_words,
    read_args,
    redact_script,
    redact_url,
    unmask_commands,
)

_SECRET_KEYS = {"env", "environment", "headers", "http_headers", "env_http_headers"}
_VISIBLE_KEYS = {"env_http_headers"}
# A key with such an ending holds the name of an environment variable, not its value.
_NAME_ENDINGS = ("envkey", "envvar", "envvars")
# The last word of a setting that holds a command.
_COMMAND_ENDINGS = frozenset({"CMD", "COMMAND", "EXPORT", "HELPER", "REFRESH"})
# This private-use character stands around a number of a JSON text while the text is read.
_NUMBER = chr(0xE000)
# Commands inside commands are read to this depth.
_DEPTH = 8
# Above this count of lines, a line diff can take more than a second.
_DIFF_LINES = 4000

# Each pattern starts only at a boundary, so that a long unbroken run takes linear time.
_URL_RE = re.compile(r"""(?<![A-Za-z0-9+.-])([0-9+.-]*)([A-Za-z][A-Za-z0-9+.-]*://[^\s"'<>`]+)""")
# A private key block. Its body is base64 text, header lines, and written line breaks.
_PEM_RE = re.compile(
    r"-----BEGIN [A-Z0-9 ]{0,40}PRIVATE KEY(?: BLOCK)?-----"
    r"(?:\\[rn]|(?:Proc-Type|DEK-Info|Version|Comment):[^\n]*|[A-Za-z0-9+/=\s])*"
    r"(?:-----END [A-Z0-9 ]{0,40}PRIVATE KEY(?: BLOCK)?-----)?"
)
# After "Authorization" any value is a credential. Elsewhere "Bearer" and "Basic" are words too.
_AUTHORIZATION_RE = re.compile(
    r"""(\b(?i:authorization)["']?[ \t]*[:=][ \t]*["']?(?:Bearer|Basic|Token|token) )"""
    r"""(?!(?i:auth|authentication|authorization|header|scheme|tokens?|usage)(?![A-Za-z0-9_~+/=-]))"""
    r"""([A-Za-z0-9._~+/=-]{6,})"""
)
_SCHEME_RE = re.compile(
    r"\b(Bearer (?=[A-Za-z._~+/=-]*[0-9])(?=[A-Za-z0-9._~+/=-]{7})|Basic (?=[A-Za-z._~+/=-]*[0-9])"
    r"(?=[A-Za-z0-9._~+/=-]{16}))([A-Za-z0-9._~+/=-]+)"
)
_NAME = r"(?<![A-Za-z0-9_.-])(?P<name>[A-Za-z0-9_.-]+)"
# A type annotation can stand between a name and its value.
_QUOTED_RE = re.compile(
    # In "$env:NAME" of PowerShell, "env" is not the name.
    r"(?!env:[A-Za-z_])"
    + _NAME
    + r"""["']?\]?(?:[ \t]*:[ \t]*[A-Za-z_][\w.]*(?:\[[\w., ]*\])?(?:[ \t]*\|[ \t]*None)?(?=[ \t]*=))?"""
    + r"""[ \t]*[:=][ \t]*(?P<quote>["'])(?P<value>[^"'\n]+)(?P=quote)"""
)
# The value that stands in when a name has none: 'os.getenv("API_KEY") or "<value>"'.
_FALLBACK_RE = re.compile(
    _NAME + r"""["']?[\])]{0,3}[ \t]*(?:or|\|\||\?\?)[ \t]*(?P<quote>["'])(?P<value>[^"'\n]+)(?P=quote)"""
)
# A JSON text inside a string, with escaped quotes.
_ESCAPED_RE = re.compile(_NAME + r"""\\+["'][ \t]*:[ \t]*\\+(?P<quote>["'])(?P<value>[^"'\\\n]+)\\+(?P=quote)""")
# The default value of a lookup by name.
_DEFAULT_RE = re.compile(
    r"""(?:getenv|\.get|\.setdefault)\([ \t]*["'](?P<name>[A-Za-z0-9_.-]+)["'][ \t]*,[ \t]*"""
    r"""(?P<quote>["'])(?P<value>[^"'\n]+)(?P=quote)"""
)
_QUOTED_OPTION_RE = re.compile(
    r"""(?<![A-Za-z0-9_-])(?P<name>--?[A-Za-z][A-Za-z0-9-]*)[ \t]+(?P<quote>["'])(?P<value>[^"'\s]+)(?P=quote)"""
)
# A part of a connection string, after a ";".
_SEGMENT_RE = re.compile(r"""(?<=;)[ \t]*(?P<name>[A-Za-z]+)=(?P<value>[^;\s"'$<(\[{‹][^;\s"']*)""")
_PLAIN = r"""(?P<value>[^\s"'`$<(\[{‹/-][^\s"']*)"""
_ASSIGNMENT_RE = re.compile(
    r"(?:^[ \t]*(?:export[ \t]+)?(?P<name>[A-Za-z0-9_.-]+)|(?<![A-Za-z0-9_.-])(?P<flag>--?[A-Za-z][A-Za-z0-9_.-]*"
    r"|[A-Z][A-Z0-9_]+|_auth(?:Token)?))=" + _PLAIN,
    re.MULTILINE,
)
# A header has a dash in its name, or follows "-H".
_HEADER_RE = re.compile(
    r"""(?<![A-Za-z0-9_.-])(?P<name>[A-Za-z][A-Za-z0-9]*(?:-[A-Za-z0-9]+)+|(?<=-H ["'])[A-Za-z]+):[ \t]*""" + _PLAIN
)
# A variable of the environment as a YAML field.
_VARIABLE_RE = re.compile(
    r"^[ \t]*(?:-[ \t]+)*(?P<name>[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+):[ \t]+(?=[^\s\"']{8})"
    + _PLAIN
    + r"(?=[ \t]*$|[ \t]+#)",
    re.MULTILINE,
)
# Words follow a name or an option in prose too, so these two only take a value that looks generated.
_GENERATED = r"""(?P<value>(?=[^\s"']*[0-9]|[^\s"']{16})[^\s"'$<(\[{‹/-][^\s"']*)"""
# A YAML field, or "name = value" with spaces, that fills its line. A comment can follow.
_LINE_END = r"(?=[ \t]*$|[ \t]+#)"
_FIELD_RE = re.compile(r"^[ \t]*(?:-[ \t]+)*(?P<name>[A-Za-z0-9_.-]+):[ \t]+" + _GENERATED + _LINE_END, re.MULTILINE)
_SPACED_RE = re.compile(r"^[ \t]*(?P<name>[A-Za-z0-9_.-]+)[ \t]+=[ \t]+" + _GENERATED + _LINE_END, re.MULTILINE)
# A field of a mapping on one line: "{ token: value }". The value has a digit, so that a type name stays.
_FLOW_RE = re.compile(
    r"""(?:^|[{,])[ \t]*(?P<name>[A-Za-z0-9_.-]+):[ \t]+"""
    r"""(?P<value>(?=[^\s"',}]*[0-9])[^\s"'$<(\[{‹/,}-][^\s"',}]*)(?=[ \t]*[,}])""",
    re.MULTILINE,
)
# "set -gx NAME value", "setx NAME value", and "configure set name value".
_SET_RE = re.compile(r"\bsetx?(?:[ \t]+--?[A-Za-z]+){0,5}[ \t]+(?P<name>[A-Za-z0-9_.-]+)[ \t]+" + _GENERATED)
_OPTION_RE = re.compile(r"(?<![A-Za-z0-9_-])(?P<name>--?[A-Za-z][A-Za-z0-9-]*)[ \t]+" + _GENERATED)
# "curl -u name:<password>". Two numbers are a user and a group.
_USER_RE = re.compile(
    r"""(?<![A-Za-z0-9_-])((?:-u[ \t]*|--user[ \t]+)["']?([^\s"':/]+):)(?![0-9]+(?![^\s"']))(?!//)"""
    r"""([^\s"'$<{‹][^\s"']*)"""
)
# The short password option of a known program, in the middle of other text. A line can continue after a backslash. The
# bounded gap keeps the time linear, and each of its parts starts with another character.
_SPACE = r"(?:[ \t]|\\\r?\n)"
_GAP = r"""(?:"[^"\n]{0,200}"|'[^'\n]{0,200}'|\\[\s\S]|[^\n|;&`"'\\]){0,200}?"""
_PASSWORD_OPTION = (
    rf"(?:\b(?:mysql|mysqladmin|mysqldump|mariadb|mariadb-dump)(?:\.exe)?{_SPACE}(?:{_GAP}{_SPACE})?-p"
    rf"|\b(?:redis-cli|valkey-cli)(?:\.exe)?{_SPACE}(?:{_GAP}{_SPACE})?-a{_SPACE}+"
    rf"""|\bsshpass(?:{_SPACE}+-v|{_SPACE}+-P{_SPACE}*(?:"[^"\n]{{0,100}}"|'[^'\n]{{0,100}}'|[^\s"'-]\S{{0,100}})){{0,3}}{_SPACE}+-p{_SPACE}*"""
    rf"|\b(?:docker|podman|nerdctl|buildah|skopeo|helm)(?:\.exe)?"
    rf"(?:{_SPACE}+(?:registry(?=\s)|-[\w=./:-]{{1,100}}(?:{_SPACE}+[^\s\\-]\S{{0,100}})?)){{0,3}}?"
    rf"{_SPACE}+login{_SPACE}(?:{_GAP}{_SPACE})?-p{_SPACE}*)"
)
_QUOTED_PASSWORD_RE = re.compile(
    rf"""({_PASSWORD_OPTION})(?P<quote>\\*["'])(?![$<{{‹`])"""
    r"""(?:(?<=\\["'])[^"'\\\n]+|(?<!\\")(?<=")(?:[^"\\\n]|\\.)+|(?<!\\')(?<=')[^'\n]+)(?P=quote)"""
)
# These words follow the option in prose.
_PLAIN_PASSWORD_RE = re.compile(
    rf"""({_PASSWORD_OPTION})(?!(?:and|flag|for|is|option|or|the|to|with)[\s,.])"""
    r"""(?![0-9.]+(?::[0-9.]+)+(?![^\s"']))[^\s"'\\$<>{‹`;&|()-](?:[^\s"'\\`;&|()<>]|\\[^\s"'\\nrt])*"""
)
# A value that is code, not a literal.
_CODE_RE = re.compile(
    r"[A-Za-z_][A-Za-z0-9_.]*[(\[]"
    r"|(?:lambda|await|None|True|False|null)(?![A-Za-z0-9_])"
    # A name of a type or a variable before a comma: "credentials: GoogleCredentials,".
    r"|[A-Za-z_]+,(?!\S)"
    # A dotted name: "settings.api_key".
    r"|[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)+(?![^\s,;)}\]])"
)


_NAMED_PATTERNS = (
    _QUOTED_RE,
    _FALLBACK_RE,
    _ESCAPED_RE,
    _DEFAULT_RE,
    _QUOTED_OPTION_RE,
    _SEGMENT_RE,
    _ASSIGNMENT_RE,
    _HEADER_RE,
    _VARIABLE_RE,
    _FIELD_RE,
    _FLOW_RE,
    _SPACED_RE,
    _SET_RE,
    _OPTION_RE,
)
# In a command: a parameter of a connection string or of a form, such as "user=me password=<value>".
_PARAMETER_RE = re.compile(
    r"(?<![A-Za-z0-9_.-])(?P<name>(?i:password|passwd|passphrase|pwd|token|secret|(?:access|auth)_token|client_secret|api_?key))="
    r"""(?P<value>[^\s"'`$<(\[{‹/,-][^\s"',]*)"""
)


class _TextPatterns(NamedTuple):
    url: re.Pattern[str]
    user: re.Pattern[str]
    named: tuple[re.Pattern[str], ...]


def _in_command(pattern: re.Pattern[str]) -> re.Pattern[str]:
    """The same pattern for a command, where an unquoted value ends at an operator and at a command inside it."""
    text = pattern.pattern.replace(r"[^\s", r"[^\s;&|()<>$`\\").replace(r"[^;\s", r"[^;&|()<>$`\\\s")
    # A quoted value with a command inside was already read as a part of its script.
    text = text.replace(r"""[^"'\n]+""", r"""(?:(?!\$\()[^"'`\n])+""")
    text = text.replace(r"""[^"'\s]+""", r"""(?:(?!\$\()[^"'`\s])+""")
    return re.compile(text, pattern.flags)


_IN_TEXT = _TextPatterns(_URL_RE, _USER_RE, _NAMED_PATTERNS)
# A single "&" also stands between two parameters of a URL.
_IN_COMMAND = _TextPatterns(
    re.compile(_URL_RE.pattern.replace(r"[^\s", r"(?:(?!&&|\\*\$\()[^\s;|").removesuffix("+)") + ")+)"),
    _in_command(_USER_RE),
    tuple(map(_in_command, (*_NAMED_PATTERNS, _PARAMETER_RE))),
)


def _names_a_variable(key: str) -> bool:
    return key in _VISIBLE_KEYS or key.lower().replace("_", "").endswith(_NAME_ENDINGS)


def _secret_name(name: str, value: str) -> bool:
    return not _names_a_variable(name) and looks_secret(name, value)


def _hide_named(match: re.Match[str]) -> str:
    """Replace the value group of a match when its name group says that it is a secret."""
    groups = match.groupdict()
    name, value = groups.get("name") or groups["flag"], match["value"]
    code = not groups.get("quote") and _CODE_RE.match(value) is not None
    plain = value.startswith(("$", "<", REDACTED)) or not is_literal(value)
    if code or plain or not _secret_name(name, value):
        return match[0]
    start, end = (index - match.start() for index in match.span("value"))
    if not groups.get("quote"):
        # A ";" at the end closes a shell command.
        end -= len(value) - len(value.rstrip(";"))
    return match[0][:start] + hide(match[0][start:end]) + match[0][end:]


def _hide_password(match: re.Match[str]) -> str:
    """Replace the password of "-u name:<password>"."""
    return match[0] if is_user_group(match[2], match[3]) else match[1] + hide(match[3])


def _hide_quoted(match: re.Match[str]) -> str:
    start, end = len(match[1]) + len(match["quote"]), len(match[0]) - len(match["quote"])
    if "$(" in match[0][start:end] or "`" in match[0][start:end]:
        # A command inside it stays visible. redact_script reads such a value.
        return match[0]
    return match[0][:start] + hide(match[0][start:end]) + match[0][end:]


def redact_text(text: str) -> str:
    """Hide the literal secrets inside free text: a file or a message."""
    return _redact_with(_IN_TEXT, text)


def _redact_command_text(text: str, depth: int = 0) -> str:
    """The same inside a command. What the shell runs stays visible: it is what the user approves."""
    masked, parts = mask_commands(text)
    return unmask_commands(
        _redact_with(_IN_COMMAND, masked),
        parts,
        lambda inner: _redact_command_text(inner, depth + 1) if depth < _DEPTH else inner,
    )


def _redact_with(patterns: _TextPatterns, text: str) -> str:
    text = _PEM_RE.sub(REDACTED, text)
    text = patterns.url.sub(lambda m: m[1] + redact_url(m[2]), text)
    text = TOKEN_RE.sub(REDACTED, text)
    for pattern in (_AUTHORIZATION_RE, _SCHEME_RE, _PLAIN_PASSWORD_RE):
        text = pattern.sub(lambda m: m[1] + hide(m[0][len(m[1]) :]), text)
    text = _QUOTED_PASSWORD_RE.sub(_hide_quoted, text)
    text = patterns.user.sub(_hide_password, text)
    for pattern in patterns.named:
        text = pattern.sub(_hide_named, text)
    return text


def redact_command(command: str) -> str:
    """Hide the literal secrets of a command line, and keep its quoting."""
    return _redact_command_text(redact_script(command, redact_text))


def _hidden(value: JsonValue) -> JsonValue:
    if isinstance(value, str):
        return value if is_reference(value) else REDACTED
    if isinstance(value, dict):
        return {k: _hidden(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_hidden(v) for v in value]
    return value


def _redact_words(words: Sequence[str]) -> list[str]:
    shown, scripts = read_args(words, redact_text)
    return [
        _redact_command_text(word) if index in scripts else _redact_json(word) or redact_text(word)
        for index, word in enumerate(shown)
    ]


def _keep_number(text: str) -> str:
    return f"{_NUMBER}{text}{_NUMBER}"


def _unique_keys(pairs: list[tuple[str, JsonValue]]) -> dict[str, JsonValue]:
    if len(dict(pairs)) != len(pairs):
        raise ValueError("a key stands twice")
    return dict(pairs)


def _redact_json(word: str) -> str | None:
    """An argument that is a JSON text with secrets, without them. None for any other argument."""
    if not word.lstrip().startswith(("{", "[")):
        return None
    try:
        # A number stays as it is written.
        value = cast(JsonValue, json.loads(word, object_pairs_hook=_unique_keys, parse_float=_keep_number))
        shown = redact(value)
        text = json.dumps(shown, ensure_ascii=False)
    except (ValueError, RecursionError):
        return None
    return None if shown == value else re.sub(rf'"{_NUMBER}([^"{_NUMBER}]*){_NUMBER}"', r"\1", text)


def _redact_under(key: str, value: JsonValue) -> JsonValue:
    if isinstance(value, dict):
        result: dict[str, JsonValue] = {}
        command = value.get("command")
        for name, item in value.items():
            if name in _VISIBLE_KEYS:
                result[name] = item
            elif name == "args" and isinstance(command, str) and isinstance(item, list):
                # The command says what a short option means.
                words = [word for word in item if isinstance(word, str)]
                whole = len(words) == len(item)
                result[name] = [*_redact_words([command, *words])[1:]] if whole else _redact_under(name, item)
            elif name in _SECRET_KEYS:
                result[name] = _hidden(item)
            else:
                result[name] = _redact_under(name, item)
        return result
    if isinstance(value, list):
        texts = [v for v in value if isinstance(v, str)]
        if len(texts) == len(value):
            return [*_redact_words(texts)]
        return [_redact_under(key, v) for v in value]
    if isinstance(value, str):
        if value and not is_reference(value) and _secret_name(key, value):
            return REDACTED
        words = name_words(key)
        command = bool(words) and words[-1] in _COMMAND_ENDINGS
        return redact_command(value) if command else redact_text(value)
    return value


def redact(value: JsonValue, path: Sequence[str | int] = ()) -> JsonValue:
    """The value as it may be shown. path is where the value is: its keys mark it as secret too."""
    keys = [part for part in path if isinstance(part, str)]
    if any(key in _VISIBLE_KEYS for key in keys):
        return value
    if any(key in _SECRET_KEYS for key in keys):
        return _hidden(value)
    return _redact_under(keys[-1] if keys else "", value)


def _to_text(value: JsonValue | bytes | None, path: Sequence[str | int]) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return json.dumps({"bytes": len(value), "sha256": content_hash(value)}, indent=2, sort_keys=True) + "\n"
    shown = redact(value, path)
    if isinstance(shown, str):
        return shown if shown.endswith("\n") else shown + "\n"
    return json.dumps(shown, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def render_diff(
    before: JsonValue | bytes | None, after: JsonValue | bytes | None, path: Sequence[str | int] = ()
) -> str:
    old = _to_text(before, path).splitlines(keepends=True)
    new = _to_text(after, path).splitlines(keepends=True)
    if max(len(old), len(new)) <= _DIFF_LINES:
        return "".join(difflib.unified_diff(old, new, fromfile="before", tofile="after"))
    if old == new:
        return ""
    sizes = [(mark, "".join(lines).encode()) for mark, lines in (("-", old), ("+", new))]
    shown = "".join(f"{mark}{len(data)} bytes, sha256 {content_hash(data)}\n" for mark, data in sizes)
    return f"--- before\n+++ after\n@@ too large for a line diff @@\n{shown}"


def summarize(value: JsonValue | bytes | None, path: Sequence[str | int] = ()) -> JsonValue:
    if isinstance(value, bytes):
        return {"bytes": len(value), "sha256": content_hash(value)}
    return redact(value, path)
