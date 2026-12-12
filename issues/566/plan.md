# base イメージ: Redmine の CLI を固定した版で入れ、ログインの設定を作り直しても残すの実装計画（#566）

受け入れ条件のハッシュ値: #566=2555e1ca9a5a

## 関連リンク

- 要求仕様: [requirements.md](requirements.md)
- 設計書: [design.md](design.md)（詳細設計は設計書の「どこを変えるか」に畳んである）
- モード: `standard`（base イメージに入れる道具を足し、利用者のコンテナの中身と起動の段を変える）

## 修正対象

設計書の「どこを変えるか」の表のとおり。関数ごとの変える前と後は、設計書の同じ表にある。

| ファイル | 変える中身 |
| --- | --- |
| `containers/base/Dockerfile` | `bao` を入れる RUN の直後に `ENV REDMINE_NO_UPDATE_CHECK=1` と、`redmine` を入れる RUN を 1 つ足す。版と CPU ごとの sha256 は RUN の中の変数に固定し、checksums と固定した値の両方で確かめてから本体だけを展開する |
| `containers/base/entrypoint.sh` | `DEVBASE_GROUP_SETTINGS`・`DEVBASE_FILE_ENTRIES` に `.redmine-cli.yaml` を足し、一覧 `DEVBASE_REDMINE_CONFIG_ENTRIES` を新設する |
| `containers/base/entrypoint.sh` の `devbase_home_entry_is_kept`（新設） | ホームに symlink でない同じ名前のものがあれば、起動のログに 1 行出して 0 を返す |
| `containers/base/entrypoint.sh` の `devbase_ensure_entry` | 新しく作った `.redmine-cli.yaml` の実体に `profiles: {}` を書く |
| `containers/base/entrypoint.sh` の `devbase_apply_ai_settings` | `.redmine-cli.yaml` について、ホームのものを残すときは張らずに次へ進む |
| `tests/containers/test_base_dockerfile_redmine.py`（新設） | 設計書の「テスト設計」の 3〜7・10・13 を Dockerfile の文言で縛る |
| `tests/containers/test_entrypoint_ai_settings.py` | グループのエントリの並びに `.redmine-cli.yaml` を足し、「テスト設計」の 8・9 の振る舞いのテストを足す |
| `docs/user/container-operations.md` | グループの表の行、ホームのものを残す扱い、設定ファイルに保存した秘密（API キー・パスワード・カスタム HTTP ヘッダーの値・MCP サーバの認証トークン）がスナップショットに入ること、作り直しで失われる設定と保存先の確かめ方、base の Redmine の CLI の説明を書く |
| `CHANGELOG.md` | `[Unreleased]` の `### Added` に 1 項目を書く。作り直しで失われる設定と保存先の確かめ方も、この項目に含める |

## タスク分解

分け方と順番の理由: 機能追加なので、最初に今の振る舞いを縛る退行テストを置く。この変更で起動の段に「ホームのものを残す」例外が入るが、例外は `.redmine-cli.yaml` だけに当てる決まりである（設計書の決定 2）。例外がほかのエントリへ広がっていないことを、変える前のコードで通るテストで先に固める。Dockerfile（T2）と entrypoint（T3）は触るファイルもテストも重ならず、どちらを先にしてもよい。T3 は T1 と同じテストのファイルを触るので T1 の後にする。文書（T4）は、T2・T3 で確かめた振る舞いを書くので最後に置く。

### Task 1: ほかのグループのエントリはホームのものを消して張る、という今の振る舞いを縛る

- **対象ファイル:** `tests/containers/test_entrypoint_ai_settings.py`
- **変更内容:** 今はホームの「ディレクトリ」を置き換えるテスト（`.gemini`）だけがある。ホームに通常のファイルの `.claude.json` を置いてリンクの段を走らせると、ファイルが消えてグループのボリュームへの symlink になることを縛るテストを足す。T3 で残す例外を足した後も、ほかのエントリが今のとおり張られることを確かめるためである。修正対象の表と同じファイルで、テストを 1 つ足すだけである
- **満たす受け入れ条件:** 566:12
- **進め方:** テストを書き、変える前の entrypoint で通ることを確かめる（退行テストなので最初から通る）

### Task 2: base に Redmine の CLI を固定した版で入れる

