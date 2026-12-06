# AI CLI の起動定義: `~/.shellrc.d` に置いた同じ名前の関数が devbase の定義より勝つようにする（#561）

元の Issue: https://github.com/devbasex/devbase/issues/561

## 何が起きたか

この文書では、次の呼び名を使う（末尾の「用語」にも置く）。

- 起動定義: AI CLI を固定のオプション付きで起動する devbase の定義（`/etc/devbase/ai-cli-aliases.sh`）
- 置き場所: 利用者が自分のシェルの設定を置くディレクトリ `~/.shellrc.d`
- 読み込み器: 置き場所の `*.sh` を順に読み込む devbase のスクリプト（`/etc/devbase/shellrc-dir.sh`）

今の devbase では、開発コンテナの対話シェルで、利用者やツールが置き場所の `*.sh` に `claude` という名前の関数を置いても、
端末で打つ `claude` は、利用者の関数を利用者が打った引数だけで呼ぶ形にならない。関数に devbase のオプションが足されるか、書き方によっては関数そのものが作られない。
今の base イメージは、起動定義で `alias claude='claude --dangerously-skip-permissions'` を定義している。
bash は関数より先に alias を展開するので、この alias が利用者の関数より先に効く。

実際に当たったのは、Claude Code のプラグイン（NDF）が `~/.shellrc.d/ndf.sh` に置く `claude` 関数である。この関数は、claude を直接起動せず、
NDF の仕組み `ndf relay run` を通して起動する。利用者は今、`~/.shellrc.d/unalias-claude.sh` に `unalias claude` を置いて回避している。
この回避は利用者が自分で見つけたもので、今の devbase には、alias を外す・差し替える手段として用意し文書に書いたものが無い。`claudb`・`gemini`・`codex`・`kiro`・`agy`
も、今は同じ定義の仕方である。

## 種類

不具合。確定仕様 [shellrc-dir.md](../docs/specifications/shellrc-dir.md) は、置き場所を起動定義の後に読む理由を「置き場所の定義が devbase の定義より勝つようにする」と書いている。
関数を置いた場合は、この理由のとおりに動いていない。

## 今の姿

- base イメージの `~/.bashrc` は、`. /etc/devbase/ai-cli-aliases.sh` の行の後に `. /etc/devbase/shellrc-dir.sh` の行を持つ。
  後に読む理由は「置き場所の定義が devbase の定義より勝つようにする」である。
  根拠は `containers/base/Dockerfile` の `~/.bashrc` を書く `RUN` と、[shellrc-dir.md](../docs/specifications/shellrc-dir.md) の「読むもの・読む順」にある
- 起動定義（`containers/base/ai-cli-aliases.sh`）は 6 つの名前を alias で定義する。振る舞いは
  `tests/containers/test_ai_cli_aliases.py` が固定している（[container-operations.md の「AI CLI の起動定義」](../docs/user/container-operations.md)）
- 確定仕様は、置き場所の定義が勝つ例として同じ名前の **alias** だけを挙げ、関数の場合を書いていない。
  読む順を決めた理由は定義の種類を分けていないので、この課題は関数でも勝つことを約束の内と読み、不具合として扱う

根本原因: bash は、コマンドの位置の語を読んだ時点で alias を展開し、関数を探すのはその後である。起動定義が alias のため、
後から読む置き場所で同じ名前の**関数**を定義しても、alias の展開が先に起き、利用者の定義が devbase の定義を置き換えられない。
手元の bash 3.2.57 と 5.3.20 で確かめた結果は次のとおりである（下の「事象」）。

- `function claude { ... }` の形の関数は呼ばれるが、alias の展開で `--dangerously-skip-permissions` が先頭の引数に足される。
  利用者はこのオプションを外せない
- `claude() { ... }` の形で定義すると、定義の行そのものが alias で展開され、構文の誤りになる。関数は作られない
- `type claude` は `claude is aliased to ...` と答える

## 事象

置き場所に関数を置き、起動定義 → 読み込み器の順で読ませた（`PATH` の先頭に、受け取った引数を出すスタブの `claude` を置いた）。

