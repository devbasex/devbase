# AI CLI の起動定義: 利用者やツールが置いた同じ名前の定義が効くようにする — 詳細設計（#561）

> この文書は設計時点の記録である。`claude` の起動定義は、PR #565（ https://github.com/devbasex/devbase/pull/565 ）で廃止した。現在の振る舞いは確定仕様 [ai-cli-alias-loading.md](../../docs/specifications/ai-cli-alias-loading.md) にある。

元の設計書: [issue-561-design.md](design.md)

この文書の語: 起動定義は、対話シェルで AI CLI を確認を省くオプション付きで起動させる base イメージの定義（`/etc/devbase/ai-cli-aliases.sh`）である。置き場所は、作り直しても残るシェルの設定を置くディレクトリ `~/.shellrc.d/` で、対話の bash が起動定義の後に読む。`claude` を定義しない理由は設計書の決定 2 にある。

## モジュールマップ

```text
containers/base/
  ai-cli-aliases.sh          # 変更: alias 6 つ → 関数 5 つ（claude は定義しない）
tests/containers/
  test_ai_cli_aliases.py     # 変更: 関数の形の契約へ
  test_shellrc_dir.py        # 変更: 置き場所の関数が勝つことを足す
docs/specifications/
  ai-cli-alias-loading.md    # 変更
  shellrc-dir.md             # 変更
docs/user/container-operations.md  # 変更
docs/comparison.md           # 変更
CHANGELOG.md                 # 変更
```

依存の向き: `~/.bashrc` が `ai-cli-aliases.sh`、`shellrc-dir.sh` の順に読む。この読む順は変えない。テストは 2 つのシェルのファイルと Dockerfile を読むだけで、どれもテストに依らない。Dockerfile は変えない。

分け方の理由: 決定 5（ファイル名とパスを保つ）。関数は 1 つのファイルに並べ、今の alias と同じ場所で読めるようにする。

| パス | 種類 | 役割 1 文 | 依存する先 | クラスまたはモジュール | メソッドと最上位の関数 |
| --- | --- | --- | --- | --- | --- |
| `containers/base/ai-cli-aliases.sh` | 変更 | 対話シェルで 5 つの AI CLI を固定オプション付きで起動する関数を定義する。置き場所のファイルが `unalias` で挙げた名前は定義しない | 無し（シェルの組み込みと、`PATH` 上の CLI の実行ファイル。以下「実体」。置き場所のファイルは読むだけ） | シェルの断片 | 5 つの関数 `claudb`・`gemini`・`codex`・`kiro`・`agy`（どれも新設。名前は今の alias と同じ）。置き場所の `unalias` を調べる最上位の処理（関数にしない） |
| `tests/containers/test_ai_cli_aliases.py` | 変更 | 起動定義の形と起動の振る舞いを Docker 無しで固定する | `ai-cli-aliases.sh`・`Dockerfile` | テストのモジュール | 名前ごとの起動を並べたテストの表の更新、`claude` を定義しないこと・`command` で素の CLI を呼べることのテスト |
| `tests/containers/test_shellrc_dir.py` | 変更 | 置き場所の定義と起動定義の優先の関係を固定する | `ai-cli-aliases.sh`・`shellrc-dir.sh` | テストのモジュール | 置き場所の関数（2 つの書き方）が 6 つの名前（`claude` と 5 つの関数の名前）で起動定義より優先されること、利用者が起動定義を外すために置き場所へ書いた `unalias claude` が残っていても、誤りが出ないこと、置き場所が `unalias` で挙げた名前だけ関数が定義されないこと、`unset -f` で外れることのテスト |
| `docs/specifications/ai-cli-alias-loading.md` | 変更 | 起動定義の形と `claude` を持たないことを確定仕様に書く | — | 文書 | — |
| `docs/specifications/shellrc-dir.md` | 変更 | 「同じ名前の alias は置き場所が勝つ」を、関数と alias の場合に分けて書き直す | — | 文書 | — |
| `docs/user/container-operations.md` | 変更 | 2 つの表から `claude` を外し、確認を省く設定の書き方と、起動定義の外し方を書く | — | 文書 | — |
| `docs/comparison.md` | 変更 | `--dangerously-skip-permissions` を既定で付けると読める 217 行目を、`claude` は Claude Code の利用者の設定（`~/.claude/settings.json` の `permissions.defaultMode`）に従うと直す | — | 文書 | — |
| `CHANGELOG.md` | 変更 | `[Unreleased]` に、変わること・設定の書き方・利用者が置いた回避のファイル（`unalias claude` を書いた置き場所のファイル）を消してよいことを書く。5 つの名前（`claudb`・`gemini`・`codex`・`kiro`・`agy`）では、置き場所に `unalias <名前>` があるとその名前の関数を定義せず素の CLI が起動すること、新しく外すときは `unset -f <名前>` か同じ名前の関数を使うことも書く | — | 文書 | — |

