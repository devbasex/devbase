# base イメージ: Redmine の CLI を固定した版で入れ、ログインの設定を作り直しても残す（#566）

これまでの開発コンテナには Redmine の CLI（`redmine`）が無く、人と AI がコンテナの中で Redmine のチケットを読み書きできなかった。この設計では、base イメージに CLI を固定した版で入れる。配布物は、同じリリースの checksums と、承認のときに確かめて Dockerfile に固定した CPU ごとの sha256 の両方で確かめてから置く。あわせて、ホームの `~/.redmine-cli.yaml` をグループのボリュームのファイルへの symlink にし、新しい版を知らせる表示を環境変数で止める。資格情報の保存先と送り先、ログアウトの伝わり方、同時の書き換えの扱いは、この設計でも CLI の動作に任せ、devbase では扱わない（要求の対象範囲の「含まない」）。採らなかった入れ方と設定の置き方は「決定の記録」に、配布元と入れ方の候補の調査は末尾の「外部の調査」にある。

## 今の姿

何が起きたか・目的・受け入れ条件は要求仕様書（[requirements.md](./requirements.md)。要求の正）にある。この文書は「どう解くか」と「なぜその解き方か」だけを書く。

変更の位置は、base イメージを建てる段（Dockerfile）と、コンテナを起動するたびに走るリンクの段（entrypoint）の 2 か所である。

```mermaid
graph LR
    subgraph ビルド["base を建てる（containers/base/Dockerfile）"]
        B1[apt・npm の道具] --> B2[bao を検証して置く]
        B2 --> B3[確認の RUN]
        B2 -.この設計で足す.-> R1[redmine を検証して置く]
    end
    subgraph 起動["コンテナの起動（containers/base/entrypoint.sh）"]
        L1[ホームのエントリを<br/>2 つのボリュームへ張る]
        L1 -.この設計で足す.-> R2[~/.redmine-cli.yaml を<br/>グループのボリュームへ張る]
    end
    ビルド --> 起動
```

設計に要る今の構造は次のとおりである。

| 箇所 | 今の構造 |
| --- | --- |
| 単体のバイナリの入れ方 | OpenBao の CLI（`bao`）が先例である。`ARG BAO_VERSION` の 1 か所で版を固定し、`dpkg --print-architecture` で amd64・arm64 を選ぶ。同じリリースの checksums から対象の行を取り出す命令を独立させ、`sha256sum -c` が通ってから `tar -xzf` で `/usr/local/bin` へ `bao` だけを展開し、取得物を消す（`containers/base/Dockerfile:176-196`）。文言は `tests/containers/test_base_dockerfile_bao.py` が固定している |
| ホームのエントリの永続化 | entrypoint のリンクの段が、一覧 `DEVBASE_GROUP_SETTINGS` のエントリをグループのボリューム（`/persistent/group`）へ symlink で張る（`containers/base/entrypoint.sh:203-213`・`527-528`）。リンクを張る関数 `devbase_link_setting` は、リンクの先に実体が無ければプレースホルダの作成 `devbase_ensure_entry` を呼んで作る。ホームに通常のファイルやディレクトリがあれば、`rm -rf` で消してからリンクを張る（`containers/base/entrypoint.sh:372-401`） |
| プレースホルダの中身 | 一覧 `DEVBASE_FILE_ENTRIES` に載ったエントリはファイル、載っていないエントリはディレクトリとして作る。ファイルは `devbase_create_entry` が排他で作り、作れたプロセスだけが中身を書く。一覧 `DEVBASE_JSON_FILE_ENTRIES` に載ったファイルには `{}` を書き、ほかのファイルは空のまま置く（`containers/base/entrypoint.sh:237-351`） |
| 環境変数の既定 | base の Dockerfile の `ENV` が、`docker exec` の非対話の処理を含むすべての起動に届く（例: `PLAYWRIGHT_BROWSERS_PATH`、`containers/base/Dockerfile:111-113`） |

## 文脈と制約

- base に道具を足すことと、その版を決めることは、人の承認が要る操作である（`.ndf/mvv.md` の P1）。承認の状態は次のとおりで、版と固定する値はまだ承認されていない
  - 承認済み: `redmine` を base に入れること（利用者が 2026-12-11 の要求の段で決めた。要求の前提 3）
  - 設計承認ゲートで人が確かめる: 入れる版 v2.20.3（要求の前提 1）と、CPU ごとに固定する sha256（決定 1。「人へ残す判断」）
- CPU の選択と検証後の展開は `bao` に倣う。Redmine の版と CPU 別の sha256 は RUN 内で固定し、`ARG` にしない（要求の「前提とする取り決め」・条件 3・条件 13、決定 1）
- 秘密の扱いは CLI に任せる（ai-plugins の MVV の Value 12）。devbase は、CLI が設定ファイルを読み書きする場所をグループのボリュームに用意するだけである。資格情報の保存先（設定ファイルかキーリングか）・送り先・ログアウト・同時の書き換えの扱いには手を入れない
- 設定ファイルに平文で入りうる秘密は、API キー、Basic 認証のパスワード、カスタム HTTP ヘッダーの値、MCP サーバの認証トークンである。キーリングを使うと API キー・パスワード・MCP サーバの認証トークンはキーリングに入るが、カスタム HTTP ヘッダーの値は設定ファイルに残る（LIB1 の設定ガイドの「System keyring」「Custom HTTP headers」）。以下、これらをまとめて「設定ファイルに保存した秘密」と書く
- CLI が読む設定ファイルの既定の場所は `~/.redmine-cli.yaml` である（LIB1 の `DefaultConfigPath`）。`--config` で別のファイルを指定でき、`redmine auth login` もそのファイルに書く（LIB1 の `root.go`）。この設計でグループのボリュームへ張るのは既定のパスだけで、`--config` で指定した別のファイルは永続化しない。設定ファイルが symlink のとき、リンクの先を解いて、同じディレクトリに作った一時ファイルを rename で置き換える。リンクは残り、置いたファイルの権限は 0600 になる（LIB1 の `write.go`）
- CLI は設定ファイルが空のとき、古い形式の設定として読み、空のサーバの `default` プロファイルを作って書き戻す。最上位に `profiles` があれば、その中身をプロファイルとして読む（LIB1 の `LoadProfiles`）
- 配布元の v2.20.3 のリリースは、GitHub の API で `immutable: false` である。同じ版のリリースの配布物と checksums は、配布元が後から差し替えられる
- 非対話のセッションでは base を建てられない（`AGENTS.md` の落とし穴。macOS の Docker Desktop のキーチェーン）。実際のビルドの確認は要求の「検証手段」の手動確認で行う

## 解き方の全体像

```mermaid
graph TD
    subgraph イメージ["base イメージ（派生イメージも継ぐ）"]
        V[RUN の中に固定した版と<br/>CPU ごとの sha256<br/>（ビルド引数では変わらない）] --> D[CPU に合う tar.gz と<br/>checksums を取得]
        D --> C{checksums の行と<br/>固定した sha256 の両方に<br/>一致するか}
        C -->|一致| X["/usr/local/bin/redmine に置き<br/>取得物を消す"]
        C -->|行が無い・不一致| S[ビルドが止まる]
        E[ENV REDMINE_NO_UPDATE_CHECK=1]
    end
    subgraph コンテナ["base から作ったコンテナ"]
        H["~/.redmine-cli.yaml（symlink）"] --> G["/persistent/group/.redmine-cli.yaml<br/>初回は profiles: {} を置く"]
        K["ホームに、devbase が張る symlink ではないもの<br/>（通常のファイル・別の場所を指す symlink・<br/>ディレクトリなど）がある"] -->|張らずに残す・ログに 1 行| K
    end
    X --> コンテナ
```

この設計では、次のように解く。

