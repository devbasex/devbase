"""env export/import バンドル (tar.gz + manifest.yml) の構築・展開"""

from __future__ import annotations

import gzip
import hashlib
import io
import re
import tarfile
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Dict, List, Optional, Sequence, Tuple

import yaml

from devbase.errors import DevbaseError
from devbase.log import get_logger
from devbase.utils import names

try:
    from devbase import __version__ as _DEVBASE_VERSION
except ImportError:
    _DEVBASE_VERSION = "unknown"

logger = get_logger(__name__)

MANIFEST_NAME = "manifest.yml"
SUPPORTED_MANIFEST_VERSION = 1

# import/export 共通の project 名 validator。
# 詳細仕様は `_import_merge._PROJECT_ENV_RE` の docstring を参照:
#   - 先頭文字: 英数字 / `_`  (`.` 始まりは `./` / `../` 等の特殊セグメント拒否のため)
#   - 2文字目以降: 英数字 / `_` / `-` / `.`
#   - `.` / `..` / 空文字 / 空白 / `/` を含む値は弾く
# import 側 (`_import_merge.filter_members`) で `MergeError` にする一方、
# export 側 (`make_entries_from_disk`) でも同じ validator を使い、
# round-trip できない bundle を export しないようにする (PR #13 codex round 5 指摘)。
# 末尾は `\Z` で閉じる (`$` は最後の改行の前でも一致し、`foo\n` を通すため)。
PROJECT_NAME_PATTERN_BODY = r'[A-Za-z0-9_][A-Za-z0-9_.\-]*'
_VALID_PROJECT_NAME_RE = re.compile(r'^' + PROJECT_NAME_PATTERN_BODY + r'\Z')


def is_valid_project_name(name: str) -> bool:
    """bundle arcname (`env/projects/<name>/.env`) に使える project 名かを判定する"""
    return bool(_VALID_PROJECT_NAME_RE.match(name))


class BundleError(DevbaseError):
    """バンドル構築・展開エラー"""


@dataclass(frozen=True)
class BundleEntry:
    """バンドル内ファイル 1 件"""
    arcname: str       # tar 内パス (例: 'env/global.env')
    origin: str        # 元ファイルの DEVBASE_ROOT 相対表記 (例: '$DEVBASE_ROOT/.env')
    data: bytes


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _local_now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec='seconds')


def build_manifest(entries: Sequence[BundleEntry],
                   devbase_version: str = _DEVBASE_VERSION,
                   created_at: Optional[str] = None) -> Dict:
    """manifest.yml の dict 表現を生成する"""
    return {
        'version': SUPPORTED_MANIFEST_VERSION,
        'created_at': created_at or _local_now_iso(),
        'devbase_version': devbase_version,
        'files': [
            {'path': e.arcname, 'sha256': _sha256(e.data), 'origin': e.origin}
            for e in entries
        ],
    }


def pack(entries: Sequence[BundleEntry],
         devbase_version: str = _DEVBASE_VERSION,
         created_at: Optional[str] = None) -> bytes:
    """エントリ群を manifest.yml 付きの tar.gz バイト列にまとめる"""
    manifest = build_manifest(entries, devbase_version=devbase_version,
                              created_at=created_at)
    manifest_bytes = yaml.safe_dump(manifest, sort_keys=False,
                                    allow_unicode=True).encode('utf-8')

    buf = io.BytesIO()
    # 再現性を確保:
    #   - tarfile の mode='w:gz' は gzip ヘッダに現在時刻を埋め込むため出力が
    #     非決定的になる。gzip.GzipFile を mtime=0 で明示的に作成し、その上に
    #     tarfile を mode='w' で書き出すことで完全に決定的なバイト列にする。
    #   - PAX_FORMAT を指定して各エントリの mtime=0 等のメタも安定させる。
    with gzip.GzipFile(fileobj=buf, mode='wb', mtime=0) as gz:
        with tarfile.open(fileobj=gz, mode='w', format=tarfile.PAX_FORMAT) as tf:
            _add_member(tf, MANIFEST_NAME, manifest_bytes)
            for entry in entries:
                _add_member(tf, entry.arcname, entry.data)
    return buf.getvalue()


