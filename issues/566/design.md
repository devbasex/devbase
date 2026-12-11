# base イメージ: Redmine の CLI を固定した版で入れ、ログインの設定を作り直しても残す（#566）

これまでの開発コンテナには Redmine の CLI（`redmine`）が無く、人と AI がコンテナの中で Redmine のチケットを読み書きできなかった。この設計では、base イメージに CLI を固定した版で入れ、配布元の checksums で確かめてから置く。ログインの設定ファイルはグループのボリュームへ symlink で張り、新しい版を知らせる表示は環境変数で止める。採らなかった入れ方と設定の置き方は「決定の記録」に、配布元と入れ方の候補の調査は末尾の「外部の調査」にある。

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
| ホームのエントリの永続化 | entrypoint のリンクの段が、一覧 `DEVBASE_GROUP_SETTINGS` のエントリをグループのボリューム（`/persistent/group`）へ symlink で張る（`containers/base/entrypoint.sh:203-213`）。リンクの先に実体が無ければ、リンクを張る関数 `devbase_link_setting` がプレースホルダの作成 `devbase_ensure_entry` を呼んで作る |
| プレースホルダの中身 | 一覧 `DEVBASE_FILE_ENTRIES` に載ったエントリはファイル、載っていないエントリはディレクトリとして作る。一覧 `DEVBASE_JSON_FILE_ENTRIES` に載ったファイルには `{}` を書き、ほかのファイルは空のまま置く（`containers/base/entrypoint.sh:237-280`・`334-351`） |
| 環境変数の既定 | base の Dockerfile の `ENV` が、`docker exec` の非対話の処理を含むすべての起動に届く（例: `PLAYWRIGHT_BROWSERS_PATH`、`containers/base/Dockerfile:111-113`） |

## 文脈と制約

- base に道具を足すことと、その版を決めることは、人の承認が要る操作である（`.ndf/mvv.md` の P1）。入れる版は要求の前提 1 の v2.20.3 とする
- 入れ方は `bao` と同じ形（版の `ARG`・CPU の選択・checksums の検証の後の展開）にそろえる（要求の「前提とする取り決め」）
- 設定ファイル `~/.redmine-cli.yaml` には API キーが平文で入る。グループのボリュームにだけ置き、共通のボリューム（`/persistent/ai`）には置かない（要求の前提 4）
- CLI は設定ファイルの場所を `~/.redmine-cli.yaml` に固定して読む。場所を変える手段は `--config` のフラグだけで、環境変数は無い（LIB1 の `DefaultConfigPath`）
- CLI は設定ファイルが symlink のとき、リンクの先を解いて、同じディレクトリに作った一時ファイルを rename で置き換える。リンクは残り、置いたファイルの権限は 0600 になる（LIB1 の `write.go`）
- CLI は設定ファイルが空のとき、古い形式の設定として読み、空のサーバの `default` プロファイルを作って書き戻す（LIB1 の `LoadProfiles`）
- 非対話のセッションでは base を建てられない（`AGENTS.md` の落とし穴。macOS の Docker Desktop のキーチェーン）。実際のビルドの確認は要求の「検証手段」の手動確認で行う

## 解き方の全体像

```mermaid
graph TD
    subgraph イメージ["base イメージ（派生イメージも継ぐ）"]
        V[ARG REDMINE_CLI_VERSION] --> D[CPU に合う tar.gz と<br/>checksums を取得]
        D --> C{checksums の行があり<br/>sha256 が一致するか}
        C -->|一致| X["/usr/local/bin/redmine を置き<br/>取得物を消す"]
        C -->|行が無い・不一致| S[ビルドが止まる]
        E[ENV REDMINE_NO_UPDATE_CHECK=1]
    end
    subgraph コンテナ["base から作ったコンテナ"]
        H["~/.redmine-cli.yaml（symlink）"] --> G["/persistent/group/.redmine-cli.yaml<br/>初回は profiles: {} を置く"]
    end
    X --> コンテナ
```

