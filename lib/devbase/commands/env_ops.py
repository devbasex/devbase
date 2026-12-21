"""受信者の更新と、端末上に残る平文の点検

``devbase env rekey`` は誰が機密を復号できるかを変え、``devbase env doctor`` は
「暗号化したつもりで平文が残っていないか」を点検する (plan35 §6)。

暗号化は「平文がどこにも残っていないこと」で初めて意味を持つ。移行の途中で
取り残されたバックアップや、除外設定の穴は黙って残り続けるため、点検する手段を
用意して繰り返し確認できるようにする。
"""

from __future__ import annotations

import stat
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

from devbase.env import agekeys, io_common
from devbase.env.rollback import Rollback
from devbase.env.secret_store import (
    MODE_AGE,
    SecretRef,
    SecretStore,
)
from devbase.env.store import safe_input
from devbase.errors import DevbaseError
from devbase.log import get_logger
from devbase.utils import names

logger = get_logger(__name__)


class EnvOpsError(DevbaseError):
    """受信者更新 / 点検の操作エラー"""


# ---------------------------------------------------------------------------
# rekey
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Ciphertext:
    """再暗号化の対象 1 件 (表示名と age 暗号文のパス)

    機密の参照に当たるものは ``ref`` を持ち、復号は ``AgeBackend.load_bytes`` を通す。
    ブートストラップとキャッシュは参照を持たないため、暗号文を直接復号する。
    """

    label: str
    path: Path
    ref: Optional[SecretRef] = None


def _encrypted_refs(devbase_root: Path, store: SecretStore) -> List[SecretRef]:
    """暗号化済みの参照をすべて集める (backend の選択に関わらずファイルの存在で見る)"""
    refs: List[SecretRef] = []
    if store.age.exists(SecretRef.for_global()):
        refs.append(SecretRef.for_global())
    for name in store.project_names():
        ref = SecretRef.for_project(name)
        if store.age.exists(ref):
            refs.append(ref)
    return refs


def _encrypted_paths(devbase_root: Path, store: SecretStore) -> List[Ciphertext]:
    """手元にある age 暗号文をすべて集める。

    機密の参照に加えて、ブートストラップ機密とサーバ backend のキャッシュも含める
    (PLAN51 決定 8)。``backend: openbao`` のときもこれらは age 暗号文として手元に
    残り、受信者を入れ替える手段は ``rekey`` 以外に無いため。
    """
    from devbase.env import bootstrap as _bootstrap
    from devbase.env import cache as _cache

    items = [Ciphertext(ref.label(), store.age.path(ref), ref)
             for ref in _encrypted_refs(devbase_root, store)]
    if _bootstrap.exists(devbase_root):
        items.append(Ciphertext('ブートストラップ機密', _bootstrap.path(devbase_root)))
    for path in _cache.cached_files(devbase_root):
        rel = path.relative_to(_cache.cache_dir(devbase_root))
        items.append(Ciphertext(f'キャッシュ {rel}', path))
    return items


def _own_public_key() -> Optional[str]:
    """自分の公開鍵 (専用鍵が無ければ ``None``)"""
    if not agekeys.key_file_path().exists():
        return None
    try:
        return agekeys.read_public_key()
    except DevbaseError:
        return None


def _updated_recipients(current: Sequence[str],
                        add: Sequence[str] = (),
                        remove: Sequence[str] = ()) -> List[str]:
    """既存の受信者リストに追加・削除を適用して新しいリストを返す"""
    from devbase.env import cipher as _cipher

    updated = list(current)
    for spec in add:
        spec = spec.strip()
        if not spec:
            continue
        _cipher.validate_recipient(spec)
        if spec not in updated:
            updated.append(spec)

    missing = [spec for spec in remove if spec.strip() not in updated]
    if missing:
        raise EnvOpsError(f"受信者リストに無いため削除できません: {', '.join(missing)}")
    for spec in remove:
        updated = [r for r in updated if r != spec.strip()]

    if not updated:
        raise EnvOpsError(
            "受信者を全員削除すると、以後の機密を誰も復号できなくなります。"
            "少なくとも 1 人は残してください")

    return updated


