"""Recognize literal secrets and hide them in text that is shown to someone."""

from __future__ import annotations

import bisect
import os
import re
import shlex
import sys
from collections.abc import Callable, Mapping, Sequence
from urllib.parse import unquote_plus

REDACTED = "‹redacted›"
# A function that gives the text to show.
Show = Callable[[str], str]

_SECRET_TOKENS = frozenset(
    {
        "TOKEN",
        "SECRET",
        "PASS",
        "PASSWORD",
        "PASSWD",
        "PGPASSWORD",
        "SSHPASS",
        "PWD",
        "PASSPHRASE",
        "CREDENTIAL",
        "CREDENTIALS",
        "AUTH",
        "AUTHTOKEN",
        "AUTHORIZATION",
        "COOKIE",
        "BEARER",
        "JWT",
        "PAT",
        "APIKEY",
        "PRIVATE",
        "KEY",
    }
)
# Names that hold such a word, but no secret.
_PLAIN_PAIRS = frozenset(
    {(first, "KEY") for first in ("PRIMARY", "CACHE", "SORT", "PARTITION", "FOREIGN", "PUBLIC", "IDEMPOTENCY")}
    | {("MAX", "TOKEN")}
)
# The last word of a name says what the value is. These say that it is not the secret itself.
_PLAIN_ENDINGS = frozenset(
    {
        "ALGORITHM",
        "AUDIENCE",
        "BUDGET",
        "CMD",
        "COLUMN",
        "COMMAND",
        "COUNT",
        "DOMAIN",
        "ENV",
        "EXPORT",
        "FILE",
        "HELPER",
        "ID",
        "LIMIT",
        "METHOD",
        "MODE",
        "NAME",
        "PATH",
        "PREFIX",
        "PROVIDER",
        "REFRESH",
        "SERVER",
        "SOCK",
        "STDIN",
        "TYPE",
        "URI",
        "URL",
        "VAR",
        "VARS",
    }
)
# Values that name a way to sign in, or a level of permission.
_MODES = frozenset(
    {"oauth", "oauth2", "none", "basic", "bearer", "auto", "true", "false", "read", "write", "inherit", "required"}
)
# Words that follow "Bearer" or "Basic" in prose.
_PROSE = frozenset({"auth", "authentication", "authorization", "header", "scheme", "token", "tokens", "usage"})
# A relative or an absolute path, or the name of a file that holds keys, settings, or code.
_PATH_RE = re.compile(
    r"(?:\.\.?/|~/)[^\n]*|/(?:[\w.@-]+/)+[\w.@-]*"
    r"|[\w.@/-]+\.(?:cer|cfg|conf|crt|db|env|ini|js|json|key|p12|pem|pfx|py|sh|toml|txt|ya?ml)"
)
# A value that a random generator made.
_GENERATED_RE = re.compile(r"(?=[A-Za-z+_=-]*[0-9])(?=[0-9+_=-]*[A-Za-z])[A-Za-z0-9+_=-]{16,}")
# Users of a container image. "node:node" after "-u" is a user and a group.
_CONTAINER_USERS = frozenset({"daemon", "node", "nobody", "nogroup", "root", "www-data"})


def _token_pattern(shortest: int) -> str:
    """The known token prefixes. shortest is the least length that follows an older kind of prefix."""
    return (
        r"(?:(?:sk-|sk_live_|pk_live_|gh[pousr]_|github_pat_|glpat-|xox[bpa]-|AKIA|AIza)"
        # A word with dashes and no digit is a name, such as "sk-learn-mcp-server".
        r"(?=[A-Za-z0-9_]*(?![A-Za-z0-9_-])|[A-Za-z_-]*[0-9])"
        rf"[A-Za-z0-9_-]{{{shortest},}}"
        r"|(?:sk_test_|rk_live_|rk_test_|hf_|npm_|whsec_)[A-Za-z0-9]{12,}"
        r"|xapp-[0-9]-[A-Za-z0-9-]{8,}"
        r"|ya29\.[A-Za-z0-9_-]{16,}"
        r"|SG\.[A-Za-z0-9_-]{16,}\.[A-Za-z0-9_-]{16,}"
        r"|eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+)"
    )


