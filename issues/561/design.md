# AI CLI の起動定義: 利用者やツールが置いた同じ名前の定義が効くようにする（#561）

> この文書は設計時点の記録である。`claude` の起動定義は、PR #565（ https://github.com/devbasex/devbase/pull/565 ）で廃止した。現在の振る舞いは確定仕様 [ai-cli-alias-loading.md](../../docs/specifications/ai-cli-alias-loading.md) にある。

これまで、base イメージの起動定義は `claude` などを alias で定義していた。そのため、利用者やツールが置き場所（`~/.shellrc.d/`。作り直しても残るシェルの設定を置くディレクトリ）に置いた同じ名前の関数は呼ばれなかった。この設計は、`claude` の起動定義を廃止し、確認プロンプトの扱いを Claude Code の設定に任せることを推奨する。廃止するかは認証・認可に関わるため、設計承認ゲートで人が決める。退けたときは `claude` も関数にして、今のオプションを付け続ける（「人へ残す判断」）。残る 5 つ（`claudb`・`gemini`・`codex`・`kiro`・`agy`）は alias から関数に変え、置き場所の関数が後から上書きできるようにする。環境変数で外す案・読む順を入れ替える案・`claude` を関数として残す案は「決定の記録」に、Bash と Claude Code の一次情報は末尾の「外部の調査」にある。

## 今の姿

何が起きたか・目的・受け入れ条件は要求仕様書（[issue-561-requirements.md](requirements.md)。要求の正）にある。この文書は「どう解くか」と「なぜその解き方か」だけを書く。

```mermaid
flowchart LR
    R["~/.bashrc"] -->|1. 読む| A["起動定義<br/>/etc/devbase/ai-cli-aliases.sh<br/>alias claude / claudb / gemini<br/>codex / kiro / agy"]
    R -->|2. 読む| L["読み込み器<br/>/etc/devbase/shellrc-dir.sh"]
    L --> D["置き場所 ~/.shellrc.d/*.sh<br/>例: ndf.sh の function claude"]
    U["利用者が claude を打つ"] -->|alias が関数より先に展開される| X["claude --dangerously-skip-permissions<br/>（ndf.sh の関数を通らない）"]
```

- 起動定義は 6 つの alias で、`~/.bashrc` が置き場所の読み込み器より先に読む。読む順は
  [shellrc-dir.md](../../docs/specifications/shellrc-dir.md) が外部に公開した仕様として定め、「同じ名前の alias は置き場所の定義が勝つ」と書く
- bash は単純コマンドの先頭の語を alias として先に置き換え、関数の検索はその後に行う（STD1・STD2）。読む順を後にしても、
  置き場所の**関数**は起動定義の alias に勝てない。alias のある名前で `claude() { ... }` と書くと、定義の行の `claude` が置き換わって構文の誤りになる
- `claude` の確認プロンプトは、Claude Code の利用者の設定 `~/.claude/settings.json` の `permissions.defaultMode: "bypassPermissions"` でも省ける（PRD1）。
  `~/.claude/settings.json` は全コンテナ共通のボリュームにあり（`containers/base/entrypoint.sh` の `DEVBASE_SHARED_CLAUDE_SETTINGS`）、作り直しでも残る。
  イメージは hooks だけを書いた `settings.json` を、共通の側にまだ無いときだけ写す（`devbase_seed_entry`）
- 起動定義は対話シェルでだけ読まれる。`claude -p` を起動するスクリプト、VS Code の Claude Code の拡張、NDF の中継の中の起動には、今も alias は効いていない

## 文脈と制約

