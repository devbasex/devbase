## 何が起きたか

2026-11-28、#533 でホストの userns の制限（`kernel.apparmor_restrict_unprivileged_userns`）を 0 にした後も、dev コンテナの中で user namespace を作れなかった。Docker の既定の seccomp が `unshare` を止める（Ubuntu 24.04・Docker 29.9.2 の端末で `docker run --rm --entrypoint bash devbase-base:latest -c 'unshare -Ur true'` → `Operation not permitted`）。`--security-opt seccomp=unconfined --security-opt apparmor=unconfined` を付けると通る。

今はプロジェクトごとにプラグインの `compose.yml` へ `security_opt` を足している（あるプロジェクトのプラグインで実施し、dev コンテナの中で `codex sandbox -- cat /etc/hostname` が通り、`touch /tmp/...` は `Read-only file system` で拒まれた。読み取り専用の起動が効いている）。`security_opt` の無い dev コンテナでは、同じ `codex sandbox` が `bwrap: No permissions to create a new namespace` で失敗する。

リポジトリの持ち主は、devbase が生成する compose（`.docker-compose.scale.yml`）の dev のインスタンスへ `security_opt: [seccomp=unconfined, apparmor=unconfined]` を自動で足す方向で進めると決めた（#534 のコメント、2026-11-28）。

## 種類

機能追加（生成物の dev のインスタンスへ devbase が足すものが増える）

## 今の姿

- `devbase up` と `devbase scale` は、プロジェクトの `compose.yml` から生成物（`.docker-compose.scale.yml`）を作り、生成物だけを `-f` で渡して `docker compose` を打つ（`lib/devbase/volume/compose.py` の `generate_scaled_compose`）
- 生成物の dev のインスタンス（`dev-1`〜`dev-N`）は、`compose.yml` の dev サービスを写したものに、devbase が `init: true`・ボリューム・環境変数・`host.docker.internal:host-gateway` を足したものである。プロジェクトが同じものを自分で書いていれば、その指定を残して足さない（`init` は `setdefault`、`extra_hosts` は同じ名前があれば足さない）
- dev 以外のサービス（db など）は写して `init: true` を足すだけで、`security_opt` には触らない
- `devbase scale` は `up -d --no-recreate` で足したインスタンスだけを作り、動いているコンテナを作り直さない。`devbase up` は生成物と違う構成のコンテナを作り直す
- Compose は `security_opt` の同じ値の重複を検証で退ける（2026-11-28、Docker Compose v5.6.1 で `services.a.security_opt items at 0 and 1 are equal`）。同じ種類（`seccomp` など）に別の値が並ぶと、後の値が効く（同じ日、`seccomp=unconfined` の後に `seccomp=builtin` を置くと `unshare` が止まった）

## 何を足すか・変えるか

| | 今 | 足した後 |
| --- | --- | --- |
| `security_opt` の無い dev サービス | 生成物の dev のインスタンスにも無い。Docker の既定の seccomp と AppArmor で動く | 生成物の dev のインスタンスに `seccomp=unconfined` と `apparmor=unconfined` が入る |
| dev サービスが `seccomp` か `apparmor` を自分で書いた | そのまま写す | 書いた種類はそのまま残し、devbase はその種類を足さない。書いていない種類だけを足す |
| dev サービスがほかの種類（`no-new-privileges` など）だけを書いた | そのまま写す | そのまま残し、後ろに 2 つを足す |
| dev 以外のサービス | 触らない | 触らない |
| 外したいプロジェクト | 何もしなくてよい | dev サービスの `compose.yml` に Docker の既定の値（`seccomp=builtin`・`apparmor=docker-default`）を書く |

## 今の利用者への影響と互換

- 動いている dev コンテナは、`devbase up` で作り直すまで今のまま動く（`up` は利用者の承認が要る P3）。`devbase scale` で足したインスタンスだけが先に新しい設定で立つ
- `compose.yml` に既に 2 つを書いたプロジェクトは、生成物の dev のインスタンスが今と同じになる
- 古い devbase で新しいプラグインを使っても、新しい devbase で古いプラグインを使っても、`compose.yml` の読み方は変わらない（新しい設定のキーを足さない）

## なぜ困るか

プロジェクトごとにプラグインの `compose.yml` へ `security_opt` を書かないと、コンテナの中で codex の読み取り専用の起動など user namespace を作る道具が動かない。書くことを知らないプラグインの作者は、ホストの設定（#533）を入れても動かない理由にたどり着けない。

## 目的

