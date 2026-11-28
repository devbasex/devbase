# トラブルシューティング

devbase の使用中に発生する可能性のある問題と、その解決策をカテゴリ別にまとめています。

## 1. セットアップ・初期化

### `devbase` コマンドが見つからない

**症状:**

```
bash: devbase: command not found
```

**原因と解決策:**

`devbase init` が未実行、または PATH が反映されていない可能性があります。

```bash
# devbase init を再実行
cd /path/to/devbase
./bin/devbase init

# シェルを再読み込み
source ~/.bashrc   # Bash の場合
source ~/.zshrc    # Zsh の場合
```

PATH に含まれているか確認するには:

```bash
echo $PATH | tr ':' '\n' | grep devbase
```

### シェル補完が効かない

**症状:**

Tab キーを押してもコマンドが補完されない。

**原因と解決策:**

シェルの再読み込みが必要です。

```bash
# シェルを再読み込み
source ~/.bashrc   # Bash の場合
source ~/.zshrc    # Zsh の場合
```

それでも効かない場合は `devbase init` を再実行してください。

### `devbase init` でエラーが発生する

**症状:**

`devbase init` の実行中にエラーが表示される。

**原因と解決策:**

```bash
# 前提条件を確認
docker --version          # Docker Engine 20.10 以上
docker compose version    # Docker Compose v2.x 以上
python3 --version         # Python 3.10 以上
git --version             # Git がインストールされているか
```

Docker Daemon が起動しているか確認してください。

```bash
docker info
```

### dev コンテナの中で codex のサンドボックス（bubblewrap）が user namespace を作れない

**症状:**

dev コンテナの中で `bwrap` や `unshare -Ur true` が `Operation not permitted` などで止まる。

**原因と解決策:**

Ubuntu 23.10 以降のホストの userns の制限（`kernel.apparmor_restrict_unprivileged_userns = 1`）が止めています。
`devbase init` が外すはずですが、権限が得られなかった・`DEVBASE_SKIP_USERNS` で飛ばした・`/etc/sysctl.d` などで devbase のファイル（`60-devbase-userns.conf`）より名前の順で後に読まれるファイル（例 `99-hardening.conf`）が 1 を書いていて再起動で戻った（どのファイルかは `devbase userns status` の「ホスト」の行の括弧の中に出ます）、
のいずれかで残っていることがあります。

```bash
devbase userns status   # ホスト・設定ファイル・コンテナが動くカーネルの値
devbase userns apply    # 外す（sudo のパスワードを尋ねることがある）
```

ホストを 0 にしても、それだけでは codex のサンドボックスは動きません。Docker の既定の seccomp と AppArmor も、
コンテナの中で user namespace を使う操作を止めるためです。コンテナの側の 2 つの制限は、devbase が dev コンテナの
`security_opt` に `seccomp=unconfined` と `apparmor=unconfined` を自動で足して外します。

1. ホストを 0 にした後、dev コンテナでの作業を保存してから、`devbase up` で作り直します。動いているコンテナには、
   作り直すまでこの設定が効きません。`devbase up` は、そのプロジェクトの dev コンテナをすべて作り直します。
2. それでも動かないときは、プラグインの `compose.yml` の dev サービスを確かめます。`security_opt` に `seccomp` か
   `apparmor` が書かれていると、書かれた種類は devbase が足しません。dev サービスに `extends` がある場合は、
   どちらも足しません。