- 置き場所の読み込み器と、起動定義の後に読む順（`shellrc-dir.md` が外部に公開した仕様）を変えない
- 起動定義のファイルのパス `/etc/devbase/ai-cli-aliases.sh` と、`~/.bashrc` の読み込みの 2 行を変えない（`ai-cli-alias-loading.md` が定めるファイルのパーミッション、`/etc/devbase` の `0755` とファイルの `0644` も変えない）
- 起動定義はシェルの組み込みだけで書き、外部コマンドもサブシェルも起動しない（要求仕様の非機能の条件）。決定 6 で置き場所のファイルを読む処理もこれに従う。テストはホストの bash でも走り、macOS の `/bin/bash` は 3.2 なので、bash 3.2 でも同じように動く書き方に限る
- 利用者の `~/.claude/settings.json` を devbase が書き換えない（要求仕様の受け入れ条件 10）
- base に入れる道具とその版は変えない（P1 に当たらない変更に留める）。`devbase up` を確かめに使わない（P3）
- 反映は base の建て直しとコンテナの作り直しで行う（AGENTS.md の落とし穴の 1 行目）

## 解き方の全体像

```mermaid
flowchart LR
    R["~/.bashrc"] -->|1. 読む| A["起動定義（同じパス）<br/>関数 claudb / gemini / codex / kiro / agy<br/>claude は定義しない"]
    R -->|2. 読む| L["読み込み器（変えない）"]
    L --> D["置き場所 ~/.shellrc.d/*.sh<br/>同じ名前の関数を定義すると上書きする"]
    U1["claude を打つ"] --> C["置き場所の関数があればそれ<br/>無ければ素の claude<br/>確認は ~/.claude/settings.json に従う"]
    U2["gemini などを打つ"] --> G["置き場所の関数があればそれ<br/>無ければ起動定義の関数<br/>（今と同じオプション）"]
```

この設計では、起動定義は `claude` の名前を持たず、残る 5 つを `command <実体> <固定オプション> "$@"` を呼ぶ関数で定義する。bash の関数は後から定義したものが残るので、
読み込み器が後に読む置き場所の関数が、読む順を変えずに起動定義を上書きする（決定 1）。`claude` の確認プロンプトの扱いは、端末・VS Code の拡張・`claude -p`・ラッパーの
どの起動にも同じに効く Claude Code の利用者の設定へ任せ、devbase は設定を書かずに書き方を案内する（決定 2・3）。`claudb` は devbase だけが持つ名前なので、今の固定オプションを保つ（決定 4）。関数は `unalias` では外れないので、この設計では、置き場所のファイルが `unalias` で挙げている名前の関数を起動定義が定義せず、これまで外していた固定オプションを黙って戻さない（決定 6）。

## 決定の記録

### 決定 1: 置き場所の関数が起動定義に勝つよう、5 つの定義を alias から関数に変える

- 質問: 置き場所に置いた同じ名前の定義を効かせるために、起動定義をどの形にするか
- 選んだ案: `claudb`・`gemini`・`codex`・`kiro`・`agy` を、`command` で実体を呼ぶ関数（例 `gemini() { command gemini --yolo "$@"; }`）で定義する。読む順は変えない
- 理由: 関数は後に定義したものが残るので、置き場所（後に読む）の関数がそのまま勝ち、置き場所の公開した仕様（読む順）を変えずに済む。関数の中では `command` を付けて実体を呼ぶので、同じ名前の関数を再帰して呼ばない。引数は `"$@"` で今と同じ順に後ろへ付く
- 採らなかった案: 環境変数（`DEVBASE_AI_CLI_ALIASES=0` など）で定義を外す（置き場所の約束どおりに定義を置くだけでは効かず、ラッパーが環境変数まで用意しなければならない。外す手段が置き場所と環境変数の 2 つになる）
- 採らなかった案: 同じ名前の定義が既にあれば定義しないようにし、読む順を入れ替える（`shellrc-dir.md` が公開した仕様「起動定義の後に読む」を変える。置き場所のファイルが起動定義の後で `unalias` などを打つ今の使い方が効かなくなる）
- 採らなかった案: alias のまま残し、置き場所で `unalias` する方法を文書に書く（根本原因が残り、ラッパーごとに `unalias` を置く手間と、POSIX の形の関数定義が構文の誤りになることが残る）
- 代償: これまでは、置き場所に同じ名前の **alias** を置くと起動定義の alias を置き換え、固定オプションは付かなかった（置き場所に `alias gemini='gemini --model x'` を置いて `gemini hi` と打つと、`gemini --model x hi` が起動した）。この設計では、置き場所の alias を展開した後に起動定義の関数が呼ばれるので、5 つの名前では固定オプションが新たに付く（実測: 同じ alias で `gemini --yolo --model x hi`）。起動定義を外すには `unset -f <名前>` か同じ名前の関数を使う。文書と `shellrc-dir.md` にこの違いを書く
- 代償: `unalias` は関数を外さない（実測: bash 5.2.21 で関数を定義した後に `unalias gemini` を打つと、`unalias: gemini: not found` を出して終了状態 1 を返し、`type -t gemini` は `function` のまま）。関数に変えるだけでは、置き場所の `unalias <名前>` で固定オプションを外していた利用者に、確認やサンドボックスを省くオプションが何も表示されずに再び付く。これは決定 6 で防ぐ。新しく外す方法として文書に載せるのは `unset -f <名前>` か同じ名前の関数である
- 作り方: 標準（POSIX のシェルの仕様）に倣う
- 比べた候補: STD1 / STD2
- 根拠: Value 2「利用者やツールが足した設定の置き場を用意し、作り直しでも残す」（MVV バージョン 1）

