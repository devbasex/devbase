## 何が起きたか

2026-11-28、devbase の dev コンテナの中で、codex のサンドボックス（bubblewrap でファイルを読み取り専用にした囲いを作り、その中で命令を動かす機能）が動かなかった。ホストの userns の制限（sysctl の `kernel.apparmor_restrict_unprivileged_userns`。1 のとき、AppArmor が特権の無いプロセスによる user namespace の作成を止める）を、#533 で 0 にした後も同じだった。

原因は、Docker がコンテナに既定で掛けている 2 つの制限（seccomp と AppArmor）だった。この 2 つが、サンドボックスが内部で使う Linux の分離の仕組み（user namespace）を作る操作を止めていた。確かめた端末（Ubuntu 24.04・Docker 29.9.2・Compose v5.6.1、AppArmor と seccomp が有効）では、次のとおりだった。

- `docker run --rm --entrypoint bash devbase-base:latest -c 'unshare -Ur true'` は `Operation not permitted` で失敗した
- `--security-opt seccomp=unconfined --security-opt apparmor=unconfined` を付けると通った

これまでは、サンドボックスを使いたいプロジェクトが、それぞれプラグインの `compose.yml` に `security_opt`（この 2 つの制限を外す指定）を書く必要があった。書いたプロジェクトが 1 つあり、その dev コンテナでは `codex sandbox -- cat /etc/hostname` が通った。`touch /tmp/...` は `Read-only file system` で拒まれ、読み取り専用の囲いが効いていた。書いていない dev コンテナでは、同じ `codex sandbox` が `bwrap: No permissions to create a new namespace` で失敗した。

リポジトリの持ち主は、devbase が生成する compose（`.docker-compose.scale.yml`）の dev のインスタンスへ `security_opt: [seccomp=unconfined, apparmor=unconfined]` を自動で足す方向で進めると決めた（#534 のコメント、2026-11-28）。

## 種類

機能追加（生成物の dev のインスタンスへ devbase が足すものが増える）

## 今の姿

この文書の呼び名:

| 呼び名 | 指すもの |
| --- | --- |
| 生成物 | `devbase up` と `devbase scale` が、プロジェクトの `compose.yml` から作る `.docker-compose.scale.yml` |
| dev サービス | `compose.yml` の開発用のサービス（既定の名前は `dev`。`DEV_SERVICE_NAME` で変えられる） |
| dev のインスタンス | 生成物の中で、dev サービスをコンテナの数だけ複製した `dev-1`〜`dev-N`。dev コンテナは、この dev のインスタンスから起動する |
| 種類 | `security_opt` の各項目の、`=` か `:` より前の語（`seccomp`・`apparmor`・`no-new-privileges` など） |
| `extends` | `compose.yml` で、別のサービスの定義（継承元）を引き継ぐ指定 |

- devbase は生成物だけを `-f` で渡して `docker compose` を打つ（`lib/devbase/volume/compose.py` の `generate_scaled_compose`）
- dev のインスタンスは、dev サービスをコピーしたものに、devbase が `init: true`・ボリューム・環境変数・`host.docker.internal:host-gateway` を足したものである。プロジェクトが同じものを自分で書いていれば、その指定を残して足さない（`init` は `setdefault`、`extra_hosts` は同じ名前があれば足さない）
- dev 以外のサービス（db など）は、コピーして `init: true` を足すだけで、`security_opt` には触らない
- `devbase scale` は `up -d --no-recreate` で、足したインスタンスだけを作り、動いているコンテナを作り直さない。`devbase up` は構成が変わったかどうかによらず、毎回旧構成で `docker compose down` を打ってから `up` し、すべてのコンテナを作り直す
- Compose は `security_opt` に同じ値が 2 回あると、検証で止まる（確かめた端末で `services.a.security_opt items at 0 and 1 are equal`）。同じ種類に別の値が並ぶと、後の値が効く（同じ端末で、`seccomp=unconfined` の後に `seccomp=builtin` を置くと `unshare` が止まった）。そのため、無条件に足すと次の 2 つが起きる
  - 既に同じ値を書いたプロジェクトでは、`docker compose` が止まる
  - 別の値を書いたプロジェクトでは、devbase の値が後ろで効き、プロジェクトの値が黙って無効になる

