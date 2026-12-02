# dev のインスタンスの security_opt（user namespace を作れるようにする）

## 概要

devbase は、生成物（`.docker-compose.scale.yml`）の各 dev のインスタンス（`dev-1`〜`dev-N`）の `security_opt` へ、
**`seccomp=unconfined` と `apparmor=unconfined` を既定で足す。** Docker の既定の seccomp と AppArmor が止めている
user namespace の作成と、その中の `mount` を、dev コンテナの中で使えるようにするためである。これにより、
プラグインが何も書かなくても、codex のサンドボックス（bubblewrap で読み取り専用の囲いを作る機能）など
user namespace を作る道具が dev コンテナの中で動く。

足すのは、dev サービスに書かれていない種類だけである。プラグインが `compose.yml` に書いた `security_opt` の値は
変えず、消さない。dev サービスに `extends` があるときは何も足さない。dev 以外のサービスには触らない。

プラグインの作者向けの書き方（足す 2 つ・書いた種類を残す規則・追加の断り方）は
[compose.yml ガイドラインの「8. dev サービスの security_opt」](../plugin-dev/compose-yml-guidelines.md#8-dev-サービスの-security_opt)
にある。

## 用語

生成物・開発サービス名・dev のインスタンス・`security_opt` の種類の定義は
[用語集: Compose の構成（`compose`）](../glossary.md#compose-の構成compose) にある。この文書の「dev サービス」は、
`compose.yml` の開発サービス名のサービスを指す。`extends` は、`compose.yml` で別のサービスの定義（継承元）を
引き継ぐ Compose の指定である。

## コンテキスト

変更は Compose の構成（`compose`）のコンテキストに閉じる。生成物を作る `lib/devbase/volume/compose.py` の
`generate_scaled_compose` の中で決まり、生成物を `docker compose` へ渡す側（`lib/devbase/commands/container.py`）は
変えていない。

## 背景

ホストの userns の制限（`kernel.apparmor_restrict_unprivileged_userns`）を 0 にしても
（[ホストの userns の制限](host-userns.md)。`devbase userns`）、Docker の既定の seccomp と AppArmor が、
コンテナの中で user namespace を作る操作を止める。seccomp だけを外すと `unshare -Ur true` は通るが、
user namespace の中の `mount` を AppArmor が止めるので、bubblewrap には両方を外すことが要る。
これまでは、サンドボックスを使いたいプラグインがそれぞれ `compose.yml` に `security_opt` を書く必要があり、
書く必要を知らない作者は動かない理由にたどり着けなかった（#534）。

設計で決めたことと理由:

- **既定で足す。** プロジェクトが設定したときだけ足す形では、知らない作者のプロジェクトで今と同じく動かない。
  `unshare` などだけを許す絞った seccomp のプロファイルを devbase が持つ形は採らない。Docker の既定のプロファイルの
  更新に追随し続けることになり、AppArmor の側は `mount` を止めるので、どのみち `apparmor=unconfined` が要る
- **書かれた種類は足さない。** Compose は `security_opt` に同じ値が 2 つあると検証で止まり（`items at 0 and 1 are equal`）、
  同じ種類に別の値が並ぶと後の値が効く。いつも足すと、同じ値を書いたプラグインで `docker compose` が止まり、
  別の値を書いたプラグインの指定を黙って上書きする
- **`extends` のある dev サービスには足さない。** 生成物には `extends` が残り、Compose は継承元の項目の後ろへ dev サービスの
  項目を並べる。足すと継承元で掛けた制限が外れる。継承元をたどって種類を集める形は採らない。ファイルのパス・変数の展開・
  多段の継承を Compose と同じに解く必要があり、読み違えると制限が黙って外れるためである
- **追加の断り方は `compose.yml` の `security_opt` にする。** `project.yml` は未知のキーをエラーにするので、断るキーを
  足すと、そのキーを書いたプラグインが古い devbase で動かなくなる。環境変数は利用者の端末ごとの設定になり、
  プロジェクトごとに断る形に合わない
- **dev 以外のサービスには足さない。** user namespace を作る道具を使うのは利用者が入る dev コンテナで、db などの隔離を
  緩める理由が無い
- **動いているコンテナは作り直さない。** 利用者が次に `devbase up` で作り直したときから効く。`devbase up` は
  この変更の前から毎回すべてのコンテナを作り直すので、この変更のために確認や警告を足していない

## 対象範囲

- 生成物の dev のインスタンスへ `seccomp=unconfined` と `apparmor=unconfined` を足す規則
- dev サービスが `security_opt` を自分で書いた場合（同じ値・別の値・ほかの種類・`:` の区切り・リストでない形）と、
  `extends` がある場合の扱い
- ローカルとリモートの docker context の両方（生成の経路が同じ）

含まない:

- ホストの sysctl の変更（[ホストの userns の制限](host-userns.md) の `devbase userns`）
- 絞った seccomp のプロファイル
- `systempaths=unconfined`・`label=disable`・`privileged` など、ほかの制限を外すこと
- 利用者が自分の端末だけで追加を止める設定。追加を断るかはプラグインの作者が決める
- 動いているコンテナを作り直すこと
- bubblewrap を base イメージに入れること

## 構成要素

| 要素 | 置き場所 | 責務 |
| --- | --- | --- |
| `USERNS_SECURITY_OPT` | `lib/devbase/volume/compose.py` | 足す 2 つの項目の定数（`('seccomp=unconfined', 'apparmor=unconfined')`）。この順で足す |
| `_security_opt_kind(item)` | 同上 | 1 項目の種類を返す |
| `_security_opt_kinds(existing)` | 同上 | リストの文字列の項目の種類を集める。文字列でない項目は飛ばす |
| `_add_userns_security_opt(service)` | 同上 | dev サービスへ、書かれていない種類の項目を後ろへ足す。足せないときに警告を出す |
| `_build_scaled_services` | 同上 | dev サービスのディープコピーへ `_add_userns_security_opt` を 1 回当ててから、`_build_dev_instance` で各 dev のインスタンスへ複製する |

```mermaid
flowchart LR
    C[compose.yml<br>プラグインが書く] --> G[generate_scaled_compose]
    G --> S[_build_scaled_services]
    S -->|dev サービスのコピーに 1 回| A[_add_userns_security_opt]
    A --> B[_build_dev_instance<br>dev-1..N]
    S --> O[dev 以外のサービス<br>security_opt に触らない]
    B --> F[(.docker-compose.scale.yml<br>生成物)]
    O --> F
```

## 仕様

### 種類の読み方

`security_opt` の 1 項目の種類は、Docker CLI と Compose が `--security-opt` の値をキーと値に分ける規則に合わせて読む。
前後の空白は除く。

| 項目の形 | 種類 | 例 |
| --- | --- | --- |
| `=` を含む | 最初の `=` より前 | `label=type:x` → `label` |
| `=` を含まず `:` を含む | 最初の `:` より前 | `seccomp:unconfined` → `seccomp`、`no-new-privileges:true` → `no-new-privileges` |
| どちらも含まない | 項目そのもの | `no-new-privileges` → `no-new-privileges` |

### 足し方

dev サービスの `security_opt` の形と、書かれた種類で決まる（`extends` が無い場合）。

| dev サービスの `security_opt` | 書かれた種類 | 生成物の dev のインスタンス |
| --- | --- | --- |
| 無い（キーが無いか `null`） | — | `["seccomp=unconfined", "apparmor=unconfined"]` |
| リスト | どちらも無い（例 `["no-new-privileges:true"]`） | 元の項目の後ろに 2 つ（`["no-new-privileges:true", "seccomp=unconfined", "apparmor=unconfined"]`） |
| リスト | `seccomp` だけ（例 `["seccomp=/path/profile.json"]`） | 元の項目の後ろに `apparmor=unconfined` |
| リスト | `apparmor` だけ | 元の項目の後ろに `seccomp=unconfined` |
| リスト | 両方（例 `["seccomp=unconfined", "apparmor=unconfined"]`・`["seccomp=builtin", "apparmor=docker-default"]`） | 元のまま |
| リストでない形（文字列など） | — | 元のまま。警告を 1 行出す |

dev サービスに `extends` があるときは、上の表で足す項目がある場合も何も足さず（`security_opt` のキーも作らない）、
警告を 1 行出す。両方の種類が dev サービスに直接書かれていれば、足す項目が無いので警告も出さない。

`security_opt` は複製の前の dev サービスに 1 回だけ当てる。どの dev のインスタンスにも同じ値が入り、警告は
dev のインスタンスの数によらず 1 行である。

### 警告

| 場面 | 警告（`logger.warning`） |
| --- | --- |
| `security_opt` がリストでない | `security_opt の形式 (<型名>) を解釈できないため、seccomp=unconfined と apparmor=unconfined を足せませんでした` |
| `extends` があり、足す項目がある | `dev サービスに extends があり、継承元の security_opt を確かめられないため、<足さなかった値> を足していません。必要な値は dev サービスの security_opt に直接書いてください` |

どちらも生成を止めない。リストでない値はそのまま生成物に入るので、続く `docker compose` が検証で止まり、
`devbase up` は `docker compose` が失敗したときの扱いで終わる。

### 常に成り立つ条件

| # | 条件 | 破れたときの扱い |
| --- | --- | --- |
| I1 | dev 以外のサービスの `security_opt` は `compose.yml` のまま（無ければ無い）である | `tests/volume/test_compose_security_opt.py` が落ちる |
| I2 | プラグインが書いた `security_opt` の項目は、順も値も変えずに生成物へ残る | 同上 |
| I3 | dev サービスに書かれた種類（`seccomp`・`apparmor`）の項目を、devbase は足さない。同じ値が重なることはない | 同上 |
| I4 | `extends` のある dev サービスには、devbase は何も足さない | 同上 |

### 追加の断り方

Docker の既定の制限のままにしたいプロジェクトは、dev サービスに Docker の既定の値を書く。どちらの種類も書かれて
いるので、devbase は何も足さない。

```yaml
services:
  dev:
    security_opt:
      - seccomp=builtin
      - apparmor=docker-default
```

`seccomp` の `builtin` と `unconfined` は、Docker CLI と Compose がファイルでなく特別な名前として扱う値である。
ただし Compose が `builtin` を特別な名前として扱うのは v2.33 以降で、v2.32 以前は `builtin` をプロファイルのファイルのパスとして読み、
dev コンテナを作れない（`opening seccomp profile (builtin) failed`。`docker compose config` は通る）。Docker 29.9.2 で、Compose v2.12.2〜v2.32.4 が失敗し、
v2.33.1・v2.34.0・v2.35.1・v2.39.4・v5.6.1 が受け付けることを確かめた（#534 のリリース後テスト）。`unconfined` はどの版でも受け付ける。

`extends` を使う dev サービスで user namespace が要り、2 つの制限を外してよいときは、dev サービスの `security_opt` に
`seccomp=unconfined` と `apparmor=unconfined` を直接書く。直接書いた値は継承元の同じ種類の値より後ろに並び、
継承元の値より優先される。継承元に同じ値があっても、Compose v5.6.1 の `docker compose config` は重複をまとめて検証を通す。

## データ・設定

devbase の設定のキーと環境変数は増やしていない。入力はプラグインの `compose.yml` の dev サービスの `security_opt` と
`extends` だけである。そのため、古い devbase と新しいプラグイン、新しい devbase と古いプラグインのどちらの組み合わせでも、
`compose.yml` はこれまでどおり読める。ただし、devbase の追加を当てにして `security_opt` を書かなくなったプラグインは、
古い devbase ではサンドボックスが動かない。

## セキュリティ

dev のインスタンスでは、Docker の既定の seccomp と AppArmor の制限が無くなる。dev コンテナに入れる人と道具は
これまでと同じだが、コンテナの中のプロセスから呼べるシステムコールと作れるマウントが広がる。制限を外すのは
dev のインスタンスだけで、dev 以外のサービスは変えない。このことと追加の断り方は、`CHANGELOG.md` と
[compose.yml ガイドライン](../plugin-dev/compose-yml-guidelines.md#8-dev-サービスの-security_opt) に書いてある。

## 運用

- 動いている dev コンテナは、`devbase up`（TUI の「再起動 (up)」も含む）で作り直すまで今の設定のままである。
  作り直す時期は利用者が決める
- `devbase scale` は `up -d --no-recreate` で動いているコンテナを作り直さず、足したインスタンスだけが新しい設定で立つ。
  同じプロジェクトに、user namespace を作れるインスタンスと作れないインスタンスが並ぶことがある
- コンテナの中で user namespace を作るには、ホストの `kernel.apparmor_restrict_unprivileged_userns` が 0 であること
  （キーの無いカーネルでは要らない）も要る。`devbase userns status` で確かめ、`devbase userns apply` で変える（[ホストの userns の制限](host-userns.md)）
- `compose.yml` に既に 2 つを書いたプロジェクトは、生成物の dev のインスタンスがこれまでと同じになる

### 未確認のまま残ること

次の項目は、確定の時点で確かめていなかった。結果が出たものは「結果」の列に書く。

| 項目 | 内容 | 外れたときの影響と避け方 | 結果 |
| --- | --- | --- | --- |
| 作り直した dev コンテナでの動作（受け入れ条件 13） | `extends` と `security_opt` を書いていないプロジェクトの dev コンテナを `devbase up` で作り直し、ホストの制限が 0 の Linux の端末で、コンテナの中の `unshare -Ur true` と `codex sandbox -- true` が終了コード 0 になること。リリースの後、利用者が `devbase up` を承認したときに確かめる | 生成物の中身まではテストで縛っている。動かなければ、足した 2 つ以外に要る制限がある | 満たした（2026-11-29。4 つのプロジェクトを作り直し、7 つの dev コンテナで両方 0） |
| macOS の Docker Desktop での `apparmor=unconfined` | AppArmor の無いカーネル（Docker Desktop の VM など）で、`apparmor=unconfined` がコンテナの作成を止めないこと。AppArmor が有効な Linux の端末でだけ確かめた。リリースの後、macOS の端末で確かめる | 止める端末では、`security_opt` を書いていないプロジェクトの `devbase up` が dev コンテナを作れずに失敗する。プラグインの作者が `apparmor=docker-default` を書けば、devbase は `apparmor=unconfined` を足さない | 止めない（2026-11-29、#545。Docker Desktop・Engine 29.4.3・Compose v5.1.4 の端末で、生成物と同じ 2 つを持つ一時のプロジェクトを `docker compose run` で作れ、中の `unshare -Ur true` と `codex sandbox -- true` が 0。実の `devbase up` での確かめと、Colima・OrbStack は未確認） |
| 古い Compose の `seccomp=builtin` | Compose が `builtin` を特別な名前として扱い始めた版。Compose v5.6.1 とソースの今の版だけを確かめた | 追加を断る書き方を使ったプラグインが、古い Compose で止まり得る | 外れた: Compose v2.32 以前は dev コンテナを作れない（上の「追加を断る書き方」）。v2.33 以降は受け付ける |

## テスト観点

`tests/volume/test_compose_security_opt.py`（生成物を一時のディレクトリに作り、中身を見る。実の docker に触らない）:

- dev サービスに `extends` と `security_opt` が無いとき、各 dev のインスタンスの `security_opt` が
  `["seccomp=unconfined", "apparmor=unconfined"]` であること（受け入れ条件 1）
- dev 以外のサービスの `security_opt` が、無ければ無く、あれば `compose.yml` と同じであること（受け入れ条件 2・I1）
- dev サービスに 2 つを書いたとき、同じ 2 つだけで値が重ならないこと（受け入れ条件 3・I3）
- `["no-new-privileges:true"]` を書いたとき、`["no-new-privileges:true", "seccomp=unconfined", "apparmor=unconfined"]` の
  順であること（受け入れ条件 4・I2）
- `seccomp` か `apparmor` の片方の種類だけを別の値で書いたとき、その種類を足さず、もう片方だけを足すこと（受け入れ条件 5）
- `seccomp:unconfined` のように `:` で区切ったとき、`seccomp` の種類を書いたものとして扱うこと（受け入れ条件 6）
- `seccomp=builtin`・`apparmor=docker-default` を書いたとき、何も足さないこと（受け入れ条件 7）
- `security_opt` がリストでないとき、値をそのまま残し、警告を 1 行出して生成が終わること（受け入れ条件 8）
- リモートの docker context の経路（`docker_home` と `remote=True`）でも、同じ規則で足すこと（受け入れ条件 9）
- `extends` があり、`security_opt` が無い・片方の種類だけ・ほかの種類だけのとき、何も足さず警告を 1 行出すこと。
  両方の種類を直接書いたときは警告を出さないこと（受け入れ条件 14・I4）
- 警告が dev のインスタンスの数によらず 1 行であること
- `_security_opt_kind`・`_security_opt_kinds`・`_add_userns_security_opt` の単体の振る舞い（種類の読み方の表、文字列でない
  項目を飛ばすこと）

`tests/commands/test_container_scale_order.py`:

- `devbase scale` が `up -d --no-recreate` を渡し、動いている dev のインスタンスを作り直さないこと（受け入れ条件 10）

手動の確認:

- 一時のディレクトリに作った生成物へ `docker compose -f .docker-compose.scale.yml config` を打ち、dev サービスに 2 つを
  書いた構成でも検証が通ること（受け入れ条件 3。テストは実の docker に触らないため手で打つ）
- 受け入れ条件 13（作り直した dev コンテナで `unshare -Ur true` と `codex sandbox -- true` が通ること）は、
  リリース後テストで Linux の端末で確かめた（上の「未確認のまま残ること」）
- macOS の Docker Desktop で `apparmor=unconfined` がコンテナの作成を止めないことは、一時のプロジェクトで確かめた。
  **未確認**: 実の `devbase up` での確かめと、Colima・OrbStack（#545）

## 関連リンク

- [compose.yml ガイドラインの「8. dev サービスの security_opt」](../plugin-dev/compose-yml-guidelines.md#8-dev-サービスの-security_opt)（プラグインの作者向けの書き方）
- [ホストの userns の制限](host-userns.md)（ホストの sysctl の側）
- [付随サービス群の後からの起動・停止（Compose の profiles）](compose-profiles.md)（生成物の作り方）
- [開発サービス名の読み方](dev-service-name.md)（dev サービスの名前）
- [トラブルシューティング](../user/troubleshooting.md)（codex のサンドボックスが動かないとき）
- 一次情報: Docker CLI の `parseSecurityOpts`（`cli/command/container/opts.go`）、Docker Compose の `pkg/compose/create.go`
- 課題: devbasex/devbase#534、実装 PR: devbasex/devbase#541
