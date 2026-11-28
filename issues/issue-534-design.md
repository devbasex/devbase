# 生成物の dev のインスタンス: 既定で user namespace を作れるようにする（#534）

省いた文書: 実装計画（課題 1・公開インタフェース 変わらない・触るファイル 4・設計書を省いていない・準備のリファクタリングをしない）
省いた文書: 実行計画（課題 1・PR 1）

これまで、ホストの userns の制限（`kernel.apparmor_restrict_unprivileged_userns`）を 0 にしても（#533）、Docker の既定の seccomp と AppArmor が dev コンテナの中で user namespace を作る操作を止めていたため、プラグインごとに `compose.yml` へ `security_opt` を書かないと codex のサンドボックス（bubblewrap で読み取り専用の囲いを作る機能）が動かなかった。この設計では、devbase が生成物（`.docker-compose.scale.yml`）の dev のインスタンスへ `seccomp=unconfined` と `apparmor=unconfined` を足し、プロジェクトが自分で書いた種類は足さずに残す。devbase の追加を断りたいプロジェクトは、`compose.yml` に Docker の既定の値を書いて断る。絞った seccomp のプロファイルなど採らなかった案は「決定の記録」に、確かめた一次情報は末尾の「外部の調査」にある。

## 今の姿

何が起きたか・目的・受け入れ条件は要求仕様（[issue-534-requirements.md](./issue-534-requirements.md)、正は #534 の本文と持ち主のコメント）にある。この文書は「どう解くか」と「なぜその解き方か」だけを書く。

```mermaid
flowchart LR
    C[compose.yml<br>プラグインが書く] --> G[generate_scaled_compose]
    G --> B[_build_dev_instance<br>dev-1..N]
    G --> O[dev 以外のサービス<br>コピーして init だけ足す]
    B --> F[(.docker-compose.scale.yml<br>生成物)]
    O --> F
    F -->|-f で単独に渡す| D[docker compose up]
    G -.->|複製の前の dev サービスに 1 回足す<br>_build_scaled_services| S[security_opt]
    S -.-> B
```

- 生成物は `compose.yml` に重ねるファイルではなく、単独で `-f` に渡す（`lib/devbase/commands/container.py`）。dev のインスタンスは dev サービスのディープコピーから作るので、プロジェクトが書いた `security_opt` はそのまま生成物に入る
- `_build_dev_instance`（`lib/devbase/volume/compose.py`）は、コピーした dev サービスへ devbase の設定を足す 1 か所である。今ある足し方はどれも、プロジェクトが同じものを書いていれば残して足さない（`init` は `setdefault`、`extra_hosts` は同じ名前があれば足さない、VS Code Server のボリュームは同じパスがあれば足さない）
- `devbase scale` は `up -d --no-recreate` で、動いている dev のインスタンスを作り直さない。`devbase up` は構成が変わったかどうかによらず、毎回すべてのコンテナを作り直す（`_run_deploy_pipeline` が旧構成で `docker compose down -t0` を打ってから `up` する）

## 文脈と制約

- **Compose は `security_opt` の同じ値の重複を退ける。** 既に 2 つを書いたプラグイン（あるプロジェクトで実施済み）へ同じ値を足すと、`docker compose` が検証で止まり `devbase up` ができなくなる（要求仕様の「今の姿」）
- 同じ種類に値が 2 つ並ぶと後の値が効く。devbase が後ろへ足すと、プラグインが選んだ値を黙って上書きする
- seccomp だけを外すと `unshare -Ur true` は通るが、user namespace の中の `mount` を AppArmor が止める（要求仕様の前提 1）。bubblewrap はマウントを作るので、両方を外す必要がある
- `project.yml` は未知のキーをエラーにする（`lib/devbase/project/config.py` の `_reject_unknown_keys`）。新しいキーを置くと、そのキーを書いたプラグインは古い devbase で動かない
- 確かめのために `devbase up` を打てない。`devbase up` は利用者の動いているコンテナを作り直すので、実際の利用者の環境で打つには利用者の承認が要る（プロジェクトの規則 P3）。生成物を作るところまでをテストで縛り、コンテナでの確かめはマージの後に利用者の承認を得て行う