- どのプロジェクトの dev コンテナでも、プラグインが何も書かずに user namespace を作れる
- プラグインが自分で書いた `security_opt` は devbase が上書きせず、外したいプロジェクトは `compose.yml` だけで外せる
- dev 以外のサービスの隔離は今のまま変わらない

## 対象範囲

含む:
- 生成物の dev のインスタンスへ `seccomp=unconfined` と `apparmor=unconfined` を足すこと
- dev サービスが `security_opt` を自分で書いた場合の扱い（同じ値・別の値・ほかの種類・解釈できない形）
- 外したいプロジェクトの書き方を、プラグインの作者向けの文書（`docs/plugin-dev/compose-yml-guidelines.md`）に書くこと
- 利用者に見える変更として `CHANGELOG.md` に書くこと（実装の Pull Request）

含まない:
- ホストの sysctl を変えること（#533 で済んだ）
- `unshare` などに絞った seccomp のプロファイルを devbase が持つこと（決定の記録に理由を残す）
- `systempaths=unconfined`・`label=disable`・`privileged` など、ほかの隔離を外すこと
- 利用者の端末ごとに足すことを止める設定（環境変数など）
- 動いているコンテナを作り直すこと。確かめのために `devbase up` を打つこと（P3）
- bubblewrap を base イメージに入れること（P1）

## 前提

- 前提 1: dev コンテナの中で user namespace を作るには、ホスト（コンテナが動くカーネル）の userns の制限が 0 であることと、seccomp と AppArmor の両方が外れていることが要る。seccomp だけを外すと `unshare -Ur true` は通るが、user namespace の中の `mount` が AppArmor に `Permission denied` で止められる（2026-11-28、この端末で `unshare -Urm mount -t tmpfs none /mnt`）
- 前提 2: `apparmor=unconfined` は AppArmor の無いカーネル（macOS の Docker Desktop の VM など）でも、コンテナの作成を止めない。Linux のこの端末では確かめたが、macOS では確かめていない（リリース後テスト）
- 前提 3: `seccomp=builtin` と `apparmor=docker-default` は、Docker 29.9.2・Compose v5.6.1 で Docker の既定の閉じ込めを指す値として受け付けられ、`unshare` を止めた（2026-11-28、この端末）。古い Compose での扱いは確かめていない

## 受け入れ条件

- [ ] 1. 前提: dev サービスに `security_opt` が無い。操作: 生成物を作る。結果: 生成物の各 dev のインスタンス（`dev-1`〜`dev-N`）の `security_opt` が `["seccomp=unconfined", "apparmor=unconfined"]` である
- [ ] 2. 前提: dev 以外のサービスに `security_opt` が無い・ある。結果: 生成物のそのサービスの `security_opt` は、無ければ無く、あれば `compose.yml` と同じである
- [ ] 3. 前提: dev サービスの `security_opt` が `["seccomp=unconfined", "apparmor=unconfined"]`。結果: 生成物の dev のインスタンスの `security_opt` は同じ 2 つだけで、同じ値が重ならず、`docker compose -f .docker-compose.scale.yml config` が通る
- [ ] 4. 前提: dev サービスの `security_opt` が `["no-new-privileges:true"]`。結果: 生成物は `["no-new-privileges:true", "seccomp=unconfined", "apparmor=unconfined"]` の順である
- [ ] 5. 前提: dev サービスの `security_opt` が `seccomp` の種類だけを別の値で書く（例 `["seccomp=/path/profile.json"]`）。結果: 生成物は `["seccomp=/path/profile.json", "apparmor=unconfined"]` で、`seccomp=unconfined` を足さない。`apparmor` だけを書いたときも同じく、`seccomp=unconfined` だけを足す
- [ ] 6. 前提: dev サービスの `security_opt` が `:` の区切りで書く（例 `["seccomp:unconfined"]`）。結果: `seccomp` の種類を書いたものとして扱い、`seccomp=unconfined` を足さない
- [ ] 7. 前提: dev サービスの `security_opt` が `["seccomp=builtin", "apparmor=docker-default"]`。結果: 生成物は同じ 2 つだけで、devbase は何も足さない
- [ ] 8. 前提: dev サービスの `security_opt` がリストでない（文字列など）。結果: 生成物のその値はそのままで、警告を 1 行出し、生成は成り立つ
- [ ] 9. 前提: リモートの docker context を向いている。結果: 生成物の dev のインスタンスに、ローカルと同じ扱いで足す
- [ ] 10. `devbase scale` は今と同じく `up -d --no-recreate` で、動いている dev のインスタンスを作り直さない（退行しない）
- [ ] 11. `docs/plugin-dev/compose-yml-guidelines.md` に、devbase が足す 2 つ、プロジェクトが書いた種類を残すこと、外す書き方（受け入れ条件 7 の値）が書かれている
- [ ] 12. テストの全体（`env -u DEVBASE_ROOT uv run --locked pytest tests/ -q`）が通る
- [ ] 13. 前提: `security_opt` を書いていないプロジェクトで、`devbase up` で作り直した dev コンテナ。操作: コンテナの中で `unshare -Ur true` と `codex sandbox -- true`。結果: どちらも終了コード 0（ホストの userns の制限が 0 の Linux の端末）

