# Changelog

本プロジェクトの変更履歴を [Keep a Changelog](https://keepachangelog.com/ja/1.1.0/) の形式に沿って記録します。バージョン番号は [Semantic Versioning](https://semver.org/lang/ja/) に従います。

## [Unreleased]

### Added
- **`tmux-menu`（`prefix S`）で、ほかの tmux サーバ（`tmux -L 名前` で立てたもの）のセッションも選べるようにしました（#583）。**
  ほかのサーバが動いているときは、先にサーバの一覧をセッション数付きで出し、選んだサーバのセッションの一覧へ進みます。
  tmux の中では浮いた窓の中に繋がり、`prefix d` で戻ります。動いているのが自分のサーバだけなら、これまでと同じです。
  反映には base と派生イメージの建て直しと、コンテナの作り直しが要ります。
- **dev コンテナを作り直しても、NDF の記録とホスト名が変わらないようにしました（#574）。** dev のインスタンスごとに
  状態のボリューム `devbase_state_<プロジェクト名>_<index>` を作って `/persistent/state` に付け、`NDF_STATE_HOME` を
  `/persistent/state/ndf` へ向けます。同じグループの dev-1 と dev-2 の記録も、別のプロジェクトの記録も混ざりません。ホスト名は
  `<プロジェクト名>-<ホストの要約>-<開発サービス名>-<index>`（例 `myapp-9f8e7d6c-dev-1`）に固定します。ホストの要約は docker の接続先の
  ID から作る 8 桁で、別の端末や別の docker の接続先で同じリポジトリを立ち上げた dev とはホスト名が重なりません（63 文字を超えるときは
  プロジェクト名を切り詰めて短くします。docker の接続先の ID を読めないときは固定しません）。反映には `devbase up` でコンテナを作り直して
  ください。作り直す前の `~/.local/state/ndf` の中身は移しません。
- **dev コンテナに Redmine の CLI（[aarondpn/redmine-cli](https://github.com/aarondpn/redmine-cli) v2.20.3、コマンド名 `redmine`）を
  入れました（#566）。** base とすべての派生イメージで使えます。既定の設定ファイルをグループのボリュームに保存します。
  キーリングに保存した API キーやパスワードは、このボリュームでは引き継がれません。

  ホームの `~/.redmine-cli.yaml` が通常のファイルか、別の保存先を指すリンクの場合、同じコンテナを再起動すればそのファイルや
  リンクが残り、そのまま使われます。**そのコンテナを作り直すと、ホームにだけ保存した Redmine の設定と、ホームに置いたリンクは
  引き継がれません。** グループのボリュームに保存した設定は、作り直した後も同じアカウントグループのボリュームを使う場合に使えます。

  **作り直す前の確認:** 既に Redmine の CLI の設定を持っている場合は、作り直す前に、コンテナで
  `readlink -f ~/.redmine-cli.yaml` を打ち、既定の設定ファイルの実際の保存先を確かめてください。
  - `/persistent/group/.redmine-cli.yaml` と表示された場合は、作り直した後も同じアカウントグループのボリュームを使うなら、同じ設定
    ファイルを使えます。作り直すときにアカウントグループを変えると、同じパスが表示されても、変えた先のグループの設定ファイルを
    使うことになります。以前の設定は引き継がれません。
  - それ以外のパスが表示されたときは、作り直した後のコンテナに設定が引き継がれないことがあります。保存先がコンテナの中にしか無い場所
    （`/home/ubuntu/.redmine-cli.yaml` など）なら、接続先やプロファイルは作り直しで失われ、元に戻せません。
  - `--config` で別のファイルを指定して使っている場合、この結果はそのファイルには当てはまりません。
    `readlink -f <--config に指定したファイルのパス>` も打ち、指定したファイルの保存先を確かめてください。
  - `/persistent/group`・`/persistent/ai`・`/work` の下にあるファイルは、作り直した後も残りますが、ほかのコンテナからも読めます。
    `/persistent/group` の下は同じアカウントグループのすべてのコンテナから、`/persistent/ai` の下はアカウントグループによらず
    すべてのプロジェクトのコンテナから、`/work` の下は別のプロジェクトも含めて同じ番号（index）のコンテナから読めます。
    `/persistent/group` と `/persistent/ai` の下のファイルはスナップショットにも入るので、ホストでスナップショットを読める人も
    読み取れます。
  - コンテナの中にしか無い場所（`/home/ubuntu` の直下など）にあるファイルは、ほかのコンテナとは共有されませんが、中の接続先・
    プロファイル・資格情報ごと作り直しで失われ、元に戻せません。
  - API キーやパスワードを含む設定ファイルは、作り直した後に残したいという理由だけで共有の場所に置かず、そこを読めるコンテナと、
    スナップショットを読める人の範囲が意図どおりかを先に確かめてください。

  **ログインする前の確認:** 初めてログインするときも、設定が引き継がれずにログインし直すときも、ログインする前に、ログインに使う
  コンテナで、これから資格情報を保存する場所を確かめてください。コンテナを作り直した場合は、作り直す前に確かめていても、新しい
  コンテナでもう一度打ってください。
  - 既定の設定ファイルを使う場合は `readlink -f ~/.redmine-cli.yaml` を、`--config` で別の設定ファイルを使い続ける場合は
    `readlink -f <使い続ける設定ファイルのパス>` を打ちます。作り直す前はコンテナの中だけに保存していた場合も、新しいコンテナでは
    保存先が共有の場所に変わることがあります。`--config` に前と同じパスを指定しても、そのファイルが `~/.redmine-cli.yaml` などを
    指すリンクなら、保存先が変わることがあります。
  - `/persistent/group/.redmine-cli.yaml` と表示された場合は、グループのボリュームに保存されます。別のプロジェクトも含めた同じ
    アカウントグループのコンテナに加え、ホストでスナップショットを読める人も、ファイルに保存した資格情報を読み取れます。その人が
    グループのコンテナに入れなくても同じです。
  - 別のパスが表示された場合は、その場所を読める範囲を、スナップショットなどの控えも含めて確認してください。コンテナの中の場所に
    見えても、ボリュームやホストのディレクトリがマウントされていることがあります。`findmnt -T <表示されたパス>` を打ち（ファイルが
    まだ無ければ、ファイルを置くディレクトリのパスを指定します）、`TARGET` の列が `/` 以外なら、マウント元を読めるほかのコンテナと
    ホストの人も範囲に含めてください。
  - **保存先や読み取れる範囲を確認できない場合は、資格情報を入力しないでください。** 確認した範囲で共有してよい場合にだけ、
    ログインしてください。よくなければ、その設定ファイルにはログインしないでください。
  - ログインには、既定の設定ファイルを使う場合は `redmine auth login` を、`--config` で別の設定ファイルを使い続ける場合は
    `redmine auth login --config <使い続ける設定ファイルのパス>` を使います。`--config` を指定しないと、資格情報は既定の設定ファイルに
    保存されます。

  **反映の手順:** base を建て直します。php などの派生イメージを使っている場合は、そのイメージも建て直します。その後、コンテナを
  作り直します（[コンテナ操作ガイド](docs/user/container-operations.md#redmine-の-clibase-以降)）。
- **`devbase list` から、停止中のプロジェクトの設定を変更できるようにしました。** 「プロジェクト設定変更」で、
  `project.yml` のリポジトリ・既定値・`open_editor`・`work_dir`、アカウントグループの宣言、`project.local.yml` の
  `docker` 節を書き換えます。コメントと並び順を残し、検証に通らない値は書きません。
- **手元の ssh の設定（`~/.ssh/config`）に足した接続先を、dev コンテナの ssh で使えるようにしました（#552）。**
  `devbase env init` が `Host` の行と、`ProxyCommand` が呼ぶスクリプトを選ばせ、`devbase env sync` が機密の置き場の
  `SSH_CONFIG_BASE64` へ書きます。コンテナの起動のたびに、そのコンテナ自身の層（`/etc/ssh/ssh_config.d/50-devbase.conf` と
  `/usr/local/bin`）へ復元するので、共通ボリュームの `~/.ssh` は変わらず、手で書いた `~/.ssh/config` が配布された指定に勝ちます。
  **秘密鍵は配りません**（鍵は手で `~/.ssh` へ置きます）。`ProxyCommand` の `AWS_PROFILE`・`AWS_REGION`・`AWS_DEFAULT_REGION` は、
  `env init` で入力した固定の値が `env` で足されます。復元の側は、許可リストにない指示語・`Host *`・コマンドの連結を含む設定と、
  PATH 上の既存のコマンドと同名のスクリプトを置かず、警告して起動を続けます（[環境変数ガイド](docs/user/environment-variables.md#ssh----ssh-の設定の配布)）。
  **`containers/base/entrypoint.sh` を変えたため、base イメージの建て直しが要ります。** 建て直すまでは、値を置いても復元されません。
- **dev コンテナの中で、codex のサンドボックス（bubblewrap）など user namespace を作る道具が、プラグインが何も書かなくても
  動くようにしました（#534）。** devbase が生成する `.docker-compose.scale.yml` の dev のインスタンスへ
  `security_opt: [seccomp=unconfined, apparmor=unconfined]` を足します。**dev コンテナでは Docker の既定の seccomp と AppArmor の
  制限が無くなります。** dev 以外のサービスには足しません。プラグインの `compose.yml` が `seccomp` か `apparmor` を書いていれば、
  その種類は足さずに書いた値を残します。dev サービスに `extends` があるときは、継承元の制限を外さないように、どちらも足しません
  （要る場合は、dev サービスの `security_opt` に直接書きます）。追加を断るには、dev サービスに `seccomp=builtin` と `apparmor=docker-default` を書きます。この書き方は Compose v2.33 以降が要り、
  v2.32 以前では dev コンテナを作れません（[compose.yml ガイドライン](docs/plugin-dev/compose-yml-guidelines.md#8-dev-サービスの-security_opt)）。**動いている dev コンテナには、
  `devbase up`（TUI の「再起動 (up)」も含む）で作り直したときから効きます。** `devbase up` はこれまでどおり dev コンテナを
  すべて作り直すので、作業を保存してから打ってください。ホストの userns の制限（#533）も外れている必要があります。
- **`devbase init`（`install.sh` が呼ぶ）が、ホストの userns の制限を外すようにしました（#533）。** Ubuntu 23.10 以降の
  ホストでは `kernel.apparmor_restrict_unprivileged_userns = 1` が、dev コンテナの中の bubblewrap（codex のサンドボックスなど）の
  user namespace の作成を止めていました。`init` は最後に、変えるキー・置くファイル・緩むこと・戻し方を出してから
  `/etc/sysctl.d/60-devbase-userns.conf` を置き、その場で 0 にします。権限は root・パスワード無しの sudo・端末で尋ねる sudo の順に
  選び、得られなければ打つコマンドを出してインストールを続けます。root とパスワード無しの sudo の端末（CI や、パスワード無しの
  sudo を使う個人の開発機を含む）では、説明を出すだけで尋ねずに外します。**ホスト全体の制限が外れます。** 飛ばすには
  `DEVBASE_SKIP_USERNS=1` を付けて `install.sh` か `init` を打ちます。確かめる・戻すコマンドとして `devbase userns status` / `apply` / `revert` を
  足しました。macOS など VM の中でコンテナが動く端末では、VM の値を読んで変え方の案内だけを出します。ホストの設定だけでは
  codex のサンドボックスは動きません（Docker の既定の seccomp も止めます。#534）。
- **base イメージに [gitleaks](https://github.com/gitleaks/gitleaks) 8.30.1 を入れました。** コミットやファイルに機密が
  混ざっていないかを、コンテナの中で `gitleaks git`・`gitleaks dir` で調べられます。コミットのたびの自動の検査は設定しません。
  **反映には base イメージの建て直しが要ります**（`devbase build base --no-cache`。派生イメージを使っている場合はそれも建て直し、
  コンテナを作り直します。[コンテナ操作ガイド](docs/user/container-operations.md#機密の混入の検査base-以降)）。

### Changed
- **`devbase list` で停止中のプロジェクトを選んだとき、すぐに起動せず操作メニューを出すようにしました。**
  「起動」「スケール変更」「再ビルド」「プロジェクト設定変更」から選びます。先頭が「起動」なので、これまでの Enter 1 回の
  起動は Enter 2 回になります。停止中の「スケール変更」は `project.yml` の `scale` だけを書き換え、起動しません。
- **AI CLI の起動定義を alias から関数にし、`claude` の定義をやめました（#561）。** これまで base イメージの
  `alias claude='claude --dangerously-skip-permissions'` が、`~/.shellrc.d/` に置いた `claude` 関数（NDF の中継など）より
  勝っていました。今後は、置き場所に置いた同じ名前の関数（`function <名前> { ... }` でも `<名前>() { ... }` でも）が勝ちます。
  - **対話シェルの `claude` は、`--dangerously-skip-permissions` を付けずに素の Claude Code を起動します。** 設定を書いていないと、
    ファイルの編集やコマンドの実行のたびに確認が出ます。これまでどおり確認を省くには、全コンテナで共通の
    `~/.claude/settings.json` に `"permissions": {"defaultMode": "bypassPermissions"}` と `"skipDangerousModePermissionPrompt": true` を
    書き足します（既にある `hooks` などは残します。devbase はこの設定を書きません）。対話シェルだけで戻すなら、置き場所に
    `claude() { command claude --dangerously-skip-permissions "$@"; }` を置きます
    （[コンテナ操作ガイド](docs/user/container-operations.md#claude-の確認プロンプト)）
  - `claude` の起動定義を外すために置き場所へ置いた `unalias claude 2>/dev/null || true` のファイルは、要らなくなったので消して構いません
    （置いたままでも誤りは出ません）
  - `claudb`・`gemini`・`codex`・`kiro`・`agy` は今と同じ固定オプションで起動します。関数なので `unalias` では外れません。
    新しく外すときは、置き場所に `unset -f <名前>` か同じ名前の関数（`gemini() { command gemini "$@"; }` など）を書きます。
    置き場所に同じ名前の **alias** を置いた場合は、展開した後に起動定義の関数が呼ばれ、固定オプションが新たに付きます
  - 置き場所の `*.sh` に `unalias <名前>`（`unalias -a` ならすべての名前）の行があれば、起動定義はその名前の関数を定義せず、
    これまでどおり素の CLI が起動します。`2>/dev/null || true` を付けずに書いていると、シェルを開くたびに `not found` が出るので、
    その行を `unset -f <名前>` に書き換えるか、`2>/dev/null || true` を付けてください
  - **反映には `devbase build base --no-cache` が要ります。** `devbase up` だけでは反映されません。派生イメージも建て直し、
    稼働中のコンテナは `devbase down` → `devbase up` で作り直してください

### Fixed
- **スナップショットの新しい世代の作成に失敗したとき、作りかけのディレクトリを `backups/` に残さないようにしました（#585）。**
  これまでは `devbase snapshot list` にもローテーションにも載らないまま残り、失敗のたびに増えてディスクを使い続けていました。
  消すのは失敗した回に作ったディレクトリだけで、既にあった世代は変わりません。消せないときは場所を警告に出します。
  以前の失敗で残ったものは自動では消えません。`backups/` にあって `devbase snapshot list` に出ない名前を確かめ、
  不要なら `devbase snapshot delete <名前>` で消してください。
- **スナップショットの新しい世代と復元前バックアップで、tar が途中で失敗した控えを成功として記録しないようにしました（#586）。**
  これまでは後段の zstd が成功すると、中身の欠けた控えも成功と記録していました。今後は `devbase snapshot create` が
  エラーで止まり、`devbase up` は警告を出して起動を続けます。復元前バックアップが失敗したときは警告を出し、控え無しで復元を
  続けます。作成済みの世代に欠けがあるかは見分けられません。心配な場合は `devbase snapshot create --full` で新しい世代を作ってください。
- **`plugins.yml` を読めないときに、登録と `projects/` のシンボリックリンクを失わないようにしました（#589）。**
  以前は、競合の印が残るなどして YAML として読めないと空の登録とみなし、`devbase plugin repo add` などの次の保存で全部の登録を
  上書きし、`devbase plugin sync` は `projects/` のシンボリックリンクを全部消して終了コード 0 で終わっていました。
  ファイルのパスと理由を示して終了コード 1 で止まり、どちらも変えません。ファイルを直せば元の登録のまま使えます。
  中身が空のファイルも、読めないファイルとして扱います。ファイルが無いときは、これまでどおり空の登録として扱います。
- **`devbase snapshot restore` が、対象ボリュームを使うコンテナが動いているときは、何も消さずに止まるようにしました（#587）。**
  これまでは確かめずに中身を消して書き戻し、別のプロジェクトで動いているコンテナの設定も入れ替えていました。動いている
  コンテナの名前を挙げるので、`devbase down` で止めてから打ち直してください。`devbase down` は古い世代も消すため、
  戻したい世代が保持の数から外れるときは、代わりに `docker stop <コンテナ名>` で止めてください。
- **VS Code の窓を再接続（Reload Window など）した後に、tmux の中の Claude Code で文字を選んでコピーすると固まる
  問題を直しました（#547）。** 再接続すると古い X の転送の中継が応答しないまま残り、tmux の中のプロセスはその中継を
  指す `DISPLAY` を受け継いでいました。Claude Code はコピーのときにその X を待ち続け、強制終了するしかありませんでした。
  base イメージの tmux の既定（`/etc/tmux.conf`）で、tmux の中へ `DISPLAY` を引き継がないようにしました
  （`update-environment` の先頭の `DISPLAY` を置き換え、tmux の全体の環境から `DISPLAY` を消します）。Claude Code は
  tmux 経由（OSC 52）でコピーします。**tmux の中で起動した GUI のプログラムは、既定では画面を手元に表示できなくなります。**
  tmux の外の端末は変わりません。元に戻すには `~/.tmux.conf` に `set -ga update-environment DISPLAY` と書きます
  （[コンテナ操作ガイド](docs/user/container-operations.md#tmuxターミナルの既定設定)）。**効かせるには base イメージを
  建て直し、コンテナを作り直します。** それまでの避け方も同じ文書にあります。
- **tmux の中でさらに tmux を動かしたとき（入れ子）も、内側の tmux の `Ctrl+C` のコピーが手元の PC のクリップボードに
  届くようにしました（#528）。** base イメージの tmux の既定に `set -s set-clipboard on` を足し、ペインの中のプログラムが
  送る OSC 52 を外側の端末へ中継します。ペインの中から読み取ることはできません。元に戻すには `~/.tmux.conf` に
  `set -s set-clipboard external` と書きます。**効かせるには base イメージを建て直します。**
- **Remote-SSH で入ったホストの tmux から、手元の PC の VS Code にエディタが開くようにしました（#523）。**
  以前のクライアントが作った tmux のペインで、IPC ソケットを tmux のセッション環境から拾い直しても、起動されるのは
  ペインの `PATH` の先頭にあるホストのデスクトップ版の `code` で、手元の PC には何も開いていませんでした。
  拾い直したときは、セッション環境の `VSCODE_GIT_ASKPASS_NODE` からそのソケットと同じ VS Code サーバーの
  `remote-cli` を求め、`PATH` の先頭に入れて起動します。見つからないときは理由と設定の案内を警告に出し、
  これまでどおり起動します。**効かせるには `~/.tmux.conf` の `update-environment` に `VSCODE_GIT_ASKPASS_NODE` を
  入れます**（[環境変数ガイド](docs/user/environment-variables.md)の tmux の節の推奨設定に含まれています）。

## [4.2.0] - 2026-11-06

### Added
- **リポジトリ・プラグイン・プロジェクトを新規に足すコマンドを足しました（#514）。**
  `devbase plugin repo create <repo>`・`devbase plugin create <repo>`・`devbase project create <repo>` は、GitHub の URL か
  `owner/repo` を受け、権限の確認からファイルの配置・PR・マージ・手元への取り込み・登録までを 1 回で行います。
  新しいリポジトリは private で作り、`--public` のときだけ公開します。`project create` は入れ先のプラグインとアカウントグループを
  引数か既存の値から決め、決まらないときは端末で聞きます。変更の前に作成の計画を示して確認し、端末が無いときは `--yes` が要ります。
  コンテナは起動しません。`gh` が要るのはこの 3 つのコマンドだけです。

### Changed
- **`devbase list` の TUI のプラグインのメニューを、用途で分けた 2 階層に組み直しました（#514）。**
  第 1 階層は「見る」「新規追加」「導入・更新」「削除」「保守」で、これまでの操作はすべてこの下にあります。
  「新規追加」から上の 3 つの操作を実行できます。

## [4.1.1] - 2026-10-31

派生イメージ（`general`・`php`・`php85`）の言語サーバ（#236）は、`devbase build` でイメージを建て直した後に届きます。

### Added
- **自分で OpenBao サーバを立てて使うための文書とポリシーの雛形・試用の構成を足しました（#295）。**
  [OpenBao サーバを用意する](docs/user/openbao-server.md)が、個人の形（自分で 1 台）・チームの形（チームで 1 台）・
  既存のサーバの形（組織のサーバへ接続）の 3 つを分け、KV v2 のマウント・AppRole・ポリシー・entity と alias・
  ロール・端末ごとの `secret_id` の発行と失効を `bao` のコマンドで示します。ポリシーの雛形（`version: 1` / `2`）と、
  開発モードの OpenBao を手元に立てる試用の構成（`compose.yml`）は `docs/user/openbao/` にあります。
  個人の形もアカウントグループごとの置き場（`version: 2`）を使い、プロジェクトで `DEVBASE_ACCOUNT_GROUP=personal` を
  宣言します。接続のコマンドと引数、既存のサーバへの接続の手順は変わりません。
- **`general`・`php`・`php85` の派生イメージに、Python・TypeScript・PHP の言語サーバを入れました（#236）。**
  `pyright-langserver`（pyright 1.1.414）・`typescript-language-server`（6.0.2、TypeScript 5.9.3 を使う）・
  `intelephense`（1.18.5）が PATH の上にあり、コンテナに入った時点で Claude Code の公式 LSP プラグインから起動できます
  （プラグインは利用者が入れます）。言語サーバは `/opt/language-servers` に root で入り、利用者の `npm i -g` の領域とは
  分かれます。`tsc` は base と同じ 7.0.2 のままです。イメージの展開後の大きさは約 148MB 増えます。
  base とほかの派生イメージは変わりません。届くのはイメージを建て直した後です（`devbase build`）。
  Serena の MCP は今までどおり、初回の起動で `serena-agent` と自分の言語サーバを取得します（ネットワークが要ります）。

### Changed
- **`devbase list` の TUI の「エディタを開く (open)」で、dev コンテナが 2 つ以上動いているときは開くものを選べるようにしました。**
  これまでは常に既定の番号（`DEVBASE_OPEN_INDEX`、無ければ 1）を開いていました。カーソルの初期位置は既定の番号で、
  Esc でサブメニューへ戻ります。動いているものが 1 つのときと、CLI の `devbase open` の振る舞いは変わりません。
- **`https://dl.basex.jp/` を devbase の紹介ページにしました。** これまでのワンライナーだけの案内に替え、できること・
  はじめ方・コマンドの体系・はじめから入っている道具・ドキュメントへの入口を 1 枚にまとめました（コピーのボタン付き）。
  ロゴ（base の上に層が積まれる形）とアイコンは自前で描いたものです。ページの正本は `site/index.html` です。ワンライナーの URL（`https://dl.basex.jp/i`）と配信の中身は変わりません。
- **シェル補完（bash・zsh）が、`--context NAME` を受け付けるすべてのサブコマンドで `--context` を出すようにしました（#435）。**
  これまでは `open` と `project post-start` だけでした。`up`・`down`・`ps`・`login`・`scale`・`build`・`rebuild`、
  `project` / `container` の配下（`logs`・`profile up|down|list` を含む）、`env exec`・`env token` で、`-` を打って補完すると
  `--context` が候補に出ます（`devbase up web -<TAB>` のようにプロジェクト名の後でも出ます）。値（docker context の名前）は補完しません。
  `-` で始まらない語の候補は変わりません。
- **スナップショットが、作り直せる一時ファイル・ログ・取り直せる取得物を控えないようにしました（#368）。**
  既定で `.codex/logs_2.sqlite`（`-wal`・`-shm` を含む）・`.codex/.tmp`・`.codex/cache`・`.claude/plugins/cache`・
  `.claude/plugins/marketplaces`・`.serena/logs`・`.gemini/tmp/*/logs.json`・`.gemini/tmp/*/logs` を、フル・差分・
  復元前バックアップから外します。会話の記録（`.gemini/tmp/<プロジェクト>/chats/` を含む）・入れたプラグインの一覧と
  データ・`.serena/language_servers` はこれまでどおり控えます。外したパスは復元後のボリュームに無く、各 CLI が作り直します。
  `backups/exclude.yml` の `exclude` にボリュームの中の相対のパスを並べると、除外を足せます。
  世代の `meta.yml` に作ったときの除外の一覧（`exclude`）を残し、今と違う除外の一覧の世代へは差分を積みません。
  **更新後の最初の `devbase up` の自動スナップショットは、系列ごとに新しい世代（フル）を作ります。**
  除外の一覧が違う世代を `devbase snapshot create --name` で指定すると、差分を作らずに終了コード 1 で止まります。
  既存の世代はそのまま一覧・復元できます。
- **VS Code Server の本体（`~/.vscode-server/bin`）だけを全コンテナ共通の 1 本のボリューム `devbase_vscode-server-bin` に
  置くようにしました（#463）。** これまではコンテナ 1 つに 1 本の `devbase_vscode_<プロジェクト>_<番号>` が
  `~/.vscode-server` を丸ごと持ち、VS Code の更新のたびに約 0.6GB の版が各ボリュームへ溜まっていました。
  今は本体の版をプロジェクトとインスタンスの数だけ重ねて持たず、コンテナの起動が `bin/` の版を新しい順に 5 つまで残し、
  同時の展開で残った入れ子の本体と古い展開の途中のディレクトリも消します（この片付けは base と派生イメージを
  建て直した後から効きます）。
  **拡張機能・リモート側の設定（`data/Machine/settings.json`）・ローカル履歴・拡張機能がリモート側に保存する状態は、
  ボリュームに置かずコンテナの書き込みレイヤーに残るため、`devbase up` でコンテナを作り直すたびに消えるようになります。**
  手で入れた拡張機能は入れ直しになり、Dev Containers の既定の拡張機能は作り直しの後の attach で入り直します。
  `window.title` は `devbase up` が毎回書き直します。`docker restart` と端末の再起動では消えません。
  移った後の最初の attach で本体（約 215MB）を取り直します。以前の `devbase_vscode_<プロジェクト>_<番号>` は付けず、
  中身も引き継がず、devbase は消しません。残っている間は `devbase up` の最後に名前と消すコマンドが出るので、
  利用者が `docker volume rm` で消してください（[使わなくなった VS Code Server ボリュームを消す](docs/user/container-operations.md#使わなくなった-vs-code-server-ボリュームを消す)）。
  建て直す前のイメージでも attach できるよう、`devbase up` / `scale` / `project post-start` の起動の後の処理が
  `~/.vscode-server/bin` を開発ユーザーが書ける形に揃えます。

### Fixed
- **VS Code の attach が「Copy extensions to remote」で止まらないようにしました（#507）。**
  Dev Containers 拡張は、拡張のキャッシュを VS Code を動かしている手元の端末に 1 つ持ち、拡張の名前だけで選んで
  コンテナへ送ります。arm64 の端末（Mac など）と x86_64 のサーバーの両方へ同じ VS Code から attach すると、
  別の CPU 向けの拡張が送られて止まっていました。dev コンテナへ名前 `vscode` のボリュームを `/vscode` に付け、
  拡張のキャッシュと VS Code Server の新しい版の本体を docker ホストごとの置き場に持たせます。コンテナを作り直しても、
  拡張は取り込み直しません。拡張のキャッシュは `devbase up` などの起動の後の処理が拡張ごとに新しい 3 版へ減らします。
  反映するには `devbase up` でコンテナを作り直します。**同じ docker ホストの dev コンテナは、プロジェクトごとにすべて
  作り直してください。** `~/.vscode-server/bin` は全 dev コンテナで共有のボリュームで、作り直したコンテナは
  そこへ `/vscode` を指すリンクを置きます。作り直していないコンテナには `/vscode` が無く、そのリンクは切れて見えます。
- **TLS を傍受するプロキシ（Netskope など）の下でも、ホストの devbase が OpenBao へ繋がるようにしました（#497）。**
  OpenBao の証明書を OS の信頼ストア（macOS はキーチェーン）で検証します。これまでは Python の既定の CA で検証し、
  プロキシの CA を知らずに `OpenBao へ到達できないため、…のキャッシュを使います` と出てキャッシュへ落ち、書き込みも
  できませんでした。`SSL_CERT_FILE` や別に置いた Python 3.12 で打つ回避は要りません。検証は緩めず、OpenBao 以外の
  通信（boto3 など）の検証は変わりません。依存に `truststore` を足しました。次の `devbase` の起動で自動で入ります。
- **`devbase up` / `devbase scale` の起動の待ちの時間切れの文言が、巡の回数と実際に待った秒数を出すようにしました（#374）。**
  制限は 1 秒休む巡の回数（60 巡）で数え、docker の呼び出しにかかる時間を含まないため、実際に待つ時間は 60 秒より
  長くなります。これまでの `timeout (60s) ...` は 60 秒で止まったと読めました。今は
  `timeout after 60 rounds (73s elapsed) waiting for the entrypoint to complete` の形で出ます。数え方と制限は変わりません。
- **`devbase env <TAB>` の候補に `token` と `backend` が出るようにしました（#454）。** bash と zsh の補完の
  サブコマンドの一覧に 2 つが無く、名前を手で打たないと使えませんでした。一致テストが `env` のサブコマンドの
  全部を bash と zsh の一覧と比べるようになり、`env` のサブコマンドを足したときの取り残しで落ちます。
- **接続先 URL が手元のサーバ（`http://127.0.0.1:8200` など `http` の loopback）のとき、`devbase up` したコンテナの中の
  `bao` がサーバへ届くようにしました（#295）。** これまではコンテナへ渡す `BAO_ADDR` がそのまま `127.0.0.1` を指し、
  コンテナ自身へつながっていました。Docker が手元の端末のものなら、コンテナの `BAO_ADDR` のホストを
  `host.docker.internal` にし、dev コンテナへ `host.docker.internal:host-gateway` の行を足します。`https` の URL・
  別の端末の Docker（`docker.context`）・`network_mode: host` の dev サービスでは今のままです。手元の devbase が使う
  URL は変わりません。次の `devbase up` から効きます。確かめた環境は macOS の Docker Desktop です。
- **既にある世代の名前で `devbase snapshot create --name <名前> --full` を打つと、その世代を今のボリュームの全体で
  作り直すようにしました（#458）。** これまでは `full.tar.zst` を作り直せずに終了コード 1 で止まり、そのとき
  `snapshot.snar` だけが進んでいました。作り直した世代は前のフルと差分を持たず、その世代から前の時点へは戻せません。
  前の時点を残したいときは別の名前で作るか、先に `devbase snapshot copy` で写してください。控えに失敗したときは
  世代が打つ前のまま残ります。入れ替えの途中で止まった世代は `restore` がボリュームを消す前に止まり、同じ名前で
  もう一度 `--full` を打つと作り直せます。
  **これまでに既存の世代の名前へ `--full` を打って失敗したことがあり、その後に同じ世代へ差分が積まれていれば、
  その世代の差分は失敗の前の変更を欠いていることがあります。** 世代のファイルからは見分けられないため、
  心当たりがあれば新しい世代を作ってください（`devbase snapshot create`）。
- **既存の世代へ差分を積む `devbase snapshot create --name <名前>` と `devbase up` の自動スナップショットが失敗しても、
  世代の `snapshot.snar` と差分を打つ前のまま残すようにしました（#466）。** これまでは失敗した回に `snapshot.snar` だけが
  進み、その後の差分が失敗の前の変更を含まず、復元でそのファイルが無いか古い中身になっていました。書く途中で止まった
  作りかけの `incr-NNN.tar.zst` も残り、復元がそのアーカイブで止まることがありました。今は失敗の後の差分が失敗の前の
  変更も含みます。tar が読み取りで止まった（終了コード 2 以上）控えも失敗として扱います。失敗したときの知らせ方
  （`create` は終了コード 1、`devbase up` は警告 1 行で起動を続ける）は変わりません。差分の作成は `snapshot.snar.bak` を作らなくなりました。
  **これまでに差分の作成が失敗したことのある世代は、その後の差分が失敗の前の変更を欠いていることがあります。**
  世代のファイルからは見分けられないため、心当たりがあれば新しい世代を作ってください（`devbase snapshot create`）。
  作りかけの差分で復元が止まる世代は、`devbase snapshot restore <名前> --point <その前の番号>` でその前の時点へ戻せます。
- **プロジェクトの `env` に `DEV_SERVICE_NAME=` と空で書いたとき、開発サービス名を `dev` として扱うようにしました（#425）。**
  これまで `devbase build` は `dev` を建てる一方、`up`・`login`・`open`・`post-start`・`scale`・`--expires` の判定・
  token の配布は空の名前のサービスを探して開発サービスを見失っていました。未設定や空でない値のプロジェクトは変わりません。

- **SSH から立てた tmux のセッションに手元の Mac の端末から attach し直したとき、`devbase editor open` と `devbase up --open` が
  VS Code を開かず「SSH セッションを検出しました」とコマンドを提示するだけになっていたのを直しました。**
  tmux 内では、SSH かどうかをペインのシェルに残った `SSH_CONNECTION` ではなく、tmux のセッション環境（attach のたびに
  更新される）で判定します。あわせて、接続できない `VSCODE_IPC_HOOK_CLI` と、ペインを作ったクライアントと attach し直したクライアントの SSH 状態が
  食い違う（SSH から立てた tmux に手元から、手元で立てた tmux に Remote-SSH から attach し直した）ペインに残る以前の
  `VSCODE_IPC_HOOK_CLI`（ウィンドウが開いたままで接続できても）は使わないようにしました。tmux のセッション環境にいまの
  クライアントの値があればそれを使い、無ければ SSH ではコマンドの提示、手元では手元の `code` の起動になります。
  このとき `PATH` に残る Remote-SSH の `remote-cli` の `code` は使わず、手元の `code` を起動します（見つからなければスキップします）。
- **同じ秒に `devbase snapshot restore` を続けて打っても、復元前バックアップが前の控えを上書きしないようにしました（#473）。**
  復元前バックアップの名前 `pre-restore-<時刻>`（秒まで）が既にある世代と重なったら、その世代には触らず、末尾に
  通し番号を付けた名前（`pre-restore-<時刻>-2`、それも重なれば `-3` …）で新しく作ります。復元する世代がちょうど
  同じ秒の `pre-restore-*` でも、展開するのは打つ前のその世代の中身です。通し番号の名前もほかの `pre-restore-*` と
  同じ規則で保持・削除されます。

## [4.1.0] - 2026-10-07

base イメージの削減に伴い、使う者の無い道具を外す変更を含みます（lfm・DinD・amd64 の Chrome・Playwright のブラウザなど、
下の Removed）。使っていたプロジェクトは、項目ごとの移し方に従ってプロジェクトの Dockerfile へ足してください。

### Added
- **base イメージに `python3-psutil` を入れました。** コンテナの中のシステムの `python3` で
  `import psutil` が使えます（NDF のスクリプトがプロセスの一覧と資源の量を読むのに使います）。
  反映には `devbase container build` でイメージを建て直してください。
- **`devbase project post-start [name]` を足しました（#371）。** 動いているコンテナへ、起動の後の処理
  （clone できなかったリポジトリの報告・OpenBao の token の配布・VS Code の窓のタイトルの設定）を、
  コンテナを作り直さずにやり直します。`./deploy` は走らせず、エディタも開きません。
  `docker start` で再起動したコンテナの初期化の途中に前回の完了の印を読んで先へ進まないよう、
  entrypoint が起動のたびに印を消してから作り直します（base イメージを建て直した後のコンテナから効きます）。

### Changed
- **グループの `~/.claude/settings.json` と `~/.claude/CLAUDE.md` が通常のファイルに置き換わっていたとき、
  中身を控えに残してから張り直すようにしました（#372）。** これまでは次の起動で黙って消していました。
  中身が共通の設定と違えば、同じ `.claude` の下に `<名前>.replaced-<UTC の時刻>` を残し、起動の記録
  （`docker logs`）に `WARNING:` の行でパスを知らせます。控えは共通の設定へ自動では取り込まず、自動では
  消しません。戻し方は `docs/user/container-operations.md` にあります。反映には `devbase build base` で
  base イメージを建て直してください。
- **Playwright のブラウザの置き場を `/opt/ms-playwright` にしました（#220）。** 環境変数
  `PLAYWRIGHT_BROWSERS_PATH` が指し、実行時に `playwright install` で取得するブラウザも
  `~/.cache/ms-playwright` ではなくここへ入ります。ビルドで取得した Chromium は片付けで消えず、
  arm64（Apple Silicon）でも起動できます。Chromium はブラウザの派生イメージ `devbase-browser` が持ちます
  （#402）。起動できなかった `chromium-browser`（Ubuntu の snap スタブ）は外しました。

### Removed
- **派生イメージ `containers/lfm` を廃止しました（#403、破壊的変更）。** 使うプロジェクトが無く、
  base を `COPY --from` で取り込むため base の約 3GB を重ねて持っていました。`devbase build lfm` は
  知らないイメージとして `Image directory not found` で止まります。`devbase-lfm` を使っていた
  プロジェクトは、GPU を使うものも含めて `containers/general` へ移すか、`FROM devbase-general:latest`
  で Rust・gfortran・MeCab など要る道具を足す自前の Dockerfile をプロジェクトに置いてください。
  手元に残った `devbase-lfm` のイメージは `docker image rm devbase-lfm:latest` で消せます。
- **DinD（`ENABLE_DIND`）を廃止しました（#400、破壊的変更）。** base イメージは dockerd と containerd
  （`docker-ce`・`containerd.io`）を入れず、コンテナの中で dockerd を起こす手順と `/usr/local/bin/dind` を
  外しました。`ENABLE_DIND` に `true` か `1` を設定していても DinD は起きず、起動の記録（`docker logs`）に
  廃止を知らせる `NOTICE:` の行を 1 行出して起動を続けます。docker はホストの docker.sock を mount して
  使ってください。docker CLI・`docker buildx`・`docker compose` は今までどおり使えます。
- **base イメージから、使う者の無い中身を外しました（#400）。** グローバルの `aws-cdk-lib`（CDK のアプリは
  自分の `package.json` に持ちます。CLI の `cdk` は残ります）・root の uv（ubuntu の uv は残ります。
  `sudo uv` は使えなくなります）・ビルドで残っていた apt の一覧です。また apt で入れるパッケージの文書
  （`/usr/share/doc` の copyright のほか・man・info）と Node.js のヘッダ（`/usr/include/node`）を展開
  しなくなりました。この設定は base を `FROM` で継ぐ派生イメージにも効きます。ネイティブアドオンの
  ビルドでは node-gyp がヘッダを取得します（ネットワークが要ります）。反映には `devbase build base` で
  base を建て直し、派生イメージも建て直してください。
- **amd64 の base イメージからシステムの Chrome（`google-chrome-stable`）を外しました（#401、破壊的変更）。**
  Google の apt の取得元も足しません。arm64 にはもともと無く、ブラウザは両アーキとも Playwright の
  Chromium（`/opt/ms-playwright`。#402 からはブラウザの派生イメージ `devbase-browser` にあります）にそろいます。amd64 の base は Chrome と依存を合わせて約 540MB
  小さくなります。Playwright から使う処理はそのまま動きます。`/usr/bin/google-chrome` を呼んでいた
  道具には、`NODE_PATH="$(npm root -g)" node -e "console.log(require('@playwright/test').chromium.executablePath())"`
  で得られる Playwright の Chromium のパスを渡してください。反映には `devbase build base` で base を
  建て直し、派生イメージも建て直してください。
- **base イメージから Playwright の Chromium とその依存パッケージ・Noto CJK の追加の太さ
  （`fonts-noto-cjk-extra`）・`terraform` を外しました（#402、破壊的変更）。** すべての利用者が使う道具では
  なく、arm64 で合わせて 1GB を超えていました。HashiCorp の apt の取得元も足しません。`@playwright/test` と
  ブラウザの置き場 `/opt/ms-playwright`（空）は base に残り、標準の太さの日本語・中国語・韓国語と欧文の
  metric 互換の描画は変わりません。ブラウザと追加の太さのフォントは、新しい派生イメージ
  `devbase-browser`（`containers/browser`）にあります。要るプロジェクトは dev サービスの `build.context` を
  `${DEVBASE_ROOT}/containers/browser/` にしてください。`php` など別の派生イメージの道具も要るとき、
  `terraform` を入れるときの手順は
  [コンテナ操作ガイド: ブラウザ・追加の太さのフォント・terraform を使う](docs/user/container-operations.md#ブラウザ追加の太さのフォントterraform-を使う)
  にあります。反映には `devbase build base` で base を、続けて使っている派生イメージを建て直し、
  `devbase down` → `devbase up` でコンテナを作り直してください。

### Fixed
- **`devbase snapshot list` が、`snapshot.yml` の場所の不正なエントリの中を読まないようにしました（#332）。**
  名前が `../outside` のように `backups/` の外を指すもの・シンボリックリンク・ディレクトリでないもの・
  `name` の無いものは、`rotate` と同じ判定で警告して一覧から外します。これまでは `backups/` の外の
  ディレクトリのサイズを表示したり、`NotADirectoryError` や `KeyError` で止まったりしていました。
  `devbase status` のスナップショットの節と TUI のスナップショットの選択も、外した後の一覧を使います。
  `list` は `snapshot.yml` を書き換えません。
- **派生イメージを `FROM` に取るプロジェクトの `devbase build` が、base の無い端末で止まるのを直しました（#404）。**
  プロジェクトの Dockerfile が `FROM devbase-php:latest` のように派生イメージを継ぐとき、`devbase build`
  （と、それを呼ぶ `devbase up`・`devbase rebuild`）は `containers/<名前>/Dockerfile` の `FROM devbase-*` を
  たどり、`devbase-base` → `devbase-php` → プロジェクトのように下の段から建てます。先に `devbase build base` を
  打つ必要はありません。`--no-cache` では全段をキャッシュなしで建て直します。たどる途中の段の
  `containers/<名前>/` が無いときと、たどりが循環するときは、何も建てずに理由を出して止まります。
  あわせて、`FROM --platform=...` と小文字の `from` の Dockerfile でも、通常のビルドが直の親イメージを
  先に建てます（`--expires` の判定と同じ読み方になりました）。
- **`devbase build` が、開発サービスの Dockerfile から継承の連なりを決めるようにしました（#415）。**
  これまでの通常のビルドは `compose.yml` の最初の `build:` から Dockerfile を決めていたため、開発サービスより
  前に `build:` を持つ別のサービスがあるプロジェクトや、`build: ./dev` の形で書いたプロジェクトでは、開発サービスが
  継ぐイメージと違う段を建てていました。`docker compose build` と同じ構成（`docker compose config`）の
  開発サービス（`DEV_SERVICE_NAME`、既定 `dev`）の `build` から Dockerfile を決め、`--expires` の判定と
  同じ Dockerfile を読みます。開発サービスが `image:` だけのときは Dockerfile を読まず、`devbase-*` を継がない
  プロジェクトと同じに扱います。compose の構成を読めないとき（必須の環境変数が無い など）は、compose の理由と
  `✗ Failed to read the compose configuration; no image was built` を出し、どのイメージも建てずに止まります。
  開発サービスの `build:` が最初の `build:` で辞書の形のプロジェクトでは、建てる段は変わりません。
- **スナップショットの差分バックアップが、毎回ボリューム全体を控えていたのを直しました。**
  差分が前回からの変更分だけになり、1 回の時間とディスクの使い方が大きく減ります（手元の測定で
  フル 2.2GB・40 秒に対し、差分 1.5MB・2 秒）。直した後の最初の `devbase up` では、既存の世代へ
  積まずに新しい世代（フルバックアップ）を 1 回作ります。既存の世代はそのまま復元できます。
- **同じアカウントグループのコンテナを同時に起動すると、1 つが `ln: Already exists` で落ちることがあったのを直しました**（#357）。
  ホストの再起動の後の一斉起動や、`scale` を 2 以上にしたプロジェクトの `devbase up` で起きていました。
  共有の設定のリンクを張る処理を 1 つずつ順に走らせ、ほかのコンテナが先に張っていても成功として
  扱います。効くのは base イメージを建て直した後のコンテナからです（`devbase build base` の後、
  派生イメージも建て直す）。
- **`devbase scale` で増やしたコンテナにも、`devbase up` と同じ起動の後の処理を行うようにしました（#224）。**
  clone できなかったリポジトリの警告と VS Code の窓のタイトル（コンテナ名始まり）が、増やしたコンテナにも
  届きます。処理の順は `up` と同じ（リポジトリの報告 → `./deploy` → token の配布 → 窓のタイトル）になり、
  `scale` では `./deploy` が token の配布より先に走るようになりました。
- **`devbase up` / `devbase scale` で 1 台が起動できなくても、起動できたコンテナには起動の後の処理を
  行うようにしました（#371）。** これまでは 1 台が落ちると、ほかのコンテナの窓のタイトル・token・
  エディタの自動オープンも黙って欠けていました。起動できなかったすべてのコンテナの名前と理由
  （終了した・見つからない・時間切れ）と、補う手順（`devbase project post-start <name>`）を出して、
  終了コード 1 で終わります。1 台が落ちても残りのコンテナの起動は最長 60 秒まで待つため、失敗で終わる
  までの時間はその分延びます。
- **`devbase env init` の AWS の `2` SSO Profile と `3` Access Key が、取り込みの方針によらず
  `~/.aws/config` の region を `AWS_DEFAULT_REGION` へ書いていたのを直しました（#334）。** `skip` のグループと、
  `3` で鍵の取り込みを断ったときは `~/.aws/config` を読まずに region を尋ねます（既定 `ap-northeast-1`）。
  `ask` のグループで鍵の確認が無いとき（`2`、鍵の無い `3`）は、`~/.aws/config` の region を既定の値として
  見せてから尋ねます。`import` のグループは今までどおり尋ねずに書きます。`2` の `skip` では
  `AWS認証: 取り込まない設定のため飛ばしました` の 1 行が出るようになりました。
- **GCP の鍵ファイル名の正規化の警告（`プロファイル名 '…' を … に正規化しました`）と衝突の警告が、
  取り込まない鍵にも、1 回の `env init` で 2 回ずつ出ていたのを直しました（#334）。** 取り込むと決めた鍵に
  ついてだけ 1 回出し、`env sync` では出しません。正規化した名前が衝突したとき、`env sync` も `env init` と
  同じくファイル名の昇順で先の鍵ファイルを引くようになりました。

## [4.0.0] - 2026-09-28

アカウントグループの宣言を必須にする破壊的変更を含みます。グループを宣言していない
プロジェクトは、`projects/<name>/env` に `DEVBASE_ACCOUNT_GROUP` を書くまで `devbase up` が止まります。

### Changed
- **アカウントグループの宣言を必須にし、`default` へ落とす扱いを外しました（#315、破壊的変更）。**
  `projects/<name>/env` に空でない `DEVBASE_ACCOUNT_GROUP` が無いプロジェクトは、`devbase up` などが
  宣言の書き方を示して止まります。`$DEVBASE_ROOT/env` での全体の既定は認めず、書いてあればその行を
  消すよう示して止まります。`default` はグループ名に使えない予約語になり、`openbao.group_aliases` の
  `default` の対応も読み込み時にエラーになります。グループ別の置き場（`backend: openbao`・`version: 2`）
  では、プロジェクトの外で打つ機密のコマンドに `--group` が必須です（TUI は最初にグループを選ばせます）。
  会社の機密を使わない個人・OSS のプロジェクト向けに `personal` を宣言できます。
  **これまで宣言していなかったプロジェクトは、`devbase project migrate-volume --to <group>` で
  `devbase_home_default` の中身を移し、宣言を書いてください**（手順とロールバックは
  [環境変数の説明](docs/user/environment-variables.md) にあります）。
- **`devbase list` の TUI の「環境変数」の操作を 4 つに整理しました（#312）。** 「キーの一覧と編集」
  「認証情報の再同期 (sync)」「初期セットアップ (init)」「OpenBao の接続設定」です。役割が重なる
  「変数一覧 (グローバル)」「エディタで編集 (edit)」「プロジェクト変数の対話設定 (project)」は外しました
  （CLI の `devbase env list` / `edit` / `project` は変わりません）。キーの一覧の対象プロジェクトの選択に
  キーの数を出し、← で範囲の選択へ戻れます。プロジェクトを選んだ後の一覧にはそのプロジェクトのキーだけを
  出し、`★` の印は外しました。
- **`devbase env init` / `sync` が、ホストの資格情報（`~/gcp-credentials/` の鍵・`~/.aws`・Git の設定）を
  確認なしにグループへ取り込まないようにしました（#314）。** 既定では候補の一覧を示して尋ね、何も選ばなければ
  取り込みません。端末でない実行（`devbase up` の子プロセスなど）では取り込みません。尋ねずに取り込む・取り込まない
  グループは `$DEVBASE_ROOT/secrets/host-import.yml` の `groups` で名指しします（`import` / `skip` / `ask`）。
  AWS はプロファイル単位で選べ、選んだプロファイルとその連なり（`sso_session`・`source_profile`）だけを入れます。
  GCP のアクティブプロファイルでは `none`（設定しない）を選べます。`env sync` は参照に無いキーを後から足しません。
  **これまでどおり尋ねずに取り込みたいグループは、`host-import.yml` に `import` と書いてください。**
- **`containers/lfm` が base の `/etc` 配下の設定・`ENV`・`~/.bashrc`・`~/.claude/settings.json` を取り込むように
  しました（#275 / #243）。** `tmux` を入れ、フォントの優先順位（`/etc/fonts/local.conf`）も base と同じになります。

### Fixed
- **`devbase snapshot restore` の復元前の自動バックアップが、復元する世代のボリュームを控えていなかったのを直しました（#255）。**
  `pre-restore-<時刻>` は、実行時のアカウントグループではなく、復元する世代の対象ボリュームを控えます。
  CLI・TUI からの復元で控えが作られず警告だけが出ていたのと、別のグループの世代を復元するときに別の
  ボリュームを控えていたのが直ります。控えに失敗したときは、中身の無い `pre-restore-*` のディレクトリを
  残しません。
- **`devbase snapshot list` が、`snapshot.yml` の `created_at` が引用符なしの日時だと止まっていたのを直しました（#267）。**
- **`devbase snapshot rotate` が、場所が不正な世代を一覧から外しただけのときに「ローテーション不要です」と
  出していたのを直しました（#269）。** 外した数を伝えます。

## [3.10.0] - 2026-09-27

### Added
- **`devbase list` の TUI の「環境変数」に「キーの一覧と編集」を足しました（#273）。** キーごとに
  持ち主（チーム / 個人）・適用範囲（共通 / プロジェクト）・グループを並べて見ながら、キーを追加・変更・
  削除できます。値は常に伏せ字で表示し、入力も伏せ字の欄で行います。同じキーが複数の参照にあるときは、
  重ね順で勝つ行に `★` が付きます。書き込みは `devbase env set` / `delete` と同じ宛先です。空の値・改行や
  前後の空白を含む値は受け付けないため、`devbase env edit` で編集してください。
- **`devbase list` の TUI の「環境変数」に「OpenBao の接続設定」を足しました（#273）。** backend が
  `openbao` の端末では、接続先（`url`）とブートストラップ機密（`role_id` / `secret_id`）を伏せ字で
  入れ直せます。保存した後に `devbase env backend test` と同じ確認を行います。OpenBao の token は入力も
  保存もしません。ファイルの backend の端末では、切り替えのコマンドを示すだけです。
- **`devbase env sync` に `--user` と `--group NAME` を足しました（#273）。** `--user` は同期する全ての
  キーを個人共通へ書きます。`--group` は対象のグループを指定します（グループ別の置き場だけ）。

### Changed
- **OpenBao の backend で `devbase env sync` が、キーごとに個人共通とチーム共通のうちそのキーがある方を
  更新するようにしました（#273 / #268）。** 両方にあるときと、どちらにも無いときは個人共通に書きます。
  これまでは常にチーム共通に書いていたため、個人共通にある `AWS_CONFIG_BASE64` などが更新されず、
  コンテナでは古い値が使われていました。ファイルの backend（平文・age）では今までどおりチーム共通に書きます。
  **どちらにも無いキーは個人共通に作られます。チーム共通に置きたいキーは、先に `devbase env set` で
  チーム共通に作ってください。**
- **`devbase env sync` が、控えに登録の無いソースのキーが参照にあると「ソース未登録」の 1 行を出すように
  しました（#268）。** そのときは今のファイルと値を比べて書き、控えに登録します。

## [3.9.0] - 2026-09-26

### Added
- **名前の形に合わないプロジェクトへ機密を書き込むとき、警告を 1 行出すようにしました（#276 / #245）。**
  `_foo` のように名前を指定した操作に使えない名前のプロジェクトへ、平文・age の保存先で
  `env set --project` / `env edit --project` / `env encrypt` / `env decrypt` などが書き込むと、
  名前と名前の形の説明を標準エラーへ出します。書き込みは止めず、受け付ける名前も変わりません。

### Changed
- **`projects/` の直下で `.` から始まるディレクトリ（`.vscode` など）を、どのコマンドもプロジェクトとして
  数えなくなりました（#276 / #226）。** `plugin info` の一覧と数、`status`、`project list`、見つからない
  名前での `up` の候補、`project migrate-config`、`env export`、`env doctor`、`env encrypt` /
  `env decrypt`、`env backend status` と backend の移行から外れます。プラグインの同期は元から
  外していたため、同期と各コマンドの数が揃います。`env export` は `.` 始まりについての警告を出さなく
  なりました。**`projects/.<名前>/.env` に機密を置いている場合、`env encrypt` / `env decrypt` /
  `env backend` の移行の対象になりません。移すときは `.` で始まらない名前へ変えてから実行してください。**
- **`plugin list` の `PROJECTS` と `Total` を、`plugin info`・`status` と同じ数え方にしました（#276）。**
  `.` 始まりのディレクトリを数えなくなり、コマンドごとに数が食い違わなくなります。

### Fixed
- **env の書庫で扱う名前が、末尾に改行を含んでも通っていたのを直しました（#227）。** 末尾に改行を
  含む名前は不正な名前として弾きます。

## [3.8.0] - 2026-09-26

### Added
- **base イメージに `shellcheck` を入れました（PLAN67 / #249）。** base と、base を継ぐ派生
  イメージ（`general` / `php` など）のコンテナで、Bash スクリプトの静的検査ができます。
  bash-language-server などの言語サーバが返す Bash の診断もこれを使います。Ubuntu のアーカイブの
  版（2026-09 時点で 0.11.0）が入り、入れ損ないと、CI の ShellCheck と違う版はビルドの版の確認で
  止まります（#247）。`lfm` / `snapshot` は base を継がないため入りません。
  **反映には `devbase build base --no-cache` と、使っている派生イメージの建て直しが要ります。**
- **tmux のセッションを名指しで移る・調べる・落とすコマンドを base イメージに入れました
  （PLAN69 / #234）。** `tmux-go <名前>` はそのセッションへ移って他の端末を外し、
  `tmux-peek <名前>` は attach せずに端末・プロセス・画面の直近を出し、`tmux-kill <名前>...` は
  attach 中・実行中を問わず落とします（本体は `tmux-session`、名前は完全一致）。tmux の中では
  `prefix S` でセッションの一覧から選び、同じ 3 つをメニューから呼べます。`tmux-first` /
  `tmux-clean` は変わりません。ホストの tmux で使う手順は
  `docs/user/environment-variables.md` の「セッションを名指しで扱う」にあります。
  **反映には `devbase build base --no-cache` と、使っている派生イメージの建て直し、
  コンテナの作り直し（`devbase down` → `devbase up`）が要ります。`devbase up` だけでは
  反映されません。**
- **コンテナを作り直しても残るシェルの設定の置き場所 `~/.shellrc.d/` を用意しました（PLAN70 / #253）。**
  置き場所へ `*.sh` を置くと、対話シェル（`devbase login` / tmux の窓 / VS Code の端末）の起動時に
  ファイル名の順で読まれます。実体はアカウントグループのボリューム（`/persistent/group/.shellrc.d/`）に
  あり、同じグループのコンテナすべてで効きます。AI CLI の起動定義の後に読むので、同じ名前の alias は
  置き場所の定義が勝ちます。置き場所のパスはコンテナの環境変数 `DEVBASE_SHELLRC_DIR` で、非対話の
  処理からも見えます。設定を足すツールはこの変数の指す先へ 1 ファイル置けば、`~/.bashrc` を
  書き換えずに済みます。zsh と `lfm` は対象外です。
  **反映には `devbase build base --no-cache` と、使っている派生イメージの建て直しが要ります。**
- **`prefix S` のセッションの一覧とメニューを、コマンド `tmux-menu` からも開けるようにしました
  （PLAN71 / #270）。** tmux の中では今の pane に一覧を出し、tmux の外では attach して一覧を出します
  （attach 先は tmux の既定。サーバが無ければ何も作らず終了コード 1）。本体は `tmux-session menu`
  で、`tmux-session menu -c 端末 <セッション>` の形は変わりません。`prefix S` の割り当ては
  `tmux-menu` を呼ぶ形になりました（開く一覧とメニューは同じ）。ホストの tmux で使う手順
  （symlink の 5 つ目の `tmux-menu` と `~/.tmux.conf` の新しい行）は
  `docs/user/environment-variables.md` の「セッションを名指しで扱う」にあります。
  **反映には `devbase build base --no-cache` と、使っている派生イメージの建て直し、
  コンテナの作り直し（`devbase down` → `devbase up`）が要ります。`devbase up` だけでは
  反映されません。**

### Changed
- **base イメージのビルドは、shellcheck が 0.11.0 でないと版の確認で止まるようになりました（#247）。**
  CI の ShellCheck と同じ版を使い、手元と CI で指摘の数を揃えるためです。Ubuntu のアーカイブが
  別の版を配った場合は、`containers/base/Dockerfile` の版の確認と `.github/workflows/ci.yml` の
  `SHELLCHECK_VERSION`・`SHELLCHECK_SHA256` を一緒に上げます。
- **スナップショットの世代を、アカウントグループ（対象ボリュームの組）ごとの系列で持つように
  しました（PLAN68 / #248）。** グループの違うプロジェクトを行き来しても、`devbase up` は
  起動したグループの系列の最新の世代へ差分を積み、フルバックアップを取り直しません。
  新しい世代を作るのは、その系列に世代が無いときと、差分が上限（10）に達したときだけです。
  自動スナップショットの最小間隔（`DEVBASE_SNAPSHOT_MIN_INTERVAL_MINUTES`）も系列ごとに判定します。
  起動時の出力には扱った系列のグループ名が出て、「対象ボリュームの構成が変わったため」の行は
  出なくなりました。
- **ローテーションは、グループごとに 3 世代を残し、全体で 9 世代を上限にします。** 全体の上限を
  超えると系列をまたいで古い世代から消しますが、**各系列の最新の世代は自動では消えません**
  （次の差分の積み先のため）。使わなくなったグループの世代が不要なら `devbase snapshot delete`
  で消してください。
- **`devbase snapshot rotate --keep N` の N は「全体で残す数」から「グループごとに残す数」に
  なりました。** 全体の上限は新しい `--max-total M`（省略時は `N × 3`）で指定します。同じ `--keep` の
  値で残る世代の数は減りませんが、どの世代が残るかは変わることがあります。どちらの指定も
  その 1 回の実行だけに効き、`devbase up` / `down` の自動ローテーションは既定の数で動きます。

### Fixed
- **ローテーションが、`backups/` の外を指す名前の世代を消さず、シンボリックリンクの世代で
  止まらなくなりました（PLAN68 / #248）。** `snapshot.yml` のそうしたエントリは、ディレクトリも
  リンク先も消さずに一覧から外し、警告を出します。
- **`devbase snapshot create` / `restore` / `copy` / `delete` が、シンボリックリンクの世代を
  エラーで止めるようになりました。** これまで `delete` はリンク先（`backups/` の外や別の世代）の
  中身を消していました。

## [3.7.0] - 2026-09-23

### Added
- **base イメージに、Office 文書・PDF を扱う軽量の道具を足しました（PLAN63 / #160）。**
  `poppler-utils`（`pdftoppm` / `pdfinfo` / `pdffonts` / `pdftocairo`）、`python3-pil`、
  `python3-defusedxml`、`python3-lxml` で、PDF を画像にする・調べる、OOXML を壊さずに
  読み書きすることが base だけでできます。あわせて欧文の metric 互換の
  `fonts-crosextra-carlito` / `fonts-crosextra-caladea` を入れ、`Calibri` / `Cambria` の
  指定が正しい字幅の書体（Carlito / Caladea）へ解決されるようにしました（これまでは
  どちらも中国語フォントへ落ちていました）。**LibreOffice と `pip` は入れていません。**
  Python パッケージが要るときは既にある `uv` / `uvx` を使ってください。
  **反映には `devbase build base --no-cache` が要ります。**
- **名前の形に合わないプロジェクト（`_foo` など）が `projects/` に載る時点で、警告を 1 行出すように
  しました（PLAN66 / #203）。** `devbase plugin install` / `update` / `sync` は、プラグインの
  プロジェクト・衝突のときに合成する別名 `<名前>.<owner>`・`projects/` 直下の実ディレクトリの
  名前を見ます。`devbase env import` は取り込むプロジェクト名を見て、保存先が `projects/` の外
  （age・サーバ backend）ならそのことも知らせます（`--dry-run` でも出ます）。知らせるだけで弾かず、
  作られる symlink・ディレクトリと終了コードは変わりません。そうした名前は名前を指定した操作
  （`devbase up _foo` など）ができず、そのディレクトリの中で名前なしに打てば動きます。

### Changed
- **`devbase scale` が、端末や `.env` に置いた `COMPOSE_PROFILES` を見なくなりました（PLAN65 / #192）。**
  `devbase scale` が呼ぶ Compose の子プロセスでも `COMPOSE_PROFILES` を打ち消すようにしたためで、
  `COMPOSE_PROFILES` を置いている場合、`devbase scale` はプロファイルのサービスを起動しなくなります。
  確定仕様は以前から「`COMPOSE_PROFILES` を端末や `.env` に置いても devbase 経由の操作には効かない」と
  定めており、`scale` だけが例外になっていたものを揃えました。プロファイルのサービスを起動するには
  `devbase project profile up <名前>` を使ってください。プロファイルを持たないプロジェクトでは、
  `devbase scale` が起動の対象にするサービスの集合は変わりません。`devbase login` の `exec` も同じ
  環境を通るようになりましたが、観測できる振る舞いは変わりません。
- **スナップショットの名前が、末尾に改行を持つ値（`abc\n`）を受け付けなくなりました（PLAN66 / #203）。**
  スナップショットの名前の検証を、位置引数のプロジェクト名と同じ規則（`utils/names`）へ寄せました。
  それ以外に受け付ける名前と、エラーの文言は変わりません。

### Fixed
- **base コンテナで日本語が中国語のフォントで描画される問題を直しました（PLAN63 / #161）。**
  総称ファミリ（`sans-serif` / `sans` / `serif` / `monospace`）と、イメージに無い書体名
  （`Meiryo` / `Yu Gothic` / `MS PGothic` / `Noto Sans JP` など）が、Noto CJK の **JP**
  フェイスへ解決されるようになります。これまでは `sans-serif` そのものが中国語フォント
  （WenQuanYi Zen Hei）へ解決され、Chromium / Playwright のスクリーンショット・PDF の生成・
  画像の生成のすべてが中国語の字形で写っていました。欧文（`Arial` / `Times New Roman` /
  `Courier New`）は Liberation の metric 互換のままで、`lang=zh-cn` / `lang=ko` を明示した
  指定は、その言語の、しかも同じ様式（sans / serif / 等幅）のフェイスのままです。
  **言語を明示しない中国語は日本語の字形で描かれるようになります**（意図した変更です）。
  設定は `/etc/fonts/local.conf` に置いており、個人の `~/.config/fontconfig/fonts.conf` で
  上書きできます。**反映には `devbase build base --no-cache` が要ります。** `devbase up`
  だけでは変わらず、派生イメージ（`general` など）を使っているプロジェクトは、その派生
  イメージも建て直してください。
- **`group_aliases` のある置き場で、機密の参照の見出しがグループの読み替えの前と後を出すように
  しました（PLAN64 / #188）。** `devbase env list` の節の見出しと件数の行、`devbase env backend test`
  の参照ごとの行、`devbase env backend migrate` の移行の計画の一覧と `--to age` の完了後の一覧が、
  `グローバル（グループ default）` から `グローバル（グループ default → acme）` になります。これまでは
  読み替える前の名前だけが出て、隣に並ぶパス（`devbase/team/acme/global`）と食い違って見えていました。
  読み替えの対応が無いグループ・`version: 1` ・ファイル backend（`plaintext` / `age`）の見出しと、
  エラー文言・警告・ログ・`devbase env backend status` の表示は変わりません。置き場のパス・サーバへの
  要求・キャッシュにも影響しません。

## [3.6.0] - 2026-09-19

### Added
- **閉じた VS Code の窓を、コンテナを再起動せずに開き直す `devbase open` を足しました（PLAN59 / #197）。**
  `devbase open [name]` / `devbase project open [name]` / `devbase container open` で、`devbase up` の
  最後の段と同じ窓を開きます。dev コンテナが動いていなければ `devbase up --open` と同じく起動してから
  開きます。`project.yml` の `open_editor` と `DEVBASE_OPEN_EDITOR` は見ません（明示のコマンドのため）。
  開く番号は `--open-index N` で選び、上限は動いているコンテナで決まります。
- `devbase list` の起動中のプロジェクトの操作メニューの先頭に「エディタを開く (open)」を置きました。

### Changed
- `devbase list` の起動中の操作メニューで、Enter 1 回で決まる項目が「再起動 (up)」から
  「エディタを開く (open)」に変わりました。再起動はその 1 つ下です。
- **位置引数のプロジェクト名は、英数字で始まり英数字・`.`・`-`・`_` だけからなる形に限りました
  （PLAN61 / #146）。** `../etc` や `a/b` のように形に合わない値は名前として扱わず、
  `$DEVBASE_ROOT/projects/` の外のディレクトリへ移動したり、そこの `env` を読んだりしません。
  `bin/devbase` の名前解決と、Python 側の `project up <name>` などの名前の検証、
  `build <image>` のイメージ名の検証が同じ規則を使います。
- **`devbase build <name>` で `containers/<name>` と `projects/<name>` が両方あるときは、イメージ
  `<name>` をビルドします（PLAN61 / #142）。** これまではプロジェクトへの移動が優先され、
  イメージ指定が消えていました。プロジェクトとしても読めたことと、プロジェクトをビルドする方法
  （そのディレクトリで `devbase build`）を stderr に 1 行知らせます。
- **非推奨の `container` / `ct` グループは名前解決の対象外になりました（PLAN61 / #200）。**
  `devbase container up <name>` は実在するプロジェクト名でも usage エラー（終了コード 2）です。
  名前の指定は `devbase project up <name>` か `devbase up <name>` を使ってください。
- **機密の置き場（`.env` / `age` / OpenBao）に書いた `DEVBASE_ACCOUNT_GROUP` を、`version: 1` でも
  使わなくなりました（PLAN62 / #185）。** 置き場の値は機密の合成から外れ、devbase のプロセスの
  環境変数にも dev コンテナの `environment` にも載りません。アカウントグループを決めるのは
  `env` ファイル（`projects/<name>/env` / `$DEVBASE_ROOT/env`）とシェルの環境変数だけになります。
  置き場に残っていれば、コマンドのたびに置き場ごとに 1 回、消し方（`devbase env delete
  DEVBASE_ACCOUNT_GROUP` と付ける引数）を添えた警告が出ます（値は出しません）。

  > **Note:** これまで `version: 1` で置き場の値でグループを切り替えていた端末では、ボリューム
  > のグループが `env` ファイルの宣言（無ければ `default`）へ戻ります。同じグループで使い
  > 続けるには `projects/<name>/env` に `DEVBASE_ACCOUNT_GROUP=<group>` を書いてください。
- `devbase env set DEVBASE_ACCOUNT_GROUP=...`（`-p` / `--user` / `--group` 付きも同じ）は、置き場へ
  書かずに `env` ファイルへ書くよう案内して終了コード 1 で止まります。`env import` / `env edit` と
  他のキーの `env set` は変わりません。

### Fixed
- **`devbase build --help` / `-h` がビルドを始めてしまう**のを直しました（PLAN61 / #196）。
  `build` の使い方（`--no-cache` / `--project-no-cache` / `--expires[=DAYS]` / `--context NAME` /
  `<image>` 指定）を出して終了コード 0 で終わります。`devbase build myapp --help` のように
  プロジェクト名の後ろに置いても、そのプロジェクトへ移動せずに使い方を出します。
- **tmux の中で URL がクリックできなくなっていた**のを直しました。tmux は端末が `Hls`
  能力を持つときだけハイパーリンク (OSC 8) を書き出し、持たない端末ではリンクを捨てて
  文字列だけを描きます。tmux が `xterm*` へ既定で与える機能に `hyperlinks` は含まれない
  ため、v3.1.0 で入れた `/etc/tmux.conf` の下では Claude Code などが出す URL が
  クリックできない見た目だけのリンクになっていました。`terminal-features` へ
  `,xterm-256color:hyperlinks` を追記します。

  > **Note:** 反映には `devbase build base` によるイメージの再ビルドとコンテナの
  > 作り直しが要ります。動作中のコンテナで今すぐ戻すには、`~/.tmux.conf` へ同じ 1 行を
  > 書いて `tmux source-file ~/.tmux.conf` した後、**クライアントを繋ぎ直して**ください
  > (端末の能力は接続時に決まるため、実行中のクライアントには反映されません)。

## [3.5.0] - 2026-09-17

`compose.yml` の `profiles` を付けたテスト用のサーバ群を、dev コンテナに触れずに後から起動・停止
できるようになりました。OpenBao backend では、機密の置き場をアカウントグループごとに分けられます。

### Added

- **OpenBao backend の機密の置き場を、アカウントグループごとに分けられるようにしました（PLAN56 / #182, #184）。**
  `secrets/backend.yml` の `version: 2`（`openbao.layout: group`）で、チーム共通は `team/<グループ>/...`、
  個人単位は `users/<user>/<グループ>/...` に置きます。`version: 1` の設定とファイル backend の挙動は変わりません。
  - `devbase env backend use openbao --layout group --group-alias default=<グループ>` で切り替えます。
    `--group-alias` はグループを宣言していないプロジェクト（`default`）の機密をどの置き場で扱うかの読み替えです
  - `devbase env backend migrate` に `--exclude-project` を、`env list` / `get` / `set` / `delete` / `edit`
    などに `--group` を追加しました
  - `devbase up` / `scale` は、ボリュームと機密のアカウントグループが食い違うとコンテナに触れる前に止まります
  - サーバのポリシーがグループ別のパスを許可している必要があります。詳細は `docs/user/env-backend.md`
- **Compose の `profiles` を付けた付随サービス群を、dev コンテナに触れずに後から起動・停止できるように
  しました（PLAN58 / #189, #191）。** `devbase up` の既定では dev だけが起動します。
  - `devbase project profile up|down [name] <profile>` / `devbase project profile list [name]` を追加しました
    （`container` / `ct` にもあります。`[name]` は受け付けません）。起動は `--no-deps` で対象サービスだけを、
    停止は `stop` → `rm -f` で行い、名前付きボリュームは残します
  - `devbase list` の起動中の行の操作メニューに「テスト用サーバ起動 / 停止」を足しました（プロファイルを
    持つプロジェクトだけ）
  - `profile up` の後に `deploy` フックを呼び直します。フックは `DEVBASE_ACTIVE_PROFILES` で起動した
    プロファイル名を受け取ります（`devbase up` からは空）
  - 利用には Docker Compose 2.20.0 以上が要ります（`depends_on.required` のため）。書き方は
    `docs/plugin-dev/compose-profiles.md`

### Changed

- `devbase down` と `devbase up` の冒頭の停止は、プロファイルのサービスも止めるようになりました
  （`--profile '*'`）。`devbase up` の起動は `profiles` を持たないサービスを名前で明示して起動します
- devbase 経由の `docker compose` には、端末の環境変数やプロジェクトの `.env` の `COMPOSE_PROFILES` が
  効かなくなりました（devbase が `__devbase_none__` で上書きします）。素の `docker compose` には影響しません

### Fixed

- `devbase list` から別のプロジェクトを続けて操作すると、最初のプロジェクトにだけある機密が次の
  プロジェクトの `docker compose` へ渡ることがあった問題を直しました（#191）

## [3.4.0] - 2026-09-15

機密の保存先に OpenBao を選べるようになりました。起動中の dev コンテナの中からも `bao` で
自分の機密を読み書きでき、`devbase up` のサーバへの往復は認証 1 回 + 参照ごとに 1 回です。

### Added

- **機密の保存先を差し替えられるようにしました（PLAN51 / #159, #166, #170）。** `secrets/backend.yml` で
  `auto` / `plaintext` / `age` / `openbao` を選べます。最初のサーバ backend として
  [OpenBao](https://openbao.org/)（KV v2 + AppRole）に対応し、REST を標準ライブラリで叩くため
  常時の依存は増えません。設定していない端末の挙動は変わりません。
  - `devbase env backend status` / `use` / `test` / `migrate` を追加しました。`secret_id` は
    `--secret-id-stdin` か伏せ字入力で受け取り、引数では受け取りません
  - `devbase env list` / `get` / `set` / `delete` / `edit` に `--user` を追加しました。持ち主の軸
    （チーム / 個人）を選び、個人単位の機密は `users/<user>/...` へ分けて置きます。`-p` の意味と
    既定の宛先は変わりません
  - 保存は読んだときの版を指定した丸ごとの置き換え（check-and-set）で、同時に編集しても後から
    書いた側が止まり、黙って上書きしません
  - サーバへ到達できないときは、age 暗号化した手元のキャッシュ（`secrets/cache/`）で起動します。
    認証を拒まれたときはキャッシュを使わずに止まり、`set` / `delete` / `edit` は控えを元に
    書き戻しません
  - `devbase env rekey` は `bootstrap.env.age` とキャッシュも再暗号化し、`devbase env doctor` は
    backend 設定・資格情報・権限・Git の除外設定を点検します
  - 詳細は `docs/user/env-backend.md`
- **base イメージに OpenBao の CLI `bao`（2.6.2）を入れ、起動中のコンテナから機密を読み書き
  できるようにしました（PLAN54 / #169, #178）。** backend が `openbao` の端末では、`devbase up` /
  `scale` が dev コンテナへ接続先 `BAO_ADDR` と `~/.vault-token`（`0600`）を渡します。コンテナに
  置くのは 1 時間で切れる token だけで、`secret_id` はホストから出ません
  - `devbase env token [--print] [--context NAME]` を追加しました。token が切れたら、ホストの
    プロジェクトのディレクトリで打つと起動中の dev コンテナの token を置き換えます
  - `bao` は同じリリースの `checksums.txt` で検証して入れます。**利用には base イメージの
    作り直し（`devbase build`）が要ります**
  - 詳細は `docs/user/env-backend.md` の「コンテナの中から `bao` を使う」

### Changed

- `devbase env encrypt` / `decrypt` は backend が `openbao` のとき止まります（age ストア専用）
- `devbase up` は機密の注入と存在判定で `SecretStore` を持ち回り、サーバ backend への往復を
  認証 1 回 + 参照ごとに 1 回に減らしました（従来は認証 4 回 + 取得 12〜14 回。PLAN55 / #168, #177）。
  ファイル backend の挙動は変わりません
- Remote-SSH 統合端末で表示するフラット URI の案内に、`DEVBASE_EDITOR_SSH_HOST=`（空）で
  恒久化する方法を添えました（#174）

## [3.3.0] - 2026-09-13

別ホストの Docker（Windows/WSL2・別 PC・EC2）に dev コンテナを立てられるようになりました。
`projects/<name>/project.local.yml` に docker context の名前を書くだけで、compose と機密の
復号は手元のまま、daemon だけをリモートへ向けます。

### Added

- **別ホストの Docker に dev コンテナを立てられるようにしました（PLAN52 / #162）。**
  `projects/<name>/project.local.yml`（gitignore 対象の個人・機材ごとの設定）に
  `docker.context` / `docker.home` / `docker.gid` を書くと、`devbase up/down/ps/logs/login/
  scale/build/rebuild` がその docker context の daemon を相手に動きます。優先順位は
  CLI `--context` > env `DEVBASE_DOCKER_CONTEXT` > `project.local.yml` > 現在の context です。
  - リモート扱い（解決した context が現在の context と異なる）では `DOCKER_GID` をリモート側で
    取得して `.cache/docker-gid/<context>` に控え、bind mount の `~` を `docker.home` で展開し、
    自動スナップショットを飛ばします
  - `devbase up` が開く VS Code の attach URI に `settings.context` を付け、ローカル端末からも
    リモートのコンテナへ attach できます。Remote-SSH 統合端末では手元で直接 attach する
    フラット URI も表示します
  - `devbase env exec --context NAME` を追加し、shell の `devbase build` はそこを通して docker を
    呼びます
  - 詳細は `docs/user/environment-variables.md` の「リモート Docker」と
    `docs/user/project-yml.md` の「`project.local.yml`」

### Changed

- `project.yml` に `docker:` を書くと、`project.local.yml` へ移すよう案内するエラーになります
- docker context を解決したときは、docker が `DOCKER_CONTEXT` より優先する `DOCKER_HOST` を
  警告して子プロセスから外します（設定が無いときは従来どおり）

## [3.2.2] - 2026-09-04

base イメージで AI CLI の alias 設定を一般ユーザーが読み込めない問題を修正しました。

**この版を反映するには、ベースイメージの再ビルドとコンテナの再作成が要ります。**

```bash
devbase build base --no-cache
devbase up <プロジェクト名>
```

### Fixed

- **`/etc/devbase/ai-cli-aliases.sh` を一般ユーザーが読み込めるようにしました。**
  alias ファイルの配置前に親ディレクトリを `0755` で明示作成します。これにより、新規に
  no-cache ビルドしたイメージでも Bash 起動時に `Permission denied` が発生しません。

## [3.2.1] - 2026-09-04

Kiro CLI のログイン状態をコンテナ再作成後も保持し、tmux の履歴上で選択した文字列を
`Ctrl+C` でコピーできるようにしました。

**この版を反映するには、ベースイメージの再ビルドとコンテナの再作成が要ります。**

```bash
devbase build base --no-cache
devbase up <プロジェクト名>
```

### Fixed

- **Kiro CLI 2.x の認証状態と実行データをアカウントグループ単位で永続化しました。**
  `~/.local/share/kiro-cli` は `/persistent/group/.local/share/kiro-cli` へのシンボリックリンクに
  なります。初回適用時にホーム側へ既存データがある場合は、グループ側の保存先が空のときだけ
  コピーするため、再ログイン済みの状態を失わず、異なるAWSアカウント間でも混ざりません。
- **tmux の履歴上でドラッグ選択した文字列を `Ctrl+C` でコピーできるようにしました。**
  マウスホイールで履歴へ入り、ボタンを離しても選択を保持します。`Ctrl+C` はOSC 52経由で
  端末のクリップボードへコピーしてcopy-modeを終了します。`Ctrl+Home` はVS CodeやWindows側の
  操作と競合するため割り当てません。

## [3.2.0] - 2026-09-03

`gemini` が常に Vertex AI 経由になっていたのをやめ、認証方式を環境で選べるようにしました。

**この版を反映するには、ベースイメージの再ビルドとコンテナの再作成が要ります。**

```bash
devbase build base --no-cache
devbase up <プロジェクト名>
```

### Changed
- **`gemini` の Vertex AI 強制をやめました。** `containers/base/Dockerfile` が `.bashrc` へ
  書き込む alias が、全コンテナで `GOOGLE_GENAI_USE_VERTEXAI=true` を無条件に前置していました。
  Vertex AI を使わないプロジェクト（`GOOGLE_CLOUD_PROJECT` を空にしたもの）でも Vertex 経路へ
  倒れ、gemini が使えなくなります。

  認証方式は環境変数 `GOOGLE_GENAI_USE_VERTEXAI` で選びます。未設定・空なら
  `~/.gemini/settings.json` の `selectedType`（OAuth など）に従います。

  **`GOOGLE_CLOUD_PROJECT` の有無では判定しません。** これは gcloud や BigQuery でも使う
  プロジェクト指定であって認証方式の opt-in ではなく、OAuth を使いながら別の目的で設定して
  いる場合に意図せず Vertex へ倒れるためです。

  > **移行が要ります。** これまで Vertex AI を使っていた環境は、alias が補っていた値を
  > 環境の側へ移してください。移さないと OAuth 側へ倒れます。
  >
  > ```bash
  > devbase env set GOOGLE_GENAI_USE_VERTEXAI=true
  > ```
  >
  > Vertex AI を使わないプロジェクトは `projects/<name>/env` に
  > `GOOGLE_GENAI_USE_VERTEXAI=` を書いて共通の値を打ち消します。

- **AI CLI の起動定義を `containers/base/ai-cli-aliases.sh` へ出しました。** `~/.bashrc` へ
  直接書き出す形をやめ、`COPY` する資産にしています。Docker を起動せずに振る舞いを固定する
  テストを 37 件追加しました。定義の場所はコンテナ内の `/etc/devbase/ai-cli-aliases.sh` です。

### Fixed
- **`claudb` が `--dangerously-skip-permissions` を 2 度渡していた**のを直しました。alias の
  展開で `claude` の alias まで展開されていたためです。`command` を挟んで解消しました。
- **起動定義の `"$@"` を落としました。** alias の `"$@"` は alias の引数ではなくシェルの
  位置パラメータへ展開されるため、引数を渡す働きをしていませんでした。引数の渡り方は変わりません。

## [3.1.0] - 2026-09-02

`devbase up` でコンテナを作り直しても VS Code Server が残るようになり、
アカウントグループを分けたときに他社の GCP 鍵がコンテナへ渡らなくなりました。
`devbase build <image>` の単体ビルドも動くようになっています。

`FROM devbase-*` を使うプロジェクトは、VS Code Server の永続化と Antigravity CLI の
追加を反映するために**ベースイメージの再ビルド**が要ります。

```bash
devbase build base --no-cache
```

### Added
- **VS Code Server をコンテナ再作成をまたいで保つ**ようにしました (PLAN36)。
  `~/.vscode-server` はこれまでコンテナ層 (揮発) にあったため、`devbase up` で
  コンテナを作り直すたびに VS Code の attach で **215MB の再ダウンロード**
  (約 55 秒) と拡張機能の再インストールが走っていました。コンテナ 1 つにつき 1 本の
  named volume `devbase_vscode_<project>_<index>` を `~/.vscode-server` へ
  マウントし、本体・拡張機能・接続トークンをプロジェクトの寿命で保ちます。

  共有せずコンテナ単位にするのは、VS Code Server が「1 マシン 1 セット」の状態
  (`data/Machine/.connection-token-<commit>` など) を持つためです。名前に
  プロジェクト名とインスタンス番号を含めるので、`scale > 1` の同時 attach でも
  別プロジェクトの同時起動でも状態が混ざりません。

  反映には**ベースイメージの再ビルド**が要ります (`devbase container build --no-cache`)。
  空のボリュームは root 所有で作られるため、entrypoint が所有者を初期化します。
  VS Code 本体の更新 (`commit` ハッシュの変更) 時は従来どおり取得が走ります。
  ボリュームは `devbase down` でも残るので、使わなくなったプロジェクトの分は
  [トラブルシューティング](docs/user/troubleshooting.md#vs-code-server-のボリュームが溜まっている)
  の手順で削除してください。

- **Antigravity CLI (`agy`) をベースイメージへ追加**しました。Google の AI コーディング
  エージェントを、既存の `claude` / `gemini` / `codex` / `kiro` と同じくコンテナ内から
  すぐ使えます。エイリアス `agy` は確認プロンプトを省く
  `--dangerously-skip-permissions` 付き (Gemini CLI の `--yolo` に相当するフラグは
  Antigravity CLI には無く、この 1 本だけです)。設定と認証は
  `~/.gemini/antigravity-cli/` 配下に置かれるため、既にグループ単位で永続化されている
  `.gemini` にそのまま乗り、**コンテナを作り直しても再認証は要りません**。

  反映には**ベースイメージの再ビルド**が要ります (`devbase container build`)。
  バイナリは約 190MB です。

- **永続化ボリュームをアカウントグループ単位に分離**しました (PLAN39 / #116)。
  これまで認証情報と会話ログは全コンテナ共通の `devbase_home_ubuntu` に置かれていたため、
  acme.example で認証した Claude Code / gcloud を globex.example のプロジェクトが
  そのまま引き継いでしまい、企業テナントの境界を越えていました。`DEVBASE_ACCOUNT_GROUP`
  (未設定なら `default`) で使用する Google / AWS アカウントの単位を宣言すると、
  グループごとに `devbase_home_<group>` が作られ `/persistent/group` としてマウントされます。

  | 分類 | 置き場 | 内容 |
  |---|---|---|
  | 共通 | `/persistent/ai` (`devbase_home_ubuntu`) | `~/.claude/plugins` / `skills` / `commands` / `CLAUDE.md` / `settings.json`、`.codex` / `.serena` / `.kiro` / `.ssh` / `share` |
  | グループ別 | `/persistent/group` (`devbase_home_<group>`) | `.claude.json`、`~/.claude` 本体 (認証・会話ログ)、`.gemini`、gcloud / gws の設定ディレクトリ |

  `~/.claude/plugins` (238MB) のような共通資産はグループ数だけ重複しません。
  `default` グループでは初回起動時に既存データを**コピー**してシードするため、
  Claude Code の再ログインは発生しません (gcloud / gws はシード元が無いため
  全グループで初回 1 回の認証が要ります)。使えないグループ名 (Docker のボリューム名に
  できないもの・`ubuntu`・数字だけ) は `devbase up` の前にエラーで弾きます。
  詳細は [コンテナ操作ガイド](docs/user/container-operations.md#アカウントグループ) を参照してください。

- **gcloud / gws の設定ディレクトリをアカウントグループ単位に永続化**しました。
  `CLOUDSDK_CONFIG` / `GOOGLE_WORKSPACE_CLI_CONFIG_DIR` を `/persistent/group` 配下へ
  向けることで、`gcloud auth login` / `gws auth login` のユーザー OAuth が
  **コンテナを作り直しても保たれ**、かつグループをまたいで共有されなくなります。
  `CLOUDSDK_CONFIG` は gcloud CLI 専用ではなく `google.auth` の探索経路そのものなので、
  BigQuery クライアント等も同じ場所を見ます。あわせて `@googleworkspace/cli` (`gws`) を
  base イメージへ追加しました (これまでどのコンテナにも入っておらず、設定だけ永続化しても
  復旧しませんでした)。

- **`GCP_AUTH_MODE` を新設**しました。`adc` でサービスアカウント鍵を使わず
  `gcloud auth application-default login` によるユーザー認証 (ADC) を使い、`key` で
  従来どおり鍵を使います。未設定なら鍵の env の有無で自動判定するため、既存プロジェクトは
  これまでどおり動きます。`adc` では `GOOGLE_APPLICATION_CREDENTIALS` と `BIGQUERY_KEY_FILE` を
  **コンテナへ渡しません** (値だけ残して実体が無いと ADC はユーザー認証へフォールバックせず
  `DefaultCredentialsError` で落ちるため)。

  > **Warning:** `CLOUDSDK_CONFIG` の導入により、`~/.config/gcloud` は
  > **gcloud の設定ディレクトリではなくなりました**。鍵モードで書き出される
  > サービスアカウント鍵の置き場でしかなく、コンテナ層 (揮発) に残ります。設定を見たい
  > ときは `$CLOUDSDK_CONFIG` を参照してください。

- **`devbase status` に解決されたアカウントグループ**を表示するようにしました。
  コンテナの起動ログにも、グループ名と gcloud のアカウントが 1 行出ます。

  > **Note:** 上記のうち entrypoint と Dockerfile に関わる変更は、反映に
  > `devbase build --no-cache` によるイメージの再ビルドとコンテナの作り直しが要ります。

- **tmux の既定設定 (`/etc/tmux.conf`) を base イメージへ焼き込む**ようにしました。tmux は
  起動時に端末の代替画面へ切り替わるため、出力履歴は VS Code のスクロールバックではなく
  tmux 自身のバッファに入ります。これまでコンテナの tmux は素の初期状態 (履歴 2000 行・
  マウス無効) で、その履歴へ実質手が届きませんでした。ホイールで copy-mode に入って
  遡れるようにし (`mouse on`)、履歴を 100000 行へ広げ、端末のフォーカス通知を中のアプリへ
  転送します (`focus-events on`。既定の `off` では Claude Code が警告を出し、完了通知の
  出し分けが働きません)。あわせて `default-terminal` を `tmux-256color` に固定し、
  VS Code の統合ターミナルへ 24bit 色を通します。tmux は `/etc/tmux.conf` を読んでから
  `~/.tmux.conf` を読むため、**個人設定を置けばそちらが勝ちます**。キーバインドは変更して
  いないため、既知の操作はそのまま使えます。操作方法は
  [コンテナ操作ガイド](docs/user/container-operations.md#tmuxターミナルの既定設定) を参照してください。

  > **Note:** イメージへ焼き込むため、反映には `devbase container build` によるイメージの
  > 再ビルドとコンテナの作り直しが要ります。base を継承しない `lfm` は tmux 自体を
  > 同梱していないため対象外です。

- **VS Code のウィンドウタイトルをコンテナ名始まりに固定**するようにしました
  (例 `myapp-dev-1 - main.py`)。既定のタイトルは編集中ファイル名が先頭に来るため、
  複数プロジェクトの窓を並べるとどれがどのプロジェクトか判別できませんでした。
  `devbase up` が各 dev コンテナ内の Remote settings
  (`~/.vscode-server/data/Machine/settings.json`) へ `window.title` を書きます。
  エディタ自動オープン (`DEVBASE_OPEN_EDITOR`) の有無に関わらず設定されるため、
  手動で「コンテナーにアタッチ」した窓にも効きます。既存の設定値は保持し、
  値が同じなら書き込みません。テンプレートは `DEVBASE_WINDOW_TITLE` で変更でき
  (`{container}` が実コンテナ名へ置換)、`0` で無効化できます。
  settings.json はコメントや末尾カンマを含む JSONC でも読み取り、コメント付きの設定へは
  原文を保ったまま `window.title` だけを差し替えます。書き込みは同一ディレクトリの
  一時ファイル + `mv` による原子的置換なので、稼働中の VS Code が中途半端な JSON を
  読むことも、失敗時に既存の設定を失うこともありません。
- **clone できなかったリポジトリを `devbase up` が知らせる**ようにしました。複数リポジトリ構成で
  一部のリポジトリに権限が無い (または名前が違う) 場合、これまでは entrypoint の警告が
  `docker logs` にしか出ず、`up` の画面は成功したように見えていました。コンテナ起動後に
  `/work` の実体を確認し、`project.yml` に書いたのに無いリポジトリを clone URL 付きで
  警告します。すべて揃っているときの出力は変わりません。clone の失敗が `up` を失敗させない
  点も従来どおりです。

### Changed
- **multi-root ワークスペースに、clone できたリポジトリだけを載せる**ようにしました。これまでは
  `project.yml` の内容をそのまま書き出していたため、clone に失敗したリポジトリが VS Code の
  エクスプローラに「開けないフォルダ」として並んでいました。

> **Note:** ワークスペースの変更は `entrypoint.sh` の変更を含むため、反映には
> `devbase container build` (必要に応じて `--no-cache`) によるイメージの再ビルドが要ります。
> 再ビルドしていないイメージでは、これまでどおり全フォルダを載せたワークスペースが
> 書き出されます (機能が黙って失われることはありません)。

- **スナップショットの対象が 2 ボリューム**になりました (共通 + アカウントグループ)。
  メタデータに対象ボリューム名を記録し、`devbase snapshot list` にも表示します。
  分離前に作られた既存スナップショットは**そのまま復元できます**。対象ボリュームの構成が
  変わったときは、旧世代へ壊れた差分を積まないよう新しい世代を作ります (旧世代の差分状態
  ファイルは別のレイアウトを記録しているため、そこへ差分を積むと差分が壊れます)。
- **`devbase env init` は鍵を登録したときだけ** `GOOGLE_APPLICATION_CREDENTIALS` /
  `BIGQUERY_KEY_FILE` を書くようにしました (従来は鍵の有無に関係なく書いていました)。
  実体の無いパスが `env` に残っていると ADC がユーザー認証へフォールバックできません。

### Fixed
- **`devbase build <image>` が必ず失敗する問題**を修正しました (#139)。`<image>` の位置引数が
  剥がされないまま `docker buildx build` へ渡り、PATH が 2 つになって
  `docker: 'docker buildx build' requires 1 argument` で落ちていました。CLI リファレンスに
  正式な構文として載っているにもかかわらず、**ベースイメージだけを再ビルドする手段が
  無い**状態でした。

  `bin/devbase` の dispatch が位置引数を検出し、`--expires` と同じく Python 側へ振り分けます。
  `devbase build` / `--no-cache` / `--project-no-cache` は従来どおり shell の 2 段ビルドです。

  あわせて `devbase project build <image>` / `devbase container build <image>` が作るタグを
  `<image>:latest` から **`devbase-<image>:latest`** へ直しました。旧タグは他の Dockerfile の
  `FROM devbase-base:latest` から解決できず、ビルドしても使われませんでした。ビルドコマンドも
  shell 側と同じ `docker buildx build --load` に揃えています。旧タグはリポジトリ内のどこからも
  参照されていないため、移行の手当ては要りません。

  `<image>` にはディレクトリ名を渡してください (`devbase build base`)。`devbase-base` のように
  接頭辞込みで渡すと `containers/devbase-base` を探して見つからず、終了コード 1 で終わります。
  `<image>` が `projects/` に実在する名前と一致する場合は、そのプロジェクトへの操作として
  解釈されます (#142)。この場合は `devbase project build <image>` を使ってください。

- **使われない GCP サービスアカウント鍵をコンテナへ渡さない**ようにしました (#134)。
  `GCP_AUTH_MODE=adc` が止めるのは「鍵をファイルへ書き出すこと」だけで、鍵を運ぶ
  `GCP_CREDENTIALS_BASE64__*` と `GOOGLE_APPLICATION_CREDENTIALS_BASE64` は生成 compose の
  `environment` に名前が残り、値がコンテナへ渡っていました。アカウントグループを分けても
  **他社の鍵がコンテナ内から `env` で読める**状態が続きます。

  entrypoint が読むのはアクティブプロファイルの鍵 1 本だけなので、それ以外は dev の列挙から
  外します。`adc` では 1 本も渡しません。後方互換キーは、鍵モードでアクティブプロファイルの
  鍵が無いとき **だけ** 供給源になるため、その場合に限って残します。`compose.yml` の dev へ
  **直書き**された鍵も取り除きます (列挙を絞るだけでは迂回されるため)。非 dev サービスの
  設定には触れません。

- **新規アカウントグループの初回起動で Claude Code が起動しない**不具合を直しました (#136)。
  プレースホルダとして作られる `~/.claude.json` が 0 バイトで、
  `The configuration file at ~/.claude.json contains invalid JSON.` になっていました。
  `default` グループは実体がシードされるため踏みませんが、非 default はシードを飛ばす
  (他社テナントの認証情報を持ち込まないための設計) ので必ず空になります。

  空で作ると不正になるエントリを一覧で持ち、`{}` を書くようにしました。`history.jsonl` は
  JSON Lines なので対象外です (`{}` を書くと 1 行目が履歴として読まれます)。
  反映には**ベースイメージの再ビルド**が要ります (`devbase container build --no-cache`)。

- entrypoint の symlink 生成で、**入れ子パスの親ディレクトリが作られていなかった**不具合を
  直しました。`~/.claude/.credentials.json` は永続領域側の作成が
  `No such file or directory` で落ちて壊れた symlink になり、`~/.claude/history.jsonl` は
  ファイル判定が `*.json` グロブだったため `.jsonl` にマッチせず**ディレクトリとして**
  作られ、Claude Code が追記できませんでした。ファイルとして作るエントリは拡張子ではなく
  明示の一覧で判定するようにしています。

- **`plugin.yml` の `requires.devbase` をインストール時に検証**するようにしました。要件を
  満たさない Plugin は `devbase plugin install` が中止します。これまでは値を読むだけで
  比較しておらず、`project.yml` 形式の Plugin を 2.x へ入れられてしまい、`devbase up` の
  段階で初めて失敗していました。既存のインストールに触れる前に検証するため、入れ替えに
  失敗しても既存の Plugin は壊れません。解釈できない書式は警告に留めて続行し、
  `DEVBASE_IGNORE_PLUGIN_REQUIRES=1` で検証を無効化できます。
- **`devbase plugin update` でも `requires.devbase` を確認**するようにしました。`git pull` で
  要求が上がって満たさなくなった Plugin は警告で知らせます（更新は既に済んでいるため中止はしません）。

## [3.0.0] - 2026-08-23

プロジェクト設定を `project.yml` へ移行する破壊的変更を含みます。プラグイン側の
プロジェクト定義も本バージョンに合わせた更新が必要です (`requires.devbase: ">=3.0.0"`)。

### Changed
- **1 プロジェクト = 1 コンテナ = 複数リポジトリ**に対応しました。プロジェクトが開発対象と
  するリポジトリは `projects/<name>/project.yml` の `repos` 配列で指定し、すべてが同じ
  コンテナの `/work` 配下へ clone されます。リポジトリごとに Git ホスト・オーナー・
  ブランチ・clone 先ディレクトリ名・`init.sh` の実行有無を指定できます。関連する複数
  リポジトリ (本体・ドキュメント・インフラ等) を 1 つの開発環境で横断的に扱えます。
  リポジトリが 2 件以上あるときは、全リポジトリを含む multi-root ワークスペース
  `/work/<プロジェクト名>.code-workspace` を生成してエディタで開きます。
  詳細は [project.yml リファレンス](docs/user/project-yml.md) を参照してください。
- **プロジェクト設定を `env` から `project.yml` へ移しました (破壊的変更)。**
  `GIT_USER` / `GIT_REPO` / `GIT_HOST` / `WORK_DIR` / `CONTAINER_SCALE` /
  `DEVBASE_OPEN_EDITOR` は `project.yml` の `repos` / `work_dir` / `scale` /
  `open_editor` に移行しました。`env` は「コンテナへ渡す環境変数」だけを持ちます。
  配列を表現できない環境変数では複数リポジトリを書けないためです。
  `project.yml` を持たないプロジェクトは `devbase up` が移行手順を案内して停止します
  (旧形式へ暗黙にフォールバックすると、移行漏れを検出できないため)。
  `devbase project scale N` の書き込み先も `project.yml` の `scale` になります。

> **Note:** リポジトリの clone は `entrypoint.sh` で行われ、これはイメージに焼き込まれます。
> 適用には `devbase build --no-cache` によるベースイメージの再ビルドが必要です。

### Added
- **ライフサイクルフックへ `project.yml` の値を環境変数で渡す**ようにしました。`pre-up` /
  `deploy` に `DEVBASE_PRIMARY_DIR` (primary の clone 先ディレクトリ名) /
  `DEVBASE_PRIMARY_URL` (primary の clone URL) / `DEVBASE_WORK_DIR` (コンテナ内の既定の
  作業ディレクトリ) / `DEVBASE_REPO_DIRS` (全リポジトリのディレクトリ名・宣言順の空白
  区切り) が渡ります。フックはホスト側で動くため `env` を読み込めず、`GIT_REPO` /
  `WORK_DIR` の `project.yml` 移行によって `source ./env` に依存していたフックが値を
  取れなくなるためです。値は子プロセス限定で、親プロセスの環境は汚しません。
  詳細は [フックへ渡る環境変数](docs/plugin-dev/quickstart.md#フックへ渡る環境変数)
  を参照してください。
- **`devbase project migrate-config`** を追加しました。旧 `env` 形式のプロジェクト定義を
  `project.yml` へ機械的に変換します。`--dry-run` で変換結果を確認でき、既存の
  `project.yml` は上書きしないため何度実行しても同じ状態に収束します。
  変換対象は上記 6 キーのみで、`ENABLE_SSH` などそれ以外は `env` に残ります。
- **tmux 内では `VSCODE_IPC_HOOK_CLI` が古くても VS Code を自動で開く**ようにしました。
  tmux サーバーはセッション作成時の環境変数を保持し続けますが、`update-environment` に
  登録した変数は attach のたびに更新されるため、**ペインのシェルは古い値・tmux の
  セッション環境は新しい値**という状態が日常的に起きます。ソケットへ接続できなかった
  場合に `tmux show-environment` を参照して生きた値を拾い直し、起動する `code` の
  環境変数にも反映します (変数を差し替えないと `code` 自身が古いソケットへ繋ぎに行って
  失敗するため)。これまではシェル側のプロンプトフックを入れていないと毎回
  「手元で実行するコマンドの提示」へ degrade していました。tmux 外の挙動は変わりません。
- **`tmux-first` コマンドを base イメージへ追加**しました。VS Code のウィンドウが
  異常終了 (クラッシュ / ホスト再起動 / 接続断) すると、VS Code サーバー側に pty が
  取り残され、tmux クライアントだけがセッションへ繋がったまま残ります。統合ターミナルの
  起動スクリプトはそのセッションを「使用中」と判定するため、`<repo>-1` に戻れず
  `<repo>-2`, `<repo>-3` ... と新しいセッションが増え続けます。`tmux-first` は放置された
  クライアントを切断し、一番若い番号のセッションへ現在の端末を切り替えます。切断対象は
  最終操作から `TMUX_FIRST_IDLE` 秒 (未設定時のみ既定 300、0 以上の整数のみ有効) 以上経過した
  クライアントだけで、使用中の端末は残します (`-f` で全件切断)。実行元の端末を巻き添えに
  しないよう自分自身のクライアントは必ず除外し、hook 経由など実行元を特定できない起動では
  `-f` を付けていても切断・切り替えのどちらも行わず、手動で切り替えるコマンドだけを案内します
  (実行元が特定できない状態で切り替えると、別の利用者の端末を切り替えてしまうため)。
  `tmux-first -n` で切り替えずに対象を確認でき、`tmux1` の短縮コマンド (symlink) も用意しています。
- **`tmux-clean` コマンドを base イメージへ追加**しました。`tmux-first` で若い番号の
  セッションへ戻したあと、置き去りになった `<repo>-<数字>` のセッションを削除します。
  既定では安全側に倒し、keeper (tmux 内なら現在のセッション、外なら最小番号) と、
  アタッチ中のセッション、シェル以外を実行中のセッション、`&` で起動したバックグラウンド
  ジョブが残っているセッションは残します。アタッチ数や pane の状態を tmux から取得できなかった
  セッションも、実行中かどうか判断できないため残します (fail-closed)。`-n` で削除対象と除外理由を
  確認でき、`-f` ですべて削除します。削除に失敗したセッションがあれば標準エラーへ出力し、終了ステータス 1 で
  知らせます。`tmuxc` の短縮コマンド (symlink) も用意しています。
- **bi-tools プロジェクト用コンテナ (`containers/bi-tools`)** を追加しました。
  `devbase-base` に dbt-core + dbt-bigquery（1.12 系 / Python 3.11）と Lightdash CLI
  (`@lightdash/cli`) を追加し、BigQuery 上の共有 dbt プロジェクト（`dbt build` / `test`）と
  `lightdash deploy` / `preview` をホストから実行できます。Evidence / Superset は各自の
  docker-compose・プロジェクトローカル npm で動くためホスト CLI は追加していません。
- **`devbase up` 後に dev コンテナへ接続した VS Code を自動オープン**できるように
  しました (PLAN31_3)。`DEVBASE_OPEN_EDITOR=1`（既定 OFF）で有効化、`devbase up
  --open` / `--no-open` で都度上書き。`/work/$GIT_REPO` をワークスペースとして開きます。
  ローカル / WSL（Windows 側）/ VS Code Remote-SSH 統合ターミナル（手元クライアント側）
  を自動判別し、素の SSH では手元で実行するコマンドを提示します。エディタは
  `DEVBASE_EDITOR`（既定 `code`）で変更可能。詳細: `docs/user/environment-variables.md`。
- **`devbase build` に `--expires[=DAYS]` を追加**しました (i07)。イメージ作成日が
  DAYS 日（既定 7、`DEVBASE_IMAGE_MAX_AGE_DAYS` で上書き可）以上のときのみ no-cache で
  再ビルドし、未満なら再ビルドしません（既存イメージを使用）。親イメージ（`FROM devbase-*`）の
  作成日は独立して判定します。`devbase build` の `--no-cache` も明示フラグとして整理しました。
- **外部リポジトリ連携プロジェクト向けドキュメント (`docs/plugin-dev/repo-backed-projects.md`)**
  を追加しました。アプリ本体のリポジトリを共有 work ボリュームへ取り込み、複数コンテナで動かす
  プロジェクトのための `pre-up` populate パターン（初回のみ populate し、2 回目以降はコンテナ側の
  ソース・環境ファイルを上書きしない冪等スキップ）と、その設計意図・更新運用・チェックリストを
  解説しています。あわせて、本パターンが `CONTAINER_SCALE=1` 前提である理由（`pre-up` は
  インデックスなしで 1 回しか実行されず、scale 生成で `/work` が差し替わるのは dev サービス
  のみ）と、同一リポジトリの複数インスタンス分離が現行実装では未サポートである点、
  work ボリュームが全プロジェクト共有のグローバル external ボリュームであることを踏まえた
  安全な再 populate 手順（ボリュームごとではなく `/work/<GIT_REPO>` サブディレクトリを削除）
  も明記しています。

### Changed
- **CLI リファレンス (`docs/user/cli-reference.md`) をコマンドグループ別ディレクトリ
  (`docs/user/cli-reference/`) に分割**しました。目次 (`README.md`) とトップレベル / project /
  env / plugin / snapshot の各ファイルに再編し、1 ファイルあたりの分量を抑えて目的のコマンドへ
  辿りやすくしました。ルート `README.md`（3 箇所）を含む他ドキュメントからの参照リンクも
  新パス (`docs/user/cli-reference/README.md`) へ更新しています。
- **コンテナ操作ガイドの work ボリューム記述を実装に合わせて訂正**しました。
  `docs/user/container-operations.md` のボリューム表が `{project}_work_{index}` /
  「各コンテナ専用」となっていましたが、実際は project 接頭辞の付かない external ボリューム
  `devbase_work_{index}` で、同じ index を使う限り**別プロジェクトからも同じ実体**を参照します。
  表記を訂正し、`docker volume rm` が他プロジェクトの作業ファイルを巻き添えにする旨の注意も
  追記しました。
- **`build` / `rebuild` / `up` の再ビルド仕様を統一**しました (i07)。キャッシュの
  扱いを 3 モード（既定=キャッシュビルド / `--no-cache`=無条件 no-cache / `--expires=N`=
  期限切れ時のみ no-cache・期限内は再ビルドしない）に整理し、`devbase rebuild` を
  `devbase build --expires=7` のシノニムに、`devbase up` の自動準備をその `rebuild` 相当に
  集約しました。`devbase rebuild` は従来の素の `docker compose build --no-cache` をやめ、
  devbase-base の 2 段ビルドと期限判定（期限内はスキップ）を行うようになりました。`devbase up`
  の「7 日未満は再ビルドしない」挙動は従来どおり維持されます。
- **`devbase up` の自動再ビルドで base イメージの日付判定を分離**しました。
  プロジェクトイメージが閾値（既定 7 日）超過で `--no-cache` 再ビルドされる際、
  ベースの作成日を独立して判定し、ベースが閾値内（新しい）であればベースを no-cache で
  作り直さず、プロジェクトイメージのみ no-cache で再ビルドします。ベースが古い、または
  判定できない場合はベースも含めて no-cache で再ビルドします。
- **シェル有効化を `bin/rc` の source に統一**しました (PLAN31_1)。`devbase init` 後に
  いま開いているシェルへ devbase（PATH / 補完）を即時適用するには
  `. ~/devbase/bin/rc`（= `source ~/devbase/bin/rc`）を使います。`bin/rc` は自身の
  場所から `DEVBASE_ROOT` を解決するため、Python（uv）起動もコマンド置換 `$(...)`
  も不要になり、ワンライナーは
  `curl -fsSL https://dl.basex.jp/i | bash && . ~/devbase/bin/rc` で現在のシェルまで
  有効化できます。

### Removed
- **`devbase shell-rc` サブコマンドを廃止**しました (PLAN31_1, 破壊的変更)。rc ファイル
  パスを print して `source "$(devbase shell-rc)"` する方式は、上記の `. bin/rc` に
  置き換えました。`source "$(devbase shell-rc)"` を使っているスクリプトは
  `. <DEVBASE_ROOT>/bin/rc` に書き換えてください。

### Fixed
- **tmux 追随フックのサンプル（`docs/user/environment-variables.md`）が孤児ソケットを
  検出できない**問題を修正しました。`test -S` はファイルの種別しか見ないため、VS Code の
  異常終了で残った listen していないソケットも「生きている」と判定し、フックが
  `tmux show-environment` からの拾い直しを早期 return でスキップしていました。
  結果として `devbase up --open` が毎回「手元で実行するコマンドの提示」へ degrade します。
  `nc -U -w 1 <sock> </dev/null` による接続確認を後段に足しました（macOS の `nc` は
  `-z` を付けると Unix ドメインソケットで誤判定するため付けません）。`-S` を前段に
  残しているので、ソケットファイルが無い一般ケースでは従来どおり追加のプロセスは起きません。
- **VS Code の異常終了後に残った IPC ソケットで `devbase up --open` が
  `ECONNREFUSED` で失敗する問題を修正**しました。`VSCODE_IPC_HOOK_CLI` が指す
  ソケットの死に方には「ファイルごと消えている」ほかに「ファイルは残っているが
  listen しているプロセスが居ない」の 2 通りがあります。後者は VS Code の
  クラッシュ・強制終了・OS 再起動で後始末されなかった場合に `$TMPDIR` へ孤児として
  残り、`ls` では生きているものと区別が付きません。従来の `_ipc_socket_alive` は
  ファイルの実在だけを見ていたため後者を「生きている」と誤判定し、`code` が
  `connect ECONNREFUSED .../vscode-ipc-<uuid>.sock` で失敗していました。
  **実際に connect して**生死を判定するようにし (タイムアウト 0.5 秒)、死んでいる
  場合は従来どおり警告のうえ degrade します。
- **tmux / screen 経由のターミナルで `devbase up --open` が無言で失敗する問題を修正**
  しました。VS Code はウィンドウごとに IPC ソケット (`$TMPDIR/vscode-ipc-<uuid>.sock`)
  を作り直しますが、tmux サーバーはセッション作成時の環境変数を保持し続けるため、
  既存セッションに再アタッチした端末では `VSCODE_IPC_HOOK_CLI` が**消えたソケットを
  指したまま**になります。従来は変数の有無だけで VS Code 統合ターミナルと判定して
  いたため、`code` が死んだソケットへ接続を試みて何も起きず、`_launch` が stderr を
  捨てていたのでエラーも出ませんでした。ソケットの実在を確認したうえで判定し
  (`_ipc_socket_alive`)、古い場合は理由を warning に出して「手元で実行するコマンドの
  提示」へ degrade します。あわせて `_launch` は stderr を握り潰さないようにしました。
  tmux 側の追随設定は `docs/user/environment-variables.md` の
  「tmux / screen 経由で使う場合」を参照してください。

### Added
- **ワンライナー installer (`install.sh`) を新設**しました (PLAN31_1)。
  `curl -fsSL https://dl.basex.jp/i | bash`
  で `~/devbase` への clone（既存なら `git pull --ff-only`）と `devbase init` まで
  自動完了します（uv の自動導入・PATH/補完の登録・`plugins.yml` 生成を含む）。
  - 配置先 / clone 元 / ref を `DEVBASE_INSTALL_DIR` / `DEVBASE_INSTALL_REPO` /
    `DEVBASE_INSTALL_REF` で上書きできます。`DEVBASE_INSTALL_REF` は branch/tag 名
    として妥当な文字のみ許可し、オプション注入を防ぎます。
  - 非 TTY (`curl | bash`) で対話プロンプトを出しません。`env init` は対話必須のため
    実行せず、完了後に次の手順（`shell-rc` 再読み込み / `plugin install` / `env init`
    / `build` / `up` / `login`）を案内します。
  - 配置先が devbase 以外の非空ディレクトリの場合は誤上書きを避けて中止します。
  - CI に `install.sh` の ShellCheck (`severity=error`) を追加しました。
- **`devbase list` の対話選択を TUI 化**しました。`questionary` 導入により、↑↓ の
  矢印キーで行移動、文字入力でプロジェクト名のインクリメンタル絞り込みができます
  (全項目に通し番号を表示)。Enter で決定、Ctrl-C で中止します。
  - **選択行が起動中 (running) の場合**は「再起動 (up) / 再ビルド (rebuild --no-cache) /
    停止 (down)」を選ぶサブメニューを表示します。それ以外 (stopped / unknown) は
    従来どおり `up` を起動します。
  - 非 TTY（パイプ/CI/リダイレクト）では従来どおりプレーンな一覧表示にフォールバック
    し、`questionary` 未導入環境では番号入力方式にフォールバックします。
  - 入力ライブラリを `simple-term-menu` から `questionary` (prompt_toolkit ベース) へ
    移行し、↑長押し時にスクロールが取りこぼされて遅くなる問題を解消しました。
- **`devbase rebuild` コマンドを新設**しました。`docker compose build --no-cache` 相当で、
  キャッシュを無効化してプロジェクト (compose) イメージを作り直します。`devbase rebuild
  [name]` / `devbase project rebuild [name]` として任意のディレクトリから利用できます
  (`devbase list` の running サブメニューからも起動できます)。なお `devbase-base` まで
  作り直す 2 段ビルドは従来どおり `devbase build --no-cache` を使用してください。
- **`devbase project` サブコマンド群を新設**しました (PLAN06)。CWD に依存せずプロジェクト名でコンテナ操作ができます。
  - `devbase project up/down/ps/logs/scale [name]` で、任意のディレクトリから `$DEVBASE_ROOT/projects/<name>` を対象に操作できます。名前解決はラッパー (`bin/devbase`) が対象ディレクトリへ `cd` してから実行するため、シェル実装の `build` を含む全操作が名前指定で成立します（呼び出し元シェルの作業ディレクトリは変わりません）。存在しない名前はエラーになり候補が提示されます。
  - `devbase project list` で `$DEVBASE_ROOT/projects/` 配下を `NAME` / `PLUGIN` / `STATUS` の一覧表示します。`PLUGIN` 列はシンボリックリンク先から解決するため、PLAN04 の同名衝突 suffix（例 `myapp.alice`）が付いていても正しいプラグイン名を表示します。**TTY ではデフォルトで対話選択**になり、一覧から番号で選んだプロジェクトを `project up` で起動します。`--no-interactive`（`--plain` / `-P`）で一覧表示のみに切り替えられ、パイプ・リダイレクト・CI などの非 TTY 環境では自動的に一覧表示へフォールバックします（`--interactive` / `-i` は後方互換として引き続き受け付けます）。
  - トップレベルシノニム `devbase up/down/ps/scale [name]` / `devbase build [image]` / `devbase login [index]` / `devbase list` を整備しました（`logs` はシノニムを持たず `devbase project logs` のみ）。
  - bash / zsh のシェル補完に `project` グループとプロジェクト名補完（`$DEVBASE_ROOT/projects/` 配下を列挙）を追加しました。
  - 利用者向けドキュメント `docs/user/cli-reference.md`（現 [`docs/user/cli-reference/`](docs/user/cli-reference/README.md)） / [`docs/user/container-operations.md`](docs/user/container-operations.md) を `project` 体系に更新しました。
- `devbase env export` / `devbase env import` で **S3 URI (`s3://bucket/key`) を入出力先として指定**できるようになりました (PLAN03-1 PR3)。
  - 既定でオブジェクト単位の SSE (`aws:kms` または `AES256`) を強制し、export 時はバケット側のデフォルト暗号化も `GetBucketEncryption` で事前確認します。
  - 暗号化が未設定のバケットへ export する場合は `--unsafe-allow-unencrypted-bucket` の明示が必要です (オブジェクト単位の SSE はこのフラグに関係なく常に付与されます)。
  - SSE 種別 (`DEVBASE_S3_SSE`) / KMS 鍵 (`DEVBASE_S3_SSE_KMS_KEY_ID`) / エンドポイント (`DEVBASE_S3_ENDPOINT_URL`) / リージョン (`DEVBASE_S3_REGION`) は環境変数で上書きできます。MinIO / LocalStack の利用も可能です。
  - `boto3` は main dependency として常に同梱されます (S3 を使わないユーザにも 25MB 程度入りますが、引数検出や lazy install の複雑さを避けるトレードオフです)。
- `devbase env export` / `devbase env import` の利用者向けドキュメント [`docs/user/env-export-import.md`](docs/user/env-export-import.md) を新設しました (PLAN03-1 PR5)。
  - バンドル構造、age 暗号化 (recipient / identity / passphrase)、入出力先 (local / stdio / S3)、merge モード比較、`.env.sources.yml` の扱い、2 フェーズ書き込みとバックアップ、典型ワークフロー、トラブルシューティングまでを網羅します。
  - README と環境変数ガイドからのリンクも追加しました。

### Changed
- **`devbase container` グループを非推奨化**しました (PLAN06)。`devbase container <sub>` は `devbase project <sub>` のエイリアスとして当面動作しますが、実行時に非推奨警告を表示します（移行期間後のリリースで削除予定）。`[name]` 指定や `list` などの新機能は `project` 側のみで提供されます。トップレベルショートカット (`devbase up` 等) の転送先も `container` から `project` へ変更しました。
- `gs://` (GCS) スキームは **PLAN03-1 PR4 廃案** により対応しません。指定すると明示的なエラーメッセージで失敗します (旧: "未実装")。
- `lib/devbase/env/` 配下の export / import モジュールをリファクタリングしました (PLAN03-1 PR5)。公開 API (`ExportOptions`, `ImportOptions`, `export`, `import_bundle`) に互換性のない変更はありません。
  - export / import で重複していた passphrase 読み取り / 既定鍵 fallback / セキュアな bytes 書き込みを `io_common.py` に集約。
  - 711 行に肥大化していた `io_import.py` を「orchestration (`io_import.py`, 209 行)」「merge 計画 (`_import_merge.py`)」「2 フェーズ atomic 書き込み + backup GC (`_import_atomic.py`)」の 3 モジュールに分割。

## [2.2.0] - 2026-04-20

OSS 化に伴う初回リリース。devbase は本バージョンより `devbasex` Organization 配下で公開されます。

### Added
- MIT License
- プラグインマーケットの概念導入。任意のレジストリを `devbase plugin repo add` で追加可能。
- 公式サンプルレジストリ `devbasex/devbase-samples`（adminer / ai-plugins / devbase を収録）。
- PHP 8.5 ベースの開発コンテナ（`containers/php85`）。
- スナップショットの差分回数ベースの世代管理。
- `GIT_HOST` 環境変数による Git ホストの切り替えサポート。

### Changed
- `DEFAULT_OFFICIAL_REGISTRY` を `devbasex/devbase-samples.git` に変更。
- README / docs 内のリポジトリ参照を `devbasex/devbase` に更新。
- ドキュメント体系を `docs/user`, `docs/plugin-dev`, `docs/developer` に再編。

### Removed
- 「公式レジストリ」固定の概念を廃止。各レジストリは対等な扱いとなる。

[Unreleased]: https://github.com/devbasex/devbase/compare/v4.2.0...HEAD
[4.2.0]: https://github.com/devbasex/devbase/compare/v4.1.1...v4.2.0
[4.1.1]: https://github.com/devbasex/devbase/compare/v4.1.0...v4.1.1
[4.1.0]: https://github.com/devbasex/devbase/compare/v4.0.0...v4.1.0
[4.0.0]: https://github.com/devbasex/devbase/compare/v3.10.0...v4.0.0
[3.10.0]: https://github.com/devbasex/devbase/compare/v3.9.0...v3.10.0
[3.9.0]: https://github.com/devbasex/devbase/compare/v3.8.0...v3.9.0
[3.8.0]: https://github.com/devbasex/devbase/compare/v3.7.0...v3.8.0
[3.7.0]: https://github.com/devbasex/devbase/compare/v3.6.0...v3.7.0
[3.6.0]: https://github.com/devbasex/devbase/compare/v3.5.0...v3.6.0
[3.5.0]: https://github.com/devbasex/devbase/compare/v3.4.0...v3.5.0
[3.4.0]: https://github.com/devbasex/devbase/compare/v3.3.0...v3.4.0
[3.3.0]: https://github.com/devbasex/devbase/compare/v3.2.2...v3.3.0
[3.2.2]: https://github.com/devbasex/devbase/compare/v3.2.1...v3.2.2
[3.2.1]: https://github.com/devbasex/devbase/compare/v3.2.0...v3.2.1
[3.2.0]: https://github.com/devbasex/devbase/compare/v3.1.0...v3.2.0
[3.1.0]: https://github.com/devbasex/devbase/compare/v3.0.0...v3.1.0
[3.0.0]: https://github.com/devbasex/devbase/compare/v2.2.0...v3.0.0
[2.2.0]: https://github.com/devbasex/devbase/releases/tag/v2.2.0
