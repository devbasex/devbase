"""AI CLI の起動定義 (PLAN50)

``containers/base/ai-cli-aliases.sh`` を対話シェル相当 (``shopt -s expand_aliases``) で
source し、PATH の先頭へ置いたスタブが受け取る引数と環境を突き合わせる。Docker には
依存しない (``tests/containers/test_entrypoint_*.py`` と同じ方式)。

固定する契約:

- 起動定義は認証方式を決めない。``GOOGLE_GENAI_USE_VERTEXAI`` を設定する記述を持たず、
  環境の値をそのまま素通しする
- 起動定義は関数で、引数を固定オプションの後ろへその順で渡す (#561)
- 各 CLI が起動する実体と固定オプションが変わらない
- ``claude`` を定義しない。確認プロンプトを省くかは Claude Code の利用者の設定に任せ、
  devbase は初期の ``settings.json`` に ``bypassPermissions`` を書かない (#561 の決定 2・3)
- ``command <名前>`` で素の CLI を起動できる
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

ALIASES = Path(__file__).resolve().parents[2] / "containers" / "base" / "ai-cli-aliases.sh"
DOCKERFILE = ALIASES.with_name("Dockerfile")


def _statements() -> str:
    """コメントと空行を除いた、実際に実行される行だけを返す。

    「書かない」ことを確かめる assertion がコメントに反応すると、なぜ書かないのかを
    説明した注記まで禁じることになる。
    """
    return "\n".join(
        line for line in ALIASES.read_text().splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    )


def test_dockerfile_creates_readable_alias_directory_before_copy():
    """親ディレクトリは全ユーザーが探索できる ``0755`` で先に作る。

    BuildKit は未作成の親ディレクトリを ``COPY --chmod`` と同じ mode で作るため、
    ファイル用の ``0644`` だけを指定すると ``/etc/devbase`` も ``0644`` になり、
    ubuntu ユーザーが配下を source できない。
    """
    dockerfile = DOCKERFILE.read_text()
    mkdir = "RUN sudo install -d -m 0755 /etc/devbase"
    copy = "COPY --chmod=0644 ai-cli-aliases.sh /etc/devbase/ai-cli-aliases.sh"

    assert mkdir in dockerfile
    assert copy in dockerfile
    assert dockerfile.index(mkdir) < dockerfile.index(copy)

#: 定義名 -> (実体, 固定オプション)
LAUNCHERS = {
    "claudb": ("claude", ["--dangerously-skip-permissions"]),
    "gemini": ("gemini", ["--yolo"]),
    "codex": ("codex", ["--dangerously-bypass-approvals-and-sandbox"]),
    "kiro": ("kiro-cli", ["chat", "--trust-all-tools"]),
    "agy": ("agy", ["--dangerously-skip-permissions"]),
}

#: 起動時に前置される環境変数。認証方式を選ぶものはここに現れてはならない。
EXPECTED_PREFIXED_ENV = {
    "claudb": {"CLAUDE_CODE_USE_BEDROCK": "1", "AWS_REGION": "us-west-2"},
}


def _stub_dir(tmp_path: Path, *names: str) -> Path:
    """受け取った引数と環境を出力するスタブを PATH 用ディレクトリへ作る。"""
    d = tmp_path / "bin"
    d.mkdir(exist_ok=True)
    for name in names:
        stub = d / name
        stub.write_text(
            "#!/bin/sh\n"
            'printf "ARGS:%s\\n" "$*"\n'
            'printf "VERTEXAI:%s\\n" "${GOOGLE_GENAI_USE_VERTEXAI-<unset>}"\n'
            'printf "BEDROCK:%s\\n" "${CLAUDE_CODE_USE_BEDROCK-<unset>}"\n'
            'printf "AWSREGION:%s\\n" "${AWS_REGION-<unset>}"\n'
        )
        stub.chmod(0o755)
    return d


def _run(script: str, tmp_path: Path, env: dict | None = None,
         stubs: tuple[str, ...] = ()) -> subprocess.CompletedProcess:
    """対話シェル相当で起動定義を読み込み ``script`` を実行する。"""
    bin_dir = _stub_dir(tmp_path, *stubs) if stubs else tmp_path / "bin"
    base = {
        k: v for k, v in os.environ.items()
        if not k.startswith(("GOOGLE_", "CLAUDE_", "AWS_", "DEVBASE_"))
    }
    # 起動定義は置き場所 (~/.shellrc.d) の unalias を調べる。実の HOME を見せない
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    base["HOME"] = str(home)
    base["PATH"] = f"{bin_dir}:{base.get('PATH', '')}"
    base.update(env or {})
    return subprocess.run(
        ["bash", "-c", f'shopt -s expand_aliases; . "{ALIASES}"\n{script}'],
        capture_output=True, text=True, env=base,
        stdin=subprocess.DEVNULL, timeout=60,
    )


def _field(result: subprocess.CompletedProcess, key: str) -> str | None:
    for line in result.stdout.splitlines():
        if line.startswith(f"{key}:"):
            return line[len(key) + 1:]
    return None


# ===========================================================================
# AC1: 認証方式を決める記述を持たない
# ===========================================================================

def test_aliases_file_does_not_set_vertexai():
    """起動定義に GOOGLE_GENAI_USE_VERTEXAI を書かない。

    書くと、プロジェクトが環境で選んだ認証方式を起動定義が上書きしてしまう。
    """
    assert "GOOGLE_GENAI_USE_VERTEXAI" not in _statements()


# ===========================================================================
# AC2 / AC3: 環境を素通しする
# ===========================================================================

@pytest.mark.parametrize("given,expected", [
    ({"GOOGLE_GENAI_USE_VERTEXAI": "true"}, "true"),
    ({"GOOGLE_GENAI_USE_VERTEXAI": "false"}, "false"),
    ({"GOOGLE_GENAI_USE_VERTEXAI": ""}, ""),
    ({}, "<unset>"),
])
def test_gemini_passes_through_vertexai_env(tmp_path, given, expected):
    """gemini は GOOGLE_GENAI_USE_VERTEXAI を足しも引きもしない。"""
    result = _run("gemini", tmp_path, env=given, stubs=("gemini",))

    assert _field(result, "VERTEXAI") == expected


# ===========================================================================
# AC4 / AC7: 引数がそのまま届く
# ===========================================================================

@pytest.mark.parametrize("name", sorted(LAUNCHERS))
def test_launcher_forwards_arguments(tmp_path, name):
    """固定オプションの後ろに、渡した引数がその順序で並ぶ。"""
    real, options = LAUNCHERS[name]
    result = _run(f"{name} alpha beta", tmp_path, stubs=(real,))

    assert _field(result, "ARGS") == " ".join([*options, "alpha", "beta"])


@pytest.mark.parametrize("name", sorted(LAUNCHERS))
def test_launcher_runs_without_arguments(tmp_path, name):
    """引数なしでも固定オプションだけで起動する。"""
    real, options = LAUNCHERS[name]
    result = _run(name, tmp_path, stubs=(real,))

    assert _field(result, "ARGS") == " ".join(options)


@pytest.mark.parametrize("name", sorted(LAUNCHERS))
def test_launcher_keeps_argument_with_spaces(tmp_path, name):
    """空白を含む引数は 1 つのまま渡る。"""
    real, options = LAUNCHERS[name]
    d = _stub_dir(tmp_path, real)
    (d / real).write_text('#!/bin/sh\nprintf "ARGC:%s\\n" "$#"\n')
    result = _run(f'{name} "a b"', tmp_path)

    assert _field(result, "ARGC") == str(len(options) + 1)


@pytest.mark.parametrize("name", sorted(LAUNCHERS))
def test_launcher_is_a_function(tmp_path, name):
    """置き場所の同じ名前の関数が勝てるよう、起動定義は関数で定義する。"""
    result = _run(f'echo "TYPE:$(type -t {name})"', tmp_path)

    assert _field(result, "TYPE") == "function"


@pytest.mark.parametrize("name", sorted(LAUNCHERS))
def test_launcher_without_binary_returns_127(tmp_path, name):
    """実体が無い PATH では、今の alias と同じく終了状態 127 を返す。"""
    result = _run(f'PATH="{tmp_path / "empty"}"; {name}', tmp_path)

    assert result.returncode == 127


# ===========================================================================
# #561: claude を定義しない・command で素の CLI を呼べる
# ===========================================================================

def test_claude_is_not_defined(tmp_path):
    """claude は PATH 上の素の CLI を起動し、オプションを足さない。"""
    result = _run('echo "TYPE:$(type -t claude)"; claude alpha', tmp_path,
                  stubs=("claude",))

    assert _field(result, "TYPE") == "file"
    assert _field(result, "ARGS") == "alpha"


def test_aliases_file_has_no_claude_definition():
    statements = _statements()
    assert "alias " not in statements
    assert "claude()" not in statements
    assert "function claude" not in statements


def test_command_runs_plain_cli(tmp_path):
    result = _run("command gemini x", tmp_path, stubs=("gemini",))

    assert _field(result, "ARGS") == "x"


def test_dockerfile_initial_settings_has_no_bypass_permissions():
    """初期の settings.json は hooks だけで、確認を省く設定を書かない (決定 3)。"""
    lines = [line for line in DOCKERFILE.read_text().splitlines()
             if "~/.claude/settings.json" in line and ">" in line]

    assert lines, "初期の settings.json を書く行が見つからない"
    for line in lines:
        assert '"hooks"' in line
        assert "bypassPermissions" not in line
        assert "skipDangerousModePermissionPrompt" not in line
        assert "defaultMode" not in line


# ===========================================================================
# AC6: 実体と前置する環境が変わらない
# ===========================================================================

@pytest.mark.parametrize("name", sorted(LAUNCHERS))
def test_launcher_invokes_expected_binary(tmp_path, name):
    """定義名ではなく、想定した実体を起動する (kiro -> kiro-cli など)。"""
    real, _ = LAUNCHERS[name]
    # 実体のスタブだけを置く。別の名前を呼んでいれば command not found になる。
    result = _run(name, tmp_path, stubs=(real,))

    assert result.returncode == 0, result.stderr
    assert _field(result, "ARGS") is not None


@pytest.mark.parametrize("name", sorted(LAUNCHERS))
def test_launcher_prefixes_only_expected_env(tmp_path, name):
    """Bedrock を選ぶ claudb 以外は、環境を前置しない。"""
    real, _ = LAUNCHERS[name]
    expected = EXPECTED_PREFIXED_ENV.get(name, {})
    result = _run(name, tmp_path, stubs=(real,))

    assert _field(result, "BEDROCK") == expected.get("CLAUDE_CODE_USE_BEDROCK", "<unset>")
    assert _field(result, "AWSREGION") == expected.get("AWS_REGION", "<unset>")


# ===========================================================================
# AC8: 補完の登録
# ===========================================================================

def test_completion_is_registered(tmp_path):
    result = _run('complete -p claudb kiro 2>&1 | tr "\\n" " " | sed "s/^/ARGS:/"', tmp_path)
    out = _field(result, "ARGS") or ""

    # `complete -p` は未登録だと "not found" を返す。登録の有無をここで分ける
    assert "not found" not in out, out
    assert "claudb" in out
    assert "kiro" in out
