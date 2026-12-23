"""``containers/base`` の tmux のコマンドを実物の tmux で試すための共通の harness。

利用者の tmux サーバーには触れない。``TmuxEnv`` は ``$TMPDIR`` 直下の短い名前の
ディレクトリへ ``TMUX_TMPDIR`` を向け、pytest が継承した ``TMUX`` / ``TMUX_PANE`` を消した
環境を 1 つ作る (``TMUX`` が残ると tmux は ``TMUX_TMPDIR`` を無視して利用者のサーバーへ繋ぐ)。
スクリプトは ``-S`` を受け取らず既定のソケットへ繋ぐため、テスト側の操作とスクリプトの実行を
同じ環境でそろえる。

``ScriptTmuxEnv`` は、そのうえで ``PATH`` の先頭の ``fake/`` に故障を差し込む ``tmux`` と
偽の ``date`` を置く。``tmux_harness.py`` は ``test_`` で始まらないため pytest は収集しない。
"""

from __future__ import annotations

import contextlib
import os
import pty
import re
import shlex
import shutil
import signal
import subprocess
import tempfile
import threading
import time
from pathlib import Path

import pytest

BASE_DIR = Path(__file__).resolve().parents[2] / "containers" / "base"
SCRIPT = BASE_DIR / "tmux-session"
SHORT_NAMES = ("tmux-go", "tmux-peek", "tmux-kill", "tmux-menu")

needs_tmux = pytest.mark.skipif(shutil.which("tmux") is None, reason="tmux が無い環境")


def wait(predicate, timeout: float = 10.0, interval: float = 0.05):
    """``predicate()`` が真を返すまで待ち、その値を返す。待ち切れなければ失敗にする。"""
    deadline = time.monotonic() + timeout
    while True:
        value = predicate()
        if value:
            return value
        if time.monotonic() > deadline:
            raise AssertionError(f"待ち切れなかった: {predicate}")
        time.sleep(interval)


def process_name(pid: str) -> str:
    """``pid`` のプロセスの名前 (``ps`` の ``comm``)。プロセスが無ければ空。"""
    done = subprocess.run(["ps", "-o", "comm=", "-p", pid], capture_output=True, text=True)
    return done.stdout.strip()


class Client:
    """pty に繋いだ 1 つのプロセス (tmux のクライアント)。出力を読み続ける。"""

    def __init__(self, argv: list[str], env: dict[str, str]):
        self.controller, terminal = pty.openpty()
        self.tty = os.ttyname(terminal)
        self.proc = subprocess.Popen(argv, stdin=terminal, stdout=terminal,
                                     stderr=terminal, env=env)
        os.close(terminal)
        self._buf = bytearray()
        self._lock = threading.Lock()
        self._reader = threading.Thread(target=self._read, daemon=True)
        self._reader.start()

    def _read(self) -> None:
        while True:
            try:
                data = os.read(self.controller, 65536)
            except OSError:
                return
            if not data:
                return
            with self._lock:
                self._buf += data

    def output(self) -> str:
        with self._lock:
            return self._buf.decode("utf-8", "replace")

    def send(self, data: str) -> None:
        os.write(self.controller, data.encode())

    def close(self) -> None:
        if self.proc.poll() is None:
            self.proc.terminate()
            with contextlib.suppress(subprocess.TimeoutExpired):
                self.proc.wait(timeout=5)
        with contextlib.suppress(OSError):
            os.close(self.controller)