def cmd_env_rekey(devbase_root: Path, *,
                  add: Sequence[str] = (),
                  remove: Sequence[str] = (),
                  dry_run: bool = False,
                  assume_yes: bool = False) -> int:
    """受信者を追加・削除し、暗号化済みの機密を新しい受信者宛に暗号化し直す"""
    root = Path(devbase_root)
    store = SecretStore(root)

    try:
        current = agekeys.load_recipients(root)
    except DevbaseError as e:
        logger.error("%s", e)
        return 1

    own = _own_public_key()
    if not current:
        # 受信者リストが無い状態は「自分の鍵だけが受信者」という意味なので、
        # そこから始める。リストを作らずに追加だけすると、自分が受信者から
        # 外れて自分の機密を復号できなくなる。
        if own is None:
            logger.error(
                "受信者リストも devbase 専用鍵もありません。"
                "先に `devbase env keygen` を実行してください")
            return 1
        current = [own]

    try:
        updated = _updated_recipients(current, add, remove)
    except DevbaseError as e:
        logger.error("%s", e)
        return 1

    if updated == current:
        print("受信者に変更はありません")
        return 0

    targets = _encrypted_paths(root, store)

    _print_rekey_plan(current, updated, targets, own)

    if dry_run:
        print("\n(--dry-run のため変更していません)")
        return 0

    if not assume_yes and safe_input("続行しますか? (yes と入力): ") != 'yes':
        print("中止しました")
        return 1

    # 受信者リストの更新と全暗号文の差し替えは、**片方だけ済んだ状態を残さない**
    # 単一のまとまりとして扱う。中途半端に終わると旧受信者宛と新受信者宛の暗号文が
    # 混在し、しかも自分の鍵を外す操作だと残った旧暗号文をもう復号できないため、
    # `devbase env rekey` の再実行でも復旧できなくなる。
    #
    # env_migrate と同じ考え方で **破壊的な操作をできるだけ後ろへ寄せ**、実行した
    # 操作ごとに取り消し手続きを積む (Rollback)。失うものが無い準備 (復号・暗号化)
    # を先に全件済ませてからディスクへ触るので、途中で失敗しても巻き戻しは
    # 「控えたバイト列を書き戻す」だけで済む。
    rollback = Rollback()
    try:
        # 1. 全件を復号し、旧暗号文の生バイト列も控える (ディスクは触らない)
        # 2. 新しい受信者宛の暗号文を全件用意する (ここもまだ触らない)
        # 3. 受信者リストを更新する
        # 4. 各暗号文を差し替える
        prepared = _prepare_reencryption(root, store, targets, updated)
        _replace_recipients(root, updated, rollback)
        _replace_ciphertexts(prepared, rollback)
    except (DevbaseError, OSError) as e:
        logger.error("受信者の更新を中止し、変更を巻き戻します: %s", e)
        rollback.unwind()
        return 1

    print(f"\n=== 完了 === (受信者 {len(updated)} 名 / 機密 {len(targets)} 件)")
    return 0


def _print_rekey_plan(current: Sequence[str], updated: Sequence[str],
                      targets: Sequence[Ciphertext], own: Optional[str]) -> None:
    """受信者の差分、再暗号化する機密の一覧、自分の鍵が外れるときの警告を出す"""
    print("\n=== 受信者の変更 ===")
    for spec in updated:
        mark = '+' if spec not in current else ' '
        print(f"  {mark} {spec}")
    for spec in current:
        if spec not in updated:
            print(f"  - {spec}")

    print(f"\n再暗号化する機密: {len(targets)} 件")
    for item in targets:
        print(f"  {item.label:<24} {item.path}")

    if own is not None and own not in updated:
        print("\n⚠ 自分の公開鍵が受信者から外れています。"
              "再暗号化後、この端末では機密を復号できなくなります。")


