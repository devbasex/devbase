# AI CLI の起動定義: `~/.shellrc.d` に置いた同じ名前の関数が devbase の定義より勝つようにする（#561）

今の devbase では、`~/.shellrc.d` に `claude` などと同じ名前の関数を置いても、devbase の起動定義が alias のため、関数に固定オプションが足されるか、関数そのものが作られない。
この設計では、6 つの名前の alias を残したまま、alias の展開先を devbase の振り分け関数（`__devbase_ai_cli_<名前>`）に変える。
振り分け関数は、呼ばれた時点で利用者が同じ名前の関数を定義していればその関数へ打った引数だけを渡し、定義していなければ今と同じく固定オプション付きで実体を起動する。
固定オプションが付くのは、今と同じく devbase の alias が展開されたときだけである。そのため、alias が展開されない起動（`unalias`・同じ名前の利用者の alias・`\claude`・別名・alias 展開の無効化・`command`）は、書き換えなくても今と同じ引数で実体を起動する。
外す書き方は今の回避と同じ `unalias <名前> 2>/dev/null` とし、文書に示す。置き場所で何も定義しない利用者の起動（実体・固定オプション・前置の環境変数）は変えない。
採らなかった案（名前そのものを関数にする・環境変数で外す・読む順を入れ替える）は「決定の記録」に、bash の仕様の確認は末尾の「外部の調査」にある。

## 今の姿

何が起きたか・目的・受け入れ条件は要求仕様書（[issue-561-requirements.md](./issue-561-requirements.md)。要求の正）にある。この文書は「どう解くか」と「なぜその解き方か」だけを書く。

```mermaid
flowchart LR
    B["~/.bashrc の末尾"] -->|1. source| A["起動定義<br/>/etc/devbase/ai-cli-aliases.sh<br/>alias claude=... ほか 5 つ"]
    B -->|2. source| L["読み込み器<br/>/etc/devbase/shellrc-dir.sh"]
    L -->|名前の順に source| U["置き場所<br/>~/.shellrc.d/*.sh<br/>function claude { ... }"]
    T["利用者が打つ claude"] -->|読んだ時点で alias を展開| A
    A -.->|展開した後で関数を探す| U
```

- 起動定義（`containers/base/ai-cli-aliases.sh`）は 6 つの名前を alias で定義し、`claudb` と `kiro` の補完を登録する。base イメージは `/etc/devbase/ai-cli-aliases.sh`（`0644`）へ `COPY` し、`~/.bashrc` が読み込み器より前に読む
- 根本原因: bash はコマンドの位置の語を**読んだ時点**で alias を展開し、関数を探すのはその後である（STD1）。置き場所の関数は alias を消さない。そのため `function claude {}` は呼ばれても、先頭に `--dangerously-skip-permissions` が渡る。`claude() {}` は定義の行そのものが alias で展開され、構文の誤りになる（要求仕様書の「事象」）
- 同じ形の箇所: 起動定義の 6 つの名前すべて（`claude`・`claudb`・`gemini`・`codex`・`kiro`・`agy`）。ほかに base イメージが対話シェルへ alias を定義するファイルは無い（`grep -rn "^\s*alias " containers/base` で起動定義の 6 行だけが当たる）
- 起動定義の振る舞いは `tests/containers/test_ai_cli_aliases.py` が、読み込み器との組み合わせは `tests/containers/test_shellrc_dir.py` が、ファイルを bash で source して固定している。前者は「定義に `$@` を含まない」と「`alias <名前>` で定義を読める」を前提にしている

## 文脈と制約

- 置き場所で何も定義しない利用者には、今と同じ実体・固定オプション・前置の環境変数で起動する（要求の受け入れ条件 3・5）
- `~/.bashrc` の読む順（起動定義 → 読み込み器）と Dockerfile の行は変えない。読む順は確定仕様 [shellrc-dir.md](../docs/specifications/shellrc-dir.md) で決めてある。置き場所の alias が devbase の定義に勝つのも、この順で読むからである
- 起動定義は副作用を持たない（alias と補完の登録だけ、という今の注記の考え）。対話シェルの起動を遅くしない
- 起動定義は認証方式を決める環境変数を設定しない（[container-operations.md](../docs/user/container-operations.md) の「gemini の認証方式」）
- base の道具や版は変えない（P1）。イメージに入るファイルの変更は base の建て直しで届き、`devbase up` だけでは届かない（AGENTS.md の落とし穴）。確かめは bash でファイルを source するテストで行い、`devbase up` は打たない（P3）
- 非対話のシェルは `~/.bashrc` を先頭で帰すので、起動定義の変更は非対話の処理（Claude Code の Bash など）に届かない。今と同じである

