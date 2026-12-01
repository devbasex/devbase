"""base イメージへ焼き込む tmux 既定設定 (PLAN38)

``containers/base/tmux.conf`` を ``tmux -f`` で実際に読み込ませ、tmux が解釈した
実効値を ``show-options`` から読む。設定ファイルの文字列一致ではなく tmux 自身の
解釈を確認するため、書式の誤りや将来の tmux での非対応もここで落ちる。

Docker には依存しない (``test_entrypoint_repos.py`` と同じ方針)。``/etc/tmux.conf``
としての配置は Dockerfile の静的検査で担保し、実イメージでの確認は手動検証に回す
(PLAN38 Task 2)。
"""

from __future__ import annotations

import contextlib
import os
import pty
import re
import shutil
import subprocess
import tempfile
import time
import uuid
from pathlib import Path

import pytest

BASE_DIR = Path(__file__).resolve().parents[2] / "containers" / "base"
TMUX_CONF = BASE_DIR / "tmux.conf"
DOCKERFILE = BASE_DIR / "Dockerfile"

needs_tmux = pytest.mark.skipif(shutil.which("tmux") is None, reason="tmux が無い環境")


def _parse_options(text: str) -> dict[str, list[str]]:
    """``show-options`` の出力を ``{名前: [値, ...]}`` にする。

    ``terminal-overrides[0] linux*:AX@`` のような配列オプションは添字を落として
    同じキーへ積む。値を持たないフラグ行は空文字列を 1 つ入れる。
    """
    options: dict[str, list[str]] = {}
    for line in text.splitlines():
        if not line.strip():
            continue
        name, _, value = line.partition(" ")
        name = name.split("[", 1)[0]
        options.setdefault(name, []).append(value.strip('"'))
    return options


def _effective_options(*configs: Path) -> dict[str, list[str]]:
    """``configs`` を順に読ませた tmux の session/server オプションを返す。

    専用ソケットを ``-S`` で明示し、実行中の利用者の tmux サーバーには触れない。
    UNIX ソケットのパス長には OS の上限 (macOS で 104 バイト) があるため、
    pytest の一時ディレクトリではなく ``$TMPDIR`` 直下の短い名前を使う。
    """
    socket = Path(tempfile.gettempdir()) / f"dvb38-{uuid.uuid4().hex[:8]}"
    env = {k: v for k, v in os.environ.items() if k != "TMUX"}
    env["TERM"] = "xterm-256color"

    base = ["tmux", "-S", str(socket)]
    for config in configs:
        base += ["-f", str(config)]

    started = subprocess.run([*base, "new-session", "-d"],
                             capture_output=True, text=True, env=env)
    assert started.returncode == 0, f"tmux の起動に失敗した: {started.stderr}"
    try:
        options: dict[str, list[str]] = {}
        for scope in ("-g", "-s"):
            shown = subprocess.run(["tmux", "-S", str(socket), "show-options", scope],
                                   capture_output=True, text=True, env=env, check=True)
            options.update(_parse_options(shown.stdout))
        return options
    finally:
        subprocess.run(["tmux", "-S", str(socket), "kill-server"],
                       capture_output=True, text=True, env=env)
        with contextlib.suppress(FileNotFoundError):
            socket.unlink()


def _client_capabilities(config: Path) -> str:
    """``config`` を読ませた tmux へ実際に接続し、クライアント端末の能力表を返す。

    ``terminal-features`` の値は ``show-options`` から読めるが、tmux は綴りの違う
    機能名を黙って受け取る。宣言が能力として効いているかは、クライアントを繋いだ
    ときの ``show-messages -JT`` でしか確かめられない。接続には端末が要るため
    ``pty.openpty`` で用意する。
    """
    socket = Path(tempfile.gettempdir()) / f"dvb38-{uuid.uuid4().hex[:8]}"
    env = {k: v for k, v in os.environ.items() if k != "TMUX"}
    env["TERM"] = "xterm-256color"
    base = ["tmux", "-S", str(socket)]

    started = subprocess.run([*base, "-f", str(config), "new-session", "-d", "-s", "p",
                              "sleep", "30"], capture_output=True, text=True, env=env)
    assert started.returncode == 0, f"tmux の起動に失敗した: {started.stderr}"

    controller, terminal = pty.openpty()
    client = subprocess.Popen([*base, "attach", "-t", "p"],
                              stdin=terminal, stdout=terminal, stderr=terminal, env=env)
    os.close(terminal)
    try:
        for _ in range(50):
            time.sleep(0.1)
            shown = subprocess.run([*base, "show-messages", "-JT"],
                                   capture_output=True, text=True, env=env)
            if "Terminal 0:" in shown.stdout:
                return shown.stdout
        raise AssertionError("クライアントが接続しなかった")
    finally:
        # サーバーを先に落とす。クライアントは接続が切れて自ら終わるので wait が
        # 即座に返り、待ち切れなかった場合でも残りの後始末を続けられるように
        # TimeoutExpired は握り潰す (`sleep 30` を残さないため)。
        subprocess.run([*base, "kill-server"], capture_output=True, text=True, env=env)
        client.terminate()
        with contextlib.suppress(subprocess.TimeoutExpired):
            client.wait(timeout=5)
        os.close(controller)
        with contextlib.suppress(FileNotFoundError):
            socket.unlink()