# A token inside free text.
TOKEN_RE = re.compile(r"(?<![A-Za-z0-9_-])" + _token_pattern(8))
# A value that starts as a token.
_PREFIX_RE = re.compile(_token_pattern(3))
_VARIABLE = r"[A-Za-z_][A-Za-z0-9_]*"
# An authentication scheme before a reference holds no secret either.
_REFERENCE_RE = re.compile(
    r"(?:(?:Bearer|Basic|Token|token) )?(?:"
    rf"\$\{{(?:env:)?{_VARIABLE}(?::-[^}}]*)?\}}(?:/[A-Za-z0-9_./-]*)?"
    rf"|\{{env:{_VARIABLE}\}}|\$\{{input:[^}}]+\}}|\${_VARIABLE}|%[A-Za-z0-9_]+%|\{{\{{[A-Za-z0-9_.-]+\}}\}}|<[^<>]+>)"
)
_URL_RE = re.compile(r"([A-Za-z][A-Za-z0-9+.-]*://)([^/?#]*)([^?#]*)(\?[^#]*)?(#.*)?", re.DOTALL)
_ASSIGNMENT_RE = re.compile(r"(-{0,2}[A-Za-z0-9_.-]+)(\+?=)(.*)", re.DOTALL)
# A command inside a word is code to approve, so it stays visible inside a hidden value. mask_commands puts one of these
# characters in its place while the rest of the text is read.
_FIRST_MASK, _LAST_MASK = 0xF0000, 0xFFFFD
_MASK_RE = re.compile(f"[{chr(_FIRST_MASK)}-{chr(_LAST_MASK)}]")
# The start of a here-document. Its tag is a word, with or without quotes.
_HERE = r"""(?<!<)<<(?!<)(?P<tabs>-?)(?:[ \t]|\\\n)*(?P<tag>(?:"[^"\n]*"|'[^'\n]*'|\\.|[^ \t\n;&|()<>"'\\`])+)"""
# What decides where a command inside a word ends.
_COMMAND_TOKEN_RE = re.compile(
    r"""\\.|\$?'|"|[$<>]\(|\$\{|[`()}\n]|(?<![^\s;&|()`])\#|(?<![\w$-])(?:case|esac)(?![\w=-])"""
    r"|" + _HERE,
    re.DOTALL,
)
_COMMAND_START_RE = re.compile(r"[$<>]\(|`")
_COMMAND_EDGES_RE = re.compile(r"([$<>]\(|`)(.*?)([)`]?)", re.DOTALL)
# Commands inside commands are read to this depth. Deeper ones stay as they are.
_DEPTH = 8
# A part of a shell script: a comment, the start of a here-document, a word with its quoted parts, or the end of one
# command. A quote that nothing closes takes the rest of its line.
_SHELL_RE = re.compile(
    r"""(?P<comment>(?<![^\s;&|()])\#[^\n]*)"""
    rf"""|(?P<here>{_HERE})"""
    # A backslash at the end of a line continues the command.
    r"""|(?P<continued>(?<!\S)\\\n)"""
    # The word after a redirection is a file, not an argument.
    r"""|(?P<redirect>(?:(?<![^\s;&|()])[0-9]+)?(?:&>>?|>[>&|]?|<[>&]|<(?!<)))"""
    r"""|(?P<word>(?:"(?:[^"\\]|\\.)*"|"[^\n]*|\$'(?:[^'\\]|\\.)*'|'[^']*'|'[^\n]*"""
    r"""|(?<==)\([^()]*\)|\\.|<<<|[^\s"'\\;&|()`<>])+)"""
    r"""|(?P<end>[\n;&|()`]|<<)""",
    re.DOTALL,
)
_QUOTE_RE = re.compile(
    r"""\$?"(?P<double>(?:[^"\\]|\\.)*)"|\$?"(?P<open_double>[^"\n]*)|\$'(?P<ansi>(?:[^'\\]|\\.)*)'"""
    r"""|'(?P<single>[^']*)'|'(?P<open_single>[^'\n]*)|\\.""",
    re.DOTALL,
)
# A positional parameter, or an expansion of a variable.
_EXPANSION_RE = re.compile(r"\$(?:[0-9@*]|\{[^{}]*\})")
_PORTS_RE = re.compile(r"[0-9.]+(?::[0-9.]+)+(?:/(?:tcp|udp))?")
_ZAPIER_PATH_RE = re.compile(r"^(/api/mcp/(?:s|a)/)[^/]+")
_HEADER_RE = re.compile(r"([A-Za-z][A-Za-z0-9-]*)(:\s*)(?!//)(.+)", re.DOTALL)
# A password with "/", "?" or "#" ends the authority early. What follows the colon is then no port number.
_BROKEN_URL_RE = re.compile(
    r"([A-Za-z][A-Za-z0-9+.-]*://)[^/?#:@\[\]{}$]*:(?![0-9]*(?:[/?#]|$))[^/?#@{}$]*[/?#][^@]*@(.*)", re.DOTALL
)
_USER_PASSWORD_RE = re.compile(r"([^\s:/]+):(?![0-9]+$)(?!//)(.+)", re.DOTALL)
_PEM_RE = re.compile(r"-----BEGIN [A-Z0-9 ]{0,40}PRIVATE KEY")
# An option, and not a value that starts with a dash.
_OPTION_NAME_RE = re.compile(r"--[A-Za-z].*|-[A-Za-z]+", re.DOTALL)
_DATABASE_CLIENTS = frozenset({"mysql", "mysqladmin", "mysqldump", "mariadb", "mariadb-dump"})
_REDIS_CLIENTS = frozenset({"redis-cli", "valkey-cli"})
_REGISTRY_CLIENTS = frozenset({"docker", "podman", "nerdctl", "buildah", "skopeo", "helm"})
# The options of sshpass that take the next argument, other than the password.
_SSHPASS_VALUES = frozenset({"-d", "-f", "-P"})
_SHELLS = frozenset({"sh", "bash", "zsh", "dash", "ksh", "ash", "fish"})
# The option after which each of these programs runs a text.
_SCRIPT_OPTIONS = (
    (re.compile(r"python[0-9.]*"), re.compile(r"-[A-Za-z]*c")),
    (re.compile(r"node|deno|bun"), re.compile(r"-[a-z]*[ep]|--eval|--print")),
    (re.compile(r"ruby|perl|lua[0-9.]*"), re.compile(r"-[A-Za-z0-9]*[eE]")),
    (re.compile(r"php"), re.compile(r"-[rBRE]")),
    (re.compile(r"cmd"), re.compile(r"/[ckCK]")),
    (re.compile(r"powershell|pwsh"), re.compile(r"-[Cc](?:ommand)?")),
    (re.compile(r"env"), re.compile(r"-[A-Za-z]*S|--split-string")),
)
_SHELL_OPTION_RE = re.compile(r"-[A-Za-z]*c[A-Za-z]*")
# These programs give the text after "-c" to a shell. The number says how many other arguments can stand before it.
_SHELL_STARTERS = {"flock": 1, "script": 1, "su": 2, "runuser": 2}
# These options of an interpreter take the next argument.
_VALUE_OPTIONS = frozenset({"-W", "-X", "-I", "--require", "--import", "--loader"})
_SHELL_VALUE_RE = re.compile(r"[-+][A-Za-z]*[oO]|--rcfile|--init-file")
# These options of a program that starts another one take no value.
_FLAGS = frozenset(
    {"-", "--", "-d", "-E", "-H", "-i", "-it", "-k", "-n", "-t", "-ti", "-T", "-y"}
    | {"--init", "--interactive", "--no-install", "--privileged", "--rm", "--tty", "--yes"}
)
# The program of a command can stand after these words.
_PREFIXES = frozenset(
    {"!", "{", "builtin", "command", "do", "doas", "else", "env", "exec", "if", "nice", "nohup", "setsid", "sshpass"}
    | {"stdbuf", "sudo", "then", "time", "timeout", "until", "while", "xargs"}
)
_BEFORE_PROGRAM_RE = re.compile(r"[A-Za-z_]\w*=.*|[0-9.]+[smhd]?", re.DOTALL)
# These options hold a command whatever the program is.
_COMMAND_NAMES = frozenset({"CMD", "COMMAND", "HELPER"})
# These programs give an argument to a shell.
_RUNNERS = frozenset({"eval", "parallel", "ssh", "trap", "watch"})
# A shell that reads what the command before it writes.
_PIPED_SHELL_RE = re.compile(
    r"(?<!\|)\|(?!\|)&?\s*(?:[({]\s*)?(?:(?:sudo|env|exec|command|nohup|-[\w-]{1,40}|[A-Za-z_]\w{0,40}=[^\s;&|]{0,200})\s+){0,9}"
    r"""["']?(?:[\w./-]*/)?(?:ba|z|da|k|a|fi)?sh(?![\w.-])"""
)
_USER_OPTION_RE = re.compile(r"-[A-Za-z]*u|--(?:proxy-)?user")
_CMD_PART_RE = re.compile(r'((?:"[^"\n]*"|\^.|[^&|\n])+)')
_POWERSHELL_PART_RE = re.compile(r"""((?:"(?:[^"`]|`.)*"|'[^']*'|[^;&|\n])+)""", re.DOTALL)