- **対象ファイル:** `containers/base/Dockerfile`、`tests/containers/test_base_dockerfile_redmine.py`
- **変更内容:** 設計書の「どこを変えるか」の Dockerfile の行と、新設するテストの行のとおり。テストは `tests/containers/dockerfile_parse.py` の `parse`・`run_blocks` で、`REDMINE_CLI_VERSION=` を含む RUN を読む
- **満たす受け入れ条件:** 566:1・566:2・566:3・566:4・566:5・566:6・566:7・566:10・566:13
- **進め方:** 先に `test_base_dockerfile_redmine.py` を書き、今の Dockerfile で落ちることを確かめてから RUN と ENV を足して通す。整理のステップで、`test_base_dockerfile_bao.py` と同じ形の検査（CPU の選択・照合が展開より前）を共通にするかを見る。条件 1・2・6 の実際のビルドは、要求の「検証手段」の手動確認（マージ前）で見る。base は非対話の担当では建てられない（AGENTS.md の落とし穴）ので、担当は建てずに文言のテストまでで止め、ビルドの確認を残したことを報告に書く

### Task 3: ログインの設定をグループのボリュームへ張り、ホームのものは残す

- **対象ファイル:** `containers/base/entrypoint.sh`（一覧の 3 つ、`devbase_home_entry_is_kept`・`devbase_ensure_entry`・`devbase_apply_ai_settings`）、`tests/containers/test_entrypoint_ai_settings.py`
- **変更内容:** 設計書の「どこを変えるか」の entrypoint の 4 行と、テストの行のとおり。今のテスト `test_existing_real_directory_in_home_is_replaced`（`.gemini`）と T1 のテストは変えない
- **満たす受け入れ条件:** 566:8・566:9
- **進め方:** 先にテストを書く。グループのエントリの並びに `.redmine-cli.yaml` を足すテスト、リンクの先と中身 `profiles: {}`、共通のボリュームに実体が無いこと、ホームの通常のファイルとディレクトリが残りログに 1 行出ること、ホームの symlink は張り直すこと、2 回走らせても実体の中身が残ること。条件 9 の引き継ぎの対象は、設定ファイルの実際の保存先がグループのボリュームにある構成だけである。ホームに残した設定をグループのボリュームへ取り込む処理は作らない。落ちることを確かめてから entrypoint を直して通す。条件 9 のテスト用の Redmine での手動確認は、要求の「検証手段」のとおり人の承認を得てから行うので、担当は行わない。`devbase up` も打たない（AGENTS.md の落とし穴）

### Task 4: 利用者向けの文書と CHANGELOG を書く

- **対象ファイル:** `docs/user/container-operations.md`、`CHANGELOG.md`
- **変更内容:** 設計書の「どこを変えるか」の 2 行のとおり。反映の手順より前に、`readlink -f ~/.redmine-cli.yaml` で設定の保存先を確かめる案内と、引き継がれない設定があることを書く。設定を控える手順は書かない（要求の対象範囲の「含まない」）。反映の手順は「base を建て直します。php などの派生イメージを使っている場合は、そのイメージも建て直します。その後、コンテナを作り直します」と書く（base だけを建て直しても、派生イメージのコンテナには `redmine` が入らないため）
- **満たす受け入れ条件:** 566:11
- **進め方:** 文書だけの変更なのでテストを書かない。文書のレビューと `python3 .github/scripts/proper_term_check.py` で確かめる

## レビューの単位

分け方の理由: 見込みの差分は 380 行で、1 単位の目安（400 行）に収まる。4 つのタスクは 1 つの道具を入れる変更の段階で、文書（T4）は T2・T3 の振る舞いを書くので、切り離すと単独では文書と実装が食い違う。1 つの課題を 1 つの単位にする。行数は `git diff --shortstat <ベース>...HEAD -- . ':(exclude,glob)issues/[0-9]*/**'` で数え、工程が書く `issues/566/` の文書は数えない。

| 単位 | 含むタスク | 満たす受け入れ条件 | 見込みの差分の行数 | 実行順 | 先に要る単位 | マージの順 | 実際の行数 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Redmine の CLI | Task 1・2・3・4 | 566:1・566:2・566:3・566:4・566:5・566:6・566:7・566:8・566:9・566:10・566:11・566:12・566:13 | 380 | 1 | 無し | 1 |  |

## 並列と直列

| 実行順 | この実行順の単位 | 並列に流れる単位（依存が無く、触るファイルが重ならない） | 直列に残す依存と理由 |
| --- | --- | --- | --- |
| 1 | Redmine の CLI | Redmine の CLI: 無し | 無し |

## リファクタリングの時機

