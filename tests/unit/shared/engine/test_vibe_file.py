from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from setmyvibe.contracts import (
    EnvRef,
    Hook,
    HookEvent,
    Instructions,
    InvalidInputError,
    McpServer,
    MergeRule,
    RawSetting,
    Setting,
    Skill,
    Vibe,
    resource_id,
)
from setmyvibe.shared.engine import vibe_file
from setmyvibe.shared.engine.vibe_file import parse_vibe_file, resolve_path, update_vibe_file

# .absolute() gives these a drive on Windows, where a bare "/home/u" is not absolute.
HOME = Path("/home/u").absolute()
BASE = Path("/base").absolute()

FULL = """
owner = "user"

[[mcp]]
name = "searchkit"
command = "searchkit-mcp"
args = []
env = { SEARCHKIT_SERVICE_TOKEN = { env = "SEARCHKIT_SERVICE_TOKEN" }, LOG_LEVEL = "info" }
startup_timeout_seconds = 120
hosts = ["claude", "codex"]

[[skill]]
id = "stackemic-cli"
source = "~/skills/stackemic-cli"
install_mode = "symlink"

[[hook]]
id = "lint"
event = "post_tool_use"
command = ["ruff", "check", "."]
matcher = "Edit"
timeout_seconds = 30

[[instructions]]
id = "policy"
content_file = "policy.md"

[[setting]]
key = "claude.permissions.allow"
value = ["Bash(git status)"]

[[raw_setting]]
host = "codex"
file = "config"
selector = ["model"]
value = "gpt-5"
merge = "set"
"""


def _read(path: Path) -> bytes:
    assert path == BASE / "policy.md"
    return b"Be kind.\n"


def _load(text: str) -> Vibe:
    return parse_vibe_file(text, base=BASE, home=HOME, read=_read)


def test_load_full_example() -> None:
    vibe = _load(FULL)
    assert vibe.owner == "user"
    mcp, skill, hook, instr, setting, raw = vibe.resources
    assert isinstance(mcp, McpServer)
    assert mcp.env == {"SEARCHKIT_SERVICE_TOKEN": EnvRef("SEARCHKIT_SERVICE_TOKEN"), "LOG_LEVEL": "info"}
    assert mcp.hosts == ("claude", "codex")
    assert isinstance(skill, Skill) and skill.source == HOME / "skills/stackemic-cli"
    assert isinstance(hook, Hook) and hook.event is HookEvent.POST_TOOL_USE and hook.matcher == "Edit"
    assert isinstance(instr, Instructions) and instr.content == "Be kind.\n"
    assert isinstance(setting, Setting) and setting.value == ["Bash(git status)"]
    assert isinstance(raw, RawSetting) and raw.merge is MergeRule.SET


def test_relative_skill_source_resolves_from_file_folder() -> None:
    vibe = _load('[[skill]]\nid = "s"\nsource = "skills/s"\n')
    skill = vibe.resources[0]
    assert isinstance(skill, Skill) and skill.source == BASE / "skills/s"


def test_tilde_expands_with_home() -> None:
    vibe = _load('[[skill]]\nid = "s"\nsource = "~/s"\n')
    skill = vibe.resources[0]
    assert isinstance(skill, Skill) and skill.source == HOME / "s"


def test_unknown_key_names_table_and_key() -> None:
    with pytest.raises(InvalidInputError, match=r"Unknown key 'bogus' in \[mcp\]"):
        _load('[[mcp]]\nname = "a"\ncommand = "x"\nbogus = 1\n')


def test_content_and_content_file_are_exclusive() -> None:
    with pytest.raises(InvalidInputError):
        _load('[[instructions]]\nid = "a"\ncontent = "x"\ncontent_file = "y"\n')
    with pytest.raises(InvalidInputError):
        _load('[[instructions]]\nid = "a"\n')


def test_bad_toml_raises_invalid_input() -> None:
    with pytest.raises(InvalidInputError):
        _load("this is = = bad")


def test_artifact_is_read_from_file() -> None:
    def read(path: Path) -> bytes:
        assert path == BASE / "hooks/x.py"
        return b"print(1)"

    text = '[[hook]]\nid = "h"\nevent = "stop"\ncommand = ["python", "{artifact}"]\n'
    text += 'artifact = { filename = "x.py", path = "hooks/x.py" }\n'
    vibe = parse_vibe_file(text, base=BASE, home=HOME, read=read)
    hook = vibe.resources[0]
    assert isinstance(hook, Hook) and hook.artifacts["*"].content == b"print(1)"