## 起動定義の関数

満たす決定（[設計書](design.md)の「決定の記録」）: 決定 1（5 つの定義を alias から関数に変える）・決定 2（`claude` の起動定義を廃止する）・決定 4（`claudb` は今の固定オプションを保つ）・決定 5（ファイル名を変えない）・決定 6（置き場所の `unalias` が挙げた名前は関数を定義しない）

満たす受け入れ条件（[要求仕様書](requirements.md)の「受け入れ条件」）:

- 条件 1〜3・5: 置き場所に置いた同じ名前の関数が呼ばれ、置き場所の `unalias claude` を読んでも誤りが出ない
- 条件 6・7・9: 5 つの名前は今と同じ固定オプション・環境変数・引数の渡し方で起動し、`claude` に付くオプションは決定のとおりになる。`command <名前>` で素の CLI を起動できる
- 条件 11・12: シェルの補完が今と同じく効き、起動定義のファイルが ShellCheck を通る

分け方の理由: 決定 1。名前ごとに 1 つの関数にし、置き場所が名前ごとに上書きできるようにする。共通の部品（固定オプションを足す補助の関数など）は作らない。補助の関数を作ると、利用者が置き場所で 1 つの名前だけを上書きしても、補助の関数の名前が別に残り、外し方が増える。

### 関数の仕様

| 関数 | 保存先 | 種類 | シグネチャ | 責務 |
| --- | --- | --- | --- | --- |
| `claudb` | `containers/base/ai-cli-aliases.sh` | 新設 | `claudb [引数...]` → 実体の終了状態 | `CLAUDE_CODE_USE_BEDROCK=1 AWS_REGION=us-west-2 command claude --dangerously-skip-permissions "$@"` を起動する |
| `gemini` | 同上 | 新設 | `gemini [引数...]` → 実体の終了状態 | `command gemini --yolo "$@"` を起動する |
| `codex` | 同上 | 新設 | `codex [引数...]` → 実体の終了状態 | `command codex --dangerously-bypass-approvals-and-sandbox "$@"` を起動する |
| `kiro` | 同上 | 新設 | `kiro [引数...]` → 実体の終了状態 | `command kiro-cli chat --trust-all-tools "$@"` を起動する |
| `agy` | 同上 | 新設 | `agy [引数...]` → 実体の終了状態 | `command agy --dangerously-skip-permissions "$@"` を起動する |

- 5 つの関数に共通
  - 事前条件: 対話の bash が `~/.bashrc` から読む。読む前に同じ名前の alias が無い。alias があると、`<名前>() { ...; }` の名前が alias として先に展開され、構文の誤りになるためである。base の `~/.bashrc` は起動定義より前に同じ名前の alias を作らないので、この条件を満たす
  - 事後条件: 関数の終了状態は実体の終了状態と同じ。前に付ける環境変数（`claudb` の 2 つ）は実体の起動にだけ渡り、呼んだシェルには残らない
  - 副作用: 実体の起動だけ
