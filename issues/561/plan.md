# AI CLI の起動定義: 利用者やツールが置いた同じ名前の定義が効くようにするの実装計画（#561）

> この文書は設計時点の記録である。`claude` の起動定義は、PR #565（ https://github.com/devbasex/devbase/pull/565 ）で廃止した。現在の振る舞いは確定仕様 [ai-cli-alias-loading.md](../../docs/specifications/ai-cli-alias-loading.md) にある。

受け入れ条件のハッシュ値: #561=991e0a232829

## 関連リンク

- 要求仕様: [issue-561-requirements.md](requirements.md)
- 設計書: [issue-561-design.md](design.md)、詳細設計書: [issue-561-design-detail.md](design-detail.md)
- モード: `standard`（conductor の判定。base イメージに入るファイルと利用者の既定の振る舞いを変える）

## 修正対象

詳細設計書の「モジュールマップ」の表のとおり。

| ファイル | 変える中身 |
| --- | --- |
| `containers/base/ai-cli-aliases.sh` | alias 6 つを、関数 5 つ（`claudb`・`gemini`・`codex`・`kiro`・`agy`）にし、`claude` の定義を消す。置き場所のファイルが `unalias` で挙げた名前の関数は定義しない（設計書の決定 6）。頭のコメントを書き直す |
| `tests/containers/test_ai_cli_aliases.py` | 契約の表から `claude` を外し、「`$@` を含まない」の契約を外す。`claude` を定義しないこと・`command` で素の CLI を呼べること・初期の `settings.json` の行が変わらないことを足す |
| `tests/containers/test_shellrc_dir.py` | 置き場所の関数（2 つの書き方）が 6 つの名前で勝つこと、`unalias claude` の回避が誤りを出さないこと、置き場所が `unalias` で挙げた名前だけ関数が定義されないこと、`unset -f` で外れることを足す |
| `docs/specifications/ai-cli-alias-loading.md` | 起動定義が関数であること、`claude` を持たないこと、テスト観点 |
| `docs/specifications/shellrc-dir.md` | 優先の関係を関数と alias に分けて書き直す。テスト観点 |
| `docs/user/container-operations.md` | 2 つの表から `claude` を外し、確認を省く設定の書き方と起動定義の外し方を書く |
| `docs/comparison.md` | 217 行目の `claude` の記述を設定に従う形に直す |
| `CHANGELOG.md` | `[Unreleased]` に変わること・設定の書き方・回避のファイルを消してよいことを書く。5 つの名前では置き場所に `unalias <名前>` があると起動定義がその名前の関数を定義しないこと、新しく外すときは `unset -f <名前>` か同じ名前の関数を使うことも書く |

## タスク分解

分け方と順番の理由: 不具合なので、最初に今は落ちる再現のテスト（置き場所の関数が負ける）を置き、そのテストを通す形で起動定義を直す。文書は直した後の振る舞いをテストで確かめてから書く。3 つのタスクはどれも同じ 1 つの変更の段階で、T2 は T1 のテストを、T3 は T2 の振る舞いを前提にする。

### Task 1: 置き場所の関数が負ける再現のテストを書く

- **対象ファイル:** `tests/containers/test_shellrc_dir.py`
- **変更内容:** 起動定義・読み込み器の順に読んだシェルで、置き場所の `function <名前> { ... }` と `<名前>() { ... }` が 6 つの名前で呼ばれ、標準エラーが空であることを確かめるテスト。置き場所の `unalias claude 2>/dev/null || true` で標準エラーが空・終了状態 0 のテスト。置き場所の `unalias gemini 2>/dev/null || true` があると `gemini` だけが関数にならず素の CLI が起動し、`unset -f gemini` の後も素の CLI が起動するテスト（どちらも今の alias の起動定義では通る。関数にしただけで `unalias` を調べないと 1 つ目が落ちる。調べる処理は T2 で足し、詳細設計書の単体テストの観点のケースも T2 で足す）。既存の置き場所の `alias claude` が残るテストはそのまま通す
- **満たす受け入れ条件:** 561:1・561:2・561:3・561:4・561:5
- **進め方:** テストを書き、今の起動定義で 1〜3 が落ちることを確かめる（4・5 は今も通る）。T2 で通す

### Task 2: 起動定義を関数にし、claude の定義を消す

