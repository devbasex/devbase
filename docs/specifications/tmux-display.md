# tmux の中へ DISPLAY を引き継がない

## 概要

base イメージが配る tmux の既定設定（`/etc/tmux.conf`。実体は `containers/base/tmux.conf`）は、tmux の中のプロセス
（ペインのシェルと、そこで起動した Claude Code など）へ `DISPLAY` を渡さない。tmux の中の Claude Code は X につながず、
tmux 経由の OSC 52 で手元のクリップボードへコピーする。tmux の外の端末（VS Code の端末で直接）の `DISPLAY` と X の転送は
変えない。

## 用語

この仕様で使う「X の中継」「全体の環境」「セッション環境」は [用語集](../glossary.md) の語である。

## 背景

VS Code Dev Containers は、コンテナの中に X の中継を作って `/tmp/.X11-unix/X0` で待ち受けさせ、端末に `DISPLAY=:0` を渡す。
窓を再接続する（Reload Window など）と、古い中継は手元側が切れたまま X0 を持ち続け、接続は受け付けるが X のハンドシェイクに
応答しない。新しい窓の中継は空いている次の番号（X1）に作られる。

tmux のサーバーとペインは窓より長生きする。ペインのプロセスの環境は、tmux の全体の環境とセッション環境を合わせて作られ
（両方にある変数はセッション環境の値）、作った後は変わらない。

| 環境 | いつ作られるか | `DISPLAY` が入る経路（tmux の既定） |
| --- | --- | --- |
| 全体の環境 | tmux サーバーの起動のとき、起動した端末の環境をコピーする | 起動した端末の `DISPLAY` |
| セッション環境 | セッションを作るとき・attach し直すとき、`update-environment` に挙げた変数を端末からコピーする | `update-environment` の既定の先頭の `DISPLAY` |
| ペインのプロセスの環境 | ペインを作るとき、上の 2 つを合わせる | 上の 2 つ |

このため tmux の既定のままでは、窓を再接続した後も、tmux の中のプロセスが応答しない X0 を指す `DISPLAY` を受け継ぎ得る。
Claude Code は、コピーのときに xclip・xsel・wl-copy が無いと内蔵のアドオンで `DISPLAY` の X へ直接つなぎ、待ち時間の上限なしに
応答を待つ。本体が止まり、入力も SIGTERM も処理できず、SIGKILL でしか戻らない。待ち時間の上限が無いのは Claude Code 側の
不具合で、devbase はその不具合を踏まない環境を既定にする。

`DISPLAY` は、X の中継が応答するかに依らず常に外す。応答を確かめても、その後の窓の再接続で結果が古くなるためである。
確かめる道具（X のクライアント）は base に無く、devbase は tmux のセッションを自分で起動しないので、確かめる処理を
差し込む場所も無い。シェルの設定で `unset DISPLAY` する形は、relay が `tmux new-session '<コマンド>'` で直に起動する
Claude Code のように、対話のシェルを通らない起動に効かないため採らない。

## 対象範囲

- base イメージと、それから派生したイメージで作ったコンテナの tmux
- 含まない: tmux の外で動くプロセスの `DISPLAY`、利用者がホストで動かす tmux、利用者の `~/.tmux.conf`、
  Claude Code と VS Code Dev Containers の振る舞いそのもの

## 仕様

### tmux の既定設定

`containers/base/tmux.conf` の末尾に、理由（#547）のコメントと次の 2 行を置く。

```tmux
set -g 'update-environment[0]' DEVBASE_NO_DISPLAY
set-environment -gu DISPLAY
```

| 行 | 働き |
| --- | --- |
| `set -g 'update-environment[0]' DEVBASE_NO_DISPLAY` | `update-environment` の先頭（tmux 3.4〜3.8 のどの版でも `DISPLAY`）を、どの端末にも無い名前で置き換える。セッションを作る・attach する端末の `DISPLAY` がセッション環境へ写らない |
| `set-environment -gu DISPLAY` | サーバーを起動した端末からコピーした全体の環境の `DISPLAY` を消す |