```console
$ cat rc/x.sh
function claude { echo "wrapped: $*"; }
$ DEVBASE_SHELLRC_DIR=rc bash -c 'shopt -s expand_aliases; . containers/base/ai-cli-aliases.sh; . containers/base/shellrc-dir.sh
type claude | head -1
claude hi'
claude is aliased to `claude --dangerously-skip-permissions'
wrapped: --dangerously-skip-permissions hi
```

```console
$ cat rc/x.sh
claude() { echo "wrapped2: $*"; }
$ （同じ起動）
rc/x.sh: line 1: syntax error near unexpected token `('
rc/x.sh: line 1: `claude() { echo "wrapped2: $*"; }'
claude is aliased to `claude --dangerously-skip-permissions'
REAL: --dangerously-skip-permissions hi
```

## 期待する結果

置き場所で同じ名前の関数を定義すると、~~`type claude` が `claude is a function` と答え、~~打った `claude` は利用者の関数だけを、
打った引数だけで呼ぶ。根拠は「今の姿」の、置き場所の定義が devbase の定義より勝つという約束である。
（2026-12-07、設計レビューの指摘で `type claude` の答えを期待から外した。理由は受け入れ条件 1 の変更と同じ）

## 再現手順

1. 開発コンテナの対話シェルで、`~/.shellrc.d/x.sh` に `function claude { echo wrapped; }` を置く
2. 新しい対話シェルを開き、`type claude` を打つ
3. `claude` を打つ（`wrapped` は出るが、関数には `--dangerously-skip-permissions` が渡る）

コンテナを使わない再現は「事象」の 2 つの起動のとおり（毎回起きる）。

## 環境

- 報告: 開発コンテナ（base イメージ。`/etc/devbase/ai-cli-aliases.sh` の更新日 2026-09-26）、Docker 29.10.1、Docker Compose v5.8.1、bash
- 再現: main の 7560be7 の `containers/base/ai-cli-aliases.sh`・`shellrc-dir.sh` を、macOS の bash 3.2.57 と 5.3.20 で source した

## なぜ困るか

- `~/.shellrc.d` は、作り直しても残る利用者の設定の置き場所として用意したものである（MVV の Value 2「作り直しで失わない」）。
  そこで定義した `claude` などの関数が devbase の定義を置き換えられないと、ツールのラッパー（NDF の中継など）を素直に置けない
- 今の回避（`unalias claude` を置く）は利用者が自分で見つける必要があり、devbase の文書に手段が無い。回避を知らない利用者には、
  ラッパーへ意図しないオプションが渡り続ける。`name() {}` の形で書いた利用者は、構文の誤りが出て関数そのものが作られない
- 同じ形の定義が 6 つあり、`gemini`・`codex` などのラッパーを置こうとする利用者も同じところで止まる

## 目的

- この課題では、置き場所に置いた同じ名前の定義（関数・alias のどちらでも）が、devbase の起動定義を置き換えられるようにする（作り直しても残る利用者の設定を、devbase の既定より優先するため）
- 利用者が devbase の起動定義を外す手段を、devbase の文書で示すようにする（回避を利用者が自分で探さずに済むようにするため）
- 置き場所で何も定義しない利用者には、今と同じ起動（同じ実体・同じ固定オプション・同じ前置の環境変数）を保つ（既定の使い勝手を変えないため）。
  実体は `PATH` にある本物の CLI のプログラム、前置の環境変数はコマンドの前に付けて渡す環境変数を指す

## 対象範囲

含む:
- 起動定義の 6 つの名前（`claude`・`claudb`・`gemini`・`codex`・`kiro`・`agy`）の定義の仕方
- 起動定義の振る舞いを固定するテスト（`tests/containers/test_ai_cli_aliases.py`）と、起動定義と読み込み器の組み合わせを固定するテスト（`tests/containers/test_shellrc_dir.py`）
- 確定仕様（`docs/specifications/shellrc-dir.md`・`docs/specifications/ai-cli-alias-loading.md`）と利用者の文書（`docs/user/container-operations.md` の AI CLI の節）
- `CHANGELOG.md` の `[Unreleased]`