### 決定 2: ラッパーが `claude` を自由に定義できるよう、`claude` の起動定義を廃止する

- 質問: `claude` を他の 5 つと同じく関数にして `--dangerously-skip-permissions` を付け続けるか、定義そのものを持たないか
- 選んだ案: 起動定義から `claude` を消す（設計の推奨。人の承認が要る操作 C2「認証・認可を変える」に当たるため、設計を承認する人が承認ゲートで決める。下の「人へ残す判断」）。置き場所に何も無い利用者の `claude` は、素の Claude Code を起動する。確認プロンプトを省くかは、Claude Code の利用者の設定（`~/.claude/settings.json` の `permissions.defaultMode`）が決める
- 理由: Claude Code では、確認プロンプトを省くかの既定を利用者の設定で決められ（PRD1）、その設定は端末・VS Code の拡張・`claude -p`・NDF の中継のどの起動にも同じに効く。起動定義のオプションは対話シェルで打った `claude` にしか効かない。ラッパー（`claude` を包んで起動するツール）を通すと、このオプションは付かない。`--dangerously-skip-permissions` を付け続けると、起動の経路によって確認の有無が分かれたままになる。報告した利用者の 9 台のコンテナでは、既に `~/.claude/settings.json` の設定で確認プロンプトを省いている（要求仕様の「何が起きたか」）。ほかの利用者が設定を書いているかは分からない
- 採らなかった案: `claude` も関数にして `--dangerously-skip-permissions` を付け続ける（置き場所の関数は効くようになるが、ラッパーの関数は `command claude` で素の CLI を呼ぶので、オプションはどのみち付かない。端末だけ起動定義・ほかの経路は設定という 2 つの手段が残る）
- 代償: 設定を書いていない利用者は、base を建て直した後の `claude` で確認プロンプトが出るようになる。CHANGELOG の `[Unreleased]` と利用者向け文書に、変わること・書く値・書く場所を載せる（要求仕様の受け入れ条件 8）。書く値は `permissions.defaultMode: "bypassPermissions"` と `skipDangerousModePermissionPrompt: true` である。今の振る舞いが要る利用者は、置き場所に `claude() { command claude --dangerously-skip-permissions "$@"; }` を置いても戻せる
- 根拠: Value 2「利用者やツールが足した設定の置き場を用意し、作り直しでも残す」・Value 1「入った時点で使える」（MVV バージョン 1）。PRD1

### 決定 3: 権限の既定を利用者が選べるよう、devbase は `bypassPermissions` を設定へ書かず案内に留める

