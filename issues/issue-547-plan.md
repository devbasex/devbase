# #547: tmux の中へ DISPLAY を引き継がない

受け入れ条件のハッシュ値: #547=fad15d080ded

## 関連リンク

- 要求仕様: [issue-547-requirements.md](./issue-547-requirements.md)。受け入れ条件は番号で指す
- 設計書: [issue-547-design.md](./issue-547-design.md)（詳細設計は「どこを変えるか」に畳んだ）
- モード: `standard`（conductor の判定。base イメージの既定を変え、利用者に見える振る舞いが変わる）

## 修正対象

| ファイル | 変える中身 |
| --- | --- |
| `containers/base/tmux.conf` | 末尾に、`DISPLAY` を引き継がない理由（#547）のコメントと 2 行（`set -g 'update-environment[0]' DEVBASE_NO_DISPLAY`・`set-environment -gu DISPLAY`）を足す。コメントに、先頭が `DISPLAY` であることを前提にしていることと、[0] を消さずに置き換える理由（利用者が `set -ga` で足した変数を読み直しで消さないため）と、戻し方を書く |
| `tests/containers/test_tmux_conf.py` | テスト設計の受け入れ条件 1・3・5 の行のテストを足す。tmux の起動は既存の専用ソケットの形に倣う |
| `containers/base/Dockerfile` | `/etc/tmux.conf` の `COPY` の後に、設定を読まない tmux の `update-environment` の [0] が `DISPLAY` でなければビルドを止める `RUN` を足す（設計書の決定 2 の代償） |
| `docs/user/container-operations.md` | 「tmux（ターミナル）の既定設定」の表に `update-environment` と全体の環境の行を足し、「個人設定で上書きする」に戻し方の 1 行と、既にあるペインは古いままになる注意を書く |
| `CHANGELOG.md` | `[Unreleased]` に、tmux の中へ `DISPLAY` を引き継がなくなったことと、戻し方を書く |

## タスク分解

### Task 1: tmux の中へ DISPLAY を引き継がない

- **対象ファイル:** `tests/containers/test_tmux_conf.py`、`containers/base/tmux.conf`、`containers/base/Dockerfile`
- **変更内容:** 設計書のテスト設計の受け入れ条件 1・3（ペインに `DISPLAY` が入らない・ほかの変数はこれまでどおりコピーされる・読み直しで壊れない・読み直しで利用者が足した変数が消えない）のテストを先に足し、今の `tmux.conf` で落ちることを確かめる。続けて `tmux.conf` に 2 行とコメントを足して通す（設計書の決定 1・2）。最後に、base のイメージを建てるときに、設定を読まない tmux の `update-environment` の [0] が `DISPLAY` でなければビルドを止める `RUN` を `Dockerfile` に足す（設計書の決定 2 の代償。base の tmux が上がって先頭が変わったときに気づくため）
- **満たす受け入れ条件:** 1・3・4（4 は既存の `test_tmux_conf.py` がそのまま通ることで確かめる）
- **進め方:** 失敗するテスト（再現のテスト。今は落ちる）→ 2 行を足す最小の実装 → 整理

### Task 2: 個人設定での戻し方を縛り、利用者に知らせる

- **対象ファイル:** `tests/containers/test_tmux_conf.py`、`docs/user/container-operations.md`、`CHANGELOG.md`
- **変更内容:** 利用者の設定に `set -ga update-environment DISPLAY` を足すと、`DISPLAY=:1` の端末から作ったセッションのペインに `DISPLAY=:1` が入るテストを足す。利用者向けの文書に既定の変化と戻し方を、`CHANGELOG.md` の `[Unreleased]` に変化と戻し方を書く（設計書の決定 3）
- **満たす受け入れ条件:** 5
- **進め方:** テストを先に足す。Task 1 の実装の後なので、テストは足した時点で通ることがある。そのときは、`/etc/tmux.conf` 側で戻し方を潰す形（設定を後から上書きするフックなど）に一時的に変えて落ちることを確かめてから戻す。文書の変更はテスト駆動を適用しない（振る舞いが無い）

## レビューの単位

| 単位 | 含むタスク | 満たす受け入れ条件 | 見込みの差分の行数 | 実行順 | 先に要る単位 | マージの順 | 実際の行数 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| tmux の DISPLAY | Task 1・2 | 547:1・547:3・547:4・547:5 | 196 | 1 | 無し | 1 |  |

単位の外: #547:2（リリース後、リリース後テスト）

## 並列と直列

| 実行順 | この実行順の単位 | 並列に流れる単位（依存が無く、触るファイルが重ならない） | 直列に残す依存と理由 |
| --- | --- | --- | --- |
| 1 | tmux の DISPLAY | tmux の DISPLAY: 無し | 無し |

## リファクタリングの時機

| 時機 | 対象 | 理由 |
| --- | --- | --- |
| 実装の前（準備のリファクタリング） | しない | 触るファイルは 5 つで、`tmux.conf` は 59 行、`test_tmux_conf.py` は 331 行。既存のテストの起動の形（専用ソケット）がそのまま使える |
| 実装の中 | 各タスクで行う | `tdd-cycle` のリファクタリングのステップ |
| スプリントの終わり（cross-refactoring） | しない | 単位は 1 つで、単位をまたぐ重複が無い |

## リスクと対処

| リスク | 対処 |
| --- | --- |
| CI の tmux（Ubuntu のランナーのパッケージ）と base の tmux（ubuntu:26.04）で `update-environment` の既定が違う | テストは期待値を書き下さず、走らせた tmux の既定（設定を読まない tmux の値）の先頭を `DEVBASE_NO_DISPLAY` に置き換えた並びと比べる（設計書の決定 2） |
| 将来の tmux で既定の先頭が `DISPLAY` でなくなり、別の変数（たとえば `KRB5CCNAME`）を置き換えて黙って落とす | tmux の版は CI のランナーと base で別々に上がるので、2 か所で確かめる。CI のランナーの tmux は、受け入れ条件 3 のテストで、設定を読まない tmux の既定の [0] が `DISPLAY` であることを確かめる。base の tmux は、イメージを建てるときに同じことを確かめ、`DISPLAY` でなければビルドを止める（Task 1 の `Dockerfile` の変更。設計書の決定 2 の代償） |
| base の tmux での実効値を CI では確かめられない | 実装の担当は base を建て直してから、建てた base の中で `tmux -f /etc/tmux.conf` の実効値を確かめる（`devbase up` は打たない。AGENTS.md の落とし穴）。建てられなければ「判断が要る」で返す |

## 切り戻し手順

- `containers/base/tmux.conf` の 2 行を消す revert 1 つで戻せる。データの移行は無い。利用者の手元は、base を建て直してコンテナを作り直すと戻る

## 完了の定義

- [ ] 受け入れ条件 1・3・4・5 をすべて満たし、条件ごとに `tests/containers/test_tmux_conf.py` のテストが対応している
- [ ] `env -u DEVBASE_ROOT uv run --locked pytest tests/ -q`・`uvx ruff check --select=E9,F63,F7,F82 lib`・`python3 .github/scripts/proper_term_check.py` が exit=0
- [ ] 受け入れ条件 2 はリリース後テストで確かめる（「単位の外」の行）