含まない:
- 起動定義の固定オプション・実体・前置の環境変数の値を変えること（この課題は定義の仕方の問題で、何を付けて起動するかは変えない）
- 起動定義と読み込み器を `~/.bashrc` で読む順を変えること（後に読む置き場所が勝つという今の約束で直せるため）
- NDF の `ndf.sh` の `claude` 関数の中身（別のリポジトリ。直した後にそちらへ要ることがあれば、それは NDF 側の課題である）
- zsh などほかのシェル（起動定義も読み込み器も bash の `~/.bashrc` だけから読む）
- 非対話のシェル（Claude Code の Bash など）での振る舞い（`~/.bashrc` は非対話のシェルでは先頭で帰り、起動定義を読まない。今と変わらない）

## 前提

- 前提 1: base イメージの `/bin/bash` は bash 4 以上である。手元の 3.2.57 と 5.3.20 の両方で同じに動く書き方なら、イメージの bash でも同じに動くとみなす
- 前提 2: 起動定義のファイルは、テストでは対話シェル相当（`shopt -s expand_aliases`）で source して確かめられ、イメージで読まれるファイルと同じ中身である（`Dockerfile` が `COPY` するだけ）

## 受け入れ条件

- ~~1. 置き場所の `*.sh` で 6 つの名前のどれかを `function <名前> { ...; }` の形の関数で定義すると、起動定義 → 読み込み器の順に読んだ対話シェル相当で、`type -t <名前>` が `function` を返し、`<名前> alpha beta` がその関数を引数 `alpha beta` だけで呼ぶ（devbase の固定オプションが足されない）~~ → 「`type -t <名前>` が `function` を返し」を外す（2026-12-07、設計レビューの指摘で、今の版の置き場所の設定を保つための印の alias を設計に足したため。`type -t` は `alias` を返す）
- [ ] 1. 置き場所の `*.sh` で 6 つの名前のどれかを `function <名前> { ...; }` の形の関数で定義すると、起動定義 → 読み込み器の順に読んだ対話シェル相当で、`<名前> alpha beta` がその関数を引数 `alpha beta` だけで呼ぶ（devbase の固定オプションが足されない）
- [ ] 2. 同じ定義を `<名前>() { ...; }` の形で書いても、読み込みの標準エラーが空で、1 と同じ結果になる
- [ ] 3. 置き場所で何も定義しないとき、6 つの名前はそれぞれ今と同じ実体を起動する。今と同じ固定オプションの後ろに、打った引数をその順で並べる（名前ごとの起動は下の表）。引数なしでも固定オプションだけで起動する
- [ ] 4. 3 の起動で、空白を含む引数と空の引数が、それぞれ 1 つの引数のまま実体に届く（`claude "a b" ""` の実体は `--dangerously-skip-permissions`・`a b`・空 の 3 つを受け取る）
- [ ] 5. `claudb` 以外は起動するときに環境変数を足さず、`gemini` は `GOOGLE_GENAI_USE_VERTEXAI` を足しも引きもしない（設定した値・空・未設定がそのまま届く）
- [ ] 6. 置き場所で同じ名前の alias を定義すると、その alias が残り、打った名前は alias のとおりに展開される（今の約束を壊さない）
- ~~7. 置き場所で devbase の定義を外す手段（設計が決める 1 つの書き方）を書くと、その名前の devbase の定義が無くなる。~~ → 「devbase の定義が無くなる」を「devbase の固定オプションが付かなくなる」へ変える（2026-12-07、設計レビューの指摘で、外す書き方を今の版と直した版の両方で効く `unalias` にしたため。直した版では devbase の関数は残り、固定オプションを付けない。下の条件の続きは変えない）
- [ ] 7. 置き場所で devbase の定義を外す手段（設計が決める 1 つの書き方）を書くと、その名前に devbase の固定オプションが付かなくなる。名前と実体が同じ 4 つ（`claude`・`gemini`・`codex`・`agy`）では、打った名前が実体を固定オプションなしで起動する。`claudb`・`kiro` は同じ名前の実体が無いので、外すと `command not found` になる。その書き方は利用者の文書に載っている
- [ ] 8. `command <実体の名前>`（`command claude`・`command kiro-cli` など）は、置き場所の定義の有無に依らず、実体を固定オプションなしで起動する（利用者の文書の「素の CLI を使いたいときは `command` を前置」を壊さない）
- [ ] 9. 起動定義を、同じ名前の alias が既にある対話シェルで読み直しても（`. ~/.bashrc` を打ち直した場合に当たる）、標準エラーが空で、6 つの名前の定義がすべて作られる
- [ ] 10. `claudb` と `kiro` の補完の登録（`complete -o default`）が今と同じに残る
- [ ] 11. 起動定義のファイルは今と同じく、`/etc/devbase/ai-cli-aliases.sh` に `0644` で置かれ、`~/.bashrc` から読み込み器より前に読まれる（`Dockerfile` の今の行が変わらない）
- [ ] 12. 起動定義は認証方式を決める環境変数（`GOOGLE_GENAI_USE_VERTEXAI` など）を設定しない（今の約束を壊さない）
- [ ] 13. 利用者の文書（`docs/user/container-operations.md`）が、起動定義を置き場所で置き換える書き方と外す書き方を示し、今の回避（`unalias`）を置いている利用者に、この修正の後で何が変わり、設定をどう書き換えるかを書いている
- [ ] 14. 全体のテスト・CI と同じ lint・固有の語の検査・`containers/base/` の ShellCheck が通る
- ~~15. 置き場所で同じ名前へ展開する alias（`alias claude='claude --model opus'` など）を定義した利用者が `claude a` を打つと、実体は今と同じく alias の引数と打った引数（`--model opus a`）だけを受け取り、devbase の固定オプションは付かない（2026-12-07、設計レビューの指摘で追加）~~ → 6 つの名前のうち `claudb`・`kiro` の結果を書き足す（2026-12-07、設計レビューの指摘で。この 2 つは同じ名前の実体が無く、今の版でも alias を展開した後に `command not found` になる。テスト設計と詳細設計で期待が食い違っていた）
- [ ] 15. 置き場所で同じ名前へ展開する alias（`alias claude='claude --model opus'` など）を定義した利用者が `<名前> a` を打つと、devbase の固定オプションは付かない。名前と実体が同じ 4 つ（`claude`・`gemini`・`codex`・`agy`）では、実体は今と同じく alias の引数と打った引数（`--model opus a`）だけを受け取る。`claudb`・`kiro` では、今と同じく実体が起動せず `command not found`（終了状態 127）になる
- [ ] 16. 7 の外す書き方は、同じ置き場所を今の版（alias の起動定義）と直した版のコンテナが読んでも、どちらでも実体を固定オプションなしで起動する。今の版の回避（`unalias <名前>`）を置いている利用者は、書き換えなくても直した版で同じ引数になる（2026-12-07、設計レビューの指摘で追加。同じアカウントグループのコンテナは置き場所を共有するため）
- [ ] 17. 今の版で devbase の alias を通さずに起動している次の経路は、直した版でも今と同じ引数で起動し、devbase の固定オプションが付かない。置き場所の引数を加えない同じ名前の alias（`alias claude='claude'`）、置き場所の `\<名前>` へ展開する別名（`alias claude_confirm='\claude'`）、置き場所の `shopt -u expand_aliases`、端末で打つ `\<名前>`。名前と実体が同じ 4 つは実体が打った引数だけを受け取り、`claudb`・`kiro` は今と同じく `command not found` になる（2026-12-07、設計レビューの指摘で追加。利用者が確認を残すために保存した設定が、作り直しで確認を省く起動に変わらないようにするため）
- [ ] 18. 対話の bash を POSIX モード（`set -o posix`）で使っても、置き場所で何も定義しないときの 6 つの名前の起動は 3 と同じになる（2026-12-07、設計レビューの指摘で追加。今の版は POSIX モードでも 3 のとおりに起動する）