## 非機能の条件

| 大項目 | 条件 |
| --- | --- |
| セキュリティ | 隔離を緩めるのは dev のインスタンスだけで、dev 以外のサービスは変えない。緩むこと（seccomp と AppArmor が外れること）と外し方を、プラグインの作者向けの文書と `CHANGELOG.md` に書く |
| 運用・保守性 | 外すのに要るのは `compose.yml` の `security_opt` だけで、devbase の新しい設定のキーを足さない |

## 影響

| 対象 | 影響 |
| --- | --- |
| 公開インタフェース | 変わらない（コマンド・引数・設定のキーは増えない） |
| データ | 無し |
| 既存の振る舞い | 生成物の dev のインスタンスの隔離が緩む。`devbase up` で作り直したときから効く |

## 検証手段

| 項目 | 手段 |
| --- | --- |
| テスト | `env -u DEVBASE_ROOT uv run --locked pytest tests/ -q`（受け入れ条件 1〜10） |
| 静的解析・型検査 | `uvx ruff check --select=E9,F63,F7,F82 lib`、`python3 .github/scripts/proper_term_check.py` |
| 手動確認（実装の確かめ） | 受け入れ条件 3 の `docker compose config` を、一時のディレクトリに作った生成物で打つ（`devbase up` は打たない） |
| 手動確認（マージの後） | 受け入れ条件 13 を、利用者の承認（P3）を得て `devbase up` で作り直した dev コンテナで確かめる |

## リリース後の確認の計画

| 条件 | 経路を動かすバージョン | 確かめる時点 |
| --- | --- | --- |
| 13. 作り直した dev コンテナで `unshare -Ur true` と `codex sandbox -- true` が通る | 配ったバージョン | このリリースの後、利用者が `devbase up` を承認したとき |
| 前提 2. macOS の Docker Desktop で `apparmor=unconfined` がコンテナの作成を止めない | 配ったバージョン | このリリースの後、macOS の端末で |

## 境界

| 区分 | 内容 |
| --- | --- |
| 常に行う | dev のインスタンスへ、プロジェクトが書いていない種類だけを足す |
| 行わない | dev 以外のサービスへ足す。プロジェクトが書いた値を消す・書き換える。確かめのために `devbase up` を打つ（P3） |

## 起票者の推定

| # | 条件 | 推した出所 | この要求での扱い |
| --- | --- | --- | --- |
| S1 | 課題の受け入れ条件 2「設定の無いプロジェクトの compose は今と変わらない」は、設定で入れる案を前提にしていた。持ち主の方針（既定で足す）に合わせ、「プロジェクトが自分で書いた種類は変わらない」と読み替える | #534 の本文と持ち主のコメント（2026-11-28） | 受け入れ条件 3・5〜7 |
| S2 | 外す手段を `compose.yml` の `security_opt` にし、`project.yml` の新しいキーや環境変数を足さない | 持ち主のコメントの「外したいプロジェクトの止め方」・`project.yml` は未知のキーで止まること | 受け入れ条件 7・11、含まない |
| S3 | 「絞った seccomp のプロファイル」は採らない | #534 の本文の起票者の推定と、持ち主の方針 | 含まない |

## リクエスト（原文）

> 方針（2026-11-28、リポジトリの持ち主の指示）: devbase の全 dev コンテナで codex の読み取り専用（bubblewrap）が動くよう、devbase が生成する `.docker-compose.scale.yml` の dev サービスへ `security_opt: [seccomp=unconfined, apparmor=unconfined]` を自動で足す方向で進める。
>
> 設計で決めること: プロジェクトが compose.yml で security_opt を自分で書いた場合の扱い（重ねる・上書きしない）、外したいプロジェクトの止め方、dev 以外のサービスに足さないこと、既存のコンテナは作り直し（devbase up、P3）まで反映されないこと。

（書き手: リポジトリの持ち主、日付: 2026-11-28。#534 のコメントから抜粋）
