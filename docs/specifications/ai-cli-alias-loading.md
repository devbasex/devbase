# AI CLI alias の読み込み

## 概要

base イメージは、AI CLI の起動定義を `/etc/devbase/ai-cli-aliases.sh` に配置し、一般ユーザーの
Bash 初期化時に読み込める状態を提供する。起動定義は対話シェルで AI CLI を確認プロンプトを省く
オプション付きで起動させる定義で、alias ではなく関数で書く（#561）。ファイル名と題は alias だった
頃のまま保つ。

## 背景

起動定義の形は、次の理由で決めている。

- **関数で書く。** bash は単純コマンドの先頭の語を alias として先に置き換え、関数はその後に探す。起動定義が
  alias だと、後から読む置き場所（`~/.shellrc.d/`）の同じ名前の関数が呼ばれない。関数なら後から定義したほうが
  残るので、読む順を変えずに置き場所の関数が勝つ
- **`claude` を定義しない。** ラッパーなどのツールが置き場所で `claude` を自由に定義できるようにするためである。
  確認プロンプトの扱いは、対話シェル以外（VS Code の拡張・`claude -p`）にも同じに効く Claude Code の利用者の
  設定に任せる
- **devbase は `bypassPermissions` を設定に書かない。** 利用者の設定は対話シェルの外の起動にも効くので、devbase が
  書くと、確認を省く範囲が対話シェルで打った `claude` より広がる。範囲は利用者が自分の設定に書いて決める
- **`claudb` は固定オプションを保つ。** devbase だけが持つ名前で、ツールが同じ名前を使うことはない。Amazon Bedrock
  経由で起動する使い方を変えないため
- **ファイル名を変えない。** `/etc/devbase/ai-cli-aliases.sh` は `~/.bashrc` の行・Dockerfile・CI の ShellCheck・テスト・
  文書が指す。変えると、建て直す前と後のコンテナで見るパスが分かれる
- **置き場所の `unalias` を調べる。** `unalias` は関数を外さないため、調べないと、置き場所の `unalias` で
  固定オプションを外していた利用者にオプションが黙って戻る

## 仕様

`/etc/devbase` は root 所有、permission `0755` で明示的に作成する。その後、
`ai-cli-aliases.sh` を root 所有、permission `0644` で配置する。

Dockerfile では一般ユーザーへ切り替えた後にこの設定を行うため、ディレクトリ作成には
`sudo install -d -m 0755 /etc/devbase` を使用する。ファイル用の `COPY --chmod=0644` に親
ディレクトリの暗黙作成を任せると、親も `0644` になって一般ユーザーが配下を探索できないため、
ディレクトリ作成は必ず `COPY` より先に行う。

常に次の条件を保つ。

- `/etc/devbase` は全ユーザーが探索できる `0755` とする。
- `/etc/devbase/ai-cli-aliases.sh` は全ユーザーが読み取れる `0644` とする。
- 一般ユーザーは起動定義のファイルを source できる。
- 起動定義の内容と起動オプションは、ディレクトリ permission の設定から独立させる。

### 起動定義の形

起動定義は次の 5 つの関数である。どれも `command` で関数を通らずに `PATH` 上の実体を呼び、
固定オプションの後ろへ引数（`"$@"`）をその順で渡す。終了状態は実体の終了状態で、実体が無ければ 127 になる。

| 名前 | 起動するもの |
| --- | --- |
| `claudb` | `CLAUDE_CODE_USE_BEDROCK=1 AWS_REGION=us-west-2 command claude --dangerously-skip-permissions "$@"`（環境変数は単純コマンドの前置で渡し、呼んだシェルに残さない） |
| `gemini` | `command gemini --yolo "$@"` |
| `codex` | `command codex --dangerously-bypass-approvals-and-sandbox "$@"` |
| `kiro` | `command kiro-cli chat --trust-all-tools "$@"` |
| `agy` | `command agy --dangerously-skip-permissions "$@"` |

- `claude` は定義しない。対話シェルの `claude` は `PATH` 上の素の Claude Code を起動し、確認プロンプトを
  省くかは Claude Code の利用者の設定（`~/.claude/settings.json` の `permissions.defaultMode`）が決める。
  この設定は端末・VS Code の拡張・`claude -p`・ラッパーのどの起動にも同じに効く