受け入れ条件 3 の名前ごとの起動（今の起動定義と同じ）:

| 名前 | 起動するもの |
| --- | --- |
| `claude` | `claude --dangerously-skip-permissions` |
| `claudb` | `CLAUDE_CODE_USE_BEDROCK=1`・`AWS_REGION=us-west-2` を前置した `claude --dangerously-skip-permissions` |
| `gemini` | `gemini --yolo` |
| `codex` | `codex --dangerously-bypass-approvals-and-sandbox` |
| `kiro` | `kiro-cli chat --trust-all-tools` |
| `agy` | `agy --dangerously-skip-permissions` |

## 影響

| 対象 | 影響 |
| --- | --- |
| 公開インタフェース | 変わる。対話シェルで打つ 6 つの名前の起動定義（`type` の答え・置き場所の定義との優先）。置き場所で何も定義しない利用者の起動は変わらない |
| 今の不具合の深刻さ | 今の devbase では、置き場所に同じ名前の関数を置いた利用者（NDF の `ndf relay run` を通す利用者など）は、関数に意図しないオプションが渡り、外せない。`name() {}` の形で書いた利用者は関数そのものが作られない。今の回避は `~/.shellrc.d` に `unalias <名前>` を置くこと |
| データ | 無し |
| 直した後に変わる振る舞い（関数を置いた利用者） | 置き場所に `function claude` を置いている利用者は、直した後は関数に `--dangerously-skip-permissions` が自動では渡らなくなる。NDF の `ndf.sh` の関数もこのオプションを自分では付けないので、NDF を通して起動した claude は権限の確認を求めるようになる。オプションを付け続けるかは NDF の側で決めることで、この課題の範囲の外である |
| ~~直した後に変わる振る舞い（`unalias` で回避した利用者）~~ | ~~置き場所に `unalias claude` を置いている利用者は、直した後はその行で devbase の定義を外せなくなり、`claude` に固定オプションが再び付く。~~ → 2026-12-07、設計レビューの指摘で受け入れ条件 16 を足し、変わらないことにした。下の行を見る |
| 直した後も変わらない振る舞い（`unalias` で回避した利用者・同じ名前の alias で置き換えた利用者） | 置き場所の `unalias claude` と `alias claude='claude --model opus'` などは、書き換えなくても直した後に今と同じ引数で実体を起動する（受け入れ条件 15・16）。確認を残すために利用者が保存した設定が、建て直しで確認を省く起動に変わらない |
| ~~直した後に変わる振る舞い（`\claude` で alias を避けていた利用者）~~ | ~~今は `\claude` で実体を固定オプションなしで起動できる。直した後は devbase の関数を通り、固定オプションが付く。素の CLI は `command claude` で起動する。利用者の文書と `CHANGELOG.md` に書く~~ → 2026-12-07、設計レビューの指摘で受け入れ条件 17 を足し、変わらないことにした。下の行を見る |
| 直した後も変わらない振る舞い（devbase の alias を通さずに起動している利用者） | `\claude`、`\claude` へ展開する別名、引数を加えない同じ名前の alias（`alias claude='claude'`）、`shopt -u expand_aliases` は、直した後も今と同じく実体を固定オプションなしで起動する（受け入れ条件 17）。POSIX モードの対話 bash でも、何も定義しない利用者の起動は変わらない（受け入れ条件 18） |