2 行は両方要る。`update-environment` だけから外すと、ペインに全体の環境の `DISPLAY` が渡る。全体の環境からだけ消すと、
セッションを作った端末の `DISPLAY` がセッション環境を通ってペインに渡る。

`DEVBASE_NO_DISPLAY` は端末の環境に無いので、tmux はセッション環境でこの名前を消した扱いにする（`show-environment` に
`-DEVBASE_NO_DISPLAY` の行が出る）。この名前の変数はどこにも無く、ペインのプロセスの環境は変わらない。

`update-environment` は先頭の 1 つだけを置き換え、2 つ目以降（`KRB5CCNAME`・`SSH_AUTH_SOCK`・`XAUTHORITY` など）は tmux の
版の既定のまま残す。

- 並びを書き下さない。書き下すと、tmux が上がって既定に足された変数を黙って落とす
- [0] を消して空けない（`set -gu 'update-environment[0]'`）。`set -ga` は空いている一番小さい番号に値を入れるので、
  利用者が `~/.tmux.conf` で足した最初の変数（[環境変数ガイド](../user/environment-variables.md)が勧める
  `VSCODE_IPC_HOOK_CLI` など）が [0] に入り、`/etc/tmux.conf` を読み直したときに消える。[0] を埋めたまま置き換えるので、
  読み直しても書き換わるのは [0] だけである

### 常に成り立つ条件

- 既定設定で起動した tmux の中のペインのプロセスの環境には、サーバーを起動した端末・セッションを作った端末・attach した
  端末のどれが `DISPLAY` を持っていても、`DISPLAY` が無い
- `update-environment` の `DISPLAY` 以外の変数は、これまでどおり attach のたびにセッション環境へコピーされる
- `/etc/tmux.conf` を何度読み直しても、実効の `update-environment` は変わらず、利用者が `set -ga` で足した変数も残る

### 先頭が `DISPLAY` であることの確かめ

この設定は、tmux の既定の `update-environment` の先頭が `DISPLAY` であることを前提にする。将来の tmux で先頭が変わると、
別の変数を置き換えて黙って落とす。tmux の版は CI のランナーと base で別々に上がるので、2 か所で確かめる。

| 場所 | 確かめ方 | 外れたとき |
| --- | --- | --- |
| base のビルド（`containers/base/Dockerfile`） | `/etc/tmux.conf` の `COPY` の後の `RUN` で、`env -u TMUX tmux -f /dev/null -S /tmp/devbase-tmux-check start-server \; show -gv 'update-environment[0]'` の出力が `DISPLAY` と一致すること | 理由を標準エラーへ出し、ビルドを止める |
| CI のテスト（`tests/containers/test_tmux_conf.py`） | 設定を読まない tmux の既定の [0] が `DISPLAY` であること | テストが落ちる |

### 個人設定で戻す

tmux の中で X の転送を使いたい利用者は、`~/.tmux.conf` に次の 1 行を書く。

```tmux
set -ga update-environment DISPLAY
```

戻すと、セッションを作った端末・attach し直した端末の `DISPLAY` がセッション環境に入り、その後に作るペインに渡る。
既にあるペインのシェルは作ったときの `DISPLAY` のままなので、窓を再接続した後にそのシェルで Claude Code を起動すると、
コピーで固まり得る。戻すための devbase 独自の設定は持たない。

## 運用

- `/etc/tmux.conf` はイメージに焼き込まれる。効かせるには base を建て直し、コンテナを作り直す。作り直したコンテナでは
  tmux サーバーが新しく起動して 2 行を読む
