# AI CLI の起動定義を関数にし、`~/.shellrc.d` に置いた同じ名前の関数を devbase の定義より優先する: 詳細設計（#561）

元の設計書: [issue-561-design.md](./issue-561-design.md)

この文書では、次の呼び名を使う。

- 起動定義: `containers/base/ai-cli-aliases.sh`（イメージでは `/etc/devbase/ai-cli-aliases.sh`）
- 置き場所: 利用者が自分の定義を置くディレクトリ `~/.shellrc.d`
- 読み込み器: 置き場所の `*.sh` を名前の順に読み込む `containers/base/shellrc-dir.sh`（イメージでは `/etc/devbase/shellrc-dir.sh`）
- 実体: 起動定義が起動する、`PATH` にある本物の CLI のプログラム

## モジュールマップ

```text
containers/base/
  ai-cli-aliases.sh            起動定義（変更。6 つの alias → 6 つの関数と 6 つの印の alias）
tests/containers/
  test_ai_cli_aliases.py       起動定義の単体のテスト（変更）
  test_shellrc_dir.py          起動定義と読み込み器の組み合わせのテスト（変更）
docs/specifications/
  ai-cli-alias-loading.md      起動定義の置き方の確定仕様（変更）
  shellrc-dir.md               置き場所の確定仕様（変更）
docs/user/
  container-operations.md      利用者の文書（変更）
CHANGELOG.md                   [Unreleased]（変更）
```

依存の向き: `~/.bashrc` → 起動定義 → （実体の CLI）、`~/.bashrc` → 読み込み器 → 置き場所の `*.sh` の一方向で、起動定義と読み込み器は互いを読まない。テストは起動定義と読み込み器を source するだけで、逆の依存は無い。

分け方の理由: 決定 1。ファイル名 `ai-cli-aliases.sh` と配置先 `/etc/devbase/ai-cli-aliases.sh` は変えない。`~/.bashrc` の行と Dockerfile の `COPY` がこの名前を指しており、名前を変えると `~/.bashrc` の行が変わる（設計書の「文脈と制約」）。中身が関数になってもファイル名に `aliases` が残ることは、ファイルの冒頭の注記に書く。

| パス | 種類 | 役割 1 文 | 依存する先 | クラスまたはモジュール | メソッドと最上位の関数 |
| --- | --- | --- | --- | --- | --- |
| `containers/base/ai-cli-aliases.sh` | 変更 | 対話の bash に 6 つの起動定義の関数・6 つの印の alias・2 つの補完を定義する | 実体の CLI（`claude`・`gemini`・`codex`・`kiro-cli`・`agy`） | シェルのファイル（source される） | `claude`・`claudb`・`gemini`・`codex`・`kiro`・`agy`（新設） |
| `tests/containers/test_ai_cli_aliases.py` | 変更 | 起動定義を単独で source して振る舞いを固定する | `containers/base/ai-cli-aliases.sh`・`Dockerfile` | pytest のモジュール | 下の「単体テストの観点」 |
| `tests/containers/test_shellrc_dir.py` | 変更 | 起動定義 → 読み込み器の順で source し、置き場所の定義が勝つことを固定する | `ai-cli-aliases.sh`・`shellrc-dir.sh` | pytest のモジュール | 下の「単体テストの観点」 |
| `docs/specifications/ai-cli-alias-loading.md` | 変更 | 起動定義が関数であること・定義の形・引数の渡し方を確定仕様に書く | — | 文書 | — |
| `docs/specifications/shellrc-dir.md` | 変更 | 「置き場所の alias が勝つ」を「置き場所の関数・alias が勝つ、`unalias` で固定オプションを外せる」へ広げる | — | 文書 | — |
| `docs/user/container-operations.md` | 変更 | 「AI CLI の起動定義」と `~/.shellrc.d` の節に、置き換え方・外し方・`unalias` の回避を書き換えなくてよいこと・`\claude` の変化を書く | — | 文書 | — |
| `CHANGELOG.md` | 変更 | `[Unreleased]` に利用者に見える変更（関数化・`\claude` に固定オプションが付くこと）を書く | — | 文書 | — |

## 起動定義

満たす決定: 決定 1・2・4・5、受け入れ条件 1〜5・8〜12・15・16

分け方の理由: 名前ごとに 1 つの関数にする（決定 1）。共通の 1 つの関数に名前と固定オプションの表を渡す形にしないのは、利用者が名前ごとに置き換え・外せることが要求であり（決定 3）、`type claude` で何を起動するかが本文から直に読めるためである。

### 関数の仕様