| 時機 | 対象 | 理由 |
| --- | --- | --- |
| 実装の前（準備のリファクタリング） | しない | `entrypoint.sh` は 1356 行だが、触るのは 4 タスク中 1 つ（T3）で、関数を 1 つ足し 2 つの分岐を足すだけである。`Dockerfile` は 318 行で 1 つ（T2）、テストの `test_entrypoint_ai_settings.py` は 502 行で 2 つ（T1・T3）が触る。entrypoint のリンクの段は同じファイルのテスト 33 件が覆い、`tests/containers/` の 14 ファイルが entrypoint を読む |
| 実装の中 | 各タスクで行う | `tdd-cycle` のリファクタリングのステップ |
| スプリントの終わり（cross-refactoring） | しない | 単位が 1 つで、単位をまたぐ重複が無い。`bao` と `redmine` の Dockerfile のテストに出る同じ形の検査は、T2 の整理のステップで見る |

## リスクと対処

| リスク | 対処 |
| --- | --- |
| 設計承認ゲートで、版 v2.20.3 か固定した sha256（P1）が退けられる | 代わりの版を承認に出す前に、その版で次を確かめる。この設計は v2.20.3 の振る舞いに依存しているためである。<br>(a) 配布物の形式: Linux の amd64・arm64 の tar.gz と checksums のファイルの名前、tar.gz の最上位に `redmine` があること（決定 1）。<br>(b) 設定の読み書き（条件 8・9）: 既定の設定ファイルが `~/.redmine-cli.yaml` であること、`profiles: {}` をプロファイル 0 件として読むこと、symlink の先を解いて置き換え、リンクを残すこと、最後のプロファイルを消したときの扱い（決定 2）。<br>(c) キーリングの扱い（条件 9）: `REDMINE_NO_KEYRING=1` で資格情報を設定ファイルに保存すること。<br>承認に出す前の (a)〜(d) の確認では、Redmine が認証に受け付ける API キーを発行も使用もしない。テスト用の API キーの発行と使用は、要求の「境界」が設計承認ゲートの承認（共通原則 C1）を要するとしているためである。(c) はその版の CLI のソースを読むか、実在しない API キーを受け取る模擬サーバーへ `REDMINE_NO_KEYRING=1` を付けてログインし、設定ファイルにそのキーが保存されることで確かめる。条件 9 の手動確認の手順（テスト用の Redmine でテスト専用の API キーを発行して認証する確認）は、承認の前の確認には使わない。実際に認証できるキーを使う確認は、設計承認ゲートで承認を得た後に、条件 9 の手動確認として行う。<br>(d) 更新の案内（条件 10）: `REDMINE_NO_UPDATE_CHECK=1` で更新の確認を止めること（決定 3）。<br>どれかが v2.20.3 と変わる場合は、設計書の決定 1〜3 とタスク T1〜T4 を見直してから承認に出す。どれも変わらない場合に限り、版と値を次のように差し替える。<br>版と CPU ごとの sha256 は複数の文書が参照するので、承認された版と値を次のすべてに反映する。<br>(1) 要求の前提 1（条件 1 が参照する版）と、版に結びつく前提 2・「今の利用者への影響と互換」・非機能の条件の大きさ。要求は「変更の途中で要求が変わったとき」の形で、変更の事実を残して直す。<br>(2) 設計書の決定 1 の値、「テスト設計」の条件 1 と 13 の期待値、「テスト設計」の条件 3・I1 の期待値（`REDMINE_CLI_VERSION=2.20.3` の代入と、版の数字がほかに出ないこと）、「どこを変えるか」の Dockerfile と CHANGELOG の行、「人へ残す判断」の版、「外部の調査」の LIB1。<br>(3) 手動確認（マージ前）で `redmine --version` に期待する版。<br>(4) T2 の RUN の値とテストの値、T4 が CHANGELOG と操作ガイドに書く版。T2 の Dockerfile とテストは、どちらも承認された同じ版を使う。<br>代わりの版と値が承認されるまでは T2 を保留し、人へ返す。T4 も版を書けないので、T2 と同じく保留する。(a)〜(d) が変わらない場合、T1・T3 の範囲は変わらない |
| 非対話の担当は base を建てられず、条件 1・2・6 の実際のビルドを確かめられない | 担当は文言のテストまでで止め、建てていないことを報告に書く。ビルドの確認は、対話できるセッションでマージ前に行う（要求の「検証手段」） |
| `CHANGELOG.md` の `[Unreleased]` が並行する Pull Request とぶつかる | 両側の記入を残して解く（AGENTS.md） |

## 完了の定義

- [ ] 受け入れ条件（1〜13）をすべて満たし、条件ごとに確かめ方と結果が対応している。条件 1・2・4（arm64）・6・9 は要求の「検証手段」の手動確認（マージ前）の結果で示す
- [ ] `env -u DEVBASE_ROOT uv run --locked pytest tests/ -q`・`uvx ruff check --select=E9,F63,F7,F82 lib`・`python3 .github/scripts/proper_term_check.py` が通り、CI の ShellCheck が通る