- 定義の書き方は `<名前>() { ...; }` にする。`claudb` の前に付ける環境変数は単純コマンドの前置の代入で書き、`export` しない（今の alias と同じく呼んだシェルに残さない）
- `complete -o default claudb kiro` は今の行のまま残す。関数の名前にも同じに効く
- `claude` の alias と、それを説明するコメントは消す。ファイルの頭のコメントを書き直す。書くのは次の 5 つである: 関数で定義すること、`claude` を持たない理由（決定 2）、置き場所で上書きできること、`"$@"` が引数を渡すこと、置き場所の `unalias` が挙げた名前は定義しないこと（決定 6）。「定義に `"$@"` を書かない」の段落は alias のための説明なので消す

### 置き場所の `unalias` を調べる処理（決定 6）

これまで利用者は、置き場所に `unalias gemini` などを書いて起動定義の alias を外せた。関数に変えると `unalias` は関数を外さないので、外していた固定オプションが黙って戻る。これを防ぐため、関数を定義する前に、ファイルの最上位で次の順に置き場所を調べる。この処理を関数にしないのは、利用者のシェルに補助の関数の名前を残さないためである。

調べる名前は、起動定義が関数で定義する名前である。この文書は、決定 2（`claude` の起動定義を廃止する）が承認される前提で、5 つの名前（`claudb`・`gemini`・`codex`・`kiro`・`agy`）を調べると書いている。決定 2 が承認されなかったとき、または決めないまま実装するときは、`claude` も関数で定義し、`claude` を加えた 6 つの名前を調べる。その場合は、下の手順の「5 つ」を「6 つ」と読み替える。

1. 置き場所のディレクトリを `${DEVBASE_SHELLRC_DIR:-$HOME/.shellrc.d}` で決める。ディレクトリが無ければ何もせず、5 つとも定義する
2. 読み込み器（`shellrc-dir.sh`）と同じく、`failglob` と `dotglob` を控えてから切り、直下の `*.sh` を配列に挙げ、控えた状態へ戻す
3. 通常のファイルで読めるものだけを、`while IFS= read -r <変数> || [ -n "$<変数>" ]; do ... done < <ファイル>` で 1 行ずつ読む（最後の行に改行が無くても読む）
4. 先頭の空白を除いた行が `#` で始まれば飛ばす。`unalias` を含まない行も飛ばす
5. `unalias` を含む行で、次の 2 つを調べて「定義しない」の印を付ける。どちらも `case` のパターンで判定し、`[[ =~ ]]` は使わない（bash 3.2 と 4 以降で引用の扱いが違うため）
   - 名前: 5 つの名前のどれかの文字列が行のどこかに含まれていれば、その名前に印を付ける（`case` の `*gemini*` など）。語の境界は見ない。`unalias "gemini"`、`unalias 'codex'`、`unalias gemini>/dev/null`、`eval "unalias gemini"` や、行末が `\r` のファイルでも印が付くようにするためである
   - `-a`: `-a` が語として現れれば、5 つの名前すべてに印を付ける。`-a` は短くほかの語の一部に含まれやすいので、こちらだけ境界を見る。語として現れるとは、前が空白・タブ・`"`・`'` のどれかで、後ろが行末・空白・タブ・`\r`・`"`・`'`・`;`・`&`・`|`・`)`・`>`・`<` のどれかであることを指す
6. 印の無い名前だけ関数を定義する。`complete -o default claudb kiro` は印によらず今の行のまま打つ（関数の無い名前でも、素の CLI の補完として害がない）
7. 使った変数（すべて `__devbase_` で始める）を `unset` で消す。ファイルの終了状態は 0 にする