- この設計では、base の Dockerfile に `redmine` を入れる RUN を `bao` の直後に足す。版・CPU の選択・検証・展開は `bao` と同じ形で書く。派生イメージは base を継ぐので、同じ版の `redmine` がどのイメージにも入る
- この設計では、entrypoint のリンクの段が `~/.redmine-cli.yaml` をグループのボリュームのファイルへ張る。初めて張るときは、CLI が空の設定として読む `profiles: {}` を書いたファイルを置く。`redmine auth login` が書いた設定はグループのボリュームに残り、作り直したコンテナでも読める
- この設計では、`ENV REDMINE_NO_UPDATE_CHECK=1` で新しい版を知らせる表示を止める。版は Dockerfile で固定するため、表示に従って上げる手段がコンテナに無いからである
- この設計でも、資格情報はイメージに入れない。この設計では、設定ファイルはコンテナの起動のときにボリュームの上に作られ、イメージの層には入らない

## ドメインモデル

### コンテキスト

| コンテキスト | 何の語が 1 つの意味に決まるか |
| --- | --- |
| base イメージの中身 | 「入れる版」「配布物」「checksums のファイル」。base の Dockerfile が持つ道具とその版 |
| コンテナのホームの永続化 | 「グループのボリューム」「プレースホルダ」「リンクの段」。どのホームのエントリをどのボリュームへ張るか |

2 つの関係は、base イメージの中身の側が上流で、ホームの永続化の側はイメージに入った道具が書く設定の置き場を用意する（下流）。2 つは entrypoint がイメージに焼き込まれることでつながり、どちらも base を建て直すまで反映されない。

### 集約

| 集約 | オーナー（書き換えてよいもの） | 根 | エンティティ | 値オブジェクト |
| --- | --- | --- | --- | --- |
| base に入れる道具 | base の Dockerfile | `redmine` を入れる RUN | 置いた実行ファイル `/usr/local/bin/redmine` | 入れる版・CPU の名前・sha256 の値 |
| グループのボリュームへ張るエントリ | entrypoint のリンクの段 | 一覧 `DEVBASE_GROUP_SETTINGS` | ホームの symlink と、グループのボリュームの実体 | プレースホルダの中身 `profiles: {}` |

### 不変条件

| # | 集約 | 条件 | 破れたときの扱い |
| --- | --- | --- | --- |
| I1 | base に入れる道具 | 入れる版の数字は Dockerfile の `ARG REDMINE_CLI_VERSION` の 1 か所にだけ書かれ、配布物と checksums の名前と URL はその値を参照する | テストが落ちる |
| I2 | base に入れる道具 | checksums の対象の行が取れ、sha256 が一致してからでないと展開しない | ビルドが止まる。テストは命令の順序で落ちる |
| I3 | グループのボリュームへ張るエントリ | `~/.redmine-cli.yaml` の実体はグループのボリュームにだけあり、共通のボリュームには作らない | テストが落ちる |

### ドメインイベント

要求仕様のイベントの番号を引き継ぐ。この設計で受け手が決まるものだけを書く。

| # | イベント | 発生元 | 受け手 |
| --- | --- | --- | --- |
| E1 | 配布物と checksums のファイルを取得した | base の Dockerfile の RUN | 同じ RUN の検証（E2） |
| E2 | 取得した配布物の sha256 を確かめた | 同じ RUN の `sha256sum -c` | 同じ RUN の展開（E3）。失敗すれば `set -e` でビルドが止まる |
| E3 | `redmine` を `/usr/local/bin` へ展開し、取得物を消した | 同じ RUN | 確認の `redmine --version`、派生イメージのビルド（E4） |
| E5 | 利用者が `redmine auth login` で設定ファイルを置いた | CLI | グループのボリュームの実体（symlink の先を CLI が置き換える） |
| E6 | コンテナを作り直した | `devbase up` など | entrypoint のリンクの段。既にある実体を消さずにリンクだけを張り直す |

