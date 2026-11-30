# tmux の既定設定: tmux の中の claude のコピーが窓のつなぎ直しの後も固まらない（#547）

VS Code の窓をつなぎ直すと、tmux の中のプロセスが応答しない X の中継を指す `DISPLAY` を受け継ぎ、claude がコピーで固まる。
この設計では、base が配る tmux の既定設定（`/etc/tmux.conf`）で `DISPLAY` を tmux の中へ一切引き継がないようにし、claude に
tmux 経由（OSC 52）のコピーを使わせる。X の中継が応答するかを確かめて外す案と、シェルの起動で外す案は、決定 1 に並べて退けた。

## 今の姿

何が起きたか・目的・受け入れ条件は要求仕様書（[issue-547-requirements.md](./issue-547-requirements.md)。要求の正）にある。
この文書は「どう解くか」と「なぜその解き方か」だけを書く。

```mermaid
flowchart LR
  W0["VS Code の窓（つなぎ直す前）"] -- "X0 の中継" --> X0["/tmp/.X11-unix/X0<br/>つなぎ直しの後は応答しない"]
  W1["VS Code の窓（つなぎ直した後）"] -- "X1 の中継" --> X1["/tmp/.X11-unix/X1"]
  T0["端末 DISPLAY=:0"] -- "サーバーを起動" --> G["tmux の全体の環境<br/>DISPLAY=:0"]
  T0 -- "update-environment" --> S["セッション環境<br/>DISPLAY=:0"]
  G --> P["ペインのシェル・claude<br/>DISPLAY=:0 のまま"]
  S --> P
  P -- "コピー" --> X0
```

