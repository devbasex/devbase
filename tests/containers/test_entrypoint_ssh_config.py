"""entrypoint の ssh の設定の復元 (#552 / devbase_setup_ssh_config)

``DEVBASE_ENTRYPOINT_LIB_ONLY=1`` で関数を読み、置き先を一時のディレクトリへ向ける。
``sudo`` は引数をそのまま実行する偽の実装に差し替える。実の ssh・実の docker には触れない。
"""

from __future__ import annotations

import base64
import io
import os
import stat
import subprocess
import tarfile
from pathlib import Path

import pytest

ENTRYPOINT = Path(__file__).resolve().parents[2] / "containers" / "base" / "entrypoint.sh"

GOOD_CONFIG = (
    "Host agent-server-a\n"
    "  HostName i-0123456789\n"
    "  User ubuntu\n"
    "  ProxyCommand env AWS_PROFILE=p AWS_REGION=ap-northeast-1 AWS_DEFAULT_REGION=ap-northeast-1 "
    "tst552-proxy %h %p\n"
)
SCRIPT = b'#!/bin/sh\necho "region=$AWS_REGION profile=$AWS_PROFILE"\n'


def make_value(members: dict, *, raw: dict | None = None) -> str:
    """members: 名前 -> bytes。raw: 名前 -> TarInfo 風の (type, linkname)。"""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name, data in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mode = 0o644
            tar.addfile(info, io.BytesIO(data))
        for name, (kind, link) in (raw or {}).items():
            info = tarfile.TarInfo(name)
            info.type = kind
            info.linkname = link
            tar.addfile(info)
    return base64.b64encode(buf.getvalue()).decode()


class Env:
    def __init__(self, tmp_path: Path, *, sudo: str = "exec \"$@\"") -> None:
        self.root = tmp_path
        self.conf = tmp_path / "ssh_config.d"
        self.bin = tmp_path / "bin"
        self.stub = tmp_path / "stub"
        self.ssh_dir = tmp_path / "persistent_ssh"
        for d in (self.conf, self.bin, self.stub, self.ssh_dir):
            d.mkdir()
        (self.ssh_dir / "config").write_text("keep\n")
        self.write_stub("sudo", f'#!/bin/sh\n[ "$1" = -n ] && shift\n{sudo}\n')

    def write_stub(self, name: str, body: str) -> None:
        p = self.stub / name
        p.write_text(body)
        p.chmod(0o755)

    def run(self, value: str | None, *, extra_env: dict | None = None,
            call: str | None = None) -> subprocess.CompletedProcess:
        base = {k: v for k, v in os.environ.items()
                if not k.startswith(("DEVBASE_", "SSH_CONFIG", "AWS_"))}
        if value is not None:
            base["SSH_CONFIG_BASE64"] = value
        base.update(extra_env or {})
        base["PATH"] = f"{self.stub}:{base['PATH']}"
        base["HOME"] = str(self.root / "home")
        script = (f'DEVBASE_ENTRYPOINT_LIB_ONLY=1 . "{ENTRYPOINT}"\n'
                  f'{call or f"devbase_setup_ssh_config {self.conf} {self.bin}"}\necho "rc=$?"\n')
        return subprocess.run(["bash", "-c", script], cwd=self.root, env=base,
                              capture_output=True, text=True)

    def ssh_g(self, host: str, env: dict | None = None) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["ssh", "-G", "-F", str(self.conf / "50-devbase.conf"), host],
            capture_output=True, text=True, env={**os.environ, **(env or {})})


@pytest.fixture
def env(tmp_path: Path) -> Env:
    return Env(tmp_path)


def good_value(extra_members: dict | None = None, config: str = GOOD_CONFIG) -> str:
    members = {"config": config.encode(), "bin/tst552-proxy": SCRIPT}
    members.update(extra_members or {})
    return make_value(members)


def test_受け入れ2_復元してssh_Gが値を返す(env: Env) -> None:
    r = env.run(good_value())
    assert r.returncode == 0 and "rc=0" in r.stdout, r.stderr
    conf = env.conf / "50-devbase.conf"
    assert conf.read_text().startswith("# devbase が SSH_CONFIG_BASE64 から作った")
    g = env.ssh_g("agent-server-a")
    assert g.returncode == 0
    assert "hostname i-0123456789" in g.stdout
    assert "proxycommand env AWS_PROFILE=p AWS_REGION=ap-northeast-1" in g.stdout
    script = env.bin / "tst552-proxy"
    assert script.read_bytes() == SCRIPT
    assert stat.S_IMODE(script.stat().st_mode) == 0o755
    assert (env.conf / "50-devbase.bin.list").read_text() == "tst552-proxy\n"