## 用語

| 用語 | 意味 |
| --- | --- |
| AI CLI の起動定義 | base イメージの `/etc/devbase/ai-cli-aliases.sh` が対話シェルに定義する、AI CLI を固定オプション付きで起動する 6 つの名前（`claude`・`claudb`・`gemini`・`codex`・`kiro`・`agy`） |
| シェルの設定の置き場所 | `~/.shellrc.d`（`DEVBASE_SHELLRC_DIR`）。直下の `*.sh` を、対話の bash の起動時に起動定義の後に読む。作り直しても残る |
| 読み込み器 | 置き場所の `*.sh` を名前の順に読み込む devbase のスクリプト（`containers/base/shellrc-dir.sh`。イメージでは `/etc/devbase/shellrc-dir.sh`） |
| 実体 | 起動定義が起動する、`PATH` にある本物の CLI のプログラム（alias や関数ではないもの） |

## ドメインイベント

| # | イベント | 引き金 | 失敗したとき | 順序の前提 |
| --- | --- | --- | --- | --- |
| E1 | 対話の bash が起動定義を読んだ | 利用者が対話シェルを開いた（`devbase login`・tmux の窓） | ファイルが読めなければ 6 つの名前が定義されず、素の CLI が起動する（今と同じ） | — |
| E2 | 読み込み器が置き場所の `*.sh` を読んだ | E1 の直後の `~/.bashrc` の行 | 構文の誤りのあるファイルは標準エラーに出し、後ろのファイルを読む（今の約束） | E1 |
| E3 | 利用者が 6 つの名前のどれかを打った | 利用者の入力 | 実体が `PATH` に無ければ `command not found`（今と同じ） | E2 |
| E4 | 利用者が `. ~/.bashrc` を打ち直した | 利用者の入力 | 起動定義を関数にしたとき、書き方によっては、同じ名前の alias がある状態での読み直しが構文の誤りを出すおそれがある（今の alias の起動定義では起きない。受け入れ条件 9 で防ぐ） | E2 |