## 解き方の全体像

この設計では、devbase が生成物の各 dev のインスタンスの `security_opt` の末尾へ `seccomp=unconfined` と `apparmor=unconfined` を足す。ただし、プロジェクトが同じ種類（`=` か `:` より前の語）を既に書いていれば、その種類の値は足さない。

```mermaid
flowchart TD
    A[dev サービスの security_opt] --> K{リストか}
    K -->|無い| N[2 つを入れる]
    K -->|リスト| T[書いた種類を読む<br>= か : の前の語]
    K -->|ほかの形| W[触らず警告]
    T --> S{seccomp を書いたか}
    S -->|書いていない| S1[seccomp=unconfined を後ろへ]
    S -->|書いた| S2[足さない]
    T --> P{apparmor を書いたか}
    P -->|書いていない| P1[apparmor=unconfined を後ろへ]
    P -->|書いた| P2[足さない]
```

この設計では、ほかに次のようにする。

- dev サービスに `extends` があるときは、どちらの種類も足さない。足す種類があれば警告を 1 行出す（決定 2。上の図は `extends` が無い場合である）
- dev 以外のサービスと、`compose.yml` 自体は変えない
- devbase の追加を断り、Docker の既定の制限のままにしたいプロジェクトは、dev サービスの `compose.yml` に `seccomp=builtin` と `apparmor=docker-default`（Docker の既定）を書く。どちらの種類も書いてあるので、devbase はこの変更の後も何も足さない
- 動いている dev コンテナは、利用者が `devbase up` で作り直したときから新しい設定で立つ。`devbase scale` で足したインスタンスだけが先に新しい設定で立つ
- プラグインの作者向けの文書（`docs/plugin-dev/compose-yml-guidelines.md`）に、足す 2 つ・プロジェクトが書いた種類を残す規則・追加の断り方を書く

## 決定の記録

### 決定 1: どのプロジェクトでも codex のサンドボックスが動くよう、dev のインスタンスへ seccomp と AppArmor を外す 2 つを既定で足す

- **質問**: user namespace を作れるようにする設定を、既定で入れるか、プロジェクトの設定で入れるか。入れるなら何を入れるか
- **選んだ案**: 生成物の dev のインスタンスへ、既定で `seccomp=unconfined` と `apparmor=unconfined` を足す
- 採らなかった案: プロジェクトが設定を書いたときだけ入れる（課題 #534 を起票したときに想定していた形。プラグインの作者が知らなければ今と同じく動かず、持ち主の方針「全 dev コンテナで動く」に合わない）
- 採らなかった案: `unshare` などだけを許す絞った seccomp のプロファイルを devbase が持つ（Docker の既定のプロファイルの更新に devbase が追随し続けることになる。AppArmor の側は `mount` を止めるので、どのみち `apparmor=unconfined` は要る）
- 採らなかった案: `seccomp=unconfined` だけを足す（user namespace の中の `mount` を AppArmor が止め、bubblewrap が動かない。要求仕様の前提 1）
- **代償**: dev のインスタンスでは、Docker の既定の seccomp と AppArmor が外れ、コンテナの中から使えるシステムコールとマウントが広がる。dev コンテナに入れる人と道具はこれまでと同じだが、コンテナの中のプロセスから見たカーネルの攻撃面（呼べるシステムコールと作れるマウント）が広がる
- 根拠: Value 1（MVV バージョン 1）

### 決定 2: プラグインの指定を奪わず Compose の検証を止めないよう、プロジェクトが書いた種類は足さない