devbase が値を足す条件と、`compose.yml` への書き方は、
[compose.yml ガイドラインの「8. dev サービスの security_opt」](../plugin-dev/compose-yml-guidelines.md#8-dev-サービスの-security_opt)
にあります。

macOS など、コンテナが VM の中で動く端末では、`status` が VM の値を出し、`apply` は変え方の案内だけを出します。

## 2. コンテナ関連

### コンテナが起動しない

**症状:**

`devbase up` がエラーで失敗する。

**原因と解決策:**

**Docker Daemon が停止している場合:**

```bash
# Docker の状態確認
docker info

# Docker Daemon を起動（Linux）
sudo systemctl start docker
```

**イメージが未ビルドの場合:**

```bash
# イメージをビルド
devbase build
```

**ポートが競合している場合:**

```bash
# 使用中のポートを確認
docker ps
```

### コンテナにログインできない

**症状:**

`devbase login` がエラーで失敗する。

**原因と解決策:**

```bash
# コンテナの状態を確認
devbase ps

# コンテナが起動していない場合
devbase up

# 停止中のコンテナも含めて確認
devbase ps -a
```

### コンテナ再起動後にデータが消えた

**症状:**

`devbase down` → `devbase up` の後にファイルが見つからない。

**原因と解決策:**

ボリューム名が変更されていないか確認してください。プロジェクト名やコンテナインデックスが変わると、異なるボリュームがマウントされます。

```bash
# Docker ボリュームの一覧
docker volume ls | grep devbase

# 以前のボリュームが存在するか確認
docker volume ls | grep <project>_work
```

データが `/work` ではなくコンテナ内の別のパスに保存されていた場合、コンテナの削除とともに失われます。重要なデータは必ず `/work` に配置してください。

### コンテナのログを確認したい

**症状:**

コンテナの動作がおかしいが、原因がわからない。

**原因と解決策:**

```bash
# 最新のログを表示
devbase container logs

# リアルタイムで追跡
devbase container logs -f

# 末尾50行のみ表示
devbase container logs --tail 50
```

## 3. 環境変数関連

### 環境変数が反映されない

**症状:**

`devbase env set` で設定した値がコンテナ内で参照できない。

**原因と解決策:**

環境変数は `devbase up` 実行時にコンテナに注入されます。起動中のコンテナには反映されません。

```bash
# コンテナを再起動
devbase down
devbase up
```

読み込み順序（後勝ち）も確認してください:

1. グローバル `.env`（`devbase/.env`）
2. プロジェクト設定 `env`（`projects/*/env`）
3. プロジェクト機密 `.env`（`projects/*/.env`）

同じキーがより優先度の高いファイルで別の値に設定されている可能性があります。

```bash
# 全レベルの設定を確認
devbase env list -r

# グローバルのみ確認
devbase env list -g -r

# プロジェクトのみ確認
devbase env list -p -r
```

### AWS 認証が通らない

**症状:**

コンテナ内で `aws` コマンドが認証エラーになる。

**原因と解決策:**

ホストマシンの AWS 設定が変更されたが、devbase に同期されていない可能性があります。

```bash
# ソースファイルの変更を検出して同期
devbase env sync

# コンテナを再起動して反映
devbase down
devbase up
```

SSO を使用している場合、SSO セッションの有効期限が切れている可能性があります。ホストマシンで SSO ログインを再実行してから同期してください。

### GCP 認証プロファイルを切り替えたい

**症状:**

プロジェクトごとに異なる GCP プロジェクトを使用したい。

**原因と解決策:**

プロジェクトレベルで `GCP_ACTIVE_PROFILE` を設定します。

```bash
# プロジェクトレベルに設定
devbase env set GCP_ACTIVE_PROFILE=my-project -p

# コンテナを再起動
devbase down
devbase up
```

### 環境変数を誤って設定した

**症状:**

間違った値を設定してしまった。

**原因と解決策:**

```bash
# 値を上書き
devbase env set KEY=correct-value

# または削除
devbase env delete KEY

# エディタで直接編集
devbase env edit
```

## 4. プラグイン関連

### プラグインが見つからない

**症状:**

`devbase plugin install <name>` で「プラグインが見つかりません」と表示される。

**原因と解決策:**

```bash
# リポジトリの一覧を確認
devbase plugin repo list

# プラグイン一覧をリポジトリから再取得
devbase plugin repo refresh

# 利用可能なプラグインを確認
devbase plugin list --available

# リポジトリが未登録の場合は追加
devbase plugin repo add user/repo
```

### プラグインのインストールが失敗する

**症状:**

`devbase plugin install` がエラーで中断する。

**原因と解決策:**

```bash
# プラグインの詳細情報を確認
devbase plugin info <name>

# リポジトリを最新に更新
devbase plugin repo refresh

# 再インストール
devbase plugin install <name>
```

### シンボリックリンクの不整合

**症状:**

プラグインの更新後にファイルが見つからない、または古いバージョンが参照される。

**原因と解決策:**

```bash
# シンボリックリンクを再同期
devbase plugin sync
```

## 5. スナップショット関連

### 復元後にデータがおかしい

**症状:**

`devbase snapshot restore` 後に期待した状態になっていない。

**原因と解決策:**

全差分を適用すると最新状態になります。特定時点の状態が必要な場合は `--point N` を使用します。

```bash
# スナップショットのポイント数を確認
devbase snapshot list

# 特定のポイントまで復元
devbase snapshot restore <name> --point 1
```

復元前の状態は `pre-restore-<timestamp>` として自動保存されています。復元を取り消す場合:

```bash
# 復元前の状態に戻す
devbase snapshot restore pre-restore-20260221-150000
```

### バックアップ容量が大きい

**症状:**

ディスク容量が不足している。

**原因と解決策:**

```bash
# スナップショットの一覧とサイズを確認
devbase snapshot list

# バックアップディレクトリのサイズ確認
du -sh ${DEVBASE_ROOT}/backups/

# 不要な世代を削除（グループごとに 2 世代、全体で 6 世代まで保持。この 1 回だけに効く）
devbase snapshot rotate --keep 2

# 各グループの最新の世代はローテーションで消えない。使わないグループの世代は個別に削除する

# 個別のスナップショットを削除
devbase snapshot delete <name>
```

### スナップショットの作成が遅い

**症状:**

`devbase snapshot create` に時間がかかる。

**原因と解決策:**

フルバックアップは共通ボリューム `devbase_home_ubuntu`（コンテナ内 `/persistent/ai`）全体を圧縮するため、データ量に比例して時間がかかります。

- 差分バックアップ（`--full` なし）を使用すると、変更分のみのため高速です
- 大きな一時ファイルや不要なファイルを `/persistent/ai` 配下（`~/.claude` 等の symlink 先・`~/share`）から削除してからバックアップしてください

## 6. ボリューム関連

### ディスク容量不足

**症状:**

Docker 操作やスナップショット作成がディスク容量不足で失敗する。

**原因と解決策:**

```bash
# Docker が使用しているディスク容量を確認
docker system df

# Docker ボリュームの一覧と詳細
docker volume ls

# 未使用のボリュームを確認
docker volume ls -f dangling=true
```

> **Warning:** 以下のコマンドは不要なリソースを削除します。実行前に重要なデータがないことを確認してください。

```bash
# 未使用のボリュームを削除
docker volume prune

# 未使用のイメージ、コンテナ、ネットワークも含めて削除
docker system prune
```

### 特定のボリュームを削除したい

**症状:**

不要になったプロジェクトのボリュームを削除したい。

**原因と解決策:**

```bash
# コンテナが停止していることを確認
devbase down

# 対象のボリュームを特定
docker volume ls | grep <project>

# ボリュームを削除
docker volume rm <volume_name>
```

### VS Code Server のボリュームが溜まっている

**症状:**

`devbase_vscode_*` のボリュームが残り、`docker system df` のボリューム使用量が大きい。
`devbase up` の最後に「使わなくなった VS Code Server のボリュームが N 本あります」と出る。

**原因:**

以前の devbase は `~/.vscode-server` を丸ごと、コンテナ 1 つにつき 1 本の
`devbase_vscode_{project}_{index}` に置いていました（1 本で数 GB を使うことがあります）。
今の devbase は VS Code Server の本体だけを全コンテナ共通の 1 本 `devbase_vscode-server-bin` に置き、
以前のボリュームを付けません。以前のボリュームは自動では消えません。

**解決策:**

```bash
# 以前の VS Code Server ボリュームの一覧（共通の devbase_vscode-server-bin は出ません）
docker volume ls --filter name=devbase_vscode_ --format '{{.Name}}'

# サイズを確認
docker system df -v | grep devbase_vscode_

# 使用中のコンテナが無いことを確認してから削除する
docker ps -a --filter volume=devbase_vscode_<project>_1
docker volume rm devbase_vscode_<project>_1
```

コンテナが付けているボリュームは `docker volume rm` が断ります。そのプロジェクトで `devbase up` を
打った後に消せます。AI 設定や作業ファイルには影響しません。

共通の `devbase_vscode-server-bin` は、コンテナの起動が新しい順に 5 版を残して古い版を片付けます
（[VS Code Server の永続化](container-operations.md#vs-code-server-の永続化)）。

> **Note:** `docker volume prune` は稼働中でないコンテナが参照するボリュームも消します。
> 対象を絞りたい場合は上のように名前を指定して削除してください。

### VS Code の attach で毎回ダウンロードが走る

**症状:**

`devbase up` のあとに VS Code を attach すると、毎回 `Installing VS Code Server` が出て
215MB のダウンロードが走る。

**原因と解決策:**

1. **VS Code 本体が更新された** — `bin/<commit>` は VS Code クライアントのビルドごとに
   分かれます。クライアントを更新した直後の 1 回はダウンロードが走ります（仕様）。
2. **ボリュームがマウントされていない** — 次で確認できます。

```bash
docker inspect <project>-dev-1 \
  --format '{{range .Mounts}}{{.Name}} -> {{.Destination}}{{"\n"}}{{end}}' \
  | grep vscode
```

`devbase_vscode-server-bin -> /home/ubuntu/.vscode-server/bin` が出ない場合は、
`.docker-compose.scale.yml` が古いままです。`devbase up` で再生成されます。
プロジェクトが `compose.yml` で `~/.vscode-server` か `~/.vscode-server/bin` を自分でマウントしている
場合は、devbase は足しません。

拡張機能は `devbase up` の作り直しで消え、作り直しの後の最初の attach で入り直します（仕様）。

### VS Code の attach が「Copy extensions to remote」で止まる

**症状:**

VS Code の Dev Containers の記録が `Extensions cache, copy to remote: ...-linux-arm64` などを出したあと、
`Start: Run in container: # Copy extensions to remote` で進まなくなる。

**原因:**

コンテナに Dev Containers の共有の置き場（名前 `vscode` のボリューム）が付いていないと、Dev Containers 拡張は
VS Code を動かしている手元の端末の 1 つのキャッシュから、拡張の名前だけで選んでコンテナへ送ります。別の CPU 向けの
版（x86_64 のコンテナへ `-linux-arm64`）が混ざっていると、送る途中で止まります。手元のキャッシュは Windows では
`%LOCALAPPDATA%\Temp\vsch\extensionsCache` にあります。

**解決策:**

1. `devbase up` でコンテナを作り直し、共有の置き場を付けます。付いたかは次で確かめます。

```bash
docker inspect <project>-dev-1 \
  --format '{{range .Mounts}}{{.Name}} -> {{.Destination}}{{"\n"}}{{end}}' \
  | grep -x 'vscode -> /vscode'
```

2. 作り直す前に開きたいときは、手元のキャッシュから、開く先と違う CPU 向けの版（`*-linux-arm64` など）を消します。

## 問題が解決しない場合

上記の方法で解決しない場合は、以下の情報を添えて [GitHub Issues](https://github.com/devbasex/devbase/issues) に報告してください。

- `devbase status` の出力
- 実行したコマンドとエラーメッセージ
- OS とシェルのバージョン
- Docker と Docker Compose のバージョン
- 関連するログ（`devbase container logs`）