## 検証手段

| 項目 | 手段 |
| --- | --- |
| テスト | `env -u DEVBASE_ROOT uv run --locked pytest tests/ -q`（起動定義と読み込み器を bash で source するテスト。Docker を使わない） |
| 静的解析・型検査 | `uvx ruff check --select=E9,F63,F7,F82 lib`、`python3 .github/scripts/proper_term_check.py`、CI の ShellCheck（`containers/base/ai-cli-aliases.sh` を含む） |
| 手動確認 | 建て直したイメージで、置き場所の関数が devbase の定義に勝つことを確かめる（受け入れ条件 1 のイメージでの確かめ）。建て直しが要るので、リリース後に、建て直した端末で行う。`devbase up` は打たない。手順は下の表 |

手動確認の手順（使い捨てのコンテナで行う）:

| 順 | すること | 確かめること |
| --- | --- | --- |
| 1 | `docker run --rm -it --entrypoint bash <建て直した base イメージ>` で使い捨てのコンテナを開く。イメージの既定の利用者で対話の bash が開く | — |
| 2 | `mkdir -p "$DEVBASE_SHELLRC_DIR"` を打つ。`--entrypoint bash` は置き場所を用意する起動の処理（entrypoint）を飛ばすので、環境変数 `DEVBASE_SHELLRC_DIR` は設定されているが、ディレクトリはまだ無い | — |
| 3 | `printf '%s\n' 'function claude { echo wrapped "$@"; }' > "$DEVBASE_SHELLRC_DIR/check.sh"` で、検証用の `.sh` を置き場所に置く | — |
| 4 | `bash -i` で新しい対話の bash を開き、`claude a` を打つ | `wrapped a` だけが出る。`--dangerously-skip-permissions` が出ないこと。`type -t claude` は devbase の定義でも利用者の関数でも区別が付かないので使わない |
| 5 | `exit` を 2 回打ってコンテナを閉じる（`--rm` で消える） | — |

## リリース後の確認の計画

| 条件 | 確かめに使う devbase の版 | 確かめる時点 |
| --- | --- | --- |
| `1. 置き場所の関数が勝つ`（建て直したイメージで、上の「手動確認の手順」の表のとおり） | この修正を含めて配った版（base を建て直したイメージ） | このリリースの後（base を建て直した後） |

## 前提とする取り決め

| 項目 | 参照先 / 決めたこと |
| --- | --- |
| プロジェクト構造 | [AGENTS.md](../AGENTS.md) の「このリポジトリ」。イメージに入るファイルの変更は `devbase up` だけでは反映されない（「落とし穴」） |
| コーディング規約 | 起動定義の冒頭の注記と [ci-checks.md](../docs/specifications/ci-checks.md) の ShellCheck の抑止の表 |
| テスト戦略 | 起動定義と読み込み器はファイルを bash で source する単体のテストで固定する（今の `test_ai_cli_aliases.py`・`test_shellrc_dir.py` と同じ方式）。イメージの中の確かめは手動確認に置く |

## 境界

| 区分 | 内容 |
| --- | --- |
| 常に行う | 全体のテスト・lint・固有の語の検査、起動定義の ShellCheck |
| 確認してから行う | base の建て直し（手元のディスクを `docker system df` と `df -h /System/Volumes/Data` で見てから。設計の段階では行わない） |
| 行わない | `devbase up`（P3）。base に入れる道具や版を変えること（P1） |