def _add_member(tf: tarfile.TarFile, arcname: str, data: bytes) -> None:
    info = tarfile.TarInfo(name=arcname)
    info.size = len(data)
    info.mtime = 0
    info.mode = 0o600
    tf.addfile(info, io.BytesIO(data))


def unpack(blob: bytes) -> Tuple[Dict, Dict[str, bytes]]:
    """tar.gz バイト列から (manifest, {arcname: bytes}) を取り出す

    sha256 / version の検証も行う。
    """
    buf = io.BytesIO(blob)
    try:
        tf = tarfile.open(fileobj=buf, mode='r:gz')
    except tarfile.TarError as e:
        raise BundleError(f"tar.gz の読み込みに失敗しました: {e}") from e
    except OSError as e:
        raise BundleError(f"tar.gz の読み込みに失敗しました: {e}") from e

    members: Dict[str, bytes] = {}
    try:
        with tf:
            for info in tf.getmembers():
                if not info.isfile():
                    continue
                if info.name.startswith('/') or '..' in info.name.split('/'):
                    raise BundleError(f"不正なパスを含んでいます: {info.name}")
                if info.name in members:
                    raise BundleError(f"重複エントリを検出しました: {info.name}")
                f = tf.extractfile(info)
                if f is None:
                    continue
                members[info.name] = f.read()
    except BundleError:
        raise
    except tarfile.TarError as e:
        raise BundleError(f"tar の展開に失敗しました: {e}") from e
    except OSError as e:
        raise BundleError(f"tar の展開に失敗しました: {e}") from e

    manifest_bytes = members.pop(MANIFEST_NAME, None)
    if manifest_bytes is None:
        raise BundleError(f"{MANIFEST_NAME} がバンドルに含まれていません")

    try:
        manifest = yaml.safe_load(manifest_bytes) or {}
    except yaml.YAMLError as e:
        raise BundleError(f"{MANIFEST_NAME} のパースに失敗しました: {e}") from e

    _validate_manifest(manifest, members)
    return manifest, members


def _validate_manifest(manifest: Dict, members: Dict[str, bytes]) -> None:
    if not isinstance(manifest, dict):
        raise BundleError(
            f"{MANIFEST_NAME} の top-level が mapping ではありません "
            f"(type={type(manifest).__name__})"
        )
    version = manifest.get('version')
    if not isinstance(version, int):
        raise BundleError("manifest.version が不正です")
    if version > SUPPORTED_MANIFEST_VERSION:
        raise BundleError(
            f"manifest.version={version} はこの devbase ではサポートされていません "
            f"(対応最大={SUPPORTED_MANIFEST_VERSION})。devbase 本体を更新してください"
        )

    files = manifest.get('files') or []
    if not isinstance(files, list):
        raise BundleError("manifest.files が list ではありません")

    manifest_paths: set = set()
    for entry in files:
        manifest_paths.add(_validate_file_entry(entry, members, manifest_paths))

    # tar 内のファイルセットと manifest のファイルセットの完全一致を検証する。
    # manifest に記載のないファイルが tar に混入していても検知できるようにする
    # (バンドル内未知ファイルの混入はセキュリティ・整合性リスクのため拒否)。
    unknown = sorted(set(members) - manifest_paths)
    if unknown:
        raise BundleError(
            "manifest に記載のないファイルがバンドルに含まれています: "
            + ", ".join(unknown)
        )


