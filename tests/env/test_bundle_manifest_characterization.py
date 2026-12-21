"""現状固定テスト: バンドルの manifest の検証 (#577)

NOTE: 現状固定。期待値は仕様からではなく、#577 のリファクタリングの前のコードの出力から取った。
      _validate_manifest の分岐のうち、既存のテスト (test_bundle.py) が通していない所と、
      検査の順 (先に当たった誤りの文が出る) を unpack の入口から固定する。
"""

from __future__ import annotations

import io
import tarfile

import pytest
import yaml

from devbase.env import bundle

DATA = b"FOO=bar\n"
SHA = bundle._sha256(DATA)


def _blob(manifest, members=None) -> bytes:
    """manifest と中身から tar.gz を組む"""
    members = {"env/global.env": DATA} if members is None else members
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as tar:
        for name, data in [(bundle.MANIFEST_NAME, yaml.safe_dump(manifest).encode())] + list(
                members.items()):
            info = tarfile.TarInfo(name=name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return out.getvalue()


def _error(manifest, members=None) -> str:
    with pytest.raises(bundle.BundleError) as e:
        bundle.unpack(_blob(manifest, members))
    return str(e.value)


V = bundle.SUPPORTED_MANIFEST_VERSION


@pytest.mark.parametrize("version", [None, "1", 1.0])
def test_version_must_be_int(version):
    manifest = {"files": [{"path": "env/global.env", "sha256": SHA}]}
    if version is not None:
        manifest["version"] = version
    assert _error(manifest) == "manifest.version が不正です"


def test_newer_version_message():
    assert _error({"version": V + 1, "files": []}) == (
        f"manifest.version={V + 1} はこの devbase ではサポートされていません "
        f"(対応最大={V})。devbase 本体を更新してください"
    )


def test_listed_file_missing_from_tar():
    manifest = {"version": V, "files": [{"path": "env/other.env", "sha256": SHA}]}
    assert _error(manifest, {}) == "manifest に記載されたファイルが見つかりません: env/other.env"


def test_sha256_mismatch_message_shows_12_characters():
    other = "0" * 64
    manifest = {"version": V, "files": [{"path": "env/global.env", "sha256": other}]}
    assert _error(manifest) == (
        f"sha256 が一致しません (path=env/global.env, expected={other[:12]}..., "
        f"actual={SHA[:12]}...)"
    )


def test_uppercase_sha256_is_accepted():
    manifest = {"version": V, "files": [{"path": "env/global.env", "sha256": SHA.upper()}]}
    got, members = bundle.unpack(_blob(manifest))
    assert got == manifest
    assert members == {"env/global.env": DATA}


@pytest.mark.parametrize("files", [None, []])
def test_empty_files_with_no_members_is_accepted(files):
    manifest = {"version": V, "files": files}
    got, members = bundle.unpack(_blob(manifest, {}))
    assert got == manifest
    assert members == {}


def test_empty_files_with_members_rejects_unknown():
    assert _error({"version": V, "files": []}) == (
        "manifest に記載のないファイルがバンドルに含まれています: env/global.env"
    )


def test_unknown_members_are_listed_sorted():
    members = {"env/global.env": DATA, "z.env": b"", "a.env": b""}
    manifest = {"version": V, "files": [{"path": "env/global.env", "sha256": SHA}]}
    assert _error(manifest, members) == (
        "manifest に記載のないファイルがバンドルに含まれています: a.env, z.env"
    )


def test_empty_path_is_rejected():
    manifest = {"version": V, "files": [{"path": "", "sha256": SHA}]}
    assert _error(manifest) == "manifest.files の path が不正です: ''"


def test_entry_type_name_in_message():
    assert _error({"version": V, "files": [3]}) == "manifest.files の要素が dict ではありません: int"


def test_path_is_checked_before_sha256():
    manifest = {"version": V, "files": [{"path": None, "sha256": "bad"}]}
    assert _error(manifest) == "manifest.files の path が不正です: None"


def test_sha256_format_is_checked_before_presence():
    manifest = {"version": V, "files": [{"path": "env/other.env", "sha256": "bad"}]}
    assert _error(manifest, {}) == (
        "manifest.files の sha256 が不正です (path=env/other.env): 64文字の16進文字列が必要です"
    )


def test_duplicate_path_is_checked_before_sha256():
    manifest = {"version": V, "files": [
        {"path": "env/global.env", "sha256": SHA},
        {"path": "env/global.env", "sha256": "bad"},
    ]}
    assert _error(manifest) == "manifest.files に同じ path が重複しています: env/global.env"


def test_version_is_checked_before_files():
    assert _error({"version": "x", "files": "not-a-list"}) == "manifest.version が不正です"