- base の Dockerfile に、`redmine` を入れる RUN を `bao` の直後に足す。CPU の選択・検証・展開は `bao` と同じ形で書き、検証には承認のときに確かめた CPU ごとの sha256 との照合を加える。版と sha256 は `bao` と違って `ARG` にせず、RUN の中に書いて、ビルド引数で変えられないようにする。派生イメージは base を継ぐので、同じ版の `redmine` がどのイメージにも入る（決定 1）
- entrypoint のリンクの段が、`~/.redmine-cli.yaml` をグループのボリュームのファイルへ張る。実体が無ければ、今のプレースホルダの作り方で `profiles: {}` を書いたファイルを置く。ホームに同じ名前のエントリがあり、それがグループのボリュームのファイルを直接指す symlink（devbase が張るリンク）でなければ、通常のファイル・別の場所を指す symlink・ディレクトリなど種類を問わず残す。リンクは張らず、起動のログに 1 行出す（決定 2）
- `ENV REDMINE_NO_UPDATE_CHECK=1` で新しい版を知らせる表示を止める（決定 3）
- この設計でも、資格情報はイメージに入れない。設定ファイルはコンテナの起動のときにボリュームの上に作られ、イメージの層には入らない

## ドメインモデル

### コンテキスト

| コンテキスト | 何の語が 1 つの意味に決まるか |
| --- | --- |
| base イメージの中身 | 「入れる版」「配布物」「checksums のファイル」「固定した sha256」。base の Dockerfile が持つ道具とその版 |
| コンテナのホームの永続化 | 「グループのボリューム」「プレースホルダ」「リンクの段」。どのホームのエントリをどのボリュームへ張るか |

base イメージの中身が上流、ホームの永続化が下流である。下流は、イメージに入った道具が書く設定の置き場を用意する。2 つは entrypoint がイメージに焼き込まれることでつながる。そのため、どちらの変更も base を建て直すまで反映されない。

### 集約

| 集約 | オーナー（書き換えてよいもの） | 根 | エンティティ | 値オブジェクト |
| --- | --- | --- | --- | --- |
| base に入れる道具 | base の Dockerfile | `redmine` を入れる RUN | 置いた `/usr/local/bin/redmine` | 入れる版・CPU の名前・CPU ごとの sha256 |
| グループのボリュームへ張るエントリ | entrypoint のリンクの段 | 一覧 `DEVBASE_GROUP_SETTINGS` | ホームの symlink と、グループのボリュームの実体 | プレースホルダの中身 `profiles: {}` |

グループのボリュームの `.redmine-cli.yaml` の中身（プロファイル・サーバの URL・資格情報）は CLI が持ち、devbase の集約には入れない。

### 不変条件

| # | 集約 | 条件 | 破れたときの扱い |
| --- | --- | --- | --- |
| I1 | base に入れる道具 | 入れる版の数字は、Dockerfile の `redmine` を入れる RUN の中の変数 `REDMINE_CLI_VERSION` への代入の 1 か所にだけ書かれ、リリースの URL と checksums のファイルの名前はその値を参照する。版と sha256 は `ARG` にしない。配布物の tar.gz の名前（`redmine-cli-linux-${arch}.tar.gz`）には版が入らない | テストが落ちる |
| I2 | base に入れる道具 | checksums の対象の行が取れて sha256 が一致し、さらに Dockerfile に固定した、その CPU の sha256 とも一致してからでないと展開しない | ビルドが止まる。テストは命令の順序で落ちる |
| I3 | グループのボリュームへ張るエントリ | devbase が張るホームの `~/.redmine-cli.yaml` のリンクは、グループのボリュームの `.redmine-cli.yaml` を指す。利用者がホームに置いた、別の場所を指すリンクは残すので、I3 の対象に含めない（I4）。devbase が新しく作る実体は、グループのボリュームにだけ置き、共通のボリュームには作らない。グループのボリュームの `.redmine-cli.yaml` が既に symlink のときは、devbase はそのリンクをそのまま使う。そのリンクの先がグループのボリュームの外でも、I3 には反しない（決定 2 の代償。要求の非機能の条件のセキュリティに書いた例外）。devbase が張ったホームのリンクについて確かめるのは、リンクが直接指すパスである | テストが落ちる |
| I4 | グループのボリュームへ張るエントリ | リンクの段がホームを確かめた時点（`devbase_home_entry_is_kept` を呼んだ時点）でホームにある `~/.redmine-cli.yaml` のうち、グループのボリュームの `.redmine-cli.yaml` を直接指す symlink でないもの（通常のファイル・別の場所を指す symlink・ディレクトリなど）を、リンクの段は消さない。確かめた時点で無ければ、リンクの段が張る。グループのボリュームの `.redmine-cli.yaml` を直接指す symlink なら、`devbase_link_setting` が正しいリンクとみなしてそのまま使う。確かめた後にほかのプロセスが作ったファイルは、この条件では守らない（決定 2 の代償。競合を防ぐ仕組みは実装しない） | テストが落ちる |

### ドメインイベント

要求仕様のイベントの番号を引き継ぐ。この設計で受け手が決まるものだけを書く。

| # | イベント | 発生元 | 受け手 |
| --- | --- | --- | --- |
| E1 | 配布物と checksums のファイルを取得した | base の Dockerfile の RUN | 同じ RUN の検証（E2） |
| E2 | 取得した配布物の sha256 を確かめた | 同じ RUN の `sha256sum -c`（checksums の行と、固定した sha256 の 2 回） | 同じ RUN の展開（E3）。失敗すれば `set -e` でビルドが止まる |
| E3 | `redmine` を `/usr/local/bin` へ展開し、取得物を消した | 同じ RUN | 確認の `redmine --version`、派生イメージのビルド（E4） |
| E5 | 利用者が `redmine auth login` で設定ファイルを置いた | CLI | グループのボリュームの実体（CLI が symlink の先を rename で置き換える） |
| E6 | コンテナを作り直した | `devbase up` など | entrypoint のリンクの段。既にある実体を消さずにリンクだけを張り直す |

## 非機能の実現方式

| 大項目 | 要求の条件 | 実現方式 | 確かめ方 |
| --- | --- | --- | --- |
| セキュリティ | 取得した配布物は、配布元が同じリリースに置いた checksums で確かめたものだけを置く（条件 5） | 対象の行を `grep " ${tar}\$"` の独立した命令で取り出す。行末で合わせるのは、同じ名前で始まる `.sbom.json` の行を拾わないためである。取れた行を `sha256sum -c -` に渡し、通ってから展開する | Dockerfile の文言のテスト。手動確認で base を建てる |
| セキュリティ | 配布元がリリースを差し替えても、ビルドの引数を渡されても、承認した配布物だけを置く（条件 13） | RUN の中に版と CPU ごとの sha256 をシェルの変数として固定し（`ARG` にしない）、checksums の照合の後に、`"${固定した値}  ${tar}"` を `sha256sum -c -` に渡す（決定 1） | Dockerfile の文言のテスト（`ARG REDMINE_CLI_` が無いこと） |
| セキュリティ | 資格情報をイメージに入れない（条件 7） | Dockerfile は設定ファイルを作らない。設定ファイルは entrypoint が起動のときにボリュームの上に作る | Dockerfile に `.redmine-cli.yaml` と `REDMINE_API_KEY`・`REDMINE_SERVER` が出ないことのテスト |
| セキュリティ | 資格情報の設定ファイルをグループの外へ共有しない（条件 8）。グループのボリュームの `.redmine-cli.yaml` か、ホームの `~/.redmine-cli.yaml` が人の置いた symlink のときは、その先に限って例外とする（要求の非機能の条件） | `.redmine-cli.yaml` を `DEVBASE_GROUP_SETTINGS` にだけ載せ、`DEVBASE_SHARED_SETTINGS` には載せない。人の置いた symlink はそのまま使う（I3・I4） | リンクの段のテストで、ホームのリンクが直接指すパス（`os.readlink` の値）がグループのボリュームの `.redmine-cli.yaml` で、共通のボリュームに実体が無いことを見る |
| システム環境 | amd64・arm64 の両方で建つ（条件 4） | `dpkg --print-architecture` の値を配布物の名前の CPU の部分にそのまま使い、それ以外の値では対応していないことを出して `exit 1` する | Dockerfile の文言のテスト。手動確認で amd64 と arm64 の端末で建てる |
| システム環境 | base の展開後の大きさの増分は、`redmine` の 1 ファイル分に収まる（要求の非機能の条件） | 取得・検証・展開・取得物の削除を 1 つの RUN に収め、既にある `/usr/local/bin` へ `redmine` だけを展開する（補完の `completions/` は取り出さない） | 手動確認で、`/tmp` に取得物が無いことと、展開後の大きさの増分を建てる前と比べる |