def test_受け入れ3_共通のssh領域は変わらない(env: Env) -> None:
    before = {p.name: (p.read_text(), p.stat().st_mtime_ns) for p in env.ssh_dir.iterdir()}
    env.run(good_value())
    after = {p.name: (p.read_text(), p.stat().st_mtime_ns) for p in env.ssh_dir.iterdir()}
    assert before == after


def test_受け入れ4_別グループの層に相手が現れない(tmp_path: Path) -> None:
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    a, b = Env(tmp_path / "a"), Env(tmp_path / "b")
    a.run(good_value())
    b.run(good_value(config="Host group-b\n  HostName b.example\n"))
    assert "hostname i-0123456789" in a.ssh_g("agent-server-a").stdout
    assert "hostname b.example" in b.ssh_g("group-b").stdout
    assert "hostname b.example" not in a.ssh_g("group-b").stdout
    assert "hostname i-0123456789" not in b.ssh_g("agent-server-a").stdout


def test_受け入れ5_管理外の同名は上書きしない(env: Env) -> None:
    (env.bin / "tst552-proxy").write_text("mine\n")
    r = env.run(good_value())
    assert "rc=0" in r.stdout
    assert (env.bin / "tst552-proxy").read_text() == "mine\n"
    assert "tst552-proxy は devbase が置いたものでないため置きません" in r.stderr


@pytest.mark.parametrize("name", ["sudo", "true", "test", "git"])
def test_受け入れ5_PATH上の既存コマンドを隠さない(env: Env, name: str) -> None:
    value = make_value({"config": GOOD_CONFIG.encode(), f"bin/{name}": SCRIPT})
    r = env.run(value)
    assert "rc=0" in r.stdout
    assert not (env.bin / name).exists()
    assert f"{name} は PATH 上の既存のコマンドを隠すため置きません" in r.stderr


def test_受け入れ6_読めない設定は置かない_スクリプトは置く(env: Env) -> None:
    value = good_value(config="Host a\n  Port notanumber\n")
    r = env.run(value)
    assert "rc=0" in r.stdout
    assert not (env.conf / "50-devbase.conf").exists()
    assert "ssh の設定を読めないため置きません" in r.stderr
    assert (env.bin / "tst552-proxy").exists()


@pytest.mark.parametrize("config", [
    "Host *\n  ProxyCommand foo\n",
    "Host a\n  UseKeychain yes\n",
    "Match exec true\n  User x\n",
    "Host a\n  LocalCommand id\n  PermitLocalCommand yes\n",
    "Include /etc/passwd\nHost a\n",
    "Host a\n  ForwardAgent yes\n",
    "Host a*\n  User x\n",
    "Host a\n  ProxyCommand foo; id\n",
    "Host a\n  ProxyCommand foo $(id)\n",
    "Host a\n  ProxyCommand foo | cat\n",
    "ProxyCommand foo\nHost a\n  User x\n",
    "HostName evil.example\nHost a\n  User x\n",
    "# c\n\nUser x\n",
])
def test_受け入れ6b_危険な指示は置かない(env: Env, config: str) -> None:
    r = env.run(good_value(config=config))
    assert "rc=0" in r.stdout
    assert not (env.conf / "50-devbase.conf").exists()
    assert "Warning: ssh の設定を置きません" in r.stderr


def test_許可リストの指示語だけの区画は置く(env: Env) -> None:
    cfg = ("Host a b\n  HostName h\n  Port 22\n  IdentityFile ~/.ssh/k\n  IdentitiesOnly yes\n"
           "  ServerAliveInterval 30\n  ServerAliveCountMax 3\n  StrictHostKeyChecking no\n"
           "  UserKnownHostsFile /dev/null\n  ProxyJump j\n")
    env.run(good_value(config=cfg))
    assert (env.conf / "50-devbase.conf").exists()


