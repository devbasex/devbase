# #552: ssh の設定の配布（`SSH_CONFIG_BASE64`）

受け入れ条件のハッシュ値: #552=f1fc84dbec36

## 関連リンク

- 要求仕様: [issue-552-requirements.md](./issue-552-requirements.md)。受け入れ条件は番号で指す
- 設計書: [issue-552-design.md](./issue-552-design.md)、詳細設計書 [issue-552-design-detail.md](./issue-552-design-detail.md)
- モード: `standard`（conductor の判定。新しい入口と起動の処理を足す機能追加）

## 修正対象

| ファイル | 変える中身 |
| --- | --- |
| `lib/devbase/env/ssh_config.py`（新設） | `Host` の区画の取り出し・固定の AWS 環境・秘密鍵の拒否・値の組み立て |
| `lib/devbase/env/collectors/ssh.py`（新設） | `env init` / `sync` の取り込み |
| `lib/devbase/env/keys.py` | `SSH_CONFIG_BASE64` |
| `lib/devbase/commands/env.py` | `sync` が `ssh` の取り込みの選択を読む |
| `containers/base/entrypoint.sh` | `devbase_setup_ssh_config`・`devbase_ssh_install_file` |
| `tests/env/test_ssh_config.py`（新設）・`tests/containers/test_entrypoint_ssh_config.py`（新設） | 設計書のテスト設計の行 |
| `docs/user/environment-variables.md`・`CHANGELOG.md` | 利用者向けの説明と `[Unreleased]` |

## タスク分解

### Task 1: 値の組み立ての部品を作る
- **対象ファイル:** `lib/devbase/env/ssh_config.py`、`tests/env/test_ssh_config.py`
- **変更内容:** 詳細設計書「値の組み立て」の 6 関数
- **満たす受け入れ条件:** 7・8・9・12
- **進め方:** 関数ごとに、失敗するテスト → 通す最小実装 → 整理

### Task 2: 手元の設定から選んで値を置き場へ書く
- **対象ファイル:** `lib/devbase/env/keys.py`、`lib/devbase/env/collectors/ssh.py`、`lib/devbase/commands/env.py`
- **変更内容:** 詳細設計書「取り込み」。AWS の取り込みの `sync` の前例に揃える
- **満たす受け入れ条件:** 1
- **進め方:** 失敗するテスト → 最小実装 → 整理

### Task 3: コンテナの起動で値を復元する
- **対象ファイル:** `containers/base/entrypoint.sh`、`tests/containers/test_entrypoint_ssh_config.py`
- **変更内容:** 詳細設計書「復元」。呼び出しは AWS の復元（手順 4）の後ろ、リンクの段の前に置く。テストは `DEVBASE_ENTRYPOINT_LIB_ONLY=1` で関数を読み、置き先を一時のディレクトリへ向ける。`devbase up` は打たない
- **満たす受け入れ条件:** 2・3・4・5・6・7・8・10・11・12・13
- **進め方:** 失敗するテスト → 最小実装 → ShellCheck → 整理。base の建て直しは人が行う

### Task 4: 利用者向けの文書と変更履歴を書く
- **対象ファイル:** `docs/user/environment-variables.md`、`CHANGELOG.md`
- **変更内容:** 使い方（`env init` で選ぶ・固定の値・秘密鍵は配らない・base の建て直しが要る）と `[Unreleased]`
- **満たす受け入れ条件:** （無し。単位の外の行を持たない文書の確認）
- **進め方:** 文書のため、リンクと用語を `document-style` で確かめる

## レビューの単位

（`ndf plan units render` が作る）

| 単位 | 含むタスク | 満たす受け入れ条件 | 見込みの差分の行数 | 実行順 | 先に要る単位 | マージの順 | 実際の行数 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 値の組み立て | Task 1 | 552:7・552:8・552:9・552:12 | 300 | 1 | 無し | 1 |  |
| 取り込み | Task 2 | 552:1 | 160 | 2 | 値の組み立て（取り込みが値の組み立ての関数を呼ぶ） | 3 |  |
| 復元 | Task 3 | 552:2・552:3・552:4・552:5・552:6・552:7・552:8・552:10・552:11・552:12・552:13 | 420 | 1 | 無し | 2 |  |
| 文書 | Task 4 | 無し | 60 | 3 | 取り込み（文書が取り込みの使い方を書く）、復元（文書が復元の振る舞いを書く） | 4 |  |

## 並列と直列

（同上）

| 実行順 | この実行順の単位 | 並列に流れる単位（依存が無く、触るファイルが重ならない） | 直列に残す依存と理由 |
| --- | --- | --- | --- |
| 1 | 値の組み立て、復元 | 値の組み立て: 復元<br>復元: 値の組み立て、取り込み | 無し |
| 2 | 取り込み | 取り込み: 復元 | 値の組み立て → 取り込み: 取り込みが値の組み立ての関数を呼ぶ |
| 3 | 文書 | 文書: 無し | 取り込み → 文書: 文書が取り込みの使い方を書く<br>復元 → 文書: 文書が復元の振る舞いを書く |

## リファクタリングの時機

| 時機 | 対象 | 理由 |
| --- | --- | --- |
| 実装の前（準備のリファクタリング） | しない | 触る `entrypoint.sh` は 1034 行だが、足すのは独立した関数 2 つで、既存の関数の構造を変えない |
| 実装の中 | 各タスクで行う | `tdd-cycle` のリファクタリングのステップ |
| スプリントの終わり（cross-refactoring） | しない | 単位をまたぐ同じ形の処理が無い（Python 側と bash 側の規則は `unpack_check` のテストで揃える） |

## リスクと対処

| リスク | 対処 |
| --- | --- |
| Python 側（値を作る）と bash 側（復元）で、名前と秘密鍵の規則が食い違う | 同じ値を両側へ通すテスト（T1 の `unpack_check` と T3 の復元の往復） |
| `entrypoint.sh` の変更が base の建て直しまで実機に届かない | 実装の PR に、建て直しが要ることを書く。P3 の確認は人が行う |
| macOS の bash と Linux の道具の違い（`install`・`mountpoint`） | CI（Linux）の結果で確かめ、振る舞いが分かれる指定は明示する |

## 完了の定義

- [ ] 受け入れ条件 1〜13 をすべて満たし、条件ごとに検証手段と結果が対応している
