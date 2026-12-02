# ssh の設定の配布: 手元で足した接続先を dev コンテナの ssh で使えるようにする（#552）

元の Issue: https://github.com/devbasex/devbase/issues/552

## 何が起きたか

利用者が手元（Mac）の ssh の設定（`~/.ssh/config`）へ、SSM 越しに繋ぐ接続先（`Host agent-server-*`）と、その `ProxyCommand` が呼ぶスクリプト（`agent-server-proxy`）を足した。同じ接続先へ dev コンテナの中から繋ごうとしたが、コンテナの `~/.ssh` には何も届いていなかった。利用者は全アカウントグループ共通のボリューム（`/persistent/ai/.ssh`）へ設定とスクリプトを手で写して凌いだ。

別の環境では、同じスクリプトがコンテナの環境変数の `AWS_REGION` に負けて別のリージョンを引き、`describe-instances` が 0 件になって「動いているインスタンスが無い」と誤って答えた。`ProxyCommand` に `AWS_REGION=ap-northeast-1` を足して直った。

## 種類

機能追加（機密の置き場から dev コンテナへ渡るファイルは、AWS・Git・GCP の 3 種だけで、ssh の設定を渡す約束は今の [機密の置き場の仕様](../docs/specifications/secret-backend.md) に無い）

## 今の姿

- `~/.ssh` は、コンテナの起動で全グループ共通のボリューム（`/persistent/ai/.ssh`）への symlink になる。起動の処理は作って張るだけで、手元との同期はしない（`containers/base/entrypoint.sh` の `DEVBASE_SHARED_SETTINGS`）
- 機密の置き場（OpenBao など）の値は、`devbase up` で環境変数としてコンテナへ渡る。値をファイルへ復元する鍵は `AWS_CONFIG_BASE64`・`GIT_CREDENTIALS_BASE64`・`GCP_CREDENTIALS_BASE64__<名前>` の 3 種だけである
- 手元の認証情報を値にまとめる処理は `devbase env sync`（`lib/devbase/commands/env.py`）にあり、ssh の設定は対象に無い
- 別リポジトリの `secret-files` は、置き先が clone 済みのリポジトリで、`~/.ssh` には届かない
- base イメージには `aws` と `session-manager-plugin` が入っている（`containers/base/Dockerfile`）

## 何を足すか・変えるか

| | 今 | 足した後 |
| --- | --- | --- |
| 手元の接続先をコンテナへ渡す | 利用者が共通ボリュームへ手で写す | 手元の設定から選んだ `Host` の区画とスクリプトを機密の置き場へ入れ、`devbase up` の後のコンテナの ssh が読む |
| 別グループへの影響 | 手で写した設定が全グループのコンテナに効く | 値を置いたグループのコンテナにだけ効く |
| `ProxyCommand` の AWS のプロファイルとリージョン | 環境の値に左右される | 配る側が値を固定し、コンテナの環境の値に負けない |
| 秘密鍵 | 手で `~/.ssh` へ置く | 今のまま（配布の対象にしない） |

## 今の利用者への影響と互換

`~/.ssh`（共通ボリューム）と、利用者が手で置いたコマンドは変えない。`SSH_CONFIG_BASE64` を設定しない利用者の起動は今と同じである。

## なぜ困るか

接続先を足すたびに、コンテナへ手で写す必要がある。共通ボリュームへ手で写すと、グループを分けた意味が薄れ、設定の来歴も残らない。環境の違いでリージョンが変わると、誤った「インスタンスが無い」で原因に気づけない。

## 目的

- 手元で足した ssh の接続先を、設定の来歴を残したまま、値を置いたグループのコンテナの `ssh <接続先>` で使えるようにする

## 対象範囲

含む:
- `SSH_CONFIG_BASE64`（`Host` の区画の設定とスクリプトの tar.gz の base64）を、コンテナの起動で復元する処理
- 手元の `~/.ssh/config` から `Host` の区画とスクリプトを選んで値にする、`devbase env` の取り込み
- `ProxyCommand` の AWS のプロファイルとリージョン（`AWS_PROFILE`・`AWS_REGION`・`AWS_DEFAULT_REGION`）の固定
- `ProxyCommand` が使う道具が無いときの警告

含まない:
- 秘密鍵・`known_hosts`・`authorized_keys` の配布
- 任意のファイルを任意の場所へ置く汎用のファイル配布（`secret-files` の取り込み）
- AWS の認証情報をコンテナへ入れる処理（既存の `AWS_CONFIG_BASE64`）
- base イメージの道具や版の変更
- コンテナが受ける ssh の接続（`ENABLE_SSH`）

## 前提

- 前提 1: 配る接続先は、`ProxyCommand` で `aws`・`session-manager-plugin` を使う形を主な対象にする。この 2 つは base に入っているので追加しない
- 前提 2: 手元の設定から選ぶ単位は `Host` の区画である。`Match` の区画と `Include` は選ばない

## 受け入れ条件