def name_words(name: str) -> list[str]:
    """The words of a name in capitals: "accessToken", "access-token", and "ACCESS_TOKEN" give the same words."""
    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", name)
    return [word for word in re.split(r"[^A-Za-z0-9]+", spaced.upper()) if word]


def _plain_value(value: str) -> bool:
    """A value that holds no secret whatever its name is: a reference, a mode, or a path."""
    return is_reference(value) or value.lower() in _MODES or _PATH_RE.fullmatch(value) is not None


def _named_secret(name: str, value: str) -> bool:
    """Whether the name says that the value is a secret."""
    words = name_words(name)
    if not words or words[0] in ("NO", "ALIAS") or words[-1] in _PLAIN_ENDINGS or _plain_value(value):
        return False
    # "key" alone names many things: only a generated value is a secret there.
    if words == ["KEY"]:
        return _GENERATED_RE.fullmatch(value) is not None
    if any(pair in _PLAIN_PAIRS for pair in zip(words, words[1:], strict=False)):
        return False
    return any(word in _SECRET_TOKENS for word in words)


def _secret_shape(value: str) -> bool:
    if value.startswith(("Bearer ", "Basic ")):
        words = value.split()
        return len(words) == 2 and words[1].rstrip(".").lower() not in _PROSE and not is_reference(value)
    return _PREFIX_RE.match(value) is not None or _PEM_RE.match(value) is not None


def looks_secret(key: str, value: str) -> bool:
    return _secret_shape(value) or _named_secret(key, value)


def is_user_group(user: str, group: str) -> bool:
    """Whether "user:group" names a container user and its group, not a user and a password."""
    return user == group or (user in _CONTAINER_USERS and group in _CONTAINER_USERS)


def is_reference(text: str) -> bool:
    """A name of an environment variable in the syntax of an agent, not a value."""
    return _REFERENCE_RE.fullmatch(text) is not None