class TmuxEnv:
    """テスト専用の tmux サーバーと、それを指す環境。"""

    def __init__(self, root: Path, conf: Path | None = None, fake: Path | None = None):
        self.root = root
        self.conf = conf or Path("/dev/null")
        self.bin = root / "bin"
        self.bin.mkdir()
        for name in ("tmux-session", *SHORT_NAMES):
            (self.bin / name).symlink_to(SCRIPT)
        path = f"{self.bin}:{os.environ.get('PATH', '/usr/bin:/bin')}"
        if fake is not None:
            path = f"{fake}:{path}"
        self.env = {k: v for k, v in os.environ.items()
                    if k not in ("TMUX", "TMUX_PANE", "ENV", "BASH_ENV")}
        self.env.update(TMUX_TMPDIR=str(root), TERM="xterm-256color",
                        SHELL="/bin/sh", PATH=path, PS1="$ ", LANG="C.UTF-8")
        self.clients: list[Client] = []
        self.servers: list[NamedServer] = []
        self.screens: list[Screen] = []

    # --- tmux の操作 ---

    def tmux(self, *args: str, check: bool = True) -> subprocess.CompletedProcess:
        done = subprocess.run(["tmux", *args], capture_output=True, text=True,
                              env=self.env)
        if check:
            assert done.returncode == 0, f"tmux {args} が失敗した: {done.stderr}"
        return done

    def new(self, name: str, *cmd: str) -> str:
        """セッションを作り、その ID を返す。最初の 1 つがサーバーを起動する。

        pane のプロセスが exec を終えるまで待ってから返す。``new-session`` は、サーバーが
        fork した子がシェル (または ``cmd``) を exec する前に返る。その間の
        ``pane_current_command`` は ``tmux`` に見えるため、すぐ後に走らせたスクリプトが
        「シェル以外が動いている」と読む (負荷のある Linux で 3000 回に 64 回)。
        """
        self.tmux("-f", str(self.conf), "new-session", "-d", "-s", name,
                  "-x", "120", "-y", "40", *cmd)
        sid = self.sid(name)
        wait(lambda: self.panes_started(sid))
        return sid

    def panes_started(self, sid: str) -> bool:
        """``sid`` の pane のプロセスが、すべて exec を終えているか。

        exec の前の子はサーバーの複製で、プロセスの名前がサーバーと同じである。
        """
        shown = self.tmux("list-panes", "-s", "-t", sid, "-F", "#{pid} #{pane_pid}",
                          check=False)
        pairs = [line.split() for line in shown.stdout.splitlines()]
        return all(process_name(pane) != process_name(server) for server, pane in pairs)

    def sessions(self) -> dict[str, str]:
        """``{名前: ID}``。サーバーが無ければ空。"""
        done = self.tmux("list-sessions", "-F", "#{session_id} #{session_name}",
                         check=False)
        result = {}
        for line in done.stdout.splitlines():
            sid, _, name = line.partition(" ")
            result[name] = sid
        return result

    def sid(self, name: str) -> str:
        return self.sessions()[name]

    def clients_of(self, sid: str) -> set[str]:
        done = self.tmux("list-clients", "-t", sid, "-F", "#{client_name}", check=False)
        return set(done.stdout.split())

    def all_clients(self) -> dict[str, str]:
        """``{端末名: セッション ID}``"""
        done = self.tmux("list-clients", "-F", "#{client_name} #{session_id}", check=False)
        return dict(line.split(" ", 1) for line in done.stdout.splitlines())

    def spawn(self, argv: list[str], env: dict[str, str] | None = None) -> Client:
        client = Client(argv, env or self.env)
        self.clients.append(client)
        return client

    def attach(self, sid: str) -> Client:
        """端末を 1 つ ``sid`` へ繋ぎ、繋がるまで待つ。"""
        client = self.spawn(["tmux", "attach-session", "-t", sid])
        wait(lambda: self.all_clients().get(client.tty) == sid)
        return client

    def server(self, name: str) -> NamedServer:
        """同じソケットのディレクトリに、``tmux -L name`` で立てる別のサーバー。"""
        server = NamedServer(self, name)
        self.servers.append(server)
        return server

    def screen(self, *argv: str, rows: int = 50) -> Screen:
        """``argv`` を、tmux の外の ``rows`` 行の端末で動かす。"""
        screen = Screen(self.root / f"screen{len(self.screens)}", argv, self.env, rows)
        self.screens.append(screen)
        return screen

    def inside_env(self, sid: str) -> dict[str, str]:
        """``sid`` の pane の中のシェルと同じ ``TMUX`` / ``TMUX_PANE`` を持つ環境。"""
        shown = self.tmux("display-message", "-p", "-t", sid,
                          "#{socket_path},#{pid},0 #{pane_id}").stdout.strip()
        tmux_var, pane = shown.split(" ")
        return {**self.env, "TMUX": tmux_var, "TMUX_PANE": pane}

    # --- tmux-session の実行 ---

    def run(self, *argv: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
        prog, *args = argv
        return subprocess.run([str(self.bin / prog), *args], capture_output=True,
                              text=True, env=env or self.env, timeout=30)

    def close(self) -> None:
        # needs_tmux の付かないテストも tm を使う。tmux が無い環境でも後片付けを終える。
        if shutil.which("tmux", path=self.env["PATH"]) is not None:
            for server in (*self.screens, *self.servers, self):
                server.tmux("kill-server", check=False)
        for client in self.clients:
            client.close()
        shutil.rmtree(self.root, ignore_errors=True)


class NamedServer(TmuxEnv):
    """``TmuxEnv`` と同じ環境で、``-L`` の名前のソケットに立つサーバー。後片付けは親が行う。"""

    def __init__(self, base: TmuxEnv, name: str):
        self.root, self.conf, self.bin = base.root, base.conf, base.bin
        self.env, self.clients = base.env, base.clients
        self.name = name

    def tmux(self, *args: str, check: bool = True) -> subprocess.CompletedProcess:
        return super().tmux("-L", self.name, *args, check=check)

    @contextlib.contextmanager
    def stopped(self):
        """サーバーを SIGSTOP で止め、繋がるが答えない状態にする。抜けるときに再開する。"""
        pid = int(self.tmux("display-message", "-p", "#{pid}").stdout)
        os.kill(pid, signal.SIGSTOP)
        try:
            yield
        finally:
            os.kill(pid, signal.SIGCONT)

    def crash(self) -> Path:
        """サーバーを SIGKILL で終わらせ、残ったソケットのパスを返す。"""
        shown = self.tmux("display-message", "-p", "#{pid} #{socket_path}").stdout.strip()
        pid, path = shown.split(" ", 1)
        os.kill(int(pid), signal.SIGKILL)
        wait(lambda: self.sessions() == {})
        return Path(path)


class Screen:
    """画面を文字として読める端末。

    ``Client.output()`` は端末へ流れた制御文字の並びで、いま画面に何が見えているかが
    分からない。ここでは端末の役を別の tmux にさせ、``capture-pane`` で画面を読む。その
    ソケットは ``tmux-<uid>/`` の外に置くため、試す対象のサーバーの一覧には入らない。
    """

    def __init__(self, socket: Path, argv: tuple[str, ...], env: dict[str, str],
                 rows: int):
        self.socket = socket
        self.env = env
        command = shlex.join(["env", "-u", "TMUX", "-u", "TMUX_PANE", *argv])
        self.tmux("-f", "/dev/null", "new-session", "-d", "-x", "160", "-y", str(rows), command,
                  ";", "set-option", "-g", "status", "off")
        self.tty = self.tmux("display-message", "-p", "#{pane_tty}").stdout.strip()

    def tmux(self, *args: str, check: bool = True) -> subprocess.CompletedProcess:
        done = subprocess.run(["tmux", "-S", str(self.socket), *args], capture_output=True,
                              text=True, env=self.env)
        if check:
            assert done.returncode == 0, f"tmux {args} が失敗した: {done.stderr}"
        return done

    def text(self) -> str:
        return self.tmux("capture-pane", "-p").stdout

    def line(self, word: str) -> str:
        """``word`` を含む最初の行。無ければ空。"""
        return next((line for line in self.text().splitlines() if word in line), "")

    def cursor_line(self) -> str:
        """メニューか一覧で、カーソルのある (黄の背景か反転の) 行。無ければ空。"""
        for line in self.tmux("capture-pane", "-p", "-e").stdout.splitlines():
            if re.search(r"\x1b\[(?:\d+;)*(?:43|7)(?:;\d+)*m", line):
                return re.sub(r"\x1b\[[\d;]*m", "", line)
        return ""

    def press(self, *keys: str) -> None:
        self.tmux("send-keys", *keys)

    def choose(self, word: str) -> None:
        """カーソルを ``word`` を含む行へ動かし、Enter で選ぶ。

        繋いだ直後の端末は入力を捨てることがあるため、動かなければ送り直す。
        """
        def on_word() -> bool:
            before = self.cursor_line()
            if word in before:
                return True
            if before:
                self.press("Down")
                with contextlib.suppress(AssertionError):
                    wait(lambda: self.cursor_line() != before, timeout=1.0)
            return False

        def left() -> bool:
            self.press("Enter")
            with contextlib.suppress(AssertionError):
                return wait(lambda: word not in self.cursor_line(), timeout=2.0)
            return False

        wait(on_word)
        wait(left)


def short_root() -> Path:
    # UNIX ソケットのパス長には OS の上限 (macOS で 104 バイト) があるため、pytest の
    # 一時ディレクトリではなく $TMPDIR 直下の短い名前を使う。
    return Path(tempfile.mkdtemp(prefix="dvb69-", dir=tempfile.gettempdir()))



# 故障の表 (<root>/faults) の 1 行 = 1 規則。<動作>\t<前方一致の文字列>。
# 引数を空白 1 つで連結した "$*" が規則の文字列で始まる呼び出しだけに効く。
# 当たらない呼び出しは実物の tmux へ引数・環境・標準入出力をそのまま渡す。
_FAULT_WRAPPER = """#!/bin/sh
real={real}
faults={faults}
if [ -f "$faults" ]; then
	args="$*"
	tab=$(printf '\\t')
	while IFS="$tab" read -r action prefix; do
		[ -n "$action" ] || continue
		case "$args" in
		"$prefix"*) ;;
		*) continue ;;
		esac
		case "$action" in
		fail)
			echo "injected failure: $args" >&2
			exit 1
			;;
		vanish=*)
			"$real" kill-session -t "=${{action#vanish=}}" >/dev/null 2>&1 || true
			break
			;;
		esac
	done < "$faults"
fi
exec "$real" "$@"
"""

# date +%s にだけ FAKE_DATE_OFFSET 秒を足す。ほかの呼び出しは実物へ渡す。
_FAKE_DATE = """#!/bin/sh
real={real}
if [ "$#" = 1 ] && [ "$1" = "+%s" ]; then
	now=$("$real" +%s)
	echo $((now + ${{FAKE_DATE_OFFSET:-0}}))
	exit 0
fi
exec "$real" "$@"
"""


def write_fake_date(directory: Path) -> Path:
    """``directory/date`` に偽の ``date`` を置く。進める秒は環境変数 ``FAKE_DATE_OFFSET`` で渡す。"""
    path = directory / "date"
    path.write_text(_FAKE_DATE.format(real=shlex.quote(shutil.which("date") or "/bin/date")))
    path.chmod(0o755)
    return path


class ScriptTmuxEnv(TmuxEnv):
    """``fake/`` に故障を差し込む ``tmux`` と偽の ``date`` を置いた隔離環境。

    故障の表は、準備 (セッションと端末を作る) が終わってから書く。準備の tmux の操作も
    ラッパーを通るため、先に書くと準備そのものが失敗する。
    """

    def __init__(self, root: Path):
        fake = root / "fake"
        fake.mkdir()
        self.faults = root / "faults"
        real_tmux = shutil.which("tmux") or "/nonexistent/tmux"
        wrapper = fake / "tmux"
        wrapper.write_text(_FAULT_WRAPPER.format(real=shlex.quote(real_tmux),
                                                 faults=shlex.quote(str(self.faults))))
        wrapper.chmod(0o755)
        write_fake_date(fake)
        super().__init__(root, fake=fake)

    def _add_rule(self, action: str, prefix: str) -> None:
        with self.faults.open("a") as table:
            table.write(f"{action}\t{prefix}\n")

    def fail(self, prefix: str) -> None:
        """``prefix`` で始まる tmux の呼び出しを、実物を呼ばずに終了コード 1 で終える。"""
        self._add_rule("fail", prefix)

    def vanish(self, session: str, prefix: str) -> None:
        """``prefix`` で始まる tmux の呼び出しの直前に、``session`` を実物で消す。"""
        self._add_rule(f"vanish={session}", prefix)

    def sh(self, script: str, *args: str, env: dict[str, str] | None = None,
           clock: int = 0) -> subprocess.CompletedProcess:
        """``sh containers/base/<script> <args...>`` を実行する (git の上で実行権が無い)。

        ``clock`` 秒だけ ``date +%s`` を進める。``env`` の既定は tmux の外 (``self.env``)。
        """
        run_env = {**(env or self.env), "FAKE_DATE_OFFSET": str(clock)}
        return subprocess.run(["sh", str(BASE_DIR / script), *args], capture_output=True,
                              text=True, env=run_env, timeout=30)