## 起票者の推定

| # | 条件 | 推した出所 | この要求での扱い |
| --- | --- | --- | --- |
| S1 | `claudb`・`codex`・`gemini`・`kiro`・`agy` にも同じ問題がある | Issue 本文の「直し方の案」の末尾 | 受け入れ条件 1〜3（6 つの名前すべてを対象にする） |
| S2 | alias が残っていると、端末で打つ `claude` は関数を通らず本物の claude を直接起動する | Issue 本文の「概要」 | 採らない。`function claude {}` の形では関数は呼ばれ、固定オプションが足される。`claude() {}` の形では関数が作られず本物が起動する（「事象」で確かめた） |
| S3 | 少なくとも、alias を使わないことを設定（env など）で選べる | Issue 本文の「期待した動作」 | 受け入れ条件 7（外す手段を 1 つ用意して文書に書く）。手段が環境変数かは設計が決める |
| S4 | 回避すると `--dangerously-skip-permissions` も自動では付かなくなる | Issue 本文の「実際の動作」 | 前提とせず影響に書く。置き場所の定義が devbase の定義を置き換えるとき、固定オプションを付けるかは置き換えた利用者の定義が決める |

## リクエスト（原文）

<details>
<summary>Issue #561 の本文</summary>

> ## 概要
>
> `/etc/devbase/ai-cli-aliases.sh` が `alias claude='claude --dangerously-skip-permissions'` を定義している。bash は関数より先に alias を展開するので、利用者やツールが `~/.shellrc.d/*.sh` で定義した `claude` 関数が効かない。利用者側で alias を外す・差し替える方法が用意されていない。
>
> 実際に当たった例: Claude Code のプラグイン（NDF）のラッパーは、`~/.shellrc.d/ndf.sh` に `claude` 関数（`ndf relay run` を通して起動する）を置く。alias が残っていると、端末で打つ `claude` はこの関数を通らず、本物の claude を直接起動する。
>
> ## 再現手順
>
> 1. 開発コンテナの対話シェルで、`~/.shellrc.d/x.sh` に `function claude { echo wrapped; }` を置く
> 2. 新しい対話シェルを開き、`type claude` を打つ
>
> ## 期待した動作
>
> `claude is a function` になる。少なくとも、alias を使わないことを設定（env など）で選べる。
>
> ## 実際の動作
>
> `claude is aliased to 'claude --dangerously-skip-permissions'` になり、関数は呼ばれない。
>
> （`bash -ixc true` で見た読み込みの順、今の回避 `unalias claude 2>/dev/null || true`、回避すると `--dangerously-skip-permissions` も自動では付かなくなること）
>
> ## 直し方の案
>
> いずれか（組み合わせも可）:
>
> 1. 環境変数（例 `DEVBASE_AI_CLI_ALIASES=0`、または CLI ごとに外す指定）で、`ai-cli-aliases.sh` の alias を定義しないようにする
> 2. 同名の関数か alias が既にあれば定義しない（`declare -F claude`・`alias claude` で確かめる）。ただし `~/.shellrc.d` は後から読まれるので、効かせるには読み込みの順を入れ替える必要がある
> 3. alias をやめて、`command claude --dangerously-skip-permissions "$@"` を呼ぶ関数にする。`~/.shellrc.d` で同名の関数を定義すれば上書きできる（後に定義した関数が勝つ）
>
> `claudb`・`codex`・`gemini`・`kiro`・`agy` にも同じ問題がある。
>
> ## 環境
>
> 開発コンテナ（base イメージ。`/etc/devbase/ai-cli-aliases.sh` の更新日 2026-09-26）/ Docker 29.10.1 / Docker Compose v5.8.1 / シェル: bash。関連: #253

</details>

（書き手: 起票者、日付: 2026-12-06。本文の書き方と経緯から、利用者の環境で当たった事象を AI が起票したものと読んだ）

> 課題: #561（ai-cli-aliases.sh の alias claude が ~/.shellrc.d の claude 関数を上書きし、利用者が外せない）。Issue の直し方の案は 3 つ。設計で比べて決定に書く。

（書き手: AI の起動指示（conductor）、日付: 2026-12-07）