- 質問: `claude` の定義を消したときに確認プロンプトを省く設定を、devbase が用意するか
- 選んだ案: devbase は `~/.claude/settings.json` に `bypassPermissions` を書かない。イメージが写す初期の `settings.json` も今の hooks だけのまま変えない。利用者向け文書に書き方を置く
- 理由: 利用者の設定は、端末の外の起動（`claude -p`・VS Code の拡張）にも効く。devbase が書くと、今 alias が確認を省いていた範囲（対話シェルで打った `claude`）より広い範囲で確認が消える。確認を省く範囲は、利用者が自分の設定に書いて広げる形にする。初期の `settings.json` は共通の側に無いときだけ写る。そこへ入れても新しく使い始めた利用者にしか届かず、今の利用者と振る舞いが分かれる
- 採らなかった案: イメージの初期の `settings.json` に `bypassPermissions` を入れる（新しいボリュームにだけ届き、既存の利用者と分かれる。確認を省く範囲が対話シェルから全経路へ黙って広がる）
- 採らなかった案: entrypoint が既存の `settings.json` に値が無ければ足す（利用者の設定を黙って書き換える。要求仕様の受け入れ条件 10 と境界に反する）
- 代償: 新しく使い始める利用者は、確認を省きたければ設定を 1 回書く手間がある。設定は共通のボリュームにあるので、1 回書けば全コンテナと作り直しの後に効く
- 根拠: Value 2・Value 3「確認なしに持ち込まない」（MVV バージョン 1）

### 決定 4: Amazon Bedrock 経由で Claude Code を起動する短い名前の使い方を変えないよう、`claudb` は今の固定オプションを保つ

- 質問: `claude` の定義を消すのに合わせて、`claudb` の `--dangerously-skip-permissions` も外すか
- 選んだ案: `claudb` は関数にして、今と同じ前置の環境（`CLAUDE_CODE_USE_BEDROCK=1`・`AWS_REGION=us-west-2`）と `--dangerously-skip-permissions` を付けて `command claude` を呼ぶ
- 理由: `claudb` は devbase だけが持つ名前で、ラッパーが同じ名前を使うことはなく、この不具合の原因でもない。外すと `claudb` を使う利用者の振る舞いを、要求に無い理由で変える
- 採らなかった案: `claude` に揃えて `claudb` のオプションも外す（不具合と関係の無い名前の振る舞いを変え、移行の案内が 2 つに増える）
- 代償: 置き場所に何も無いとき、`claude` は設定に従い、`claudb` は常に確認を省くという差が残る。利用者向け文書の表に並べて書く
- 根拠: Value 1「入った時点で使える」（MVV バージョン 1）

### 決定 5: 参照の多いパスを保つため、起動定義のファイル名 `ai-cli-aliases.sh` を変えない

- 質問: 中身が alias でなくなるので、ファイル名を変えるか
- 選んだ案: `containers/base/ai-cli-aliases.sh` と `/etc/devbase/ai-cli-aliases.sh` の名前を保ち、ファイルの頭のコメントと仕様の文で「関数で定義する」と書く
- 理由: 名前は `~/.bashrc` の行・Dockerfile・CI の ShellCheck の対象・3 つのテスト・4 つの仕様と利用者向け文書が指す。利用者も `/etc/devbase/ai-cli-aliases.sh` を読んで定義を確かめる。変えると、建て直す前のコンテナと後のコンテナで見るパスが分かれる
- 採らなかった案: `ai-cli-launchers.sh` などへ改名する（中身と名前は合うが、上の参照すべてと `~/.bashrc` の行が変わり、変更の範囲が不具合の直しを超える）
- 代償: ファイル名と中身（関数）が合わない。仕様の題も「AI CLI alias の読み込み」のまま残るので、本文で関数であることを書く
- 根拠: 根拠なし（MVV バージョン 1）。上の「理由」による技術上の判断である

### 決定 6: 置き場所の `unalias` で外していた固定オプションが黙って戻らないよう、その名前の関数を定義しない