| 関数 | 保存先 | 種類 | シグネチャ | 責務 |
| --- | --- | --- | --- | --- |
| `claude` | `containers/base/ai-cli-aliases.sh` | 新設 | 印のとき `command claude --dangerously-skip-permissions "$@"`、そうでなければ `command claude "$@"` | 印の alias が残っていれば、実体の `claude` を固定オプション付きで起動し、打った引数をその後ろに渡す |
| `claudb` | 同上 | 新設 | 印のとき `CLAUDE_CODE_USE_BEDROCK=1 AWS_REGION=us-west-2 command claude --dangerously-skip-permissions "$@"`、そうでなければ `command claudb "$@"` | 環境変数 `CLAUDE_CODE_USE_BEDROCK`・`AWS_REGION` を、実体の `claude` の起動にだけ付けて起動する（決定 4） |
| `gemini` | 同上 | 新設 | 印のとき `command gemini --yolo "$@"`、そうでなければ `command gemini "$@"` | 実体の `gemini` を固定オプション付きで起動する |
| `codex` | 同上 | 新設 | 印のとき `command codex --dangerously-bypass-approvals-and-sandbox "$@"`、そうでなければ `command codex "$@"` | 実体の `codex` を固定オプション付きで起動する |
| `kiro` | 同上 | 新設 | 印のとき `command kiro-cli chat --trust-all-tools "$@"`、そうでなければ `command kiro "$@"` | 実体の `kiro-cli` を `chat` と固定オプション付きで起動する |
| `agy` | 同上 | 新設 | 印のとき `command agy --dangerously-skip-permissions "$@"`、そうでなければ `command agy "$@"` | 実体の `agy` を固定オプション付きで起動する |
| 印の alias 6 つ | 同上 | 新設 | `alias claude='claude'` の形（6 つの名前それぞれ、自分と同じ名前へ展開する） | 関数が「devbase の既定のまま」かを、呼ばれた時点で確かめる印にする（決定 5） |

「印のとき」は、関数の中で `[[ "$(alias <名前> 2>/dev/null)" == "alias <名前>='<名前>'" ]]` が真のときを指す。`claude` の形は次のとおりで、ほかの 5 つも同じ形にする。

```bash
function claude {
    if [[ "$(alias claude 2>/dev/null)" == "alias claude='claude'" ]]; then
        command claude --dangerously-skip-permissions "$@"
    else
        command claude "$@"
    fi
}
```

印でないときに `command <名前> "$@"` を起動するのは、今の版で利用者が alias を外したり置き換えたりしたときと同じ起動にするためである。今の版では、`unalias claudb` の後の `claudb` は `command not found` になり、`alias claude='claude --model opus'` を展開した後の `claude` は実体を起動する。直した版も同じ結果になる（設計書の決定 5 の表）。

- 6 つすべて
  - 事前条件: 対話の bash が source する（`~/.bashrc` から、または `. /etc/devbase/ai-cli-aliases.sh`）
  - 事後条件: 6 つの名前が関数として定義され、同じ名前の印の alias が定義され、`claudb` と `kiro` に `complete -o default` が登録されている。シェルの変数・設定（`shopt`）と、6 つの名前以外の alias は読む前と同じ。同じ名前の alias が既にあっても、標準エラーは空で 6 つとも定義される（決定 2）。その alias は印の alias で上書きされる。今の版の起動定義も同じ名前の alias を上書きしており、`~/.bashrc` からの読み直しでは後に読む置き場所が利用者の alias を作り直す
  - 副作用: 呼んだときに実体の CLI を子のプロセスとして起動する。読むときは何も起動しない
- 関数の終了状態は、実体の終了状態をそのままにする（`if` のどちらの枝も 1 つの単純なコマンドで、その終了状態が関数の終了状態になる）
- 前置の環境変数（`claudb`）は `command` の起動にだけ渡り、呼んだ後のシェルには残らない（手元の bash 5.3.20 で、呼んだ後の `${CLAUDE_CODE_USE_BEDROCK-unset}` が `unset` であることを確かめた）

詳細設計で決めたこと:

- **ファイルの冒頭の注記を書き直す。** 今の注記にある「定義に `"$@"` は書かない」の段落は、alias のときにだけ成り立つ説明なので消す。代わりに次の 5 つの理由を書く。
    - 関数にしている理由（置き場所の同じ名前の関数が後から置き換えられる）
    - 印の alias を置き、関数が印を確かめる理由（今の版の `unalias` と同じ名前の alias を、書き換えなしで今と同じ起動にするため。決定 5）
    - `function` の形にしている理由（決定 2）
    - `command` で実体を呼ぶ理由（関数から自分の名前を呼ぶと止まらない再帰になる。`claudb` は自分の名前を呼ばないが、`claude` と書くと devbase か置き場所の `claude` 関数を通り、固定オプションが二重に付いたり利用者の置き換えに `claudb` の起動まで流れたりするので、`command claude` で実体を直に呼ぶ。決定 4）
    - ファイル名に `aliases` が残る理由（`~/.bashrc` の行を変えないため）

  認証方式の環境変数を設定しない段落と、開発コンテナの中でだけ使う前提で固定オプションを付ける段落は残す