## 解き方の全体像

```mermaid
flowchart LR
    B["~/.bashrc の末尾"] -->|1. source| A["起動定義<br/>function __devbase_ai_cli_claude { claude 関数があればそれへ、無ければ固定オプション付きで command claude }<br/>alias claude='__devbase_ai_cli_claude'<br/>ほか 5 つ"]
    B -->|2. source| L["読み込み器"]
    L -->|後から同じ名前を定義| U["置き場所<br/>function claude { ... } / unalias claude / alias claude=..."]
    T["利用者が打つ claude"] -->|devbase の alias を展開して振り分け関数へ| A
    A -.->|利用者の claude 関数があれば渡す| U
```

この設計どおりに実装を終えると、起動定義の 6 つの名前は、それぞれ振り分け関数と、その関数へ展開する alias（`alias claude='__devbase_ai_cli_claude'`）の組になる。
振り分け関数は、利用者が同じ名前の関数（`claude`）を定義していればその関数を打った引数だけで呼び、定義していなければ固定オプション付きで実体を起動する（決定 1・5）。
置き場所で `claude() { ... }` と書いた場合は、定義の行の `claude` が alias で振り分け関数の名前へ展開され、利用者の関数が振り分け関数を置き換える。どちらの書き方でも、打った `claude` は利用者の関数を打った引数だけで呼ぶ。
alias が展開されない起動では振り分け関数を通らないので、今の版と同じく実体か利用者の定義が直に起動する。置き場所の `unalias <名前>` と同じ名前の利用者の alias は、今の版と同じ引数で実体を起動する。外す書き方は `unalias <名前> 2>/dev/null` で、今の版・直した版のどちらのコンテナでも同じに効く（決定 3）。
読む順・ファイルの場所・Dockerfile は今のままなので、base を建て直せば利用者は何も書き換えずに直った定義を受け取る。

## 決定の記録

### 決定 1: 置き場所の関数が devbase の定義に勝つよう、alias の展開先を振り分け関数に変える

- 質問: 置き場所の同じ名前の関数が devbase の定義に勝つようにするのに、起動定義の側で何を変えるか
- 選んだ案: 6 つの名前の alias は残し、展開先を名前ごとの振り分け関数（`__devbase_ai_cli_<名前>`）に変える（`alias claude='__devbase_ai_cli_claude'`）。振り分け関数は `declare -F <名前>` で利用者の同じ名前の関数があるかを確かめ、あればその関数を打った引数だけで呼ぶ。無ければ今の alias と同じ固定オプション・実体・前置の環境変数（`claudb` の `CLAUDE_CODE_USE_BEDROCK=1`・`AWS_REGION=us-west-2`）で、`command` を使って実体を起動する。`claudb` と `kiro` の補完の登録はそのまま残す
- 理由: 置き場所の関数は 2 つの書き方のどちらでも勝つ。`function claude { ... }` は名前が展開されずに `claude` 関数になり、振り分け関数がそれを見つけて呼ぶ。`claude() { ... }` は定義の行の `claude` が alias で振り分け関数の名前へ展開されるので、振り分け関数そのものを置き換え、構文の誤りにならない（bash では後から定義した同じ名前の関数が前の定義を置き換える。STD2）。固定オプションが付く条件は「devbase の alias が展開され、利用者の同じ名前の関数が無い」で、alias が展開されない起動の扱いは今の版と変わらない（決定 5）
- 採らなかった案: 6 つの名前そのものを、実体を `command` で呼ぶシェル関数にする（Issue の直し方の案 3）。alias が無くなるので、関数は「devbase の alias を通って呼ばれたか」を知れない。`\claude`・`alias x='\claude'`・`shopt -u expand_aliases`・同じ名前の利用者の alias（`alias claude='claude'`）でも devbase の関数に入り、今は固定オプションなしで起動している経路が確認を省く起動に変わる（決定 5 の採らなかった案も見る）
- 採らなかった案: 環境変数（`DEVBASE_AI_CLI_ALIASES=0` など）で alias を定義しないようにする（設定しない利用者には同じ事象が残り続け、置き場所の関数を置くたびに環境変数も要る。外す手段は決定 3 の 1 つで足りる）
- 採らなかった案: 同じ名前の定義が既にあれば起動定義を作らないようにし、読み込み器を起動定義より先に読む（`~/.bashrc` の読む順を変えるので、確定仕様の約束と Dockerfile の行が変わる。置き場所に `alias claude` を置いた利用者は、後から読む起動定義の判定の書き方しだいで定義が二重になるか消える）
- 採らなかった案: alias のまま、置き場所の読み込みの前に起動定義の alias を外す（読み込み器が起動定義を知ることになり、置き場所に何も置かない利用者の alias まで消える）
- 代償: `type claude` の答えは今と同じく alias で、中身が `claude is aliased to '__devbase_ai_cli_claude'` に変わり、固定オプションが答えに出なくなる。何を起動するかは `declare -f __devbase_ai_cli_claude` で読む。置き場所の関数が勝っているかは `type -t` では見分けられず、打った名前の出力で確かめる。置き場所で `claude() { ... }` と書いた関数は、bash の上では `__devbase_ai_cli_claude` という名前で定義され、`declare -F claude` には現れない。振り分け関数の本文に `"$@"` が入るので、「定義に `$@` を含まない」という今のテストの約束を「振り分け関数が引数を `"$@"` で末尾に渡す」へ置き換える
- 根拠: Value 2（MVV バージョン 1）。STD1・STD2