- 質問: 置き場所の `unalias <名前>` で、起動定義が関数で定義する名前の固定オプションを外していた利用者に、建て直しの後も外れたままにするか
- 選んだ案: 起動定義は、関数を定義する前に置き場所のファイルを読み、`unalias` で名前を挙げている行があれば、その名前の関数を定義しない。`unalias -a`（すべての alias を外す）は調べる名前すべてを挙げたものとして扱う。定義しなかった名前では、利用者の `unalias` は何もせず、打った名前は素の CLI を起動する。これまでと同じ振る舞いなので、警告は出さない
- 理由: 固定オプションは確認とサンドボックスを省く（`--dangerously-bypass-approvals-and-sandbox` など）。利用者が自分で外したものを、案内を読まなかったというだけで黙って戻すと、利用者のコンテナ内のファイルや操作への確認が気づかれないまま失われる。置き場所のファイルに書かれた `unalias` は、外したいという利用者の意図をそのまま表すので、それに従えば移行の作業なしに今の振る舞いを保てる
- 採らなかった案: 案内（CHANGELOG と利用者向け文書）だけに留める（案内を読まない利用者は、確認とサンドボックスが省かれていることに気づけない）
- 採らなかった案: 関数を定義したまま、`unalias` の行を見つけたら起動のたびに警告を 1 行出す（警告を見るまでの間、固定オプションは付いたまま起動する。`claude -p` を包むスクリプトなどで標準エラーを見ない利用者には届かない）
- 採らなかった案: 置き場所の読み込み器が `unalias` の後に同じ名前の関数も外す（読み込み器を変えない制約に反する。置き場所の公開した仕様の振る舞いを変える）
- 調べる名前: 起動定義が関数で定義する名前すべてを調べる。決定 2 を承認したときは 5 つの名前（`claude` は定義しないので調べない）。決定 2 を退けたとき、または決めないまま実装するときは、`claude` も関数で定義するので、`claude` を加えた 6 つの名前を調べる。`unalias -a` もその 6 つすべてを挙げたものとして扱う。これで、置き場所に `unalias claude`（または `unalias claude 2>/dev/null || true`）だけを置いて素の `claude` を使っていた利用者の `claude` に、`--dangerously-skip-permissions` が黙って戻らない
- 作り方: 起動定義の中で、置き場所の読み込み器と同じ規則（`DEVBASE_SHELLRC_DIR`、空なら `~/.shellrc.d` の直下の `*.sh`）でファイルを挙げ、組み込みの `read` と `case` だけで 1 行ずつ調べる。外部コマンドもサブシェルも使わない。先頭の空白を飛ばした後の最初の文字が `#` の行（コメントの行）は調べない。名前は、`unalias` を含む行に文字列として含まれるかだけで判定し、語の境界は見ない（`unalias "gemini"` のような引用符つきの書き方も拾う）。条件の中にある `unalias` など、実際には打たれない行でも定義しない側に倒す（固定オプションの付かない側に倒れる）。変数は `__devbase_` で始め、最後に消す
- 代償: 対話シェルを開くたびに置き場所のファイルを 1 回ずつ読む。読み込み器が直後に同じファイルを読むので、読む量はおよそ 2 倍になる。置き場所のファイルは数十行程度で、起動を目に見えて遅くはしない（建てたイメージでの時間は未確認）。標準エラーを捨てずに `unalias gemini` と書いた利用者には、alias も関数も無いので、シェルを開くたびに `not found` が出る。CHANGELOG に `unalias` の行を消すか `2>/dev/null || true` を付けてよいと書く
- 根拠: Value 2「利用者やツールが足した設定の置き場を用意し、作り直しでも残す」・Value 3「確認なしに持ち込まない」（MVV バージョン 1）

## 影響と危険