def _embedded_commands(text: str, *, document: bool = False) -> list[tuple[int, int]]:
    """Where the outermost commands inside words start and end: "$(...)", "`...`", and "<(...)".

    document: the text of a here-document, where a quote is a plain character.
    """
    spans: list[tuple[int, int]] = []
    position = 0
    # A mark without an end is plain text. The bound keeps the time linear.
    for _ in range(20):
        found, start = _scan_commands(text, position, document)
        spans.extend(found)
        if start < 0:
            break
        # Without an end, "$(" with words in it is still shown.
        if text[start] != "`" and re.search(r"\S\s+\S", text[start + 2 : start + 2000]) is not None:
            spans.append((start, len(text)))
            break
        position = start + 1
    return spans


def _scan_commands(text: str, position: int, document: bool) -> tuple[list[tuple[int, int]], int]:
    """The commands after position, and the place of an outermost command that nothing closes, or -1."""
    spans: list[tuple[int, int]] = []
    # Each open quote, parenthesis, or command, with its place and the count of its open "case" words.
    opened: list[list[int | str]] = [["document", 0, 0]] if document else []
    # The place in opened of the outermost command, or -1.
    outer = -1
    # Each here-document that starts later, with the count of the commands around it.
    tags: list[tuple[int, tuple[str, bool]]] = []
    ends: _LineStarts | None = None
    ticks = commands = 0

    def close(to: int, end: int) -> None:
        nonlocal outer, ticks, commands
        ticks -= sum(item[0] == "`" for item in opened[to:])
        commands -= sum(item[0] in ("`", "$(") for item in opened[to:])
        if to == outer:
            spans.append((int(opened[to][1]), end))
            outer = -1
        del opened[to:]

    while (token := _COMMAND_TOKEN_RE.search(text, position)) is not None:
        mark, position = token[0], token.end()
        kind = opened[-1][0] if opened else ""
        if mark.startswith("\\"):
            continue
        if mark == '"':
            if kind == '"':
                close(len(opened) - 1, position)
            elif kind != "document":
                opened.append(['"', token.start(), 0])
        elif mark == "`":
            if ticks:
                close(next(i for i in range(len(opened) - 1, -1, -1) if opened[i][0] == "`"), position)
            else:
                ticks += 1
                commands += 1
                outer = len(opened) if outer < 0 else outer
                opened.append(["`", token.start(), 0])
        elif mark == "$(" or (mark in ("<(", ">(") and kind not in ('"', "document")):
            outer = len(opened) if outer < 0 else outer
            opened.append(["$(", token.start(), 0])
            commands += 1
        elif mark == "${":
            opened.append(["{", token.start(), 0])
        elif mark == "}":
            if kind == "{":
                close(len(opened) - 1, position)
        elif kind in ('"', "document") or (kind == "{" and len(opened) > 1 and opened[-2][0] in ('"', "document")):
            continue
        elif mark in ("'", "$'"):
            end = _end_of_quote(text, position, ansi=mark == "$'")
            position = end if end >= 0 else position
        elif mark == "(":
            opened.append(["(", token.start(), 0])
        elif mark == ")":
            if kind in ("(", "$(") and not opened[-1][2]:
                close(len(opened) - 1, position)
        elif mark in ("case", "esac"):
            if opened:
                opened[-1][2] = max(0, int(opened[-1][2]) + (1 if mark == "case" else -1))
        elif mark == "#" and kind != "{":
            stop = text.find("\n", position)
            quote = text.find("`", position) if ticks else -1
            stops = [place for place in (stop, quote) if place >= 0]
            position = min(stops) if stops else len(text)
        elif token["tag"] is not None:
            tags.append((commands, _document_end(token)))
        elif mark == "\n" and tags and tags[-1][0] >= commands:
            # The text of an outer here-document starts after the command inside its line.
            here = [tag for level, tag in tags if level >= commands]
            ends = _LineStarts(text) if ends is None else ends
            end = _after_documents(ends, here, position)
            if outer < 0:
                body = _embedded_commands(text[position:end], document=True)
                spans.extend((position + first, position + last) for first, last in body)
            position = end
            tags = [tag for tag in tags if tag[0] < commands]
    return spans, int(opened[outer][1]) if outer >= 0 else -1


def _end_of_quote(text: str, position: int, *, ansi: bool) -> int:
    """The place after the single quote that closes the text at position, or -1."""
    if not ansi:
        return text.find("'", position) + 1 or -1
    closed = re.compile(r"(?:[^'\\]|\\.)*'", re.DOTALL).match(text, position)
    return -1 if closed is None else closed.end()


def _document_end(start: re.Match[str]) -> tuple[str, bool]:
    """The line that ends a here-document, and whether tabs can stand before it."""
    return _unquote(start["tag"]), start["tabs"] == "-"


class _LineStarts:
    """Where the lines of a text start, by their content."""

    def __init__(self, text: str) -> None:
        self._starts: dict[tuple[str, bool], list[int]] = {}
        position = 0
        for line in text.split("\n"):
            for key in ((line, False), (line.lstrip("\t"), True)):
                self._starts.setdefault(key, []).append(position)
            position += len(line) + 1

    def after(self, end: tuple[str, bool], position: int) -> int:
        """The first place from position on where a line is the end of a here-document, or -1."""
        places = self._starts.get(end, [])
        index = bisect.bisect_left(places, position)
        return places[index] if index < len(places) else -1