- devbase は `~/.claude/settings.json` に `bypassPermissions` を書かない。イメージが写す初期の
  `settings.json` は hooks の設定だけである
- `complete -o default claudb kiro` で `claudb` と `kiro` に補完を登録する
- 認証方式を選ぶ環境変数（`GOOGLE_GENAI_USE_VERTEXAI`）を設定しない
- `~/.bashrc` は起動定義の後に[作り直しても残るシェルの設定](shellrc-dir.md)の置き場所を読む。
  置き場所に同じ名前の関数（`function <名前> { ... }` でも `<名前>() { ... }` でも）を置けば、そちらが勝つ。
  起動定義を外すには `unset -f <名前>` か同じ名前の関数を使う

### 置き場所の `unalias` を調べる

`unalias` は関数を外さない。置き場所の `unalias <名前>` で固定オプションを外していた利用者に、オプションが
黙って戻らないよう、起動定義は関数を定義する前に置き場所を調べ、`unalias` で挙げられた名前の関数を定義しない。

- 調べるファイル: 読み込み器と同じく、`DEVBASE_SHELLRC_DIR`（空・未設定なら `$HOME/.shellrc.d`）の直下の
  `*.sh` で、通常ファイルで読めるもの。`.` で始まる名前は `dotglob` が有効でも調べない。`failglob`・`dotglob` は
  利用者の状態へ戻す
- 調べる行: 先頭の空白を除いて `#` で始まる行は飛ばす。`unalias` を含む行だけを見る。最後の行に改行が無くても読む
- 名前: 5 つの名前のどれかの文字列が行に含まれていれば、その名前を定義しない。語の境界は見ない
  （`unalias "gemini"`・`eval "unalias gemini"`・行末が `\r` の行も拾う）
- `-a`: 語として現れれば 5 つとも定義しない。語とは、前が空白・タブ・`"`・`'` のどれかで、後ろが行末・空白・
  タブ・`\r`・`"`・`'`・`;`・`&`・`|`・`)`・`>`・`<` のどれかであるものを指す
- 実際には打たれない行（条件の中・文字列の中）でも定義しない側に倒す。倒れても固定オプションの付かない
  素の CLI が起動するだけで、確認やサンドボックスは失われない
- 外部コマンドもサブシェルも使わない。変数は `__devbase_` で始め、最後に消す。ファイルの終了状態は 0

## 運用

設定変更は base イメージの再ビルドとコンテナの再作成後に反映される（`devbase up` だけでは反映されない）。既存コンテナで
`/etc/devbase` が `0644` の場合は root で `chmod 0755 /etc/devbase` を実行すれば一時復旧できるが、
恒久対応には修正済みイメージを使用する。

## テスト観点

- Dockerfile が `/etc/devbase` を `0755` で作成してから起動定義のファイルを配置すること。
- ビルドしたイメージで `/etc/devbase` が `0755`、起動定義のファイルが `0644` になること。
- `ubuntu` ユーザーが `/etc/devbase/ai-cli-aliases.sh` を source できること。

`tests/containers/test_ai_cli_aliases.py`（Docker を要さない。`PATH` の先頭に置いたスタブが受け取る引数と環境を見る）:

- 5 つの名前が関数で、上の表の実体・固定オプション・前置の環境で起動し、引数を後ろへ順に渡すこと。
  引数なし・空白を含む引数・実体の無い `PATH`（終了状態 127）でも振る舞いが変わらないこと
- `claude` を定義せず、`type -t claude` が `file` で、`claude alpha` がスタブに `alpha` だけを渡すこと
- `command gemini x` がスタブに `x` だけを渡すこと
- Dockerfile の初期の `settings.json` を書く行に `bypassPermissions` が無いこと
- `GOOGLE_GENAI_USE_VERTEXAI` を設定しないこと、`complete -p claudb kiro` が登録を返すこと

置き場所との組み合わせ（関数が勝つこと・`unalias` の検知・`unset -f`）は
[作り直しても残るシェルの設定](shellrc-dir.md)のテスト観点にある。

## 関連リンク

- [Issue #156](https://github.com/devbasex/devbase/issues/156)
- [Issue #561](https://github.com/devbasex/devbase/issues/561)
- [作り直しても残るシェルの設定](shellrc-dir.md)