- **質問**: dev サービスが `security_opt` を自分で書いていたとき、devbase の 2 つとどう重ねるか
- **選んだ案**: 各項目の種類（`=` の前の語。`=` が無ければ `:` の前の語）を読み、`seccomp` を書いていれば `seccomp=unconfined` を、`apparmor` を書いていれば `apparmor=unconfined` を足さない。ほかの種類（`no-new-privileges` など）は残し、その後ろへ足す。リストでない形は触らずに警告を 1 行出す
- 採らなかった案: いつも後ろへ足す（同じ値なら Compose の検証で止まり、別の値ならプラグインの値を黙って上書きする）
- 採らなかった案: 同じ値だけを足さない（`seccomp=/path/profile.json` のような別の値の後ろに足すと、後の値が効いてプラグインの選んだプロファイルが外れる）
- 採らなかった案: プロジェクトの値を devbase の値で置き換える（プラグインが選んだ seccomp・AppArmor のプロファイルを奪う）
- **`extends` がある場合**: dev サービスに `extends` があれば足さず、dev サービスに直接書かれていない種類があれば警告を出す。生成物には `extends` が残り、Compose は継承元の項目の後ろへ dev の項目を並べるので、足すと継承元の制限が外れる（Compose v5.6.1 の `docker compose config` で、別ファイルと同じファイルの継承の結合結果を確かめた。継承元と同じ値は重複がまとめられ、検証を通った）。継承元をたどって種類を集める案は採らない（ファイルのパス・変数の展開・多段の継承を devbase が Compose と同じに解く必要があり、読み違えると制限が黙って外れる）。そのプロジェクトは、必要な値を dev サービスに直接書く
- **代償**: `extends` を使うプロジェクトは、devbase の既定を受けない。また、種類を書いたプロジェクトは、その種類について devbase の既定を受けない。`seccomp` だけを書いたプロジェクトには `apparmor=unconfined` だけが足される
- 根拠: Value 3（MVV バージョン 1）

### 決定 3: 古い devbase でもプラグインが動くよう、追加を断る手段は新しい設定のキーでなく compose.yml の security_opt にする

- **質問**: devbase の追加を断り、Docker の既定の制限のままにしたいプロジェクトは、何を書いて断るか
- **選んだ案**: dev サービスの `compose.yml` に `seccomp=builtin` と `apparmor=docker-default` を書く。決定 2 の規則で、devbase は何も足さない
- 採らなかった案: `project.yml` に追加を断るキーを足す（`project.yml` は未知のキーをエラーにするので、そのキーを書いたプラグインは古い devbase で `up` できない）
- 採らなかった案: 環境変数で断る（利用者の端末ごとの設定になり、プロジェクトごとに断るという問いに合わない）
- 採らなかった案: dev サービスに `x-` で始まる独自のキーを置く（devbase だけが読む約束を compose に増やす。値の意味を Docker の文書で引けない）
- **代償**: 断るには、プラグインの作者が Docker の既定の値の名前（`builtin`・`docker-default`）を知っている必要がある。`seccomp=builtin` は古い Compose で受け付けられるかを確かめていない（「未確認のまま残ること」）
- 根拠: Value 3（MVV バージョン 1）

### 決定 4: 隔離を緩める範囲を絞るため、dev 以外のサービスへは足さない

- **質問**: db などの dev 以外のサービスにも足すか
- **選んだ案**: 足さない。dev 以外のサービスの `security_opt` は `compose.yml` のまま写す
- 採らなかった案: すべてのサービスへ足す（user namespace を作る道具を使うのは利用者が入る dev コンテナで、db などに緩める理由が無い）
- **代償**: dev 以外のサービスで user namespace が要るときは、プラグインが自分で書く
- 根拠: Value 3（MVV バージョン 1）

### 決定 5: 利用者の作業を止めないよう、動いているコンテナは devbase が作り直さず、利用者の `devbase up` から効かせる