- **関数の中で `local` も変数も使わない。** 本文は印を確かめる `if` と 2 つの単純なコマンドだけにし、利用者のシェルの状態を変えない（事後条件）

### 異常系の処理

| 関数 | 失敗 | 原因 | 検出する場所 | 扱い | 利用者に見える出力と終了コード | 後始末と再実行の可否 |
| --- | --- | --- | --- | --- | --- | --- |
| 6 つすべて | 実体が見つからない | 実体の CLI が `PATH` に無い（派生イメージで外したなど） | bash の `command` | 呼び出し元へ返す | `bash: <実体>: command not found`、終了状態 127（今の alias と同じ） | 後始末なし。実体を入れれば再実行できる |
| 6 つすべて | 実体が失敗した | 実体の中の誤り | 実体 | 呼び出し元へ返す | 実体の出力と終了状態をそのまま | 後始末なし |
| ファイルを読むとき | 同じ名前の alias が既にある | 置き場所の alias の後に `. ~/.bashrc` を打ち直した | bash の構文解析 | 誤りにしない（決定 2 の `function` の形で名前が展開されない）。印の alias で上書きし、後に読む置き場所が利用者の alias を作り直す | 何も出さない | 読み直しは何度でもできる |
| 呼ぶとき | 印の alias が無いか、別の中身になっている | 置き場所の `unalias` か同じ名前の alias | 関数の中の印の確かめ | 固定オプションを付けずに `command <名前> "$@"` を起動する（決定 5） | 実体の出力。`claudb`・`kiro` は `command not found` と終了状態 127（今の版の `unalias` の後と同じ終了状態） | 後始末なし |

### 内部のデータと定数

| 名前 | 種類 | 保存先 | 既定値 |
| --- | --- | --- | --- |
| 固定オプションと前置の環境変数 | 定数 | `containers/base/ai-cli-aliases.sh` の各関数の本文（唯一の保存先） | 今の alias と同じ値（要求の受け入れ条件 3） |
| 補完の登録 | 定数 | 同じファイルの末尾の `complete -o default claudb kiro` | 今と同じ |
| 印の alias | 定数 | 同じファイルの関数の後の 6 つの `alias <名前>='<名前>'` | 6 つの名前それぞれ |

テストの期待値の表（`LAUNCHERS`・`EXPECTED_PREFIXED_ENV`）は今のまま使い、値は変えない。

### 既存の部品の再利用

| 新設する関数 | 確かめた既存の部品 | 確かめた手段 | 結果 |
| --- | --- | --- | --- |
| 6 つすべて | base イメージに、AI CLI を起動するラッパーのスクリプトや関数が他にあるか | `grep -rn "dangerously\|--yolo\|trust-all-tools" containers/` | 使えない。当たるのは起動定義だけで、ほかに同じ起動を持つ部品は無い |

### 単体テストの観点

起動定義だけを source するもの（`test_ai_cli_aliases.py`）と、起動定義 → 読み込み器の順に source するもの（`test_shellrc_dir.py`）に分ける。置き場所を使う観点は後者に置く（読み込み器の一時の置き場所の用意がそちらにあるため）。

| 関数 | 正常 | 境界値 | 異常 |
| --- | --- | --- | --- |
| 6 つすべて（単独） | 実体のスタブが、固定オプション → 打った引数の順で受け取る（今の `test_launcher_forwards_arguments`・`test_launcher_runs_without_arguments`・`test_launcher_invokes_expected_binary` を残す）。`declare -F <名前>` で関数があり、`alias <名前>` が印の alias を返す。何も置かずに `\<名前>` を打っても固定オプション付きで起動する（設計書の決定 5 の表を固定する） | 引数なし。空白を含む引数と空の引数が 1 つずつのまま届く（新設） | 6 つの名前の alias を先に定義した対話シェルで読んでも標準エラーが空で、alias を外すと 6 つとも関数（新設）。実体が `PATH` に無いと終了状態 127（新設） |
| `claudb`・ほか 5 つ（単独） | `claudb` だけが Bedrock と地域を前置する（今のテストを残す）。`gemini` が `GOOGLE_GENAI_USE_VERTEXAI` を素通しする（今のテストを残す） | 前置の環境変数が呼んだ後のシェルに残らない（新設） | — |
| ファイル全体（単独） | 補完が登録される（今のテストを残す）。実行される行に `GOOGLE_GENAI_USE_VERTEXAI` が無い（今のテストを残す）。Dockerfile の `COPY` の順（今のテストを残す） | — | — |
| 起動定義 + 置き場所 | 置き場所に `function <名前> { command <実体> "$@"; }` を置いて `<名前> alpha beta` を打つと、実体のスタブは `alpha beta` だけを受け取る（devbase の固定オプションが付かない。6 つの名前で。新設）。置き場所の `<名前>() { ...; }` の形でも、読み込みの標準エラーが空で同じ結果になる（新設）。置き場所の `alias claude` が残る（今の `test_directory_alias_wins_over_launcher_definition` を残す）。置き場所の `alias <名前>='<名前> --model opus'` の形の後、`<名前> a` で実体のスタブが `--model opus a` だけを受け取る（`claudb`・`kiro` は終了状態 127。6 つの名前で。新設） | 置き場所の `unalias <名前> 2>/dev/null` の後、名前と実体が同じ 4 つ（`claude`・`gemini`・`codex`・`agy`）では実体が固定オプションなしで起動する。`claudb`・`kiro` では終了状態 127（新設）。同じ置き場所を、テストの中に書き写した今の版の 6 行の alias → 読み込み器の順で読ませても、実体のスタブが同じ引数を受け取る（今の版と直した版のコンテナが置き場所を共有する場合。新設）。置き場所の `unset -f <名前>` の後も、名前と実体が同じ 4 つでは実体が固定オプションなしで起動する（新設） | `command <実体の名前>`（`claude`・`gemini`・`codex`・`kiro-cli`・`agy`）が置き場所の定義の有無に依らず固定オプションなしで実体を起動する（新設） |