def test_受け入れ7_秘密鍵のメンバーは置かない(env: Env) -> None:
    key = b"-----BEGIN OPENSSH PRIVATE KEY-----\nxx\n-----END OPENSSH PRIVATE KEY-----\n"
    value = good_value({"bin/leaky": key, "bin/id_ed25519": b"x"})
    r = env.run(value)
    assert "rc=0" in r.stdout
    assert not (env.bin / "leaky").exists()
    assert not (env.bin / "id_ed25519").exists()
    assert "置かないメンバー: bin/leaky" in r.stderr
    assert "置かないメンバー: bin/id_ed25519" in r.stderr
    assert (env.bin / "tst552-proxy").exists()


def test_受け入れ8_環境の別のリージョンに負けない(env: Env) -> None:
    env.run(good_value())
    conf = (env.conf / "50-devbase.conf").read_text()
    cmd = next(l for l in conf.splitlines() if "ProxyCommand" in l).split("ProxyCommand ", 1)[1]
    cmd = cmd.replace("tst552-proxy %h %p", f"{env.bin}/tst552-proxy h 22")
    r = subprocess.run(["sh", "-c", cmd], capture_output=True, text=True,
                       env={**os.environ, "AWS_REGION": "us-east-1", "AWS_PROFILE": "other"})
    assert "region=ap-northeast-1 profile=p" in r.stdout


def test_受け入れ10_PATHに無いProxyCommandの実コマンドを警告(env: Env) -> None:
    cfg = ("Host a\n  ProxyCommand env AWS_PROFILE=p AWS_REGION=r missing-tool %h\n"
           "Host b\n  ProxyCommand /abs/path/tool %h\n"
           "Host c\n  ProxyCommand ssh -W %h:%p x\n")
    r = env.run(make_value({"config": cfg.encode()}))
    assert "ProxyCommand の missing-tool が PATH にありません" in r.stderr
    assert "/abs/path/tool" not in r.stderr
    assert "ProxyCommand の env" not in r.stderr
    assert "ProxyCommand の ssh が" not in r.stderr


def test_置いたスクリプトは警告しない(env: Env) -> None:
    r = env.run(good_value())
    assert "PATH にありません" not in r.stderr


def test_受け入れ11_値が無ければ一覧のものだけ消す(env: Env) -> None:
    env.run(good_value())
    (env.bin / "mine").write_text("mine\n")
    r = env.run(None)
    assert "rc=0" in r.stdout
    assert not (env.bin / "tst552-proxy").exists()
    assert not (env.conf / "50-devbase.conf").exists()
    assert not (env.conf / "50-devbase.bin.list").exists()
    assert (env.bin / "mine").read_text() == "mine\n"


def test_受け入れ11_configだけの値を外すとconfも消す(env: Env) -> None:
    env.run(make_value({"config": GOOD_CONFIG.encode()}))
    assert (env.conf / "50-devbase.conf").exists()
    r = env.run(None)
    assert "rc=0" in r.stdout
    assert not (env.conf / "50-devbase.conf").exists()


def test_受け入れ11_値も一覧も無ければ何もしない(env: Env) -> None:
    (env.bin / "mine").write_text("mine\n")
    (env.conf / "99-user.conf").write_text("x\n")
    r = env.run(None)
    assert "rc=0" in r.stdout and r.stderr == ""
    assert sorted(p.name for p in env.bin.iterdir()) == ["mine"]
    assert (env.conf / "99-user.conf").exists()


def test_値が変わると前回のコマンドのうち今回に無いものを消す(env: Env) -> None:
    env.run(make_value({"config": GOOD_CONFIG.encode(), "bin/old": SCRIPT}))
    env.run(make_value({"config": GOOD_CONFIG.encode(), "bin/new": SCRIPT}))
    assert not (env.bin / "old").exists()
    assert (env.bin / "new").exists()
    assert (env.conf / "50-devbase.bin.list").read_text() == "new\n"


def test_受け入れ12_上限超過は置かない(env: Env) -> None:
    r = env.run("A" * 65537)
    assert "rc=0" in r.stdout
    assert "大きすぎる" in r.stderr
    assert not (env.conf / "50-devbase.conf").exists()


def test_受け入れ12_上限ちょうどは読める(env: Env) -> None:
    value = good_value()
    assert len(value) <= 65536
    r = env.run(value)
    assert (env.conf / "50-devbase.conf").exists(), r.stderr