- **質問**: 更新した後、動いている dev コンテナへいつ効かせるか
- **選んだ案**: devbase は何も作り直さない。`devbase up` で作り直したときから効く。`devbase scale` は今と同じく `--no-recreate` で、足したインスタンスだけが新しい設定で立つ。`CHANGELOG.md` に「`devbase up` で作り直すまで効かない」と書く
- **代償**: 動いている dev コンテナは、利用者が次に `devbase up`（TUI の「再起動 (up)」も含む）を打つまで、user namespace を作れないままである。`CHANGELOG.md` に、効かせるには `devbase up` で作り直すことを書く
- この変更は、`devbase up` で作業を失う経路を増やさない。`devbase up` は、この変更の前から毎回、旧構成で `docker compose down -t0` を打ってから `up` するので、構成が変わったかどうかによらずプロジェクトの dev コンテナをすべて作り直す（`lib/devbase/commands/container.py` の `_run_deploy_pipeline`）。ボリュームの外の変更と動いているプロセスが消えることは、どの `devbase up` でも同じである（`CHANGELOG.md` の既存の項目にも「`devbase up` でコンテナを作り直すたびに消える」とある）
- 採らなかった案: 構成の変わる dev コンテナがあるときに、`devbase up` が作り直す旨を出して確認を取るか、警告を出す（`devbase up` は構成が変わらなくても毎回作り直すので、この変更のときだけ確認や警告を出しても失う作業は変わらない。毎回の作り直しへの確認は、この課題の目的の外である）
- 採らなかった案: 更新の後に devbase が dev コンテナを作り直す（動いている作業を止める。`devbase up` は利用者の承認が要る操作である）
- **代償**: `devbase scale` の後は、同じプロジェクトに設定の違う dev のインスタンスが並ぶことがある（足したものだけが user namespace を作れる）
- 根拠: P3（MVV バージョン 1）

## 影響と危険

- **働く範囲**: このリポジトリの生成物を使うすべてのプロジェクトの dev のインスタンス。ローカルとリモートの docker context の両方（生成の経路が同じ）
- **プロジェクトごとに違うもの**: devbase の追加を断るかどうかと別の値は、プラグインの `compose.yml` の `security_opt` で受ける。devbase の引数と設定のキーは増やさない
- **当たるモード**: `devbase up`・`devbase scale`・リモートの `devbase up`（生成物を作る経路のすべて）
- dev のインスタンスの制限が外れる（決定 1 の代償）。利用者には `CHANGELOG.md` で、プラグインの作者には `compose-yml-guidelines.md` で、制限が外れることと追加の断り方を伝える
- 既に 2 つを書いたプラグインは、生成物の dev のインスタンスが今と同じになる（決定 2）
- macOS の Docker Desktop など AppArmor の無いカーネルで `apparmor=unconfined` がコンテナの作成を止めないことは、Linux でしか確かめていない（「未確認のまま残ること」）。止める端末では、すべての dev コンテナが立たなくなる
- 同じファイル（`lib/devbase/volume/compose.py`）を触る開いた Pull Request は無い（2026-11-28、開いた #530 の差分に無い。実装の前に見直す）

## テスト設計

| 受け入れ条件・不変条件 | どの振る舞いで縛るか | どう壊したら落ちるべきか |
| --- | --- | --- |
| 1 | `security_opt` の無い dev で生成し、`dev-1`・`dev-2` の値を見る | 足す処理を消す・順を変える・片方だけ足す |
| 2 | `db` に `security_opt` が無い・ある構成で生成し、`db` の値を見る | dev 以外にも足す |
| 3 | dev に 2 つを書いて生成し、同じ 2 つだけであることを見る | 同じ値を重ねる |
| 4 | dev に `no-new-privileges:true` だけを書き、順を見る | 前へ足す・既存を消す |
| 5 | dev に `seccomp=/path/profile.json` だけ、`apparmor=foo` だけを書く | 種類を見ずに値で比べる・既存を置き換える |
| 6 | dev に `seccomp:unconfined` を書く | `=` だけで種類を読む |
| 7 | dev に `seccomp=builtin`・`apparmor=docker-default` を書く | 既定の値を見落として足す |
| 8 | dev の `security_opt` を文字列にして生成し、値と警告を見る | 例外で生成が止まる・値を書き換える |
| 14・決定 2（`extends`） | `extends` の 3 つの書き方で生成し、値が足されないことと警告を見る。両方の種類を直接書いた場合は警告が出ないことを見る | `extends` を見ずに足す・常に警告する |
| 9 | `docker_home` と `remote=True` を渡して生成する | リモートの経路で足さない |
| 10 | 既存の `cmd_scale` のテストが `--no-recreate` を渡すことを確かめる（変えない） | `--no-recreate` を外す |
| 3（Compose の検証） | 実装の確かめで、一時のディレクトリの生成物へ `docker compose config` を打つ（テストには入れない。テストが実の docker に触らないため） | — |

