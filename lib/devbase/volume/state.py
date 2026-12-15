"""インスタンスごとの状態のボリュームを開発ユーザーが書ける形にする (#574)

dev のインスタンスには ``devbase_state_<プロジェクト名>_<i>`` が ``/persistent/state`` に付く。空のボリュームは
root の所有で付くため、そのままでは NDF (開発ユーザー) が ``$NDF_STATE_HOME`` を作れない。

entrypoint の変更は base と派生イメージを建て直すまで効かないため、起動の後の処理で
``docker exec -u 0`` を 1 回打ち、``/persistent/state`` の所有者をホームの所有者へ揃える
(VS Code Server の ``bin`` と同じ形。:mod:`devbase.editor.vscode_server`)。揃っていれば
何もしない。``chown`` は ``/persistent/state`` 1 つにだけ打ち、再帰しない。
"""

from __future__ import annotations

import shlex
import subprocess
from typing import Callable, Optional

from devbase.log import get_logger
from devbase.volume.manager import CONTAINER_HOME, STATE_TARGET

logger = get_logger(__name__)

# docker exec の待ち時間上限 (秒)。ローカルの docker への 1 コマンドなので即答する。
_EXEC_TIMEOUT = 10


def state_fix_script(home: str = CONTAINER_HOME, state_dir: str = STATE_TARGET) -> str:
    """``state_dir`` の所有者を ``home`` の所有者へ揃えるシェルの手順。

    ``state_dir`` が無ければ何もしない。所有者は GNU の ``stat -c`` で読み、使えなければ
    BSD の ``stat -f`` で読む。引数はテストが手元のディレクトリで試すためだけに渡す。
    """
    home_q = shlex.quote(home)
    state_q = shlex.quote(state_dir)
    return (
        "owner_of() { stat -c %u:%g \"$1\" 2>/dev/null || stat -f %u:%g \"$1\"; }; "
        f"[ -d {state_q} ] || exit 0; "
        f"o=$(owner_of {home_q}) || exit 1; "
        f"s=$(owner_of {state_q}) || exit 1; "
        f"[ \"$s\" = \"$o\" ] || chown \"$o\" {state_q}"
    )


def prepare_state_dir(container_name: str,
                      runner: Optional[Callable] = None) -> bool:
    """コンテナの ``/persistent/state`` を開発ユーザーが書ける形にする。

    直せた・直す必要が無かったら True。docker の失敗・タイムアウトは False を
    返し、例外を出さない (起動の後の処理を止めない)。
    """
    run = runner or subprocess.run
    try:
        result = run(
            ["docker", "exec", "-u", "0", container_name,
             "sh", "-c", state_fix_script()],
            capture_output=True, text=True, timeout=_EXEC_TIMEOUT, check=False,
        )
    except Exception as e:  # noqa: BLE001 - docker 不在/タイムアウト等で起動を倒さない
        logger.warning("状態の置き場 %s の所有者を直せませんでした (%s): %s",
                       STATE_TARGET, container_name, e)
        return False
    if result.returncode != 0:
        logger.warning("状態の置き場 %s の所有者を直せませんでした (%s): %s",
                       STATE_TARGET, container_name, (result.stderr or "").strip())
        return False
    return True