- 作り直す前のコンテナでは `/etc/tmux.conf` が古く、`tmux source-file /etc/tmux.conf` でも変わらない。それまでの避け方は
  [コンテナ操作ガイド](../user/container-operations.md#tmuxターミナルの既定設定)にあり、効く範囲で 2 つに分かれる

  | 避け方 | 効く範囲 |
  | --- | --- |
  | Claude Code を起動する前に、そのシェルで `unset DISPLAY` する | 利用者が自分のシェルで起動する Claude Code だけ |
  | `~/.tmux.conf` に同じ 2 行を書いて `tmux source-file ~/.tmux.conf` を打ち、既にあるセッションごとに `tmux set-environment -t <セッション> -u DISPLAY` を打つ | tmux の中で新しく作るペインと、シェルを通らない起動。既にあるセッションの環境には作ったとき（か最後に attach したとき）の `DISPLAY` が残るので、セッションごとの消去を省けない。既にあるペインのシェルでは引き続き `unset DISPLAY` する |

- 代償として、tmux の中で起動した GUI のプログラム（画面を手元に出すもの）は、既定では画面を手元に表示できない。tmux の外の
  端末から起動すれば表示できる。devbase はこれまで tmux の中の X の転送を案内しておらず、`gcloud auth login` は `DISPLAY` の
  無い経路を、手元のブラウザを開く使い方は `BROWSER` の経路を案内している
- `XAUTHORITY` と `WINDOWID` は残す。`DISPLAY` が無ければ X につながないためである
- `WAYLAND_DISPLAY` は扱わない。base の tmux（ubuntu:26.04 の 3.6a）の既定の `update-environment` には入っておらず、
  VS Code Dev Containers が Wayland を転送するのは WSL から開いたときだけである。全体の環境は起動した端末の環境をすべて
  コピーするので、端末にあればペインに渡る
- 切り戻しは `containers/base/tmux.conf` の 2 行（と Dockerfile の確かめ）を消す revert で行う。データの移行は無い

## テスト観点

`tests/containers/test_tmux_conf.py` が、専用のソケットで起動した tmux（`env -u TMUX`。利用者の tmux サーバーに触れない）で
確かめる。

- `DISPLAY=:0` の端末で `containers/base/tmux.conf` を読ませて起動したサーバーで、`DISPLAY=:0` と `DISPLAY=:1` の端末から
  作ったセッション・ウィンドウ・分けたペインのプロセスの環境に `DISPLAY` が無く、全体の環境にも無いこと
- 設定を読まない tmux の既定の [0] が `DISPLAY` であり、実効の `update-environment` がその既定の先頭だけを
  `DEVBASE_NO_DISPLAY` に置き換えた並びと一致すること
- `SSH_AUTH_SOCK` を持つ端末から attach し直すと、セッション環境の `SSH_AUTH_SOCK` が新しい値になること
- 同じ設定を `source-file` で読み直しても実効の `update-environment` が変わらず、利用者が
  `set -ga update-environment " VSCODE_IPC_HOOK_CLI"` で足した変数が残り、その値がセッションの環境に入ること
- 利用者の設定 `set -ga update-environment DISPLAY` で、`DISPLAY=:1` の端末から作ったセッションのペインに `DISPLAY=:1` が
  入り、利用者向けの文書に同じ 1 行があること
- `mouse`・`set-clipboard`・copy-mode の `Ctrl+C` など既定設定のほかの値が変わらないこと（既存のテスト）
- 手動確認: 建て直した base のコンテナを VS Code Dev Containers で開いて tmux を起動し、Reload Window の後に attach して、
  Reload Window の前からあるペインで Claude Code を起動し、文字を選んで `Ctrl+C` を押しても固まらず手元に貼れること
  （リリース後テスト）

## 関連リンク

- [Kiro CLI 認証永続化と tmux コピー操作](kiro-auth-persistence-and-tmux-copy.md)（`/etc/tmux.conf` のコピーの既定）
- [tmux のセッションを名指しで扱うコマンド（tmux-session）](tmux-named-session.md)
- [コンテナ操作ガイド](../user/container-operations.md#tmuxターミナルの既定設定)
- [Google 認証](../user/google-auth.md)
- Issue: [#547](https://github.com/devbasex/devbase/issues/547)
