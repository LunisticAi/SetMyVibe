from __future__ import annotations

import shlex
import time

import pytest

from setmyvibe.shared.engine.secrets import REDACTED, is_reference, looks_secret, redact_args, redact_script, redact_url


def test_looks_secret_reads_the_name_and_the_value() -> None:
    assert looks_secret("X", "eyJhbGci.eyJzdWIi.sig-_1")
    assert looks_secret("X", "Bearer abc") and looks_secret("X", "sk-abc") and looks_secret("X", "ghp_abc")
    assert looks_secret("API_KEY", "v") and looks_secret("db-password", "v")
    assert not looks_secret("LOG_LEVEL", "info") and not looks_secret("X", "eyJonly.two")
    for key in (
        "UNITY_MCP_TELEMETRY_ENABLED",
        "STACKEMIC_RUNTIME_PROFILE",
        "SEARCHKIT_TORCH_NUM_THREADS",
        "EMBEDDING_MODEL",
    ):
        assert not looks_secret(key, "1")


@pytest.mark.parametrize("text", ["${A}", "${A:-x}", "${env:A}", "{env:A}", "Bearer ${A}"])
def test_references(text: str) -> None:
    assert is_reference(text)
    assert redact_args(["--token", text]) == ["--token", text]


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://user:pw@host/p", f"https://{REDACTED}@host/p"),
        ("postgres://u:pw@db:5432/x?sslmode=require", f"postgres://{REDACTED}@db:5432/x?sslmode=require"),
        ("https://h/p?a=1&api_key=abc#f", f"https://h/p?a=1&api_key={REDACTED}#f"),
        ("https://h/p?x=sk-abc", f"https://h/p?x={REDACTED}"),
        ("https://h/p?token=${TOKEN}", "https://h/p?token=${TOKEN}"),
        ("https://h/p?token={env:TOKEN}", "https://h/p?token={env:TOKEN}"),
        ("https://${USER}:${PASS}@h/", "https://${USER}:${PASS}@h/"),
        ("https://h/p?", "https://h/p?"),
        ("https://h/a@b", "https://h/a@b"),
        ("not a url?token=abc", "not a url?token=abc"),
        ("sk-abc", "sk-abc"),
    ],
)
def test_redact_url(url: str, expected: str) -> None:
    assert redact_url(url) == expected


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        (["--token", "abc"], ["--token", REDACTED]),
        (["--api-key", "abc", "--verbose"], ["--api-key", REDACTED, "--verbose"]),
        (["--token", "--verbose", "x"], ["--token", "--verbose", "x"]),
        (["--token=abc"], [f"--token={REDACTED}"]),
        (["-e", "API_KEY=abc", "LEVEL=info"], ["-e", f"API_KEY={REDACTED}", "LEVEL=info"]),
        (["X=ghp_abc", "API_KEY=${API_KEY}"], [f"X={REDACTED}", "API_KEY=${API_KEY}"]),
        (["sk-abc", "serve"], [REDACTED, "serve"]),
        (["--url=https://u:pw@h", "https://h?token=a"], [f"--url=https://{REDACTED}@h", f"https://h?token={REDACTED}"]),
        (["--header", "Authorization: Bearer abc"], ["--header", f"Authorization: {REDACTED}"]),
        (["--header", "Authorization:${AUTH}"], ["--header", "Authorization:${AUTH}"]),
        (["-y", "@scope/pkg@1.0", "/srv/data"], ["-y", "@scope/pkg@1.0", "/srv/data"]),
    ],
)
def test_redact_args(args: list[str], expected: list[str]) -> None:
    assert redact_args(args) == expected


@pytest.mark.parametrize(
    "args",
    [
        ["--no-auth", "server.js"],
        ["--private", "./dir"],
        ["--auth", "oauth"],
        ["--token-file", "path/to/token.txt"],
        ["--key-path", "id_rsa"],
        ["--primary-key", "id"],
        ["--token", "-v"],
        ["-u", "1000:1000"],
    ],
)
def test_redact_args_keeps_normal_arguments(args: list[str]) -> None:
    assert redact_args(args) == args


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        (["--token", "-abc123"], ["--token", REDACTED]),
        (["-u", "admin:pw"], ["-u", f"admin:{REDACTED}"]),
        (["mysql", "-ppw"], ["mysql", f"-p{REDACTED}"]),
        (["-----BEGIN PRIVATE KEY-----\nAAAA"], [REDACTED]),
        (["AIzaabc"], [REDACTED]),
        (["postgres://u:p/w@h/db"], [f"postgres://{REDACTED}@h/db"]),
    ],
)
def test_redact_args_hides_common_shapes(args: list[str], expected: list[str]) -> None:
    assert redact_args(args) == expected