def _validate_file_entry(entry, members: Dict[str, bytes], seen: set) -> str:
    """manifest.files の 1 要素を検証し、その path を返す。``seen`` は検証済みの path"""
    if not isinstance(entry, dict):
        raise BundleError(f"manifest.files の要素が dict ではありません: {type(entry).__name__}")
    path = entry.get('path')
    expected = entry.get('sha256')
    if not isinstance(path, str) or not path:
        raise BundleError(f"manifest.files の path が不正です: {path!r}")
    if path in seen:
        # 重複 path は origin/metadata の解釈が曖昧になるため拒否する
        raise BundleError(f"manifest.files に同じ path が重複しています: {path}")
    if not isinstance(expected, str) or len(expected) != 64 or not all(
        c in '0123456789abcdef' for c in expected.lower()
    ):
        raise BundleError(
            f"manifest.files の sha256 が不正です (path={path}): "
            f"64文字の16進文字列が必要です"
        )
    expected = expected.lower()
    if path not in members:
        raise BundleError(f"manifest に記載されたファイルが見つかりません: {path}")
    actual = _sha256(members[path])
    if expected != actual:
        raise BundleError(
            f"sha256 が一致しません (path={path}, expected={expected[:12]}..., "
            f"actual={actual[:12]}...)"
        )
    return path


def _origin(path, devbase_root) -> str:
    """保存先を ``$DEVBASE_ROOT`` 相対の表記へ直す (manifest の可読性のため)"""
    from pathlib import Path

    try:
        return f'$DEVBASE_ROOT/{Path(path).relative_to(devbase_root)}'
    except ValueError:
        return str(path)


def _collect_global(store, devbase_root, group: Optional[str] = None) -> List[BundleEntry]:
    """``$DEVBASE_ROOT/.env`` を秘密ストア越しに 1 件 (無ければ 0 件) 集める。

    ``group`` はグループ別の置き場 (PLAN56) で対象のグループ。
    """
    from devbase.env.secret_store import SecretRef

    global_ref = SecretRef.for_global(group=group)
    if not store.exists(global_ref):
        return []
    return [BundleEntry(
        arcname='env/global.env',
        origin=_origin(store.path(global_ref), devbase_root),
        data=store.load_bytes(global_ref),
    )]


def _collect_metadata(devbase_root, storage_group: Optional[str] = None) -> List[BundleEntry]:
    """``$DEVBASE_ROOT/.env.sources.yml`` を 1 件 (無ければ 0 件) 集める。

    グループ別の置き場では対象のグループの控え (``.env.sources.<g>.yml``) を集める
    (PLAN56 決定 13)。バンドルの中の名前は変えない。
    """
    from devbase.env.sources import sources_path

    sources_yml = sources_path(devbase_root, storage_group)
    if not sources_yml.is_file():
        return []
    return [BundleEntry(
        arcname='env/sources.yml',
        origin=f'$DEVBASE_ROOT/{sources_yml.name}',
        data=sources_yml.read_bytes(),
    )]


def _should_skip_project(name: str, proj_dir,
                         included: Optional[set], excluded: set) -> bool:
    """include/exclude 指定と project 名の妥当性から、export 対象外なら True"""
    if name in excluded:
        return True
    if included is not None and name not in included:
        return True
    # import 側で `_PROJECT_ENV_RE` により制限されている project 名と同じ
    # validator で fail-fast する。空白や先頭 `.` などを含むディレクトリを
    # そのまま arcname にすると export は成功しても後続の import が
    # `未対応の arcname` で失敗し、round-trip できない bundle が生成される
    # (PR #13 codex round 5 指摘)。明示エラーではなく "警告 + スキップ" 方針:
    #   - レビュー指摘の選択肢が「明示エラー or skip with warning」だったこと
    #   - 一時ディレクトリや leftover (e.g. `.git`, `.DS_Store` でも `.` 始まりで弾かれる)
    #     が混在しても valid な project だけは export を成功させたいユースケース
    # のため後者を採用。include_projects で明示指定された名前が invalid な
    # ときも warning のみで落とすことで、暗黙的に round-trip 不能なバンドル
    # を作らないようにする。
    if not is_valid_project_name(name):
        logger.warning(
            "project '%s' は bundle に含められない名前 (空白 / 先頭 `.` / `/` 等) "
            "のためスキップします: %s",
            name, proj_dir,
        )
        return True
    return False


