# #534 の詳細設計: 生成物の dev のインスタンスへ security_opt を足す

設計文書 `issues/issue-534-design.md` の決定を、ファイルと関数の粒度へ下ろした文書である。新設する関数が 3 つあるため、設計文書とは別のファイルにした。

この文書の呼び名: 生成物は `devbase up` と `devbase scale` が `compose.yml` から作る `.docker-compose.scale.yml`、dev のインスタンスは生成物の中で dev サービスをコンテナの数だけ複製した `dev-1`〜`dev-N`（`_build_scaled_services` が `_build_dev_instance` で作る）、種類は `security_opt` の各項目の `=` か `:` より前の語である。

## 地図

パッケージ・モジュール構成（触るファイルだけ。`*` は新設）:

```text
CHANGELOG.md
docs/plugin-dev/
  compose-yml-guidelines.md
lib/devbase/volume/
  compose.py
tests/volume/
  test_compose_security_opt.py *
```

依存の向き: 足す関数は `compose.py` の中に閉じ、新しい import を足さない（`re` と `logger` は既にある）。

| パス | 種類 | 役割 1 文 | 依存する先 | クラスまたはモジュール | メソッドと最上位の関数 |
| --- | --- | --- | --- | --- | --- |
| `lib/devbase/volume/compose.py` | 変更 | dev のインスタンスへ、プロジェクトが書いていない種類の `security_opt` を足す | 標準ライブラリ・`devbase.log` | モジュール | `USERNS_SECURITY_OPT`（新設の定数）、`_security_opt_kind`・`_security_opt_kinds`・`_add_userns_security_opt`（新設）、`_build_scaled_services`（変更） |
| `docs/plugin-dev/compose-yml-guidelines.md` | 変更 | 末尾に節を 1 つ足し、devbase が足す 2 つ、プロジェクトが書いた種類には足さない規則、追加の断り方をプラグインの作者へ伝える | — | — | 「7. チェックリスト」の後ろへ節を 1 つ足す |
| `CHANGELOG.md` | 変更 | 利用者へ、制限が外れること・効く時点・追加の断り方を伝える | — | — | `[Unreleased]` の行 |
| `tests/volume/test_compose_security_opt.py` | 新設 | 受け入れ条件 1〜9・14 を、生成物の中身で確かめる | `devbase.volume.compose`・`tests/volume/conftest.py` | モジュール | テスト関数 |

## security_opt の足し方（`lib/devbase/volume/compose.py`）

満たす決定: 決定 1・2・3・4、受け入れ条件 1〜9・14

### 関数の仕様

| 関数 | 保存先 | 種類 | シグネチャ | 責務 |
| --- | --- | --- | --- | --- |
| `_security_opt_kind` | `lib/devbase/volume/compose.py` | 新設 | `(item: str) -> str` | 1 項目の種類を返す |
| `_security_opt_kinds` | 同上 | 新設 | `(existing: list) -> Set[str]` | リストの文字列の項目の種類を `_security_opt_kind` で集める |
| `_add_userns_security_opt` | 同上 | 新設 | `(service: dict) -> None` | 複製する前の dev サービスへ、書かれていない種類の項目を後ろへ足す |
| `_build_scaled_services` | 同上 | 変更（シグネチャは変えない） | 今のまま | dev のインスタンスを複製する前に、dev サービスのコピーへ `_add_userns_security_opt` を 1 回呼ぶ。どのインスタンスにも同じ結果になるので、警告もインスタンスの数によらず 1 行になる（受け入れ条件 8・14） |

- `_security_opt_kind`
  - 事後条件: 次の表の規則で種類を取り、前後の空白を除いて返す。規則は Docker CLI と Compose が `--security-opt` の値をキーと値に分ける規則に合わせる（設計文書の「外部の調査」の PRD1・PRD2）

    | 項目の形 | 種類 | 例 |
    | --- | --- | --- |
    | `=` を含む | 最初の `=` より前 | `label=type:x` → `label` |
    | `=` を含まず `:` を含む | 最初の `:` より前 | `no-new-privileges:true` → `no-new-privileges` |
    | どちらも含まない | 項目そのもの | `no-new-privileges` → `no-new-privileges` |

  - 副作用: 無し
- `_security_opt_kinds`
  - 事後条件: 文字列の項目ごとに `_security_opt_kind` で種類を取って集める。文字列でない項目は飛ばす
  - 副作用: 無し
- `_add_userns_security_opt`
  - 事後条件: `security_opt` が無い（キーが無いか `None`）なら `list(USERNS_SECURITY_OPT)` を入れる。リストなら、`USERNS_SECURITY_OPT` の各項目のうち種類が `_security_opt_kinds` に無いものを、定数の順で後ろへ足す。元の項目の順と値は変えない。ただし、足す項目があるサービスに `extends` があれば、何も足さずに警告「dev サービスに extends があり、継承元の security_opt を確かめられないため、<足さなかった値> を足していません。必要な値は dev サービスの security_opt に直接書いてください」を 1 行出す（`security_opt` のキーも作らない。理由は設計文書の決定 2）
  - 副作用: `service['security_opt']` の書き換え。リストでも `None` でもない形なら書き換えず、警告を 1 行出す
