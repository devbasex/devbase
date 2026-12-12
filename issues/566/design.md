# base イメージ: Redmine の CLI を固定した版で入れ、ログインの設定を作り直しても残す（#566）

これまでの開発コンテナには Redmine の CLI（`redmine`）が無く、人と AI がコンテナの中で Redmine のチケットを読み書きできなかった。この設計では、base イメージに CLI を固定した版で入れる。配布物は、同じリリースの checksums と、承認のときに確かめて Dockerfile に固定した CPU ごとの sha256 の両方で確かめてから置く。ホームの `~/.redmine-cli.yaml` はグループのボリュームのファイルへの symlink にし、新しい版を知らせる表示は環境変数で止める。資格情報の保存先と送り先、ログアウトの伝わり方、同時の書き換えの扱いは CLI の動作に任せ、devbase は持たない（要求の対象範囲の「含まない」）。採らなかった入れ方と設定の置き方は「決定の記録」に、配布元と入れ方の候補の調査は末尾の「外部の調査」にある。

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
- 秘密の扱いは CLI に任せる（ai-plugins の MVV の Value 12）。devbase は、CLI が設定ファイルを読み書きする場所をグループのボリュームに用意するだけで、資格情報の保存先（設定ファイルかキーリングか）・送り先・ログアウト・同時の書き換えの扱いには手を入れない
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
        K["ホームに devbase のリンクでないもの<br/>（通常のファイル・ディレクトリ・<br/>ほかを指す symlink など）がある"] -->|張らずに残す・残し方をログに出す| K
    end
    X --> コンテナ
```

この設計では、次のように解く。

- base の Dockerfile に、`redmine` を入れる RUN を `bao` の直後に足す。CPU の選択・検証・展開は `bao` と同じ形で書き、検証には承認のときに確かめた CPU ごとの sha256 との照合を加える。版と sha256 は `bao` と違って `ARG` にせず、RUN の中に書いて、ビルド引数で変えられないようにする。派生イメージは base を継ぐので、同じ版の `redmine` がどのイメージにも入る（決定 1）
- entrypoint のリンクの段が、`~/.redmine-cli.yaml` をグループのボリュームのファイルへ張る。実体が無ければ、今のプレースホルダの作り方で `profiles: {}` を書いたファイルを置く。ホームに devbase のリンク（`/persistent/group/.redmine-cli.yaml` を指す symlink）でないもの（通常のファイル・ディレクトリ・ほかの場所を指す symlink など）が既にあれば、張らずにそのまま残し、どちらの設定も失わずにグループのボリュームへ移す手順を起動のログに出す。グループのボリュームの `.redmine-cli.yaml` が通常のファイルでなければ張らず、前の起動の devbase のリンクをホームから消す（決定 2）
- `ENV REDMINE_NO_UPDATE_CHECK=1` で新しい版を知らせる表示を止める（決定 3）
- この設計でも、資格情報はイメージに入れない。設定ファイルはコンテナの起動のときにボリュームの上に作られ、イメージの層には入らない

## ドメインモデル

### コンテキスト

| コンテキスト | 何の語が 1 つの意味に決まるか |
| --- | --- |
| base イメージの中身 | 「入れる版」「配布物」「checksums のファイル」「固定した sha256」。base の Dockerfile が持つ道具とその版 |
| コンテナのホームの永続化 | 「グループのボリューム」「プレースホルダ」「リンクの段」。どのホームのエントリをどのボリュームへ張るか |

2 つの関係は、base イメージの中身の側が上流で、ホームの永続化の側はイメージに入った道具が書く設定の置き場を用意する（下流）。2 つは entrypoint がイメージに焼き込まれることでつながり、どちらも base を建て直すまで反映されない。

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
| I3 | グループのボリュームへ張るエントリ | `~/.redmine-cli.yaml` の実体はグループのボリュームにだけあり、共通のボリュームには作らない。グループのボリュームの `.redmine-cli.yaml` が通常のファイルでない（symlink など）ときは、ホームからリンクを張らず、前の起動で devbase がホームに張ったリンク（リンクの値が `/persistent/group/.redmine-cli.yaml` の symlink）も残さない。ホームのそれ以外のものには触らない | テストが落ちる |
| I4 | グループのボリュームへ張るエントリ | ホームにある devbase のリンクでない `~/.redmine-cli.yaml`（通常のファイル・ディレクトリ・ほかの場所を指す symlink など）を、リンクの段は消さない。リンクの段が消して張り直すのは、ホームの `~/.redmine-cli.yaml` が devbase のリンクのときだけである | テストが落ちる |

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
| セキュリティ | 資格情報の設定ファイルをグループの外へ共有しない（条件 8） | `.redmine-cli.yaml` を `DEVBASE_GROUP_SETTINGS` にだけ載せ、`DEVBASE_SHARED_SETTINGS` には載せない | リンクの段のテストで、リンクの先がグループのボリュームで、共通のボリュームに実体が無いことを見る |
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
  2. 配布物と checksums `redmine-cli_${REDMINE_CLI_VERSION}_checksums.txt` を、同じリリース（`https://github.com/aarondpn/redmine-cli/releases/download/v${REDMINE_CLI_VERSION}`）から取る
  3. checksums から対象の行を取り出し、`sha256sum -c` で確かめる
  4. 固定した sha256 と配布物の名前を並べた行を `sha256sum -c` に渡し、もう一度確かめる
  5. `tar -xzf <tar.gz> --no-same-owner -C /usr/local/bin redmine` で本体だけを置く
  6. 取得物を消し、`redmine --version` で確かめる
