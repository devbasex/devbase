# tmux の中の claude でコピーすると固まる（DISPLAY が応答しない X の中継を指す）

元の Issue: https://github.com/devbasex/devbase/issues/547

## 何が起きたか

devbase のコンテナを VS Code の Dev Containers で開き、その端末から tmux を起動して、tmux の中で Claude Code（2.1.333）を
使っていた。claude の全画面の UI で文字を選んでコピー（Ctrl+C・クリック）すると、claude が固まった。キー入力を受け付けず、
画面も再描画されず、SIGTERM でも終わらない（SIGKILL でしか戻らない）。同じ日に 3 回起き、うち 1 回は、原因を調べ終えて起票
しようとしていた別の claude が同じ操作で固まった。

固まったコンテナでは、その前に VS Code の窓を再接続して（Reload Window など）いた。

## 種類

不具合（[tmux の既定設定](../docs/user/container-operations.md#tmuxターミナルの既定設定)は、tmux の中のコピーが OSC 52 で
手元のクリップボードに届くと約束している。その約束が破れている）

## 今の姿

base イメージは tmux の既定設定 `/etc/tmux.conf`（実体は `containers/base/tmux.conf`）を配る。tmux の中のコピーは
OSC 52 で手元のクリップボードへ届けると決めている（[確定仕様](../docs/specifications/kiro-auth-persistence-and-tmux-copy.md)）。
`DISPLAY` の扱いは何も決めておらず、tmux の既定のままである。

根本原因は、tmux の中のプロセスが、再接続の前の窓の X の中継を指す `DISPLAY` を受け継ぐことである。

1. VS Code Dev Containers は、開いたコンテナの中に X の転送の中継（vscode-server の一部）を作り、`/tmp/.X11-unix/X0` で
   待ち受けさせ、端末に `DISPLAY=:0` を渡す。中継は、受けた接続を 1 つずつ VS Code の窓との通信路に載せ、手元の X サーバーへ渡す
2. VS Code の窓を再接続すると、古い中継は手元側が切れたまま終わらずに X0 を持ち続ける。新しい窓の中継は空いている X1 に
   作られ、新しい端末の `DISPLAY` は `:1` になる。古い中継は接続を受け付けるが、X の最初の挨拶（ハンドシェイク）に応答しない
3. tmux サーバーは窓より長く生きる。起動したときの環境（`DISPLAY=:0`）を全体の環境に持ち続ける。tmux の既定の
   `update-environment` に `DISPLAY` が入っているので、セッションを作った端末の `DISPLAY` もセッション環境に入る。
   ペインのシェルはペインを作ったときの値のまま残り、attach し直しても変わらない。tmux の中で起動した claude や、claude を無人で動かす仕組み（relay）が起動した claude は
   `DISPLAY=:0` を受け継ぐ
4. claude はコピーのとき `DISPLAY` を見て xclip・xsel・wl-copy を探し、どれも無いと内蔵のアドオンで X に直接つなぐ。
   この呼び出しは本体のスレッドで動き、待ち時間の上限が無い。応答しない X0 につなぐと、本体が応答を待ち続け、入力も
   終了の合図も処理できなくなる

待ち時間の上限なしで X を呼ぶ実装は Claude Code 側の不具合で、devbase の範囲ではない。devbase で直すのは、その不具合を
踏まない環境にする部分である。

## 事象

| 調べたこと | 結果 |
| --- | --- |
| tmux の全体の環境 | `tmux show-environment -g DISPLAY` → `DISPLAY=:0` |
| X0 の相手 | vscode-server の X の中継。ハンドシェイクに応答なし（4〜8 秒待って応答なし） |
| claude が入力を読んだか | 読んだバイト数が変わらない。端末にマウスの操作が読まれないまま大量にたまっていた |
| 端末の設定 | raw モードのままで異常なし |
| SIGTERM | 終わらない（終了の処理も同じ本体のスレッドで動く） |
| 再接続の後の中継 | X0（再接続の前から動いたまま）は応答なし、X1（再接続の時刻に作られた）は応答あり |
| 同じホストのほかのコンテナ | 窓を再接続していないコンテナでは、tmux の全体の `DISPLAY=:0` の X0 が応答する |

## 期待する結果

VS Code の窓を再接続した後でも、tmux の中の claude で文字を選んでコピーすると固まらず、OSC 52 で手元のクリップボードに
届く。

## 再現手順

1. devbase のコンテナを VS Code Dev Containers で開き、その端末で tmux を起動する（`DISPLAY=:0` の端末から tmux サーバーが立つ）
2. VS Code の窓で Reload Window を行う（新しい端末の `DISPLAY` は `:1` になり、X0 の古い中継は応答しなくなる）
3. tmux に attach し、tmux の中で claude を起動する（既にあるペインでも、新しいペインでもよい）
4. claude の全画面の UI で文字を選んで Ctrl+C を押す → claude が固まる

再現は窓の再接続に依る。再接続していない窓では X0 の中継が応答するため起きない。

## 環境

- devbase: `main` の f20ced6 の base イメージ（tmux は ubuntu:26.04 のパッケージ）
- Claude Code: 2.1.333
- 開き方: VS Code Dev Containers（X の転送の中継が有効）
- 確かめた日: 2026-11-29〜30

## なぜ困るか

窓を再接続するたびに、tmux の中の `DISPLAY` が応答しない古い中継を指すおそれがある。そのまま tmux の中で claude を使うと、
コピーという日常の操作で claude が固まり、作業中の会話ごと SIGKILL で落とすしかない。relay などで無人で動く claude も同じ
`DISPLAY` を受け継ぐ。

## 目的

- 今どうなっているか: tmux の中のプロセスは、tmux サーバーやセッションやペインを作ったときの `DISPLAY` を受け継ぎ、窓を
  再接続した後は応答しない X の中継を指したまま残る
- 誰に効くか: devbase のコンテナを VS Code Dev Containers で開き、tmux の中で claude を使う利用者と、tmux の中で無人で動く
  claude（relay など）
- 変えると何が成り立つか: 窓を再接続した後も、tmux の中の claude のコピーが固まらず、手元のクリップボードに届く

## 対象範囲

含む:
- base イメージが配る tmux の既定設定（`/etc/tmux.conf`）での `DISPLAY` の扱い
- その扱いを縛るテスト（`tests/containers/` の tmux のテスト）
- 利用者向けの文書の tmux の既定設定の説明と、`CHANGELOG.md` の `[Unreleased]`

含まない:
- Claude Code の X の呼び出しに待ち時間の上限が無い不具合（Anthropic へ別途報告する）
- VS Code Dev Containers の X の中継が、手元側が切れた後も X0 を持ち続ける振る舞い
- tmux の外（VS Code の端末で直接）で動くプロセスの `DISPLAY`
- 利用者がホストで動かす tmux と、利用者の `~/.tmux.conf`
- base に道具（xclip・xsel・X のクライアントなど）を足すこと（MVV の P1 に当たる）
- 稼働中のコンテナで既に動いている tmux サーバーとペインのシェル（イメージを建て直し、コンテナを作り直すまで今のまま）

## 前提

- 前提 1: tmux の中の claude は、`DISPLAY`（と `WAYLAND_DISPLAY`）が無いと X につながず、tmux 経由の OSC 52 でコピーする
  （起票者の観察。受け入れ条件 2 で確かめる）
- 前提 2: devbase のコンテナの中で、tmux の中の X の転送（`DISPLAY` を使う GUI のプログラム）に頼る使い方は devbase の
  既定では想定しない。base に X のクライアントは入っておらず、gcloud などは `DISPLAY` が無い前提の経路を案内している
  （[Google 認証の手順](../docs/user/google-auth.md)）。tmux の中で X の転送を使いたい利用者は個人設定で戻せればよい

## 受け入れ条件

- [ ] 1. `DISPLAY=:0` を持つ端末から base の tmux の既定設定で tmux サーバーを起動し、`DISPLAY=:0` と `DISPLAY=:1` を持つ
  端末からセッション・ウィンドウ・ペインを作ったとき、作ったペインのプロセスの環境に `DISPLAY` が入らない
- [ ] 2. VS Code の窓を再接続して X0 の中継が応答しなくなった後に、devbase のコンテナで新しく起動した tmux の中の claude で
  文字を選んでコピーしても固まらず、手元のクリップボードに届く
- [ ] 3. tmux の既定の `update-environment` のうち `DISPLAY` 以外の変数（`SSH_AUTH_SOCK` など）は、これまでどおり attach の
  たびにセッション環境へコピーされる
- [ ] 4. tmux の中のコピー（copy-mode の Ctrl+C による OSC 52）と、既定設定のほかの値（`mouse`・`set-clipboard` など）は
  変わらない
- [ ] 5. 利用者が `~/.tmux.conf` に書いた設定で、tmux の中へ `DISPLAY` を引き継ぐ形に戻せる。戻し方が利用者向けの文書に書いてある

## 影響

| 対象 | 影響 |
| --- | --- |
| 公開インタフェース | 変わる。base イメージの `/etc/tmux.conf` の既定で、tmux の中のプロセスに `DISPLAY` が渡らなくなる。個人設定で戻せる |
| 重さ | 今の不具合の深刻さ: tmux の中の claude がコピーで固まり、SIGKILL でしか戻らない。直るまでの回避は、Shift を押しながら選ぶ（claude を通らない）か、`unset DISPLAY` してから claude を起動すること |
| データ | 無し |
| 既存の振る舞い | tmux の中で `DISPLAY` を使う GUI のプログラムは、X の転送につながらなくなる |

## 用語

| 用語 | 意味 |
| --- | --- |
| X の中継 | VS Code Dev Containers の vscode-server が、コンテナの中の `/tmp/.X11-unix/X<番号>` で待ち受け、接続を VS Code の窓を通して手元の X へ渡すもの |
| 全体の環境 | tmux サーバーが持つ、すべてのセッションに共通の環境変数（`show-environment -g`）。サーバーを起動したときの環境から作る |
| セッション環境 | 用語集の語（tmux のサーバーがセッションごとに持つ環境変数） |

## ドメインイベント

| # | イベント | 引き金 | 失敗したとき | 順序の前提 |
| --- | --- | --- | --- | --- |
| E1 | VS Code の窓がコンテナを開き、X0 の中継を作った | 利用者がコンテナを開く | X の転送が無い（`DISPLAY` が無い）。不具合は起きない | — |
| E2 | tmux サーバーが起動し、起動した端末の環境を全体の環境にコピーした | 利用者が端末で tmux を起動する | tmux が起動しない | E1 |
| E3 | 窓を再接続し、X1 に新しい中継ができ、X0 の中継は手元側が切れた | 利用者の Reload Window・接続の切断 | — | E1 |
| E4 | tmux の中で claude が起動し、`DISPLAY` を受け継いだ | 利用者がペインで起動する・relay が起動する | — | E2 |
| E5 | claude がコピーのために X0 につなぎ、応答を待ち続けて固まった | 利用者がコピーする | — | E3・E4 |

## 検証手段

| 項目 | 手段 |
| --- | --- |
| テスト | `env -u DEVBASE_ROOT uv run --locked pytest tests/ -q` |
| 静的解析・型検査 | `uvx ruff check --select=E9,F63,F7,F82 lib`・`python3 .github/scripts/proper_term_check.py` |
| 手動確認 | 受け入れ条件 2。リリース後に、建て直した base のコンテナを VS Code Dev Containers で開き、tmux を起動 → Reload Window → tmux に attach して claude を起動 → 文字を選んで Ctrl+C を押し、固まらずに手元に貼れることを見る |

## リリース後の確認の計画

| 条件 | 経路を動かすバージョン | 確かめる時点 |
| --- | --- | --- |
| 2. 窓を再接続した後の tmux の中の claude のコピーが固まらず、手元に届く | 配ったバージョン | このリリースの後 |

## 前提とする取り決め

| 項目 | 参照先 / 決めたこと |
| --- | --- |
| プロジェクト構造 | AGENTS.md の「このリポジトリ」。イメージに入るファイルは `containers/base/` に置く |
| テスト戦略 | AGENTS.md の落とし穴。tmux を使うテストは `env -u TMUX` か専用のソケットで起動し、利用者の tmux サーバーに触れない |

## 境界

| 区分 | 内容 |
| --- | --- |
| 常に行う | 既存の tmux のテストを通す |
| 確認してから行う | `/etc/tmux.conf` の既定の変更（設計承認ゲートで見る） |
| 行わない | base への道具の追加（P1）、利用者の環境での `devbase up`（P3） |

## 起票者の推定

| # | 条件 | 推した出所 | この要求での扱い |
| --- | --- | --- | --- |
| S1 | X0 の中継が応答しないのは、手元側に X が無いため | 課題の本文の「原因」2 | 採らない（課題のコメント 1・2 で訂正された。窓の再接続で古い中継が残るため、を今の姿に書いた） |
| S2 | 直し方は「`DISPLAY` を引き継がない」「セッションの開始で `unset DISPLAY`」「X0 が応答するかを確かめ、応答しないときだけ外す」のどれか 1 つ | 課題の本文の「直し方の案」、コメント 1・2 | 設計の決定で選ぶ（要求は解き方を決めない） |
| S3 | `DISPLAY` が無ければ claude は tmux 経由（OSC 52）のコピーを使う | 課題の本文の「直し方の案」 | 前提 1。受け入れ条件 2 で確かめる |
| S4 | 受け入れ条件 1 は「応答しない X0 のときに」`DISPLAY` が claude に渡らない | 課題の本文の「受け入れ条件」 | 受け入れ条件 1。X0 の応答の有無を条件から外し、tmux の中のペインに `DISPLAY` が入らないことを条件にした。応答の有無は確かめた時点のものにすぎず、再接続で後から応答しなくなるため |
| S5 | テストは `tests/containers/test_tmux_*.py` に足せる | 課題の本文の「直し方の案」 | 受け入れ条件 1・3・4 のテストの置き場として設計で使う |

## リクエスト（原文）

<details>
<summary>課題 #547 の本文とコメント（書き手: 起票者）</summary>

> ## 症状
>
> devbase のコンテナの中で、tmux の中の claude（Claude Code 2.1.333）の全画面の UI で文字を選んでコピー（Ctrl+C／クリック）すると、claude が固まる。
>
> - キー入力を受け付けない（端末に入力がたまったまま読まれない）。画面も書き返されない
> - SIGTERM でも終わらない。SIGKILL でしか戻らない
> - 同じ日に 3 回起きた。うち 1 回は、固まった原因を調べ終えて起票しようとしていた別の claude が、同じ操作で固まった
>
> ## 原因
>
> 固まる条件は「`DISPLAY=:0` が、応答しない X の中継を指していること」である。
>
> 1. tmux サーバーの全体の環境に `DISPLAY=:0` が入っている（`tmux show-environment -g DISPLAY` → `DISPLAY=:0`）。tmux の中のプロセスはこれを受け継ぐ
> 2. `/tmp/.X11-unix/X0` で待ち受けているのは本物の X サーバーではなく、VS Code Dev Containers の vscode-server（X の転送の中継）である。手元側に X が無いので、接続は受け付けるが、X の最初の挨拶（ハンドシェイク）を送っても 8 秒待って応答が無い
> 3. claude はコピーのとき `DISPLAY` を見て xclip・xsel・wl-copy を探す。どれも入っていないと、内蔵のアドオンで X に直接つなぐ。この呼び出しは本体のスレッドで動き、待ち時間の上限が無い
> 4. そのため claude の本体は応答を待ち続け、入力も終了の合図も処理できなくなる
>
> 待ち時間の上限なしで X を呼ぶ実装は Claude Code 側の不具合（別途 Anthropic へ報告する）。devbase で直すのは、その不具合を踏まない環境にする部分である。
>
> ## 直し方の案（どれか 1 つ）
>
> - tmux の設定で `DISPLAY` を引き継がない（`update-environment` から外す、または `set-environment -gu DISPLAY`）
> - セッションを始めるときに `unset DISPLAY` する
> - X0 が応答するかを確かめ、応答しないときだけ `DISPLAY` を外す
>
> `DISPLAY` が無ければ、claude は tmux 経由（OSC 52）のコピーを使うので、コピーは今まで通りできる。テストは `tests/containers/test_tmux_*.py` に足せる。
>
> ## 受け入れ条件
>
> - devbase のコンテナで新しく作った tmux セッションの中で、応答しない X0 のときに `DISPLAY` が claude に渡らない
> - tmux の中の claude で文字を選んでコピーしても固まらず、手元のクリップボードに届く
>
> ## 当面の回避
>
> - claude の画面で文字を選ぶときは Shift を押しながら選ぶ（ターミナル本来の選択で、claude を通らない）
> - relay や claude を起動するシェルで `unset DISPLAY` してから起動する

（書き手: 起票者、日付: 2026-11-29。表は省いた。全文は課題を参照）

> devbase で直す中身は変わりません。中継が壊れたときに、`DISPLAY` が claude に渡らないようにすることです。直し方の案のうち「X0 が応答するかを確かめて、応答しないときだけ外す」を選べば、ほかのコンテナの X の転送を残せます。

（書き手: 起票者、コメント 1「原因の訂正」の末尾、日付: 2026-11-29）

> このため、窓がつなぎ直されるたびに、tmux の中の `DISPLAY` が古い中継を指すおそれがあります。直し方の案の中では、tmux で `DISPLAY` を引き継がない案が最も確実です。`update-environment` の既定の `DISPLAY` は attach のときだけ更新されるので、ここでは役に立ちません。

（書き手: 起票者、コメント 2「追加の確認」の末尾、日付: 2026-11-30）

> 課題: #547（本文とコメント 2 件を必ず読む。コメントで原因が訂正されている: X0 の中継は VS Code の窓をつなぎ直すと古いまま残り、新しい窓は X1 を使う。tmux サーバーは窓より長生きし、全体の環境に最初の DISPLAY=:0 を持ち続ける。起票者は「tmux で DISPLAY を引き継がない案が最も確実」と述べている一方、最初のコメントでは「応答するかを確かめて外す案ならほかのコンテナの X の転送を残せる」とも述べている。この選択は設計の決定として、選択肢と理由を並べて書く）

（書き手: AI の起動指示、日付: 2026-11-30）

</details>