置き換える今のテスト:

| 今のテスト | 扱い | 理由 |
| --- | --- | --- |
| `test_definition_has_no_positional_parameters` | 書き直す。`declare -f <名前>` で読んだ本文の 2 つの起動の行が、どちらも `"$@"` を最後の語として持つことを確かめる | 関数では `"$@"` が引数を渡す唯一の書き方になり、約束が逆になる（決定 1 の代償）。`declare -f` で本文を取れなかったときに検査が空振りして通らないよう、本文が空でないことを確かめる部分は残す |
| `test_aliases_file_has_no_positional_parameters` | 消す | 上の書き直しが名前ごとに同じことを縛る |
| モジュールの docstring の「固定する契約」 | 「定義に `$@` を含まない」を「各定義は関数で、引数を `"$@"` で末尾へ渡す」へ書き換える | 同上 |

## 文書

満たす決定: 決定 1・3、受け入れ条件 7・13

分け方の理由: 確定仕様は振る舞いの約束、利用者の文書は書き方の案内に分ける（今の分け方のまま）。

| 文書 | 変える中身 |
| --- | --- |
| `docs/specifications/ai-cli-alias-loading.md` | 「概要」の「AI CLI の起動 alias」を「AI CLI の起動定義（シェル関数と印の alias）」へ。仕様の節に、6 つの関数の形（`function` の形・印の alias を確かめる・`command` で実体を呼ぶ・`"$@"` を末尾へ）と、置き場所で置き換え・外せること、設計書の決定 5 の表を足す。テスト観点に受け入れ条件 1〜4・9・15・16 の観点を足す。関連リンクに #561 を足す |
| `docs/specifications/shellrc-dir.md` | 「読むもの・読む順」の「同じ名前の alias（`claude` など）は置き場所の定義が勝つ」を、関数（`function name {}`・`name() {}` のどちらの形でも）と alias の両方へ広げ、`unalias <名前> 2>/dev/null` で devbase の固定オプションを外せること（今の版と直した版のどちらでも効く）を足す。「常に成り立つ条件」に置き場所の関数が勝つ条件を足す |
| `docs/user/container-operations.md` | 「AI CLI の起動定義」の節: 起動定義が関数であること、`command <実体の名前>`（例: `command claude`・`command kiro-cli`）で素の CLI を起動できること（今の文は `command gemini` の例で書いてあり残す。`kiro` は実体が `kiro-cli`、`claudb` は実体が `claude` と添える）、置き場所で同じ名前の関数を置けば置き換わること、`unalias <名前> 2>/dev/null` で外せること（今の回避を置いている利用者は書き換えなくてよく、同じアカウントグループの建て直す前のコンテナでも効く）、同じ名前の alias は今と同じに働くこと、`\claude` では devbase の定義を避けられず固定オプションが付くこと、`type -t <名前>` は利用者の関数を置いても `alias` を返すこと。冒頭の表の列名「エイリアス」を「コマンド」へ。`~/.shellrc.d` の節の表の「読む順」の行を、alias だけでなく関数も勝つと書き直す |
| `CHANGELOG.md` | `[Unreleased]` に 1 項目。起動定義が関数になり、`~/.shellrc.d` の同じ名前の関数が勝つこと。`unalias` の回避と同じ名前の alias は書き換えなくてよいこと。`\claude` が固定オプション付きの起動に変わること（素の CLI は `command claude`）。反映に base の建て直しが要ること |