`unalias` が条件の中にあって実際には打たれない行や、文字列の中に `unalias gemini` と書いた行でも印を付ける。`unalias` を含む行に、5 つの名前を一部に含む別の語（`gemini-old` など）があるときも印を付ける。誤って定義しない側に倒れても、固定オプションの付かない素の CLI が起動するだけで、利用者の確認やサンドボックスは失われない。

### 異常系の処理

| 関数 | 失敗 | 原因 | 検出する場所 | 扱い | 利用者に見える出力と終了コード | 後始末と再実行の可否 |
| --- | --- | --- | --- | --- | --- | --- |
| 5 つの関数 | 実体が無い | 派生イメージで CLI が入っていない（例 kiro の対応外のアーキテクチャ） | bash の `command` | 呼び出し元へ返す | `<実体>: command not found`、終了状態 127（今の alias と同じ） | 無し。再実行可 |
| 5 つの関数 | 実体が非 0 で終わる | 実体の誤り | 実体 | 呼び出し元へ返す | 実体の出力と終了状態のまま | 無し |

### 既存の部品の再利用

| 新設する関数 | 確かめた既存の部品 | 確かめた手段 | 結果 |
| --- | --- | --- | --- |
| 5 つの関数 | `containers/base/` の他のシェルの断片の関数 | `grep -n '() *{' containers/base/*.sh` | 使えない。起動定義の関数は実体を包むだけで、共通にできる補助の関数を作らない（分け方の理由） |

### 単体テストの観点

| 関数 | 正常 | 境界値 | 異常 |
| --- | --- | --- | --- |
| 5 つの関数 | 引数 `alpha beta` が固定オプションの後ろに順に並ぶ。`claudb` だけが前に付ける環境変数を持つ | 引数なしで固定オプションだけで起動する。空白を含む引数が 1 つのまま渡る | 実体の無い `PATH` で終了状態が 127 |
| `claude`（定義しない） | 起動定義だけを読んで `type -t claude` が `file` を返し（`PATH` に置いたスタブが呼ばれる）、`claude alpha` がスタブに `alpha` だけを渡す | — | — |
| 置き場所との組み合わせ | 置き場所の `function <名前> { ... }` と `<名前>() { ... }` が 6 つの名前で呼ばれ、標準エラーが空 | 置き場所の `unalias claude 2>/dev/null \|\| true` で標準エラーが空・終了状態 0。置き場所の `unalias gemini 2>/dev/null \|\| true` で標準エラーが空・終了状態 0、`type -t gemini` が `file` で、スタブに固定オプションが付かず、ほかの 4 つは `function` のまま。`unalias -a` で 5 つとも `file`。`# unalias gemini` の行だけでは `function` のまま。最後の行に改行の無い `unalias gemini` でも `file`。引用符で囲んだ `unalias "gemini" 2>/dev/null \|\| true` と、行末が `\r` の `unalias gemini` でも `file`。`DEVBASE_SHELLRC_DIR` で別のディレクトリを指したときはそちらを調べる。置き場所の `unset -f gemini` の後は `type -t gemini` が `file` で、スタブに固定オプションが付かない | — |
| `claude` も関数で定義する場合に、利用者が `unalias claude` で外せること（決定 2 を退けたとき・決めないときだけ） | 置き場所に何も無ければ `type -t claude` が `function` で、スタブに `--dangerously-skip-permissions` を付けて引数を渡す | 置き場所の `unalias claude 2>/dev/null \|\| true` だけで標準エラーが空・終了状態 0、`type -t claude` が `file` で、`claude alpha` がスタブに `alpha` だけを渡す。`unalias -a` で `claude` も `file` | — |
| `command` | `command gemini x` がスタブに `x` だけを渡す | — | — |
| Dockerfile（変えない） | Dockerfile で `~/.claude/settings.json` の初期の中身を書く行には hooks の設定だけがあり、`bypassPermissions` を含まないことを確かめる。決定 3（確認を省く設定を devbase は `settings.json` に書かない）が今の Dockerfile のまま守られていることを、テストで固定する | — | — |