## 決定の記録

### 決定 1: 版をそろえて検証してから置くため、配布元のリリースの tar.gz を `bao` に近い形で入れ、版と CPU ごとの sha256 をビルド引数で変えられない形で固定する

- 質問: `redmine` をどの経路で base に入れ、取得した配布物をどう確かめるか
- 選んだ案: `bao` の RUN の直後に RUN を 1 つ足す。版と CPU ごとの sha256 は `ARG` にせず、RUN の先頭でシェルの変数に代入する
  - `REDMINE_CLI_VERSION=2.20.3`
  - `REDMINE_CLI_SHA256_AMD64=fff2e601ab37953ce0a3e195b188c157bd83b39e28d80fbd79dd8df6d9ed5c22`
  - `REDMINE_CLI_SHA256_ARM64=e026194ca43c506304d8731085461278897460e74c0ae9a0dfcac02ab155d31c`

  RUN は次の順に進む。

  1. CPU に合わせて、配布物の名前 `redmine-cli-linux-${arch}.tar.gz` と固定した sha256 を選ぶ
  2. 配布物と checksums `redmine-cli_${REDMINE_CLI_VERSION}_checksums.txt` を、同じリリースから取る。リリースの URL は `https://github.com/aarondpn/redmine-cli/releases/download/v${REDMINE_CLI_VERSION}` である
  3. checksums から対象の行を取り出し、`sha256sum -c` で確かめる
  4. 固定した sha256 と配布物の名前を並べた行を `sha256sum -c` に渡し、もう一度確かめる
  5. `tar -xzf <tar.gz> --no-same-owner -C /usr/local/bin redmine` で本体だけを置く
  6. 取得物を消し、`redmine --version` で確かめる