### 決定 2: 読み直しで止まらない再帰にならないよう、振り分け関数は利用者の関数を `\<名前>` で呼ぶ

- 質問: 振り分け関数の本文で、利用者の同じ名前の関数をどう書いて呼ぶか
- 選んだ案: 本文では `\claude "$@"` のように名前の前にバックスラッシュを置いて呼ぶ。振り分け関数は `function __devbase_ai_cli_<名前> { ...; }` の形で定義する
- 理由: 利用者が `. ~/.bashrc` を打ち直すと、起動定義は devbase の alias が既にある状態で読まれる。本文に `claude "$@"` と書くと、定義を読んだ時点で `claude` が alias で `__devbase_ai_cli_claude` に展開され、利用者の関数があるときに振り分け関数が自分を呼び続ける（手元の bash 5.3.20 で `FUNCNEST=50` を設定して確かめると、関数の入れ子の上限の誤りで止まった。bash 3.2.57 は何も出さずに終わった）。`\claude` は alias で展開されず、呼ぶ時点で利用者の関数を探す（STD1）。振り分け関数の名前は誰も alias にしない名前なので、定義の形は `function` と `name()` のどちらでも読めるが、alias の展開を受けない形にそろえて `function` の形にする
- 採らなかった案: 定義の前に `unalias <名前> 2>/dev/null` を置く（起動定義が利用者の alias を消す副作用を持ち、起動定義は副作用を持たないという今の考えに反する）
- 代償: `function` キーワードは POSIX の sh に無い書き方で、bash でしか読めない。起動定義は今も bash の `~/.bashrc` だけから読まれ、ShellCheck も `shell=bash` で検査するので、読めないシェルは無い。POSIX モード（`set -o posix`）の bash も `function` の形を読む（手元の bash 3.2.57・5.3.20 で確かめた）
- 根拠: Value 2（MVV バージョン 1）。STD1・STD2

### 決定 3: 利用者が devbase の起動定義を外せるよう、外す手段を今の回避と同じ `unalias <名前> 2>/dev/null` にして文書に書く

- 質問: 置き場所で何も置き換えず、devbase の起動定義だけを外したい利用者に、どの手段を用意するか
- 選んだ案: 新しい設定は足さず、置き場所の `*.sh` に `unalias <名前> 2>/dev/null` を書く手段を利用者の文書に載せる。直した版でも、alias を外すと振り分け関数を通らず、打った名前が今の版と同じものを起動する。名前と実体が同じ 4 つ（`claude`・`gemini`・`codex`・`agy`）は実体が固定オプションなしで起動し、`claudb`・`kiro` は同じ名前の実体が無いので `command not found` になることも書く。今の回避（`unalias <名前>`）を置いている利用者は、書き換えなくてよいことも書く
- 理由: 同じアカウントグループのコンテナは、置き場所 `~/.shellrc.d` の実体を共有する。base を建て直す前のコンテナ（今の版）と建て直した後のコンテナ（直した版）が同時に動くことがあり、置き場所の 1 つのファイルが両方で読まれる。`unalias` はどちらの版でも devbase の alias を外し、同じ結果になる。設定を足すと、読む場所・既定値・名前ごとの指定を新たに約束することになる
- 採らなかった案: 外す書き方を `unset -f <名前>` にする（今の版にも直した版にも devbase の `<名前>` 関数は無く、どちらでも何もしない）
- 採らなかった案: 環境変数で起動定義をまとめて、または名前ごとに外す（決定 1 の採らなかった案と同じ理由。加えて、名前ごとの指定は 6 つの変数か一覧の書式を新たに約束することになる）
- 代償: 無し（今の回避の書き方をそのまま案内する）
- 根拠: Value 2（MVV バージョン 1）