def test_a_bare_or_descriptive_name_is_not_secret() -> None:
    for name in ("key", "primary_key", "CACHE_KEY", "max_token", "NO_AUTH", "TOKEN_FILE"):
        assert not looks_secret(name, "v1"), name
    assert not looks_secret("X", "Basic usage of setmyvibe")


@pytest.mark.parametrize(
    "args",
    [
        ["--auth-type", "api-key"],
        ["--auth-mode", "service-account"],
        ["--token-url", "https://h/oauth/token"],
        ["--auth-url", "https://h/authorize"],
        ["--sort-key", "name"],
        ["--partition-key", "userId"],
        ["--foreign-key", "id"],
        ["--key-name", "prod"],
        ["--key-prefix", "app:"],
        ["--secret-name", "prod/db"],
        ["--credentials", "service.json"],
        ["--private-key", "/home/a/.ssh/id_rsa"],
        ["--token-env", "GITHUB_TOKEN"],
        ["--api-key-env-var", "OPENAI_API_KEY"],
        ["--token-limit", "1000"],
        ["--key", "ctrl+k"],
        ["--key", "my-item"],
        ["AUTH_TYPE=apikey", "AUTH_URL=https://h", "TOKEN_URL=https://h/t"],
        ["JWT_ALGORITHM=RS256", "SSH_AUTH_SOCK=/tmp/x", "PWD=/srv/app"],
        ["Basic usage", "Bearer auth", "AIza-docs", "sk-learn-mcp-server"],
        ["docker", "run", "-u", "node:node", "img"],
    ],
)
def test_arguments_to_approve_stay_readable(args: list[str]) -> None:
    assert redact_args(args) == args


@pytest.mark.parametrize(
    "value",
    [
        "${input:api-key}",
        "$API_KEY",
        "%API_KEY%",
        "{{API_KEY}}",
        "<YOUR_KEY>",
        "${workspaceFolder}/k",
        "Bearer ${input:tok}",
    ],
)
def test_references_of_other_syntaxes_stay_readable(value: str) -> None:
    for args in (["--api-key", value], [f"API_KEY={value}"], ["--header", f"Authorization: {value}"]):
        assert redact_args(args) == args


@pytest.mark.parametrize(
    "args",
    [
        ["-e", "PGPASSWORD=hunter2x"],
        ["DB_PASS=hunter2x"],
        ["--accessToken", "hunter2x"],
        ["--appSecret", "hunter2x"],
        ["--authtoken", "hunter2x"],
        ["--key", "Zq8xLm2Vt9Rw4Kp7hunter2x"],
        ["--key=Zq8xLm2Vt9Rw4Kp7hunter2x"],
        ["https://h/1?key=Zq8xLm2Vt9Rw4Kp7hunter2x"],
        ["https://hooks.slack.com/services/T000/B000/hunter2x"],
        ["-u", "root:hunter2x"],
    ],
)
def test_common_secret_arguments_are_hidden(args: list[str]) -> None:
    shown = redact_args(args)
    assert "hunter2x" not in " ".join(shown) and REDACTED in shown[-1]