@pytest.fixture(scope="module")
def options() -> dict[str, list[str]]:
    """``containers/base/tmux.conf`` だけを読ませた実効値 (利用側は needs_tmux 必須)。"""
    return _effective_options(TMUX_CONF)


@needs_tmux
def test_mouse_is_on(options):
    """条件 1: ホイールで copy-mode に入れる (素の tmux は off)。"""
    assert options["mouse"] == ["on"]


@needs_tmux
def test_history_limit_is_raised(options):
    """条件 2: 既定の 2000 行では 1 回のビルドログで流れ切る。"""
    assert options["history-limit"] == ["100000"]


@needs_tmux
def test_focus_events_is_on(options):
    """条件 3: 端末のフォーカス通知を中のアプリ (Claude Code 等) へ渡す。"""
    assert options["focus-events"] == ["on"]


@needs_tmux
def test_set_clipboard_relays_osc52_from_panes(options):
    """#528: ペインの中のプログラム (入れ子の tmux など) が送る OSC 52 を外側の端末へ中継する。

    既定の ``external`` は tmux 自身のコピーだけを端末へ送り、ペインから来た OSC 52 を捨てる。
    そのままだと入れ子の内側の tmux で ``Ctrl+C`` したものが手元のクリップボードに届かない。
    """
    assert options["set-clipboard"] == ["on"]


def _wait_until(predicate, timeout: float = 10.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.1)
    return False


@needs_tmux
def test_nested_tmux_copy_reaches_outer_tmux():
    """#528: 内側の tmux のコピー (OSC 52) が外側の tmux のバッファに届く。

    外側と内側の両方に base の設定を読ませ、外側のペインから内側のサーバへ attach する。
    内側で ``set-buffer -w`` (``Ctrl+C`` のコピーと同じく OSC 52 で端末へ送る) をすると、
    外側が ``set-clipboard on`` なら外側のバッファにも同じ文字列が入る。
    """
    tag = uuid.uuid4().hex[:8]
    outer = Path(tempfile.gettempdir()) / f"dvb528o-{tag}"
    inner = Path(tempfile.gettempdir()) / f"dvb528i-{tag}"
    env = {k: v for k, v in os.environ.items() if k != "TMUX"}
    env["TERM"] = "xterm-256color"
    o = ["tmux", "-S", str(outer)]
    i = ["tmux", "-S", str(inner)]
    text = f"nested-copy-{tag}"
    try:
        subprocess.run([*o, "-f", str(TMUX_CONF), "new-session", "-d", "-x", "120", "-y", "30"],
                       env=env, check=True, capture_output=True)
        subprocess.run([*i, "-f", str(TMUX_CONF), "new-session", "-d", "-s", "in"],
                       env=env, check=True, capture_output=True)
        subprocess.run([*o, "send-keys", f"env -u TMUX tmux -S {inner} attach -t in", "Enter"],
                       env=env, check=True, capture_output=True)

        def attached() -> bool:
            shown = subprocess.run([*i, "list-clients"], env=env, capture_output=True, text=True)
            return bool(shown.stdout.strip())

        assert _wait_until(attached), "外側のペインから内側の tmux へ attach できなかった"
        subprocess.run([*i, "set-buffer", "-w", text], env=env, check=True, capture_output=True)

        def relayed() -> bool:
            shown = subprocess.run([*o, "list-buffers"], env=env, capture_output=True, text=True)
            return text in shown.stdout

        assert _wait_until(relayed), "内側のコピーが外側の tmux のバッファに届かない"
    finally:
        for base in (i, o):
            subprocess.run([*base, "kill-server"], env=env, capture_output=True)
        for sock in (inner, outer):
            with contextlib.suppress(FileNotFoundError):
                sock.unlink()


