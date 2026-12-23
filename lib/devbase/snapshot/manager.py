"""スナップショット管理のコアロジック"""

import os
import re
import shlex
import shutil
import subprocess
from datetime import date, datetime, timezone
from functools import cached_property
from pathlib import Path
from typing import NamedTuple, Optional

import yaml

from devbase.errors import DevbaseError, DockerError, SnapshotCommandError, SnapshotError
from devbase.log import get_logger
from devbase.snapshot.exclude import canonical, resolve_excludes, tar_exclude_args
from devbase.utils.names import is_single_segment_name
from devbase.volume.manager import (
    HOME_UBUNTU_VOLUME,
    LEGACY_GROUP_VOLUME,
    SHARED_VOLUME_PREFIX,
    get_group_volume,
    running_container_problems,
)

logger = get_logger(__name__)

# 後方互換のために残す旧定数 (共通ボリューム 1 本だった頃の対象)
VOLUME_NAME = HOME_UBUNTU_VOLUME
# 対象ボリュームのマウント先サブディレクトリ (PLAN39)。
# 共通ボリュームとアカウントグループのボリュームを 1 つのアーカイブへまとめるため、
# コンテナ内では /source/<sub> に並べて置く。
SHARED_MOUNT = 'ai'
GROUP_MOUNT = 'group'
# メタデータから受け入れるマウント名。空文字は旧レイアウト (共通ボリューム 1 本を
# ルートへ直接マウント) を表す。
_ALLOWED_MOUNTS = frozenset({'', SHARED_MOUNT, GROUP_MOUNT})
SNAPSHOT_IMAGE = 'devbase-snapshot:latest'
DEFAULT_MAX_GENERATIONS = 3
DEFAULT_MAX_INCREMENTALS = 10
METADATA_FILE = 'snapshot.yml'

# 世代ディレクトリ内のファイル名。アーカイブ実体は full 1 本と incr-NNN の列で、
# snapshot.snar は GNU tar の listed-incremental 状態ファイル。作成・復元・
# 直近日時の判定はすべてここを参照し、名前の組み立てを 1 か所に留める。
FULL_ARCHIVE = 'full.tar.zst'
SNAR_FILE = 'snapshot.snar'
INCR_ARCHIVE_GLOB = 'incr-*.tar.zst'
_INCR_ARCHIVE_RE = re.compile(r'^incr-(\d+)\.tar\.zst$')

# 世代の作り直し (既にある世代へ full を作る) で使う仮の名前 (#458)。新しい控えをここへ
# 書いてから改名で入れ替え、控えが失敗しても前のファイルに触らない。``is_archive_file`` と
# ``INCR_ARCHIVE_GLOB`` に当たらない名前にする。
FULL_ARCHIVE_TMP = f'{FULL_ARCHIVE}.new'
SNAR_FILE_TMP = f'{SNAR_FILE}.new'
SNAP_META_FILE = 'meta.yml'
META_FILE_TMP = f'{SNAP_META_FILE}.new'
# 作り直しの途中で full と meta.yml の組が合わない間だけ meta.yml に立てる印。
# 印のある世代は復元しない。
REBUILDING_KEY = 'rebuilding'
# 既存の世代へ差分を積むときの差分の仮の名前 (#466)。状態ファイルは作り直しと同じ
# ``SNAR_FILE_TMP`` へ写して控え、成功してから差分 → 状態ファイルの順に改名で置く。
# 番号を含めず、``is_archive_file`` と ``INCR_ARCHIVE_GLOB`` に当たらない名前にする。
INCR_ARCHIVE_TMP = 'incr.tar.zst.new'
# 差分を置く間、その差分と組の状態ファイルを持つ名前 (``snapshot.snar.pending-NNN``)。
# 番号は組の差分の番号。差分 ``incr-NNN.tar.zst`` が置かれて状態ファイルが置かれる前に
# 止まっても、次の差分の作成がこの組から状態ファイルを進めてから控える。
SNAR_PENDING_GLOB = f'{SNAR_FILE}.pending-*'
_SNAR_PENDING_RE = re.compile(r'^snapshot\.snar\.pending-(\d+)$')


def snar_pending_name(num: int) -> str:
    """``num`` 本目の差分と組の、置く途中の状態ファイルの名前を返す。"""
    return f'{SNAR_FILE}.pending-{num:03d}'

# コンテナ内のマウント先。作成時は対象ボリュームを /source の下へ読み取り専用で、
# 復元時は /target の下へ書き込み可で並べる。世代ディレクトリは /backup。
BACKUP_ROOT = '/source'
RESTORE_ROOT = '/target'
ARCHIVE_MOUNT = '/backup'

# meta.yml の ``archive_root``。この値を持つ世代は、各ボリュームのマウント先 (``ai`` /
# ``group``) を起点に控えている。持たない世代は ``/source`` を起点に控えており、その snar へ
# 差分を積むとボリューム全体が入るため、新しい世代へ倒す。
ARCHIVE_ROOT_MEMBERS = 'members'

# 世代へ差分を積めない理由 (``SnapshotManager._incremental_block_reason``)。
# 自動の積み先の選択は新しい世代へ倒し、名前を指定した作成は止める。
_BLOCK_VOLUMES = 'volumes'
_BLOCK_ARCHIVE_ROOT = 'archive_root'
_BLOCK_EXCLUDES = 'excludes'


def incr_archive_name(num: int) -> str:
    """``num`` 本目の差分アーカイブ名 (``incr-001.tar.zst`` の形) を返す。"""
    return f'incr-{num:03d}.tar.zst'


def incr_archive_number(name: str) -> Optional[int]:
    """差分アーカイブ名から番号を取り出す。差分の形でなければ None。"""
    m = _INCR_ARCHIVE_RE.match(name)
    return int(m.group(1)) if m else None


def is_archive_file(name: str) -> bool:
    """アーカイブ実体 (full / incr-NNN) の名前か。meta.yml・snar・.bak は含めない。"""
    return name == FULL_ARCHIVE or incr_archive_number(name) is not None


def _dump_yaml(path: Path, data: dict) -> None:
    """``data`` を YAML で ``path`` へ書く (メタデータ・``meta.yml`` の共通の書式)。"""
    with open(path, 'w') as f:
        yaml.dump(data, f, default_flow_style=False, allow_unicode=True)


# GNU tar の incremental はディレクトリを (dev, ino) で追跡して rename を検出する。
# ディレクトリが削除され作り直されると **inode 番号が再利用される**ため、tar は無関係な
# ディレクトリを rename されたものと誤判定し、dumpdir に偽の R/T レコードを書く。
# 復元側はそれを rename() として実行して失敗するが、**展開自体は完遂している**ので、
# この失敗だけは警告にして復元を続ける (PLAN40)。
_RENAME_ERROR_RE = re.compile(r"^tar: Cannot rename '(?P<src>.*)' to '(?P<dst>.*)': .+$")
_TAR_EXIT_LINE = 'tar: Exiting with failure status due to previous errors'


def rename_only_failure(stderr: str) -> Optional[list]:
    """tar の失敗が rename エラーだけなら、その行の一覧を返す。

    1 行でも別のエラーが混ざっていれば ``None`` を返す。stderr が空の場合も、
    失敗の理由が分からない以上見逃してはならないので ``None`` を返す。
    """
    renames = []
    for line in stderr.splitlines():
        line = line.strip()
        if not line or line == _TAR_EXIT_LINE:
            continue
        if _RENAME_ERROR_RE.match(line):
            renames.append(line)
            continue
        return None
    return renames or None


# 検証コマンド 1 回あたりの引数の上限。``docker run`` の引数は最終的に execve の
# ARG_MAX (多くの環境で 128KB) に収まる必要がある。巨大なツリーを入れ替えると
# 失敗した rename が大量に出うるので、余裕をもって分割する。
_CHECK_COMMAND_BUDGET = 60_000

# ローテーションで世代を消す理由。系列ごとの保持数を超えた分か、全体の上限を超えた分か。
_REASON_PER_SERIES = 'series'
_REASON_TOTAL = 'total'


class RotateResult(NamedTuple):
    """:meth:`SnapshotManager.rotate` の結果 (#333)。

    ``deleted`` は検証を通って消した世代の数 (ディレクトリが既に無かったものを含む)。
    ``removed`` は場所が不正なため、ディレクトリを消さずに一覧からだけ外したエントリの数。
    """

    deleted: int = 0
    removed: int = 0


def chunk_paths(paths: list, budget: int = _CHECK_COMMAND_BUDGET) -> list:
    """引用済みのパスを、1 コマンドの長さが budget を超えないように分ける。

    1 件で budget を超える異常に長いパスも、単独のチャンクとして必ず返す
    (捨てると検証から漏れるため)。
    """
    chunks: list = []
    current: list = []
    length = 0
    for path in paths:
        # +1 は区切りの空白
        if current and length + len(path) + 1 > budget:
            chunks.append(current)
            current, length = [], 0
        current.append(path)
        length += len(path) + 1
    if current:
        chunks.append(current)
    return chunks