def _collect_projects(store, devbase_root,
                      included: Optional[set], excluded: set,
                      group: Optional[str] = None) -> List[BundleEntry]:
    """``$DEVBASE_ROOT/projects/<name>/.env`` を名前順に集める。

    グループ別の置き場では、対象のグループ ``group`` と同じ置き場のプロジェクトだけを集め、
    外したプロジェクトの名前とグループを標準エラーへ出す (PLAN56 決定 12)。外したプロジェクトの
    参照へは要求を出さない。
    """
    from devbase.env.secret_store import SecretRef

    projects_dir = devbase_root / 'projects'
    if not projects_dir.is_dir():
        return []

    entries: List[BundleEntry] = []
    other_groups: List[str] = []
    # `.` 始まりはプロジェクトとして数えないので、書庫の名前の検査 (_should_skip_project) より
    # 前に黙って外す (#276)。書庫の名前の規則 (is_valid_project_name) はその後に効く
    candidates = [p for p in names.project_dirs(projects_dir)
                  if not _should_skip_project(p.name, p, included, excluded)]
    if store.grouped:
        # 宣言の無いプロジェクトが 1 つでもあれば、一部だけを書き出さずに止める (#315 I11)
        from devbase.env import groups as _groups

        _groups.require_declared(devbase_root, [p.name for p in candidates])
    for proj_dir in candidates:
        name = proj_dir.name
        project_group = store.ref_group(name)
        if not store.same_storage_group(project_group, group):
            other_groups.append(f"{name} ({store.config.openbao.display_group(project_group)})")
            continue
        project_ref = SecretRef.for_project(name, group=project_group)
        if store.exists(project_ref):
            entries.append(BundleEntry(
                arcname=f'env/projects/{name}/.env',
                origin=_origin(store.path(project_ref), devbase_root),
                data=store.load_bytes(project_ref),
            ))
    if other_groups:
        logger.warning("グループ %s と違う置き場のプロジェクトは export しません: %s",
                       store.config.openbao.display_group(group), ', '.join(other_groups))
    return entries


def make_entries_from_disk(devbase_root,
                           include_global: bool = True,
                           include_metadata: bool = True,
                           include_projects: Optional[Sequence[str]] = None,
                           exclude_projects: Sequence[str] = (),
                           group: Optional[str] = None) -> List[BundleEntry]:
    """DEVBASE_ROOT 配下から export 対象を収集して BundleEntry のリストを返す

    Args:
        devbase_root: Path
        include_global: True なら $DEVBASE_ROOT/.env を含める
        include_metadata: True なら $DEVBASE_ROOT/.env.sources.yml を含める
        include_projects: 指定があればこのプロジェクト名のみを対象
        exclude_projects: 除外するプロジェクト名
        group: 対象のグループ (``--group``)。グループ別の置き場で省けば実行時のプロジェクトの
            宣言で、プロジェクトの外なら ``GroupRequiredError`` (#315)
    """
    from pathlib import Path

    from devbase.env import runtime as _runtime
    from devbase.env.secret_store import SecretStore

    devbase_root = Path(devbase_root)

    # 保存先は秘密ストアに聞く。暗号化済みの機密でも export できるようにするため、
    # ファイルパスを直接読まずに復号後のバイト列を受け取る。バンドル自体は age で
    # 暗号化されるので、ここで平文に戻しても保存時の平文は生まれない。
    store = SecretStore(devbase_root)
    # 対象のグループ (PLAN56)。グループ別の置き場でなければ None で、参照は今と同じ
    if group is None:
        group = store.ref_group(_runtime.current_project_name(devbase_root))

    entries: List[BundleEntry] = []
    if include_global:
        entries.extend(_collect_global(store, devbase_root, group))
    if include_metadata:
        entries.extend(_collect_metadata(devbase_root, store.storage_group(group)))
    entries.extend(_collect_projects(
        store, devbase_root,
        included=set(include_projects) if include_projects else None,
        excluded=set(exclude_projects),
        group=group,
    ))
    return entries
