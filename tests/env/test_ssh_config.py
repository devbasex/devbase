"""ssh の設定の値の組み立て (#552, 受け入れ条件 7・8・9・12)"""

from __future__ import annotations

import base64
import gzip
import io
import tarfile

import pytest

from devbase.env import ssh_config as sc

CONFIG = """# 先頭のコメント
Host *
  ServerAliveInterval 30

Host agent-server-a agent-server-b
  HostName i-0123
  ProxyCommand agent-server-proxy %h %p
  # 区画内のコメント

Match host foo
  User x

Host plain
  HostName example.com
"""

AWS = {"AWS_PROFILE": "p1", "AWS_REGION": "ap-northeast-1", "AWS_DEFAULT_REGION": "ap-northeast-1"}


def _tar(members):
    """members: (名前, 種類, 中身かリンク先) の列から base64 の値を作る"""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name, kind, payload in members:
            info = tarfile.TarInfo(name)
            if kind == "file":
                data = payload if isinstance(payload, bytes) else payload.encode()
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
            else:
                info.type = tarfile.SYMTYPE if kind == "symlink" else tarfile.LNKTYPE
                info.linkname = payload
                tar.addfile(info)
    return base64.b64encode(buf.getvalue()).decode()


class TestListHostLines:
    def test_複数のHostの行を返す(self):
        assert sc.list_host_lines(CONFIG) == ["Host agent-server-a agent-server-b", "Host plain"]

    def test_Host_星は除く(self):
        assert sc.list_host_lines("Host *\n  User a\n") == []

    def test_Hostの行が無い(self):
        assert sc.list_host_lines("User a\n") == []


class TestExtractBlocks:
    def test_選んだ区画だけを原文のまま返す(self):
        text, missing = sc.extract_blocks(CONFIG, ["Host plain"])
        assert text == "Host plain\n  HostName example.com\n"
        assert missing == []

    def test_先頭の区画は後ろのコメントを含みMatchの手前で止まる(self):
        text, _ = sc.extract_blocks(CONFIG, ["Host agent-server-a agent-server-b"])
        assert text.startswith("Host agent-server-a")
        assert "# 区画内のコメント" in text
        assert "Match" not in text and "User x" not in text

    def test_手元に無い行を返す(self):
        text, missing = sc.extract_blocks(CONFIG, ["Host gone"])
        assert text == ""
        assert missing == ["Host gone"]


class TestPinAwsEnv:
    def test_3つの値を足す(self):
        out, unpinned = sc.pin_aws_env("Host a\n  ProxyCommand foo %h\n", AWS)
        assert out == ("Host a\n  ProxyCommand env AWS_PROFILE=p1 AWS_REGION=ap-northeast-1 "
                       "AWS_DEFAULT_REGION=ap-northeast-1 foo %h\n")
        assert unpinned == []

    def test_すでにenvの行は書かれていない鍵だけ足す(self):
        out, _ = sc.pin_aws_env("Host a\n  ProxyCommand env AWS_REGION=us-east-1 foo\n", AWS)
        assert out == ("Host a\n  ProxyCommand env AWS_PROFILE=p1 AWS_DEFAULT_REGION=ap-northeast-1 "
                       "AWS_REGION=us-east-1 foo\n")

    @pytest.mark.parametrize("bad", ["a b", "a;b", "", "a$(x)"])
    def test_不正な値はValueError(self, bad):
        with pytest.raises(ValueError):
            sc.pin_aws_env("Host a\n", {"AWS_REGION": bad})

    def test_不正な鍵はValueError(self):
        with pytest.raises(ValueError):
            sc.pin_aws_env("Host a\n", {"PATH": "x"})

    def test_固定が無い区画のHostの行を返す(self):
        cfg = "Host a\n  ProxyCommand foo\nHost b\n  HostName x\n"
        out, unpinned = sc.pin_aws_env(cfg, {})
        assert out == cfg
        assert unpinned == ["Host a"]

    def test_envの行でもAWS以外の指定だけなら固定が無い区画として返す(self):
        cfg = "Host a\n  ProxyCommand env FOO=1 bar\nHost b\n  ProxyCommand env AWS_REGION=us-east-1 bar\n"
        _, unpinned = sc.pin_aws_env(cfg, {})
        assert unpinned == ["Host a"]

    def test_ProxyCommandの無い区画は返さない(self):
        _, unpinned = sc.pin_aws_env("Host b\n  HostName x\n", {})
        assert unpinned == []