## 非機能の実現方式

| 大項目 | 要求の条件 | 実現方式 | 確かめ方 |
| --- | --- | --- | --- |
| セキュリティ | 取得した配布物は、配布元が同じリリースに置いた checksums で確かめたものだけを置く（条件 5） | 対象の行を `grep " ${tar}\$"` の独立した命令で取り出す。行末で合わせるのは、同じ名前で始まる `.sbom.json` の行を拾わないためである。取れた行を `sha256sum -c -` に渡し、通ってから展開する | Dockerfile の文言のテスト。手動確認で base を建てる |
| セキュリティ | 資格情報をイメージに入れない（条件 7） | Dockerfile は設定ファイルを作らない。設定ファイルは entrypoint が起動のときにボリュームの上に作る | Dockerfile に `.redmine-cli.yaml` と `REDMINE_API_KEY`・`REDMINE_SERVER` が出ないことのテスト |
| セキュリティ | 資格情報の設定ファイルをグループの外へ共有しない（条件 8） | `.redmine-cli.yaml` を `DEVBASE_GROUP_SETTINGS` にだけ載せ、`DEVBASE_SHARED_SETTINGS` には載せない | リンクの段のテストで、リンクの先がグループのボリュームで、共通のボリュームに実体が無いことを見る |
| システム環境 | amd64・arm64 の両方で建つ（条件 4） | `dpkg --print-architecture` の値を配布物の名前の CPU の部分にそのまま使い、それ以外の値では対応していないことを出して `exit 1` する | Dockerfile の文言のテスト。手動確認で amd64 と arm64 の端末で建てる |
| システム環境 | base の展開後の大きさの増分は、`redmine` の 1 ファイル分（amd64 で 34,881,696 バイト）に収まる | 取得・検証・展開・取得物の削除を 1 つの RUN に収め、展開するのは `redmine` だけにする（補完の `completions/` は取り出さない） | 手動確認で、`/tmp` に取得物が無いことと、展開後の大きさを建てる前と比べる |

## 決定の記録

### 決定 1: 版をそろえて検証してから置くため、配布元のリリースの tar.gz を `bao` と同じ形で入れる

- 質問: `redmine` をどの経路で base に入れるか
- 選んだ案: `bao` の RUN の直後に `ARG REDMINE_CLI_VERSION=2.20.3` と RUN を 1 つ足す。RUN は次の順に進む
  1. 配布物 `redmine-cli-linux-${arch}.tar.gz` と checksums `redmine-cli_${REDMINE_CLI_VERSION}_checksums.txt` を同じリリースから取る
  2. checksums から対象の行を取り出し、`sha256sum -c` で確かめる
  3. `tar -xzf <tar.gz> --no-same-owner -C /usr/local/bin redmine` で実行ファイルだけを置く
  4. 取得物を消し、`redmine --version` で確かめる
- 理由: 配布元は Linux の amd64・arm64 向けの tar.gz と checksums を毎リリースに置いている（LIB1）。リポジトリに同じ形の先例（`bao`）とテストがあり、版を 1 か所で固定し、検証の前に展開しない形をそのまま使える。tar.gz の中のファイルの所有者は `runner` で、root で展開すると所有者の番号がそのまま残る。`--no-same-owner` を付けるのはそのためである
- 採らなかった案: 配布元のインストールスクリプトをパイプで実行する（LIB2。`~/.local/bin` に置く形で、版の固定と sha256 の検証を Dockerfile の側で縛れない）
- 採らなかった案: `go install` で手元で建てる（LIB3。base に Go のツールチェーンが無く、建てるために入れると base の大きさが `redmine` の 1 ファイル分を超える）
- 採らなかった案: GitHub のアーティファクトの証明（STD1）を `gh attestation verify` で確かめる。ビルドの中で GitHub の API に認証して問い合わせる必要があるが、`devbase build` に認証情報を渡す経路が無い
- 代償: checksums のファイルは署名されておらず、同じリリースの中身が差し替えられたときは検出できない。版を上げるたびに、P1 の承認を経て `ARG` の値とテストの期待値を直す
- 作り方: ライブラリやサービスを使う
- 比べた候補: LIB1 / LIB2 / LIB3 / STD1
- 根拠: Value 1「よく使う道具は base に入れ、版を固定する」/ P1（MVV バージョン 1）

