"""現状固定テスト: recipient の指定の解釈 (#577)

NOTE: 現状固定。期待値は仕様からではなく、#577 のリファクタリングの前のコードの出力から取った。
      _resolve_recipient の分岐 (空・@PATH・age1・ssh-ed25519/ssh-rsa・その他の ssh-・不明) を
      encrypt の入口から通し、受け付ける形と誤りの文を固定する。
"""

from __future__ import annotations

import pyrage
import pytest

from devbase.env import cipher

# テストのためだけに作った公開鍵 (秘密鍵は捨てた)
SSH_ED25519 = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAINXedBBhyuYqn7PMRExH5gdrhBsEdf6xzBM92eyezBj/"


def _error(spec: str) -> str:
    with pytest.raises(cipher.CipherError) as e:
        cipher.encrypt(b"x", recipients=[spec])
    return str(e.value)


@pytest.mark.parametrize("spec", ["", "   ", "\n"])
def test_blank_recipient(spec):
    assert _error(spec) == "recipient が空です"


def test_missing_file_reference(tmp_path):
    path = tmp_path / "nope.pub"
    assert _error(f"@{path}") == f"recipient ファイルが見つかりません: {path}"


def test_invalid_age_key():
    assert _error("age1notakey").startswith("age 公開鍵の解釈に失敗しました: ")


def test_invalid_openssh_key():
    assert _error("ssh-ed25519 AAAAnotbase64!").startswith("OpenSSH 公開鍵の解釈に失敗しました: ")


def test_ssh_rsa_prefix_is_read_as_openssh():
    assert _error("ssh-rsa AAAA").startswith("OpenSSH 公開鍵の解釈に失敗しました: ")


def test_unknown_ssh_type_names_the_type():
    assert _error("ssh-dss AAAA x") == (
        "age は ssh-ed25519 / ssh-rsa のみ対応です (入力: ssh-dss)。"
        "ssh-ecdsa / ssh-dss などは `age-keygen` で age 専用鍵を生成してください"
    )


def test_unknown_format_shows_the_first_32_characters():
    spec = "x" * 40
    assert _error(spec) == (
        f"recipient の形式を判別できません: {'x' * 32!r}... "
        "(対応形式: age1... / ssh-ed25519 ... / ssh-rsa ... / @PATH)"
    )


def test_ssh_ed25519_key_is_accepted(tmp_path):
    blob = cipher.encrypt(b"data", recipients=[SSH_ED25519])
    assert blob.startswith(b"age-encryption.org/v1\n-> ssh-ed25519 ")


def test_ssh_ed25519_key_in_file_reference_with_surrounding_space(tmp_path):
    pub = tmp_path / "id.pub"
    pub.write_text(f"# comment\n\n  {SSH_ED25519}  \n")
    blob = cipher.encrypt(b"data", recipients=[f"  @{pub}  "])
    assert blob.startswith(b"age-encryption.org/v1\n-> ssh-ed25519 ")


def test_age_key_with_surrounding_space_is_accepted(tmp_path):
    identity = pyrage.x25519.Identity.generate()
    key = tmp_path / "age.key"
    key.write_text(str(identity))
    blob = cipher.encrypt(b"data", recipients=[f"  {identity.to_public()}\n"])
    assert cipher.decrypt(blob, identities=[str(key)]) == b"data"