@pytest.mark.parametrize("value", ["!!!not-base64!!!", base64.b64encode(b"not a tar").decode()])
def test_受け入れ12_不正な値は置かず0(env: Env, value: str) -> None:
    r = env.run(value)
    assert "rc=0" in r.stdout
    assert "Warning: SSH_CONFIG_BASE64 を読めない" in r.stderr
    assert not (env.conf / "50-devbase.conf").exists()


def test_展開後が大きすぎる値は置かない(env: Env) -> None:
    big = make_value({"config": GOOD_CONFIG.encode(), "bin/big": b"0" * 300000})
    assert len(big) < 65536
    r = env.run(big)
    assert "rc=0" in r.stdout
    assert "展開後が大きすぎる" in r.stderr
    assert not (env.conf / "50-devbase.conf").exists()


def test_メンバーが多すぎる値は置かない(env: Env) -> None:
    value = make_value({"config": GOOD_CONFIG.encode(),
                        **{f"bin/s{i}": b"x" for i in range(40)}})
    r = env.run(value)
    assert "rc=0" in r.stdout
    assert not (env.conf / "50-devbase.conf").exists()


def test_リンクのメンバーは置かず先を読まない(env: Env) -> None:
    value = make_value(
        {"bin/ok": SCRIPT},
        raw={"config": (tarfile.SYMTYPE, "/etc/hosts"),
             "bin/x": (tarfile.SYMTYPE, "/etc/hosts"),
             "bin/h": (tarfile.LNKTYPE, "bin/ok"),
             "bin/dev": (tarfile.CHRTYPE, "")},
    )
    r = env.run(value)
    assert "rc=0" in r.stdout
    assert not (env.conf / "50-devbase.conf").exists()
    for n in ("x", "h", "dev"):
        assert not (env.bin / n).exists()
        assert f"置かないメンバー: bin/{n}" in r.stderr
    assert "置かないメンバー: config" in r.stderr
    assert (env.bin / "ok").exists()


def test_受け入れ13_マウント点は置かず消さず起動を止めない(env: Env) -> None:
    env.write_stub("mountpoint", "#!/bin/sh\ncase \"$2\" in *50-devbase.conf|*tst552-proxy) exit 0;; esac\nexit 1\n")
    r = env.run(good_value())
    assert "rc=0" in r.stdout
    assert "はマウント点のため置きません" in r.stderr
    assert not (env.conf / "50-devbase.conf").exists()
    assert not (env.bin / "tst552-proxy").exists()


def test_受け入れ13_sudoが失敗しても親が書ければ置く(tmp_path: Path) -> None:
    e = Env(tmp_path, sudo="exit 1")
    r = e.run(good_value())
    assert "rc=0" in r.stdout
    assert (e.conf / "50-devbase.conf").exists()
    assert (e.bin / "tst552-proxy").exists()


@pytest.mark.skipif(os.geteuid() == 0, reason="root は書けない親を作れない")
def test_受け入れ13_sudoが失敗し親も書けなければ警告して0(tmp_path: Path) -> None:
    e = Env(tmp_path, sudo="exit 1")
    e.bin.chmod(0o555)
    try:
        r = e.run(good_value())
    finally:
        e.bin.chmod(0o755)
    assert "rc=0" in r.stdout
    assert "を置けません" in r.stderr


def test_install_file_書けない親で1を返す(tmp_path: Path) -> None:
    e = Env(tmp_path, sudo="exit 1")
    src = tmp_path / "src"
    src.write_text("x")
    e.bin.chmod(0o555)
    try:
        r = e.run(None, call=f"devbase_ssh_install_file {src} {e.bin}/f 755")
        assert "rc=0" not in r.stdout or os.geteuid() == 0
        r2 = e.run(None, call=f"devbase_ssh_install_file {src} {e.conf}/f 644")
        assert "rc=0" in r2.stdout and (e.conf / "f").read_text() == "x"
    finally:
        e.bin.chmod(0o755)


def test_install_file_偽のsudoで置く(env: Env) -> None:
    src = env.root / "src"
    src.write_text("x")
    r = env.run(None, call=f"devbase_ssh_install_file {src} {env.bin}/f 755")
    assert "rc=0" in r.stdout
    assert (env.bin / "f").read_text() == "x"