_HOOK_HEAD = '[[hook]]\nid = "h"\nevent = "session_start"\n'


def _hook_with(extra: str, files: dict[str, bytes] | None = None) -> Hook:
    contents = files or {}
    vibe = parse_vibe_file(
        _HOOK_HEAD + extra, base=BASE, home=HOME, read=lambda p: contents[p.relative_to(BASE).as_posix()]
    )
    hook = vibe.resources[0]
    assert isinstance(hook, Hook)
    return hook


def test_host_artifacts_are_read_from_files() -> None:
    hook = _hook_with(
        'artifacts = { opencode = { filename = "a.js", path = "hooks/a.js" }, pi = { filename = "a.ts", path = "hooks/a.ts" } }\n',
        {"hooks/a.js": b"js", "hooks/a.ts": b"ts"},
    )
    assert hook.artifacts["opencode"].content == b"js"
    assert hook.artifacts["pi"].filename == "a.ts"


def test_host_artifacts_and_command_artifact_combine() -> None:
    hook = _hook_with(
        'artifact = { filename = "x.py", path = "hooks/x.py" }\n'
        'artifacts = { opencode = { filename = "a.js", path = "hooks/a.js" } }\n',
        {"hooks/x.py": b"p", "hooks/a.js": b"js"},
    )
    assert set(hook.artifacts) == {"*", "opencode"}


def test_host_artifacts_refuse_star_key() -> None:
    with pytest.raises(InvalidInputError, match="use artifact for the command artifact"):
        _hook_with('artifacts = { "*" = { filename = "a", path = "a" } }\n', {"a": b""})


def test_host_artifacts_refuse_bad_host_key() -> None:
    with pytest.raises(InvalidInputError, match="Open Code"):
        _hook_with('artifacts = { "Open Code" = { filename = "a", path = "a" } }\n', {"a": b""})


def test_host_artifact_needs_filename_and_path() -> None:
    with pytest.raises(InvalidInputError, match=r"artifacts\.pi needs filename and path"):
        _hook_with('artifacts = { pi = { filename = "a.ts" } }\n')


def test_host_artifacts_must_be_a_table() -> None:
    with pytest.raises(InvalidInputError, match=r"\[hook\] artifacts must be a table of host ids"):
        _hook_with('artifacts = "plugin.js"\n')


@pytest.mark.parametrize(
    ("text", "match"),
    [
        ('[[mcp]]\nname = "a"\ncommand = "x"\nargs = "-y pkg"\n', r"\[mcp\] args: "),
        ('[[mcp]]\nname = "a"\ncommand = "x"\nargs = [1]\n', r"\[mcp\] args\.0: "),
        ('[[mcp]]\nname = "a"\ncommand = ["x"]\n', r"\[mcp\] command: "),
        ('[[mcp]]\nname = "a"\ncommand = "x"\nenabled = "false"\n', r"\[mcp\] enabled: "),
        ('[[mcp]]\nname = 3\ncommand = "x"\n', r"\[mcp\] name: "),
        ('[[skill]]\nid = "s"\nsource = 3\n', r"\[skill\] source: "),
        (_HOOK_HEAD + 'command = "ruff check"\n', r"\[hook\] command: "),
        ('[[instructions]]\nid = "a"\ncontent = 3\n', r"\[instructions\] content: "),
        (_HOOK_HEAD + 'artifact = { filename = 3, content = "x" }\n', r"\[hook\] artifact filename and "),
    ],
)
def test_wrong_types_name_the_table_and_the_key(text: str, match: str) -> None:
    with pytest.raises(InvalidInputError, match=match):
        _load(text)


HAND_WRITTEN = (
    """\
# My setup.
owner = "me"

[[mcp]]
name = "tok"  # the token server
command = "old"
hosts = ["codex"]

[mcp.env]
# keep this note
LEVEL = "info"

# Hooks below.
[[hook]]
id = "h"
event = "stop"
command = ["python", "{artifact}"]
artifact = { filename = "x.py", path = "x.py" }

[[instructions]]
id = "policy"
content_file = "policy.md"
position   = "end"
note = 1
""".replace("note = 1\n", "")
    + """
[[mcp]]
name = "other"
command = "o"   # untouched
args = []
env = { A = "[[mcp]]" }

[[instructions]]
id = "long"
content = \"\"\"
[[mcp]]
\"\"\"
# The end.
"""
)


