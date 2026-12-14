"""base イメージの gitleaks の導入

Docker を起動せず、Dockerfile の文言で次の点を固定する。実際のビルドは手で確かめる。

- 版と CPU ごとの sha256 を RUN の中に固定し、ビルドの引数で変えられない
- amd64 / arm64 のそれぞれで、配布物の名前と sha256 の組を選ぶ
- sha256 が一致してから、本体だけを展開する
"""

from __future__ import annotations

import re
from pathlib import Path

from .dockerfile_parse import parse

DOCKERFILE = Path(__file__).resolve().parents[2] / "containers" / "base" / "Dockerfile"
INSTRUCTIONS = parse(DOCKERFILE.read_text())


def _gitleaks_run() -> str:
    runs = [i.args for i in INSTRUCTIONS if i.keyword == "RUN" and "GITLEAKS_VERSION=" in i.args]
    assert len(runs) == 1, "gitleaks を入れる RUN が 1 つでない"
    return runs[0]


def test_version_and_checksums_are_fixed_inside_the_run():
    run = _gitleaks_run()
    assert len(re.findall(r"GITLEAKS_VERSION=\d+\.\d+\.\d+;", run)) == 1
    assert len(re.findall(r"GITLEAKS_SHA256_(?:AMD64|ARM64)=[0-9a-f]{64};", run)) == 2
    assert not [i for i in INSTRUCTIONS if i.keyword == "ARG" and "GITLEAKS" in i.args.upper()]


def test_each_architecture_selects_its_own_tarball_and_checksum():
    run = _gitleaks_run()
    # 配布物の名前は amd64 だけ x64 で、dpkg の名前と違う
    assert 'amd64) gitleaks_arch="x64"; gitleaks_sha="${GITLEAKS_SHA256_AMD64}" ;;' in run
    assert 'arm64) gitleaks_arch="arm64"; gitleaks_sha="${GITLEAKS_SHA256_ARM64}" ;;' in run
    assert "gitleaks_${GITLEAKS_VERSION}_linux_${gitleaks_arch}.tar.gz" in run


def test_only_the_verified_binary_is_installed():
    run = _gitleaks_run()
    assert run.startswith("set -eux;")
    verify = run.index('echo "${gitleaks_sha}  ${gitleaks_tar}" | sha256sum -c -')
    extract = run.index('tar -xzf "${gitleaks_tar}" --no-same-owner -C /usr/local/bin gitleaks;')
    assert verify < extract < run.index("gitleaks version")