### 決定 4: `claudb` が利用者の `claude` の置き換えに巻き込まれないよう、`claudb` は今と同じく `command claude` を呼ぶ

- 質問: 振り分け関数になった後、`claudb` は `claude` を通って起動するか、`command claude` で実体を呼ぶか
- 選んだ案: `claudb` の振り分け関数は、利用者の `claudb` 関数が無ければ `CLAUDE_CODE_USE_BEDROCK=1 AWS_REGION=us-west-2 command claude --dangerously-skip-permissions "$@"` を呼び、`claude` の定義を通らない
- 理由: 今の `claudb` は `command claude` で `claude` の alias を避けており、固定オプションが二重に渡らず、`claude` の定義を変えても `claudb` が変わらない。振り分け関数にしても同じ理由が当てはまる。利用者が置き場所で `claude` を置き換えたとき、`claudb` まで中継などを通るように変わると、利用者が置き換えていない名前の振る舞いが変わる
- 採らなかった案: `claudb` から `claude` を呼ぶ（固定オプションが二重に渡り、利用者が置き換えた `claude` の振る舞いが `claudb` にも及ぶ）
- 代償: `claudb` も置き換えたい利用者は、置き場所で `claudb` を別に定義する
- 根拠: Value 2（MVV バージョン 1）

### 決定 5: 今の版で固定オプションなしに起動している経路が確認を省く起動へ変わらないよう、固定オプションを付ける条件を「devbase の alias が展開されたとき」のまま保つ

- 質問: 今の版で固定オプションなしに実体を起動している経路（置き場所の `unalias <名前>`、同じ名前の利用者の alias、`\claude`、`\claude` へ展開する別名、alias 展開の無効化）を、直した版でどう扱うか
- 選んだ案: 固定オプションを付けるのは、devbase の alias が展開されて振り分け関数が呼ばれ、利用者の同じ名前の関数が無いときだけにする（決定 1 の形）。上の経路はどれも devbase の alias を展開しないので振り分け関数を通らず、今の版と同じものを起動する。今の版から変わるのは、置き場所に同じ名前の関数を置いた場合だけである
- 理由: 今の版で固定オプションが付くのは、devbase の alias が展開されたときだけである。利用者が確認を残すために保存した設定（`~/.shellrc.d` の `unalias`・同じ名前の alias・`\claude` へ展開する別名・`shopt -u expand_aliases`）が、作り直しで確認を省く起動に変わるのは Value 2（作り直しで失わない）に反する。展開先を振り分け関数にすれば、固定オプションを付ける条件が alias の展開そのものに結び付くので、alias の中身の文字列やシェルのモードに依らず今の版と同じ結果になる（下の表）
- 採らなかった案: 6 つの名前を関数にし、同じ名前へ展開するだけの印の alias（`alias claude='claude'`）を置いて、関数が呼ばれた時点で `alias <名前>` の出力が印のままかを確かめる（前の版のこの設計の案）。次の 3 つの理由で採らない。(1) 固定オプションを外すために利用者が保存した `alias claude='claude'` は印と同じ中身になり、見分けられない。今の版では実体が打った引数だけを受け取るが、この案では固定オプションが付く。(2) 印の alias は展開されたかどうかに依らず残るので、`\claude`・`alias claude_confirm='\claude'`・`shopt -u expand_aliases` の起動でも固定オプションが付く。(3) `set -o posix` の後の bash は `alias <名前>` を `alias ` の無い形式（`claude='claude'`）で出すので（手元の bash 3.2.57・5.3.20 で確かめた）、印を見失い、`claudb`・`kiro` が `command not found` になる
- 採らなかった案: 6 つの名前を関数にし、関数が無条件に固定オプションを付ける（今の版の `unalias`・同じ名前の alias・`\claude` などの経路がすべて確認を省く起動に変わる。利用者に設定の書き換えを求めることになり、書き換えない利用者には知らせる手段が `CHANGELOG.md` しか無い）
- 代償: 名前ごとに振り分け関数が 1 つ増え、alias の中身から固定オプションが読めなくなる（決定 1 の代償）。呼ぶたびに `declare -F` を 1 回行う（組み込みで、サブシェルは起こさない）
- 根拠: Value 2（MVV バージョン 1）

置き場所の設定と打ち方ごとの、実体が受け取る引数（`claude a` を打った場合。今の版は main の `ai-cli-aliases.sh`、直した版は上の形の試作を、起動定義 → 読み込み器の順に手元の bash 3.2.57・5.3.20 で source し、受け取った引数を出すスタブで確かめた。2026-12-07）:

| 置き場所の設定・打ち方 | 今の版 | 直した版 |
| --- | --- | --- |
| 何も置かない | `--dangerously-skip-permissions a` | `--dangerously-skip-permissions a` |
| 何も置かず、`set -o posix` の後に打つ | `--dangerously-skip-permissions a` | `--dangerously-skip-permissions a` |
| `unalias claude 2>/dev/null` | `a` | `a` |
| `alias claude='claude --model opus'` | `--model opus a` | `--model opus a` |
| `alias claude='claude'`（引数を加えず同じ名前へ展開する） | `a` | `a` |
| `alias claude_confirm='\claude'` を置き、`claude_confirm a` を打つ | `a` | `a` |
| `shopt -u expand_aliases` | `a` | `a` |
| `function claude { ... }` | 利用者の関数が `--dangerously-skip-permissions a` を受け取る | 利用者の関数が `a` を受け取る |
| `claude() { ... }` | 構文の誤りで関数が作られず、実体が `--dangerously-skip-permissions a` | 利用者の関数が `a` を受け取る |
| `unset -f claude` | `--dangerously-skip-permissions a`（何もしない） | `--dangerously-skip-permissions a`（何もしない） |
| 何も置かずに `\claude a` を打つ | `a` | `a` |
| 何も置かずに `command claude a` を打つ | `a` | `a` |

同じ置き場所を今の版と直した版のコンテナが同時に読む場合は、各行の 2 つの列がそれぞれのコンテナでの結果になる。2 つの列が違うのは、置き場所に利用者の関数を置いた 2 行（直したい不具合）だけである。

`claude` 以外の 5 つの名前も同じ形で、同じ結果になる。ただし `claudb`・`kiro` は同じ名前の実体が無いので、devbase の alias が展開されない行（`unalias`・同じ名前の利用者の alias・`\<名前>`・別名・alias 展開の無効化）では、今の版と同じく `command not found`（終了状態 127）になる。

## 影響と危険

- **働く範囲**: このリポジトリの base イメージと、base を継ぐすべての標準イメージ。スナップショット用のイメージ（`containers/snapshot`）は `ubuntu` から建てて base を継がず、対話シェルの起動定義を持たないので対象外である。利用者の手元には base の建て直し（`devbase build base --no-cache`）と派生イメージの建て直しで届く。`devbase up` だけでは届かない
- **プロジェクトごとに違うもの**: 無し。置き場所は利用者（アカウントグループ）ごとのファイルで受け、devbase の設定も引数も足さない
- **当たるモード**: `standard`（この変更を進める NDF の開発の進め方の区分。要求・設計・詳細設計・計画を設計 Pull Request で承認してから実装する。devbase の起動の振る舞いとは関係しない）
- **置き場所に `function claude` を置いている利用者（NDF の `ndf.sh` を含む）**: 直した後は関数に `--dangerously-skip-permissions` が渡らなくなる。NDF（Claude Code のプラグイン）は `~/.shellrc.d/ndf.sh` に `claude` 関数を置き、claude を NDF の中継（`ndf relay run`）か `command claude` で起動して、打った引数だけを渡す。NDF はこのオプションを自分では付けないので、直した後に NDF を通して起動した claude は権限の確認を求めるようになる（根拠は NDF 11.3.3 の `src/ndf/domains/entry/place.py` の `FUNCTION_LINES`）。これは置き場所の定義が devbase の定義を置き換えるという要求どおりの結果で、オプションを付けるかは置き換えた側（NDF）が決める。NDF 側で付けるかどうかは NDF のリポジトリの課題であり、この変更には含めない
- **alias を通さずに起動している利用者**: 置き場所の `unalias`・同じ名前の alias（引数を加えない `alias claude='claude'` を含む）・`\claude` へ展開する別名・`shopt -u expand_aliases`、端末で打つ `\claude` と `command claude` は、決定 5 のとおり振り分け関数を通らない。書き換えなくても今の版と同じ引数で実体を起動する。同じアカウントグループで今の版と直した版のコンテナが置き場所を共有しても、どちらのコンテナでも同じ引数になる（決定 5 の表）
- **POSIX モードの対話 bash を使う利用者**: 振り分け関数は alias の表示の形式に頼らないので、`set -o posix` の後も 6 つの名前は今と同じ実体を固定オプション付きで起動する
- **確認を省く範囲の変化と人の確認**: この変更は、AI CLI が利用者の確認なしで操作できる範囲（固定オプションが付く場合）を変える。これは NDF の共通原則の C2（認証・認可を変える）に当たるので、自動の承認（MVV 判定で承認ゲートを通す進め方）の対象から外す。人が確認する範囲は、下の表の経路ごとの扱いと実行の結果である（引数は決定 5 の表）。移行の方式（決定 3・5）とこの表は、既存の承認ゲートで人が確認する。設計の Pull Request の承認と、この変更を含む版のリリースの承認である。別の承認の工程は足さない