### 決定 2: ログインの設定を作り直しても残すため、`~/.redmine-cli.yaml` をグループのボリュームのファイルへ張り、初回は `profiles: {}` を置く

- 質問: 設定ファイルをどこに永続化し、初めて張るときのリンクの先に何を置くか
- 選んだ案: `.redmine-cli.yaml` を一覧 `DEVBASE_GROUP_SETTINGS` と `DEVBASE_FILE_ENTRIES` に足す。あわせて、`.redmine-cli.yaml` だけを持つ新しい一覧 `DEVBASE_REDMINE_CONFIG_ENTRIES` を置く。プレースホルダの作成 `devbase_ensure_entry` では、ファイルを作れたプロセスだけが、この一覧のファイルへ `profiles: {}` と改行を書く。この処理は、JSON のファイルへ `{}` を書く今の処理と並べて置く
- 理由: CLI は設定ファイルの場所を変える環境変数を持たず、ホームの `~/.redmine-cli.yaml` を読む。symlink の先を解いて rename で置き換えるので、リンクの段の既存の仕組みにエントリを 1 つ足すだけで残せる。空のファイルを置くと、CLI が古い形式として読み、空のサーバの `default` プロファイルを作って書き戻す。`profiles: {}` なら、CLI はファイルが無いときと同じく「プロファイルが 0 件」と読む
- 採らなかった案: 空のファイルのままにする（`redmine auth list` に使えない `default` プロファイルが残り、ログインの後も消えない）
- 採らなかった案: リンクの先を作らずに、先の無い symlink を張る。CLI は先の無いリンクもたどって書ける。しかしリンクの段は「リンクの先に必ず実体を用意する」ことを前提に、張り替えと確かめを組んでいる。このエントリだけ例外にすると、先の無いリンクを張り替える今の扱いと食い違う
- 採らなかった案: `redmine` を包む関数で `--config /persistent/group/.redmine-cli.yaml` を渡す。受け入れ条件 8 は symlink を求める。また包む関数は対話のシェルにしか届かず、AI が `docker exec` で打つ非対話の処理には届かない
- 代償: 設定ファイルの種類ごとに、空のときの読まれ方を確かめてプレースホルダを決める必要がある。一覧が 1 つ増える
- 作り方: 自前で作る
- 比べた候補: LIB1
- 根拠: Value 2「作り直しで失わない」/ Value 3「プロジェクトごとの設定・機密・データを分け」（MVV バージョン 1）

### 決定 3: 上げる手段の無い更新の案内を出さないため、base の `ENV` で `REDMINE_NO_UPDATE_CHECK=1` を設定する

- 質問: 新しい版を知らせる表示をどこで止めるか
- 選んだ案: base の Dockerfile で、`redmine` を入れる RUN より前に `ENV REDMINE_NO_UPDATE_CHECK=1` を置く
- 理由: `ENV` は対話のシェル・`docker exec` の非対話の処理・派生イメージのすべてに届く。CLI はこの値が `1` か `true` のとき起動のときの更新の確認を飛ばす（LIB1）。版は Dockerfile で固定し、`/usr/local/bin` は利用者が書けないので、表示が勧める `redmine update` はコンテナでは使えない
- 採らなかった案: 作り直しても残るシェルの設定（`~/.shellrc.d`）で設定する（対話のシェルにしか届かず、`docker exec` で打つ処理には届かない）
- 採らなかった案: 止めずに残す。端末の画面で打つたびに、従えない案内が出る。なお CLI は標準エラーが端末でないときは確認を飛ばすので、止めない場合に案内を見るのは人だけになる
- 代償: 配布元が新しい版を出しても、コンテナの中では気づけない。版を上げる契機は base の保守の側で持つ
- 根拠: Value 1「よく使う道具は base に入れ、版を固定する」（MVV バージョン 1）

