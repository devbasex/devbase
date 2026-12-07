# 用語集: base イメージの tmux のコマンド（`tmux`）

この文書は `docs/glossary/glossary.json` から作る。手で直さない。索引は `docs/glossary.md` にある。

tmux-first / tmux-clean / tmux-session が扱うセッションとクライアント

| 語 | 識別子 | 意味 | 廃止した語 | 廃止した識別子 | SSOT |
| --- | --- | --- | --- | --- | --- |
| keeper | — | tmux-clean が必ず残すセッション。tmux の中なら今のセッション、外ならベース名に属するうち番号が最小のもの | — | — | `docs/specifications/base-shell-tests.md` |
| 実行元のクライアント | — | tmux-first を起動した端末として扱うクライアント。tmux の「現在のクライアント」のうち、最終操作が 10 秒以内のものだけを認める | — | — | `docs/specifications/base-shell-tests.md` |
| X の中継 | — | VS Code Dev Containers の vscode-server が、コンテナの中の /tmp/.X11-unix/X<番号> で待ち受け、接続を VS Code の窓を通して手元の X へ渡すもの。窓を再接続すると古い中継は応答しないまま残り、新しい中継は次の番号に作られる | — | — | `docs/specifications/tmux-display.md` |
| 全体の環境 | — | tmux サーバーが持つ、すべてのセッションに共通の環境変数（show-environment -g）。サーバーを起動したときの環境をコピーして作り、ペインを作るときにセッション環境と合わせる | — | — | `docs/specifications/tmux-display.md` |