def rename_targets(lines: list) -> list:
    """rename エラーの行から**宛先**のパスだけを取り出す。

    展開後にその宛先が空のままなら、偽 rename ではなく**正当な rename を
    取りこぼした**可能性がある。正当な rename の差分にはディレクトリの
    エントリしか入らず、中身は rename でしか移動しないためである。
    """
    targets = []
    for line in lines:
        match = _RENAME_ERROR_RE.match(line.strip())
        if match:
            targets.append(match.group('dst'))
    return targets


def ensure_snapshot_image(devbase_root: Path) -> str:
    """スナップショット専用イメージを確保する（なければ自動ビルド）。

    ボリュームの移行 (``devbase.volume.migrate``) もヘルパーのコンテナに同じイメージを使う (#315)。
    """
    try:
        subprocess.run(
            ['docker', 'image', 'inspect', SNAPSHOT_IMAGE],
            capture_output=True, check=True
        )
        return SNAPSHOT_IMAGE
    except subprocess.CalledProcessError:
        dockerfile_dir = devbase_root / 'containers' / 'snapshot'
        if not dockerfile_dir.exists():
            raise SnapshotError(
                f"スナップショット用Dockerfileが見つかりません: {dockerfile_dir}"
            )
        logger.info("devbase-snapshotイメージをビルド中...")
        build_cmds = [
            ['docker', 'buildx', 'build', '--load',
             '-t', SNAPSHOT_IMAGE, str(dockerfile_dir)],
            ['docker', 'build',
             '-t', SNAPSHOT_IMAGE, str(dockerfile_dir)],
        ]
        last_err = None
        for cmd in build_cmds:
            try:
                subprocess.run(
                    cmd, check=True, capture_output=True, text=True
                )
                last_err = None
                break
            except (subprocess.CalledProcessError, FileNotFoundError) as e:
                last_err = e
        if last_err is not None:
            stderr = getattr(last_err, 'stderr', str(last_err))
            raise SnapshotError(
                f"devbase-snapshotのビルドに失敗: {stderr}"
            ) from last_err
        logger.info("devbase-snapshotイメージのビルド完了")
        return SNAPSHOT_IMAGE


