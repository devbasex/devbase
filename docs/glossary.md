# 用語集

この文書は `docs/glossary/glossary.json` から作る。手で直さない。コンテキストごとのファイルへの索引である。

| コンテキスト | 意味 | 語の数 | ファイル |
| --- | --- | ---: | --- |
| docker の接続先（`docker-context`） | devbase がどの docker daemon を操作するか（docs/specifications/remote-docker-context.md） | 5 | `docs/glossary/docker-context.md` |
| コマンドの入口（`cli`） | bin/devbase の位置引数の解決とビルドの入口（docs/specifications/cli-argument-resolution.md） | 12 | `docs/glossary/cli.md` |
| Compose の構成（`compose`） | devbase up が作る compose の生成物とプロファイル（docs/specifications/compose-profiles.md） | 8 | `docs/glossary/compose.md` |
| エディタで開く（`editor`） | up の後に VS Code で dev コンテナを開く（docs/specifications/editor-open.md） | 11 | `docs/glossary/editor.md` |
| 機密の置き場（`secret`） | 機密の backend・参照・グループ・キャッシュ（docs/specifications/secret-backend.md） | 41 | `docs/glossary/secret.md` |
| スナップショット（`snapshot`） | ホームのボリュームの世代と系列（docs/specifications/snapshot-series.md） | 11 | `docs/glossary/snapshot.md` |
| base イメージの描画（`base-image`） | base イメージのフォントの解決（docs/specifications/base-image-rendering.md） | 4 | `docs/glossary/base-image.md` |
| base イメージの tmux のコマンド（`tmux`） | tmux-first / tmux-clean / tmux-session が扱うセッションとクライアント | 4 | `docs/glossary/tmux.md` |
| 継続的インテグレーション（`ci`） | GitHub Actions の CI（.github/workflows/ci.yml）と、そこで走る静的解析 | 22 | `docs/glossary/ci.md` |
| テストの実行環境（`test`） | pytest が走るプロセスの環境と、テストが起動する外部のプロセス | 12 | `docs/glossary/test.md` |
| イメージの継承（`image-lineage`） | base の設定が派生イメージへ届く道筋（containers/*/Dockerfile） | 13 | `docs/glossary/image-lineage.md` |
| コンテナの起動（`container-start`） | base イメージの entrypoint が起動のたびに行う用意（containers/base/entrypoint.sh） | 14 | `docs/glossary/container-start.md` |
| 起動の後の処理（`post-start`） | devbase up / scale がコンテナを起動して待ち、その後にホストの側から行う処理（lib/devbase/commands/container.py） | 11 | `docs/glossary/post-start.md` |
| ブラウザ（`browser`） | ブラウザの派生イメージに入るブラウザと、base が作るその置き場（containers/base/Dockerfile / containers/browser/Dockerfile） | 6 | `docs/glossary/browser.md` |
| プラグインの配布（`plugin-distribution`） | プラグインリポジトリの作成と登録、プラグインとプロジェクトの追加（lib/devbase/plugin/ と devbase plugin / devbase project create） | 3 | `docs/glossary/plugin-distribution.md` |
| ホストの userns の制限（`host-userns`） | devbase init と devbase userns が扱う、ホストとコンテナが動くカーネルの user namespace の制限（docs/specifications/host-userns.md） | 4 | `docs/glossary/host-userns.md` |
| 対話シェルの設定（`shell`） | base イメージの対話の bash が ~/.bashrc で読む起動定義と、作り直しても残るシェルの設定（containers/base/ai-cli-aliases.sh / containers/base/shellrc-dir.sh） | 5 | `docs/glossary/shell.md` |
