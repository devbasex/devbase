# 開発コンテナ: Redmine のチケットを CLI で読み書きできるようにする（#566）

元の Issue: https://github.com/devbasex/devbase/issues/566

## 何が起きたか

チケットを Redmine で管理するリポジトリ（carmo-system-console）では、人と AI がコンテナの中でチケットを読み書きする必要が出てきた。
AI の開発支援のプラグイン（NDF）は、Redmine の操作と API キーの扱いを自前で持たず、保守されている CLI に任せる方針を決めた
（Redmine の操作を CLI に任せる課題 https://github.com/devbasex/ai-plugins/issues/5574 、秘密の扱いを CLI に任せる課題 https://github.com/devbasex/ai-plugins/issues/5591 ）。
選ばれた CLI は aarondpn/redmine-cli（ https://github.com/aarondpn/redmine-cli 。Go 製・MIT。コマンド名は `redmine`）だった。
これまでの開発コンテナには、この CLI が入っていなかった。そのため、方針を決めても、コンテナの中の人と AI は Redmine のチケットを読み書きできないままだった。

## 種類

機能追加（base イメージは既にあり、入れる道具を 1 つ足す。今の確定仕様に Redmine の CLI を入れる約束は無い）

## 今の姿

- base イメージ（ `containers/base/Dockerfile` ）は、すべての派生イメージの土台である。php・general などの派生イメージは
  `FROM devbase-base:latest` で base を継ぐので、base に入れた道具はすべての派生イメージで使える
  （ `containers/*/Dockerfile` の `FROM` の行。snapshot だけは `ubuntu:26.04` から建てる）
- 配布元のリリースから単体のバイナリを入れる道具には、OpenBao の CLI（`bao`）がある。版を `ARG BAO_VERSION` の 1 か所で固定し、
  amd64・arm64 の配布物を選び、同じリリースの checksums のファイルで sha256 を検証してから展開する。一致しなければビルドが止まる
  （ `containers/base/Dockerfile:176-196` 。文言は `tests/containers/test_base_dockerfile_bao.py` が固定している）