## 何を足すか・変えるか

| | これまで | この変更の後 |
| --- | --- | --- |
| `security_opt` の無い dev サービス（`extends` が無い） | dev のインスタンスにも無い。Docker の既定の seccomp と AppArmor で動く | dev のインスタンスに `seccomp=unconfined` と `apparmor=unconfined` が入る |
| dev サービスが `seccomp` か `apparmor` の種類を自分で書いた（`extends` が無い） | そのままコピーする | 書いた種類はそのまま残し、devbase はその種類を足さない。書いていない種類だけを足す |
| dev サービスがほかの種類（`no-new-privileges` など）だけを書いた（`extends` が無い） | そのままコピーする | そのまま残し、後ろに 2 つを足す |
| dev サービスに `extends` がある | そのままコピーする | devbase は何も足さない。dev サービスに直接書かれていない種類（`seccomp`・`apparmor`）があれば、警告を 1 行出す。理由は下の段落にある |
| dev 以外のサービス | 触らない | 触らない |
| devbase の追加を断り、Docker の既定の制限のままにしたいプロジェクト | 何もしなくてよい | dev サービスの `compose.yml` に Docker の既定の値（`seccomp=builtin`・`apparmor=docker-default`）を書く |

この変更の後も `extends` のある dev サービスに足さないのは、継承元で掛けた seccomp・AppArmor の制限を外さないためである。生成物には `extends` が残り、Compose は継承元の項目の後ろへ dev サービスの項目を並べる。同じ種類は後の値が効くので、devbase が足すと継承元の値が無効になる。この変更の後の devbase は、継承元に何が書かれているかを確かめない。そのため、継承元に `security_opt` が無くても足さないようにする。必要な値はプラグインの作者が dev サービスの `security_opt` に直接書く（設計書の決定 2）。

## 今の利用者への影響と互換

- 動いている dev コンテナは、`devbase up` で作り直すまで今のまま動く。作り直すと、ホストの `kernel.apparmor_restrict_unprivileged_userns` が 0（#533 の `devbase init` か `devbase userns apply` で済む）なら、サンドボックスが使えるようになる。ただし、dev サービスに `extends` があるプロジェクトには devbase が足さない
- `devbase up` は動いているコンテナを作り直して作業を止め得る。作り直す時期は利用者が決める。開発チームや AI が利用者の環境で打つときは、利用者の承認を取る（プロジェクトの規則 P3）
- 作り直す前に `devbase scale` でコンテナを足すと、足したコンテナだけがサンドボックスを使える。同じプロジェクトに、使えるコンテナと使えないコンテナが並ぶ
- `compose.yml` に既に 2 つを書いたプロジェクトは、dev のインスタンスがこれまでと同じになる
- devbase の設定のキーは増やさない。そのため、古い devbase と新しいプラグイン、新しい devbase と古いプラグインのどちらの組み合わせでも、`compose.yml` はこれまでどおり読める。ただし、devbase の追加を当てにして `security_opt` を書かなくなったプラグインは、古い devbase ではサンドボックスが動かない

## なぜ困るか

これまでは、プロジェクトごとにプラグインの `compose.yml` へ `security_opt` を書かないと、コンテナの中でサンドボックスなど user namespace を作る道具が動かなかった。書く必要を知らないプラグインの作者は、ホストの設定（#533）を入れても動かない理由にたどり着けなかった。

## 目的