def _prepare_reencryption(root: Path, store: SecretStore,
                          targets: Sequence[Ciphertext],
                          updated: Sequence[str],
                          ) -> List[Tuple[Ciphertext, bytes, bytes]]:
    """全件を復号し、新しい受信者宛の暗号文を用意する (ディスクは触らない)。

    Returns:
        ``(対象, 旧暗号文の生バイト列, 新受信者宛の暗号文)`` の並び

    旧暗号文は再暗号化ではなく **生バイト列のまま** 控える。巻き戻しで元の
    ファイルへ 1 バイト違わず戻せるようにするため (age は暗号化のたびに異なる
    出力になるので、作り直したものでは「元に戻した」と言い切れない)。

    ここで失敗しても、受信者リストも暗号文もまだ 1 つも書き換えていない。
    """
    from devbase.env import cipher as _cipher

    rewritten = SecretStore(root, recipients=list(updated))
    prepared: List[Tuple[Ciphertext, bytes, bytes]] = []
    for item in targets:
        try:
            old_blob = item.path.read_bytes()
        except OSError as e:
            raise EnvOpsError(f"暗号文を読み込めませんでした ({item.path}): {e}") from e
        try:
            if item.ref is not None:
                plain = store.age.load_bytes(item.ref)
            else:
                plain = _cipher.decrypt(old_blob, identities=store.age.identities())
        except (DevbaseError, _cipher.CipherError) as e:
            raise EnvOpsError(f"{item.label}を復号できませんでした ({item.path}): {e}") from e
        try:
            new_blob = rewritten.age.encrypt_bytes(plain)
        except DevbaseError as e:
            raise EnvOpsError(
                f"{item.label}を新しい受信者宛に暗号化できませんでした: {e}") from e
        prepared.append((item, old_blob, new_blob))
    return prepared


def _write_blob(path: Path, blob: bytes) -> None:
    """暗号文 / 受信者リストを atomic に差し替える。

    書き込みを 1 箇所に集約しておくと、巻き戻し側も同じ経路を通るので
    「戻したつもりで別の書き方をしていた」というずれが起きない。
    """
    io_common.write_secure_bytes_atomic(path, blob)


def _replace_recipients(root: Path, updated: Sequence[str],
                        rollback: Rollback) -> None:
    """受信者リストを差し替える (取り消し: 元の内容へ戻す / 元が無ければ削除)"""
    path = agekeys.recipients_file(root)
    try:
        before = path.read_bytes() if path.is_file() else None
    except OSError as e:
        raise EnvOpsError(f"受信者リストを読み込めませんでした ({path}): {e}") from e

    try:
        agekeys.save_recipients(root, list(updated))
    except OSError as e:
        raise EnvOpsError(f"受信者リストを更新できませんでした ({path}): {e}") from e

    if before is None:
        # 元々リストが無かった場合は「作る前」= 存在しない状態へ戻す。
        rollback.push(f"作成した受信者リスト {path} を削除する",
                      lambda p=path: p.unlink())
    else:
        rollback.push(f"受信者リスト {path} を元の内容へ戻す",
                      lambda p=path, b=before: _write_blob(p, b))


def _replace_ciphertexts(prepared: Sequence[Tuple[Ciphertext, bytes, bytes]],
                         rollback: Rollback) -> None:
    """用意済みの暗号文でファイルを差し替える (取り消し: 旧バイト列を書き戻す)"""
    for item, old_blob, new_blob in prepared:
        path = item.path
        try:
            _write_blob(path, new_blob)
        except OSError as e:
            raise EnvOpsError(
                f"{item.label}の再暗号化に失敗しました ({path}): {e}") from e
        rollback.push(f"{item.label}の暗号文 {path} を元の内容へ戻す",
                      lambda p=path, b=old_blob: _write_blob(p, b))
        logger.info("%s を再暗号化しました", item.label)


# ---------------------------------------------------------------------------
# doctor
# ---------------------------------------------------------------------------

@dataclass
class Finding:
    """点検で見つかった問題"""

    level: str           # 'error' | 'warning'
    title: str
    detail: str = ''
    hint: str = ''


@dataclass
class Report:
    findings: List[Finding] = field(default_factory=list)
    checked: List[str] = field(default_factory=list)

    def add(self, level: str, title: str, detail: str = '', hint: str = '') -> None:
        self.findings.append(Finding(level, title, detail, hint))

    @property
    def errors(self) -> List[Finding]:
        return [f for f in self.findings if f.level == 'error']