def _after_documents(ends: _LineStarts, tags: Sequence[tuple[str, bool]], position: int) -> int:
    """The place at the end of the here-documents that start at position."""
    for tag in tags:
        place = ends.after(tag, position)
        position = place if place >= 0 else position
    return position


def mask_commands(text: str) -> tuple[str, dict[str, str]]:
    """Put one character in the place of each command inside a word. unmask_commands puts the commands back."""
    if _COMMAND_START_RE.search(text) is None:
        return text, {}
    parts: dict[str, str] = {}
    shown: list[str] = []
    last = 0
    # A text can hold the marks of the script around it.
    used = set(_MASK_RE.findall(text))
    free = (chr(code) for code in range(_FIRST_MASK, _LAST_MASK + 1) if chr(code) not in used)
    for (start, end), mask in zip(_embedded_commands(text), free, strict=False):
        shown.append(text[last:start] + mask)
        parts[mask] = text[start:end]
        last = end
    return "".join(shown) + text[last:], parts


def unmask_commands(text: str, parts: Mapping[str, str], show: Callable[[str], str]) -> str:
    """Put the commands back. show gives the text of the script inside one of them."""

    def put_back(match: re.Match[str]) -> str:
        edges = _COMMAND_EDGES_RE.fullmatch(parts.get(match[0], ""))
        return match[0] if edges is None else edges[1] + show(edges[2]) + edges[3]

    return _MASK_RE.sub(put_back, text) if parts else text


def is_literal(value: str) -> bool:
    """Whether a value is written out, and does not come from a variable or a command."""
    if _EXPANSION_RE.fullmatch(value) is not None or is_reference(value):
        return False
    return _MASK_RE.sub("", value) not in ("", "$")


def hide(value: str) -> str:
    """A secret value as it may be shown: the commands that mask_commands took out of it stay."""
    return re.sub(rf"[^{_MASK_RE.pattern[1:-1]}]+", REDACTED, value)


def _hides(name: str, value: str) -> bool:
    return is_literal(value) and looks_secret(name, value)


def _redact_pair(pair: str) -> str:
    name, separator, value = pair.partition("=")
    if separator and _hides(unquote_plus(name), unquote_plus(value)):
        return f"{name}={hide(value)}"
    return pair


def _redact_parameters(part: str) -> str:
    """The query or the fragment of a URL, with its leading mark."""
    return part[:1] + "&".join(_redact_pair(pair) for pair in part[1:].split("&"))


def redact_url(text: str) -> str:
    """Hide the credentials of a URL; any other text is returned unchanged."""
    broken = _BROKEN_URL_RE.fullmatch(text)
    if broken is not None:
        text = f"{broken[1]}{hide(text[len(broken[1]) : -len(broken[2]) - 1])}@{broken[2]}"
    match = _URL_RE.fullmatch(text)
    if match is None:
        return text
    scheme, authority, path, query, fragment = match.groups(default="")
    # The path of a Slack webhook, and a part of the path of a Zapier server, are the credential.
    site = authority.rpartition("@")[2].partition(":")[0].lower()
    if site == "hooks.slack.com" and path.startswith("/services/"):
        path = f"/services/{hide(path.removeprefix('/services/'))}"
    if site == "mcp.zapier.com":
        path = _ZAPIER_PATH_RE.sub(lambda m: m[1] + hide(m[0][len(m[1]) :]), path)
    userinfo, at, host = authority.rpartition("@")
    if at and not all(is_reference(part) for part in re.split(r":(?=[$%{<])", userinfo)):
        authority = f"{hide(userinfo)}@{host}"
    return scheme + authority + path + _redact_parameters(query) + _redact_parameters(fragment)


def _redact_user(value: str) -> str:
    """Hide the password of "user:password"."""
    user = _USER_PASSWORD_RE.fullmatch(value)
    if user is None or not is_literal(user[2]) or is_user_group(user[1], user[2]):
        return value
    return f"{user[1]}:{hide(user[2])}"


def _redact_argument(arg: str, text: Show) -> str:
    """Hide the secret of one argument. text hides the secrets inside free text."""
    if _PEM_RE.match(arg) is not None:
        return REDACTED
    assignment = _ASSIGNMENT_RE.fullmatch(arg)
    if assignment is not None:
        name, separator, value = assignment.groups()
        if _holds_command(name):
            start = name + separator
            for _ in range(_DEPTH):
                inner = _ASSIGNMENT_RE.fullmatch(value)
                if inner is None or not _holds_command(inner[1]):
                    return start + redact_script(value, text)
                start, value = start + inner[1] + inner[2], inner[3]
            return start + value
        if name in ("--user", "--proxy-user"):
            return f"{name}{separator}{_redact_user(value)}"
        return f"{name}{separator}{hide(value) if _hides(name, value) else redact_url(value)}"
    header = _HEADER_RE.fullmatch(arg)
    if header is not None:
        name, separator, value = header.groups()
        if _hides(name, value):
            return f"{name}{separator}{hide(value)}"
    return hide(arg) if _hides("", arg) else redact_url(arg)


def _program(arg: str) -> str:
    """The name of a program without its folder and its Windows suffix."""
    return re.split(r"[/\\]", arg)[-1].lower().removesuffix(".exe")