- **対象ファイル:** `containers/base/ai-cli-aliases.sh`、`tests/containers/test_ai_cli_aliases.py`
- **変更内容:** 詳細設計書の「起動定義の関数」と「置き場所の `unalias` を調べる処理」のとおり。テストは契約の表から `claude` を外し、`$@` の契約を外して、`claude` を定義しないこと・`command gemini` が固定オプションを付けないこと・Dockerfile の初期の `settings.json` の行に `bypassPermissions` が無いことを足す
- **満たす受け入れ条件:** 561:6・561:7・561:9・561:10・561:11・561:12
- **進め方:** 先に `test_ai_cli_aliases.py` の新しい契約のテストを書いて落ちることを確かめ、起動定義を直して T1 と合わせて通す。ShellCheck は CI の対象のまま

### Task 3: 仕様・利用者向け文書・CHANGELOG を変えた後の形に合わせる

- **対象ファイル:** `docs/specifications/ai-cli-alias-loading.md`、`docs/specifications/shellrc-dir.md`、`docs/user/container-operations.md`、`docs/comparison.md`、`CHANGELOG.md`
- **変更内容:** 修正対象の表のとおり。`bypassPermissions`・`skipDangerousModePermissionPrompt` の書き方は `~/.claude/settings.json`（全コンテナ共通）に書く例で示す。`devbase up` だけでは反映されず base の建て直しが要ることを書く。5 つの名前の起動定義を新しく外す方法は `unset -f <名前>` か同じ名前の関数として案内する。置き場所に `unalias <名前>` があれば起動定義がその名前の関数を定義しないこと（決定 6）を `container-operations.md`・`shellrc-dir.md`・`CHANGELOG.md` に書く
- **満たす受け入れ条件:** 561:8・561:13
- **進め方:** 文書だけの変更でテストを書かない（文書のレビューで確かめる）

## レビューの単位

分け方の理由: 見込みの差分は 380 行で 1 単位の目安（400 行）に収まり、3 つのタスクは同じ起動定義の変更を段階で積むだけで、どの段階で切っても単独では振る舞いと文書が食い違う。1 つの課題を 1 つの単位にする。

| 単位 | 含むタスク | 満たす受け入れ条件 | 見込みの差分の行数 | 実行順 | 先に要る単位 | マージの順 | 実際の行数 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 起動定義の関数化 | Task 1・2・3 | 561:1・561:2・561:3・561:4・561:5・561:6・561:7・561:8・561:9・561:10・561:11・561:12・561:13 | 380 | 1 | 無し | 1 |  |

## 並列と直列

| 実行順 | この実行順の単位 | 並列に流れる単位（依存が無く、触るファイルが重ならない） | 直列に残す依存と理由 |
| --- | --- | --- | --- |
| 1 | 起動定義の関数化 | 起動定義の関数化: 無し | 無し |

## リファクタリングの時機

| 時機 | 対象 | 理由 |
| --- | --- | --- |
| 実装の前（準備のリファクタリング） | しない | 触るシェルのファイルは 29 行、テストは 2 ファイル（217 行・419 行）で、同じファイルを触るタスクは 1 つずつ。積む先の構造に危うさが無い |
| 実装の中 | 各タスクで行う | `tdd-cycle` のリファクタリングのステップ |
| スプリントの終わり（cross-refactoring） | しない | 単位が 1 つで、単位をまたぐ重複が無い |

## リスクと対処

| リスク | 対処 |
| --- | --- |
| 設計承認ゲートで `claude` の起動定義の廃止（決定 2、C2）が退けられる | `claude` も関数にして `--dangerously-skip-permissions` を付ける形で T2 を行う（設計書の「人へ残す判断」）。置き場所の `unalias` を調べる処理（決定 6）の対象に `claude` を加え、置き場所の `unalias claude` で `claude` の関数を定義しないことのテストを足す。T1・T3 の範囲は変わらず、受け入れ条件 7・8 の中身だけが変わる |
| `CHANGELOG.md` の `[Unreleased]` が並行する Pull Request とぶつかる | 両側の記入を残して解く（AGENTS.md） |

## 完了の定義

- [ ] 受け入れ条件（1〜13）をすべて満たし（1 は作り直したコンテナでの確かめをリリース後テストで別に行う）、条件ごとに確かめ方と結果が対応している
- [ ] `env -u DEVBASE_ROOT uv run --locked pytest tests/ -q`・`uvx ruff check --select=E9,F63,F7,F82 lib`・`python3 .github/scripts/proper_term_check.py` が通り、CI の ShellCheck が通る