- 理由: 配布元は Linux の amd64・arm64 向けの tar.gz と checksums を毎リリースに置いている（LIB1）。リポジトリに同じ形の先例（`bao`）とテストがあり、検証の前に展開しない形をそのまま使える。ただし v2.20.3 のリリースは差し替えができる（`immutable: false`）。同じリリースの checksums だけで確かめると、配布物と checksums がそろって差し替えられたとき、同じ版の指定で別の配布物を受け入れる。承認のときに確かめた sha256 を版と一緒に固定すれば、同じ devbase のコミットからは同じ本体しか入らない。固定した値の照合は checksums の照合と同じ RUN の中で済む
- 理由（`ARG` にしない）: `ARG` の既定値は `docker build --build-arg` で上書きでき、上書きした値がそのまま検証の基準値になる（[Dockerfile の ARG の仕様](https://docs.docker.com/reference/dockerfile/#arg)）。版と sha256 の両方を上書きすれば、承認していない配布物が検証を通る。RUN の中で代入したシェルの変数は、ビルド引数では変わらない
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

### 決定 2: ログインの設定を作り直しても残すため、`~/.redmine-cli.yaml` をグループのボリュームのファイルへ張り、ホームに devbase のリンクでないものがあれば張らずに残す

- 質問: 設定ファイルをどこに永続化し、リンクの先に何を置き、ホームに既にファイルがあるときどうするか
- 選んだ案: リンクの段の今の仕組みに、エントリを 1 つ足す
  1. `.redmine-cli.yaml` を一覧 `DEVBASE_GROUP_SETTINGS` と `DEVBASE_FILE_ENTRIES` に足す
  2. 実体が無いときのプレースホルダの中身は `profiles: {}` と改行にする。今の `DEVBASE_JSON_FILE_ENTRIES` と同じく、`devbase_create_entry` でファイルを作れたプロセスだけが中身を書く。この中身を持つエントリの一覧 `DEVBASE_REDMINE_CONFIG_ENTRIES`（要素は `.redmine-cli.yaml` だけ）を足し、`devbase_ensure_entry` の中身を書く分岐に並べる
  3. `devbase_link_setting` を呼ぶ前に、グループのボリュームの `/persistent/group/.redmine-cli.yaml` の種類を `[ -L ]` と `[ -f ]` で確かめる。無いか、通常のファイル（symlink でない）のときだけ次へ進む。symlink（リンク先の有無によらない）やディレクトリなどのときは、グループ側を拒否し、次の 3 つを行ってから次のエントリへ進む。今の `devbase_ensure_entry` は、実体の側が symlink でもリンク先があれば受け入れるので、この確認を足さないと、グループの外（共通のボリュームなど）を指すリンクの先に資格情報が書かれる
     - ホームからリンクを張らず、グループ側にも触らない
     - ホームの `~/.redmine-cli.yaml` が devbase のリンクなら（リンク先の有無によらない）、それを消す。devbase のリンクとは、`readlink` で読んだリンクの値（たどる前の値）が `/persistent/group/.redmine-cli.yaml` と一致する symlink である。コンテナを作り直さずに再起動すると、前の起動で張った devbase のリンクがホームに残っている。残したままだと、CLI はそのリンクとグループ側の symlink をたどって、拒否したリンクの先を既定の設定として読み書きする。リンクの値が違う symlink（利用者が自分の設定ファイルへ張ったものなど）と、symlink でないものには、手順 4 と同じく触らない。それらは利用者が置いたもので、指す先も利用者が選んでいる
     - 起動のログに、張らないことと、このコンテナでのログインが一時の保存になることと、直した後の進め方を出す。文面は `  /persistent/group/.redmine-cli.yaml が通常のファイルでないため、~/.redmine-cli.yaml を張らない。このままログインすると設定はホームにだけ置かれ、作り直すと消える。グループ側を通常のファイルに直すか取り除いてから、作り直さずにコンテナを再起動する。ホームに設定ができていれば、再起動のときに、それを失わずに残す手順がログに出る` とする（2 行に分けてよい）。ホームの設定をグループ側へ移す手順は、ここでは示さず手順 4 のログに任せる。グループ側を直した時点でそこに別の設定があることがあり、そのまま移すと片方を失うため。ログインを止める仕組みは足さない。CLI に既定のパスへの書き込みを止める設定が無く、ホームに書けないものを置くと、手順 4 がそれを利用者のものとして残し、グループ側を直した後もリンクを張れなくなるため
  4. `devbase_link_setting` を呼ぶ前に、ホームの `~/.redmine-cli.yaml` を確かめる。`devbase_link_setting` に渡して置き換えてよいのは、無いときと、devbase のリンク（手順 3 の定義。リンク先の有無によらない）のときだけである。それ以外のもの（通常のファイル・ディレクトリ・FIFO・リンクの値が違う symlink など）があれば、リンクを張らず、そのものにも触らずに、次の文面を起動のログに出して次のエントリへ進む。手順 3 でグループ側を拒否した間にログインしてできたホームのファイルも、ここで残される。文面の 1 行目は受け入れ条件 8 の「残したこと」で、2 行目からが「どちらの設定も失わずに移す手順」である。
     ```text
       ~/.redmine-cli.yaml は既にホームにあるため（種類: <ファイル・ディレクトリ・ほかの場所を指す symlink など>）、グループのボリュームへ張らずに残す。この設定は作り直すと消える。
       残すには、作り直す前に次のどちらかを行ってから、コンテナを再起動する。
       (1) /persistent/group/.redmine-cli.yaml が無いか、中身が profiles: {} だけなら、ホームのものの中身をそのパスに通常のファイルとして置き、ホームのものを消す（ホームのものが symlink なら、リンク先の中身を写す。ディレクトリは CLI の設定ではないので、中身を確かめてから別の名前へ移す）。
       (2) 両方に設定があれば、どちらも上書きや削除をする前に、mkdir -p -m 700 /persistent/group/.redmine-cli-backup で作ったディレクトリへ、ホームのものを home-<日時>.yaml、グループのものを group-<日時>.yaml として cp -p で写す（ディレクトリなら中身ごと写す）。
           その後に、使う方の中身を /persistent/group/.redmine-cli.yaml に通常のファイルとして置き、ホームのものを消す。使わなかった方は、写したディレクトリに残る。
     ```
     控えをグループのボリュームに置くのは、作り直しても残り、グループの外からは読めないためである。ディレクトリの権限を 700 にするのは、資格情報を、同じボリュームを付けたコンテナの中の、ほかのユーザーで動くプロセスから読ませないためである。devbase はこの控えを作らず、消しもしない。利用者が手順に沿って作る
- 理由: CLI は設定ファイルの場所を変える環境変数を持たず、`--config` を指定しなければホームの `~/.redmine-cli.yaml` を読む。この設計が永続化するのは、この既定のパスだけである。symlink の先を解いて rename で置き換えるので、リンクの段の今の仕組みにエントリを 1 つ足すだけで、CLI の読み書きがグループのボリュームの実体に届く
- 理由（`profiles: {}`）: 空のファイルを置くと、CLI が古い形式として読み、空のサーバの `default` プロファイルを作って書き戻し、`redmine auth list` に使えないプロファイルが残る。`profiles: {}` なら、CLI はファイルが無いときと同じく「プロファイルが 0 件」と読む。中身を書く仕組みは `{}` を書く今のエントリと同じで、新しい作り方は足さない
- 理由（グループ側の種類を確かめる）: 実体をグループのボリュームにだけ置く（不変条件 I3）には、リンクの先の名前だけでなく、その先が通常のファイルであることまで確かめる必要がある。グループ側に別のボリュームを指すリンクがあると、CLI は symlink の先を解いて書くので、新しいログインの資格情報が別のグループからも読める場所に置かれる。devbase はそのリンクを誰が何のために置いたかを判断できないので、消さずに残し、張らないことをログで知らせる。張らないだけでは、作り直さずに再起動したコンテナのホームに前の起動のリンクが残り、CLI がそれをたどって拒否した先を読み書きするので、ホームの devbase のリンクは消す。消すのを devbase のリンクに限るのは、利用者が自分の設定ファイルへ張った symlink を消すと、利用者が自分で残した設定をそのコンテナから使えなくなるためである
- 理由（ホームのファイルを残す）: 今の `devbase_link_setting` は、ホームにある通常のファイルもディレクトリも `rm -rf` で消してからリンクを張る。作り直していないコンテナのホームに、手で入れた CLI の設定ファイルがあると、その資格情報を利用者に断らずに消す。同じ名前のディレクトリがあれば、その中身ごと消す。そのため、通常のファイルに限らず、devbase のリンクでないものはすべて残す。リンクの値が違う symlink も、利用者が自分の設定ファイルへ張ったものなので残す（この変更より前の devbase は `~/.redmine-cli.yaml` を張らないので、devbase が張った古いリンクは無い）。消さずに残し、ログで知らせれば、利用者はそのファイルを使い続けるか、消して張らせるかを自分で選べる。グループのボリュームへ写す取り込みは、資格情報の扱いを devbase に持ち込むので行わない（要求の対象範囲の「含まない」）
- 採らなかった案: 空のファイルのままにする（上のとおり、使えない `default` プロファイルが残る）
- 採らなかった案: ホームのファイルを別の名前で退避してからリンクを張る。退避名の重なりや退避できないときの扱いが要り、devbase が資格情報のファイルを動かすことになる
- 採らなかった案: ホームのファイルをグループのボリュームへ写す。同じグループのほかのコンテナへ資格情報を広げるかを devbase が決めることになる
- 代償: ホームに devbase のリンクでない `~/.redmine-cli.yaml` を持つコンテナでは、それを消すまでグループのボリュームの設定を使わない。その間の設定は作り直すと消える。グループ側を拒否している間のログインも同じで、ホームに置かれた設定は、利用者がログの手順でグループのボリュームへ移さない限り、作り直すと消える。一覧が 1 つ増える
- 作り方: 自前で作る
- 比べた候補: LIB1
- 根拠: Value 2（MVV バージョン 1）
- 根拠: Value 3（MVV バージョン 1）

### 決定 3: 上げる手段の無い更新の案内を出さないため、base の `ENV` で `REDMINE_NO_UPDATE_CHECK=1` を設定する

- 質問: 新しい版を知らせる表示をどこで止めるか
- 選んだ案: base の Dockerfile で、`redmine` を入れる RUN より前に `ENV REDMINE_NO_UPDATE_CHECK=1` を置く
- 理由: `ENV` は対話のシェル・`docker exec` の非対話の処理・派生イメージのすべてに届く。CLI はこの値が `1` か `true` のとき起動のときの更新の確認を飛ばす（LIB1）。版は Dockerfile で固定し、`/usr/local/bin` は利用者が書けないので、表示が勧める `redmine update` はコンテナでは使えない
- 採らなかった案: 作り直しても残るシェルの設定（`~/.shellrc.d`）で設定する（対話のシェルにしか届かず、`docker exec` で打つ処理には届かない）
- 採らなかった案: 止めずに残す。端末の画面で打つたびに、従えない案内が出る
- 代償: 配布元が新しい版を出しても、コンテナの中では気づけない。版を上げる契機は base の保守の側で持つ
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
| グループのボリュームを控えるスナップショット | API キーを含む設定ファイルがアーカイブに入る | 今の `~/.claude` などの認証情報と同じ扱いで、この変更では除外しない。除外するかは #569 で決める（要求の対象範囲の「含まない」） |
| 同じグループの既定のプロファイル | 設定ファイルを共有するので、別のコンテナ（同じアカウントグループを使う別の devbase プロジェクトのコンテナを含む）での `redmine auth login` がアクティブなプロファイルとその既定のプロジェクトを切り替える。AI の書き込みだけでなく、人がプロファイルを指定せずに打つ `redmine` も、別の Redmine やプロジェクトに向かう（[v2.20.3 の login.go](https://github.com/aarondpn/redmine-cli/blob/v2.20.3/internal/cmd/auth/login.go#L411-L429)） | devbase は既定を固定しない（要求の対象範囲の「含まない」）。AI の書き込みで対象を確かめる前提は、要求の「境界」に書いた。人に向けては、既定が別のコンテナから切り替わることと、接続先を確かめたプロファイルを読み書きのコマンドごとに `--profile` で指定し、プロファイルの名前をプロジェクトごとに分け、作成では `--project` を指定する手順を、`docs/user/container-operations.md` に書く（要求の条件 11） |
| 同じサーバへの別のアカウントのログイン | `redmine auth login` は、名前を指定しないとサーバのホスト名からプロファイルの名前を選ぶ。共有の設定ファイルでは、同じ Redmine に別のアカウントでログインすると同じ名前のプロファイルが上書きされ、先のアカウントの資格情報が失われる。`--profile` で指定しても元に戻らない（[v2.20.3 の名前の選択](https://github.com/aarondpn/redmine-cli/blob/v2.20.3/internal/cmd/auth/login.go#L164-L205)） | `redmine auth login --name <プロファイル名>` で別の名前を付ける手順を、`docs/user/container-operations.md` に書く（要求の条件 11）。名前が分かれれば両方のログインが残ることは、要求の検証手段の手動確認で見る |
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
| 8・I3 | リンクの段を一時のルートで走らせると、`~/.redmine-cli.yaml` がグループのボリュームのファイルを指す symlink になり、共通のボリュームに実体が無い。実体はファイルで、中身は `profiles: {}` である | エントリを共通の一覧へ動かす・ファイルの一覧から外す（ディレクトリになる）・プレースホルダを空にすると落ちる |
| 8・I3 | グループのボリュームの `.redmine-cli.yaml` を、共通のボリュームのファイルを指す symlink にした一時のルートでリンクの段を走らせると、ホームの `~/.redmine-cli.yaml` は作られず、グループ側の symlink も共通のボリュームのファイルも変わらない。張らないことと、直してから再起動する進め方がログに出る。ログはホームの設定をグループ側へ移す手順を示さない。リンク先が無い symlink でも同じである | グループ側の種類の確認を消す（今の `devbase_ensure_entry` がリンク先を受け入れて張る）・ログから直してから再起動する進め方を消す・ログにホームの設定をそのまま移す手順を戻すと落ちる |
| 8・I3 | 再起動を模して、ホームの `~/.redmine-cli.yaml` にグループのボリュームの `.redmine-cli.yaml` を指す symlink を置き、グループ側をさらに共通のボリュームのファイルを指す symlink にした一時のルートで、リンクの段を走らせる。ホームの symlink は消え、ホームからグループ側をたどって共通のボリュームのファイルに届く経路が残らない。グループ側の symlink と共通のボリュームのファイルは変わらない。ホームに通常のファイルを置いて同じ条件で走らせると、ホームのファイルは中身のまま残る。ホームに、グループのボリュームの外の利用者のファイルを指す symlink を置いて同じ条件で走らせると、ホームの symlink もリンク先のファイルも変わらない | 拒否のときにホームの devbase のリンクを消す処理を外す・ホームの通常のファイルまで消す・リンクの値を見ずに symlink を一律に消すと落ちる |
| 8・I4 | ホームに通常のファイルの `.redmine-cli.yaml` を置いた一時のルートでリンクの段を走らせると、ホームのファイルが中身のまま残り、symlink にならず、グループのボリュームの実体にも写されない。残したことを示す 1 行と、両方に設定があるときは上書きや削除の前に両方を `/persistent/group/.redmine-cli-backup` へ写す手順がログに出る。ホームに中にファイルを持つディレクトリの `.redmine-cli.yaml` を置いたときも、ディレクトリと中のファイルがそのまま残り、同じログが出る。ホームに、グループのボリュームの外の利用者のファイルを指す symlink を置いたときも、symlink とリンク先のファイルがそのまま残り、同じログが出る。ホームが devbase のリンク（リンク先が無いものを含む）のときは、今のとおり張り直す | ホームのファイルかディレクトリを消す・利用者の symlink を張り直す・グループのボリュームへ写す・ログを出さない・ログから控えを取る手順を消す・確認を通常のファイルだけに戻すと落ちる |
| 9 | リンクの段を同じグループのボリュームで 2 回走らせ、間に実体へ書いた中身が 2 回目の後も残る。手動確認は要求の検証手段のとおり、テスト用の Redmine とテスト専用の API キーで行う。設定ファイルに資格情報を保存してログインし（`REDMINE_NO_KEYRING=1`）、作り直しの前後で、既定の設定のまま認証を要する読み取りが同じテスト用のアカウントで通ることを見る。`redmine config` の表示だけでは合格にしない（サーバへの認証を伴わない）。キーリングに保存した資格情報はボリュームに入らないので、永続化の対象にしない | 2 回目でプレースホルダを書き直すように壊すと落ちる |
| 10 | Dockerfile の本文に `ENV REDMINE_NO_UPDATE_CHECK=1` があり、`redmine` を入れる RUN より前にある | ENV を消す・値を `0` にすると落ちる |
| 11 | 手動確認: `docs/user/container-operations.md` の base の道具の説明に、`redmine` を base に入れる理由（NDF の工程が使い版をそろえる・依存の無い単体のバイナリ）がある。同じ文書に、同じサーバへ別のアカウントでログインするときに `--name` で名前を分ける手順と、既定の接続先が別のコンテナから切り替わることと、`redmine auth status` で確かめるだけでは次のコマンドの接続先が決まらないので、接続先を確かめたプロファイルを読み書きのコマンドごとに `--profile` で指定する手順がある。名前を分けた 2 つのログインが両方残ることは、要求の検証手段の手動確認で見る | — |
| 12 | `env -u DEVBASE_ROOT uv run --locked pytest tests/ -q` が通る | 既存のテストを壊すと落ちる |
| 13・I2 | Dockerfile の本文の `redmine` を入れる RUN の中に、`REDMINE_CLI_SHA256_AMD64=fff2e601…5c22` と `REDMINE_CLI_SHA256_ARM64=e026194c…d31c` の代入が 1 つずつあり、値がほかに出ない。CPU の分岐で固定した値を選び、固定した値による `sha256sum -c` が `tar -xzf` より前にある | 固定した値の照合を消す・展開の後へ動かすと落ちる |

## 設計の結果

| 課題 | 扱い | 統合先 | 触るファイル |
| --- | --- | --- | --- |
| #566 | 実装する | — | `containers/base/Dockerfile`、`containers/base/entrypoint.sh`、`tests/containers/test_base_dockerfile_redmine.py`、`tests/containers/test_entrypoint_ai_settings.py`、`docs/user/container-operations.md`、`CHANGELOG.md` |

## 人へ残す判断

| 判断 | 当たるレッドライン | なぜ当たるか |
| --- | --- | --- |
| base に Redmine の CLI v2.20.3 を入れ、CPU ごとの sha256 を固定する | P1 | base に入れる道具を足し、その版を決めるため（利用者は要求の段で base に入れることを承認した。版と固定する値を設計承認ゲートで確かめる） |
| 同じアカウントグループの別の devbase プロジェクトのコンテナでの `redmine auth login` が、ほかのプロジェクトのコンテナの既定の接続先を切り替えることを受け入れる（要求の前提 4・条件 11 の (2)） | MVV の Value 3（必ず人の承認が要る操作の表には当たらない） | 利用者が要求の段で決めたのは、資格情報をグループのボリュームに置いて同じグループのコンテナで使うことで、プロジェクトをまたいで既定の接続先が変わることは含まれていないため。受け入れない場合は、設定ファイルをプロジェクトごとに分けるなど、決定 2 の置き場所から考え直す |
| 用語の検査が読む文書のパスを、`issues/*-requirements.md` などの形から `issues/*/requirements.md` などの形へ変える（`.ndf/glossary.json` の `check.paths`。この PR で、課題ごとの文書を番号のディレクトリへ移したのに合わせた） | 共通原則 C7 | 利用者の設定（`.ndf/`）を書き換え、用語の検査がどの文書を見るかが変わるため。新しい承認の工程は足さず、この PR の既存の承認ゲートで人が見る |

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