def _parse(text: str) -> Vibe:
    return parse_vibe_file(text, base=BASE, home=HOME, read=lambda path: b"data\n")


def _update(text: str, *changed: McpServer | Instructions) -> str:
    existing = _parse(text)
    by_id = {resource_id(r): r for r in changed}
    merged = [by_id.pop(resource_id(r), r) for r in existing.resources]
    return update_vibe_file(text, existing, Vibe(owner=existing.owner, resources=(*merged, *by_id.values())))


def test_update_without_changes_keeps_the_text() -> None:
    assert _update(HAND_WRITTEN) == HAND_WRITTEN


def test_update_changes_only_the_changed_keys() -> None:
    tok = McpServer(name="tok", command="new", env={"LEVEL": "debug"}, hosts=("codex", "pi"))
    text = _update(HAND_WRITTEN, tok)
    expected = HAND_WRITTEN.replace('command = "old"', 'command = "new"')
    expected = expected.replace('hosts = ["codex"]', 'hosts = ["codex", "pi"]')
    assert text == expected.replace('LEVEL = "info"', 'LEVEL = "debug"')


def test_update_adds_and_removes_keys_of_one_table() -> None:
    tok = McpServer(name="tok", url="https://x.invalid", hosts=("codex",))
    text = _update(HAND_WRITTEN, tok)
    assert _parse(text).resources[0] == tok
    head, tail = HAND_WRITTEN.split("# Hooks below.")
    assert text.startswith('# My setup.\nowner = "me"\n') and text.endswith("# Hooks below." + tail)


def test_update_replaces_a_content_file_that_changed() -> None:
    policy = Instructions(id="policy", content="Be kind.\n")
    text = _update(HAND_WRITTEN, policy)
    assert policy in _parse(text).resources and "content_file" not in text


def test_update_of_a_table_that_another_table_interrupts() -> None:
    source = '[[mcp]]\nname = "a"\ncommand = "x"\n[[skill]]\nid = "s"\nsource = "s"\n[mcp.env]\nK = "v"\n'
    server = McpServer(name="a", command="y", env={"K": "w", "L": "z"})
    vibe = _parse(_update(source, server))
    assert vibe.resources[0] == server and len(vibe.resources) == 2


def test_update_of_an_interrupted_table_at_the_end_of_a_file_without_a_last_line_end() -> None:
    source = '[[mcp]]\nname = "a"\ncommand = "x"\n[[skill]]\nid = "s"\nsource = "s"\n[mcp.env]\nK = "v"'
    server = McpServer(name="a", command="y", env={"K": "v"})
    assert _parse(_update(source, server)).resources[0] == server


def test_update_appends_new_tables_beside_their_kind() -> None:
    added = McpServer(name="new", command="n", env={"K": EnvRef("K")}, hosts=("codex",))
    text = _update(HAND_WRITTEN, added)
    block = '\n[[mcp]]\nname = "new"\ncommand = "n"\nenv = {K = {env = "K"}}\nhosts = ["codex"]\n'
    assert text.replace(block, "") == HAND_WRITTEN
    assert [resource_id(r) for r in _parse(text).resources][:3] == ["mcp:tok", "mcp:other", "mcp:new"]


def test_update_adds_the_new_table_directly_after_the_last_table_of_its_kind() -> None:
    text = _update(HAND_WRITTEN, McpServer(name="new", command="n"))
    last = 'env = { A = "[[mcp]]" }\n'
    assert text == HAND_WRITTEN.replace(last, last + '\n[[mcp]]\nname = "new"\ncommand = "n"\n')


_HEADER_IN_A_STRING = '[[instructions]]\nid = "i"\ncontent = """\n[[mcp]]\n"""\n'
_SERVER_A = '[[mcp]]\nname = "a"\ncommand = "x"\n'


def test_update_skips_a_header_line_inside_a_multi_line_string() -> None:
    changed = McpServer(name="a", command="y")
    assert _update(_HEADER_IN_A_STRING + _SERVER_A, changed) == _HEADER_IN_A_STRING + _SERVER_A.replace('"x"', '"y"')
    added = McpServer(name="b", command="z")
    block = '\n[[mcp]]\nname = "b"\ncommand = "z"\n'
    assert _update(_SERVER_A + _HEADER_IN_A_STRING, added) == _SERVER_A + block + _HEADER_IN_A_STRING