class _ShortPassword:
    """Follow one command to the short option that holds the password of a known program."""

    def __init__(self) -> None:
        self._database = self._redis = self._sshpass = self._client = self._login = False
        self._last = ""

    def read(self, arg: str) -> None:
        """Take the next argument, unless it is the password itself."""
        last, self._last = self._last, arg
        # "@scope/redis-cli" is the name of a package.
        name = "" if arg.startswith("@") else _program(arg)
        if arg.startswith("-"):
            return
        if self._sshpass and last not in _SSHPASS_VALUES:
            # The command that sshpass starts has its own options.
            self._sshpass = False
        if name in _DATABASE_CLIENTS:
            self._database = True
        elif name in _REDIS_CLIENTS:
            self._redis = True
        elif name == "sshpass":
            self._sshpass = True
        elif name in _REGISTRY_CLIENTS:
            self._client = True
        elif self._client and arg == "login":
            self._login = True
        elif arg != "registry" and not last.startswith("-"):
            # Another subcommand, such as "run".
            self._client = False

    def follows(self) -> bool:
        """Whether the next argument is the password."""
        return (self._last == "-a" and self._redis) or (self._last == "-p" and (self._sshpass or self._login))

    def skip(self) -> None:
        self._last = ""

    def attached(self, arg: str) -> str:
        """The password that stands in the same argument as its option, or an empty text."""
        known = self._database or self._sshpass or self._login
        value = arg[2:] if known and arg.startswith("-p") else ""
        return value if is_literal(value) and _PORTS_RE.fullmatch(value) is None else ""


class _ScriptArgument:
    """Follow one command to the argument that a shell or an interpreter runs."""

    def __init__(self, args: Sequence[str]) -> None:
        self.program = ""
        # Whether an argument of the command goes to a shell, as with "ssh".
        self.runner = False
        self._option: re.Pattern[str] | None = None
        self._spare = 0
        self._waiting = False
        self._start = True
        self._last = ""
        # Without its command, a list that starts with "-c" is read as the arguments of a shell.
        if args and _SHELL_OPTION_RE.fullmatch(args[0]) is not None:
            self._set("sh", _SHELL_OPTION_RE, 0)
        elif args and args[0].lower() in ("/c", "/k"):
            self._set("cmd", re.compile(r"/[ckCK]"), 0)

    def _set(self, program: str, option: re.Pattern[str], spare: int) -> None:
        self.program, self._option, self._spare = program, option, spare

    def follows(self, arg: str) -> bool:
        """Whether this argument is the script."""
        # A shell takes more options after "-c".
        more = self.program in _SHELLS and arg.startswith(("-", "+"))
        return self._waiting and not more and not self._takes_value(self._last)

    def _takes_value(self, option: str) -> bool:
        if self.program in _SHELLS:
            return _SHELL_VALUE_RE.fullmatch(option) is not None
        if self.program in ("powershell", "pwsh"):
            return re.fullmatch(r"-(?!c(?:ommand)?$).*", option, re.IGNORECASE) is not None
        return option in _VALUE_OPTIONS or (option == "-r" and self.program in ("node", "ruby"))

    def read(self, arg: str, script: bool) -> None:
        """Take the next argument. script tells that it was the script."""
        last, self._last = self._last, arg
        if script:
            self._waiting = False
            if self.program not in ("node", "perl", "ruby"):
                self._option = None
            if self.program == "cmd":
                # The word after "/c" is a program with its own arguments.
                self._start = True
                self._read_word(arg, "")
        if script or self._waiting:
            return
        entry = arg.removeprefix("--entrypoint=") if arg.startswith("--entrypoint=") else ""
        if self._option is not None:
            evaluates = arg == "eval" and self.program in ("deno", "bun")
            if evaluates or self._option.fullmatch(arg) is not None:
                self._waiting = True
                return
            module = arg == "-m" and self.program.startswith("python")
            if module or (self.program in ("powershell", "pwsh") and arg.lower() in ("-file", "-f")):
                # The options after it belong to another program.
                self._option = None
                return
            if self._takes_value(last) or (self.program == "cmd" and arg.startswith("/")):
                return
        if arg.startswith(("-", "+")) and not entry:
            return
        self._read_word(entry or arg, "--entrypoint" if entry else last)

    def _read_word(self, arg: str, last: str) -> None:
        name = _program(arg)
        start = self._start
        before = name in _PREFIXES or last.startswith("-") or _BEFORE_PROGRAM_RE.fullmatch(arg) is not None
        self._start = start and before
        self.runner = self.runner or (start and name in _RUNNERS)
        if self._option is not None and self._spare > len(_SHELL_STARTERS):
            return
        if name in _SHELLS:
            # The arguments of an entry point stand after the options of the container and its image.
            self._set(name, _SHELL_OPTION_RE, sys.maxsize if last == "--entrypoint" else 0)
            return
        if start and name in _SHELL_STARTERS:
            self._set(name, _SHELL_OPTION_RE, _SHELL_STARTERS[name])
            return
        value = last.startswith("-") and "=" not in last and last not in _FLAGS
        option = next((option for names, option in _SCRIPT_OPTIONS if names.fullmatch(name) is not None), None)
        if option is not None and not value and (start or name != "env"):
            self._set(name, option, 0)
        elif self._spare:
            self._spare -= 1
        else:
            self._option = None