- この変更により、どのプロジェクトの dev コンテナでも、プラグインが何も書かなくても、user namespace を作る道具（codex のサンドボックスなど）が動くようにする。例外は dev サービスに `extends` があるプロジェクトである。この変更の後も、そのプロジェクトには devbase が何も足さず、必要な指定はプラグインの作者が dev サービスに直接書く
- この変更の後も、プラグインが自分で書いた `security_opt` を devbase が上書きしないようにする。devbase の追加を断りたいプロジェクトは、`compose.yml` だけで断れるようにする
- dev 以外のサービスの制限は、この変更の後も変えない

## 対象範囲

含む:
- 生成物の dev のインスタンスへ `seccomp=unconfined` と `apparmor=unconfined` を足すこと（dev サービスに `extends` がある場合は足さない）
- dev サービスが `security_opt` を自分で書いた場合の扱い（同じ値・別の値・ほかの種類・リストでない形）
- 追加の断り方を、プラグインの作者向けの文書（`docs/plugin-dev/compose-yml-guidelines.md`）に書くこと
- 利用者に見える変更として `CHANGELOG.md` に書くこと（実装の Pull Request）

含まない:
- ホストの sysctl を変えること（#533 で済んだ）
- `unshare` などだけを許す、絞った seccomp のプロファイルを devbase が持つこと（理由は設計書の決定の記録に書く）
- `systempaths=unconfined`・`label=disable`・`privileged` など、ほかの制限を外すこと
- 利用者が自分の端末だけで devbase の追加を止める設定（環境変数など）。追加を断るかはプラグインの作者が決める。断りたい利用者はプラグインの作者に頼む
- 動いているコンテナを作り直すこと。確かめのために `devbase up` を打つこと（P3）
- bubblewrap を base イメージに入れること（base イメージの道具を変えるには人の承認が要る。プロジェクトの規則 P1）

## 前提

- 前提 1: dev コンテナの中で user namespace を作るには、ホスト（コンテナが動くカーネル）の `kernel.apparmor_restrict_unprivileged_userns` が 0 であること（キーの無いカーネルでは、この条件は要らない）と、seccomp と AppArmor の両方の制限を外すことが要る。seccomp だけを外すと `unshare -Ur true` は通るが、user namespace の中の `mount` を AppArmor が `Permission denied` で止める（確かめた端末で `unshare -Urm mount -t tmpfs none /mnt`）
- 前提 2: `apparmor=unconfined` は、AppArmor の無いカーネル（macOS の Docker Desktop の VM など）でもコンテナの作成を止めない、と見込んでいる。AppArmor が有効な確かめた端末では、コンテナが作られることを確かめた。AppArmor の無いカーネルでは確かめていない
  - 見込みが外れた場合: `security_opt` を書いていないプロジェクトで、その端末の `devbase up` が dev コンテナを作れずに失敗する
  - 確かめる時期: リリースの後、macOS の端末で
  - 外れたときの避け方: プラグインの作者が `compose.yml` に `apparmor=docker-default` を書けば、devbase は `apparmor=unconfined` を足さない。利用者はプラグインの作者に連絡する
- 前提 3: `seccomp=builtin` と `apparmor=docker-default` は、確かめた端末の Docker と Compose で、Docker の既定のプロファイルを指す値として受け付けられ、`unshare` を止めた。古い Compose での扱いは確かめていない

## 受け入れ条件

