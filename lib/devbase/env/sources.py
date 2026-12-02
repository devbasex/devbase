"""認証情報ソースファイルの管理・ハッシュ比較"""

import hashlib
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

import yaml


def file_hash(path: Path) -> Optional[str]:
    """ファイルのSHA256ハッシュを返す"""
    if not path.exists():
        return None
    h = hashlib.sha256()
    h.update(path.read_bytes())
    return h.hexdigest()


def dir_hash(directory: Path, filenames: List[str]) -> Optional[str]:
    """ディレクトリ内の指定ファイルの結合ハッシュを返す"""
    h = hashlib.sha256()
    found = False
    for name in sorted(filenames):
        path = directory / name
        if path.exists():
            h.update(path.read_bytes())
            found = True
    return h.hexdigest() if found else None


#: 同期済みハッシュの控えのファイル名 (グループ別の置き場でない設定)
SOURCES_FILENAME = '.env.sources.yml'


def sources_path(devbase_root: Path, storage_group: Optional[str] = None) -> Path:
    """控えの位置。グループ別の置き場では置き場のグループごとに分ける (PLAN56 決定 13)。

    ``storage_group`` は読み替えた後の名前 (``SecretStore.storage_group``)。``None`` なら
    今の ``$DEVBASE_ROOT/.env.sources.yml``、あれば ``$DEVBASE_ROOT/.env.sources.<g>.yml``。
    グループ A の同期でハッシュを更新しても、グループ B の同期が変更を見落とさない。
    """
    name = f'.env.sources.{storage_group}.yml' if storage_group else SOURCES_FILENAME
    return Path(devbase_root) / name


class SourcesManager:
    """
    .env.sources.yml の管理。
    認証情報のソースファイルとハッシュを記録し、変更検出に使う。
    ``storage_group`` があれば、その置き場のグループの控え (:func:`sources_path`) を扱う。
    """

    def __init__(self, devbase_root: Path, storage_group: Optional[str] = None):
        self.devbase_root = devbase_root
        self.sources_path = sources_path(devbase_root, storage_group)
        self._data: Dict = {}
        self._loaded = False

    def load(self) -> Dict:
        if self.sources_path.exists():
            with open(self.sources_path, 'r', encoding='utf-8') as f:
                self._data = yaml.safe_load(f) or {}
        else:
            self._data = {}
        self._data.setdefault('sources', {})
        self._loaded = True
        return self._data

    def save(self) -> None:
        if not self._loaded:
            self.load()
        with open(self.sources_path, 'w', encoding='utf-8') as f:
            yaml.safe_dump(self._data, f, default_flow_style=False, allow_unicode=True)

    def _ensure_loaded(self):
        if not self._loaded:
            self.load()

    def get_source(self, name: str) -> Optional[Dict]:
        self._ensure_loaded()
        return self._data['sources'].get(name)

    def set_source(self, name: str, source_type: str, files: List[str],
                   env_key: str, current_hash: str, **extra) -> None:
        """ソース情報を設定・更新する"""
        self._ensure_loaded()
        self._data['sources'][name] = {
            'type': source_type,
            'files': files,
            'env_key': env_key,
            'hash': current_hash,
            'synced_at': datetime.now().isoformat(),
            **extra,
        }

    def set_gcp_source(self, profiles: Dict, active: str) -> None:
        """GCPのプロファイル情報を設定する"""
        self._ensure_loaded()
        self._data['sources']['gcp'] = {
            'type': 'named_profiles',
            'env_prefix': 'GCP_CREDENTIALS_BASE64',
            'active': active,
            'profiles': profiles,
            'synced_at': datetime.now().isoformat(),
        }

    def _current_hash(self, source_type: str, files: List[str],
                      source: Optional[Dict] = None) -> Optional[str]:
        """``source_type`` と ``files`` から現在のハッシュを求める (未対応・空なら ``None``)"""
        if source_type == 'aws_profiles':
            # 選んだ取り込み (#314 I7): 選んだ節とその連なりだけを切り出した中身のハッシュ。
            # 選んだプロファイルがファイルから消えていれば比べられない
            from devbase.env import aws_profiles
            payload = aws_profiles.build_from_home((source or {}).get('profiles') or [])
            if payload.unknown or not (source or {}).get('profiles'):
                return None
            return payload.digest()
        if source_type == 'ssh_blocks':
            # ssh の設定の取り込みの選択 (#552): 選んだ区画と同梱のスクリプトの中身のハッシュ
            from devbase.env.collectors import ssh
            return ssh.selection_digest(source or {})
        if source_type == 'tar_base64' and files:
            # ディレクトリ内の複数ファイル
            first_file = Path(files[0]).expanduser()
            directory = first_file.parent
            filenames = [Path(f).expanduser().name for f in files]
            return dir_hash(directory, filenames)
        elif source_type == 'file_base64' and files:
            return file_hash(Path(files[0]).expanduser())
        return None

    def check_changed(self, name: str) -> Optional[bool]:
        """
        ソースファイルが変更されたか確認する。
        Returns: True=変更あり, False=変更なし,
                 None=ハッシュか元のファイルが無く比べられない (控えに項目が無いときを含む)
        """
        self._ensure_loaded()
        source = self._data['sources'].get(name)
        if not source:
            return None

        old_hash = source.get('hash')
        if not old_hash:
            return None

        current = self._current_hash(source.get('type', ''), source.get('files', []), source)
        if current is None:
            return None

        return current != old_hash

    def check_gcp_changed(self) -> Dict[str, bool]:
        """GCPプロファイルごとの変更チェック"""
        self._ensure_loaded()
        gcp = self._data['sources'].get('gcp', {})
        profiles = gcp.get('profiles', {})
        result = {}
        for name, info in profiles.items():
            old_hash = info.get('hash')
            file_path = Path(info.get('file', '')).expanduser()
            if old_hash and file_path.exists():
                current = file_hash(file_path)
                result[name] = (current != old_hash) if current else False
            else:
                result[name] = False
        return result