@needs_tmux
def test_default_terminal_is_tmux_256color(options):
    """条件 4: tmux の版に依らず tmux-256color へ固定する。"""
    assert options["default-terminal"] == ["tmux-256color"]


@needs_tmux
def test_terminal_overrides_appends_without_dropping_defaults(options, tmp_path):
    """条件 5: `set -ga` で追記し、tmux 既定の値 (3.x 前半の linux*:AX@ など) を残す。

    既定の値は tmux の版で違う (Ubuntu 24.04 の tmux は既定を持たない。PLAN60)。
    固定の値ではなく、空の設定を読ませた同じ tmux の既定と比べる。既定を持たない
    tmux は値の無い ``terminal-overrides`` 行を出し、``_parse_options`` が空文字を
    積むため、比べる前に空文字を除く (追記後の値には空文字が残らない)。
    """
    empty_conf = tmp_path / "empty.tmux.conf"
    empty_conf.write_text("")
    defaults = [
        d for d in _effective_options(empty_conf).get("terminal-overrides", []) if d
    ]
    assert options["terminal-overrides"] == [*defaults, "xterm-256color:Tc"]


@needs_tmux
def test_user_config_wins_over_defaults(tmp_path):
    """条件 6: 個人設定が既定を上書きできる。

    tmux は ``/etc/tmux.conf`` → ``~/.tmux.conf`` の順に読み、後から読んだ設定が
    勝つ。``-f`` を指定すると既定の設定ファイルは読まれないため、ここでは同じ順序
    で 2 つ渡して「後勝ち」を確認する。``/etc`` と ``~`` の読み込み順そのものは
    実イメージでの手動確認に回す (PLAN38 Task 2)。
    """
    user_conf = tmp_path / "user.tmux.conf"
    user_conf.write_text("set -g history-limit 54321\n")

    options = _effective_options(TMUX_CONF, user_conf)

    assert options["history-limit"] == ["54321"]
    assert options["mouse"] == ["on"], "上書きしていない項目は既定が残る"


def test_dockerfile_installs_conf_as_etc_tmux_conf():
    """条件 7 の配線: base イメージが /etc/tmux.conf として配置する。

    tmux は ``~/.tmux.conf`` を後から読むので、配置先が ``/etc/tmux.conf`` から
    ずれると「個人設定で上書きできる既定値」という前提ごと崩れる。
    """
    copy_lines = [line for line in DOCKERFILE.read_text().splitlines()
                  if line.startswith("COPY") and "tmux.conf" in line]
    assert len(copy_lines) == 1, f"tmux.conf の COPY は 1 行のはず: {copy_lines}"
    assert re.fullmatch(r"COPY --chmod=0?644 tmux\.conf /etc/tmux\.conf", copy_lines[0]), \
        f"配置先かパーミッションが想定と違う: {copy_lines[0]}"


def test_conf_provides_windows_like_copy_bindings():
    """履歴上のドラッグ選択と Ctrl+C を両モードへ設定する。"""
    directives = [line.strip() for line in TMUX_CONF.read_text().splitlines()
                  if line.strip() and not line.strip().startswith("#")]
    assert directives, "設定が 1 行も無い"
    # prefix S の割り当て (PLAN69) は別のテストで見る。ここは copy-mode の割り当てだけを比べる。
    binding_directives = [line for line in directives
                          if re.search(r"-T copy-mode(-vi)? ", line)]
    assert binding_directives == [
        "unbind-key -T copy-mode MouseDragEnd1Pane",
        "unbind-key -T copy-mode-vi MouseDragEnd1Pane",
        "bind-key -T copy-mode MouseDown1Pane select-pane",
        "bind-key -T copy-mode-vi MouseDown1Pane select-pane",
        r"bind-key -T copy-mode MouseDrag1Pane select-pane \; send-keys -X begin-selection",
        r"bind-key -T copy-mode-vi MouseDrag1Pane select-pane \; send-keys -X begin-selection",
        "bind-key -T copy-mode C-c send-keys -X copy-selection-and-cancel",
        "bind-key -T copy-mode-vi C-c send-keys -X copy-selection-and-cancel",
    ]