| 経路 | 扱い | 今の版の結果 | 直した版の結果 |
| --- | --- | --- | --- |
| 何も置かずに打つ（通常モード・POSIX モード） | 残す | 固定オプション付き | 固定オプション付き |
| 置き場所の `unalias <名前>` | 残す | 固定オプションなし（`claudb`・`kiro` は `command not found`） | 同じ |
| 置き場所の同じ名前の alias（引数を加える形・加えない `alias claude='claude'` の形） | 残す | 固定オプションなしで、alias の引数と打った引数（`claudb`・`kiro` は `command not found`） | 同じ |
| 置き場所の、`\<名前>` へ展開する別名（`alias claude_confirm='\claude'` など） | 残す | 固定オプションなし | 同じ |
| 置き場所の `shopt -u expand_aliases` | 残す | 固定オプションなし（`claudb`・`kiro` は `command not found`） | 同じ |
| 端末で打つ `\<名前>`・`command <実体の名前>` | 残す | 固定オプションなし | 同じ |
| 置き場所の同じ名前の関数（`function <名前>`・`<名前>()` の形） | 変える（範囲が狭まる） | 利用者の関数が固定オプションを受け取る。`<名前>()` の形は構文の誤りで、実体が固定オプション付きで起動する | 利用者の関数が打った引数だけを受け取る。固定オプションを付けるかは利用者の関数が決める |

確認を省く範囲が広がる経路は無い。
- **テストの約束の置き換え**: `test_ai_cli_aliases.py` の「定義に `$@` を含まない」2 件と `alias <名前>` で定義を読む 1 件は、alias の展開先が振り分け関数になる形に合わせて書き直す（「テスト設計」）。置き換えずに残すと、正しい実装で落ちる
- **同じファイルを触る別の変更**: 起動定義・読み込み器・2 つのテストのファイルを触る開いた Pull Request は無い（2026-12-07 に、開いた Pull Request ごとの変更したファイルを `gh api repos/devbasex/devbase/pulls/<番号>/files` で確かめた）。`docs/glossary/glossary.json` と `CHANGELOG.md` は並行する Pull Request とぶつかりやすいので、両側の記入を残して解く（AGENTS.md）
- **用語集の文書の作り直し**: この Pull Request で用語を 5 つ足すと、用語集を作る NDF のコマンド（`ndf records glossary render`）が用語集の文書を作り直す。今の版のコマンドは、用語集を分野（コンテキスト。`docs/glossary/glossary.json` の `contexts`）ごとのファイル `docs/glossary/<分野>.md` に分けて出力する。そのため、この Pull Request には既存の 181 語を分けた差分も載る。語の数と中身は変わらない。`docs/glossary.md` は残り、分野ごとのファイルへの索引になる。確定仕様 12 本にあった `docs/glossary.md#<分野>` へのリンク（24 か所）は、分けた後は節を指さなくなるので、同じ Pull Request で `docs/glossary/<分野>.md` へ向け直した。用語集は 1 つの元（`glossary.json`）から作る決まりで、語を足すには作り直しが要り、作り直すと分割も載るので、分割だけを別の Pull Request に分けない

## 用語

| 用語 | 意味 | 用語集への反映 |
| --- | --- | --- |
| AI CLI の起動定義 | base イメージの `/etc/devbase/ai-cli-aliases.sh` が対話の bash に定義する、AI CLI を固定オプション付きで起動する 6 つの名前（`claude`・`claudb`・`gemini`・`codex`・`kiro`・`agy`）。今の版では alias で定義している。この変更で、名前ごとの振り分け関数（`__devbase_ai_cli_<名前>`）と、その関数へ展開する alias の組になる | 追加 |
| 固定オプション | 起動定義が実体の起動に必ず付けるオプション（`--dangerously-skip-permissions`・`--yolo` など）。打った引数はその後ろに並ぶ | 追加 |
| シェルの設定の置き場所 | `~/.shellrc.d`（`DEVBASE_SHELLRC_DIR`）。直下の `*.sh` を、対話の bash の起動時に起動定義の後に読む。作り直しても残る | 追加 |
| 読み込み器 | 置き場所の `*.sh` を名前の順に読み込む devbase のスクリプト（`containers/base/shellrc-dir.sh`。イメージでは `/etc/devbase/shellrc-dir.sh`） | 追加 |
| 実体 | 起動定義が起動する、`PATH` にある本物の CLI のプログラム（alias やシェル関数ではないもの）。`command <名前>` で直に起動できる | 追加 |