- [ ] 1. 手元の `~/.ssh/config` の `Host` の区画とスクリプトを選んで `devbase env sync` を打つと、機密の置き場の `SSH_CONFIG_BASE64` に入る
- [ ] 2. 値を置いたグループのプロジェクトで `devbase up` した後、コンテナの `ssh -G <接続先>` が配った `hostname` と `ProxyCommand` を返し、`ssh <接続先>` として使える
- [ ] 3. 復元の前後で、`~/.ssh` と `/persistent/ai/.ssh` の中身と更新時刻が変わらない
- [ ] 4. 別のグループのコンテナを同時に起動しても、互いの `ssh -G` に相手の接続先が現れない。共通のボリュームへの書き込みが無い
- [ ] 5. 利用者が置いた同名のコマンドが `/usr/local/bin` にあれば上書きせず、`PATH` 上の既存のコマンド（`sudo` など）を隠す名前も置かず、どちらも名前を挙げた警告を出して起動を続ける
- [ ] 6. 読み込めない設定（ssh が不正な指定として拒むもの）は config として置かず（スクリプトは通常どおり置く）、警告を出して起動を続ける。コンテナの ssh は壊れない
- [ ] 7. 秘密鍵の本文を持つファイルは、値にまとめる側が拒み、復元の側も置かない
- [ ] 8. 環境に `AWS_REGION` や `AWS_PROFILE` が別の値で入っていても、固定した値で `ProxyCommand` が動く（環境に別の `AWS_REGION` があっても接続できる）
- [ ] 9. 固定の AWS 環境を持たない（プロファイルとリージョンを固定しない） `ProxyCommand` を含む区画を選ぶと、値にまとめる側が「環境の値に負ける」警告を出す
- [ ] 10. `ProxyCommand` の先頭のコマンドが `PATH` に無ければ、復元の側が名前を挙げた警告を出す
- [ ] 11. `SSH_CONFIG_BASE64` が無い起動は今と同じで、前の起動の devbase が置いたファイルが残っていれば消す
- [ ] 12. 値が上限（base64 の文字列で 64 KiB）を超える・tar の形が違う場合、置かずに警告を出して起動を続ける
- [ ] 13. 復元の側は、プロジェクトが `/etc/ssh` や `/usr/local/bin` へ自分でマウントを付けた dev でも、起動を止めない

## 影響

| 対象 | 影響 |
| --- | --- |
| 公開インタフェース | 追加のみ（`SSH_CONFIG_BASE64` の鍵と `devbase env` の取り込み）。互換は保つ |
| データ | 機密の置き場の値が 1 つ増える。スキーマ変更は無い |
| 既存の振る舞い | `SSH_CONFIG_BASE64` が無ければ変わらない。entrypoint を変えるため、base の建て直しが要る |

## 用語

| 用語 | 意味 |
| --- | --- |
| 配布された ssh の設定 | `SSH_CONFIG_BASE64` から復元され、コンテナの ssh が読む設定の区画とスクリプト |
| 固定の AWS 環境 | 配る側が `ProxyCommand` の先頭へ足す `AWS_PROFILE`・`AWS_REGION`・`AWS_DEFAULT_REGION` の指定 |

## 検証手段

| 項目 | 手段 |
| --- | --- |
| テスト | `env -u DEVBASE_ROOT uv run --locked pytest tests/ -q` |
| 静的解析 | `uvx ruff check --select=E9,F63,F7,F82 lib`、`python3 .github/scripts/proper_term_check.py`、ShellCheck（`containers/base/entrypoint.sh`） |
| 手動確認 | 実際の利用者の環境での `devbase up` は P3 のため打たない。復元の処理は entrypoint の関数を一時のディレクトリに向けて確かめる。実機の `ssh` は人が base を建て直した後に確かめる |

## 起票者の推定

| # | 条件 | 推した出所 | この要求での扱い |
| --- | --- | --- | --- |
| S1 | 配るのは `config` とスクリプトだけで、秘密鍵は含めない | 課題の「決めたいこと」の 3 点目の後半 | 受け入れ条件 7・含まない |
| S2 | 置き直しは明示の操作で、手で置いたファイルを上書きしない | 課題の受け入れ条件の案 2 | 受け入れ条件 3・5・11（devbase が作った領域だけを置き直す） |

## リクエスト（原文）

> OpenBao から dev コンテナの `~/.ssh` へ、ssh の設定とそれを支えるスクリプトを配る仕組みを devbase に持たせる。

（書き手: 起票者、日付: 2026-12-02。課題 #552 の本文）

> ssh の ProxyCommand（agent-server-proxy）はリージョンを意識する。AWS_REGION が AWS_DEFAULT_REGION より優先され、コンテナや端末の環境が別のリージョン（または別プロファイル）を持つと describe-instances が 0 件になり、proxy が「動いているインスタンスが無い」と誤って返す事例が実際に出た。

（書き手: AI の起動指示、日付: 2026-12-02。conductor の追加指示）