### 決定 4: 最後のプロファイルを消したときの振る舞いを利用者が読めるよう、リンクの段は変えずに文書で案内する

- 質問: CLI が最後のプロファイルを消すと設定ファイルの symlink ごと消す振る舞いに、リンクの段で手当てをするか
- 選んだ案: リンクの段の扱いは変えない。`docs/user/container-operations.md` に次の 2 点を書く
  - 最後のプロファイルを `redmine auth logout` で消すと、ホームの symlink が消える。グループのボリュームの実体には、消したプロファイルが残る
  - 資格情報をすべて消すときは、`/persistent/group/.redmine-cli.yaml` を消す
- 理由: CLI はプロファイルが 0 件になると、解いていないパス（ホームの symlink）を `os.Remove` で消す（LIB1 の `DeleteProfile`）。リンクの先は書き換わらない。次にコンテナを起動したときにリンクの段が同じ実体へ張り直すので、消したプロファイルが戻る。一方、今のリンクの段には、ホームの通常のファイルをグループのボリュームへ取り込む仕組みがある（一覧 `DEVBASE_GROUP_HOME_SEED_SETTINGS` の扱い）。この仕組みは、既にある実体を上書きしない。ホームのファイルで実体を上書きする形にすると、この約束を破る
- 採らなかった案: リンクの段で、ホームにある通常のファイルの `.redmine-cli.yaml` をグループのボリュームの実体へ上書きする。同じグループの別のコンテナが書いた新しい設定を、古いホームのファイルで上書きし得る
- 代償: 最後のプロファイルを消した後にログインし直すと、そのコンテナの中ではホームの通常のファイルに書かれ、次の起動で消える。利用者が文書の手順で実体を消す必要がある
- 根拠: Value 2「作り直しで失わない」・Value 3「確認なしに持ち込まない」（MVV バージョン 1）

## 影響と危険

- **働く範囲**: このリポジトリの base イメージと entrypoint。base を建て直し、コンテナを作り直した利用者のコンテナで働く。建て直さない利用者の使い方は変わらない
- **プロジェクトごとに違うもの**: 無い。Redmine のサーバと API キーは利用者が `redmine auth login` の引数と対話で渡し、イメージにも devbase の設定にも置かない
- **当たるモード**: `standard`

壊れうる箇所と扱い:

| 箇所 | 起きうること | 扱い |
| --- | --- | --- |
| `tests/containers/test_entrypoint_ai_settings.py` の、グループのエントリを並べるテスト | エントリを足すと、並びを固定しているテストが変わる | 同じ変更でテストの並びに `.redmine-cli.yaml` を足す |
| `tests/containers/test_base_dockerfile_bao.py` の「版の数字は 1 か所」のテスト | `2.6.\d+` の形だけを数えるので、`2.20.3` は当たらない | 変えない。`redmine` 用のテストは別のファイルに置く |
| 確定仕様 `docs/specifications/container-link-stage.md`・`docs/specifications/base-image-contents.md` | プレースホルダの中身と base の道具の記述が、実装の後に古くなる | 実装の完了の後、確定仕様化で直す（`issues/` の文書を移す工程） |
| スナップショット | グループのボリュームを控えるスナップショットに、API キーを含む設定ファイルが入る | 今の Claude Code や gcloud の認証情報と同じ扱いで、変えない |
| 最後のプロファイルの logout | ホームの symlink が消え、グループのボリュームに古い設定が残る | 決定 4 のとおり文書で案内する |
| 並行する変更 | `CHANGELOG.md` の `[Unreleased]` でぶつかりやすい（`AGENTS.md`） | 両側の記入を残して解く |