- [ ] 1. 前提: dev サービスに `extends` と `security_opt` が無い。操作: 生成物を作る。結果: 生成物の各 dev のインスタンス（`dev-1`〜`dev-N`）の `security_opt` が `["seccomp=unconfined", "apparmor=unconfined"]` である
- [ ] 2. 前提: dev 以外のサービスに `security_opt` が無い・ある。結果: 生成物のそのサービスの `security_opt` は、無ければ無く、あれば `compose.yml` と同じである
- [ ] 3. 前提: dev サービスの `security_opt` が `["seccomp=unconfined", "apparmor=unconfined"]`。結果: 生成物の dev のインスタンスの `security_opt` は同じ 2 つだけで、同じ値が重ならず、`docker compose -f .docker-compose.scale.yml config` が通る
- [ ] 4. 前提: dev サービスに `extends` が無く、`security_opt` が `["no-new-privileges:true"]`。結果: 生成物は `["no-new-privileges:true", "seccomp=unconfined", "apparmor=unconfined"]` の順である
- [ ] 5. 前提: dev サービスに `extends` が無く、`security_opt` に `seccomp` の種類だけを別の値で書いている（例 `["seccomp=/path/profile.json"]`）。結果: 生成物は `["seccomp=/path/profile.json", "apparmor=unconfined"]` で、`seccomp=unconfined` を足さない。`apparmor` の種類だけを書いたときも同じく、`seccomp=unconfined` だけを足す
- [ ] 6. 前提: dev サービスが `security_opt` を `:` の区切りで書いている（例 `["seccomp:unconfined"]`）。結果: `seccomp` の種類を書いたものとして扱い、`seccomp=unconfined` を足さない
- [ ] 7. 前提: dev サービスの `security_opt` が `["seccomp=builtin", "apparmor=docker-default"]`。結果: 生成物は同じ 2 つだけで、devbase は何も足さない
- [ ] 8. 前提: dev サービスの `security_opt` がリストでない（文字列など）。結果: 生成物の `security_opt` は `compose.yml` の値のままで、devbase は何も足さない。警告を 1 行出し、生成はエラーで止まらずに終わる
- [ ] 9. 前提: リモートの docker context（別のマシンの Docker を操作する設定）を向いている。結果: 生成物の dev のインスタンスに、ローカルと同じ規則で足す
- [ ] 10. `devbase scale` はこれまでどおり `up -d --no-recreate` で、動いている dev のインスタンスを作り直さない（退行しない）
- [ ] 11. `docs/plugin-dev/compose-yml-guidelines.md` に、devbase が足す 2 つ、プロジェクトが書いた種類を残すこと、追加の断り方（受け入れ条件 7 の値）が書かれている
- [ ] 12. テストの全体（`env -u DEVBASE_ROOT uv run --locked pytest tests/ -q`）が通る
- [ ] 13. 前提: dev サービスに `extends` と `security_opt` を書いていないプロジェクトの dev コンテナを、`devbase up` で作り直した。操作: コンテナの中で `unshare -Ur true` と `codex sandbox -- true`。結果: どちらも終了コード 0（ホストの `kernel.apparmor_restrict_unprivileged_userns` が 0 の Linux の端末）
- [ ] 14. 前提: dev サービスに `extends` があり、`security_opt` が次のどれかである: 無い、`seccomp` か `apparmor` の片方の種類だけを書いたリスト、ほかの種類だけを書いたリスト。操作: 生成物を作る。結果: 生成物の各 dev のインスタンスの `security_opt` は、無ければ無く、あれば `compose.yml` と同じで、devbase は何も足さない。警告を 1 行出す。`seccomp` と `apparmor` の両方の種類を直接書いた場合も何も足さず、この警告は出さない

## 非機能の条件

| 大項目 | 条件 |
| --- | --- |
| セキュリティ | 制限を外すのは dev のインスタンスだけで、dev 以外のサービスは変えない。dev のインスタンスで seccomp と AppArmor の制限が無くなることと、追加の断り方を、プラグインの作者向けの文書と `CHANGELOG.md` に書く |
| 運用・保守性 | 追加を断るのに要るのは `compose.yml` の `security_opt` だけで、devbase の新しい設定のキーを足さない |

seccomp と AppArmor の制限が無くなると、dev コンテナの中の道具が、Docker が既定で止めている操作（一部のシステムコールとマウント）を使えるようになる。コンテナに入れる人と道具はこれまでと同じだが、コンテナの中から Linux のカーネルに触れられる範囲が広がる。