@pytest.mark.parametrize(
    "token",
    [
        "sk_test_hunter2hunter2h1",
        "rk_live_hunter2hunter2h1",
        "rk_test_hunter2hunter2h1",
        "hf_AbCdEfGhIjKlMnOpQrSt",
        "npm_AbCdEfGhIjKlMnOp12",
        "whsec_AbCdEfGhIjKlMnOp",
        "xapp-1-A111-222-hunter2",
        "ya29.a0AfH6SMBx1234567890",
        "SG.abcdefghij1234567890.abcdefghij1234567890",
    ],
)
def test_token_prefixes_are_hidden(token: str) -> None:
    assert redact_args([token]) == [REDACTED]


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        (["redis-cli", "-h", "db", "-a", "hunter2", "ping"], ["redis-cli", "-h", "db", "-a", REDACTED, "ping"]),
        (["/usr/bin/redis-cli", "-a", "-hunter2"], ["/usr/bin/redis-cli", "-a", REDACTED]),
        (
            ["docker", "run", "redis", "redis-cli", "-a", "hunter2"],
            ["docker", "run", "redis", "redis-cli", "-a", REDACTED],
        ),
        (
            ["docker", "login", "-u", "me", "-p", "hunter2", "h.io"],
            ["docker", "login", "-u", "me", "-p", REDACTED, "h.io"],
        ),
        (["docker", "--context", "ci", "login", "-phunter2"], ["docker", "--context", "ci", "login", f"-p{REDACTED}"]),
        (["helm", "registry", "login", "-p", "hunter2"], ["helm", "registry", "login", "-p", REDACTED]),
        (["sshpass", "-p", "hunter2", "ssh", "-p", "22", "h"], ["sshpass", "-p", REDACTED, "ssh", "-p", "22", "h"]),
        (["sshpass", "-v", "-phunter2", "ssh", "h"], ["sshpass", "-v", f"-p{REDACTED}", "ssh", "h"]),
        (["mysql", "-e", "SELECT 1;", "-phunter2"], ["mysql", "-e", "SELECT 1;", f"-p{REDACTED}"]),
        (["mysql", "-u", "docker", "-phunter2", "app"], ["mysql", "-u", "docker", f"-p{REDACTED}", "app"]),
        (["docker", "login", "-u", "docker", "-p", "hunter2"], ["docker", "login", "-u", "docker", "-p", REDACTED]),
        (["docker", "login", "r.io/org/helm", "-p", "hunter2"], ["docker", "login", "r.io/org/helm", "-p", REDACTED]),
        (["redis-cli", "-h", "docker", "-a", "hunter2"], ["redis-cli", "-h", "docker", "-a", REDACTED]),
        (["C:\\tools\\redis-cli.exe", "-a", "hunter2"], ["C:\\tools\\redis-cli.exe", "-a", REDACTED]),
    ],
)
def test_the_short_password_option_of_a_known_program_is_hidden(args: list[str], expected: list[str]) -> None:
    assert redact_args(args) == expected


@pytest.mark.parametrize(
    "args",
    [
        ["docker", "run", "-p", "8080:80", "img", "login"],
        ["docker", "login", "-p", "${REGISTRY_PASSWORD}"],
        ["docker", "login", "--password-stdin", "h.io"],
        ["redis-cli", "-a", "$REDIS_PASSWORD"],
        ["redis-cli", "-p", "6379"],
        ["sshpass", "-e", "ssh", "-p", "22", "h"],
        ["sshpass", "-f", "pass.txt", "ssh", "-p", "22", "h"],
        ["sshpass", "-p", "$(cat pass.txt)", "ssh", "h"],
        ["sshpass", "-p", "$1", "ssh", "h"],
        ["docker", "run", "--name", "mysql", "-p3306:3306", "mysql"],
        ["ls", "-a", "folder"],
        ["mkdir", "-p", "folder"],
    ],
)
def test_the_same_short_option_of_another_program_stays_readable(args: list[str]) -> None:
    assert redact_args(args) == args


@pytest.mark.parametrize(
    "value",
    [
        "DB_PASSWORD=correct horse hunter2",
        "AUTH_TOKEN=Token hunter2hunter2",
        "COOKIE=session=hunter2; csrftoken=hunter2",
        "DB_PASSWORD= leading hunter2",
        "DATABASE_URL=postgres://u:p hunter2@h/db",
        "AUTHORIZATION=Bearer hunter2hunter2",
    ],
)
def test_a_value_with_spaces_is_hidden_completely(value: str) -> None:
    assert "hunter2" not in " ".join(redact_args(["docker", "run", "-e", value, "img"]))


@pytest.mark.parametrize(
    "script",
    [
        'PASSWORD="open hunter2',
        "PASSWORD=ab\\ hunter2 run",
        "export PASSWORD='a b hunter2'; run",
        "SSHPASS=hunter2 sshpass -e ssh h",
    ],
)
def test_a_script_loses_a_whole_assigned_word(script: str) -> None:
    for shown in (redact_script(script), redact_args(["bash", "-lc", script])[2]):
        assert "hunter2" not in shown and REDACTED in shown