## テスト設計

Dockerfile と entrypoint の振る舞いは、Docker を起動しないテストで縛る。実際のビルドとコンテナは、要求の「検証手段」の手動確認で見る。

| 受け入れ条件・不変条件 | どの振る舞いで縛るか | どう壊したら落ちるべきか |
| --- | --- | --- |
| 1 | 手動確認: base から作ったコンテナで `redmine --version` が 0 で終わり 2.20.3 を示す。Dockerfile の RUN の最後に `redmine --version` がある | RUN から `redmine --version` を消すと文言のテストが落ちる |
| 2 | 手動確認: php から作ったコンテナで `redmine --version` が条件 1 と同じ版を示す | — （派生イメージの Dockerfile は変えない） |
| 3・I1 | Dockerfile の本文（コメントを除く）で `ARG REDMINE_CLI_VERSION=2.20.3` が 1 行あり、`2.20.3` がほかに出ない。配布物と checksums の名前と URL が `${REDMINE_CLI_VERSION}` を参照する | URL か checksums の名前に版の数字を直に書くと落ちる |
| 4 | RUN が `dpkg --print-architecture` で amd64・arm64 を選び、それ以外で `exit 1` する。配布物の名前が `redmine-cli-linux-${…arch}.tar.gz` の形である | arm64 の分岐を消す・それ以外の分岐を消すと落ちる |
| 5・I2 | checksums の行を行末で合わせて取り出す命令が独立し、`set -eux` の下にある。`sha256sum -c` が `tar -xzf` より前にある。grep を sha256sum へ直にパイプしていない | 検証を展開の後へ動かす・行末の `$` を外す・grep をパイプの先頭に置くと落ちる |
| 6 | RUN が `redmine` だけを展開し、取得した tar.gz と checksums を同じ RUN で消す。手動確認で `/tmp` に残っていない | 削除を消す・`tar` の対象から `redmine` を外して全部を展開すると落ちる |
| 7 | Dockerfile の本文に `.redmine-cli.yaml`・`REDMINE_API_KEY`・`REDMINE_SERVER` が出ない | Dockerfile で設定ファイルを作ると落ちる |
| 8・I3 | リンクの段を一時のルートで走らせると、`~/.redmine-cli.yaml` がグループのボリュームのファイルを指す symlink になり、共通のボリュームに実体が無い。実体はファイルで、中身は `profiles: {}` である | エントリを共通の一覧へ動かす・ファイルの一覧から外す（ディレクトリになる）・プレースホルダを空にすると落ちる |
| 9 | リンクの段を同じグループのボリュームで 2 回走らせ、間に実体へ書いた中身が 2 回目の後も残る。手動確認で `redmine auth login` の後に作り直し、`redmine config` が同じプロファイルとサーバを示す | 2 回目でプレースホルダを書き直すように壊すと落ちる |
| 10 | Dockerfile の本文に `ENV REDMINE_NO_UPDATE_CHECK=1` があり、`redmine` を入れる RUN より前にある | ENV を消す・値を `0` にすると落ちる |
| 11 | 手動確認: `docs/user/container-operations.md` の base の道具の説明に、`redmine` を base に入れる理由（NDF の工程が使い版をそろえる・依存の無い単体のバイナリ）がある | — |
| 12 | `env -u DEVBASE_ROOT uv run --locked pytest tests/ -q` が通る | 既存のテストを壊すと落ちる |

## 設計の結果

| 課題 | 扱い | 統合先 | 触るファイル |
| --- | --- | --- | --- |
| #566 | 実装する | — | `containers/base/Dockerfile`、`containers/base/entrypoint.sh`、`tests/containers/test_base_dockerfile_redmine.py`、`tests/containers/test_entrypoint_ai_settings.py`、`docs/user/container-operations.md`、`CHANGELOG.md` |