- 理由: 配布元は Linux の amd64・arm64 向けの tar.gz と checksums を毎リリースに置いている（LIB1）。リポジトリに同じ形の先例（`bao`）とテストがあり、検証の前に展開しない形をそのまま使える。ただし v2.20.3 のリリースは差し替えができる（`immutable: false`）。同じリリースの checksums だけで確かめると、配布物と checksums がそろって差し替えられたとき、同じ版の指定で別の配布物を受け入れる。承認のときに確かめた sha256 を版と一緒に固定すれば、同じ devbase のコミットからは同じ本体しか入らない。固定した値の照合は checksums の照合と同じ RUN の中で済む
- 理由（`ARG` にしない）: `ARG` の既定値は `docker build --build-arg` で上書きできる（[Dockerfile の ARG の仕様](https://docs.docker.com/reference/dockerfile/#arg)）。上書きした値は、そのまま検証の基準値になる。版と sha256 の両方を上書きすれば、承認していない配布物が検証を通る。RUN の中で代入したシェルの変数は、ビルド引数では変わらない
- 理由（`--no-same-owner`）: tar.gz の中のファイルの所有者は `runner` で、root で展開すると所有者の番号がそのまま残る
- 採らなかった案: 配布元のインストールスクリプトをパイプで実行する（LIB2。`~/.local/bin` に置く形で、版の固定と sha256 の検証を Dockerfile の側で縛れない）
- 採らなかった案: `go install` で手元で建てる（LIB3。base に Go のツールチェーンが無く、建てるために入れると base の大きさが非機能の条件の上限を超える）
- 採らなかった案: GitHub のアーティファクトの証明（STD1）を `gh attestation verify` で確かめる。ビルドの中で GitHub の API に認証して問い合わせる必要があるが、`devbase build` に認証情報を渡す経路が無い
- 採らなかった案: checksums の照合だけにする（`bao` と同じ）。上のとおり、差し替えられたリリースを検出できない
- 採らなかった案: 版と sha256 を `bao` と同じく `ARG` の既定値にする。上のとおり、ビルド引数で検証の基準値ごと変えられる
- 代償: 版を上げるたびに、P1 の承認を経て、RUN の中の版と 2 つの sha256 の値とテストの期待値を一緒に直す。`bao` と書き方がそろわない。配布元がリリースを差し替えると、同じ版のままビルドが止まる。そのときは、差し替えの理由を確かめてから、P1 の承認を経て値を直す
- 作り方: ライブラリやサービスを使う
- 比べた候補: LIB1 / LIB2 / LIB3 / STD1
- 根拠: Value 1（MVV バージョン 1）

### 決定 2: ログインの設定を作り直しても残すため、`~/.redmine-cli.yaml` をグループのボリュームのファイルへ張り、ホームに利用者が置いたものがあれば張らずに残す

- 質問: 設定ファイルをどこに永続化し、リンクの先に何を置き、ホームに既にファイルがあるときどうするか
- 選んだ案: リンクの段の今の仕組みに、エントリを 1 つ足す
  1. `.redmine-cli.yaml` を一覧 `DEVBASE_GROUP_SETTINGS` と `DEVBASE_FILE_ENTRIES` に足す
  2. 実体が無いときのプレースホルダの中身は `profiles: {}` と改行にする。今の `DEVBASE_JSON_FILE_ENTRIES` と同じく、`devbase_create_entry` でファイルを作れたプロセスだけが中身を書く。この中身を持つエントリの一覧 `DEVBASE_REDMINE_CONFIG_ENTRIES`（要素は `.redmine-cli.yaml` だけ）を足す。`devbase_ensure_entry` の中身を書く分岐に、この一覧の分岐を並べる
  3. `devbase_link_setting` を呼ぶ前に、ホームの `~/.redmine-cli.yaml` を確かめる。`devbase_link_setting` に渡してよいのは、無いときと、グループのボリュームの `.redmine-cli.yaml` を直接指すリンク（devbase が張るリンク）のときだけである。devbase が張ったリンクか利用者が置いたリンクかは、`readlink` の値が `/persistent/group/.redmine-cli.yaml` と一致するかで区別する（判定は今の `devbase_link_is_set` を使う）。それ以外のもの（通常のファイル・別の場所を指す symlink・ディレクトリ・FIFO など。symlink は、リンクの先が無くても数える）があれば、リンクを張らず、そのものにも触らない。代わりに `  ~/.redmine-cli.yaml は既にホームにあるため（種類: <ファイル・別の場所を指すリンク・ディレクトリなど>）、グループのボリュームへ張らずに残す` の 1 行を起動のログに出して、次のエントリへ進む
- 理由: CLI は設定ファイルの場所を変える環境変数を持たず、`--config` を指定しなければホームの `~/.redmine-cli.yaml` を読む。この設計が永続化するのは、この既定のパスだけである。CLI は symlink の先を解いて rename で置き換える。そのため、リンクの段の今の仕組みにエントリを 1 つ足すだけで、CLI の読み書きがグループのボリュームの実体に届く
- 理由（`profiles: {}`）: 空のファイルを置くと、CLI は古い形式として読み、空のサーバの `default` プロファイルを作って書き戻す。その結果、`redmine auth list` に使えないプロファイルが残る。`profiles: {}` なら、CLI はファイルが無いときと同じく「プロファイルが 0 件」と読む。中身を書く仕組みは `{}` を書く今のエントリと同じで、新しい作り方は足さない
- 理由（ホームのファイルを残す）: 今の `devbase_link_setting` は、ホームにある通常のファイルもディレクトリも `rm -rf` で消してからリンクを張る。作り直していないコンテナのホームに、手で入れた CLI の設定ファイルがあると、その資格情報を利用者に断らずに消す。同じ名前のディレクトリがあれば中身ごと消す。そのため、これらはすべて残す。消さずに残し、ログで知らせれば、利用者はそのファイルを使い続けるか、消して張らせるかを自分で選べる。グループのボリュームへ写す取り込みは、資格情報の扱いを devbase に持ち込むので行わない（要求の対象範囲の「含まない」）
- 理由（利用者が置いたリンクを残す）: 今の `devbase_link_setting` は、指定した先と異なるリンクも消して張り直す。利用者が `~/.redmine-cli.yaml` を別の保存先へリンクしていると、コンテナの再起動だけで CLI の読む設定がグループのボリュームのものに切り替わる。そこに別のプロファイルがあれば、利用者は気づかないまま、別の接続先とアカウントでチケットを読み書きする。このエントリは新しく足すもので、devbase が張るリンクの先は `/persistent/group/.redmine-cli.yaml` の 1 つだけである。そのため、別の場所を指すリンクは利用者が置いたものとみなせる。グループのボリュームの設定へ切り替えたい利用者は、ホームのリンクを消してコンテナを再起動する
- 採らなかった案: 空のファイルのままにする（上のとおり、使えない `default` プロファイルが残る）
- 採らなかった案: ホームのファイルを別の名前で退避してからリンクを張る。退避名の重なりや退避できないときの扱いが要り、devbase が資格情報のファイルを動かすことになる
- 採らなかった案: ホームのファイルをグループのボリュームへ写す。同じグループのほかのコンテナへ資格情報を広げるかを devbase が決めることになる
- 代償: CLI は最後のプロファイルを消すと、設定ファイルのパスそのものを消す（LIB1 の `DeleteProfile`）。消えるのはホームのリンクだけで、グループのボリュームの実体にはログアウトした資格情報が残る。この後のログインは、ホームの通常のファイルに入る。作り直すとそのファイルは消え、実体の資格情報が再び使われる。ログアウトの伝わり方は CLI の動作に任せる範囲（要求の対象範囲の「含まない」）なので、この経路は変えずに人へ残す判断に載せる。ホームに通常のファイルや別の場所を指すリンクの `~/.redmine-cli.yaml` を持つコンテナでは、それを消すまでグループのボリュームの設定を使わない。そのファイルやリンクは、同じコンテナを再起動してもリンクの段が残す。コンテナを作り直すと新しいホームになるため、古いホームのファイルもリンクも引き継がれない。作り直した後も別の保存先を使う利用者は、リンクを自分で置き直す。一覧が 1 つ増える
  - リンクの段の今の仕組みをそのまま使うため、次の 3 つの危険も変えずに残す（要求の対象範囲の「含まない」）。どれも「人へ残す判断」の表に載せて既存の設計承認ゲートで承認を求め、承認を得るまで実装へ進まない。3 つとも秘密に触れる操作（NDF の共通原則の C1）に当たり、1 つ目の設定の削除と 2 つ目の設定の上書きは、戻せない操作（同 C4）にも当たるためである。それぞれの当たる理由は「人へ残す判断」の表に書いた
    - ホームの確認（`devbase_home_entry_is_kept`）が張ってよいと決めてから `devbase_link_setting` が張るまでの間に、別のプロセス（同じコンテナで打った `redmine auth login` など）がホームに通常のファイルを作ることがある。`devbase_link_setting` はそのファイルを `rm -rf` で消す。中に資格情報があれば、消えた設定は戻せない。この設計が守るのは、ホームを確かめた時点で既にあるものだけである（I4）。確かめた後に現れたファイルの削除を防ぐ仕組みは実装しない
    - 実体を初めて作るとき、`devbase_create_entry` が空のファイルを作ってから `profiles: {}` を書くまでの間、グループのボリュームに空のファイルが見える。その間に同じグループの別のコンテナで `redmine auth login` が設定を書くと、後から書く `profiles: {}` がそのログインの設定を上書きする
    - グループのボリュームの `.redmine-cli.yaml` が人の置いた symlink のとき、リンクの段は実体があるとみなして、ホームからそのまま張る。CLI はリンクの先を解いて書くので、設定ファイルに保存した秘密はリンクの先に置かれる。リンクの先がグループのボリュームの外なら、秘密もその外に保存される
  - CLI が資格情報を送る先の扱いも変えない。プロファイルに保存した資格情報は、`--server` か `REDMINE_SERVER` で接続先を別のオリジンへ上書きしても、上書き先へ送られる。CLI は送る前に警告を出すが、止めない。チケットを読むだけの操作でも同じで、プロファイルに保存したカスタム HTTP ヘッダーも送られる（LIB1 の設定ガイドの「Server overrides and stored credentials」）。この設計により、資格情報は作り直した後も同じグループのコンテナに残るので、この経路で送られうる期間とコンテナの範囲が広がる。秘密に触れる操作（C1）に当たるため、上の 3 つの危険と同じく既存の設計承認ゲートで人が承認し、承認を得るまで実装へ進まない
- 作り方: 自前で作る
- 比べた候補: LIB1
- 根拠: Value 2（MVV バージョン 1）
- 根拠: Value 3（MVV バージョン 1）

### 決定 3: 上げる手段の無い更新の案内を出さないため、base の `ENV` で `REDMINE_NO_UPDATE_CHECK=1` を設定する

- 質問: 新しい版を知らせる表示をどこで止めるか
- 選んだ案: base の Dockerfile で、`redmine` を入れる RUN より前に `ENV REDMINE_NO_UPDATE_CHECK=1` を置く
- 理由: `ENV` は対話のシェル・`docker exec` の非対話の処理・派生イメージのすべてに届く。CLI はこの値が `1` か `true` のとき起動のときの更新の確認を飛ばす（LIB1）。版は Dockerfile で固定し、`/usr/local/bin` は利用者が書けない。そのため、表示が勧める `redmine update` はコンテナでは使えない
- 採らなかった案: 作り直しても残るシェルの設定（`~/.shellrc.d`）で設定する（対話のシェルにしか届かず、`docker exec` で打つ処理には届かない）
- 採らなかった案: 止めずに残す。端末の画面で打つたびに、従えない案内が出る
- 代償: 配布元が新しい版を出しても、コンテナの中では気づけない。新しい版に気づいて上げることは、base を保守する側が受け持つ
- 根拠: Value 1（MVV バージョン 1）

## 影響と危険

- **働く範囲**: このリポジトリの base イメージと entrypoint。base を建て直し、派生イメージを使う場合はそれも建て直し、その後にコンテナを作り直した利用者のコンテナで働く。php などの派生イメージは、base を建て直しただけでは更新されない。建て直さない利用者の使い方は変わらない
- **プロジェクトごとに違うもの**: 無い。Redmine のサーバと API キーはイメージにも devbase の設定にも置かない。利用者は `redmine auth login` で渡す
- **当たるモード**: `standard`

壊れうる箇所と扱い:

| 箇所 | 起きうること | 扱い |
| --- | --- | --- |
| `tests/containers/test_entrypoint_ai_settings.py` の、グループのエントリを並べるテスト | エントリを足すと、並びを固定しているテストが変わる | 同じ変更でテストの並びに `.redmine-cli.yaml` を足す |
| `tests/containers/test_base_dockerfile_bao.py` の「版の数字は 1 か所」のテスト | `2.6.\d+` の形だけを数えるので、`2.20.3` は当たらない | 変えない。`redmine` 用のテストは別のファイルに置く |
| 確定仕様 `docs/specifications/container-link-stage.md`・`docs/specifications/base-image-contents.md` | プレースホルダの中身、ホームのファイルを残す例外、base の道具の記述が、実装の後に古くなる | 実装の完了の後、確定仕様化で直す |
| グループのボリュームを控えるスナップショット | 設定ファイルに保存した秘密（「文脈と制約」）がアーカイブに入る | 今の `~/.claude` などの認証情報と同じ扱いで、この変更では除外しない。スナップショットから除外するかは、別の課題 #569 で決める（要求の対象範囲の「含まない」） |
| 並行する変更 | `CHANGELOG.md` の `[Unreleased]` でぶつかりやすい（`AGENTS.md`） | 両側の記入を残して解く |

## テスト設計

Dockerfile と entrypoint の振る舞いは、Docker を起動しないテストで縛る。実際のビルドとコンテナは、要求の「検証手段」の手動確認で見る。

| 受け入れ条件・不変条件 | どの振る舞いで縛るか | どう壊したら落ちるべきか |
| --- | --- | --- |
| 1 | 手動確認: base から作ったコンテナで `redmine --version` が 0 で終わり 2.20.3 を示す。Dockerfile の `redmine` を入れる RUN の最後に `redmine --version` がある | `redmine --version` を消すと文言のテストが落ちる |
| 2 | 手動確認: php から作ったコンテナで `redmine --version` が条件 1 と同じ版を示す | — （派生イメージの Dockerfile は変えない） |
| 3・I1 | Dockerfile の本文（コメントを除く）で、`redmine` を入れる RUN の中に `REDMINE_CLI_VERSION=2.20.3` の代入が 1 つあり、`2.20.3` がほかに出ない。`ARG REDMINE_CLI_` で始まる行が無い。リリースの URL と checksums のファイルの名前が `${REDMINE_CLI_VERSION}` を参照する。配布物の名前は `redmine-cli-linux-${…arch}.tar.gz` の形で、版を含まない | URL か checksums の名前に版の数字を直に書く・版か sha256 を `ARG` に戻すと落ちる |
| 4 | RUN が `dpkg --print-architecture` で amd64・arm64 を選び、それ以外で `exit 1` する | arm64 の分岐を消す・それ以外の分岐を消すと落ちる |
| 5・I2 | checksums の行を行末で合わせて取り出す命令が独立し、`set -eux` の下にある。`sha256sum -c` が `tar -xzf` より前にある。grep を sha256sum へ直にパイプしていない（パイプにすると、`pipefail` の無い `set -e` の下では grep の終了コードが捨てられる。`bao` のテストと同じ理由） | 検証を展開の後へ動かす・行末の `$` を外す・grep をパイプの先頭に置くと落ちる |
| 6 | RUN が `redmine` だけを展開し、取得した tar.gz と checksums を同じ RUN で消す。手動確認で `/tmp` に残っていない | 削除を消す・`tar` の対象から `redmine` を外して全部を展開すると落ちる |
| 7 | Dockerfile の本文に `.redmine-cli.yaml`・`REDMINE_API_KEY`・`REDMINE_SERVER` が出ない | Dockerfile で設定ファイルを作ると落ちる |
| 8・I3 | このテストが縛るのは、グループのボリュームに `.redmine-cli.yaml` が無い状態から devbase が実体を新しく作る場合である。グループのボリュームに既にある symlink を使い続ける場合は縛らない（I3）。リンクの段を一時のルートで走らせると、`~/.redmine-cli.yaml` がグループのボリュームのファイルを指す symlink になり（リンクが直接指すパスを `os.readlink` で見る）、共通のボリュームに実体が無い。実体はファイルで、中身は `profiles: {}` である | エントリを共通の一覧へ動かす・ファイルの一覧から外す（ディレクトリになる）・プレースホルダを空にすると落ちる |
| 8・I4 | このテストが縛るのは、リンクの段を走らせる前からホームにあるものだけである。ホームを確かめた後に現れたファイルの扱いは縛らない（I4）。一時のルートのホームに、走らせる前から通常のファイルの `.redmine-cli.yaml` を置いてリンクの段を走らせると、ホームのファイルが中身のまま残り、symlink にならず、グループのボリュームの実体にも写されない。ログに残したことを示す 1 行が出る。ホームに中にファイルを持つディレクトリの `.redmine-cli.yaml` を置いたときも、ディレクトリと中のファイルがそのまま残り、ログに 1 行出る。利用者が置いたリンクとして、ホームに別の保存先のファイルを指す symlink を置いたときは、`readlink` の値とリンクの先の中身が変わらず、ログに 1 行出る。グループのボリュームに別のプロファイルを書いた実体が先にある場合も、同じである。リンクの先が無い symlink も残る。そのリンクを消してもう一度走らせると、グループのボリュームのファイルを指す symlink になる。devbase が張ったリンク（グループのボリュームの `.redmine-cli.yaml` を直接指す symlink）のときは、そのまま使い、残したことを示す行は出ない | ホームのファイルかディレクトリを消す・グループのボリュームへ写す・ログを出さない・残す判定を通常のファイルだけに狭める・symlink なら指す先を見ずに張り直す・devbase が張ったリンクまで「残した」とログに出すと落ちる |
| 9 | 対象は、既定の設定ファイルの実際の保存先がグループのボリュームにある構成である。リンクの段を同じグループのボリュームで 2 回走らせ、間に実体へ書いた中身が 2 回目の後も残る。ホームの既存のファイルやリンクを残した構成では、その中身をグループのボリュームへ写さないことを条件 8・I4 のテストで縛る。手動確認は要求の検証手段のとおり、テスト用の Redmine とテスト専用の API キーで行う。設定ファイルに資格情報を保存してログインし（`REDMINE_NO_KEYRING=1`）、空のボリュームから始め、作り直しの前後で、認証したアカウントの ID が一致することを見る。作り直した後は、資格情報と接続先をフラグや環境変数で与えない（CLI が設定ファイルより優先するため）。`redmine config` の表示だけでは合格にしない（サーバへの認証を伴わない）。キーリングに保存した資格情報はボリュームに入らないので、永続化の対象にしない | 2 回目でプレースホルダを書き直すように壊すと落ちる |
| 10 | Dockerfile の本文に `ENV REDMINE_NO_UPDATE_CHECK=1` があり、`redmine` を入れる RUN より前にある | ENV を消す・値を `0` にすると落ちる |
| 11 | 手動確認: `docs/user/container-operations.md` の base の道具の説明に、`redmine` を base に入れる理由（NDF の工程が使い、版をそろえる・依存の無い単体のバイナリ）がある。同じ文書に、設定ファイルに保存した秘密（「文脈と制約」に挙げた 4 種類）がグループのボリュームのスナップショットのアーカイブに入ること、ホストでそのアーカイブを読める人は秘密を取り出せること、キーリングを使ってもカスタム HTTP ヘッダーの値は設定ファイルに残ることがある。同じ文書と `CHANGELOG.md` に、作り直しで失われる設定と、保存先の確かめ方がある | — |
| 12 | `env -u DEVBASE_ROOT uv run --locked pytest tests/ -q` が通る | 既存のテストを壊すと落ちる |
| 13・I2 | Dockerfile の本文の `redmine` を入れる RUN の中に、`REDMINE_CLI_SHA256_AMD64=fff2e601…5c22` と `REDMINE_CLI_SHA256_ARM64=e026194c…d31c` の代入が 1 つずつあり、値がほかに出ない。CPU の分岐で固定した値を選び、固定した値による `sha256sum -c` が `tar -xzf` より前にある | 固定した値の照合を消す・展開の後へ動かすと落ちる |

## どこを変えるか

詳細設計は、別ファイルにせずこのセクションに畳んだ。新設する関数は entrypoint の `devbase_home_entry_is_kept` の 1 つで、シグネチャを変える関数は無い。

| ファイル | 変える中身 | 決定 |
| --- | --- | --- |
| `containers/base/Dockerfile` | `bao` を入れる RUN の直後に、コメントと `ENV REDMINE_NO_UPDATE_CHECK=1` を置き、続けて `redmine` を入れる RUN を 1 つ足す。RUN は `set -eux` で始め、先頭でシェルの変数 `REDMINE_CLI_VERSION=2.20.3`・`REDMINE_CLI_SHA256_AMD64=…`・`REDMINE_CLI_SHA256_ARM64=…` に代入する（`ARG` にしない）。`dpkg --print-architecture` の `case` で `redmine_arch` と固定した sha256 の `redmine_sha` を選び、ほかの値では `Unsupported architecture for redmine-cli: <値>` を出して `exit 1` する。`/tmp` で、配布物 `redmine-cli-linux-${redmine_arch}.tar.gz` と checksums `redmine-cli_${REDMINE_CLI_VERSION}_checksums.txt` を `curl -fsSL` で取り、checksums は手元では `redmine-checksums.txt` の名前で置く。`redmine_sum="$(grep " ${redmine_tar}\$" redmine-checksums.txt)"` を独立した命令で取り、`echo "${redmine_sum}" \| sha256sum -c -`、続けて `echo "${redmine_sha}  ${redmine_tar}" \| sha256sum -c -` で確かめる。その後に `tar -xzf "${redmine_tar}" --no-same-owner -C /usr/local/bin redmine` で本体だけを置き、取得物を `rm -f` で消し、`redmine --version` で終える | 決定 1・決定 3 |
| `containers/base/entrypoint.sh` | 一覧を 3 つ直す。`DEVBASE_GROUP_SETTINGS` と `DEVBASE_FILE_ENTRIES` の末尾に `.redmine-cli.yaml` を足す。一覧 `DEVBASE_REDMINE_CONFIG_ENTRIES=(".redmine-cli.yaml")` を `DEVBASE_JSON_FILE_ENTRIES` の直後に新設し、プレースホルダの中身とホームのものを残す扱いの 2 つが、この一覧に載ったエントリに当たるとコメントに書く | 決定 2 |
| `containers/base/entrypoint.sh` の `devbase_home_entry_is_kept`（新設） | 入力: ホームのルート `<home_root>`・エントリの名前 `<entry>`・devbase が張るリンクの先 `<target_path>`。返り: `<home_root>/<entry>` があり（`[ -e ]` か `[ -L ]` が真）、かつ `devbase_link_is_set "<home_root>/<entry>" "<target_path>"` が偽のとき、起動のログ（標準出力）に `  ~/<entry> は既にホームにあるため（種類: <種類>）、グループのボリュームへ張らずに残す` の 1 行を出して 0 を返す。種類は、最初に `[ -L ]` を見て「別の場所を指すリンク」とし、続けて `[ -d ]` ならディレクトリ、`[ -f ]` ならファイル、どれでもなければ「ファイル・ディレクトリ以外」とする（`[ -d ]` と `[ -f ]` はリンクの先をたどるため、`[ -L ]` を先に見る）。無いとき・`<target_path>` を直接指す symlink のときは何も出さずに 1 を返す。異常系: 行うのはパスの種類の判定と 1 行の出力だけで、ホームのものを読まず、消さず、写さない。親のディレクトリが読めず判定が偽になったときは「無い」と同じく 1 を返し、その後の失敗の扱いは今の `devbase_link_setting` に任せる | 決定 2 |
| `containers/base/entrypoint.sh` の `devbase_ensure_entry`（責務を変える） | 変える前: 作れたプロセスだけが、`DEVBASE_JSON_FILE_ENTRIES` に載ったファイルに `{}` を書き、ほかのファイルは空のまま置く。変えた後: 同じ条件の分岐に、`DEVBASE_REDMINE_CONFIG_ENTRIES` に載ったファイルへ `printf 'profiles: {}\n'` で書く分岐を並べる。判定は `devbase_entry_name_in "$path" "${DEVBASE_REDMINE_CONFIG_ENTRIES[@]}"` を直に呼ぶ。既にある実体と、ほかのプロセスが作った実体には今のとおり触らない。失敗の扱い（終了コード 2 のときだけ偽を返す）は変えない | 決定 2 |
| `containers/base/entrypoint.sh` の `devbase_apply_ai_settings`（責務を変える） | 変える前: `DEVBASE_GROUP_SETTINGS` のすべてのエントリを `devbase_link_setting` に渡す。変えた後: グループのループで、`DEVBASE_REDMINE_CONFIG_ENTRIES` に載ったエントリについて `devbase_home_entry_is_kept "$home_root" "$entry" "$group_root/$entry"` が 0 を返したら、`devbase_link_setting` を呼ばずに次のエントリへ進む。ほかのエントリの扱い（ホームの通常のファイル・ディレクトリ・別の先を指すリンクを `rm -rf` してから張る）は変えない | 決定 2 |
| `tests/containers/test_base_dockerfile_redmine.py`（新設） | 「テスト設計」の 3〜7・10・13 を縛る。Dockerfile は `tests/containers/dockerfile_parse.py` の `parse`・`run_blocks` で読み、`REDMINE_CLI_VERSION=` を含む RUN を対象にする。命令の順序（checksums の照合 → 固定した値の照合 → `tar -xzf`）は文言の位置で比べる | 決定 1・決定 3 |
| `tests/containers/test_entrypoint_ai_settings.py` | グループのエントリを並べるテストに `.redmine-cli.yaml` を足す。「テスト設計」の 8・9 の振る舞い（リンクの先と中身 `profiles: {}`、共通のボリュームに実体が無いこと、ホームの通常のファイル・ディレクトリ・利用者が置いた別の場所を指すリンクが残りログに 1 行出ること、残ったリンクを消して走らせるとグループのボリュームへ張ること、devbase が張ったリンクはそのまま使い、残したことを示す行を出さないこと、2 回走らせても実体の中身が残ること）のテストを足す。今のテスト `test_existing_real_directory_in_home_is_replaced` は `.gemini` のままにし、ほかのエントリは消して張る振る舞いを縛り続ける | 決定 2 |
| `docs/user/container-operations.md` | 「AI 設定の永続化」のグループの表に `.redmine-cli.yaml` の行を足す。行には「既定の設定ファイルをグループのボリュームに保存します。キーリングに保存した API キーやパスワードは、このボリュームでは引き継がれません」と書く（要求の条件 9）。あわせて、ホームに同じ名前の通常のファイル・別の場所を指す symlink・ディレクトリなどがあれば張らずに残すこと、残したものはコンテナを作り直すと引き継がれないことを書く。別の場所を指す symlink からグループのボリュームの設定へ切り替える方法として、「`rm ~/.redmine-cli.yaml` でリンクを消し、コンテナを再起動します。リンクの先のファイルは消えません」と書く。通常のファイルを消すとその設定は失われるので、この案内はリンクの場合に限って書く。同じ行の近くに、「設定ファイルには、API キー、Basic 認証のパスワード、カスタム HTTP ヘッダーの値、MCP サーバの認証トークンが保存されます。これらはグループのボリュームのスナップショットのアーカイブにも入り、ホストでそのアーカイブを読める人は、グループのコンテナに入れなくても取り出せます。キーリングを使う場合も、カスタム HTTP ヘッダーの値は設定ファイルに残ります」と書く。「コンテナイメージ階層」の base の行に Redmine の CLI を足し、「Bash の静的検査（base 以降）」に並べて「Redmine の CLI（base 以降）」の小見出しを置き、base に入れる理由（NDF の工程が使い、版をそろえる・依存の無い単体のバイナリ）・固定した版・更新の案内を止めていることを書く。反映の手順は「base を建て直します。php などの派生イメージを使っている場合は、そのイメージも建て直します。その後、コンテナを作り直します」と書く（「影響と危険」の働く範囲）。反映の手順のうち、コンテナを作り直す段より前に、作り直す前の確認として「既に Redmine の CLI の設定を持っている場合は、作り直す前に、コンテナで `readlink -f ~/.redmine-cli.yaml` を打ち、設定の実際の保存先を確かめてください。`/persistent/group/.redmine-cli.yaml` と表示されれば、作り直した後も同じ設定を使えます。それ以外のパスが表示されたときは、作り直した後のコンテナに設定が引き継がれないことがあります。保存先がコンテナの中にしか無い場所（`/home/ubuntu/.redmine-cli.yaml` など）なら、接続先やプロファイルは作り直しで失われ、元に戻せません。引き継がれなかったときは、作り直した後に `redmine auth login` でログインし直してください」と書く。 | 決定 1・決定 2・決定 3 |
| `CHANGELOG.md` | `[Unreleased]` の `### Added` に、base に Redmine の CLI v2.20.3 を入れることを 1 項目で書く。設定の永続化は「既定の設定ファイルをグループのボリュームに保存します。キーリングに保存した API キーやパスワードは、このボリュームでは引き継がれません」と書く（要求の条件 9。キーリングの資格情報は永続化の対象外）。反映の手順より前に、既存のコンテナを再起動する場合と作り直す場合を分けて「ホームの `~/.redmine-cli.yaml` が通常のファイルか、別の保存先を指すリンクの場合、同じコンテナを再起動すればそのファイルやリンクが残り、そのまま使われます。そのコンテナを作り直すと、ホームにだけ保存した Redmine の設定と、ホームに置いたリンクは引き継がれません。グループのボリュームに保存した設定は、作り直した後も使えます。」と書く。作り直した後の初回の起動でも古いホームのファイルが使われると読まれないよう、この 3 文は反映の手順の後ろに置かない。3 文の直後、反映の手順より前に、作り直す前の確認として「既に Redmine の CLI の設定を持っている場合は、作り直す前に、コンテナで `readlink -f ~/.redmine-cli.yaml` を打ち、設定の実際の保存先を確かめてください。`/persistent/group/.redmine-cli.yaml` と表示されれば、作り直した後も同じ設定を使えます。それ以外のパスが表示されたときは、作り直した後のコンテナに設定が引き継がれないことがあります。保存先がコンテナの中にしか無い場所（`/home/ubuntu/.redmine-cli.yaml` など）なら、接続先やプロファイルは作り直しで失われ、元に戻せません。引き継がれなかったときは、作り直した後に `redmine auth login` でログインし直してください」と書く。既存のコンテナにだけ保存した接続先やプロファイルが失われることを、利用者が古いコンテナを消す前に知り、作り直すかを決められるようにするためである。設定を控える手順は書かない（要求の対象範囲の「含まない」）。続けて、反映の手順として「base を建て直します。php などの派生イメージを使っている場合は、そのイメージも建て直します。その後、コンテナを作り直します」と書く | 決定 1・決定 2 |

設計書の決定に無い扱いをここで決めた理由:

- ホームのものを残す判定を、関数 `devbase_home_entry_is_kept` に分けた。`devbase_apply_ai_settings` のループの中に書くと、種類を選ぶ分岐とログの組み立てでループの本体が読みにくくなり、テストから直に呼べなくなるためである。`devbase_link_setting` の中にも入れない。この関数は、ほかのすべてのエントリと `DEVBASE_SHARED_CLAUDE_SETTINGS` の張り替えが通るので、1 つのエントリだけの例外を持ち込まないためである
- ホームのものを残すエントリの判定に、プレースホルダの中身と同じ一覧 `DEVBASE_REDMINE_CONFIG_ENTRIES` を使う。2 つの扱いはどちらも Redmine の CLI の設定ファイルという同じ事実から来ており、要素が 1 つの一覧を 2 つ持つと、片方だけ直される
- 判定の関数 `devbase_is_json_file_entry` に並ぶ判定の関数を新設せず、`devbase_entry_name_in` を直に呼ぶ。呼ぶ所が 2 か所で、新設する関数を増やしても読みやすさが変わらないためである
- 残したことを示す行は、リンクの段のほかの経過の行（`  ✓ …`・`  Creating symlink: …`）と同じく標準出力へ出す。起動は続き、利用者が対処しなくても壊れないため、`WARNING:` の行（標準エラー）にはしない

## 設計の結果

| 課題 | 扱い | 統合先 | 触るファイル |
| --- | --- | --- | --- |
| #566 | 実装する | — | `containers/base/Dockerfile`、`containers/base/entrypoint.sh`、`tests/containers/test_base_dockerfile_redmine.py`、`tests/containers/test_entrypoint_ai_settings.py`、`docs/user/container-operations.md`、`CHANGELOG.md` |

## 人へ残す判断

| 判断 | 当たるレッドライン | なぜ当たるか |
| --- | --- | --- |
| base に Redmine の CLI v2.20.3 を入れ、CPU ごとの sha256 を固定する | P1 | base に入れる道具を足し、その版を決めるため（利用者は要求の段で base に入れることを承認した。版と固定する値を設計承認ゲートで確かめる） |
| 用語の検査が読む文書のパス（`.ndf/glossary.json` の `check.paths`）を、`issues/*-requirements.md` などの形から `issues/*/requirements.md`・`issues/*/design.md`・`issues/*/design-decisions.md` の形へ変える | C7 | `.ndf/` の利用者の設定を書き換えるため。この設計の PR で `issues/` の下の文書を課題の番号ごとのディレクトリへ移した（例: `issues/issue-561-design.md` → `issues/561/design.md`）のに合わせた変更で、変えないと移した文書が用語の検査から外れる |
| 設定ファイルに保存した秘密が、グループのボリュームを控えるスナップショットのアーカイブに入る。対象は、API キー、Basic 認証のパスワード、カスタム HTTP ヘッダーの値、MCP サーバの認証トークンである。キーリングを使う場合も、カスタム HTTP ヘッダーの値は設定ファイルに残るのでアーカイブに入る。アーカイブはホストに置かれ、そのグループのコンテナに入れない人でも、ホストのスナップショットを読めれば取り出せる。この PR では除外せず、`docs/user/container-operations.md` にそのことを書く（除外するかは https://github.com/devbasex/devbase/issues/569 で決める） | C1 | 秘密の保存先と読める範囲が増えるため（「影響と危険」の表） |
| プロファイルに保存した資格情報とカスタム HTTP ヘッダーが、保存したときと異なる接続先にも送られる。利用者や AI が `--server` か `REDMINE_SERVER` で接続先を別のオリジンへ上書きすると、チケットを読むだけの操作でも、CLI は警告を出したうえで上書き先のサーバーへ送る。この設計では、CLI のこの動作を変えずに代償として扱う | C1 | グループのボリュームに残した秘密が、意図しないサーバーへ渡りうるため。作り直した後も同じグループのコンテナに資格情報が残るので、送られうる期間と範囲が広がる（決定 2 の代償。送り先の扱いは CLI の動作に任せ、この PR では仕組みを足さない） |
| 最後のプロファイルを `redmine auth logout` で消しても、グループのボリュームにはログアウトした資格情報が残る。ログインし直した設定はホームの通常のファイルに入り、作り直すと消えて、ログアウトした資格情報が再び使われる。この設計では、この経路を変えずに代償として扱う | C1 | 利用者がログアウトしたつもりの資格情報が残り、作り直しで戻るため（決定 2 の代償。ログアウトの伝わり方は CLI の動作に任せ、この PR では仕組みを足さない） |
| ホームの確認の後、リンクを張るまでの間に別のプロセスがホームに作った `~/.redmine-cli.yaml` を、リンクの段が `rm -rf` で消す。この設計では、この経路を変えずに代償として扱う | C1・C4 | 資格情報を含むかもしれない利用者の設定ファイルを、断らずに消し、戻せないため（決定 2 の代償。要求の対象範囲の「含まない」で、リンクの張り方は今のままとした） |
| 実体を初めて作るとき、空のプレースホルダが `profiles: {}` を書く前に見え、その間に同じグループの別のコンテナで書いたログインの設定を `profiles: {}` が上書きする。この設計では、この経路を変えずに代償として扱う | C1・C4 | API キーやパスワードを含むログインの設定が、利用者に断らずに消え、戻せないため（決定 2 の代償。要求の対象範囲の「含まない」で、プレースホルダの作り方は今のままとした） |
| グループのボリュームに人が置いた `.redmine-cli.yaml` の symlink があると、設定ファイルに保存した秘密がそのリンクの先に置かれる。リンクの先がグループのボリュームの外を指すときは、秘密もグループのボリュームの外に保存される。この設計では、この経路を変えずに代償として扱う | C1 | 秘密の保存先がグループの外へ広がり、グループの外の人が読めるおそれがあるため（決定 2 の代償。要求の対象範囲の「含まない」で、グループのボリュームの symlink の扱いは今のままとした） |
| 手動確認のために、作業用に立てたテスト用の Redmine でテスト専用の API キーを発行し、作業用のボリュームへ保存して使う。発行した後は、確認が途中で失敗して中断したときも含め、必ずキーを無効にし、認証で断られることを確かめる | C1 | テスト専用でも、Redmine が認証に受け付ける API キーに触れるため（要求の「境界」の「確認してから行う」。発行から無効化までをこの承認の範囲に含め、承認の前にはキーを発行しない） |
| 手動確認を終えた後に、作業用のボリュームを消す。消すのは、キーを無効にしたことを確かめた後の、この確認のために新しく作った作業用のボリュームだけで、確認の前からあったボリュームは消さない | C4 | 消したボリュームのデータは戻せないため（要求の「境界」の「確認してから行う」） |

## 未確認のまま残ること

| 項目 | 内容 |
| --- | --- |
| arm64 の端末でのビルド | amd64・arm64 の tar.gz の sha256 が checksums と一致することは確かめた（要求の前提 2）。arm64 の端末で base が建ち `redmine --version` が通るかは、対話できるセッションで利用者が手動確認で確かめるまで分からない |
| `profiles: {}` の読まれ方 | CLI のソース（LIB1 の `LoadProfiles`）を読み、`profiles` のキーがあればプロファイル 0 件として読むと判断した。実際の CLI で `redmine auth login` の前後に `redmine auth list` がどう出るかは、手動確認（受け入れ条件 9）で分かる |
| 展開後の大きさの増分 | 1 つの RUN で取得物を消すため、`redmine` の 1 ファイル分に収まる見込みである。実際の増分は手動確認で base を建てて測るまで分からない |

## 外部の調査

| 種類 | 調べるか | 理由 |
| --- | --- | --- |
| 標準・仕様 | 調べる | 配布物の検証に、checksums のほかに配布元が出す証明（署名・来歴）があるかで検証の形が変わる |
| 主要な製品 | 調べない | 入れる CLI は要求で決まっており、同じ問題を解く別の製品の比較は設計の判断に使わない |
| ライブラリとサービス | 調べる | 入れる経路（配布物・インストールスクリプト・手元で建てる）と、設定ファイルの読み書きの振る舞いを CLI の一次情報で確かめる |

### 標準・仕様

| # | 標準・仕様 | 何を定めているか | 設計への反映 | 出典 |
| --- | --- | --- | --- | --- |
| STD1 | GitHub のアーティファクトの証明（Sigstore による来歴の証明） | 配布物の sha256 に、どのワークフローが建てたかの署名つきの証明を結びつける。amd64 の tar.gz に証明が 1 件ある | ビルドの中で認証して確かめる経路が無いため採らない（決定 1） | `gh api repos/aarondpn/redmine-cli/attestations/sha256:fff2e601…5c22`（2026-12-11） |

### ライブラリとサービス

| # | 候補 | バージョン | ライセンス | 最後のリリースの日付 | 終了のアナウンス | 要件を満たすか | 出典 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| LIB1 | aarondpn/redmine-cli のリリースの tar.gz | v2.20.3 | MIT | 2026-11-30 | 無し（アーカイブされていない） | 満たす。Linux の amd64・arm64 の tar.gz と checksums がある。2 つの tar.gz の一覧を確かめた。sha256 は amd64（`fff2e601…5c22`）・arm64（`e026194c…d31c`）とも checksums と一致し、GitHub の API が返す配布物のダイジェストとも一致した。リリースは `immutable: false` である。tar.gz は最上位に `redmine`（amd64 で 34,881,696 バイト、所有者 `runner`）と `completions/` を持つ。設定ファイルの既定は `~/.redmine-cli.yaml`（`DefaultConfigPath`）で、`--config` で別のファイルを指定できる（`root.go`）、symlink は先を解いて rename で置き換え 0600 にする（`write.go`）、空のファイルは古い形式として読み書き戻す（`LoadProfiles`）、最後のプロファイルを消すとパスを `os.Remove` する（`DeleteProfile`）。資格情報はキーリングにも置け、`REDMINE_NO_KEYRING=1` でキーリングを使わない。接続先を別のオリジンへ上書きすると、警告の後に保存した資格情報を送る。`REDMINE_NO_UPDATE_CHECK` が `1` か `true` で更新の確認を飛ばす | `gh release view v2.20.3 -R aarondpn/redmine-cli`・`gh api repos/aarondpn/redmine-cli`・ https://api.github.com/repos/aarondpn/redmine-cli/releases/tags/v2.20.3 ・ https://github.com/aarondpn/redmine-cli/blob/v2.20.3/internal/config/config.go ・ https://github.com/aarondpn/redmine-cli/blob/v2.20.3/internal/config/write.go ・ https://github.com/aarondpn/redmine-cli/blob/v2.20.3/internal/cmd/root.go#L97-L111 ・ https://github.com/aarondpn/redmine-cli/blob/v2.20.3/docs/src/content/docs/getting-started/configuration.mdx ・ https://github.com/aarondpn/redmine-cli/blob/v2.20.3/docs/src/content/docs/commands/other.mdx ・ `curl` で取得した 2 つの tar.gz の `sha256sum` と `tar -tzvf`（2026-12-11） |
| LIB2 | 同じ配布元のインストールスクリプト | — | MIT | 2026-11-30 | 無し | 満たさない。`~/.local/bin` に置く形で、版の固定と検証を Dockerfile の側で縛れない | https://github.com/aarondpn/redmine-cli/blob/v2.20.3/docs/src/content/docs/getting-started/configuration.mdx の「Config file」（2026-12-11） |
| LIB3 | `go install` で手元で建てる | v2.20.3 | MIT | 2026-11-30 | 無し | 満たさない。base に Go のツールチェーンが無い（`containers/base/Dockerfile` に Go を入れる命令が無い） | `containers/base/Dockerfile`（2026-12-11） |

### 確かめられなかったこと

| 対象 | 試した手段 | 結果と理由 |
| --- | --- | --- |
| インストールスクリプトの中身（LIB2） | 試していない | 配布元の文書がスクリプトの置き先（`~/.local/bin`）を示すことだけを確かめた。スクリプトが検証を行うかは読んでいない。版の固定を Dockerfile の側で縛れないことで採否が決まるため、読まずに止めた |