- コンテナの `/home/ubuntu` の直下はコンテナの層にあり、作り直すと消える。作り直しても残るのは、entrypoint が共通のボリューム
  （ `/persistent/ai` ）かグループのボリューム（ `/persistent/group` ）へ symlink で張る、名指しのエントリだけである
  （ `containers/base/entrypoint.sh:194-213` 、[コンテナ操作ガイドの「ボリューム構造」](../../docs/user/container-operations.md#ボリューム構造)）。
  グループのボリュームへ張るエントリは、entrypoint の一覧 `DEVBASE_GROUP_SETTINGS` に並べる（ `~/.claude`・`~/.gemini` など。認証情報のように企業テナントに紐づくもの）
- 利用者向けの文書は「base は、すべての利用者が使う道具だけを持つ」と書き、一部の利用者だけが使う `terraform` は
  プロジェクトの Dockerfile かフックで入れるとしている（ `docs/user/container-operations.md:541-549` ）

## 何を足すか・変えるか

| | 今 | 足した後 |
| --- | --- | --- |
| base イメージから作ったコンテナ | `redmine` のコマンドが無い | `redmine --version` が、固定した版を示す |
| 派生イメージ（php など）から作ったコンテナ | `redmine` のコマンドが無い | base と同じ版の `redmine` が使える |
| 入れる版の決め方 | — | Dockerfile の 1 か所で固定し、上げるときはその値を変える。建てる人がビルドの引数で別の版や配布物を指定しても変わらない |
| 取得した配布物の確かめ方 | — | 同じリリースの checksums と、承認して Dockerfile に固定した CPU ごとの sha256 の両方で照合する。どちらかが一致しなければビルドを止める（条件 5・13） |
| Redmine の資格情報 | — | イメージには入らない。利用者が `redmine auth login` でログインする。既定の設定ファイル（ `~/.redmine-cli.yaml` ）は同じグループのコンテナで共有する。資格情報を設定ファイルに保存するかキーリングに保存するかは CLI の動作に従う |
| 設定ファイル `~/.redmine-cli.yaml` | — | グループのボリュームに置かれ、コンテナを作り直しても残る。ホームに symlink でないもの（通常のファイル・ディレクトリなど）が既にあれば、そのまま残す |
| CLI が新しい版を知らせる表示 | — | コンテナでは出ない |
| base に入っている道具の一覧（ `docs/user/container-operations.md` ） | 「base は、すべての利用者が使う道具だけを持つ」とだけ書く | `redmine` を base に入れる理由を、例外として書く |

## 今の利用者への影響と互換

- 今の利用者のコンテナに `redmine` が入るのは、base を建て直し、派生イメージ（php など）を使う場合はそれも建て直し、その後にコンテナを作り直したときである。派生イメージは、base を建て直しただけでは更新されない。建て直さない利用者の使い方は変わらない
- コンテナを作り直すとホームは新しくなるので、手で CLI を入れて `~/.redmine-cli.yaml` を持っていた利用者も、作り直した後は `redmine auth login` でログインし直す。作り直さずにホームに通常のファイルが残っている場合は、devbase はそのファイルを消さず、グループのボリュームへのリンクも張らない（条件 8）
- base の大きさが増える。v2.20.3 の `redmine` のファイルは、amd64 で 34,881,696 バイト、arm64 で 32,571,552 バイトである（配布物の tar.gz の一覧で確かめた。2026-12-11）

## なぜ困るか

- Redmine でチケットを管理するリポジトリの開発では、NDF の工程がチケットを読み、要求を書き、進み具合を書き込む。
  コンテナに CLI が無いと、工程はチケットを読めずに止まり、人がブラウザで Redmine を開いて写すことになる
- 利用者が自分で CLI を入れると、コンテナを作り直すたびに入れ直しになり、利用者ごとに版がそろわない。
  版がそろわないと、同じ工程が利用者の端末によって違う結果を返す

## 目的

- この変更により、どの開発コンテナでも、入った時点で `redmine` のコマンドを使えるようにする（人と AI が、手で入れる手間なしに Redmine のチケットを読み書きできるようにするため）
- この変更により、すべての利用者のコンテナで、同じ固定した版の CLI が動くようにする（工程の結果が端末によって変わらないようにするため）
- この変更でも、Redmine の資格情報はイメージに入れない（イメージは利用者の間で共有されるため）

## 対象範囲

含む:

- base イメージへ Redmine の CLI（`redmine`）を 1 つの固定した版で入れること
- amd64・arm64 の両方の配布物を選べるようにすること
- 配布元の checksums のファイルによる sha256 の検証と、合わないときにビルドを止めること
- 上のことを固定するテスト（`bao` のテストと同じく、Dockerfile の文言を確かめる）
- 設定ファイル `~/.redmine-cli.yaml` を、グループのボリュームへ symlink で張るエントリに足すこと（前提 4）
- コンテナで、CLI が新しい版を知らせる表示を止めること（起票者の推定 S1）
- 承認のときに確かめた CPU ごとの sha256 を Dockerfile に固定して照らすこと（条件 13）
- 利用者に見える変更として `CHANGELOG.md` の `[Unreleased]` への記入と、base に入っている道具の一覧（ `docs/user/container-operations.md` ）の更新。
  一覧には、`redmine` を「base は、すべての利用者が使う道具だけを持つ」の例外として入れる理由を書く（前提 3）。
  同じ文書に、設定ファイルに保存した API キーがスナップショットのアーカイブに入ることを書く（「影響」のスナップショットの行）

含まない:

- Redmine の資格情報の配布（各利用者が `redmine auth login` で置くため）
- CLI 自身による更新（`redmine update`）を使えるようにすること（版は Dockerfile で固定し、上げるときは base の版を変える承認を経るため）
- 配布物に入っているシェルの補完（bash・zsh・fish）の設定（Issue の依頼に無いため。要るなら別の課題にする）
- CLI の MCP サーバ（`redmine mcp serve`）や AI ツールのプラグインとしての登録（Issue の依頼に無いため）
- NDF の側で Redmine を課題管理として使う設定（NDF のリポジトリの作業であるため）
- 資格情報の扱いのうち、CLI の動作と利用者の運用に任せるもの。ログアウトが同じグループのほかのコンテナへどう伝わるか、同じ設定ファイルを同時に書き換えたときの排他、接続先を上書きしたときに保存した資格情報を送るか、キーリングを使うか、既存の設定ファイルの取り込み、プロジェクトごとのプロファイルの固定、スナップショットからの除外。
  秘密の扱いを CLI に任せる方針（ai-plugins の MVV の Value 12、 https://github.com/devbasex/ai-plugins/issues/5591 ）に合わせる。
  2026-12-11 の設計のレビューで条件 14〜23 として足したが、オーガナイザーの指示で外した（同じ日）
- 既存の設定ファイルを移す・控える・入れ直す手順を、devbase の仕組みにも利用者向けの文書にも足すこと（オーガナイザーの指示。ホームに残ったものは条件 8 のとおり残してログに出すだけにする）
- AI が Redmine に書き込む前に、接続先やプロジェクトを確かめる手順の詳細（NDF の側の取り決めで扱う。この要求の「境界」は共通原則 C8 だけを書く）
- 上の領域の機能と、グループのボリュームに人が置いた symlink を扱う機能は、この要求では作らない（オーガナイザーの指示で要求から外した）。
  ただし、この領域で資格情報がグループの外へ出る条件や、利用者のデータへの影響が見つかったときは、直さずに閉じず、根拠を示して設計承認ゲートで利用者の判断を求める（設計書の「人へ残す判断」に載せる）
  （2026-12-12 のレビューで変更した。変更前は「設計の担当とレビューへ: 上の領域とグループのボリュームに人が置いた symlink の扱いへの指摘は、範囲外（オーガナイザーの指示で要求から外した）として直さずに閉じる」。安全性の指摘まで閉じると、承認する人が資格情報の広がる条件を知らずに配置方式を承認するため）

## 前提

- 前提 1: 入れる版は v2.20.3（2026-11-30 公開）とする。配布物は `redmine-cli-linux-amd64.tar.gz`・`redmine-cli-linux-arm64.tar.gz`、
  checksums のファイルは `redmine-cli_2.20.3_checksums.txt` で、3 つとも v2.20.3 のリリースにあることを `gh release view` で確かめた（2026-12-11）
- 前提 2: 配布物の tar.gz は、amd64・arm64 とも最上位の階層に実行ファイル `redmine` を持ち、ほかに `completions/` を持つ。2 つの tar.gz の一覧を `tar -tzvf` で確かめ、arm64 の tar.gz の sha256 が checksums のファイルの値と一致することも確かめた（2026-12-11。このときは amd64 の sha256 を照らしていなかった）。
  同じ日のレビューの後に 2 つの tar.gz を取り直し、amd64・arm64 とも sha256 が checksums のファイルの値と、GitHub の API が返す配布物のダイジェストの両方と一致することを確かめた（2026-12-11。 https://api.github.com/repos/aarondpn/redmine-cli/releases/tags/v2.20.3 ）
- 前提 3: `redmine` は base に入れる。利用者向けの文書の「base は、すべての利用者が使う道具だけを持つ」の例外とする。
  理由は、NDF の工程が使う道具で、すべてのコンテナで版をそろえるためと、依存の無い単体のバイナリであるため
  （base に道具を足す操作は `.ndf/mvv.md` の P1。利用者が 2026-12-11 に決めた）
- 前提 4: `redmine auth login` が書く設定ファイル `~/.redmine-cli.yaml` は、コンテナを作り直しても残す。置き場所はグループのボリューム（ `/persistent/group` ）で、
  共通のボリュームには置かない。資格情報は企業テナントに紐づくため、グループをまたいで共有しない（利用者が 2026-12-11 に決めた）。
  CLI は、設定ファイルが symlink のとき、リンクを残してリンク先のファイルを書き換える
  （ https://github.com/aarondpn/redmine-cli/blob/main/docs/src/content/docs/getting-started/configuration.mdx の「Config file」。2026-12-11 に確かめた）

## 受け入れ条件

- [ ] 1. `containers/base/Dockerfile` から建てたイメージのコンテナで `redmine --version` が終了コード 0 で終わり、前提 1 の版を示す
- [ ] 2. 派生イメージ（php）を建てたコンテナで `redmine --version` が終了コード 0 で終わり、条件 1 と同じ版を示す
- [ ] 3. 版の数字は Dockerfile の 1 か所（`redmine` を入れる RUN の中の変数への代入。`ARG` にはしない）だけに書かれ、リリースの URL と checksums のファイルの名前はその値を参照する
      （2026-12-11 のレビューで変更した。変更前は「Dockerfile の 1 か所（`ARG`）に書かれ、配布物と checksums のファイルの名前・URL はその値を参照する」。配布物の tar.gz の名前 `redmine-cli-linux-<CPU>.tar.gz` には版が入らないため。`ARG` の既定値はビルドの引数で上書きでき、検証の基準値ごと変えられるため）
- [ ] 4. amd64 と arm64 の端末のそれぞれで、その CPU 向けの配布物を取得する。どちらでもない CPU では、対応していないことを示してビルドが止まる
- [ ] 5. 取得した tar.gz の sha256 を、同じリリースの checksums のファイルで確かめてから展開する。checksums のファイルに対象の行が無いとき、または値が一致しないとき、展開せずにビルドが止まる
- [ ] 6. 建てたイメージには、実行ファイル `redmine` のほかに、取得した tar.gz と checksums のファイルが残らない
- [ ] 7. 建てたイメージに Redmine の資格情報（サーバの URL・API キー・設定ファイル `~/.redmine-cli.yaml` ）が入らない
- [ ] 8. base から作ったコンテナで、ホームの `~/.redmine-cli.yaml` がグループのボリューム（ `/persistent/group` ）の下のファイルを指す symlink になる。
      共通のボリューム（ `/persistent/ai` ）の下には張らない。
      ホームに symlink でない `~/.redmine-cli.yaml`（通常のファイル・ディレクトリなど）が既にあるときは、リンクを張らずにそれをそのまま残し、そのことを起動のログに 1 行出す
      （2026-12-11 の設計のレビューで変更した。変更前は「ホームに通常のファイルの `~/.redmine-cli.yaml` が既にあるときは、リンクを張らずにそのファイルをそのまま残し」。今のリンクの段はディレクトリも `rm -rf` で消すので、同じ名前のディレクトリがあると、起動だけで利用者のデータを中身ごと消すため）
- [ ] 9. 条件 8 のコンテナで `redmine auth login` が書いた設定ファイルが、同じグループのボリュームを付けて作り直したコンテナでも読める
      （作り直した後に、プロファイルを指定しない既定の設定のまま、テスト用の Redmine へ認証を要する読み取り（匿名では読めない非公開のプロジェクトのチケットの一覧など）が、作り直す前と同じテスト用のアカウントで通る。
      資格情報を設定ファイルに保存したログインが対象で、キーリングに保存した資格情報は永続化の対象に含めない。キーリングを選んだプロファイルでは、設定ファイルにはキーリングの中の場所を示す ID だけが残り、資格情報そのものはボリュームの外にあるため）
      （2026-12-11 の設計のレビューで変更した。変更前は「作り直した後の `redmine config` が、作り直す前と同じプロファイルとサーバを示す」。設定の表示はサーバへの認証を伴わず、認証に使える資格情報が残っていない状態を見落とすため）
      作り直した後の読み取りでは、認証や接続先を渡す環境変数（ `REDMINE_SERVER`・`REDMINE_API_KEY`・`REDMINE_USERNAME`・`REDMINE_PASSWORD`・`REDMINE_AUTH_METHOD` ）をコンテナに設定せず、フラグ（ `--server`・`--api-key`・`--api-key-file`・`--config`・`--profile` ）も渡さない。
      読み取りの前に `env | grep '^REDMINE_'` に上の変数が出ないことを確かめ、ボリューム上の設定ファイルだけで認証したことを示す
      （2026-12-12 のレビューで足した。CLI は環境変数とフラグを設定ファイルより優先するため、それらで認証が通る状態では、設定ファイルが作り直しで失われても合格になる。 https://github.com/aarondpn/redmine-cli/blob/v2.20.3/internal/config/config.go#L134-L164 ）
- [ ] 10. base から作ったコンテナで、環境変数 `REDMINE_NO_UPDATE_CHECK` が設定されていて、`redmine` が新しい版を知らせる表示を出さない
- [ ] 11. `docs/user/container-operations.md` の base に入っている道具の説明に、`redmine` を base に入れる理由（前提 3）が書かれている
- [ ] 12. CI の pytest（ `uv run --locked pytest tests/ -q` ）が通る。`tests/containers/` の既存のテストを壊さない
      前提の確認: `env -u DEVBASE_ROOT uv run --locked pytest tests/containers/ -q` → 624 件が通り、14 件を飛ばし、3 件が落ちた（2026-12-11、main の 0518bca）。
      落ちた 3 件は `test_base_image_link_stage.py` で、この開発コンテナがホストの docker にファイルを bind mount できないことによる（DooD の制約）。CI では起きない
- [ ] 13. 配布元が同じ版のリリースの配布物と checksums のファイルを差し替えても、承認のときに確かめた配布物でなければ、展開せずにビルドが止まる。
      Dockerfile の同じ RUN に CPU ごとの sha256 を固定して照らす。base を建てる人がビルドの引数で別の版や sha256 を渡しても、承認した版と配布物が入る
      （2026-12-11 の設計のレビューで足した。ビルドの引数についての条件 20 は、この条件と条件 3 で満たされるので、オーガナイザーの指示で条件としては外した）
- [ ] 14. 条件 9 と同じ起動の条件で、最後のプロファイルを `redmine auth logout` で消し、もう一度 `redmine auth login` し、コンテナを作り直す順で確かめる。
      各段の後に、ホームの `~/.redmine-cli.yaml` が symlink か通常のファイルか、グループのボリュームの実体の中身（プロファイルの名前とサーバだけ。API キーは記録しない）、作り直した後に認証を要する読み取りがどの資格情報で通るかを記録する。
      記録した振る舞いが、設計書の決定 2 に書いた振る舞いと一致する
      （2026-12-12 のレビューで足した。CLI は最後のプロファイルを消すと設定ファイルのパスそのものを `os.Remove` するので、ホームのリンクだけが消え、ボリュームに以前の資格情報が残る。 https://github.com/aarondpn/redmine-cli/blob/v2.20.3/internal/config/config.go#L629-L664 。この経路の永続化を確かめずに配置方式を決めないため）

## 非機能の条件

| 大項目 | 条件 |
| --- | --- |
| セキュリティ | 取得した配布物は、配布元が同じリリースに置いた checksums で確かめたものだけを置く（条件 5）。資格情報をイメージに入れない（条件 7）。資格情報の設定ファイルをグループの外へ共有しない（条件 8）。ただし、グループのボリュームを控えるスナップショットのアーカイブには入る（「影響」のスナップショットの行）。資格情報の保存先と送り先は CLI の動作に任せる（対象範囲の「含まない」） |
| システム環境 | amd64・arm64 の両方で建つ（条件 4）。base の展開後の大きさの増分は、`redmine` の 1 ファイル分（前提 1 の版の amd64 で 34,881,696 バイト、arm64 で 32,571,552 バイト）に収まる |

## 影響

| 対象 | 影響 |
| --- | --- |
| 公開インタフェース | 変わる。コンテナに `redmine` のコマンドが増える。今のコマンドと操作は変わらない |
| データ | 増える。グループのボリュームに `~/.redmine-cli.yaml` の置き場所が加わる。既にあるボリュームのファイルの形は変えない。ホームに既にある symlink でない `~/.redmine-cli.yaml`（通常のファイル・ディレクトリなど）は、消さずにそのまま残す（条件 8） |
| 既存の振る舞い | base とすべての派生イメージの中身が増える。base を建て直す時間に、配布物の取得の分が加わる |
| スナップショット | この変更により、グループのボリュームを控えるスナップショットのアーカイブに `.redmine-cli.yaml` が入る。設定ファイルに保存した Redmine の API キーも入る（既定の除外の一覧 `lib/devbase/snapshot/exclude.py` にこのファイルは無い）。アーカイブはホストに置かれるので、そのグループのコンテナに入れない人でも、ホストのスナップショットを読めれば API キーを取り出せる。この PR では除外せず、そのことを設計承認ゲートで利用者が承認し、`docs/user/container-operations.md` に書く。除外するかは別の課題（スナップショットから Redmine の設定ファイルを外すかを決める課題 https://github.com/devbasex/devbase/issues/569 ）で決める |

## 用語

| 用語 | 意味 |
| --- | --- |
| 派生イメージ | `FROM devbase-base:latest` で base を継ぎ、道具を足すイメージ（ `containers/` の general・php など） |
| グループのボリューム | アカウントグループごとの `devbase_home_<group>`。コンテナの `/persistent/group` にマウントされる |
| 展開後の大きさ | 建てたイメージから作ったコンテナで `du -sbx /` を測ったバイト数 |

## ドメインイベント

| # | イベント | 引き金 | 失敗したとき | 順序の前提 |
| --- | --- | --- | --- | --- |
| E1 | base を建てるときに、配布物と checksums のファイルを取得した | `devbase build` か `docker build` | 取得できなければビルドが止まる（`curl -f` と `set -e`） | — |
| E2 | 取得した配布物の sha256 を確かめた | E1 の完了 | 対象の行が無い・一致しないときは展開せずにビルドが止まる（条件 5） | E1 |
| E3 | `redmine` を `/usr/local/bin` などの実行ファイルのディレクトリへ展開し、取得したファイルを消した | E2 の成功 | 展開できなければビルドが止まる | E2 |
| E4 | 派生イメージを建てた | `devbase build` が base の後に建てる | base の失敗で止まる | E3 |
| E5 | 利用者がコンテナで `redmine auth login` を打ち、設定ファイルを置いた | 利用者の操作 | サーバに届かない・キーが誤っていれば CLI が失敗を返す（CLI の振る舞い。この変更の外） | E3 か E4 のイメージから作ったコンテナ |
| E6 | コンテナを作り直した | `devbase up` など | — | E5 |

E6 の後も E5 の設定ファイルはグループのボリュームに残る（条件 9）。

## 検証手段

| 項目 | 手段 |
| --- | --- |
| テスト | `env -u DEVBASE_ROOT uv run --locked pytest tests/ -q`（条件 3〜7・10・13 の Dockerfile の文言、条件 8 の entrypoint のリンクの段の振る舞い、条件 12） |
| 静的解析・型検査 | `uvx ruff check --select=E9,F63,F7,F82 lib`・`python3 .github/scripts/proper_term_check.py` |
| 手動確認の起動の条件（下の 3 行に共通） | 手動確認のコンテナは、どの CPU でも、base でも php でも、次の隔離した起動の条件で起動し、通常の entrypoint を通す。利用者のボリュームを付けないため `devbase up` は使わず、`docker run` で起動する（P3）。作業用のグループ名を環境変数 `DEVBASE_ACCOUNT_GROUP` に設定し、そのグループの作業用のボリュームを `/persistent/group` に、作業用の共通のボリュームを `/persistent/ai` に付ける（ `tests/containers/test_base_image_link_stage.py` の実機テストと同じ付け方）。`DEVBASE_ACCOUNT_GROUP` が無いと、entrypoint はリンクの段より前で止まり、コンテナが起動しない。作り直すときも、同じグループ名と同じ作業用のボリュームで起動する |
| 手動確認（マージ前） | amd64 の端末で base と php を建て、上の起動の条件で作ったそれぞれのコンテナで `redmine --version` の版と、`/tmp` に配布物と checksums のファイルが無いことを見る（条件 1・2・6）。同じコンテナで `~/.redmine-cli.yaml` の symlink の先と `REDMINE_NO_UPDATE_CHECK` を見る（条件 8・10）。建てる前に `docker system df` で空きを見て、作業用のタグは記録を書いたら消す |
| 手動確認（マージ前） | 上の起動の条件で作ったコンテナで、`REDMINE_NO_KEYRING=1` を付けて `redmine auth login` し（資格情報を設定ファイルに保存させる）、認証を要する読み取りが通ることを見る。その後にコンテナを作り直し、条件 9 のとおり認証の環境変数とフラグを渡さずに、同じ読み取りが同じテスト用のアカウントで通ることを見る（条件 9）。続けて、条件 14 の順（最後のプロファイルの削除、再ログイン、作り直し）で振る舞いを記録する。接続先は作業用に立てたテスト用の Redmine とする。API キーはそこで発行したテスト専用のキーを使い、利用者の実際の API キーは使わない。テスト専用のキーも Redmine が認証に受け付けるキーなので、発行して使うことを設計承認ゲートで利用者が承認してから行う（共通原則 C1。「境界」の「確認してから行う」）。確認を終えたら、テスト用の Redmine でそのキーを無効にする |
| 手動確認（マージ前） | arm64 の端末（macOS の Docker Desktop など）で base を建て、上の起動の条件で作ったコンテナで `redmine --version` が通ることを見る（条件 1・4）。非対話のセッションではキーチェーンを開けずに建てられないため、対話できるセッションで利用者が行う |

## 前提とする取り決め

| 項目 | 参照先 / 決めたこと |
| --- | --- |
| プロジェクト構造 | base に入れる道具は `containers/base/Dockerfile` に置く。`projects/*` はプラグインのリポジトリなので触らない（ `AGENTS.md` ） |
| コーディング規約 | 配布元のリリースから入れる道具は、CPU の選択と検証後の展開を `bao` に倣う。Redmine の版と CPU 別の sha256 は RUN 内で固定し、`ARG` にしない（条件 3・条件 13）。<br>（2026-12-11 の 3 回目のレビューで変更した。変更前は「`bao` と同じ形（版の `ARG`・CPU の選択・checksums の検証の後の展開）にそろえる」。版を `ARG` にすると承認した版と配布物を使う条件を満たせないため） |
| テスト戦略 | Docker を起動しない Dockerfile の文言のテストと、entrypoint のリンクの段を一時のルートで走らせるテストで条件 3〜8・10・13 を固定し、実際のビルドは手動確認（マージ前）で見る（ `tests/containers/test_base_dockerfile_bao.py` と同じ分け方） |

## 境界

| 区分 | 内容 |
| --- | --- |
| 常に行う | `tests/containers/` の範囲のテストと lint の実行 |
| 確認してから行う | base に道具を足すことと、その版を決めること（ `.ndf/mvv.md` の P1。設計承認ゲートで人が見る）。<br>手動確認のために、作業用に立てたテスト用の Redmine でテスト専用の API キーを発行し、作業用のボリュームへ保存して使うこと（共通原則 C1。設計承認ゲートで人が見る）。<br>AI が `redmine` で Redmine に書き込むこと。作業先のリポジトリの `.ndf/project.json` の `issues.primary` に設定されていない Redmine へ書き込むときは、人の承認を得る（共通原則 C8）。この変更で CLI を base に入れる承認は、書き込みの承認を含まない |
| 行わない | 実際の利用者の環境での `devbase up`（P3）。Redmine の資格情報やサーバの URL をイメージ・リポジトリに書くこと |

## 起票者の推定

| # | 条件 | 推した出所 | この要求での扱い |
| --- | --- | --- | --- |
| S1 | コンテナでは、CLI が新しい版を知らせる表示を、環境変数 `REDMINE_NO_UPDATE_CHECK` で止める | 要求を書いた AI が、利用者へ問わずに推奨として選んだ（2026-12-11）。版は Dockerfile で固定し、`redmine update` も使わないため、表示に従って上げる手段が無い。環境変数は CLI の文書（ https://github.com/aarondpn/redmine-cli/blob/main/docs/src/content/docs/getting-started/configuration.mdx ）にある | 受け入れ条件 10。設計承認ゲートで利用者が確かめる |
| S2 | amd64・arm64 のどちらでもない CPU では、対応していないことを示してビルドを止める | Issue の本文は「amd64 と arm64 の両方で入る」とだけ書く。`bao` の入れ方（ `containers/base/Dockerfile:182-185` ）に合わせて推した | 受け入れ条件 4 |
| S3 | 取得した tar.gz と checksums のファイルをイメージに残さない | Issue の本文に無い。`bao` の入れ方（ `containers/base/Dockerfile:195` ）に合わせて推した | 受け入れ条件 6 |

## リクエスト（原文）

> ## 何をしたいか
>
> 開発コンテナに Redmine の CLI [aarondpn/redmine-cli](https://github.com/aarondpn/redmine-cli)（Go・MIT。コマンド名 `redmine`）を入れる。
>
> チケットを Redmine で管理するリポジトリ（carmo-system-console）で、人と AI がチケットを読み書きするため。NDF は Redmine の操作を自前で実装せず、保守されている CLI に任せる方針になった（devbasex/ai-plugins#5591、#5574）。その CLI がコンテナに無いと使えない。
>
> ## 終わったと言える条件
>
> - `containers/base/Dockerfile` から作ったイメージで、`redmine --version` が通る（base を元にする php などのイメージでも同じ）
> - 版は固定し、配布元の `checksums.txt` で sha256 を確かめてから入れる（同じファイルの `bao` と同じやり方）。amd64 と arm64 の両方で入る
> - 資格情報はイメージに入れない。各利用者が `redmine auth login` で自分のホームの設定に置く
> - 既存のテスト（`tests/containers/`）が通る
>
> ## 参考
>
> - 最新版: v2.20.3（2026-11-30）。配布物は `redmine-cli-linux-{amd64,arm64}.tar.gz` と `redmine-cli_<版>_checksums.txt`
> - 選んだ経緯: devbasex/ai-plugins#5591

（書き手: 不明（Issue #566 の本文。本文の書き方からは利用者か起票者かを決められない）、日付: 2026-12-11）