#: 平文が残りやすい場所。移行や過去のバックアップで取り残される。
_PLAINTEXT_GLOBS = (
    '.env.bak*',
    '.env.backup*',
    '.env.orig',
    '.env.save',
)

#: 除外できているかを Git に確かめてもらう代表パス (``DEVBASE_ROOT`` からの相対)。
#: パターンの書き方ではなく「このパスが実際に除外されるか」で見る。
_IGNORE_PROBE_PATHS = (
    # 共通の平文
    '.env',
    # 日時付きの控え。実際に未追跡のまま検出された名前をそのまま使う
    '.env.bak-20260807172231',
    # 暗号文の保存先
    'secrets/global.env.age',
    'secrets/projects/sample.env.age',
    # ``secrets/*.age`` のように配下の一部だけを除外していると漏れる位置
    'secrets/leftover.env',
    # backend の設定・ブートストラップ機密・キャッシュ (PLAN51)
    'secrets/backend.yml',
    'secrets/bootstrap.env.age',
    'secrets/cache/team/global.env.age',
)

#: ``projects/`` が空のときに使うプロジェクト名。``projects/<name>/.env`` が
#: 除外されるかは実在のプロジェクトが無くても確かめたい。
_SAMPLE_PROJECT_NAME = 'sample'

#: 一覧を報告に載せる上限。プロジェクト数だけ並ぶと読めなくなる。
_MAX_LISTED = 10


def _mode_of(path: Path) -> Optional[int]:
    try:
        return stat.S_IMODE(path.stat().st_mode)
    except OSError:
        return None


def _check_key(report: Report) -> None:
    key_file = agekeys.key_file_path()
    report.checked.append(f"鍵ファイル: {key_file}")
    if not key_file.exists():
        report.add('warning', '暗号化に使う鍵がありません',
                   f'{key_file} が存在しません',
                   '`devbase env keygen` で生成してください')
        return

    mode = _mode_of(key_file)
    if mode is not None and mode & 0o077:
        report.add('error', '鍵ファイルが他ユーザーから読めます',
                   f'{key_file} (mode {mode:04o})',
                   f'chmod 600 {key_file}')

    dir_mode = _mode_of(key_file.parent)
    if dir_mode is not None and dir_mode & 0o077:
        report.add('warning', '鍵の置き場が他ユーザーからアクセスできます',
                   f'{key_file.parent} (mode {dir_mode:04o})',
                   f'chmod 700 {key_file.parent}')


def _check_conflicts(root: Path, store: SecretStore, report: Report) -> None:
    """暗号化ファイルと平文が同時に存在していないか"""
    refs = [SecretRef.for_global()]
    refs.extend(SecretRef.for_project(p.name)
                for p in names.project_dirs(root / 'projects'))

    for ref in refs:
        if store.age.exists(ref) and store.plaintext.exists(ref):
            report.add('error', f'{ref.label()}の機密が暗号化・平文の両方にあります',
                       f'暗号化: {store.age.path(ref)}\n'
                       f'    平文:   {store.plaintext.path(ref)}',
                       'どちらが正しいか確認し、不要な方を削除してください')


def _check_leftovers(root: Path, store: SecretStore, report: Report) -> None:
    """移行で取り残された平文を探す"""
    encrypted = store.age.exists(SecretRef.for_global()) or bool(store.project_names())
    _check_backup_leftovers(root, encrypted, report)
    _check_stale_plaintext(root, report)


def _check_backup_leftovers(root: Path, encrypted: bool, report: Report) -> None:
    """移行・取り込みの退避先に残った平文を探す"""
    backups = root / 'backups'
    for name, label in (('env-encrypt', '暗号化への移行時に退避した平文'),
                        ('env-import', '取り込み時に退避した設定')):
        base = backups / name
        if not base.is_dir():
            continue
        found = [p for p in sorted(base.rglob('*')) if p.is_file()]
        plain = [p for p in found if p.suffix != '.age']
        if plain and (encrypted or name == 'env-encrypt'):
            report.add('warning', f'{label}が残っています',
                       '\n    '.join(str(p) for p in plain[:_MAX_LISTED])
                       + (f'\n    ... 他 {len(plain) - _MAX_LISTED} 件'
                          if len(plain) > _MAX_LISTED else ''),
                       f'内容を確認したうえで削除してください: rm -rf {base}')