@pytest.mark.parametrize("separator", [chr(0x2028), chr(0x2029), chr(0x85)], ids=["U+2028", "U+2029", "U+0085"])
def test_update_reads_a_unicode_separator_as_part_of_its_comment(separator: str) -> None:
    second = f'# n{separator}[[mcp]]\n# m{separator}key = 1\n[[mcp]]\nname = "b"\ncommand = "x"\n'
    source = _SERVER_A + second
    text = _update(source, McpServer(name="b", command="x", cwd="/q"))
    assert text == source + 'cwd = "/q"\n'


@pytest.mark.parametrize("function", ["_sync", "_new_table"])
def test_update_refuses_a_result_that_does_not_hold_the_merged_vibe(
    function: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(vibe_file, function, lambda *args: "")
    with pytest.raises(InvalidInputError, match="by hand"):
        _update(_SERVER_A, McpServer(name="a", command="y"), McpServer(name="b", command="z"))


def test_update_accepts_the_explicit_defaults_and_relative_paths_of_a_changed_table() -> None:
    source = (
        '[[mcp]]\nname = "a"\ncommand = "x"\nargs = []\nenabled = true\n'
        '[[skill]]\nid = "s"\nsource = "s"\n[skill.sources]\ncodex = "c"\npi = "p"\n'
        '[[instructions]]\nid = "i"\ncontent_file = "policy.md"\nmode = "block"\n'
    )
    existing = _load(source)
    server, skill, instructions = existing.resources
    assert isinstance(server, McpServer) and isinstance(skill, Skill) and isinstance(instructions, Instructions)
    merged = (
        replace(server, cwd="/q"),
        replace(skill, sources={**skill.sources, "pi": HOME / "p2"}),
        replace(instructions, hosts=("codex",)),
    )
    text = update_vibe_file(source, existing, Vibe(owner="user", resources=merged))
    assert 'codex = "c"\n' in text and 'content_file = "policy.md"\n' in text
    assert _load(text).resources == merged


def test_update_refuses_an_addition_beside_an_empty_inline_array() -> None:
    with pytest.raises(InvalidInputError, match=r"\[\[mcp\]\]"):
        _update("mcp = []\n", McpServer(name="a", command="y"))


def test_update_keeps_the_line_ends_of_the_tables_that_it_does_not_write() -> None:
    other = '# one Windows line\r\n[[instructions]]\nid = "i"\ncontent = """\nkept\n"""\n\n'
    text = _update(other + _SERVER_A, McpServer(name="a", command="y", cwd="/q"), McpServer(name="b", command="z"))
    assert text == other + _SERVER_A.replace('"x"', '"y"') + 'cwd = "/q"\n\n[[mcp]]\nname = "b"\ncommand = "z"\n'


def test_update_keeps_windows_line_ends() -> None:
    source = '[[mcp]]\r\nname = "a"\r\ncommand = "x"\r\n'
    text = _update(source, McpServer(name="a", command="y"), McpServer(name="b", command="z"))
    assert text.startswith(source.replace('"x"', '"y"')) and "\n" not in text.replace("\r\n", "")


def test_update_refuses_an_inline_array_of_tables() -> None:
    with pytest.raises(InvalidInputError, match=r"\[\[mcp\]\]"):
        _update('mcp = [{ name = "a", command = "x" }]\n', McpServer(name="a", command="y"))


def test_a_new_file_loads_back() -> None:
    vibe = Vibe(
        owner="user",
        resources=(
            McpServer(name="a", command="x", args=("-y",), env={"T": EnvRef("T"), "L": "v"}, hosts=("codex",)),
            Skill(id="s", source=HOME / "skills/s", hosts=("codex",)),
            Instructions(id="i", content='Line "one"\nline two\n'),
        ),
    )
    text = update_vibe_file(None, None, vibe)
    assert text.startswith('owner = "user"\n') and _load(text) == vibe


def test_resolve_path_reads_home_and_base() -> None:
    assert resolve_path("~/x", home=Path("/h"), base=Path("/b")) == Path("/h/x")
    assert resolve_path("y", home=Path("/h"), base=Path("/b")) == Path("/b/y")
