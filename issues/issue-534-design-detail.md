# #534 の詳細設計: 生成物の dev のインスタンスへ security_opt を足す

設計文書 `issues/issue-534-design.md` の決定を、ファイルと関数の粒度へ下ろした文書である。新設する関数が 2 つあるため、別ファイルにした。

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
| `lib/devbase/volume/compose.py` | 変更 | dev のインスタンスへ、プロジェクトが書いていない種類の `security_opt` を足す | 標準ライブラリ・`devbase.log` | モジュール | `USERNS_SECURITY_OPT`（新設の定数）、`_security_opt_kinds`・`_add_userns_security_opt`（新設）、`_build_dev_instance`（変更） |
| `docs/plugin-dev/compose-yml-guidelines.md` | 変更 | 足す 2 つ・残す規則・外し方をプラグインの作者へ伝える | — | — | 「3. ボリューム設定」の後ろへ節を 1 つ足す |
| `CHANGELOG.md` | 変更 | 利用者へ、緩むこと・効く時点・外し方を伝える | — | — | `[Unreleased]` の行 |
| `tests/volume/test_compose_security_opt.py` | 新設 | 受け入れ条件 1〜9 を生成物で縛る | `devbase.volume.compose`・`tests/volume/conftest.py` | モジュール | テスト関数 |

## security_opt の足し方（`lib/devbase/volume/compose.py`）

満たす決定: 決定 1・2・3・4、受け入れ条件 1〜9

### 関数の仕様

| 関数 | 保存先 | 種類 | シグネチャ | 責務 |
| --- | --- | --- | --- | --- |
| `_security_opt_kinds` | `lib/devbase/volume/compose.py` | 新設 | `(existing: list) -> Set[str]` | リストの各項目の種類を集める |
| `_add_userns_security_opt` | 同上 | 新設 | `(service: dict) -> None` | dev のインスタンスへ、書かれていない種類の項目を後ろへ足す |
| `_build_dev_instance` | 同上 | 変更（シグネチャは変えない） | 今のまま | `init` の `setdefault` の後に `_add_userns_security_opt(service)` を呼ぶ |

- `_security_opt_kinds`
  - 事後条件: 文字列の項目ごとに、`=` があれば `=` の前、無ければ `:` があれば `:` の前、どちらも無ければ項目そのものを、前後の空白を除いて集める（Docker CLI と Compose の分け方。設計文書の PRD1・PRD2）。文字列でない項目は飛ばす
  - 副作用: 無し
- `_add_userns_security_opt`
  - 事後条件: `security_opt` が無い（キーが無いか `None`）なら `list(USERNS_SECURITY_OPT)` を入れる。リストなら、`USERNS_SECURITY_OPT` の各項目のうち種類が `_security_opt_kinds` に無いものを、定数の順で後ろへ足す。元の項目の順と値は変えない
  - 副作用: `service['security_opt']` の書き換え。リストでも `None` でもない形なら書き換えず、警告を 1 行出す
- `_build_dev_instance` の変更の前と後: 前は `security_opt` を写すだけ。後は写した上で上の規則で足す。dev 以外のサービスは `_build_scaled_services` の別の分岐で作るので、呼ばない（決定 4）

### 異常系の処理

| 関数 | 失敗 | 原因 | 検出する場所 | 扱い | 利用者に見える出力と終了コード | 後始末と再実行の可否 |
| --- | --- | --- | --- | --- | --- | --- |
| `_add_userns_security_opt` | `security_opt` がリストでない | `compose.yml` の書き誤り（Compose の仕様はリスト） | `isinstance` | 触らずに続ける | 警告「security_opt の形式 (<型名>) を解釈できないため、seccomp=unconfined と apparmor=unconfined を足せませんでした」。生成は成り立つ（Compose が後で同じ誤りを出す） | 無し。直して再実行できる |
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

### 内部のデータと定数

| 名前 | 種類 | 保存先 | 既定値 |
| --- | --- | --- | --- |
| `USERNS_SECURITY_OPT` | 定数（タプル） | `lib/devbase/volume/compose.py` | `('seccomp=unconfined', 'apparmor=unconfined')`。コメントに #534 と、外し方（`seccomp=builtin`・`apparmor=docker-default`）を書く |

## プラグインの作者向けの文書（`docs/plugin-dev/compose-yml-guidelines.md`）

満たす決定: 決定 1・2・3、受け入れ条件 11

「3. ボリューム設定」の後ろへ節「dev サービスの security_opt」を足し、番号を合わせる。書くこと:

- devbase は生成物の dev のインスタンスへ `seccomp=unconfined` と `apparmor=unconfined` を足し、dev コンテナの中で user namespace（codex の読み取り専用の起動など）を作れるようにする。ホストの userns の制限は `devbase userns` が扱う
- `security_opt` に `seccomp` か `apparmor` の種類を書くと、devbase はその種類を足さない。既に 2 つを書いたプラグインはそのままでよい
- 外すときは dev サービスに `seccomp=builtin` と `apparmor=docker-default` を書く（確かめた版: Docker 29.9.2・Compose v5.6.1）
- dev 以外のサービスには足さない。動いているコンテナは `devbase up` で作り直すまで変わらない

## 変更履歴（`CHANGELOG.md`）

満たす決定: 決定 1・5

`[Unreleased]` に 1 行: 生成物の dev のインスタンスが既定で seccomp と AppArmor を外すこと、`devbase up` で作り直したときから効くこと、外し方の文書へのリンク。

## テスト（`tests/volume/test_compose_security_opt.py`）

満たす決定: 決定 1〜4、受け入れ条件 1〜9

- 書き方は `tests/volume/test_compose_host_gateway.py` に合わせる。`tmp_path` へ `chdir` し、`tests/volume/conftest.py` の `write_compose` と `load_scaled` で生成物を読む。dev と `db` の 2 つのサービスで組む
- 設計文書の「テスト設計」の 1〜9 の行を 1 つずつテスト関数にする。8 は `caplog` で警告を見る
- 受け入れ条件 10 は既存の `cmd_scale` のテストで縛られている（`--no-recreate`）。新しく足さない
- 実の docker に触らない（`docker compose config` は実装の確かめで手で打つ）
