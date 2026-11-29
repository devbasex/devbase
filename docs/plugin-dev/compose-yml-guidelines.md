# compose.yml ガイドライン

devbase Pluginにおける `compose.yml` の記述ルール、設計パターン、テンプレートをまとめたガイドラインです。

---

## 1. パス規則

### 1.1 `${DEVBASE_ROOT}` ベースのパス（必須）

compose.yml 内のすべてのパスは `${DEVBASE_ROOT}` を起点として記述してください。

```yaml
# OK: 絶対パス（DEVBASE_ROOTベース）
build:
  context: ${DEVBASE_ROOT}/containers/general/

# NG: 相対パス
build:
  context: ../../containers/general/
```

### 1.2 相対パスが禁止の理由

devbaseはPluginのプロジェクトを `projects/` 配下にシンボリックリンクとして配置します。

```mermaid
flowchart LR
    A["projects/my-project/<br/>(シンボリックリンク)"] -->|"実体"| B["plugins/my-plugin/<br/>projects/my-project/"]
    B -->|"相対パスで<br/>参照しようとする"| C["../../containers/<br/>(実体からの相対パス)"]
    A -->|"相対パスで<br/>参照しようとする"| D["../../containers/<br/>(リンクからの相対パス)"]
    C -.-|"異なるパスに<br/>解決される"| D
```

Docker Composeが相対パスを解決する際、シンボリックリンク元とリンク先のどちらを基準にするかは実行環境に依存します。
`${DEVBASE_ROOT}` を使うことで、パス解決が常に一意になり、環境による差異を排除できます。

### 1.3 例外: env_file のローカルパス

`env_file` に指定する `env` と `.env` はプロジェクトディレクトリからの相対パスで記述します。
これらはcompose.yml と同じディレクトリに配置されるため、相対パスで問題ありません。

```yaml
env_file:
  - ${DEVBASE_ROOT}/.env    # グローバル: DEVBASE_ROOTベース
  - env                      # ローカル: 相対パス（OK）
  - .env                     # ローカル: 相対パス（OK）
```

---

## 2. env_file 指定順序

### 2.1 3段階の環境変数

devbaseでは環境変数を3段階で管理します。
`env_file` は上から順に読み込まれ、**後の指定が前の指定を上書き**します。

```yaml
env_file:
  - ${DEVBASE_ROOT}/.env    # 1. グローバル環境変数
  - env                      # 2. プロジェクト設定（Git管理対象）
  - .env                     # 3. プロジェクト機密（gitignore）
```

### 2.2 各レベルの役割

```mermaid
flowchart TB
    subgraph level1["レベル1: グローバル（${DEVBASE_ROOT}/.env）"]
        G1["共通APIキー"]
        G2["共有設定値"]
    end
    subgraph level2["レベル2: プロジェクト環境変数（env）"]
        P1["ENABLE_SSH など"]
        P2["アプリが読む変数"]
    end
    subgraph level3["レベル3: プロジェクト機密（.env）"]
        S1["プロジェクト固有のAPIキー"]
        S2["DB接続情報"]
    end
    level1 -->|"上書き"| level2
    level2 -->|"上書き"| level3
    style level1 fill:#e8f4fd
    style level2 fill:#d4edda
    style level3 fill:#fff3cd
```

| レベル | ファイル | Git管理 | 用途 | 例 |
|--------|---------|---------|------|-----|
| 1 | `${DEVBASE_ROOT}/.env` | No | 全プロジェクト共通の設定 | 共通APIキー |
| 2 | `env` | Yes | コンテナへ渡すプロジェクト固有の環境変数 | `ENABLE_SSH` |
| 3 | `.env` | No | プロジェクト固有の機密 | DB接続文字列、秘密鍵 |

---

## 3. ボリューム設定

### 3.1 標準ボリューム

devbaseでは3種類のボリュームパターンを使い分けます。

```yaml
volumes:
  - devbase_home_ubuntu:/persistent/ai                            # 全コンテナ共有（共通AI資産）
  - devbase_home_default:/persistent/group                        # アカウントグループ単位（認証・履歴）
  - ${COMPOSE_PROJECT_NAME}_work_${CONTAINER_INDEX:-1}:/work      # コンテナ専用
```

