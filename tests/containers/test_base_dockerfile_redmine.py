"""base イメージの Redmine の CLI (`redmine`) の導入 (#566)

Docker を起動せず、Dockerfile の文言で次の点を固定する。実際のビルドは手で確かめる。

- 版と CPU ごとの SHA-256 は RUN の中の変数で持つ。``ARG`` にするとビルドの引数で
  検証の基準値ごと変えられるため、``bao`` と違って ``ARG`` にしない
- 同じリリースの checksums と、固定した SHA-256 の両方で確かめてから展開する
- 資格情報と設定ファイルをイメージに入れず、新しい版を知らせる表示を止める
"""

from __future__ import annotations

import re
from pathlib import Path

from .dockerfile_parse import parse

DOCKERFILE = Path(__file__).resolve().parents[2] / "containers" / "base" / "Dockerfile"

VERSION = "2.20.3"
SHA256 = {
    "amd64": "fff2e601ab37953ce0a3e195b188c157bd83b39e28d80fbd79dd8df6d9ed5c22",
    "arm64": "e026194ca43c506304d8731085461278897460e74c0ae9a0dfcac02ab155d31c",
}
RELEASE_CHECK = 'echo "${redmine_sum}" | sha256sum -c -'
PINNED_CHECK = 'echo "${redmine_sha}  ${redmine_tar}" | sha256sum -c -'


def _instructions():
    return parse(DOCKERFILE.read_text())


def _body() -> str:
    """コメント行を除いた Dockerfile の本文"""
    return "\n".join(f"{i.keyword} {i.args}" for i in _instructions())


def _redmine_index() -> int:
    found = [n for n, i in enumerate(_instructions())
             if i.keyword == "RUN" and "REDMINE_CLI_VERSION=" in i.args]
    assert len(found) == 1, "redmine を入れる RUN が 1 つに決まらない"
    return found[0]


def _redmine_run() -> str:
    return _instructions()[_redmine_index()].args


def _commands() -> list[str]:
    """RUN を ``;`` で命令に分ける"""
    return [c.strip() for c in _redmine_run().split(";") if c.strip()]


def test_version_is_written_once_and_is_not_a_build_arg():
    body = _body()
    assert f"REDMINE_CLI_VERSION={VERSION}" in _commands()
    assert body.count(VERSION) == 1
    assert not re.search(r"^ARG REDMINE_CLI_", body, flags=re.MULTILINE)


def test_release_url_and_checksums_name_refer_to_the_version():
    run = _redmine_run()
    assert ("https://github.com/aarondpn/redmine-cli/releases/download/"
            "v${REDMINE_CLI_VERSION}") in run
    assert "/redmine-cli_${REDMINE_CLI_VERSION}_checksums.txt" in run
    assert 'redmine_tar="redmine-cli-linux-${redmine_arch}.tar.gz"' in _commands()


def test_each_architecture_selects_its_tarball_and_pinned_sha256():
    body, run = _body(), _redmine_run()
    assert 'case "$(dpkg --print-architecture)" in' in run
    for arch, sha in SHA256.items():
        name = f"REDMINE_CLI_SHA256_{arch.upper()}"
        assert f"{name}={sha}" in _commands()
        assert body.count(sha) == 1
        assert re.search(
            rf'{arch}\) redmine_arch="{arch}"; redmine_sha="\$\{{{name}\}}" ;;', run)


def test_unsupported_architecture_stops_the_build():
    assert re.search(
        r'\*\) echo "Unsupported architecture for redmine-cli: [^"]+"( >&2)?; exit 1 ;;',
        _redmine_run())


def test_checksum_line_is_taken_by_its_own_command():
    commands = _commands()
    assert commands[0] == "set -eux"
    # 行末で合わせる (同じ名前で始まる .sbom.json の行を拾わない)。パイプの先頭に置くと
    # grep の終了コードが捨てられるため、独立した命令にして 0 件のときに set -e で止める
    assert 'redmine_sum="$(grep " ${redmine_tar}\\$" redmine-checksums.txt)"' in commands
    assert not re.search(r"grep [^;]*\| *sha256sum", _redmine_run())


def test_both_checks_come_before_extraction():
    commands = _commands()
    take = next(n for n, c in enumerate(commands) if c.startswith("redmine_sum="))
    extract = [n for n, c in enumerate(commands) if c.startswith("tar ")]
    assert len(extract) == 1
    assert take < commands.index(RELEASE_CHECK) < commands.index(PINNED_CHECK) < extract[0]


def test_only_the_binary_is_left_in_the_image():
    commands = _commands()
    extract = 'tar -xzf "${redmine_tar}" --no-same-owner -C /usr/local/bin redmine'
    remove = 'rm -f "${redmine_tar}" redmine-checksums.txt'
    assert commands.index(extract) < commands.index(remove)
    assert commands[-1] == "redmine --version"


def test_no_credentials_are_baked_in():
    body = _body()
    for word in (".redmine-cli.yaml", "REDMINE_API_KEY", "REDMINE_SERVER", "redmine auth"):
        assert word not in body


def test_update_notice_is_disabled_before_the_cli_is_installed():
    instructions = _instructions()
    envs = [n for n, i in enumerate(instructions)
            if i.keyword == "ENV" and "REDMINE_NO_UPDATE_CHECK" in i.args]
    assert [instructions[n].args for n in envs] == ["REDMINE_NO_UPDATE_CHECK=1"]
    assert envs[0] < _redmine_index()