class TestIsPrivateKey:
    def test_通常のスクリプトは偽(self):
        assert not sc.is_private_key("agent-server-proxy", b"#!/bin/sh\naws ec2 describe-instances\n")

    def test_公開鍵でも名前がid_なら真(self):
        assert sc.is_private_key("id_ed25519.pub", b"ssh-ed25519 AAAA")

    def test_本文に秘密鍵の行があれば真(self):
        assert sc.is_private_key("x", b"-----BEGIN OPENSSH PRIVATE KEY-----\nabc\n")


class TestPackValue:
    def test_往復で同じ中身(self):
        value = sc.pack_value("Host a\n", {"s.sh": b"#!/bin/sh\n"})
        assert sc.unpack_check(value) == {"config": b"Host a\n", "bin/s.sh": b"#!/bin/sh\n"}

    def test_上限ちょうどは通り1文字超過はValueError(self, monkeypatch):
        value = sc.pack_value("Host a\n", {"s": b"x"})
        monkeypatch.setattr(sc, "MAX_VALUE_CHARS", len(value))
        assert sc.pack_value("Host a\n", {"s": b"x"}) == value
        monkeypatch.setattr(sc, "MAX_VALUE_CHARS", len(value) - 1)
        with pytest.raises(ValueError, match="大きすぎ"):
            sc.pack_value("Host a\n", {"s": b"x"})

    def test_秘密鍵はValueError(self):
        with pytest.raises(ValueError, match="秘密鍵は配りません: k"):
            sc.pack_value("", {"k": b"-----BEGIN RSA PRIVATE KEY-----\n"})
        with pytest.raises(ValueError, match="秘密鍵は配りません: id_rsa"):
            sc.pack_value("", {"id_rsa": b"x"})

    @pytest.mark.parametrize("name", ["../x", "a/b", ".hidden", "a b", ""])
    def test_不正な名前はValueError(self, name):
        with pytest.raises(ValueError):
            sc.pack_value("", {name: b"x"})


class TestPackValueLimits:
    def test_members_boundary(self):
        ok = {f"f{i}": b"x" for i in range(sc.MAX_MEMBERS - 1)}
        sc.unpack_check(sc.pack_value("", ok))
        ok["extra"] = b"x"
        with pytest.raises(ValueError):
            sc.pack_value("", ok)

    def test_expanded_boundary(self):
        sc.unpack_check(sc.pack_value("", {"a": b"0" * sc.MAX_EXPANDED_BYTES}))
        with pytest.raises(ValueError):
            sc.pack_value("", {"a": b"0" * (sc.MAX_EXPANDED_BYTES + 1)})


class TestUnpackCheck:
    def test_メンバー数0(self):
        assert sc.unpack_check(_tar([])) == {}

    def test_通常のファイル以外は捨てる(self):
        value = _tar([
            ("config", "symlink", "/etc/shadow"),
            ("bin/x", "hardlink", "config"),
            ("bin/ok", "file", "echo\n"),
        ])
        assert sc.unpack_check(value) == {"bin/ok": b"echo\n"}

    def test_絶対パスと親への参照は捨てる(self):
        value = _tar([("/etc/passwd", "file", "x"), ("../x", "file", "x"), ("bin/../y", "file", "x"),
                      ("other", "file", "x")])
        assert sc.unpack_check(value) == {}

    def test_秘密鍵のメンバーは捨てる(self):
        value = _tar([("bin/id_rsa", "file", "x"), ("bin/k", "file", "-----BEGIN PRIVATE KEY-----\n"),
                      ("config", "file", "Host a\n")])
        assert sc.unpack_check(value) == {"config": b"Host a\n"}

    def test_壊れた値はValueError(self):
        with pytest.raises(ValueError):
            sc.unpack_check("!!!not base64!!!")
        with pytest.raises(ValueError):
            sc.unpack_check(base64.b64encode(b"not a tar").decode())
        with pytest.raises(ValueError):
            sc.unpack_check(base64.b64encode(gzip.compress(b"not a tar")).decode())

    def test_メンバーが多すぎるとValueError(self):
        value = _tar([(f"bin/f{i}", "file", "x") for i in range(sc.MAX_MEMBERS + 1)])
        with pytest.raises(ValueError, match="メンバー"):
            sc.unpack_check(value)

    def test_展開後が大きすぎるとValueError(self):
        value = _tar([("bin/a", "file", b"0" * (sc.MAX_EXPANDED_BYTES + 1))])
        with pytest.raises(ValueError, match="展開後"):
            sc.unpack_check(value)

    def test_文字数の上限超過はValueError(self):
        with pytest.raises(ValueError, match="大きすぎ"):
            sc.unpack_check("A" * (sc.MAX_VALUE_CHARS + 1))