tmux の中のプロセスの環境は、tmux の 2 つの環境から作られる（[STD1](#標準仕様)）。

| 環境 | いつ作られるか | `DISPLAY` が入る経路 | 窓をつなぎ直した後 |
| --- | --- | --- | --- |
| 全体の環境 | tmux サーバーの起動のとき、起動した端末の環境を写す | 起動した端末の `DISPLAY` | 起動したときの値のまま |
| セッション環境 | セッションを作るとき・attach し直すとき、`update-environment` に挙げた変数を端末から写す | `update-environment` の既定の先頭が `DISPLAY`（[STD2](#標準仕様)） | attach し直すと新しい端末の値になる |
| ペインのプロセスの環境 | ペインを作るとき、上の 2 つを合わせる（セッション環境が勝つ） | 上の 2 つ | ペインを作ったときの値のまま。そのシェルから起動した claude も同じ |

`update-environment` が attach のたびにセッション環境を新しくしても、既にあるペインのシェルの `DISPLAY` は古いままである。
tmux の中で起動した claude や relay は、どの経路でも、窓をつなぎ直す前の X0 を指す `DISPLAY` を受け継ぎ得る。今の
`containers/base/tmux.conf` は `DISPLAY` に触れておらず、tmux の既定のままである。

## 文脈と制約

- base に道具（xclip・xsel・X のクライアント）を足さない。足すと MVV の P1 に当たる
- devbase は tmux のセッションを始める入口を持たない。利用者が端末で `tmux` を打つか、relay などが `tmux new-session` を打つ。
  devbase が全てのセッションに効かせられる置き場は `/etc/tmux.conf` だけである
- `/etc/tmux.conf` の後に `~/.tmux.conf` が読まれ、利用者は既定を上書きできる（[確定仕様](../docs/specifications/kiro-auth-persistence-and-tmux-copy.md)）
- `update-environment` の既定の並びは tmux の版で違う。3.4 は 8 個、3.6 は `MSYSTEM` を足した 9 個、3.7 以降は `WAYLAND_DISPLAY`
  と `XDG_*` を足した 13 個である。どの版でも先頭は `DISPLAY` である（[STD2](#標準仕様)）
- tmux のテストは `env -u TMUX` か専用のソケットで起動し、利用者の tmux サーバーに触れない（AGENTS.md の落とし穴）

## 解き方の全体像

```mermaid
flowchart LR
  T["端末 DISPLAY=:0 / :1"] -- "サーバーを起動" --> G["全体の環境<br/>DISPLAY を消す"]
  T -- "update-environment<br/>（DISPLAY を外す）" --> S["セッション環境<br/>DISPLAY なし"]
  G --> P["ペインのシェル・claude<br/>DISPLAY なし"]
  S --> P
  P -- "コピー（OSC 52）" --> C["tmux → 端末 → 手元のクリップボード"]
```

- この設計では、`/etc/tmux.conf` が 2 行で `DISPLAY` を tmux の中へ引き継がない形にする。1 行目は `update-environment` から
  先頭の `DISPLAY` を外し、2 行目は全体の環境から `DISPLAY` を消す
- tmux の中のどのペインのプロセスも、窓をいつつなぎ直したかに依らず `DISPLAY` を持たない。claude は X につながず、tmux 経由の
  OSC 52 でコピーする
- tmux の外（VS Code の端末で直接）の `DISPLAY` と X の転送は変わらない
- tmux の中で X の転送を使いたい利用者は、`~/.tmux.conf` に 1 行書いて戻せる。戻し方は利用者向けの文書に書く

## 決定の記録

### 決定 1: 窓をいつつなぎ直しても固まらないため、tmux の中へ `DISPLAY` を一切引き継がない

- **質問**: 応答しない X の中継を指す `DISPLAY` が tmux の中の claude に渡らないよう、どこで何を外すか（課題の直し方の 3 案と、
  起票者のコメントが挙げた 2 つの見方から選ぶ）
- **選んだ案**: `/etc/tmux.conf` で、`DISPLAY` を `update-environment` から外し、全体の環境からも消す。中継が応答するかに依らず、
  tmux の中のプロセスには常に `DISPLAY` を渡さない
- 採らなかった案: X0 が応答するかを確かめ、応答しないときだけ `DISPLAY` を外す（起票者のコメント 1 の案。確かめるのはペインや
  セッションを作る一時点だけで、その後に窓をつなぎ直すと、応答していた中継が応答しなくなる。コメント 2 の事象がちょうどこれで、
  確かめた時点の結果が古くなる。確かめる手段（X のハンドシェイクを送る道具）も base に無く、足すと P1 に当たる。devbase は
  セッションを始める入口を持たないので、確かめる処理を差し込む場所も無い）
- 採らなかった案: セッションを始めるときに `unset DISPLAY` する（シェルの設定（`~/.bashrc` から読む devbase のファイル）で
  tmux の中なら外す形になる。対話のシェルを通らない起動、たとえば relay が `tmux new-session '<コマンド>'` で直に起動する claude
  には効かない。tmux の環境に `DISPLAY` が残るので、`run-shell` などの経路にも残る）
- 採らなかった案: `update-environment` だけから外す（全体の環境はサーバーの起動のときの値を持ち続け、セッション環境に `DISPLAY` が
  無いペインへはそれが渡る。実測で、外すのを `update-environment` だけにすると、`DISPLAY=:0` の端末で立てたサーバーのペインに
  `DISPLAY=:0` が残った）
- 採らなかった案: 全体の環境からだけ消す（`update-environment` がセッションを作った端末の `DISPLAY` をセッション環境へ写し、
  ペインに渡る。つなぎ直しの後は古くなる）
- **代償**: tmux の中で X の転送を使う GUI のプログラムが、既定では表示できなくなる。base に X のクライアントは無く、gcloud などは
  `DISPLAY` の無い経路を案内しているので、既定の使い方で失うものは無いと見る。使いたい利用者は決定 3 の 1 行で戻せる
- 作り方: 標準に倣う
- 比べた候補: STD1 / STD2 / PRD1 / PRD2
- 根拠: Value 1（MVV バージョン 1）。入った時点で使える環境の tmux の中で、日常のコピーが claude を止めないため

### 決定 2: tmux の版で並びが変わっても既定の残りを保つため、`update-environment` は先頭の 1 つだけを消す

- **質問**: `update-environment` から `DISPLAY` だけを外す書き方をどうするか
- **選んだ案**: `set -gu 'update-environment[0]'` で先頭（どの版でも `DISPLAY`）だけを消す。tmux の配列のオプションは消しても
  番号を詰めないので、同じ設定を読み直しても 2 つ目は消えない（実測。下の表）
- 採らなかった案: `DISPLAY` を除いた並びを書き下す（`set -g update-environment "KRB5CCNAME …"`。並びが書いたときの tmux の版に
  固まり、base の tmux が上がって既定に足された変数（3.7 以降の `WAYLAND_DISPLAY` など）を黙って落とす）
- 採らなかった案: 番号を指さずに値で消す（tmux に配列から値で消す書き方は無い。`%if` の書式でも配列の要素を値で探せない）
- **代償**: 将来の tmux が先頭を `DISPLAY` 以外にすると、別の変数を消す。テスト（受け入れ条件 3 の行）が「実効値 = その tmux の
  既定から `DISPLAY` を除いた並び」で縛るので、CI と base を建てた後の確認で気づける
- 根拠: Value 1（MVV バージョン 1）

実測（tmux 3.4、専用のソケット。`containers/base/tmux.conf` に 2 行を足した設定）:

| 操作 | 結果 |
| --- | --- |
| `DISPLAY=:0` の端末でサーバーを起動 → `show -g update-environment` | `[1] KRB5CCNAME` から `[7] XAUTHORITY` の 7 個。`[0] DISPLAY` が無い |
| 同じ設定を `source-file` で読み直す | 同じ 7 個（2 つ目を消さない） |
| `DISPLAY=:1 SSH_AUTH_SOCK=/x/y` の端末から新しいセッション → `show-environment -t` | `SSH_AUTH_SOCK=/x/y`。`DISPLAY` の行は無い |
| `show-environment -g` の `DISPLAY` | 0 行 |
| `DISPLAY=:1` の端末から既にあるセッションへ `new-window` → ペインの `env` | `DISPLAY` が無い |

### 決定 3: X の転送を tmux の中で使いたい利用者が戻せるよう、戻し方を利用者向けの文書に書く

- **質問**: 既定で外した `DISPLAY` を、利用者が tmux の中で使いたいときにどう戻すか
- **選んだ案**: `~/.tmux.conf` に `set -ga update-environment DISPLAY` と書く戻し方を、利用者向けの文書の tmux の既定設定の節に書く。
  戻すと、セッションを作った端末・attach し直した端末の `DISPLAY` がセッション環境に入り、その後に作るペインに渡る。既にある
  ペインのシェルは古いままなので、窓をつなぎ直すとこの課題の固まりがまた起き得ることも書く
- 採らなかった案: 戻すための devbase の設定（環境変数など）を足す（`~/.tmux.conf` という tmux の既存の上書きの仕組みで足り、
  devbase の側に新しい入口を持つ理由が無い）
- **代償**: `~/.tmux.conf` は永続化の対象外なので、戻した利用者はコンテナを作り直すたびに書き直す（既存の個人設定と同じ扱い）
- 根拠: Value 2（MVV バージョン 1）。今ある個人設定の置き場で利用者の選択を残す

## 影響と危険

- **働く範囲**: base イメージと、それから派生したイメージで作ったコンテナの tmux。base を建て直し、コンテナを作り直した後に効く。
  稼働中のコンテナでは `tmux source-file /etc/tmux.conf` で 2 行を読み込めるが、既にあるペインのシェルの `DISPLAY` は残る
- **プロジェクトごとに違うもの**: 無い。全プロジェクトで同じ既定で、利用者ごとの違いは `~/.tmux.conf` で受ける
- **当たるモード**: 該当しない（開発環境のイメージの既定の変更で、NDF のモードに依らない）
- **壊れうる箇所**: tmux の中で `DISPLAY` を見て GUI を開くプログラムは、既定では開かなくなる。`gcloud auth login` は既に
  `DISPLAY` の無い経路を案内している（[Google 認証](../docs/user/google-auth.md)。tmux の外の端末には `DISPLAY` が入るのに
  「コンテナ内には無い」と書いている食い違いは、範囲外として #548 に残した）。`xdg-open` などで手元のブラウザを開く使い方は
  devbase では `BROWSER` の経路で行い（[環境変数ガイド](../docs/user/environment-variables.md)）、`DISPLAY` に依らない
- **同じファイルを触る別の変更**: `containers/base/tmux.conf` を触る開いた Pull Request は無い（2026-11-30 に `gh pr list` で確かめた）
- **`XAUTHORITY` と `WINDOWID`**: X に関わるが、`DISPLAY` が無ければ X につながないので残す。外す変数を増やすと、決定 2 の
  「既定の残りを保つ」が崩れる
- **`WAYLAND_DISPLAY`**: tmux 3.7 以降の既定に入る。VS Code Dev Containers が Wayland を転送するのは WSL から開いたときだけである
  （[PRD1](#主要な製品)）。claude は Wayland では `wl-copy` を探すだけで、直接つながない（課題の本文の観察）。この課題では扱わず、
  base の tmux が 3.7 以上になったときに同じ形の事象が出るかを確かめる（「未確認のまま残ること」）

## 用語

| 用語 | 意味 | 用語集への反映 |
| --- | --- | --- |
| X の中継 | VS Code Dev Containers の vscode-server が、コンテナの中の `/tmp/.X11-unix/X<番号>` で待ち受け、接続を VS Code の窓を通して手元の X へ渡すもの。窓をつなぎ直すと古い中継は応答しないまま残り、新しい中継は次の番号に作られる | 追加 |
| 全体の環境 | tmux サーバーが持つ、すべてのセッションに共通の環境変数（`show-environment -g`）。サーバーを起動したときの環境を写して作り、ペインを作るときにセッション環境と合わせる | 追加 |

## テスト設計

| 受け入れ条件・不変条件 | どの振る舞いで縛るか | どう壊したら落ちるべきか |
| --- | --- | --- |
| 1. ペインに `DISPLAY` が入らない | `DISPLAY=:0` の端末で `containers/base/tmux.conf` を読ませてサーバーを起動し、`DISPLAY=:0` と `DISPLAY=:1` の端末から作ったセッション・ウィンドウ・分けたペインのプロセスの環境に `DISPLAY` が無い。全体の環境にも無い | 2 行のどちらか一方を消すと落ちる（`update-environment` の行を消すとセッション環境から、全体の環境の行を消すとサーバーを起動した端末の値が、ペインに渡る） |
| 3. ほかの変数はこれまでどおり写る | 実効の `update-environment` が、そのテストを走らせる tmux の既定（設定を読まない tmux の値）から `DISPLAY` だけを除いた並びと一致する。`SSH_AUTH_SOCK` を持つ端末から attach し直すと、セッション環境の `SSH_AUTH_SOCK` が新しい値になる | 並びを書き下す形にして版の既定と違えると落ちる。先頭以外を消すと落ちる |
| 3. 読み直しで壊れない | 同じ設定を `source-file` でもう一度読ませても、実効の `update-environment` が変わらない | 読み直すたびに要素が減る書き方にすると落ちる |
| 4. ほかの既定値は変わらない | 既存の `tests/containers/test_tmux_conf.py` のテスト（`mouse`・`set-clipboard`・入れ子のコピー・キーの割り当てなど）がそのまま通る | 既存のテストが縛っている |
| 5. 個人設定で戻せる | 利用者の設定に `set -ga update-environment DISPLAY` を足すと、`DISPLAY=:1` の端末から作ったセッションのペインに `DISPLAY=:1` が入る。利用者向けの文書に同じ 1 行がある | `/etc/tmux.conf` 側で後から読む設定を潰す形（フックなど）にすると落ちる |
| 2. 窓をつなぎ直した後も claude のコピーが固まらない | 手動確認（リリース後テスト）。要求仕様書の「検証手段」の手順で確かめる | — |

## どこを変えるか

詳細設計はこのセクションに畳む。新設する関数 0・シグネチャを変える関数 0 のため。

| ファイル | 変える中身 | 決定 |
| --- | --- | --- |
| `containers/base/tmux.conf` | 末尾に、`DISPLAY` を引き継がない理由（#547）のコメントと 2 行（`set -gu 'update-environment[0]'`・`set-environment -gu DISPLAY`）を足す。コメントに、先頭が `DISPLAY` であることを前提にしていることと、戻し方を書く | 1・2 |
| `tests/containers/test_tmux_conf.py` | テスト設計の受け入れ条件 1・3・5 の行のテストを足す。tmux の起動は既存の専用ソケットの形に倣う | 1・2・3 |
| `docs/user/container-operations.md` | 「tmux（ターミナル）の既定設定」の表に `update-environment` と全体の環境の行を足し、「個人設定で上書きする」に戻し方の 1 行と、既にあるペインは古いままになる注意を書く | 3 |
| `CHANGELOG.md` | `[Unreleased]` に、tmux の中へ `DISPLAY` を引き継がなくなったことと、戻し方を書く | 1・3 |

確定仕様（`docs/specifications/kiro-auth-persistence-and-tmux-copy.md`）への反映は確定仕様化の工程で行う。

## 設計の結果

| 課題 | 扱い | 統合先 | 触るファイル |
| --- | --- | --- | --- |
| #547 | 実装する | — | `containers/base/tmux.conf`、`tests/containers/test_tmux_conf.py`、`docs/user/container-operations.md`、`CHANGELOG.md` |

## 未確認のまま残ること

| 項目 | 内容 |
| --- | --- |
| claude が `DISPLAY` の無いときに OSC 52 でコピーすること | 要求の前提 1。手元の VS Code での実際のコピーはリリース後テスト（受け入れ条件 2）で確かめる |
| base の tmux（ubuntu:26.04 のパッケージ）での実効値 | この設計の実測は tmux 3.4 で行った。base の tmux の版での実効値は、実装で base を建て直してから確かめる（手元に base のイメージが無い） |
| tmux 3.7 以降で `WAYLAND_DISPLAY` が同じ形の事象を起こすか | base の tmux が 3.7 以上になったときに確かめる。今の base の tmux の既定には入っていない |

## 外部の調査

| 種類 | 調べるか | 理由 |
| --- | --- | --- |
| 標準・仕様 | 調べる | tmux の環境の作り方と `update-environment` の既定が、外す場所と書き方を決める |
| 主要な製品 | 調べる | `DISPLAY` を渡すのは VS Code Dev Containers で、その振る舞いと止める設定の有無が案の比べ方に効く |
| ライブラリとサービス | 調べない | 足すものは tmux の設定 2 行で、使える道具を選ぶ判断が無い。X を確かめる道具を足す案は P1 に当たるので比べない |

### 標準・仕様

| # | 標準・仕様 | 何を定めているか | 設計への反映 | 出典 |
| --- | --- | --- | --- | --- |
| STD1 | tmux(1) の「GLOBAL AND SESSION ENVIRONMENT」 | サーバーの起動のときに環境を全体の環境へ写す。ウィンドウを作るときに全体の環境とセッション環境を合わせ、両方にある変数はセッション環境が勝つ。`update-environment` はセッションを作るとき・attach し直すときにセッション環境を端末から更新する | 2 つの環境の両方から外す（決定 1） | https://github.com/tmux/tmux/blob/master/tmux.1 （2026-11-30） |
| STD2 | tmux の `update-environment` の既定（`options-table.c`） | 3.4: `DISPLAY KRB5CCNAME SSH_ASKPASS SSH_AUTH_SOCK SSH_AGENT_PID SSH_CONNECTION WINDOWID XAUTHORITY`。3.6・3.6a: 3.4 に `MSYSTEM` を足す。3.7・3.8: さらに `WAYLAND_DISPLAY`・`XDG_CURRENT_DESKTOP`・`XDG_SESSION_DESKTOP`・`XDG_SESSION_TYPE` を足す。どの版も先頭は `DISPLAY`。存在しない変数はセッション環境から消す印になる | 先頭の 1 つだけを消す（決定 2）。並びを書き下さない | `gh api "repos/tmux/tmux/contents/options-table.c?ref=<版>"`（3.4・3.6・3.6a・3.7・3.8、2026-11-30）、tmux(1) の `update-environment` |

### 主要な製品

| # | 製品 | どう解いているか | 設計への反映 | 出典 |
| --- | --- | --- | --- | --- |
| PRD1 | VS Code Dev Containers の X11 と Wayland の転送 | 手元に `DISPLAY` があると、X11 の表示をコンテナへ転送する。Wayland は WSL から開いたときだけ転送する | `DISPLAY` が入るのは Dev Containers の転送による。tmux の外は Dev Containers の振る舞いのままにする | https://github.com/microsoft/vscode-docs/blob/main/remote-release-notes/v1_75.md （`gh api` で取得、2026-11-30） |
| PRD2 | tmux 自身の環境の扱い | attach し直したときに新しい端末の値でセッション環境を更新するが、既にあるペインのプロセスの環境は変えない | `update-environment` に頼る案（attach で直る）は、既にあるペインのシェルから起動する claude を救えない（決定 1） | STD1 と同じ。専用のソケットでの実測（決定 2 の表） |

### 確かめられなかったこと

| 対象 | 試した手段 | 結果と理由 |
| --- | --- | --- |
| VS Code Dev Containers に X の転送を止める設定があるか | 検索「VS Code Dev Containers forward X11 setting dev.containers DISPLAY」 | 止める設定の公式の記述は見つからなかった。拡張の設定の一覧は取得していない。あっても利用者の手元の VS Code の設定で、devbase の既定では変えられない |