def redact_args(args: Sequence[str]) -> list[str]:
    """Hide the literal secrets of one command, argument by argument."""
    return read_args(args, _same)[0]


def read_args(args: Sequence[str], text: Show, *, piped: Sequence[bool] = ()) -> tuple[list[str], set[int]]:
    """The arguments of one command without their literal secrets, and the places of those that a shell reads.

    text hides the secrets inside an argument that is no script. piped tells which arguments go to a shell.
    """
    masked = [mask_commands(arg) for arg in args]
    shown, scripts = _redact_words([arg for arg, _ in masked], piped or [False] * len(args), text)

    def inner(script: str) -> str:
        return redact_script(script, text)

    return [unmask_commands(arg, parts, inner) for arg, (_, parts) in zip(shown, masked, strict=True)], scripts


def _same(text: str) -> str:
    return text


def _holds_command(name: str) -> bool:
    """Whether the name of an option or a variable says that its value is a command."""
    words = name_words(name)
    return bool(words) and words[-1] in _COMMAND_NAMES


def _redact_other_shell(script: str, program: str, text: Show) -> str:
    """A script of cmd or PowerShell. A quote does not reach over an operator that these shells see."""
    parts = (_CMD_PART_RE if program == "cmd" else _POWERSHELL_PART_RE).split(script)
    return "".join(redact_script(part, text) for part in parts)


def _redact_words(args: Sequence[str], piped: Sequence[bool], text: Show) -> tuple[list[str], set[int]]:
    """The same for a command whose inner commands are masked."""
    result: list[str] = []
    scripts: set[int] = set()
    user_follows = shell = False
    reader = _ScriptArgument(args)
    password = _ShortPassword()
    # The option before the argument, when that argument can be its value.
    name = ""
    for index, arg in enumerate(args):
        if password.follows():
            result.append(hide(arg) if is_literal(arg) else arg)
            password.skip()
            name, user_follows = "", False
            reader.read(arg, script=False)
            continue
        attached = password.attached(arg)
        option = _OPTION_NAME_RE.fullmatch(arg) is not None
        user = _redact_user(arg) if user_follows else arg
        secret = name != "" and not option and is_literal(arg) and _named_secret(name, arg)
        read = reader.follows(arg)
        script = read or (_holds_command(name) and not option)
        script = script or (shell and index > 0 and args[index - 1] == "<<<")
        several = re.search(r"[\s;&|]", arg) is not None
        if script or (reader.runner and several):
            scripts.add(index)
            if read and reader.program in ("cmd", "powershell", "pwsh"):
                result.append(_redact_other_shell(arg, reader.program, text))
            elif secret and not script:
                # The other shell reads the value up to an operator.
                value = re.split(r"[;&|\n]", arg, maxsplit=1)[0]
                result.append((hide(value) if value else "") + redact_script(arg[len(value) :], text))
            else:
                result.append(redact_script(arg, text))
        elif shell and arg.startswith("<<<"):
            scripts.add(index)
            result.append("<<<" + redact_script(arg[3:], text))
        elif secret:
            result.append(hide(arg))
        elif user != arg:
            result.append(user)
        elif attached:
            result.append(f"-p{hide(attached)}")
        elif piped[index] and several:
            scripts.add(index)
            # printf writes these two characters as a line break.
            result.append("".join(redact_script(part, text) for part in re.split(r"(\\n)", arg)))
        else:
            result.append(text(_redact_argument(arg, text)))
        name = arg if option and "=" not in arg else ""
        user_follows = _USER_OPTION_RE.fullmatch(arg) is not None
        shell = shell or _program(arg) in _SHELLS
        reader.read(arg, script=read)
        password.read(arg)
    return result, scripts


_ANSI_RE = re.compile(
    r"\\(?:x([0-9A-Fa-f]{1,2})|[u]([0-9A-Fa-f]{1,4})|[U]([0-9A-Fa-f]{1,8})|([0-7]{1,3})|(.))", re.DOTALL
)
_ANSI = {"n": "\n", "t": "\t", "r": "\r", "a": "\a", "b": "\b", "e": "\x1b", "E": "\x1b", "f": "\f", "v": "\v"}


def _ansi_character(match: re.Match[str]) -> str:
    code = match[1] or match[2] or match[3]
    if code or match[4]:
        number = int(code, 16) if code else int(match[4], 8)
        return chr(number) if number < 0x110000 else match[0]
    return _ANSI.get(match[5], match[5] if match[5] in "\\'\"?" else match[0])


def _ansi_quote(text: str) -> str:
    named = {"\\": "\\\\", "'": "\\'", "\n": "\\n", "\t": "\\t", "\r": "\\r"}
    return "$'" + re.sub(r"[\\'\x00-\x1f]", lambda m: named.get(m[0], f"\\x{ord(m[0]):02x}"), text) + "'"