class SnapshotManager:
    """Docker volumeのスナップショット管理"""

    def __init__(self, devbase_root: Path, group: Optional[str] = None):
        """
        Args:
            devbase_root: devbase のルート
            group: 対象のアカウントグループ (省略時は ``DEVBASE_ACCOUNT_GROUP``。既定の値は無い)
        """
        self.devbase_root = devbase_root
        self.backups_dir = devbase_root / 'backups'
        self.backups_dir.mkdir(exist_ok=True)
        self._metadata_path = self.backups_dir / METADATA_FILE
        self._group = group
        self._volumes: Optional[dict] = None

    @cached_property
    def _exclude_resolution(self) -> tuple:
        # 同じ実行で警告を 2 度出さないよう、初回の参照で 1 回だけ組み立てる
        return resolve_excludes(self.backups_dir)

    @property
    def excludes(self) -> tuple:
        """今の除外の一覧 (既定の除外と ``backups/exclude.yml`` の除外。並べ替え済み)。"""
        return self._exclude_resolution[0]

    @property
    def exclude_config_readable(self) -> bool:
        """``backups/exclude.yml`` を読めたか (無いときは真)。"""
        return self._exclude_resolution[1]

    def _recorded_excludes(self, snap_dir: Path) -> Optional[tuple]:
        """世代の ``meta.yml`` の ``exclude`` を返す。

        無い (この変更より前の世代)・リストでない・文字列でない要素を含むときは ``None``
        で、今の除外の一覧と違うものとして扱う。
        """
        try:
            value = self._load_snap_meta(snap_dir).get('exclude')
        except (OSError, yaml.YAMLError, AttributeError):
            return None
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            return None
        return canonical(value)

    def _excludes_differ(self, snap_dir: Path) -> bool:
        """世代の除外の記録が今の一覧と違うか。

        記録が無ければ違う。設定を読めない間は、記録を持つ世代を違うとみなさない。
        """
        recorded = self._recorded_excludes(snap_dir)
        if recorded is None:
            return True
        if not self.exclude_config_readable:
            return False
        return recorded != self.excludes

    def _excludes_for(self, snap_dir: Path, volumes: dict) -> tuple:
        """控えに使う除外の一覧を決める。

        設定を読めたら今の一覧。読めなければ、作り直す世代の記録 → 系列の最新の世代の
        記録の順に最初にある記録を使い、どちらも無ければ今の一覧 (既定の除外だけ)。
        読めない設定のために除外の一覧が変わって新しい世代ができ、古い世代が消えるのを防ぐ。
        """
        if self.exclude_config_readable:
            return self.excludes
        recorded = self._recorded_excludes(snap_dir)
        if recorded is not None:
            return recorded
        recorded = self._latest_recorded_excludes(volumes)
        if recorded is not None:
            return recorded
        return self.excludes

    def _latest_recorded_excludes(self, volumes: dict) -> Optional[tuple]:
        """系列の最新の世代の除外の記録を返す。世代・記録が無い、扱えない名前なら ``None``。"""
        latest = self.series_latest(volumes)
        if latest is None:
            return None
        try:
            latest_dir = self._safe_snap_dir(latest['name'])
        except SnapshotError:
            return None
        if not latest_dir.is_dir():
            return None
        return self._recorded_excludes(latest_dir)

    @property
    def volumes(self) -> dict:
        """作成時の対象ボリューム (初回参照時に解決する)。

        復元時は**スナップショット自身のメタデータ**を見るので、ここでの解決結果は
        使わない (別グループのスナップショットを取り違えないため)。

        解決はグループ名の検証を伴い、不正な名前なら ``DevbaseError`` になる。
        一覧・コピー・削除のように対象ボリュームを必要としない操作まで倒さないよう、
        参照されるまで遅延させる。
        """
        if self._volumes is None:
            self._volumes = {
                SHARED_MOUNT: HOME_UBUNTU_VOLUME,
                GROUP_MOUNT: get_group_volume(self._group),
            }
        return self._volumes

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    @staticmethod
    def _validate_name(name: str) -> None:
        """スナップショット名のバリデーション（パストラバーサル防止）

        文字の規則は位置引数のプロジェクト名と同じ ``is_single_segment_name`` を共有する
        (PLAN66 決定 5)。受理と拒否は ``tests/snapshot/test_manager_name.py`` で固定している。
        """
        if not is_single_segment_name(name):
            raise SnapshotError(
                f"無効なスナップショット名: '{name}' "
                "(英数字・ハイフン・アンダースコア・ドットのみ使用可能、先頭は英数字)"
            )

    def _safe_snap_dir(self, name: str) -> Path:
        """名前からスナップショットディレクトリを安全に解決する。

        次の 3 つを ``SnapshotError`` で止める (PLAN68 決定 7)。

        - 名前が不正 (``../outside`` など)
        - 世代がシンボリックリンク。devbase はリンクの世代を作らず、リンク先が
          ``backups/`` の外でも中の別の世代でも、消すと実体を失う
        - 解決後のパスが ``backups/`` の中に無い。文字列の前方一致ではなく
          パスの要素の単位で比べる (兄弟の ``backups-outside/`` を通さないため)

        ``backups/`` 自体をリンクにした構成は、解決後の ``backups/`` と比べるため使える。
        """
        self._validate_name(name)
        raw = self.backups_dir / name
        if raw.is_symlink():
            raise SnapshotError(
                f"スナップショット '{name}' はシンボリックリンクのため扱えません: "
                f"{raw} -> {raw.readlink()}")
        snap_dir = raw.resolve()
        if not snap_dir.is_relative_to(self.backups_dir.resolve()):
            raise SnapshotError(f"無効なスナップショットパス: '{name}'")
        return snap_dir

    def _entry_dir(self, snap: dict) -> Path:
        """``snapshot.yml`` のエントリから世代のディレクトリを検証して返す。

        ``list()`` と ``rotate()`` が共有する検証の段 (#269 / #332)。次のエントリを
        ``SnapshotError`` で止める。

        - ``name`` が無い・文字列でない
        - :meth:`_safe_snap_dir` が拒否する (名前が不正・リンク・``backups/`` の外)
        - ディレクトリの場所にディレクトリ以外が置かれている

        ディレクトリがまだ無いエントリは通す (呼び出し側が「中身なし」として扱う)。
        """
        name = snap.get('name') if isinstance(snap, dict) else None
        if not isinstance(name, str) or not name:
            raise SnapshotError("名前 (name) がありません")
        snap_dir = self._safe_snap_dir(name)
        if snap_dir.exists() and not snap_dir.is_dir():
            raise SnapshotError(
                f"スナップショット '{name}' の場所がディレクトリではありません: {snap_dir}")
        return snap_dir

    def create(self, name: Optional[str] = None, full: bool = False) -> str:
        """スナップショットを作成する。

        Args:
            name: スナップショット名（省略時はタイムスタンプ）
            full: Trueならフルバックアップを強制

        Returns:
            作成されたスナップショット名

        Raises:
            SnapshotError: 名前が不正か、控えに失敗した場合。新しい世代の失敗では、
                この呼び出しで作ったディレクトリを消してから返す (#585)
        """
        if name is None:
            name = datetime.now().strftime('%Y%m%d-%H%M%S')

        snap_dir = self._safe_snap_dir(name)
        if not snap_dir.exists():
            snap_dir.mkdir(parents=True)
            self._create_new_generation(name, snap_dir)
            return name

        if full:
            self._create_full(name, snap_dir)
        else:
            self._create_incremental(name, snap_dir)

        self._update_global_metadata(name, snap_dir)
        return name

    def _create_new_generation(self, name: str, snap_dir: Path) -> None:
        """作ったばかりのディレクトリへ full を控えて記録する。失敗したら消す (#585)。

        記録 (``snapshot.yml``) の失敗でも消す。エントリの無いディレクトリは、一覧にも
        ローテーションにも載らずに残り続けるため。
        """
        try:
            self._create_full(name, snap_dir)
            self._update_global_metadata(name, snap_dir)
        except Exception as e:
            self._discard_created_dir(snap_dir, '新しい世代')
            if isinstance(e, SnapshotError):
                raise
            raise SnapshotError(f"世代 '{name}' を作れませんでした: {e}") from e

    @staticmethod
    def _discard_created_dir(snap_dir: Path, what: str) -> None:
        """この呼び出しで作った世代のディレクトリを消す。消せなければ場所を警告して続ける。

        既にあった世代には使わない。
        """
        try:
            shutil.rmtree(snap_dir)
        except OSError as e:
            logger.warning("%sの作りかけ %s を消せませんでした: %s", what, snap_dir, e)

    def list(self) -> list[dict]:
        """スナップショット一覧を返す。

        各エントリは :meth:`_entry_dir` で検証し、場所が不正なエントリ (名前が不正・
        リンク・``backups/`` の外・``name`` が無い・ディレクトリでない) は警告して
        一覧から外す。中は読まず、``snapshot.yml`` も書き換えない。
        """
        meta = self._load_metadata()
        snapshots = []
        for snap in meta.get('snapshots', []) or []:
            try:
                snap_dir = self._entry_dir(snap)
            except SnapshotError as e:
                name = snap.get('name', '') if isinstance(snap, dict) else ''
                logger.warning(
                    "snapshot.yml の世代 '%s' は場所が不正なため、一覧から外します: %s",
                    name, e)
                continue
            # ディレクトリの実サイズも取得
            if snap_dir.is_dir():
                snap['size_bytes'] = sum(
                    f.stat().st_size for f in snap_dir.iterdir() if f.is_file()
                )
            else:
                snap['size_bytes'] = 0
            snapshots.append(snap)
        return snapshots

    def last_snapshot_time(self, volumes: Optional[dict] = None) -> Optional[datetime]:
        """直近のスナップショット取得 (フル/差分) 日時を返す。

        ``volumes`` を渡すと、その組の系列に属する世代 (``snapshot.yml`` のエントリ)
        のディレクトリだけを見る (PLAN68 決定 4)。省けば全ディレクトリを見る。

        各スナップショットディレクトリ内のアーカイブ実体
        (``full.tar.zst`` / ``incr-*.tar.zst``) の mtime のうち最新のものを採用する。
        差分更新は既存ディレクトリ名を再利用するため (ディレクトリ名の日付は世代
        作成時のまま) ファイルの mtime を実測する方が正確で、メタデータの整合性にも
        依存しない。

        ``meta.yml`` / ``snapshot.snar`` (listed-incremental 状態ファイル) や
        ``.bak`` 等の付随ファイルは集計対象から除外する。これらはバックアップ本体の
        作成に失敗 (コピーや差分作成失敗) しても残りうるため、これらの mtime を採用
        すると「成功したバックアップ本体が無いのに up がスキップされる」状態を招く。

        スナップショットが存在しない場合は None。
        """
        if not self.backups_dir.exists():
            return None
        if volumes is None:
            snap_dirs = list(self.backups_dir.iterdir())
        else:
            snap_dirs = [
                self.backups_dir / s['name'] for _, s in self._series_entries(volumes)
                if is_single_segment_name(s['name'])
            ]
        mtimes = [
            m for m in map(self._latest_archive_mtime, snap_dirs) if m is not None
        ]
        if not mtimes:
            return None
        return datetime.fromtimestamp(max(mtimes), tz=timezone.utc)

    @staticmethod
    def _latest_archive_mtime(snap_dir: Path) -> Optional[float]:
        """1 世代のディレクトリにあるアーカイブ実体の最新 mtime。無ければ None。

        アーカイブ実体 (full.tar.zst / incr-NNN.tar.zst) のみを対象とし、
        meta.yml / snapshot.snar / *.bak 等は除外する。symlink や非ディレクトリは
        世代として扱わない。
        """
        if snap_dir.is_symlink() or not snap_dir.is_dir():
            return None
        latest: Optional[float] = None
        for f in snap_dir.iterdir():
            if not f.is_file() or not is_archive_file(f.name):
                continue
            mtime = f.stat().st_mtime
            if latest is None or mtime > latest:
                latest = mtime
        return latest

    def restore(self, name: str, point: int | None = None) -> None:
        """スナップショットから復元する。

        Args:
            name: スナップショット名
            point: 差分の適用上限（例: 3なら incr-003 まで適用）。
                   Noneなら全差分を適用。
        """
        snap_dir = self._restore_source(name, point)
        if self._load_snap_meta(snap_dir).get(REBUILDING_KEY):
            # full と meta.yml の組が合わない。復元前バックアップも消去も行わない (#458)
            raise SnapshotError(
                f"世代 '{name}' は作り直しの途中で止まっているため復元できません。"
                f"devbase snapshot create --name {name} --full を打って作り直してください"
            )

        # 控える組を決めるため、組は控えより先に読む。検証を通らない世代では
        # 控えも復元も行わない。
        volumes = self.snapshot_volumes(snap_dir)
        logger.info("復元先のボリューム: %s", ', '.join(volumes.values()))
        self._reject_volumes_in_use(volumes)

        # 復元前に、書き戻す組の今の状態を自動バックアップする。
        # 失敗時は None になり、案内で「戻せる」と書かない。
        pre_restore_name = self._backup_before_restore(volumes)

        # 偽 rename として飲み込んだ宛先。全アーカイブ適用後にまとめて検証する
        # (後続の差分が中身を埋める場合があるので、途中では判断できない)。
        skipped_renames: list = []

        # フルバックアップの復元
        logger.info("フルバックアップを復元中...")
        self._extract_archive(
            snap_dir, FULL_ARCHIVE,
            self.clear_command(volumes) + self.restore_command(FULL_ARCHIVE),
            volumes, pre_restore_name, skipped_renames,
        )
        self._apply_incrementals(snap_dir, point, volumes, pre_restore_name, skipped_renames)

        self._warn_about_lost_renames(snap_dir, volumes, skipped_renames)

        if point is not None:
            logger.info("復元完了: %s (incr-%03d まで)", name, point)
        else:
            logger.info("復元完了: %s", name)

    def _restore_source(self, name: str, point: int | None) -> Path:
        """復元の前の検査 (``point``・世代・full)。通れば世代のディレクトリを返す。"""
        if point is not None and point <= 0:
            raise SnapshotError(f"--point は正の整数である必要があります: {point}")
        snap_dir = self._safe_snap_dir(name)
        if not snap_dir.exists():
            raise SnapshotError(f"スナップショット '{name}' が見つかりません")

        full_archive = snap_dir / FULL_ARCHIVE
        if not full_archive.exists():
            raise SnapshotError(f"フルバックアップが見つかりません: {full_archive}")
        return snap_dir

    @staticmethod
    def _reject_volumes_in_use(volumes: dict) -> None:
        """復元先を付けた稼働中のコンテナがあるか、確かめられなければ止める (#587)。

        共通ボリュームは全プロジェクトのコンテナが付けるため、別のグループの世代を
        戻すときも、動いているコンテナの設定が消えて入れ替わる。

        ``devbase down`` は :meth:`rotate` も行い、これから戻す世代を消し得るので、
        世代を減らさない止め方を添える。
        """
        try:
            problems = running_container_problems(volumes.values())
        except DockerError as e:
            raise SnapshotError(f"{e}。復元せずに止めました") from e
        if problems:
            raise SnapshotError('\n'.join([
                "復元先のボリュームが使われているため、復元せずに止めました",
                *problems,
                "devbase down は古い世代も消します。戻したい世代が保持の数から外れるときは、"
                "代わりに docker stop <コンテナ名> で止めてください"]))

    def _apply_incrementals(self, snap_dir: Path, point: int | None, volumes: dict,
                            pre_restore_name: Optional[str], skipped_renames: list) -> None:
        """差分バックアップを順番に適用する（``point`` が指定されていればそこまで）"""
        incr_files = sorted(snap_dir.glob(INCR_ARCHIVE_GLOB))
        for incr in incr_files:
            if point is not None:
                num = incr_archive_number(incr.name)
                if num is None:
                    continue
                if num > point:
                    break
            logger.info("差分バックアップを適用中: %s", incr.name)
            self._extract_archive(
                snap_dir, incr.name, self.restore_command(incr.name),
                volumes, pre_restore_name, skipped_renames,
            )

    def _backup_before_restore(self, volumes: dict) -> Optional[str]:
        """復元前バックアップ ``pre-restore-<時刻>`` を、渡された組で作る。

        組は復元する世代の検証済みの組 (``snapshot_volumes`` の戻り値) で、実行時の
        グループ (``self.volumes``) は読まない。名前が既にある世代と重なれば、その世代を
        作り直さず、末尾に通し番号を付けた名前で新しい世代を作る (#473)。失敗しても例外を
        外へ出さず、警告を出してこの呼び出しで作ったディレクトリを消し、``None`` を返す。

        Returns:
            作った世代の名前。失敗したら None
        """
        name = f"pre-restore-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
        snap_dir: Optional[Path] = None
        try:
            name, snap_dir = self._claim_pre_restore_dir(name)
            logger.info("復元前に復元先のボリュームの状態をバックアップします: %s (%s)",
                        name, ', '.join(volumes.values()))
            self._create_full(name, snap_dir, volumes)
            self._update_global_metadata(name, snap_dir)
        except Exception as e:
            logger.warning("復元前バックアップに失敗しましたが続行します: %s", e)
            # 消すのはこの呼び出しで作ったディレクトリだけ。既にあった世代には触らない
            if snap_dir is not None:
                self._discard_created_dir(snap_dir, '復元前バックアップ')
            return None
        return name

    def _claim_pre_restore_dir(self, base: str) -> tuple[str, Path]:
        """復元前バックアップの名前を決め、その世代のディレクトリを新しく作って返す。

        ``base`` が既にある世代 (ディレクトリ・リンク・``snapshot.yml`` のエントリ) と
        重なれば ``<base>-2``・``<base>-3`` … と進める。ディレクトリは ``mkdir`` で
        排他的に作るため、同じ秒に並んだ復元が同じ世代を取り合わない。
        """
        taken = {
            snap.get('name') for snap in self._load_metadata().get('snapshots') or []
            if isinstance(snap, dict)
        }
        number = 1
        while True:
            name = base if number == 1 else f"{base}-{number}"
            number += 1
            raw = self.backups_dir / name
            if name in taken or raw.is_symlink() or raw.exists():
                continue
            snap_dir = self._safe_snap_dir(name)
            try:
                snap_dir.mkdir()
            except FileExistsError:
                continue
            return name, snap_dir

    def _extract_archive(self, snap_dir: Path, archive: str, command: str,
                         volumes: dict, pre_restore_name: Optional[str],
                         skipped_renames: Optional[list] = None) -> None:
        """アーカイブを 1 つ展開する。偽の rename エラーだけは飲み込む。

        GNU tar が inode 番号の再利用で誤検出した rename は、復元時に必ず失敗する。
        tar はその後も展開を続けて完遂しているため、ここで止めると**かえって**
        ボリュームが中途半端な状態で残る。失敗した rename は警告として出し、
        見逃しが分かるようにする (PLAN40)。
        """
        try:
            self._run_docker_tar(snap_dir, 'restore', command, volumes=volumes)
        except SnapshotError as e:
            # stderr を持たない失敗 (イメージのビルド失敗など) は判断材料が無いので、
            # rename エラーとはみなさず従来どおり止める。
            stderr = e.stderr if isinstance(e, SnapshotCommandError) else ''
            renames = rename_only_failure(stderr)
            if renames is None:
                raise SnapshotError(
                    self._restore_failure_message(archive, pre_restore_name, e)
                ) from e
            if skipped_renames is not None:
                skipped_renames.extend(rename_targets(renames))
            logger.warning(
                "%s の展開で tar が rename に失敗しました。GNU tar の incremental が "
                "inode 番号の再利用でディレクトリの rename を誤検出したものとみなし、"
                "復元を続けます:\n%s",
                archive, '\n'.join(renames))

    def _warn_about_lost_renames(self, snap_dir: Path, volumes: dict,
                                 targets: list) -> None:
        """飲み込んだ rename の宛先が**空のまま**なら、内容の欠落を警告する。

        偽 rename の宛先は、そのディレクトリ自身が新しく作られたものなので、
        アーカイブから中身が展開されて空にはならない。一方、**正当な** rename を
        取りこぼした場合は、中身が rename でしか移動しないため宛先が空のまま残る。
        両者はエラーメッセージだけでは区別できないが、展開後の状態でなら見分けられる。
        """
        if not targets:
            return
        quoted = [shlex.quote(t) for t in sorted(set(targets))]
        empty: list = []
        for chunk in chunk_paths(quoted):
            try:
                result = self._run_docker_tar(
                    snap_dir, 'restore',
                    'for p in ' + ' '.join(chunk) + '; do '
                    f'full="{RESTORE_ROOT}/${{p#./}}"; '
                    'if [ -d "$full" ] && [ -z "$(ls -A "$full" 2>/dev/null)" ]; then '
                    'echo "$p"; fi; '
                    'done',
                    volumes=volumes,
                )
            except SnapshotError as e:
                # ここまで来た時点で復元自体は終わっている。**検証の失敗で復元を
                # 失敗にしない。** 検証できなかったことだけを伝える。
                logger.warning(
                    "復元後の rename 宛先の検証に失敗しました。復元自体は完了して"
                    "います: %s", e)
                return
            # 空白を含むパスを分断しないよう、行単位で解析する。
            # テストダブルは戻り値を返さない。その場合は検証を行わない。
            if result is not None and result.stdout:
                empty.extend(line.strip() for line in result.stdout.splitlines()
                             if line.strip())
        if not empty:
            return
        logger.warning(
            "復元後、次のディレクトリが空のままです。GNU tar が記録した rename を "
            "適用できなかったため、**中身が復元されていない可能性があります**。"
            "利用者が実際に mv したディレクトリであれば、そのスナップショットからは "
            "中身を復元できません:\n%s",
            '\n'.join(sorted(empty)))

    @staticmethod
    def _restore_failure_message(archive: str, pre_restore_name: Optional[str],
                                 error: Exception) -> str:
        """復元の失敗を、次に何をすればよいかまで含めて説明する。"""
        if pre_restore_name:
            recovery = (
                f"復元前の状態は '{pre_restore_name}' に退避してあります。"
                f"元に戻すには devbase snapshot restore {pre_restore_name} "
                f"を実行してください。")
        else:
            recovery = ("復元前の自動バックアップは作成できていません。"
                        "別のスナップショットから復元してください "
                        "(devbase snapshot list で確認できます)。")
        return (
            f"復元に失敗しました ({archive} の展開中)。"
            f"対象ボリュームは途中まで書き換わっている可能性があります。"
            f"{recovery}\n{error}")

    def copy(self, name: str, new_name: str) -> None:
        """スナップショットをコピーする"""
        src = self._safe_snap_dir(name)
        dst = self._safe_snap_dir(new_name)
        if not src.exists():
            raise SnapshotError(f"スナップショット '{name}' が見つかりません")
        if dst.exists():
            raise SnapshotError(f"スナップショット '{new_name}' は既に存在します")

        shutil.copytree(src, dst)

        # メタデータを更新
        meta = self._load_metadata()
        # 元のスナップショットのメタデータを探してコピー
        for snap in meta.get('snapshots', []):
            if snap['name'] == name:
                new_snap = dict(snap)
                new_snap['name'] = new_name
                new_snap['created_at'] = datetime.now().isoformat()
                meta['snapshots'].append(new_snap)
                break
        self._save_metadata(meta)
        logger.info("コピー完了: %s -> %s", name, new_name)

    def delete(self, name: str) -> None:
        """スナップショットを削除する"""
        snap_dir = self._safe_snap_dir(name)
        if not snap_dir.exists():
            raise SnapshotError(f"スナップショット '{name}' が見つかりません")

        shutil.rmtree(snap_dir)

        # メタデータから削除
        meta = self._load_metadata()
        meta['snapshots'] = [
            s for s in meta.get('snapshots', []) if s['name'] != name
        ]
        self._save_metadata(meta)
        logger.info("削除完了: %s", name)

    def rotate(self, keep: int = DEFAULT_MAX_GENERATIONS,
               max_total: Optional[int] = None) -> RotateResult:
        """古い世代を削除する (PLAN68 決定 1・6・7)。

        系列 (対象ボリュームの組) ごとに ``keep`` 世代を残し、残りの総数が
        ``max_total`` (省けば ``keep × 3``) を超えたら、系列をまたいで最も古い
        世代から消す。**各系列の最新の世代は消さない** (次の差分の積み先のため)。
        消す前に :meth:`_entry_dir` (``list()`` と共有) で検証し、拒否されたエントリは
        ディレクトリを消さずに一覧からだけ外す。

        Args:
            keep: 系列ごとに残す世代の数
            max_total: 全体で残す世代の上限。省けば ``keep × 3``

        Returns:
            消した世代の数と、一覧からだけ外したエントリの数 (:class:`RotateResult`)

        Raises:
            SnapshotError: ``keep`` か ``max_total`` が 1 未満の場合 (何も消さない)
        """
        if max_total is None:
            max_total = keep * 3
        if keep < 1:
            raise SnapshotError(f"--keep は 1 以上である必要があります: {keep}")
        if max_total < 1:
            raise SnapshotError(f"--max-total は 1 以上である必要があります: {max_total}")

        meta = self._load_metadata()
        snapshots = meta.get('snapshots', []) or []
        plan = self._rotation_plan(snapshots, keep, max_total)
        if not plan:
            return RotateResult()

        deleted_ids, removed_ids = self._apply_rotation_plan(
            snapshots, plan, keep, max_total)
        meta['snapshots'] = self._rebuild_remaining(snapshots, removed_ids)
        meta['max_generations'] = keep
        self._save_metadata(meta)
        return RotateResult(deleted=len(deleted_ids),
                            removed=len(removed_ids - deleted_ids))

    def _apply_rotation_plan(self, snapshots: list, plan: list, keep: int,
                             max_total: int) -> tuple:
        """ローテーションの計画どおりに世代を消し、(消した添字, 一覧から外す添字) を返す。"""
        removed_ids = set()
        deleted_ids = set()
        for index, reason in plan:
            snap = snapshots[index]
            name = snap.get('name', '')
            removed_ids.add(index)
            try:
                snap_dir = self._entry_dir(snap)
            except SnapshotError as e:
                logger.warning(
                    "snapshot.yml の世代 '%s' は場所が不正なため、ディレクトリを消さずに"
                    "一覧からだけ外します: %s", name, e)
                continue
            if snap_dir.exists():
                shutil.rmtree(snap_dir)
            deleted_ids.add(index)
            if reason == _REASON_TOTAL:
                logger.info(
                    "ローテーション: 全体の上限 %d 世代を超えたため、%s の %s を削除しました",
                    max_total, self.series_label(self._entry_volumes(snap)), name)

        per_series: dict = {}
        for index, reason in plan:
            if reason == _REASON_PER_SERIES and index in deleted_ids:
                label = self.series_label(self._entry_volumes(snapshots[index]))
                per_series[label] = per_series.get(label, 0) + 1
        for label, count in per_series.items():
            logger.info(
                "ローテーション: %s の %d 世代を削除しました（グループごとに %d 世代保持）",
                label, count, keep)
        return deleted_ids, removed_ids

    def _rebuild_remaining(self, snapshots: list, removed_ids: set) -> list:
        """一覧から外さない世代を、古い順に並べ直して返す。"""
        remaining = [s for i, s in enumerate(snapshots) if i not in removed_ids]
        order = {id(s): i for i, s in enumerate(snapshots)}
        remaining.sort(key=lambda s: self._entry_age(s, order[id(s)]))
        return remaining

    def _rotation_plan(self, snapshots: list, keep: int, max_total: int) -> list:
        """ローテーションで消すエントリを決める (副作用なし)。

        Returns:
            ``(snapshots の添字, 理由)`` の並び。理由は系列ごとの保持なら
            ``_REASON_PER_SERIES``、全体の上限なら ``_REASON_TOTAL``。
        """
        groups: dict = {}
        for index, snap in enumerate(snapshots):
            key = self.series_key(self._entry_volumes(snap))
            groups.setdefault(key, []).append(index)

        def age(index: int) -> tuple:
            return self._entry_age(snapshots[index], index)

        plan: list = []
        kept: dict = {}
        for key, indexes in groups.items():
            indexes.sort(key=age)
            excess = max(0, len(indexes) - keep)
            plan.extend((i, _REASON_PER_SERIES) for i in indexes[:excess])
            kept[key] = indexes[excess:]

        total = sum(len(v) for v in kept.values())
        while total > max_total:
            candidates = [v for v in kept.values() if len(v) >= 2]
            if not candidates:
                logger.warning(
                    "全体の上限 %d 世代を超えていますが、各グループの最新の世代は"
                    "消さないため %d 世代を残します", max_total, total)
                break
            oldest = min(candidates, key=lambda v: age(v[0]))
            plan.append((oldest.pop(0), _REASON_TOTAL))
            total -= 1
        return plan

    # ------------------------------------------------------------------
    # 系列 (PLAN68)
    # ------------------------------------------------------------------

    @staticmethod
    def _entry_age(entry: dict, index: int) -> tuple:
        # created_at が同じなら snapshot.yml で前にあるものを古いとみなす。
        # created_at は _load_metadata が文字列にそろえている
        return (entry.get('created_at') or '', index)

    @staticmethod
    def _entry_volumes(entry: dict) -> dict:
        """``snapshot.yml`` のエントリの対象ボリュームの組。

        ``volumes`` が無い・空・dict でないエントリは PLAN39 より前の旧レイアウトで、
        共通ボリューム 1 本の組とみなす。値は検証しない (系列のキーにするだけで、
        マウントには使わないため)。
        """
        volumes = entry.get('volumes') if isinstance(entry, dict) else None
        if isinstance(volumes, dict) and volumes:
            return dict(volumes)
        return {'': HOME_UBUNTU_VOLUME}

    @staticmethod
    def series_key(volumes: dict) -> tuple:
        """系列の識別子。対象ボリュームの組を並べ替えたタプル。"""
        return tuple(sorted((str(k), str(v)) for k, v in volumes.items()))

    @staticmethod
    def series_label(volumes: dict) -> str:
        """系列の表示名 (ログ用)。例: ``グループ acme``。"""
        group = volumes.get(GROUP_MOUNT)
        if isinstance(group, str) and group:
            if group.startswith(SHARED_VOLUME_PREFIX):
                group = group[len(SHARED_VOLUME_PREFIX):]
            return f"グループ {group}"
        return "旧レイアウト（共通ボリュームのみ）"

    def _entries(self) -> list:
        return [s for s in (self._load_metadata().get('snapshots') or [])
                if isinstance(s, dict) and 'name' in s]

    def _series_entries(self, volumes: dict) -> "list[tuple[int, dict]]":
        """対象ボリュームの系列に属するエントリを元の添字とともに返す。"""
        key = self.series_key(volumes)
        return [
            (index, snap) for index, snap in enumerate(self._entries())
            if self.series_key(self._entry_volumes(snap)) == key
        ]

    def series_latest(self, volumes: Optional[dict] = None) -> Optional[dict]:
        """系列の最新の世代のエントリ (``created_at`` が最大)。無ければ ``None``。

        ``created_at`` が同じなら ``snapshot.yml`` で後ろのものを新しいとみなす。
        """
        latest = None
        latest_age = None
        for index, snap in self._series_entries(self.volumes if volumes is None else volumes):
            age = self._entry_age(snap, index)
            if latest_age is None or age > latest_age:
                latest, latest_age = snap, age
        return latest

    def _incremental_block_reason(self, snap_dir: Path) -> tuple:
        """世代へ差分を積めない理由を調べる。

        対象ボリューム → 控えの起点 → 除外の一覧の順に調べ、最初に当たった 1 件で止める。

        Returns:
            ``(理由, 世代の対象ボリューム)``。理由は ``_BLOCK_*`` のどれかで、積めるなら ``None``
        """
        recorded = self.snapshot_volumes(snap_dir)
        if recorded != self.volumes:
            return _BLOCK_VOLUMES, recorded
        if self._load_snap_meta(snap_dir).get('archive_root') != ARCHIVE_ROOT_MEMBERS:
            return _BLOCK_ARCHIVE_ROOT, recorded
        if self._excludes_differ(snap_dir):
            return _BLOCK_EXCLUDES, recorded
        return None, recorded

    def auto_snapshot_target(
        self, max_incrementals: int = DEFAULT_MAX_INCREMENTALS,
    ) -> Optional[str]:
        """自動スナップショットの積み先を返す (PLAN68 決定 2)。

        Returns:
            系列の最新の世代の名前。新しい世代を作るべきなら ``None``
            (その理由を INFO で 1 行出す。最新の世代がシンボリックリンクか
            不正な名前なら WARNING)。
        """
        label = self.series_label(self.volumes)
        latest = self.series_latest()
        if latest is None:
            logger.info("%s の世代がまだ無いため、新しい世代を作成します", label)
            return None

        name = latest['name']
        try:
            # create と同じ検証を先に通す。通らない世代へ積もうとすると、rotate が
            # 系列の最新を消さないため、起動のたびに同じ失敗を繰り返す (決定 7)
            snap_dir = self._safe_snap_dir(name)
        except SnapshotError as e:
            logger.warning(
                "%s の最新の世代 '%s' は扱えないため、新しい世代を作成します: %s",
                label, name, e)
            return None
        if snap_dir.is_dir():
            reason, recorded = self._incremental_block_reason(snap_dir)
            if reason == _BLOCK_VOLUMES:
                logger.info(
                    "世代 %s の meta.yml の対象ボリューム (%s) が %s と一致しないため、"
                    "新しい世代を作成します", name, ', '.join(recorded.values()), label)
                return None
            if reason == _BLOCK_ARCHIVE_ROOT:
                logger.info(
                    "世代 %s は控えの起点が古い形 (/source) のため、新しい世代を作成します",
                    name)
                return None
            if reason == _BLOCK_EXCLUDES:
                # 1 つの世代は同じ除外の一覧で作る。違う一覧の差分を積むと、外したパスが
                # full の時点の中身で復元され、除外の一覧と食い違う (#368)
                logger.info(
                    "世代 %s は今と違う除外の一覧で作られているため、新しい世代を作成します",
                    name)
                return None

        if latest.get('incremental_count', 0) >= max_incrementals:
            logger.info(
                "世代 %s（%s）の差分が上限 (%d) に達したため、新しい世代を作成します",
                name, label, max_incrementals)
            return None
        return name

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _ensure_snapshot_image(self) -> str:
        """スナップショット専用イメージを確保する（なければ自動ビルド）"""
        return ensure_snapshot_image(self.devbase_root)

    @staticmethod
    def backup_command(archive: str, volumes: dict, excludes=(), snar: str = SNAR_FILE) -> str:
        """対象を 1 本のアーカイブへ書き出すコマンドを組み立てる。

        full も差分も同じ形で、``snar`` (既定 ``snapshot.snar``) に前回の状態を積み上げる。
        差分は ``archive`` に ``incr-NNN.tar.zst`` を渡す。世代の作り直しは、空から始まる
        仮の名前の ``snar`` を渡して全体 (レベル 0) を控える (#458)。

        起点は各ボリュームのマウント先 (``ai`` / ``group``) で、``/source`` そのものではない。
        ``/source`` はコンテナを起動するたびに作られ inode が変わるため、GNU tar が毎回
        新しいディレクトリとみなし、差分がボリューム全体になる。

        ``excludes`` (除外の一覧) の引数は ``-C`` とメンバーより前に置く。後ろに置くと
        GNU tar は除外を効かせず失敗する。
        """
        member_list = [sub or '.' for sub in volumes]
        members = ' '.join(member_list)
        exclude_args = tar_exclude_args(excludes, member_list)
        exclude_part = f"{exclude_args} " if exclude_args else ''
        return (
            f"tar --listed-incremental={ARCHIVE_MOUNT}/{snar} {exclude_part}"
            f"-cf - -C {BACKUP_ROOT} {members} | zstd -1 -T0 -o {ARCHIVE_MOUNT}/{archive}"
        )

    @staticmethod
    def checked_backup_command(command: str) -> str:
        """``backup_command`` の終了コードに tar の失敗も載せる (full と差分のすべての控えで使う)。

        パイプの終了コードは zstd のものなので、tar が読み取りで止まっても成功に見える。
        作り直しはこの後で前の full と差分を消し、差分の作成はこの後で差分と snar を
        世代へ置き、復元前バックアップの後はボリュームを消す。欠けた控えを成功と扱わない
        よう、tar の致命的な失敗 (2 以上) と zstd の失敗のどちらでも止める (#586)。
        tar の 1 (読む間にファイルが変わった) は通す。
        """
        return (
            f"{command}; s=(\"${{PIPESTATUS[@]}}\"); "
            f"[ \"${{s[0]}}\" -le 1 ] && [ \"${{s[1]}}\" -eq 0 ]"
        )

    @staticmethod
    def restore_command(archive: str) -> str:
        """アーカイブ 1 本を復元先へ展開するコマンドを組み立てる。

        full と差分で同じ形。``--listed-incremental=/dev/null`` で差分の
        削除・rename の記録を適用しつつ、状態ファイルは更新しない。
        """
        return (
            f"zstd -d {ARCHIVE_MOUNT}/{archive} -c | "
            f"tar --listed-incremental=/dev/null -xf - -C {RESTORE_ROOT}"
        )

    @staticmethod
    def mount_points(volumes: dict, mode: str) -> list:
        """対象ボリュームのコンテナ内マウント先を、``volumes`` の順で返す。

        作成時は ``/source/<sub>``、復元時は ``/target/<sub>``。サブディレクトリ名が
        空文字のエントリは、旧レイアウト (共通ボリューム 1 本をルートへ直接マウント)
        を表し、ルートそのものを返す。
        """
        root = BACKUP_ROOT if mode == 'backup' else RESTORE_ROOT
        return [f'{root}/{sub}' if sub else root for sub in volumes]

    @classmethod
    def volume_mount_args(cls, volumes: dict, mode: str) -> list:
        """対象ボリュームの ``docker run -v`` 引数を組み立てる。

        マウント先は ``mount_points`` に従う。旧レイアウトのスナップショットを
        復元するため、空文字のサブディレクトリ名もそのまま受け入れる。
        """
        suffix = ':ro' if mode == 'backup' else ''
        args = []
        for name, target in zip(volumes.values(), cls.mount_points(volumes, mode)):
            args.extend(['-v', f'{name}:{target}{suffix}'])
        return args

    @classmethod
    def clear_command(cls, volumes: dict) -> str:
        """復元前に対象ボリュームの中身を空にするコマンドを組み立てる。

        マウントポイント自身は消せない (busy) ので、**各マウントの直下**を消す。
        消す場所は ``volume_mount_args`` と同じ ``mount_points`` から取る。
        """
        roots = ' '.join(cls.mount_points(volumes, 'restore'))
        return (
            'for d in ' + roots + '; do '
            'find "$d" -mindepth 1 -maxdepth 1 -exec rm -rf -- {} + 2>/dev/null; '
            'done; '
        )

    def _run_docker_tar(self, snap_dir: Path, mode: str, command: str,
                        volumes: Optional[dict] = None
                        ) -> subprocess.CompletedProcess:
        """Docker経由でtar操作を実行する。

        Args:
            snap_dir: スナップショットディレクトリ
            mode: 'backup' or 'restore'
            command: コンテナ内で実行するコマンド
            volumes: 対象ボリューム (省略時は作成時の対象)

        Returns:
            実行結果。標準出力を読む呼び出し (rename 宛先の検証) がある。
        """
        image = self._ensure_snapshot_image()

        abs_snap_dir = snap_dir.resolve()
        backup_mount = f'{abs_snap_dir}:{ARCHIVE_MOUNT}'
        if mode == 'restore':
            backup_mount += ':ro'

        cmd = [
            'docker', 'run', '--rm',
            *self.volume_mount_args(volumes or self.volumes, mode),
            '-v', backup_mount,
            image,
            'bash', '-c', command,
        ]

        try:
            result = subprocess.run(cmd, capture_output=True, text=True, check=True)
            if result.stdout.strip():
                logger.debug(result.stdout.strip())
            return result
        except subprocess.CalledProcessError as e:
            raise SnapshotCommandError(
                f"Dockerでのtar操作に失敗しました: {e.stderr}",
                stderr=e.stderr or '',
            ) from e

    def _create_full(self, name: str, snap_dir: Path,
                     volumes: Optional[dict] = None) -> None:
        """フルバックアップを作成する。

        世代に前のファイル (full・snar・差分のどれか) があれば、世代の作り直しとして
        仮の名前へ控えてから入れ替える (#458)。無ければ本来の名前へ直接控える。

        Args:
            volumes: 控える組。省けば作成時の対象 (``self.volumes``)
        """
        if volumes is None:
            volumes = self.volumes
        excludes = self._excludes_for(snap_dir, volumes)
        logger.info("フルバックアップを作成中: %s", name)
        if not self._has_previous_files(snap_dir):
            self._run_docker_tar(
                snap_dir, 'backup',
                self.checked_backup_command(
                    self.backup_command(FULL_ARCHIVE, volumes, excludes)),
                volumes,
            )
            self._save_snap_meta(snap_dir, self._full_meta(name, volumes, excludes))
            return

        # 前の中断の残りを消してから、前の snar を引き継がずに仮の名前で控える。
        # 控えが失敗しても前のファイルは 1 バイトも変わらない (決定 1)
        self._discard_rebuild_temps(snap_dir)
        try:
            self._run_docker_tar(
                snap_dir, 'backup',
                self.checked_backup_command(self.backup_command(
                    FULL_ARCHIVE_TMP, volumes, excludes, snar=SNAR_FILE_TMP)),
                volumes,
            )
        except SnapshotError:
            self._discard_rebuild_temps(snap_dir)
            raise

        try:
            removed = self._install_rebuilt_full(
                snap_dir, self._full_meta(name, volumes, excludes))
        except (OSError, SnapshotError) as e:
            self._discard_rebuild_temps(snap_dir)
            raise SnapshotError(
                f"世代 '{name}' の作り直しを終えられませんでした: {e}。"
                f"もう一度 devbase snapshot create --name {name} --full を打ってください"
            ) from e
        logger.info("世代 %s を今のボリュームの全体で作り直しました（前の差分 %d 本を除きました）",
                    name, removed)

    @staticmethod
    def _full_meta(name: str, volumes: dict, excludes) -> dict:
        """full を作った直後の ``meta.yml`` の内容を組む。"""
        meta = {
            'name': name,
            'created_at': datetime.now().isoformat(),
            'type': 'full',
            'volumes': dict(volumes),
            'files': [FULL_ARCHIVE],
            'incremental_count': 0,
            # 作ったときの除外の一覧。差分では書き換えない (#368)
            'exclude': sorted(excludes),
        }
        if '' not in volumes:
            # 旧レイアウト (ルートへ直接マウント) の起点は ``.`` のままなので書かない
            meta['archive_root'] = ARCHIVE_ROOT_MEMBERS
        return meta

    @staticmethod
    def _has_previous_files(snap_dir: Path) -> bool:
        """世代が前の控え (full・snar・差分のどれか) を持つか。持てば作り直しになる。"""
        return ((snap_dir / FULL_ARCHIVE).exists() or (snap_dir / SNAR_FILE).exists()
                or any(snap_dir.glob(INCR_ARCHIVE_GLOB)))

    def _install_rebuilt_full(self, snap_dir: Path, meta: dict) -> int:
        """仮の名前で控えた full を世代へ入れ替え、除いた差分の本数を返す (#458・決定 2)。

        状態ファイル → 差分 (番号の大きい順) → 印付きの meta.yml → full → 印無しの
        meta.yml → 状態ファイルの順に 1 つずつ行う。どこで止まっても世代は snar を持たず、
        「印が無く full と meta.yml が同じ控えの組」か「印があり復元しない組」のどちらかになる。
        途中の失敗は ``OSError`` のまま外へ出す。
        """
        # 差分を置く途中の状態ファイルも、作り直す世代の前の控えの組なので一緒に消す
        pendings = sorted(p.name for p in snap_dir.glob(SNAR_PENDING_GLOB))
        for stale in (*pendings, f'{SNAR_FILE}.bak', SNAR_FILE):
            (snap_dir / stale).unlink(missing_ok=True)

        incrs = sorted(snap_dir.glob(INCR_ARCHIVE_GLOB),
                       key=lambda p: (incr_archive_number(p.name) or 0, p.name),
                       reverse=True)
        for incr in incrs:
            incr.unlink()

        self._replace_snap_meta(snap_dir, {**meta, REBUILDING_KEY: True})
        os.replace(snap_dir / FULL_ARCHIVE_TMP, snap_dir / FULL_ARCHIVE)
        self._replace_snap_meta(snap_dir, meta)
        os.replace(snap_dir / SNAR_FILE_TMP, snap_dir / SNAR_FILE)
        return len(incrs)

    def _replace_snap_meta(self, snap_dir: Path, meta: dict) -> None:
        """``meta.yml`` を仮の名前へ書いてから改名で置き換える (途中まで書いた形を残さない)。"""
        tmp = snap_dir / META_FILE_TMP
        _dump_yaml(tmp, meta)
        os.replace(tmp, snap_dir / SNAP_META_FILE)

    @staticmethod
    def _discard_temps(snap_dir: Path, names: tuple, what: str) -> None:
        """世代の仮の名前のファイルを消す。消せなければ ``what`` を添えて警告し続ける。"""
        for tmp in names:
            try:
                (snap_dir / tmp).unlink(missing_ok=True)
            except OSError as e:
                logger.warning("%sの仮のファイル %s を消せませんでした: %s",
                               what, snap_dir / tmp, e)

    @staticmethod
    def _discard_rebuild_temps(snap_dir: Path) -> None:
        """作り直しの仮の名前のファイルを消す。消せなければ警告して続ける。"""
        SnapshotManager._discard_temps(
            snap_dir, (FULL_ARCHIVE_TMP, SNAR_FILE_TMP, META_FILE_TMP), '作り直し')

    @staticmethod
    def _install_incremental(snap_dir: Path, num: int) -> None:
        """仮の名前で控えた差分と snar を世代へ置く (#466 決定 2)。

        snar を組の名前 (``snar_pending_name(num)``) へ移し、差分 → snar の順に改名する。
        差分の改名で止まれば組の snar を消し、世代は打つ前と同じになる。差分を置いた後の
        snar の改名で止まれば組の snar が残り、次の差分の作成が先に snar を進める
        (``_complete_pending_incremental``)。「snar が進み新しい差分が無い」にも、
        「置いた差分の分を古い snar から重ねて控える」にもならない。
        途中の失敗は ``OSError`` のまま外へ出す。
        """
        pending = snap_dir / snar_pending_name(num)
        os.replace(snap_dir / SNAR_FILE_TMP, pending)
        try:
            os.replace(snap_dir / INCR_ARCHIVE_TMP, snap_dir / incr_archive_name(num))
        except OSError:
            SnapshotManager._discard_temps(snap_dir, (pending.name,), '差分の作成')
            raise
        os.replace(pending, snap_dir / SNAR_FILE)

    def _complete_pending_incremental(self, name: str, snap_dir: Path) -> None:
        """前の差分の作成が置き終えなかった組を片付ける。

        組の差分 ``incr-NNN.tar.zst`` が置かれていれば、組の snar を ``snapshot.snar`` へ
        置いて組を揃える。置かれていない (差分の改名の前に止まった) か、世代が snar を
        持たない (作り直しの途中) なら、組の snar を消す。どちらもできなければ
        ``SnapshotError`` で止め、古い snar から次の差分を作らない。
        """
        for pending in sorted(snap_dir.glob(SNAR_PENDING_GLOB)):
            m = _SNAR_PENDING_RE.match(pending.name)
            incr = snap_dir / incr_archive_name(int(m.group(1))) if m else None
            try:
                if incr is not None and incr.exists() and (snap_dir / SNAR_FILE).exists():
                    os.replace(pending, snap_dir / SNAR_FILE)
                    logger.info("前回置き終えなかった差分 %s/%s の状態ファイルを置きました",
                                name, incr.name)
                else:
                    pending.unlink(missing_ok=True)
            except OSError as e:
                raise SnapshotError(
                    f"世代 '{name}' の前回の差分の状態ファイル {pending.name} を"
                    f"片付けられませんでした: {e}"
                ) from e

    @staticmethod
    def _discard_incremental_temps(snap_dir: Path) -> None:
        """差分の作成の仮のファイルを消す。消せなければ警告して続ける (#466 決定 6)。"""
        SnapshotManager._discard_temps(
            snap_dir, (INCR_ARCHIVE_TMP, SNAR_FILE_TMP), '差分の作成')

    def _reject_blocked_incremental(self, name: str, snap_dir: Path) -> None:
        """世代に差分を積めない理由があれば ``SnapshotError`` で止める。"""
        reason, recorded = self._incremental_block_reason(snap_dir)
        if reason == _BLOCK_VOLUMES:
            # 通常はここへ来ない (auto_snapshot_target が新世代へ倒す)。
            # 明示的に古い世代を指定されたときだけ到達する。黙って壊れた差分を
            # 積むより、理由を出して止める方がよい。
            raise SnapshotError(
                f"スナップショット '{name}' は別のボリューム構成 "
                f"({', '.join(recorded.values())}) で作られています。"
                f"現在の対象は {', '.join(self.volumes.values())} です。"
                "新しい世代を作成してください (devbase snapshot create)"
            )

        if reason == _BLOCK_ARCHIVE_ROOT:
            # 通常はここへ来ない (auto_snapshot_target が新世代へ倒す)。snar が起点を ``.`` で
            # 記録しているため、積むと差分がボリューム全体になる。
            raise SnapshotError(
                f"スナップショット '{name}' は控えの起点が古い形 (/source) で作られています。"
                "新しい世代を作成してください (devbase snapshot create)"
            )

        if reason == _BLOCK_EXCLUDES:
            # snar に触る前に止める。違う除外の一覧の差分を積むと、外したパスが full の
            # 時点の中身で復元され、除外の一覧と食い違う (#368)
            raise SnapshotError(
                f"スナップショット '{name}' は今と違う除外の一覧で作られています。"
                "新しい世代を作成してください (devbase snapshot create)"
            )

    def _record_incremental(self, snap_dir: Path, incr_name: str, next_num: int) -> None:
        """置いた差分を世代の ``meta.yml`` に記録する。"""
        snap_meta = self._load_snap_meta(snap_dir)
        snap_meta['type'] = 'incremental'
        snap_meta['files'].append(incr_name)
        snap_meta['incremental_count'] = next_num
        self._save_snap_meta(snap_dir, snap_meta)

    def _create_incremental(self, name: str, snap_dir: Path) -> None:
        """差分バックアップを作成"""
        self._reject_blocked_incremental(name, snap_dir)
        # 設定を読めない間は記録の一覧で積む (記録と同じなら今の一覧と同じ)
        excludes = self._excludes_for(snap_dir, self.volumes)

        # 前の中断で置き終えなかった差分の組を先に揃える。揃えずに古い snar から控えると、
        # 置いた差分の分を重ねて含み、ディレクトリの改名を復元で 2 度当てて失敗する
        self._complete_pending_incremental(name, snap_dir)
        # 前の中断の残りは、snar の有無の判定より前に消す (#466 決定 4)
        self._discard_incremental_temps(snap_dir)

        snar_file = snap_dir / SNAR_FILE
        if not snar_file.exists():
            # snarファイルがなければフルバックアップにフォールバック
            logger.info("snarファイルが見つかりません、フルバックアップに切り替えます")
            self._create_full(name, snap_dir)
            return

        # 差分番号を決定
        existing = sorted(snap_dir.glob(INCR_ARCHIVE_GLOB))
        next_num = len(existing) + 1
        incr_name = incr_archive_name(next_num)

        logger.info("差分バックアップを作成中: %s/%s", name, incr_name)

        # 世代の snar を tar に渡さず、写した仮の snar と仮の名前の差分へ控える。控えが
        # 失敗しても世代の本来の名前のファイルは 1 バイトも変わらない (#466 決定 1・3)
        try:
            shutil.copyfile(snar_file, snap_dir / SNAR_FILE_TMP)
            self._run_docker_tar(
                snap_dir, 'backup',
                self.checked_backup_command(self.backup_command(
                    INCR_ARCHIVE_TMP, self.volumes, excludes, snar=SNAR_FILE_TMP)),
            )
            self._install_incremental(snap_dir, next_num)
        except SnapshotError:
            self._discard_incremental_temps(snap_dir)
            raise
        except OSError as e:
            self._discard_incremental_temps(snap_dir)
            raise SnapshotError(f"世代 '{name}' に差分を作れませんでした: {e}") from e

        # meta.yml を更新
        self._record_incremental(snap_dir, incr_name, next_num)

    def _update_global_metadata(self, name: str, snap_dir: Path) -> None:
        """グローバルメタデータ(snapshot.yml)を更新"""
        meta = self._load_metadata()
        now = datetime.now().isoformat()

        snap_meta = self._load_snap_meta(snap_dir)

        # 既存エントリを探す
        found = False
        volumes = snap_meta.get('volumes') or self.snapshot_volumes(snap_dir)

        for snap in meta.get('snapshots', []):
            if snap['name'] == name:
                snap['updated_at'] = now
                snap['incremental_count'] = snap_meta.get('incremental_count', 0)
                snap['volumes'] = dict(volumes)
                found = True
                break

        if not found:
            meta.setdefault('snapshots', []).append({
                'name': name,
                'created_at': now,
                'updated_at': now,
                'incremental_count': snap_meta.get('incremental_count', 0),
                'volumes': dict(volumes),
            })

        self._save_metadata(meta)

    def _load_metadata(self) -> dict:
        """グローバルメタデータを読み込む"""
        if self._metadata_path.exists():
            with open(self._metadata_path) as f:
                meta = yaml.safe_load(f) or {}
            for snap in meta.get('snapshots') or []:
                if isinstance(snap, dict):
                    self._normalize_created_at(snap)
            return meta
        return {'max_generations': DEFAULT_MAX_GENERATIONS, 'snapshots': []}

    @staticmethod
    def _normalize_created_at(entry: dict) -> None:
        """エントリの ``created_at`` を文字列にそろえる。

        手で書いた ``snapshot.yml`` の引用符なしの日時は YAML が ``datetime`` /
        ``date`` で返すため ISO 形式の文字列にし、ほかの文字列でない値は ``str()``
        にする。無い・``null`` のときはそのまま残す。
        """
        created = entry.get('created_at')
        if created is None or isinstance(created, str):
            return
        if isinstance(created, date):  # datetime も date の派生
            entry['created_at'] = created.isoformat()
        else:
            entry['created_at'] = str(created)

    def _save_metadata(self, meta: dict) -> None:
        """グローバルメタデータを保存する"""
        _dump_yaml(self._metadata_path, meta)

    def snapshot_volumes(self, snap_dir: Path) -> dict:
        """スナップショットの対象ボリュームを、そのメタデータから解決する。

        新しいメタデータは ``volumes`` (サブディレクトリ名 → ボリューム名) を持つ。
        持たない旧スナップショットは共通ボリューム 1 本をルートへ直接マウントする
        レイアウトなので、サブディレクトリ名を空文字にした 1 件として返す。

        **値は検証してから返す。** ここで返した内容はマウント先として
        ``docker run -v <値>:/target/<キー>`` に、キーは
        :meth:`clear_command` が組み立てる ``bash -c`` の消去コマンドに入る。
        ``meta.yml`` は編集できるうえスナップショットは環境をまたいで持ち込めるため、
        絶対パスを値に書けば任意のホストディレクトリを bind mount して**復元前に
        中身を消せて**しまう。キーは既知のマウント名だけ、値は Docker の named
        volume として通る名前だけを許す。

        Raises:
            SnapshotError: メタデータの対象ボリュームが不正な場合
        """
        meta = self._load_snap_meta(snap_dir)
        volumes = meta.get('volumes')
        if isinstance(volumes, dict) and volumes:
            return self._validate_volumes(volumes, snap_dir)
        return self._validate_volumes(
            {'': meta.get('volume', HOME_UBUNTU_VOLUME)}, snap_dir)

    @staticmethod
    def _validate_volumes(volumes: dict, snap_dir: Path) -> dict:
        """メタデータ由来の対象ボリュームを検証する (不正なら SnapshotError)。

        **devbase が作るボリュームだけ**を許す。named volume の形をしていれば
        通す、では足りない: 同じ Docker 上の無関係なボリューム名 (``mysql_data``
        など) を書けば、復元前の消去でその中身を失わせられる。

        - 共通側 (``''`` / ``ai``) は ``devbase_home_ubuntu`` に限る
        - グループ側 (``group``) は ``devbase_home_<group>`` の形で、``<group>``
          がアカウントグループ名として妥当なものに限る
        """
        meta_path = snap_dir / SNAP_META_FILE

        def reject(reason: str) -> None:
            raise SnapshotError(
                f"スナップショットのメタデータが不正です ({meta_path}): {reason}")

        for sub, name in volumes.items():
            if sub not in _ALLOWED_MOUNTS:
                reject(f"未知のマウント名 '{sub}'。"
                       f"使えるのは "
                       f"{', '.join(repr(m) for m in sorted(_ALLOWED_MOUNTS))} です")
            if not isinstance(name, str):
                reject(f"'{sub}' のボリューム名が文字列ではありません: {name!r}")

            if sub in ('', SHARED_MOUNT):
                SnapshotManager._reject_invalid_shared(name, reject)
            else:
                SnapshotManager._reject_invalid_group(name, reject)

        return dict(volumes)

    @staticmethod
    def _reject_invalid_shared(name: str, reject) -> None:
        """共通側 (``''`` / ``ai``) のボリューム名が ``devbase_home_ubuntu`` でなければ拒否する。"""
        if name != HOME_UBUNTU_VOLUME:
            reject(f"共通ボリュームに使えるのは {HOME_UBUNTU_VOLUME} だけです"
                   f" (指定: {name!r})")

    @staticmethod
    def _reject_invalid_group(name: str, reject) -> None:
        """グループ側のボリューム名が ``devbase_home_<group>`` の妥当な形でなければ拒否する。"""
        if not name.startswith(SHARED_VOLUME_PREFIX):
            reject(f"グループボリュームは {SHARED_VOLUME_PREFIX}<group> の形で"
                   f"なければなりません (指定: {name!r})")
        if name == LEGACY_GROUP_VOLUME:
            # 旧既定のボリュームの系列 (#315 決定 8)。ロールバックの経路として一覧・
            # 復元 (元のボリュームへだけ)・コピー・削除・ローテーションを許す。
            # default は予約語で検証を通らないため、名前を明示して許す
            return
        group = name[len(SHARED_VOLUME_PREFIX):]
        try:
            # 正規化した結果が元の名前と**一致**することまで見る。
            # 検証は前後空白を落とした名前に正規化するので、通るかどうかだけでは
            # `devbase_home_  globex  ` を弾けない。
            # 実際にマウントされるのは正規化前の生の名前である。
            if get_group_volume(group) != name:
                reject(f"グループボリューム {name!r} は正規化された名前では"
                       f"ありません (期待: {get_group_volume(group)!r})")
        except DevbaseError as e:
            reject(f"グループボリューム {name!r} のグループ名が不正です: {e}")

    def _load_snap_meta(self, snap_dir: Path) -> dict:
        """個別スナップショットのmeta.ymlを読み込む"""
        meta_path = snap_dir / SNAP_META_FILE
        if meta_path.exists():
            with open(meta_path) as f:
                return yaml.safe_load(f) or {}
        return {}

    def _save_snap_meta(self, snap_dir: Path, meta: dict) -> None:
        """個別スナップショットのmeta.ymlを保存する"""
        _dump_yaml(snap_dir / SNAP_META_FILE, meta)