| ボリューム | マウント先 | 共有範囲 | 用途 |
|-----------|-----------|----------|------|
| `devbase_home_ubuntu` | `/persistent/ai` | 全コンテナ | 契約に紐づかない共通資産（`~/.claude/plugins` 等）、SSH鍵、共有ファイル置き場（`share`）。entrypoint が symlink |
| `devbase_home_<group>` | `/persistent/group` | 同じアカウントグループのコンテナ | 認証情報と会話ログ（`~/.claude` 本体、`.gemini`、gcloud / gws の設定） |
| `${COMPOSE_PROJECT_NAME}_work_${CONTAINER_INDEX:-1}` | `/work` | コンテナ専用 | ソースコード、ビルド成果物 |

> **Note:** マウント先は **`/persistent/ai`** と **`/persistent/group`** です（旧 `/home/ubuntu` 直接マウントは廃止）。
> これらの標準ボリュームは compose.yml に明記しなくても devbase がスケール用 compose 生成時に
> 自動注入します。**グループボリュームの名前は `DEVBASE_ACCOUNT_GROUP` から devbase が決める**ので、
> プロジェクト側で書く必要はありません（書いた場合も生成時に正しい名前へ差し替えられます）。
> 明記する場合も必ず `/persistent/ai` / `/persistent/group` を使ってください。

### 3.2 Docker Socketのマウント

コンテナ内からDockerコマンドを使用する場合は、Docker Socketをマウントし、`group_add` でDockerグループに追加します。

```yaml
services:
  dev:
    volumes:
      - /var/run/docker.sock:/var/run/docker.sock
    group_add: ["${DOCKER_GID}"]
```

---

## 4. ビルドコンテキスト

### 4.1 コンテナイメージの選択

プロジェクトの技術スタックに応じて、適切なコンテナイメージを選択します。

```mermaid
flowchart TD
    Q1{主な開発言語は?}
    Q1 -->|Go| IMG_GO["go"]
    Q1 -->|PHP| IMG_PHP["php"]
    Q1 -->|Python/Node.js/汎用| IMG_GENERAL["general"]
    Q1 -->|LaTeX/文書作成| IMG_LATEX["latex"]
    Q1 -->|ブラウザの操作・HTML の PDF 化| IMG_BROWSER["browser"]
```

| イメージ | ベース | 主要ツール | 典型的な用途 |
|---------|--------|-----------|-------------|
| `base` | Ubuntu 26.04 | Docker CLI、Python 3、AWS CLI、gcloud、Node.js（LTS）、AI CLI | 派生イメージの土台 |
| `general` | base | base のまま（道具を足さない） | Webアプリ、インフラ管理 |
| `go` | base | Go開発環境 | APIサーバー、CLIツール |
| `php` | base | PHP 8.5、Composer | Laravel、WordPress |
| `latex` | base | LaTeX | 論文、技術文書、レポート |
| `browser` | base | Playwright の Chromium、追加の太さのフォント | ブラウザの操作、HTML の PDF・スクリーンショット |
| `snapshot` | Ubuntu 26.04 | zstd | スナップショットの取得・復元 |