## 人へ残す判断

| 判断 | 当たるレッドライン | なぜ当たるか |
| --- | --- | --- |
| base に Redmine の CLI v2.20.3 を入れる | P1 | base に入れる道具を足し、その版を決めるため |

base に Redmine の CLI v2.20.3 を入れるかは P1 に当たるため、利用者が設計承認ゲートで決める。

## 未確認のまま残ること

| 項目 | 内容 |
| --- | --- |
| arm64 の端末でのビルド | arm64 の tar.gz の sha256 が checksums と一致することは確かめた（要求の前提 2）。arm64 の端末で base が建ち `redmine --version` が通るかは、対話できるセッションで利用者が手動確認で確かめるまで分からない |
| `profiles: {}` の読まれ方 | CLI のソース（LIB1 の `LoadProfiles`）を読み、`profiles` のキーがあればプロファイル 0 件として読むと判断した。実際の CLI で `redmine auth login` の前後に `redmine auth list` がどう出るかは、手動確認（受け入れ条件 9）で分かる |
| 展開後の大きさの増分 | 1 つの RUN で取得物を消すため `redmine` の 1 ファイル分に収まる見込みである。実際の増分は手動確認で base を建てて測るまで分からない |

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
| LIB1 | aarondpn/redmine-cli のリリースの tar.gz | v2.20.3 | MIT | 2026-11-30 | 無し（アーカイブされていない） | 満たす。Linux の amd64・arm64 の tar.gz と checksums がある。amd64 の tar.gz の sha256 は checksums と一致し、最上位に `redmine`（34,881,696 バイト、所有者 `runner`）と `completions/` を持つ。設定ファイルは `~/.redmine-cli.yaml` に固定（`DefaultConfigPath`）、symlink は先を解いて rename で置き換え 0600 にする（`write.go`）、空のファイルは古い形式として読み書き戻す（`LoadProfiles`）、最後のプロファイルを消すとパスを `os.Remove` する（`DeleteProfile`）。`REDMINE_NO_UPDATE_CHECK` が `1` か `true` で更新の確認を飛ばす | `gh release view v2.20.3 -R aarondpn/redmine-cli`・`gh api repos/aarondpn/redmine-cli`・ https://github.com/aarondpn/redmine-cli/blob/v2.20.3/internal/config/config.go ・ https://github.com/aarondpn/redmine-cli/blob/v2.20.3/internal/config/write.go ・ https://github.com/aarondpn/redmine-cli/blob/v2.20.3/docs/src/content/docs/getting-started/configuration.mdx ・ https://github.com/aarondpn/redmine-cli/blob/v2.20.3/docs/src/content/docs/commands/other.mdx ・ `curl` で取得した tar.gz の `sha256sum` と `tar -tzvf`（2026-12-11） |
| LIB2 | 同じ配布元のインストールスクリプト | — | MIT | 2026-11-30 | 無し | 満たさない。`~/.local/bin` に置く形で、版の固定と検証を Dockerfile の側で縛れない | https://github.com/aarondpn/redmine-cli/blob/v2.20.3/docs/src/content/docs/getting-started/configuration.mdx の「Config file」（2026-12-11） |
| LIB3 | `go install` で手元で建てる | v2.20.3 | MIT | 2026-11-30 | 無し | 満たさない。base に Go のツールチェーンが無い（`containers/base/Dockerfile` に Go を入れる命令が無い） | `containers/base/Dockerfile`（2026-12-11） |

### 確かめられなかったこと

| 対象 | 試した手段 | 結果と理由 |
| --- | --- | --- |
| インストールスクリプトの中身（LIB2） | 試していない | 配布元の文書がスクリプトの置き先（`~/.local/bin`）を示すことだけを確かめた。スクリプトが検証を行うかは読んでいない。版の固定を Dockerfile の側で縛れないことで採否が決まるため、読まずに止めた |

調べた量: 候補 4 件・取得の試み 18 回。