## テスト設計

受け入れ条件の番号は要求仕様書のもの。どれも起動定義（と読み込み器）を bash で source するテストで確かめ、Docker を使わない。

| 受け入れ条件・不変条件 | どの振る舞いで縛るか | どう壊したら落ちるべきか |
| --- | --- | --- |
| 1 | 6 つの名前ごとに、置き場所の `function <名前> {}` の後で、打った名前が利用者の関数を打った引数だけで呼ぶ（`type -t` は devbase の alias のため `alias` を返すので、縛りに使わない） | alias の展開先を固定オプション付きの実体に戻すと落ちる。振り分け関数が利用者の関数を確かめずに固定オプション付きで起動すると落ちる |
| 2 | 6 つの名前ごとに、置き場所の `<名前>() {}` が標準エラーを出さずに定義され、1 と同じ結果になる | alias の展開先を固定オプション付きの実体に戻すと、構文の誤りで落ちる |
| 3 | 置き場所が空のとき、6 つの名前が想定した実体を、固定オプション → 打った引数の順で起動する。引数なしでも起動する | 実体の名前・固定オプションの値か順を変えると落ちる。`"$@"` を落とすと落ちる |
| 4 | 空白を含む引数と空の引数が、それぞれ 1 つの引数のまま実体に届く | `"$@"` を `$@` や `$*` にすると落ちる |
| 5 | `claudb` だけが Bedrock と地域の環境を前置し、`gemini` は `GOOGLE_GENAI_USE_VERTEXAI` の値（設定・空・未設定）をそのまま渡す。前置した環境が関数の後のシェルに残らない | 前置を別の名前にも付ける、`export` で書く、起動定義に `GOOGLE_GENAI_USE_VERTEXAI` を書くと落ちる |
| 6・15 | 6 つの名前ごとに、置き場所の `alias <名前>='<名前> --model opus'` が残る。`<名前> a` を打つと、名前と実体が同じ 4 つ（`claude`・`gemini`・`codex`・`agy`）では実体のスタブが `--model opus a` だけを受け取る。`claudb`・`kiro` では実体が起動せず、終了状態 127 になる（今の版と同じ） | 起動定義や読み込み器が置き場所の alias を消すと落ちる。名前そのものを devbase の関数にして、展開後の名前に固定オプションを付けると落ちる |
| 7・16 | 置き場所の `unalias <名前> 2>/dev/null` の後、名前と実体が同じ 4 つ（`claude`・`gemini`・`codex`・`agy`）では打った名前が実体を固定オプションなしで起動し、`claudb`・`kiro` は `command not found`（終了状態 127）になる。同じ置き場所を今の版の起動定義（今の版の 6 行の alias をテストの中に書き写したもの）と読ませても、同じ引数になる。利用者の文書にその書き方がある | 名前そのものを devbase の関数にして固定オプションを付けると落ちる |
| 8 | `command <実体の名前>`（`kiro` は `kiro-cli`）が、置き場所の定義の有無に依らず実体を固定オプションなしで起動する | 起動定義が `PATH` の実体を差し替える形（同名の実行ファイルを置くなど）になると落ちる |
| 9 | 6 つの名前の alias がある対話シェルで起動定義を読み直すと、標準エラーが空で、6 つの振り分け関数が定義され、6 つの名前の alias が振り分け関数を指す。置き場所に `function <名前> {}` を置いたまま読み直しても、打った名前は利用者の関数を 1 回だけ呼ぶ | 振り分け関数の本文で利用者の関数を `\<名前>` でなく `<名前>` で呼ぶと、止まらない再帰で落ちる |
| 10 | `complete -p claudb kiro` が登録を返す | 補完の登録を消すと落ちる |
| 11 | Dockerfile が `/etc/devbase` を作った後に起動定義を `0644` で `COPY` し、`~/.bashrc` の起動定義の行が読み込み器の行より前にある（今のテストを残す） | Dockerfile の行や順を変えると落ちる |
| 12 | 起動定義の実行される行に `GOOGLE_GENAI_USE_VERTEXAI` が無い（今のテストを残す） | 起動定義に書くと落ちる |
| 13 | 手動の読み合わせ: 利用者の文書に、置き換える書き方・外す書き方・`unalias` の回避を書き換えなくてよいこと・`\claude` と `command claude` が今と同じく固定オプションなしで起動することがある | — （実装の Pull Request のレビューで、レビューする人が文書を読んで確かめる） |
| 14 | 全体の pytest・ruff・固有の語の検査・CI の ShellCheck | 起動定義が ShellCheck の指摘を出すと CI が落ちる |
| 17 | 6 つの名前ごとに、次の 4 つの経路で起動する。置き場所の `alias <名前>='<名前>'`（引数を加えない）、置き場所の `alias <名前>_confirm='\<名前>'` を置いて別名を打つ、置き場所の `shopt -u expand_aliases`、何も置かずに `\<名前>` を打つ。どの経路でも、名前と実体が同じ 4 つは実体のスタブが打った引数だけを受け取り、`claudb`・`kiro` は終了状態 127 になる。同じ置き場所と打ち方を、テストの中に書き写した今の版の 6 行の alias で読ませた結果と一致する | 名前そのものを devbase の関数にすると落ちる。同じ名前へ展開する印の alias を確かめる形（決定 5 の採らなかった案）にすると、`alias <名前>='<名前>'` の経路で落ちる |
| 18 | `set -o posix` の後で、置き場所が空のとき 3 と同じ起動になる。`set -o posix` を起動定義を読む前に打った場合と、読んだ後に打った場合の両方 | `alias <名前>` の表示の形式で判定する形にすると落ちる |
| 不変条件（決定 5 の表、「影響と危険」の経路の表） | 表の各経路で、直した版と今の版（テストの中に書き写した 6 行の alias）が同じ引数・終了状態になる。違ってよいのは置き場所に利用者の関数を置いた 2 行だけ | 確認を省く範囲が表と変わると落ちる |