@needs_tmux
def test_hyperlinks_reach_the_outer_terminal():
    """OSC 8 のハイパーリンクを外側の端末へ書き出す。

    tmux は端末が ``Hls`` 能力を持つときだけ OSC 8 を出力し、持たない端末では文字列
    だけを描いてリンクを捨てる。tmux が ``xterm*`` へ既定で与える機能は
    ``clipboard/ccolour/cstyle/focus/title`` で ``hyperlinks`` を含まないため、
    宣言しないと Claude Code などが出す URL がクリックできなくなる。
    """
    capabilities = _client_capabilities(TMUX_CONF)

    hls = [line.strip() for line in capabilities.splitlines() if ": Hls:" in line]
    assert hls, "クライアントの能力表に Hls が無い"
    assert "[missing]" not in hls[0], f"Hls が定義されていない: {hls[0]}"


class _Server:
    """専用ソケットの tmux サーバーへ、端末ごとに違う環境でコマンドを打つ (#547)。

    ``DISPLAY`` などの値は、コマンドを打った端末 (tmux のクライアント) の環境として渡す。
    テストを走らせるシェルの ``DISPLAY``・``SSH_AUTH_SOCK`` などは、渡した値と混ざらないよう
    すべて外してから足す。ペインのプロセスの環境は、ペインのコマンドにファイルへ書かせて読む。
    """

    _CLEARED = ("TMUX", "TMUX_PANE", "DISPLAY", "SSH_AUTH_SOCK", "VSCODE_IPC_HOOK_CLI")

    def __init__(self, workdir: Path):
        self.socket = Path(tempfile.gettempdir()) / f"dvb547-{uuid.uuid4().hex[:8]}"
        self.workdir = workdir
        self._clients: list[tuple[subprocess.Popen, int]] = []
        self._count = 0

    def env(self, **terminal: str) -> dict[str, str]:
        env = {k: v for k, v in os.environ.items() if k not in self._CLEARED}
        env["TERM"] = "xterm-256color"
        env.update(terminal)
        return env

    def run(self, *args: str, terminal: dict[str, str] | None = None,
            check: bool = True) -> subprocess.CompletedProcess:
        shown = subprocess.run(["tmux", "-S", str(self.socket), *args],
                               capture_output=True, text=True, env=self.env(**(terminal or {})))
        if check:
            assert shown.returncode == 0, f"tmux {args} が失敗した: {shown.stderr}"
        return shown

    def start(self, *configs: Path, terminal: dict[str, str]) -> None:
        """``configs`` を読ませ、``terminal`` の環境の端末からサーバーを起動する。"""
        files: list[str] = []
        for config in configs:
            files += ["-f", str(config)]
        self.run(*files, "new-session", "-d", "-s", "keep", "sleep 300", terminal=terminal)

    def pane_command(self) -> tuple[str, Path]:
        """ペインのプロセスの環境をファイルへ書くコマンドと、書く先のパス。"""
        self._count += 1
        out = self.workdir / f"pane-{self._count}.env"
        return f"env > {out}.tmp && mv {out}.tmp {out}; exec sleep 300", out

    def attach(self, session: str, terminal: dict[str, str]) -> None:
        """``terminal`` の環境の端末から ``session`` へ attach し、つながるまで待つ。"""
        controller, tty = pty.openpty()
        client = subprocess.Popen(["tmux", "-S", str(self.socket), "attach", "-t", session],
                                  stdin=tty, stdout=tty, stderr=tty, env=self.env(**terminal))
        os.close(tty)
        self._clients.append((client, controller))

        def attached() -> bool:
            shown = self.run("list-clients", "-t", session, check=False)
            return bool(shown.stdout.strip())

        assert _wait_until(attached), f"{session} へ attach できなかった"

    def close(self) -> None:
        subprocess.run(["tmux", "-S", str(self.socket), "kill-server"],
                       capture_output=True, text=True, env=self.env())
        for client, controller in self._clients:
            client.terminate()
            with contextlib.suppress(subprocess.TimeoutExpired):
                client.wait(timeout=5)
            os.close(controller)
        with contextlib.suppress(FileNotFoundError):
            self.socket.unlink()


@pytest.fixture
def server(tmp_path):
    started = _Server(tmp_path)
    try:
        yield started
    finally:
        started.close()