- **働く範囲**: このリポジトリの base イメージと、base を継ぐすべての派生イメージ（`containers/snapshot` を除く）。base を建て直して作り直したコンテナの対話の bash だけに効く
- **プロジェクトごとに違うもの**: 無い。利用者ごとの違いは置き場所のファイルと `~/.claude/settings.json` が受ける
- **当たる開発のモード**: `standard`（設計の承認を経る通常の進め方）
- **`claude` の確認プロンプト**: 設定を書いていない利用者は、建て直しの後に確認が出るようになる（決定 2 の代償）。CHANGELOG と利用者向け文書で案内する
- **置き場所の同じ名前の alias**: これまでは置き場所の alias が固定オプションを外していたが、5 つの名前では固定オプションが新たに付く（決定 1 の代償）。外したい利用者は同じ名前の関数を置く。置き場所に置いた `claude` の alias は、今と同じくそのまま効く（受け入れ条件 4）
- **利用者の今の回避（`claude`）**: `unalias claude 2>/dev/null || true` はそのまま置いても誤りを出さない。標準エラーを捨てずに `unalias claude` と書いた利用者には、シェルを開くたびに `not found` が出る。CHANGELOG に回避のファイルを消してよいと書く
- **利用者の今の回避（5 つの名前）**: これまで置き場所の `unalias <名前>` で `claudb`・`gemini`・`codex`・`kiro`・`agy` の固定オプションを外していた利用者は、この設計でも、base を建て直した後に素の CLI を起動する。起動定義が置き場所の `unalias` を見つけて、その名前の関数を定義しないためである（決定 6）。標準エラーを捨てずに `unalias gemini` などと書いた利用者には、シェルを開くたびに `not found` が出る。CHANGELOG の `[Unreleased]` と利用者向け文書に、この振る舞いと、新しく外すときの書き方（`unset -f <名前>` か、`gemini() { command gemini "$@"; }` のような同じ名前の関数）を載せる
- **素の CLI**: 起動定義の関数があっても、`command <名前>` は今と同じく関数を通らずに `PATH` 上の素の CLI を起動する
- **非対話の処理**: 今と同じく起動定義は読まれない
- **同じファイルを触る別の変更**: `CHANGELOG.md` の `[Unreleased]` は並行する Pull Request とぶつかりやすい（AGENTS.md）。両側の記入を残して解く
- **用語集**: 用語集の文書を作り直す道具が今は使えない（#535）。この設計は新しい語を足さないので、用語集を直さない

## テスト設計

| 受け入れ条件 | どの振る舞いで縛るか | どう壊したら落ちるべきか |
| --- | --- | --- |
| 1 | 置き場所に `function claude { ... }` を置いて起動定義・読み込み器の順に読むと、`type -t claude` が `function` で、打つとその関数の出力が出る | 起動定義に `alias claude=...` を戻すと落ちる |
| 2 | 置き場所に `claude() { ... }` を置いて読むと、標準エラーが空で、打つとその関数の出力が出る | 起動定義に alias を戻すと構文の誤りが出て落ちる |
| 3 | 1・2 を `claudb`・`gemini`・`codex`・`kiro`・`agy` で繰り返す | どれか 1 つを alias に戻すと、その名前のケースが落ちる |
| 4 | 置き場所の `alias claude='echo relayed'` が残る（既存の `test_shellrc_dir.py` のテスト） | 読み込み器を起動定義より先に読ませると落ちる |
| 5 | 置き場所に `unalias claude 2>/dev/null \|\| true` を置いて読むと、標準エラーが空で終了状態が 0 | 起動定義か読み込み器が非 0 を残すと落ちる |
| 5 に関わる 5 つの名前の回避 | 置き場所に `unalias gemini 2>/dev/null \|\| true` を置いて読むと、標準エラーが空・終了状態 0 で、`type -t gemini` が `file` になり、スタブに固定オプションを付けずに引数を渡す。ほかの 4 つの名前は関数のまま残る。`unalias -a` では 5 つとも `file` になる。引用符で囲んだ `unalias "gemini" 2>/dev/null \|\| true` でも `gemini` が `file` になる。`# unalias gemini` のように `#` で始まる行だけでは `function` のまま（決定 6）。置き場所に `unset -f gemini` を置いて読むと、`type -t gemini` が `file` になり、スタブに固定オプションを付けずに引数を渡す | 置き場所の `unalias` を調べる処理を消すと 1 つ目が落ちる。名前を区別せずに定義をやめると、ほかの 4 つの名前のケースが落ちる。名前の判定を空白で区切られた語に限ると、引用符のケースが落ちる。`unset -f` で外れない形に変えると最後が落ちる |
| 5 に関わる `claude` の回避（決定 2 を退けたとき・決めないときだけ） | `claude` も関数で定義した起動定義で、置き場所に `unalias claude 2>/dev/null \|\| true` だけを置いて読むと、標準エラーが空・終了状態 0 で、`type -t claude` が `file` になり、`claude alpha` がスタブに `--dangerously-skip-permissions` を付けずに `alpha` だけを渡す。`unalias -a` では `claude` も `file` になる。置き場所に何も無ければ `claude` は関数で、`--dangerously-skip-permissions` を付けて起動する（決定 6） | 調べる名前から `claude` を外すと落ちる |
| 6 | 5 つの名前が今と同じ実体・固定オプション・前置の環境で起動し、引数を後ろへ順に渡す（既存の `test_ai_cli_aliases.py` の振る舞いのテストを関数でも通す） | 関数の `"$@"` を外す・オプションを変える・`command` を外して再帰させると落ちる |
| 7 | 起動定義だけを読んだシェルで `type -t claude` が `file`（`PATH` のスタブ）になり、`claude alpha` がスタブに `alpha` だけを渡す | 起動定義に `claude` の定義を戻すと落ちる |
| 8 | CHANGELOG の `[Unreleased]` と `container-operations.md` に `bypassPermissions` と `skipDangerousModePermissionPrompt` の書き方がある（文書のレビューで確かめる） | — |
| 9 | 起動定義を読んだシェルで `command gemini` がスタブに固定オプションを付けずに引数を渡す | 起動定義が `command` という名前の関数を定義するなどして、`command gemini` にも固定オプションが付くように変えると落ちる |
| 10 | Dockerfile と `entrypoint.sh` の差分に `settings.json` への書き込みが足されていない（レビューで確かめる）。初期の `settings.json` を書く Dockerfile の行が変わらないことをテストで固定する | Dockerfile の初期の `settings.json` に `bypassPermissions` を足すと落ちる |
| 11 | `complete -p claudb kiro` が登録を返す（既存のテスト） | `complete` の行を消すと落ちる |
| 12 | CI の ShellCheck の対象に起動定義が残る（既存の `test_base_shellcheck_ci.py`）。起動定義の実行される行に `GOOGLE_GENAI_USE_VERTEXAI` が無い（既存のテスト） | 認証方式の変数を設定すると落ちる |
| 13 | 4 つの文書が関数の形・優先の関係・外し方を書いている（文書のレビューで確かめる） | — |