## 設計の結果

詳細設計: [issue-561-design-detail.md](./issue-561-design-detail.md)

| 課題 | 扱い | 統合先 | 触るファイル |
| --- | --- | --- | --- |
| #561 | 実装する | — | `containers/base/ai-cli-aliases.sh`、`tests/containers/test_ai_cli_aliases.py`、`tests/containers/test_shellrc_dir.py`、`docs/specifications/ai-cli-alias-loading.md`、`docs/specifications/shellrc-dir.md`、`docs/user/container-operations.md`、`CHANGELOG.md` |

## 未確認のまま残ること

| 項目 | 内容 |
| --- | --- |
| 建て直した base での振る舞い | イメージの中の bash（ubuntu:26.04 の bash）で、置き場所の関数が devbase の定義に勝つことは、base を建て直すまで確かめられない。手元の bash 3.2.57・5.3.20 で同じ振る舞いを確かめてある（要求仕様書の前提 1）。リリース後に、建て直した端末で要求仕様書の「検証手段」の手動確認の手順で確かめる。`type -t` は利用者の関数を置いても `alias` を返すので、利用者の関数だけが出す出力で確かめる |

## 外部の調査

| 種類 | 調べるか | 理由 |
| --- | --- | --- |
| 標準・仕様 | 調べる | alias と関数の展開の順と、関数を定義する 2 つの形の違いは bash の仕様で決まる |
| 主要な製品 | 調べない | 他の開発環境の基盤が AI CLI の起動をどう定義するかは、bash の展開の規則で決まる解き方を変えない |
| ライブラリとサービス | 調べない | 使う道具は bash の組み込みだけで、足す依存は無い（P1 にも当たらない） |

### 標準・仕様

| # | 標準・仕様 | 何を定めているか | 設計への反映 | 出典 |
| --- | --- | --- | --- | --- |
| STD1 | GNU Bash の手引き（man bash）の ALIASES | alias はコマンドを読んだ時点で展開し、実行の時点ではない。関数の定義もコマンドなので、定義を読んだ時点で alias が展開される。「ほとんどの用途で、alias より関数が望ましい」 | 根本原因の説明と決定 1 | `man /opt/homebrew/share/man/man1/bash.1` の ALIASES（bash 5.3.20、2026-12-07） |
| STD2 | 同じ手引きの Shell Function Definitions | 関数は `fname () compound-command` と `function fname [()] compound-command` の 2 つの形で定義できる。`command` は関数を探さずに組み込みか `PATH` の実体を起動する | 決定 1（`command` で実体を呼ぶ。置き場所の `claude()` の定義の行が alias で振り分け関数の名前へ展開され、振り分け関数を置き換える）と決定 2（`function` の形・`\<名前>` で呼ぶ）。今の版の alias がある状態で `name()` が構文の誤りになることと、振り分け関数の alias がある状態で `claude()` が誤りを出さずに振り分け関数を置き換えることを、手元の bash 3.2.57・5.3.20 で確かめた | 同じ man の FUNCTIONS・`command` の項（2026-12-07）。確かめの起動は `bash -c "shopt -s expand_aliases; alias claude='echo ALIAS'; . <定義のファイル>"` |

調べた量: 候補 2 件・取得の試み 3 回。