## 影響

| 対象 | 影響 |
| --- | --- |
| 公開インタフェース | 変わらない（コマンド・引数・設定のキーは増えない） |
| データ | 無し |
| 既存の振る舞い | 生成物の dev のインスタンスで、seccomp と AppArmor の制限が外れる（dev サービスに `extends` がある場合は、これまでと変わらない）。`devbase up` で作り直したときから効く |

## 検証手段

| 項目 | 手段 |
| --- | --- |
| テスト | `env -u DEVBASE_ROOT uv run --locked pytest tests/ -q`（受け入れ条件 1〜10・14） |
| 静的解析・型検査 | `uvx ruff check --select=E9,F63,F7,F82 lib`、`python3 .github/scripts/proper_term_check.py` |
| 手動確認（実装の確かめ） | 受け入れ条件 3 の `docker compose config` を、一時のディレクトリに作った生成物で打つ（`devbase up` は打たない） |
| 手動確認（マージの後） | 受け入れ条件 13 を、利用者の承認（P3）を得て `devbase up` で作り直した dev コンテナで確かめる |

## リリース後の確認の計画

| 条件 | 確かめに使うバージョン | 確かめる時点 |
| --- | --- | --- |
| 13. 作り直した dev コンテナで `unshare -Ur true` と `codex sandbox -- true` が通る | 配ったバージョン | このリリースの後、利用者が `devbase up` を承認したとき |
| 前提 2. macOS の Docker Desktop で `apparmor=unconfined` がコンテナの作成を止めない | 配ったバージョン | このリリースの後、macOS の端末で |

## 境界

| 区分 | 内容 |
| --- | --- |
| 常に行う | `extends` の無い dev サービスでは、dev のインスタンスへ、プロジェクトが書いていない種類だけを足す |
| 行わない | dev 以外のサービスへ足す。`extends` のある dev サービスへ足す。プロジェクトが書いた値を消す・書き換える。確かめのために `devbase up` を打つ（P3） |

## 起票者の推定

| # | 条件 | 推定の根拠 | この要求での扱い |
| --- | --- | --- | --- |
| S1 | #534 の本文にあった受け入れ条件「設定の無いプロジェクトの compose は今と変わらない」（この文書の受け入れ条件 2 とは別）は採らない。この条件は、プロジェクトが設定で有効にしたときだけ足す方式を前提にしていた。持ち主の方針（既定で足す）に合わせ、代わりに「プロジェクトが自分で書いた種類は変わらない」を受け入れ条件にする | #534 の本文と持ち主のコメント（2026-11-28） | 受け入れ条件 3・5〜7 |
| S2 | 追加を断る手段を `compose.yml` の `security_opt` にし、`project.yml` の新しいキーや環境変数を足さない。devbase は `project.yml` に知らないキーがあるとエラーで止まるので、新しいキーを書いたプラグインは古い devbase で動かなくなる | 持ち主のコメントの「外したいプロジェクトの止め方」 | 受け入れ条件 7・11、含まない |
| S3 | 「絞った seccomp のプロファイル」は採らない | #534 の本文の起票者の推定と、持ち主の方針 | 含まない |

## リクエスト（原文）

> 方針（2026-11-28、リポジトリの持ち主の指示）: devbase の全 dev コンテナで codex の読み取り専用（bubblewrap）が動くよう、devbase が生成する `.docker-compose.scale.yml` の dev サービスへ `security_opt: [seccomp=unconfined, apparmor=unconfined]` を自動で足す方向で進める。
>
> 設計で決めること: プロジェクトが compose.yml で security_opt を自分で書いた場合の扱い（重ねる・上書きしない）、外したいプロジェクトの止め方、dev 以外のサービスに足さないこと、既存のコンテナは作り直し（devbase up、P3）まで反映されないこと。

（書き手: リポジトリの持ち主、日付: 2026-11-28。#534 のコメントから抜粋）
