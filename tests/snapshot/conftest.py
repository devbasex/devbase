"""スナップショットのテストで共有する fixture"""

from __future__ import annotations

import pytest


@pytest.fixture
def no_running_containers(monkeypatch):
    """復元先を使う稼働中のコンテナは無いものとし、実の ``docker ps`` を呼ばない (#587)。

    ``_run_docker_tar`` だけを差し替えて復元を呼ぶテストが使う。検査そのものは
    ``test_restore_running_containers.py`` が確かめる。
    """
    monkeypatch.setattr("devbase.snapshot.manager.running_container_problems",
                        lambda volumes: [])