def _read_env(path: Path) -> dict[str, str]:
    """ペインのコマンドが書いた ``env`` の出力を読む。"""
    assert _wait_until(path.exists), f"ペインのコマンドが環境を書かなかった: {path}"
    env: dict[str, str] = {}
    for line in path.read_text().splitlines():
        name, sep, value = line.partition("=")
        if sep:
            env[name] = value
    return env


def _update_environment(server: _Server) -> list[str]:
    shown = server.run("show-options", "-g", "update-environment")
    return _parse_options(shown.stdout).get("update-environment", [])


def _default_update_environment(tmp_path: Path) -> list[str]:
    """設定を読まない、同じ tmux の ``update-environment`` の既定。"""
    empty_conf = tmp_path / "empty.tmux.conf"
    empty_conf.write_text("")
    return _effective_options(empty_conf)["update-environment"]


@needs_tmux
def test_panes_do_not_inherit_display(server):
    """#547 条件 1: ``DISPLAY=:0`` の端末で立てたサーバーで、``DISPLAY=:0`` と ``DISPLAY=:1`` の
    端末から作ったセッション・ウィンドウ・ペインのどれにも ``DISPLAY`` が入らない。

    tmux の全体の環境はサーバーを起動した端末の ``DISPLAY`` を持ち、``update-environment`` は
    セッションを作った端末の ``DISPLAY`` をセッション環境へ写す。どちらか片方でも残るとペインに入る。
    """
    server.start(TMUX_CONF, terminal={"DISPLAY": ":0"})

    outputs: list[Path] = []
    for index, display in enumerate((":0", ":1")):
        terminal = {"DISPLAY": display}
        session = f"s{index}"
        command, out = server.pane_command()
        server.run("new-session", "-d", "-s", session, command, terminal=terminal)
        outputs.append(out)
        command, out = server.pane_command()
        server.run("new-window", "-t", session, command, terminal=terminal)
        outputs.append(out)
        command, out = server.pane_command()
        server.run("split-window", "-t", session, command, terminal=terminal)
        outputs.append(out)

    for out in outputs:
        assert "DISPLAY" not in _read_env(out), f"ペインに DISPLAY が入った: {out.name}"

    shown = server.run("show-environment", "-g")
    assert not [line for line in shown.stdout.splitlines() if line.startswith("DISPLAY=")], \
        "tmux の全体の環境に DISPLAY が残っている"


@needs_tmux
def test_update_environment_replaces_only_the_leading_display(server, tmp_path):
    """#547 条件 3 (決定 2): 既定の先頭の ``DISPLAY`` だけを ``DEVBASE_NO_DISPLAY`` に置き換え、
    2 つ目以降の既定 (``SSH_AUTH_SOCK`` など) は tmux の版の並びのまま残す。

    置き換えは「先頭が ``DISPLAY`` である」ことを前提にする。実効値を比べるだけでは先頭が何で
    あっても通るので、設定を読まない tmux の既定の先頭が ``DISPLAY`` であることも確かめる。
    同じ設定を読み直しても並びが変わらないことも見る (読み直すたびに要素が減る書き方を落とす)。
    """
    defaults = _default_update_environment(tmp_path)
    assert defaults[0] == "DISPLAY", f"tmux の既定の先頭が DISPLAY でない: {defaults}"

    server.start(TMUX_CONF, terminal={"DISPLAY": ":0"})
    expected = ["DEVBASE_NO_DISPLAY", *defaults[1:]]
    assert _update_environment(server) == expected

    server.run("source-file", str(TMUX_CONF))
    assert _update_environment(server) == expected, "読み直すと update-environment が変わった"


@needs_tmux
def test_attach_still_refreshes_other_variables(server):
    """#547 条件 3: ``DISPLAY`` 以外の既定の変数は、これまでどおり attach のたびにセッション環境へ写る。"""
    server.start(TMUX_CONF, terminal={"DISPLAY": ":0"})
    server.run("new-session", "-d", "-s", "work", "sleep 300",
               terminal={"DISPLAY": ":0", "SSH_AUTH_SOCK": "/before/agent"})

    server.attach("work", terminal={"DISPLAY": ":1", "SSH_AUTH_SOCK": "/after/agent"})

    shown = server.run("show-environment", "-t", "work")
    lines = shown.stdout.splitlines()
    assert "SSH_AUTH_SOCK=/after/agent" in lines, lines
    assert not [line for line in lines if line.startswith("DISPLAY=")], lines