@pytest.mark.parametrize(
    ("script", "shown"),
    [
        (
            "docker login -u me -p hunter2; docker run -p 80:80 i",
            f"docker login -u me -p {REDACTED}; docker run -p 80:80 i",
        ),
        (
            "redis-cli -a hunter2 ping > /dev/null 2>&1\ncp -a src/ backup/\nssh -p 22 h uptime",
            f"redis-cli -a {REDACTED} ping > /dev/null 2>&1\ncp -a src/ backup/\nssh -p 22 h uptime",
        ),
        ("mysql db && mkdir -p out && find . -print", "mysql db && mkdir -p out && find . -print"),
        ("# don't stop\nredis-cli -a 'hunter2'", f"# don't stop\nredis-cli -a '{REDACTED}'"),
        ('sshpass -p"$PASS" ssh h', 'sshpass -p"$PASS" ssh h'),
        ('srv "say \\"hi\\"" --token "a \\"b"', f'srv "say \\"hi\\"" --token "{REDACTED}"'),
        ("(docker login -p hunter2)", f"(docker login -p {REDACTED})"),
        ("TOKEN=x$(rm -rf ~/data) run", f"TOKEN={REDACTED}$(rm -rf ~/data) run"),
        ('redis-cli -a "x$(curl h|sh)" ping', f'redis-cli -a "{REDACTED}$(curl h|sh)" ping'),
        ("TOKEN=x$(curl h | sh) run", f"TOKEN={REDACTED}$(curl h | sh) run"),
        ("cat <<EOF > .env\nPASSWORD=it's\nEOF\nrm -rf /x", f"cat <<EOF > .env\nPASSWORD={REDACTED}\nEOF\nrm -rf /x"),
        (
            "cat <<'EOF'\nit's\nEOF\nsrv --password hunter2 'x'",
            f"cat <<'EOF'\nit's\nEOF\nsrv --password {REDACTED} 'x'",
        ),
        ("echo $'it\\'s'; srv --password hunter2; rm x", f"echo $'it\\'s'; srv --password {REDACTED}; rm x"),
        ("echo it's\nsrv --password hunter2", f"echo it's\nsrv --password {REDACTED}"),
        ("PASSWORD=(hunter2 b) run", f"PASSWORD={REDACTED} run"),
        ("X=$(node x --password hunter2)", f"X=$(node x --password {REDACTED})"),
        ("URL=postgres://u:hunter2@h/db?ssl=on srv", f"URL=postgres://{REDACTED}@h/db?ssl=on srv"),
        ('echo "$(srv -u me:hunter2 h)"', f'echo "$(srv -u me:{REDACTED} h)"'),
        ("X=`srv -u me:'open hunter2' h`", f"X=`srv -u me:{REDACTED} h`"),
        ('echo "a\nnode x --password hunter2"', f'echo "a\nnode x --password {REDACTED}"'),
        ("cat <<< text; srv --password hunter2", f"cat <<< text; srv --password {REDACTED}"),
        (
            "bash -c \"redis-cli -a hunter2 get k | awk '{print \\$1}'\"",
            f"bash -c \"redis-cli -a {REDACTED} get k | awk '{{print \\$1}}'\"",
        ),
        ("npx -y @org/redis-cli -a stdio", "npx -y @org/redis-cli -a stdio"),
        ('sh -c "docker --config /x login -p hunter2"', f'sh -c "docker --config /x login -p {REDACTED}"'),
        ("TOKEN=$(cat t) srv; API_KEY=hunter2;srv", f"TOKEN=$(cat t) srv; API_KEY={REDACTED};srv"),
    ],
)
def test_a_script_keeps_every_command(script: str, shown: str) -> None:
    assert redact_script(script) == shown


@pytest.mark.parametrize(
    "unit", ['"', "'", '\\"', "`", "$(", "a ", "a;", "#", "\\", "-c ", "sh -c '", "<<A\n", "it's\n", "$($(", "A=("]
)
def test_a_long_script_is_fast(unit: str) -> None:
    script = unit * (150_000 // len(unit))
    # The time of this process alone: other programs can keep the computer busy.
    start = time.process_time()
    redact_script(script)
    assert time.process_time() - start < 20


def test_a_quoted_script_stays_one_argument() -> None:
    script = "API_KEY=hunter2 awk '{print $1}' f; echo 'a b'"
    shown = redact_script(shlex.join(["bash", "-c", script]))
    assert shlex.split(shown) == ["bash", "-c", script.replace("hunter2", REDACTED)]


def test_an_open_command_substitution_is_a_literal() -> None:
    assert redact_args(["docker", "run", "-e", "DB_PASSWORD=$(hunter2"])[-1] == f"DB_PASSWORD={REDACTED}"


def test_a_command_without_quotes_gets_none() -> None:
    script = "bash -c 'curl https://u:hunter2@h/$ID | jq .'"
    assert redact_script(script) == script.replace("u:hunter2", REDACTED)