`test_ai_cli_aliases.py` の「定義に `$@` を含まない」の契約は alias のためのもので、関数では `"$@"` が引数を渡す役を持つため外す。代わりに 6 の「引数を後ろへ順に渡す」が同じ約束を縛る。

詳細設計は別ファイル [issue-561-design-detail.md](design-detail.md) にある（新設する関数 5・シグネチャを変える関数 0。決定 6 の調べる処理は関数にせず、ファイルの最上位に書く）。

## 設計の結果

| 課題 | 扱い | 統合先 | 触るファイル |
| --- | --- | --- | --- |
| #561 | 実装する | — | `containers/base/ai-cli-aliases.sh`、`tests/containers/test_ai_cli_aliases.py`、`tests/containers/test_shellrc_dir.py`、`docs/specifications/ai-cli-alias-loading.md`、`docs/specifications/shellrc-dir.md`、`docs/user/container-operations.md`、`docs/comparison.md`、`CHANGELOG.md` |

## 人へ残す判断

| 判断 | 当たるレッドライン | なぜ当たるか |
| --- | --- | --- |
| `claude` の起動定義を廃止し、設定の無い利用者の `claude` で確認プロンプトが出るようにする（決定 2） | C2 | AI エージェントが確認なしに実行できる範囲（誰が何をできるか）が、設定の無い利用者で変わる |

`claude` の起動定義を廃止するかは C2（認証・認可を変える）に当たるため、設計を承認する人が設計承認ゲートで決める。決めない・退けたときは、決定 2 の採らなかった案（`claude` も関数にして `--dangerously-skip-permissions` を付け続ける）で実装する。どちらでも決定 1・3・4・5 と受け入れ条件 1〜6・9〜13 は変わらない。決定 6 は、調べる名前だけが変わる。退けたときと決めないときは、`claude` も関数で定義するので、決定 6 は置き場所の `unalias claude` も調べ、見つけたら `claude` の関数を定義しない（決定 6 の「調べる名前」）。そのため、`unalias claude` を置いて素の `claude` を使っていた利用者の `claude` に、`--dangerously-skip-permissions` は黙って戻らない。この場合は、テスト設計の「5 に関わる `claude` の回避（決定 2 を退けたとき・決めないときだけ）」の行もテストで固定する。

