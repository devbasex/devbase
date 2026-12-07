# 用語集: エディタで開く（`editor`）

この文書は `docs/glossary/glossary.json` から作る。手で直さない。索引は `docs/glossary.md` にある。

up の後に VS Code で dev コンテナを開く（docs/specifications/editor-open.md）

| 語 | 識別子 | 意味 | 廃止した語 | 廃止した識別子 | SSOT |
| --- | --- | --- | --- | --- | --- |
| 窓 | — | dev コンテナへ Dev Containers 拡張で接続した VS Code のウィンドウ | — | — | `docs/specifications/editor-open.md` |
| 動いているインスタンス | — | docker ps に現れ、Compose のプロジェクトのラベルが対象のプロジェクトで、サービスのラベルが <開発サービス名>-<1 以上の数字> のコンテナ | — | — | `docs/specifications/editor-open.md` |
| 共通の VS Code Server ボリューム | — | すべての dev コンテナが ~/.vscode-server/bin に付ける 1 本のボリューム devbase_vscode-server-bin。サーバーの本体の版（bin/<commit>）だけを持ち、拡張と data/ を持たない | — | — | `docs/specifications/vscode-server-volume.md` |
| コンテナごとの VS Code Server の状態 | — | ~/.vscode-server のうち bin/ 以外（extensions/・extensionsCache/・data/）。拡張・接続トークン・.devport・マシンの設定（window.title を含む）・ログ・User/ の状態を持つ。どのボリュームにも置かず、コンテナの書き込みレイヤーに残る。devbase up の作り直しで消え、docker restart では残る | — | — | `docs/specifications/vscode-server-volume.md` |
| 旧形式の VS Code Server ボリューム | — | #463 より前の devbase が dev コンテナ 1 つに 1 本付けていた devbase_vscode_<project>_<index>。~/.vscode-server を丸ごと持つ。#463 の後は付けず、devbase は消さない | — | — | `docs/specifications/vscode-server-volume.md` |
| Dev Containers の共有の置き場 | — | すべての dev コンテナが /vscode に付ける 1 本のボリューム vscode。名前は Dev Containers 拡張の決め打ちで、付いていると拡張のキャッシュ（/vscode/vscode-server/extensionsCache）と VS Code Server の新しい版の本体（/vscode/vscode-server/bin/<build>/<commit>）を手元の端末でなくこの中に置く。docker ホストごとにあり、別の CPU 向けの拡張が混ざらない | — | — | `docs/specifications/vscode-server-volume.md` |
| セッション環境 | — | tmux のサーバーがセッションごとに持つ環境変数。update-environment に挙げた変数は attach のたびにいまのクライアントの値へ更新される。ペインのシェルの環境変数はペインを作ったときの値のまま残る | — | — | `docs/specifications/editor-open.md` |
| IPC ソケットの拾い直し | — | ペインのシェルの VSCODE_IPC_HOOK_CLI が使えないとき、セッション環境の VSCODE_IPC_HOOK_CLI が接続できればそちらを使うこと | — | — | `docs/specifications/editor-open.md` |
| remote-cli | — | Remote-SSH などの VS Code サーバーが持つ CLI の置き場（<サーバーのディレクトリ>/bin/remote-cli）。中の code は VSCODE_IPC_HOOK_CLI のソケットを通じて手元の VS Code に窓を開かせる | — | — | `docs/specifications/editor-open.md` |
| 合う remote-cli | — | 拾い直したソケットと同じ VS Code サーバーの remote-cli。セッション環境の VSCODE_GIT_ASKPASS_NODE（サーバーの node のパス）の置かれたディレクトリの bin/remote-cli | — | — | `docs/specifications/editor-open.md` |
| デスクトップ版の code | — | ホストに入れたデスクトップ版の VS Code の CLI。VSCODE_IPC_HOOK_CLI があっても、PATH に remote-cli が無ければホストの VS Code に向けて開く | — | — | `docs/specifications/editor-open.md` |
