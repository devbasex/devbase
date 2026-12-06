# 用語集: 対話シェルの設定（`shell`）

この文書は `docs/glossary/glossary.json` から作る。手で直さない。索引は `docs/glossary.md` にある。

base イメージの対話の bash が ~/.bashrc で読む起動定義と、作り直しても残るシェルの設定（containers/base/ai-cli-aliases.sh / containers/base/shellrc-dir.sh）

| 語 | 識別子 | 意味 | 廃止した語 | 廃止した識別子 | SSOT |
| --- | --- | --- | --- | --- | --- |
| AI CLI の起動定義 | — | base イメージの /etc/devbase/ai-cli-aliases.sh が対話の bash に置く、AI CLI を固定オプション付きで起動するための 6 つの定義（claude・claudb・gemini・codex・kiro・agy）。現行版では alias で定義している。#561 の実装で、名前ごとの振り分け関数（__devbase_ai_cli_<名前>）と、その関数へ展開する alias の組へ変える | — | — | `docs/specifications/ai-cli-alias-loading.md` |
| 固定オプション | — | AI CLI の起動定義が実体の起動に必ず付けるオプション（--dangerously-skip-permissions・--yolo など）。打った引数はその後ろに並ぶ | — | — | `docs/specifications/ai-cli-alias-loading.md` |
| シェルの設定の置き場所 | — | ~/.shellrc.d（DEVBASE_SHELLRC_DIR）。直下の *.sh を対話の bash の起動時に AI CLI の起動定義の後に読み、同じ名前の定義は置き場所が勝つ。作り直しても残る | — | — | `docs/specifications/shellrc-dir.md` |
| 読み込み器 | — | シェルの設定の置き場所の *.sh を名前の順に読み込む devbase のスクリプト（containers/base/shellrc-dir.sh。イメージでは /etc/devbase/shellrc-dir.sh）。~/.bashrc が AI CLI の起動定義の後に読む | — | — | `docs/specifications/shellrc-dir.md` |
| 実体 | — | AI CLI の起動定義が起動する、PATH にある本物の CLI のプログラム（alias やシェル関数ではないもの）。command <名前> で直に起動できる | — | — | `docs/specifications/ai-cli-alias-loading.md` |