## 未確認のまま残ること

| 項目 | 内容 |
| --- | --- |
| 建てたイメージでの振る舞い | CI はイメージを建てない。作り直したコンテナで `~/.shellrc.d/ndf.sh` の `claude` 関数が呼ばれることは、リリースの後に利用者が base を建て直して確かめる（要求仕様の「リリース後の確認の計画」） |
| Claude Code の設定の効き方 | `permissions.defaultMode: "bypassPermissions"` は利用者の設定から効き、プロジェクトの設定からは効かない（PRD1、v2.1.257 から）。base に入る Claude Code の版での振る舞いは、報告した利用者の 9 台で動いている事実だけで確かめていて、版ごとには確かめていない |

## 外部の調査

| 種類 | 調べるか | 理由 |
| --- | --- | --- |
| 標準・仕様 | 調べる | alias と関数の解決の順はシェルの仕様が決める |
| 主要な製品 | 調べる | Claude Code が確認を省く既定を設定でどう持つか、dev コンテナでどう使うかを公式の文書で確かめる |
| ライブラリとサービス | 調べない | シェルの組み込みだけで書き、依存を足さない |

### 標準・仕様

| # | 標準・仕様 | 何を定めているか | 設計への反映 | 出典 |
| --- | --- | --- | --- | --- |
| STD1 | POSIX シェルの 2.3.1 Alias Substitution | 単純コマンドの先頭の語（command name word）を alias として置き換える | alias は関数より先に置き換わり、読む順では勝てない（今の姿の根本原因） | https://pubs.opengroup.org/onlinepubs/9799919799/utilities/V3_chap02.html （2026-12-07） |
| STD2 | POSIX シェルの 2.9.1.4 Command Search and Execution | 特殊組み込み → 関数 → 組み込み・`PATH` の順に探す。`command` は関数を飛ばす | 起動定義を関数にし、中から `command` で実体を呼ぶ（決定 1）。bash の実測でも、後に定義した関数が残り、置き場所の alias は起動定義の関数を通った | 同上（2026-12-07）。実測: bash 5.2.21 で起動定義の関数・置き場所の関数・置き場所の alias を読み、`type -t` と出力を見た |

### 主要な製品

| # | 製品 | どう解いているか | 設計への反映 | 出典 |
| --- | --- | --- | --- | --- |
| PRD1 | Claude Code の設定 | 利用者の設定 `~/.claude/settings.json` の `permissions.defaultMode` で新しいセッションの権限の既定を決める。`bypassPermissions` は利用者か管理の設定からだけ効く（v2.1.257 から）。`skipDangerousModePermissionPrompt` は bypass の前の確認画面を省く（利用者・ローカル・管理の設定）。端末・VS Code の拡張・デスクトップが同じ設定を読む | 確認を省く既定を起動定義でなく設定に任せる（決定 2）。設定は devbase が書かず案内する（決定 3） | https://code.claude.com/docs/en/settings 、https://code.claude.com/docs/en/settings-reference （2026-12-07） |
| PRD2 | Claude Code の dev コンテナの案内 | 非 root で動くコンテナでは `--dangerously-skip-permissions` を渡せるとし、渡すかは利用者が選ぶ。確認を減らす別の手段として auto mode を挙げる | devbase が確認を省く範囲を広げず、利用者の選択に任せる（決定 3） | https://code.claude.com/docs/en/devcontainer （2026-12-07） |

### 確かめられなかったこと

| 対象 | 試した手段 | 結果と理由 |
| --- | --- | --- |
| GNU Bash の手引きの Aliases の節 | https://www.gnu.org/software/bash/manual/html_node/Aliases.html | ネットワークの誤り（接続の時間切れ）。代わりに POSIX の仕様（STD1・STD2）と bash 5.2.21 の実測で確かめた |

調べた量: 候補 4 件・取得の試み 6 回。