どの派生イメージも base を継ぐため、AWS CLI・gcloud・AI CLI はどれを選んでも使えます。
terraform はどの標準イメージにも入っていません（入れ方は
[コンテナ操作ガイド](../user/container-operations.md#ブラウザ追加の太さのフォントterraform-を使う)）。

### 4.2 標準イメージの使用

標準イメージを使用する場合は、`containers/` ディレクトリ内のDockerfileを参照します。

```yaml
build:
  context: ${DEVBASE_ROOT}/containers/general/
  dockerfile: Dockerfile
```

### 4.3 カスタムDockerfileの配置

プロジェクト固有の追加パッケージが必要な場合は、カスタムDockerfileを作成し、`dockerfile` フィールドで指定します。

```yaml
build:
  context: ${DEVBASE_ROOT}/containers/general/
  dockerfile: ${DEVBASE_ROOT}/plugins/my-plugin/docker/Dockerfile.custom
```

---

## 5. スケーリング対応

### 5.1 CONTAINER_INDEX 変数

devbaseはスケーリング時にコンテナごとに `CONTAINER_INDEX`（1始まり）を割り当てます。
`${CONTAINER_INDEX:-1}` のようにデフォルト値 `1` を指定すれば、スケーリングしない場合でも安全に動作します。

### 5.2 ポートバインドの注意

ホストポートをバインドする場合、スケーリング時にポート重複が発生します。
`CONTAINER_INDEX` を使ってポート番号をずらしてください。

```yaml
# NG: スケーリング時にポート重複
ports:
  - "3000:3000"

# OK: CONTAINER_INDEXでポートをオフセット
ports:
  - "${CONTAINER_INDEX:-1}3000:3000"
```

例: `CONTAINER_INDEX=1` の場合は `13000:3000`、`CONTAINER_INDEX=2` の場合は `23000:3000`

### 5.3 コンテナ数（scale）の設定

`project.yml` の `scale` を設定すると、`devbase up` 実行時に `.docker-compose.scale.yml` が自動生成され、指定された数のコンテナが起動します（既定: 2）。詳細は [project.yml リファレンス](../user/project-yml.md) を参照してください。

---

## 6. テンプレート例

### 6.1 基本的なWebアプリ構成

Node.js / Python などの汎用的なWebアプリケーション向け構成です。

```yaml
services:

  dev:
    image: my-webapp:latest
    build:
      context: ${DEVBASE_ROOT}/containers/general/
      dockerfile: Dockerfile
    volumes:
      - /var/run/docker.sock:/var/run/docker.sock
    env_file:
      - ${DEVBASE_ROOT}/.env
      - env
      - .env
    group_add: ["${DOCKER_GID}"]
    command: tail -f /dev/null
    working_dir: /work
    networks:
      - devbase_net

networks:
  devbase_net:
    external: true
```

対応する `project.yml`:

```yaml
version: 1
scale: 1
repos:
  - owner: your-org
    repo: my-webapp
```

`env` にはコンテナへ渡す環境変数だけを書きます（無くてもファイル自体は残します。`env_file` が参照するため）。

### 6.2 データベースを含む構成

基本構成に `db` サービスを追加し、`depends_on` で依存関係を定義します。

```yaml
services:

  dev:
    image: my-app:latest
    build:
      context: ${DEVBASE_ROOT}/containers/general/
      dockerfile: Dockerfile
    volumes:
      - /var/run/docker.sock:/var/run/docker.sock
    env_file:
      - ${DEVBASE_ROOT}/.env
      - env
      - .env
    group_add: ["${DOCKER_GID}"]
    command: tail -f /dev/null
    working_dir: /work
    depends_on:
      - db
    networks:
      - devbase_net

  db:
    image: postgres:16
    environment:
      POSTGRES_USER: devuser
      POSTGRES_PASSWORD: devpass
      POSTGRES_DB: myapp_dev
    volumes:
      - ${COMPOSE_PROJECT_NAME}_pgdata:/var/lib/postgresql/data
    networks:
      - devbase_net

networks:
  devbase_net:
    external: true
```

> **注意:** DB認証情報は本番では `.env`（gitignore対象）に外部化してください。

### 6.3 他のコンテナイメージを使う場合

基本構成の `build.context` を変更するだけで対応できます。

```yaml
# Go言語プロジェクトの場合
build:
  context: ${DEVBASE_ROOT}/containers/go/

# PHP/Laravelプロジェクトの場合
build:
  context: ${DEVBASE_ROOT}/containers/php/
```

---

## 7. チェックリスト

compose.yml を作成・レビューする際に確認すべき項目です。

| # | チェック項目 | 確認 |
|---|------------|------|
| 1 | `build.context` が `${DEVBASE_ROOT}` ベースか | |
| 2 | `env_file` が3段階で正しい順序か | |
| 3 | `networks` に `devbase_net: external: true` があるか | |
| 4 | Docker Socketマウント + `group_add` が設定されているか | |
| 5 | ホストポートバインド時に `CONTAINER_INDEX` を考慮しているか | |
| 6 | 機密情報が `compose.yml` にハードコードされていないか | |
| 7 | ボリューム名が命名規則に従っているか | |
| 8 | `working_dir` が `/work` に設定されているか | |

---

## 8. dev サービスの security_opt

devbase は、生成物（`devbase up` と `devbase scale` が `compose.yml` から作る `.docker-compose.scale.yml`）の
dev のインスタンス（`dev-1`〜`dev-N`）の `security_opt` へ、次の 2 つを足します（#534）。

```yaml
security_opt:
  - seccomp=unconfined
  - apparmor=unconfined
```

Docker の既定の seccomp と AppArmor は、コンテナの中で user namespace を作る操作と、その中の `mount` を止めます。
2 つを外すと、codex のサンドボックス（bubblewrap）など user namespace を作る道具が dev コンテナの中で動きます。
**dev のインスタンスでは、Docker の既定の seccomp と AppArmor の制限が無くなります。** コンテナの中のプロセスが呼べる
システムコールと作れるマウントが広がります。dev サービスに `extends` があるときは、devbase は足しません（8.1）。

ホストのカーネルが特権の無い user namespace を制限している（`kernel.apparmor_restrict_unprivileged_userns` が 1）ときは、
ホストの側の制限も外す必要があります。ホストの値は `devbase userns status` で確かめ、`devbase userns apply` で変えます
（[`devbase userns`](../user/cli-reference/01-toplevel.md#devbase-userns)）。

### 8.1 プロジェクトが書いた種類は足さない

`security_opt` の各項目の種類（最初の `=` より前の語。`=` が無ければ最初の `:` より前の語）を読み、dev サービスに
`seccomp` か `apparmor` の種類が書かれていれば、devbase はその種類を足しません。書かれた値はそのまま残ります。

| dev サービスの `security_opt` | 生成物の dev のインスタンス |
| --- | --- |
| 無し | `seccomp=unconfined`・`apparmor=unconfined` |
| `no-new-privileges:true` | `no-new-privileges:true`・`seccomp=unconfined`・`apparmor=unconfined` |
| `seccomp=/path/profile.json` | `seccomp=/path/profile.json`・`apparmor=unconfined` |
| `seccomp=unconfined`・`apparmor=unconfined` | 同じ 2 つ（そのままでよい） |
| リストでない形 | そのまま。devbase は警告を 1 行出し、何も足さない |

**dev サービスに `extends` があるときは、devbase はどちらの種類も足しません。** devbase は継承元の `security_opt` を
読みません。Compose は継承元の項目の後ろに dev サービスの項目を並べ、同じ種類は後の値が効きます（Compose v5.6.1 の
`docker compose config` で、並び方を確かめました）。そのため devbase が足すと、継承元で書いた制限が外れます。
dev サービスの `security_opt` に両方の種類が直接書かれていなければ、devbase は足さなかった値を警告で出します。

`extends` を使う dev サービスで user namespace が要り、2 つの制限を外してよいときは、dev サービスの `security_opt` に
`seccomp=unconfined` と `apparmor=unconfined` を直接書きます。継承元に同じ値があっても、Compose v5.6.1 の
`docker compose config` は重複をまとめ、検証を通します。直接書いた値は、継承元の同じ種類の値より後ろに並ぶので、
継承元の制限より優先されます。

dev 以外のサービス（db など）には足しません。dev 以外のサービスで user namespace が要るときは、そのサービスの
`security_opt` に自分で書きます。

### 8.2 devbase の追加を断る

Docker の既定の制限のままにしたいときは、dev サービスに Docker の既定の値を書きます。どちらの種類も書かれているので、
devbase は何も足しません。

```yaml
services:
  dev:
    security_opt:
      - seccomp=builtin
      - apparmor=docker-default
```

**この書き方は Compose v2.33 以降が要ります。** Compose v2.32 以前は `seccomp=builtin` を seccomp のプロファイルのファイルのパスとして読み、
`opening seccomp profile (builtin) failed` で dev コンテナを作れません（`docker compose config` は通るので、検証では気づけません）。
Compose v2.32.4 で失敗し、v2.33.1・v5.6.1 で受け付けることを、Docker 29.9.2 で確かめました。利用者の端末の Compose が古いおそれがあるときは、
追加を断る書き方を使わないでください。

### 8.3 効く時点

動いている dev コンテナは、`devbase up` で作り直すまで今の設定のままです。`devbase scale` は動いているコンテナを
作り直さず、足したインスタンスだけが新しい設定で立ちます。

---

## 関連ドキュメント

- [クイックスタート](quickstart.md) -- Plugin開発の始め方
- [plugin.yml リファレンス](plugin-yml-reference.md) -- plugin.yml の全フィールド仕様