## どこを変えるか

レビューの単位は #534 の 1 つ、リファクタリングの時機は TDD のステップだけ（実装計画を省いたため）。

詳細設計は別ファイル（[issue-534-design-detail.md](./issue-534-design-detail.md)）にした。新設する関数が 3 つあるため。

## 設計の結果

| 課題 | 扱い | 統合先 | 触るファイル |
| --- | --- | --- | --- |
| #534 | 実装する | — | `lib/devbase/volume/compose.py`、`docs/plugin-dev/compose-yml-guidelines.md`、`CHANGELOG.md`、`tests/volume/test_compose_security_opt.py`（新設） |

## 未確認のまま残ること

| 項目 | 内容 |
| --- | --- |
| macOS の Docker Desktop での `apparmor=unconfined` | AppArmor の無い VM でコンテナの作成を止めないか。リリース後テストで、macOS の端末の `devbase up` の後に確かめる |
| 古い Compose の `seccomp=builtin` | Compose v5.6.1 は `builtin` を特別な名前として扱う（PRD2）。いつの版から扱うかは確かめていない。追加を断る書き方を使ったプラグインが古い Compose で止まったときに分かる。文書には確かめた版を書く |
| 作り直した dev コンテナでの codex | 受け入れ条件 13。利用者の承認（P3）を得て `devbase up` で作り直したときに分かる |

## 外部の調査

| 種類 | 調べるか | 理由 |
| --- | --- | --- |
| 標準・仕様 | 調べる | `security_opt` の重複と種類の読み方は Compose と Docker の実装が決める |
| 主要な製品 | 調べる | Docker CLI と Docker Compose の扱いを、手元の版と一次情報のソースで確かめる |
| ライブラリとサービス | 調べない | 新しい依存を足さない |

### 標準・仕様

| # | 標準・仕様 | 何を定めているか | 設計への反映 | 出典 |
| --- | --- | --- | --- | --- |
| STD1 | Compose の検証（Docker Compose v5.6.1） | `security_opt` の同じ値の重複を `items at 0 and 1 are equal` で退ける | 決定 2（同じ値を重ねない） | `docker compose -f c.yml config`、確かめた端末（2026-11-28） |

### 主要な製品

| # | 製品 | どう解いているか | 設計への反映 | 出典 |
| --- | --- | --- | --- | --- |
| PRD1 | Docker CLI（`parseSecurityOpts`） | 項目を `=` で分け、分けられなければ `:` で分ける。`seccomp` の `builtin` と `unconfined` は特別な名前で、それ以外はファイルとして読む | 決定 2（種類の読み方）・決定 3（`builtin`） | https://raw.githubusercontent.com/docker/cli/master/cli/command/container/opts.go（2026-11-28） |
| PRD2 | Docker Compose（`pkg/compose/create.go`） | 同じく `=` の後に `:` で分け、`seccomp` の `unconfined` と `builtin` 以外をプロジェクトのディレクトリから読む | 決定 2・決定 3 | https://raw.githubusercontent.com/docker/compose/main/pkg/compose/create.go（2026-11-28） |
| PRD3 | Docker 29.9.2（確かめた端末: Ubuntu 24.04・Docker 29.9.2・Compose v5.6.1、AppArmor・seccomp が有効） | 既定ではコンテナの中の `unshare -Ur true` が止まる。`seccomp=unconfined` だけでは user namespace の中の `mount` が止まり、2 つを付けると通る。同じ種類の値は後のものが効き、`seccomp=builtin`・`apparmor=docker-default` で既定に戻る | 決定 1・決定 2・決定 3 | `docker run --rm --pull never --security-opt … devbase-base:latest`・`docker compose run`、確かめた端末（2026-11-28） |

### 確かめられなかったこと

| 対象 | 試した手段 | 結果と理由 |
| --- | --- | --- |
| Compose が `seccomp=builtin` を扱い始めた版 | 試していない | 手元の版（v5.6.1）とソースの今の版だけを読んだ |
| macOS の Docker Desktop での `apparmor=unconfined` | 試していない | 手元に macOS の端末が無い |

調べた量: 候補 3 件・取得の試み 4 回。