- `_build_scaled_services` の変更の前と後: これまでは、dev サービスに書かれた `security_opt` を生成物へそのままコピーしていた。この設計では、dev サービスのコピーへ上の規則で 1 回足してから、各 dev のインスタンスへ複製する。インスタンスごとに足さないのは、同じ警告がインスタンスの数だけ出るためである。dev 以外のサービスは `_build_scaled_services` の別の分岐で作るので、呼ばない（決定 4）

### 異常系の処理

| 関数 | 失敗 | 原因 | 検出する場所 | 扱い | 利用者に見える出力と終了コード | 後始末と再実行の可否 |
| --- | --- | --- | --- | --- | --- | --- |
| `_add_userns_security_opt` | `security_opt` がリストでない | `compose.yml` の書き誤り（Compose の仕様はリスト） | `isinstance` | 触らずに続ける | 警告「security_opt の形式 (<型名>) を解釈できないため、seccomp=unconfined と apparmor=unconfined を足せませんでした」。devbase は警告を 1 行出し、生成を続ける。値はそのまま残るので、続く `docker compose` が検証エラーで止まり、`devbase up` は `docker compose` が失敗したときの今の扱いのまま終わる。この関数は終了コードを決めない | 無し。直して再実行できる |
| `_security_opt_kinds` | 文字列でない項目 | 書き誤り | `isinstance` | 飛ばす | 無し | 無し |

### 処理の手順

| `security_opt` の形 | 書かれた種類 | 結果 |
| --- | --- | --- |
| 無い・`None` | — | `["seccomp=unconfined", "apparmor=unconfined"]` |
| リスト | どちらも無い（例 `no-new-privileges`） | 元の項目の後ろに 2 つ |
| リスト | `seccomp` だけ | 元の項目の後ろに `apparmor=unconfined` |
| リスト | `apparmor` だけ | 元の項目の後ろに `seccomp=unconfined` |
| リスト | 両方 | 元のまま |
| ほかの形 | — | 元のまま、警告 1 行 |

上の表のうちリストと「無い・`None`」の行は、`extends` が無い場合である。`extends` があり、足す項目がある場合は、元のまま警告を 1 行出す。

### 内部のデータと定数

| 名前 | 種類 | 保存先 | 既定値 |
| --- | --- | --- | --- |
| `USERNS_SECURITY_OPT` | 定数（タプル） | `lib/devbase/volume/compose.py` | `('seccomp=unconfined', 'apparmor=unconfined')`。コメントに #534 と、追加の断り方（`seccomp=builtin`・`apparmor=docker-default`）を書く |

## プラグインの作者向けの文書（`docs/plugin-dev/compose-yml-guidelines.md`）

満たす決定: 決定 1・2・3、受け入れ条件 11

「7. チェックリスト」の後ろ（「関連ドキュメント」の前）へ節「8. dev サービスの security_opt」を足す。ほかの節の番号は変えない（`docs/plugin-dev/quickstart.md` などが「§4.3」のように節の番号で参照しているため）。書くこと:

- devbase は生成物の dev のインスタンスへ `seccomp=unconfined` と `apparmor=unconfined` を足し、dev コンテナの中で user namespace を作れるようにする（codex のサンドボックスなど）。ホストのカーネルが特権の無い user namespace を制限していれば、その制限も外す必要がある。ホストの側は `devbase userns` で確かめて変える
- `security_opt` に `seccomp` か `apparmor` の種類を書くと、devbase はその種類を足さない。既に 2 つを書いたプラグインはそのままでよい
- devbase の追加を断り、Docker の既定の制限のままにしたいときは、dev サービスに `seccomp=builtin` と `apparmor=docker-default` を書く（確かめた版: Docker 29.9.2・Compose v5.6.1）
- dev 以外のサービスには足さない。動いているコンテナは `devbase up` で作り直すまで変わらない

## 変更履歴（`CHANGELOG.md`）

満たす決定: 決定 1・5

`[Unreleased]` に 1 行を足し、次の 3 つを書く。

- 生成物の dev のインスタンスで、既定で seccomp と AppArmor の制限を外すこと
- 動いている dev コンテナには、`devbase up`（TUI の「再起動 (up)」も含む）で作り直したときから効くこと。`devbase up` がこれまでどおり dev コンテナをすべて作り直すので、作業を保存してから打ってほしいこと
- 追加の断り方の文書へのリンク

`devbase up` は、この変更の前から毎回 dev コンテナをすべて作り直す（設計文書の決定 5）。この変更のために `devbase up` に確認や警告を足すことはしない。

## テスト（`tests/volume/test_compose_security_opt.py`）

満たす決定: 決定 1〜4、受け入れ条件 1〜9・14

- 書き方は `tests/volume/test_compose_host_gateway.py` に合わせる。`tmp_path` へ `chdir` し、`tests/volume/conftest.py` の `write_compose` と `load_scaled` で生成物を読む。dev と `db` の 2 つのサービスで組む
- 設計文書の「テスト設計」の 1〜9 と 14 の行をテスト関数にする。8 と 14 は `caplog` で警告を見る
- 受け入れ条件 10（`devbase scale` が、動いている dev のインスタンスを作り直さないこと）は、`devbase scale` が `--no-recreate` を渡すことを確かめる既存のテスト（`tests/commands/test_container_scale_order.py`）で確かめられている。新しく足さない。`devbase up` は毎回作り直すので、この条件の対象ではない（設計文書の決定 5）
- 実の docker に触らない（`docker compose config` は実装の確かめで手で打つ）