def _check_stale_plaintext(root: Path, report: Report) -> None:
    """平文の控えファイル (``.env.bak*`` など) を探す"""
    stale: List[Path] = []
    for pattern in _PLAINTEXT_GLOBS:
        stale.extend(sorted(root.glob(pattern)))
        projects_dir = root / 'projects'
        if projects_dir.is_dir():
            stale.extend(sorted(projects_dir.glob(f'*/{pattern}')))
    if stale:
        report.add('warning', '平文の控えファイルが残っています',
                   '\n    '.join(str(p) for p in stale),
                   '不要なら削除してください')


def _git_check_ignore(root: Path, rel_path: str) -> Optional[bool]:
    """``rel_path`` が Git の除外設定で無視されるか (判定できなければ ``None``)。

    ``.gitignore`` の解釈は Git の実装が正であり、独自に真似ると必ず食い違う。
    たとえば Git は行頭の ``#`` だけをコメントとして扱うので ``.env # 機密`` は
    「``.env # 機密`` というパターン」であって ``.env`` を除外しないし、後ろに
    ``!.env`` があれば再包含されて除外は取り消される。文字列を自前で正規化して
    「除外できている」と誤って判定すると平文の誤コミットに直結するため、判定は
    Git 自身に任せる。

    - ``--no-index``: まだ存在しないパスや、すでに追跡済みのパスであっても
      除外設定だけで評価させる (追跡済みだと既定では何も報告されない)
    - 作業ディレクトリは ``DEVBASE_ROOT``。除外設定は評価するパスの位置で
      決まるため、必ず点検対象のリポジトリの中で実行する
    - 終了コード 0 = 除外される / 1 = 除外されない / それ以外 (128 など) は
      git が無い・Git リポジトリでないといった「判定できない」状態
    """
    try:
        proc = subprocess.run(
            ['git', 'check-ignore', '--no-index', '-q', '--', rel_path],
            cwd=str(root),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    except (OSError, ValueError):
        # git が入っていない / 実行できない。例外で点検全体を落とさない。
        return None
    if proc.returncode == 0:
        return True
    if proc.returncode == 1:
        return False
    return None


def _repo_root_of(path: Path) -> Optional[Path]:
    """``path`` を管理している Git リポジトリの最上位を返す。

    Git 管理下でない、または git を実行できない場合は ``None``。
    """
    try:
        proc = subprocess.run(
            ['git', 'rev-parse', '--show-toplevel'],
            cwd=str(path),
            capture_output=True,
            text=True,
            check=False,
        )
    except (OSError, ValueError):
        return None
    if proc.returncode != 0:
        return None
    top = proc.stdout.strip()
    if not top:
        return None
    return Path(top).resolve()


def _probe_location(root: Path, rel: str) -> Optional[Tuple[Path, str]]:
    """点検対象を「実際にそれを管理するリポジトリ」と、その中の相対パスへ翻訳する。

    ``projects/<name>`` はプラグイン経由で別リポジトリへのシンボリックリンクに
    なっていることがある。この状態で ``DEVBASE_ROOT`` を作業ディレクトリにして
    ``git check-ignore -- projects/<name>/.env`` を実行すると、Git は
    ``fatal: pathspec ... is beyond a symbolic link`` と言って 128 で終わる。
    リンク先の実体を管理しているのは別のリポジトリであり、その平文を除外できて
    いるかは**そちらの** ``.gitignore`` が決めるためで、これは Git の正しい挙動。

    そこで、リンクを解いた実体の位置から所属リポジトリを引き直し、そのリポジトリ
    からの相対パスで判定する。判定先を移すだけで、問うている内容は変わらない
    (「この平文はコミットされうるか」)。

    点検対象は実在しないパス (``.env.bak-20260807172231`` など) も含むため、
    実体の解決は「実在する直近の親」まで遡って行う。

    Returns:
        ``(リポジトリの最上位, その中での相対パス)``。所属リポジトリを特定でき
        なければ ``None``
    """
    target = root / rel

    anchor = target.parent
    while not anchor.exists() and anchor != anchor.parent:
        anchor = anchor.parent
    rest = target.relative_to(anchor)

    try:
        real_target = anchor.resolve() / rest
    except OSError:
        return None

    repo = _repo_root_of(real_target.parent if real_target.parent.exists()
                         else anchor.resolve())
    if repo is None:
        return None
    try:
        return repo, str(real_target.relative_to(repo))
    except ValueError:
        # リポジトリの外を指している (想定外の配置)。判定できないものとして扱う
        return None


def _grouped_probe_paths(root: Path, store: Optional[SecretStore]) -> List[str]:
    """グループ別の置き場で足す代表パス (対象のグループの控えとキャッシュ。PLAN56 決定 13)。

    対象のグループは実行時のプロジェクトの宣言。プロジェクトの外では既定のグループが無い
    ため (#315)、宣言済みのプロジェクトのグループそれぞれで組む。
    ``version: 1`` とファイル backend では足さない (点検の結果を変えない)。設定を読めない
    ときは ``_check_backend`` が報告するため、ここでは足さずに進む。
    """
    from devbase.env import cache as _cache
    from devbase.env import groups as _groups
    from devbase.env import runtime as _runtime
    from devbase.env.sources import sources_path

    if store is None:
        return []
    try:
        if not store.grouped:
            return []
        project = _runtime.current_project_name(root)
        targets = ([store.ref_group(project)] if project is not None
                   else _groups.declared_groups(root))
    except DevbaseError:
        return []
    paths: List[str] = []
    for group in targets:
        cache_entry = _cache.entry_path(root, SecretRef.for_global(group=group),
                                        store.config.openbao)
        paths += [sources_path(root, store.storage_group(group)).name,
                  cache_entry.relative_to(root).as_posix()]
    return list(dict.fromkeys(paths))


def _ignore_probe_paths(root: Path, store: Optional[SecretStore] = None) -> List[str]:
    """除外されているか確かめる代表パスを組み立てる"""
    paths = list(_IGNORE_PROBE_PATHS) + _grouped_probe_paths(root, store)

    # プロジェクトごとの平文。実在するものがあればその名前で確かめるほうが、
    # 報告をそのまま直す手がかりにできる。
    project_names = [p.name for p in names.project_dirs(root / 'projects')]
    paths.extend(f'projects/{name}/.env'
                 for name in project_names or [_SAMPLE_PROJECT_NAME])
    return paths


def _check_gitignore(root: Path, report: Report, store: Optional[SecretStore] = None) -> None:
    """平文が置かれうるパスが実際に除外されるかを Git に確かめてもらう"""
    path = root / '.gitignore'
    report.checked.append(f"除外設定: {path} (git check-ignore で確認)")

    exposed: List[str] = []
    unknown: List[str] = []
    for rel in _ignore_probe_paths(root, store):
        location = _probe_location(root, rel)
        ignored = None if location is None else _git_check_ignore(*location)
        if ignored is None:
            # 「確認できなかった」と「問題なし」を混同しない。ここで独自の
            # 文字列判定へ落とすと、Git と食い違う判定が復活してしまう。
            #
            # ただし 1 件でも確かめられなかったからといって残りを諦めない。
            # 打ち切ると、確かめられるはずのパスの漏れまで見逃す。
            unknown.append(rel)
            continue
        if not ignored:
            repo, rel_in_repo = location
            # 別リポジトリ (シンボリックリンク先) の平文は、そちらの .gitignore を
            # 直すことになる。報告にも実際の位置を添える
            exposed.append(rel if repo == root.resolve()
                           else f'{rel} → {repo}/{rel_in_repo}')

    if exposed:
        report.add('error', '除外設定から漏れているパスがあります',
                   '除外されない: ' + '\n    '.join(exposed),
                   f'{path} へ `.env` / `.env.bak*` / `secrets/` などを追記し、'
                   '`git check-ignore -v <パス>` で除外されることを確かめてください')

    if unknown:
        shown = unknown[:_MAX_LISTED]
        detail = 'Git に判定させられませんでした: ' + '\n    '.join(shown)
        if len(unknown) > len(shown):
            detail += f'\n    ... 他 {len(unknown) - len(shown)} 件'
        report.add('warning', '除外設定を確認できませんでした',
                   detail + '\n    (git が無い、または対象が Git 管理下にありません)',
                   'Git 管理下で `git check-ignore -v .env secrets/global.env.age` '
                   'を実行し、除外されることを確かめてください')


def _check_file_mode(report: Report, path: Path, *, what: str, is_dir: bool = False) -> None:
    mode = _mode_of(path)
    if mode is None or not mode & 0o077:
        return
    want = '700' if is_dir else '600'
    report.add('error', f'{what}が他ユーザーから読めます',
               f'{path} (mode {mode:04o})', f'chmod {want} {path}')


def _check_backend(root: Path, report: Report) -> None:
    """backend の設定・ブートストラップ機密・キャッシュを点検する (PLAN51)"""
    from devbase.env import backend_config as _bc
    from devbase.env import bootstrap as _bootstrap
    from devbase.env import cache as _cache

    config_path = _bc.config_path(root)
    if not config_path.is_file():
        return
    report.checked.append(f"backend 設定: {config_path}")
    _check_file_mode(report, config_path, what='backend の設定')
    try:
        config = _bc.load(root)
    except _bc.BackendConfigError as e:
        report.add('error', 'backend の設定を読めません', str(e),
                   f'{config_path} を直すか、`devbase env backend use <name>` で書き直してください')
        return

    bootstrap_path = _bootstrap.path(root)
    if bootstrap_path.exists():
        _check_file_mode(report, bootstrap_path, what='ブートストラップ機密')
    if config.backend == _bc.BACKEND_OPENBAO:
        try:
            creds = _bootstrap.load(root)
        except DevbaseError as e:
            report.add('error', 'ブートストラップ機密を読めません', str(e),
                       '`devbase env backend use openbao --role-id ID '
                       '--secret-id-stdin` で入れ直してください')
        else:
            if creds is None:
                report.add('error', 'OpenBao の接続資格情報がありません',
                           f'{bootstrap_path} が無く、{_bootstrap.ROLE_ID_KEY} / '
                           f'{_bootstrap.SECRET_ID_KEY} を読めません',
                           '`devbase env backend use openbao --role-id ID '
                           '--secret-id-stdin` で設定してください')

    cache_dir = _cache.cache_dir(root)
    if cache_dir.is_dir():
        _check_file_mode(report, cache_dir, what='キャッシュの置き場', is_dir=True)
        for sub in sorted(p for p in cache_dir.rglob('*') if p.is_dir()):
            _check_file_mode(report, sub, what='キャッシュの置き場', is_dir=True)
        for path in _cache.cached_files(root):
            _check_file_mode(report, path, what='キャッシュ')
        if not config.cache_enabled and _cache.cached_files(root):
            report.add('warning', 'キャッシュが無効なのに控えが残っています',
                       '\n    '.join(str(p) for p in _cache.cached_files(root)[:_MAX_LISTED]),
                       '次の `devbase up` で消えます。消えなければ手で削除してください')


def cmd_env_doctor(devbase_root: Path) -> int:
    """端末上に残る平文と設定の穴を点検する"""
    root = Path(devbase_root)
    store = SecretStore(root)
    report = Report()

    _check_key(report)
    _check_backend(root, report)
    _check_conflicts(root, store, report)
    _check_leftovers(root, store, report)
    _check_gitignore(root, report, store)

    print("\n=== devbase env doctor ===")
    for line in report.checked:
        print(f"  確認: {line}")

    if not report.findings:
        print("\n問題は見つかりませんでした")
        return 0

    print()
    for finding in report.findings:
        marker = '✗' if finding.level == 'error' else '!'
        print(f"{marker} {finding.title}")
        if finding.detail:
            print(f"    {finding.detail}")
        if finding.hint:
            print(f"    → {finding.hint}")

    errors = len(report.errors)
    warnings = len(report.findings) - errors
    print(f"\n問題 {errors} 件 / 注意 {warnings} 件")
    # 問題があれば非ゼロで返す。定期実行して気付ける形にするため。
    return 1 if report.findings else 0