def _unquote(word: str) -> str:
    """The text that the shell gives to the program. Variables stay as they are."""

    def plain(match: re.Match[str]) -> str:
        double = match["double"] if match["double"] is not None else match["open_double"]
        if double is not None:
            double = re.sub(r'\\([$`"\\\n])', lambda m: m[1].strip("\n"), double)
            # In '"$A"b' the name of the variable ends at the quote.
            joined = re.match(r"[A-Za-z0-9_]", word[match.end() :]) is not None
            return re.sub(rf"\$({_VARIABLE})$", r"${\1}", double) if joined else double
        if match["ansi"] is not None:
            return _ANSI_RE.sub(_ansi_character, match["ansi"])
        text = match[match.lastgroup] if match.lastgroup is not None else None
        # Outside quotes, a backslash keeps the next character or joins two lines.
        return text if text is not None else match[0][1:].strip("\n")

    return _QUOTE_RE.sub(plain, word)


def _in_double_quotes(text: str, *, escape_dollar: bool) -> str:
    marks = r'["`$]' if escape_dollar else r'["`]'
    return re.sub(rf'\\(?=["`$\\]|$)|{marks}', lambda m: "\\" + m[0], text)


def _replaced(word: str, old: str, new: str) -> str | None:
    """The word with only its secret replaced, when the secret stands in it exactly as in its plain text old."""
    start = len(os.path.commonprefix([old, new]))
    end = len(os.path.commonprefix([old[start:][::-1], new[start:][::-1]]))
    secret, text = old[start : len(old) - end], new[start : len(new) - end]
    if not secret or word.count(secret) != 1:
        return None
    result = word.replace(secret, text)
    return result if _unquote(result) == new else None


def _quote_like(word: str, old: str, shown: str) -> str:
    """The new text of a word, with quotes where the word had them."""
    if not any(mark in word for mark in "\"'\\"):
        return shown
    whole = _QUOTE_RE.fullmatch(word)
    if whole is None and _MASK_RE.search(shown) is not None:
        replaced = _replaced(word, old, shown)
        if replaced is not None:
            return replaced
    kind = whole.lastgroup if whole is not None else None
    if kind in ("double", "open_double"):
        return '"' + _in_double_quotes(shown, escape_dollar=r"\$" in word) + ('"' if kind == "double" else "")
    if kind == "ansi":
        return _ansi_quote(shown)
    if kind in ("single", "open_single"):
        # A quote inside such a word is written as in shlex.quote.
        return "'" + shown.replace("'", "'\"'\"'") + ("'" if kind == "single" else "")
    # The word has several parts. Only what the text needs decides: the mark itself needs no quotes.
    rest = _MASK_RE.sub("", shown.replace(REDACTED, ""))
    if not rest or shlex.quote(rest) == rest:
        return shown
    if _MASK_RE.search(shown) is None:
        return _replaced(word, old, shown) or shlex.quote(shown)
    return '"' + _in_double_quotes(shown, escape_dollar=r"\$" in word) + '"'


def redact_script(script: str, text: Show = _same, depth: int = 0) -> str:
    """Hide the literal secrets of a shell script, and keep every command, its quotes, and its line breaks.

    text hides the secrets inside an argument that is no script.
    """
    masked, parts = mask_commands(script)
    return unmask_commands(
        _redact_masked(masked, text),
        parts,
        lambda inner: redact_script(inner, text, depth + 1) if depth < _DEPTH else inner,
    )


def _redact_masked(script: str, text: Show) -> str:
    """The same for a script whose inner commands are masked."""
    result: list[str] = []
    words: list[tuple[int, str]] = []
    tags: list[tuple[str, bool]] = []
    ends: _LineStarts | None = None
    position = 0
    piped = _PIPED_SHELL_RE.search(script) is not None
    redirected = False

    def close() -> None:
        bare = [_unquote(word) for _, word in words]
        writes = piped and any(_program(word) in ("echo", "printf") for word in bare[:3])
        quoted = [writes and any(mark in word for mark in "\"'\\") for _, word in words]
        shown_words, scripts = read_args(bare, text, piped=quoted)
        for number, ((index, word), old, new) in enumerate(zip(words, bare, shown_words, strict=True)):
            shown = word if new == old else _quote_like(word, old, new)
            if new == old and "\n" in word and number not in scripts:
                # Text on several lines can hold commands for another program.
                edge = 1 if shown[0] in "\"'" and shown[-1] == shown[0] else 0
                lines = shown[edge : len(shown) - edge].split("\n")
                shown = (
                    shown[:edge] + "\n".join(redact_script(line, text) for line in lines) + shown[len(shown) - edge :]
                )
            result[index] = shown
        words.clear()

    while (part := _SHELL_RE.search(script, position)) is not None:
        result.append(script[position : part.start()])
        result.append(part[0])
        position = part.end()
        if part["word"] is not None:
            if not redirected:
                words.append((len(result) - 1, part[0]))
            redirected = False
        elif part["redirect"] is not None:
            redirected = True
        elif part["tag"] is not None:
            tags.append(_document_end(part))
        elif part["end"] is not None:
            close()
            redirected = False
            if part[0] == "\n" and tags:
                ends = _LineStarts(script) if ends is None else ends
                for tag in tags:
                    place = ends.after(tag, position)
                    if place >= 0:
                        # The text of a here-document has no quotes that span lines.
                        body = script[position:place]
                        result.append("\n".join(redact_script(line, text) for line in body.split("\n")))
                        position = place
                tags.clear()
    close()
    return "".join(result) + script[position:]