@needs_tmux
def test_reloading_keeps_variables_the_user_appended(server, tmp_path):
    """#547 条件 3 (決定 2): 利用者が ``set -ga`` で足した変数は、既定の設定を読み直しても消えない。

    [0] を空ける書き方だと、利用者が足した最初の変数が [0] に入り、``/etc/tmux.conf`` を
    読み直すと黙って消える。環境変数ガイドが勧める ``VSCODE_IPC_HOOK_CLI`` で確かめる。
    """
    user_conf = tmp_path / "user.tmux.conf"
    user_conf.write_text('set -ga update-environment " VSCODE_IPC_HOOK_CLI"\n')

    server.start(TMUX_CONF, user_conf, terminal={"DISPLAY": ":0"})
    server.run("source-file", str(TMUX_CONF))
    server.run("source-file", str(TMUX_CONF))

    assert "VSCODE_IPC_HOOK_CLI" in _update_environment(server)

    server.run("new-session", "-d", "-s", "work", "sleep 300",
               terminal={"DISPLAY": ":1", "VSCODE_IPC_HOOK_CLI": "/v"})
    shown = server.run("show-environment", "-t", "work")
    assert "VSCODE_IPC_HOOK_CLI=/v" in shown.stdout.splitlines(), shown.stdout


@needs_tmux
def test_user_config_can_bring_display_back(server, tmp_path):
    """#547 条件 5 (決定 3): ``~/.tmux.conf`` に ``set -ga update-environment DISPLAY`` と書けば、
    セッションを作った端末の ``DISPLAY`` がペインに入る。利用者向けの文書の戻し方と同じ 1 行。
    """
    user_conf = tmp_path / "user.tmux.conf"
    user_conf.write_text("set -ga update-environment DISPLAY\n")
    server.start(TMUX_CONF, user_conf, terminal={"DISPLAY": ":0"})

    terminal = {"DISPLAY": ":1"}
    command, first = server.pane_command()
    server.run("new-session", "-d", "-s", "work", command, terminal=terminal)
    command, second = server.pane_command()
    server.run("new-window", "-t", "work", command, terminal=terminal)

    for out in (first, second):
        assert _read_env(out).get("DISPLAY") == ":1", f"戻したのにペインに DISPLAY=:1 が無い: {out.name}"


def test_user_docs_show_how_to_bring_display_back():
    """#547 条件 5: 戻し方の 1 行が利用者向けの文書にある。"""
    docs = Path(__file__).resolve().parents[2] / "docs" / "user" / "container-operations.md"
    assert "set -ga update-environment DISPLAY" in docs.read_text()


def _prefix_keys(config: Path) -> list[str]:
    """``config`` を読ませた tmux の ``list-keys -T prefix`` の行。"""
    socket = Path(tempfile.gettempdir()) / f"dvb69-{uuid.uuid4().hex[:8]}"
    env = {k: v for k, v in os.environ.items() if k != "TMUX"}
    base = ["tmux", "-S", str(socket)]
    started = subprocess.run([*base, "-f", str(config), "new-session", "-d"],
                             capture_output=True, text=True, env=env)
    assert started.returncode == 0, f"tmux の起動に失敗した: {started.stderr}"
    try:
        shown = subprocess.run([*base, "list-keys", "-T", "prefix"],
                               capture_output=True, text=True, env=env, check=True)
        return shown.stdout.splitlines()
    finally:
        subprocess.run([*base, "kill-server"], capture_output=True, text=True, env=env)
        with contextlib.suppress(FileNotFoundError):
            socket.unlink()


@needs_tmux
def test_prefix_s_opens_session_chooser():
    """PLAN69 条件 13 / PLAN71 条件 11: prefix S の割り当てがちょうど 1 つあり、
    押した pane の ID を ``TMUX_PANE`` で渡して ``run-shell`` で ``tmux-menu`` を呼ぶ。

    既定の tmux には prefix S の割り当てが無い (3.6・3.7b で確認)。一覧の定義は
    ``tmux-session`` にだけあり、割り当ては template を持たない (PLAN71 決定 2・決定 4)。
    """
    bound = [line for line in _prefix_keys(TMUX_CONF)
             if re.match(r"bind-key\s+(-r\s+)?-T prefix\s+S\s", line)]
    assert len(bound) == 1, bound
    assert re.search(r'\sS\s+run-shell\s+"TMUX_PANE=#\{pane_id\} tmux-menu"\s*$',
                     bound[0]), bound[0]
