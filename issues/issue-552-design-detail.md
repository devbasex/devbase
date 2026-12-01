# #552 の詳細設計: ssh の設定の配布

設計文書 [issue-552-design.md](./issue-552-design.md) の構成要素を、ファイルと関数の粒度へ下ろした文書である。

## 地図

```text
lib/devbase/env/
  ssh_config.py *            Host の区画の取り出し・固定・秘密鍵の拒否・値の組み立て
  collectors/ssh.py *        env init / sync の取り込み
  keys.py                    SSH_CONFIG_BASE64 を足す
lib/devbase/commands/env.py  sync の取り込み先に ssh を足す
containers/base/entrypoint.sh  devbase_setup_ssh_config を足す
tests/env/test_ssh_config.py *
tests/containers/test_entrypoint_ssh_config.py *
```

依存の向き: `collectors/ssh.py` → `ssh_config.py` の一方向で、循環は無い。`entrypoint.sh` は Python に依存しない（コンテナの中で標準の道具だけで動く）。型は無い。

| パス | 種類 | 役割 1 文 | 依存する先 | クラスまたはモジュール | メソッドと最上位の関数 |
| --- | --- | --- | --- | --- | --- |
| `lib/devbase/env/ssh_config.py` | 新設 | 設定の区画と値の組み立ての純粋な処理 | 標準ライブラリ | `ssh_config` | `list_host_lines`・`extract_blocks`・`pin_aws_env`・`is_private_key`・`pack_value`・`unpack_check` |
| `lib/devbase/env/collectors/ssh.py` | 新設 | 手元の設定から選び、値を置き場へ書く | `ssh_config`・`keys` | `COLLECTOR` | `collect`・`encode_selection` |
| `containers/base/entrypoint.sh` | 変更 | 値を検査してコンテナの層へ復元する | `ssh`・`sudo`・`tar` | — | `devbase_setup_ssh_config`・`devbase_ssh_install_file` |
| `lib/devbase/env/keys.py` | 変更 | 鍵の名前を足す | — | `keys` | `SSH_CONFIG_BASE64` |
| `lib/devbase/commands/env.py` | 変更 | `sync` が `ssh` の取り込みの選択を読んで書く | `collectors/ssh.py` | — | `_sync_credential_sources` |

## 値の組み立て（`ssh_config.py`）

満たす決定: 決定 3・4・5、受け入れ条件 1・7・8・9・12

### 関数の仕様

| 関数 | 保存先 | 種類 | シグネチャ | 責務 |
| --- | --- | --- | --- | --- |
| `list_host_lines` | `lib/devbase/env/ssh_config.py` | 新設 | `(text: str) -> list[str]` | 設定の `Host` の行を、`Host *` を除いて並べる |
| `extract_blocks` | 同上 | 新設 | `(text: str, hosts: list[str]) -> tuple[str, list[str]]` | 選んだ `Host` の行の区画を原文のまま連結して返す。手元に無い行を 2 つ目の値で返す |
| `pin_aws_env` | 同上 | 新設 | `(config: str, aws_env: dict[str, str]) -> tuple[str, list[str]]` | 各 `ProxyCommand <X>` を `ProxyCommand env K=V… <X>` に書き換える。固定の値が無いのに `ProxyCommand` がある区画の `Host` の行を 2 つ目の値で返す |
| `is_private_key` | 同上 | 新設 | `(name: str, data: bytes) -> bool` | 名前が `id_` で始まる、または本文に `PRIVATE KEY` の行があれば真 |
| `pack_value` | 同上 | 新設 | `(config: str, scripts: dict[str, bytes]) -> str` | tar.gz にして base64 で返す。64 KiB を超えれば `ValueError` |
| `unpack_check` | 同上 | 新設 | `(value: str) -> dict[str, bytes]` | 復元側と同じ規則（名前・秘密鍵・上限）で値を読み、メンバーを返す。テストで両側の規則を揃えるために使う |

- `extract_blocks`
  - 事前条件: `hosts` の各行は `list_host_lines` が返したもの
  - 事後条件: 返す config は選んだ区画だけで、並びと原文を変えない
  - 副作用: 無い
- `pin_aws_env`
  - 事前条件: `aws_env` のキーは `AWS_PROFILE`・`AWS_REGION`・`AWS_DEFAULT_REGION` で、値は `[A-Za-z0-9._-]+`
  - 事後条件: 書き換えた `ProxyCommand` の先頭が `env` と固定の値になる。先頭が `env` の行は、その引数の先頭へ、書かれていないキーの固定の値だけを足す
  - 副作用: 無い

### 異常系の処理

| 関数 | 失敗 | 原因 | 検出する場所 | 扱い | 利用者に見える出力と終了コード | 後始末と再実行の可否 |
| --- | --- | --- | --- | --- | --- | --- |
| `extract_blocks` | 選んだ行が手元に無い | 手元の設定を直した | 2 つ目の値 | 呼び出し元へ返す | 呼び出し元が名前を挙げて書き込みを止める | 置き場は変えない。再実行可 |
| `pin_aws_env` | 値に不正な文字 | 入力の誤り | 事前条件の検査 | `ValueError` | 入力をやり直させる | 再実行可 |
| `pack_value` | base64 の値が 65536 文字超 | 区画やスクリプトが大きい | 組み立ての後 | `ValueError` | 「値が大きすぎます（上限 65536 文字）」 | 置き場は変えない。再実行可 |
| `pack_value` | 秘密鍵 | 選んだスクリプトの本文 | `is_private_key` | `ValueError` | 「秘密鍵は配りません: <名前>」 | 置き場は変えない。再実行可 |

### 単体テストの観点

| 関数 | 正常 | 境界値 | 異常 |
| --- | --- | --- | --- |
| `list_host_lines` | 複数の `Host` の行を返す | `Host *` と、1 行に複数の名前 | `Host` の行が無い |
| `extract_blocks` | 選んだ区画だけを返す | 先頭の区画・最後の区画・コメント行 | 手元に無い行を返す |
| `pin_aws_env` | 3 つの値を足す | すでに `env AWS_…` の行 | 値に空白・`;` で `ValueError`。固定が無い行を返す |
| `is_private_key` | 通常のスクリプトは偽 | `id_ed25519.pub` | `-----BEGIN OPENSSH PRIVATE KEY-----` で真 |
| `pack_value` | 往復で同じ中身 | 65536 バイトちょうど・超過 | 秘密鍵・不正な名前 |
| `unpack_check` | 往復 | メンバー数 0 | 絶対パス・`..`・シンボリックリンク・ハードリンクなど通常のファイル以外のメンバーは捨てる（`entrypoint.sh` 側も同じ規則） |

### ログと記録の出力

| 関数 | 出すもの | レベルまたは書き先 | 出さないもの |
| --- | --- | --- | --- |
| `collect`・`encode_selection` | 選んだ `Host` の行の数・スクリプトの名前・警告 | `logger.info`・`logger.warning` | 値の中身・スクリプトの本文 |

### 既存の部品の再利用

| 新設する関数 | 確かめた既存の部品 | 確かめた手段 | 結果 |
| --- | --- | --- | --- |
| `pack_value` | `devbase.env.collectors.aws._encode_aws_config_files` | `grep -n "tarfile" lib/devbase/env/collectors/aws.py` | tar.gz の組み立ての書き方を揃える。区画とスクリプトは入れ物が違うので関数は共有しない |
| `list_host_lines` ほか | `lib/devbase/env/aws_profiles.py` の節の分割 | `grep -n "split_sections" lib/devbase/env/aws_profiles.py` | ini の節の分割で、ssh の区画（`Host` と `Match` の行で切る）と形が違う。使えない |

## 取り込み（`collectors/ssh.py`）

満たす決定: 決定 4・5、受け入れ条件 1・9

### 関数の仕様

| 関数 | 保存先 | 種類 | シグネチャ | 責務 |
| --- | --- | --- | --- | --- |
| `collect` | `lib/devbase/env/collectors/ssh.py` | 新設 | `(env_file, *, host) -> None`（`host` は取り込みの方針を持つ `devbase.env.host_import.HostImport`） | `env init` の取り込み。`~/.ssh/config` の `Host` の行を選ばせ、スクリプトと固定の値を尋ね、控えと `SSH_CONFIG_BASE64` を書く（`host_import` の方針に従う） |
| `encode_selection` | 同上 | 新設 | `(selection: dict) -> Optional[str]` | `sync` が取り込みの選択から値を作る。作れなければ `None`（書き込みを見送る） |

- `collect`
  - 事前条件: 手元に `~/.ssh/config` がある
  - 事後条件: 取り込みの選択の `ssh` の項目（`type: ssh_blocks`・`hosts`・`scripts`・`aws_env`）が書かれる
  - 副作用: `.env.sources.yml`（取り込みの選択）と置き場へ書く

### 異常系の処理

| 関数 | 失敗 | 原因 | 検出する場所 | 扱い | 利用者に見える出力と終了コード | 後始末と再実行の可否 |
| --- | --- | --- | --- | --- | --- | --- |
| `collect` | 手元の設定が無い | 未作成 | 読み込み前 | 見送る | 「~/.ssh/config がありません」（取り込みの失敗にしない） | 再実行可 |
| `encode_selection` | 選んだ行・スクリプトが無い・秘密鍵・上限超過 | 手元の変更 | `ssh_config` の戻りと例外 | `None` を返す | 理由を挙げた警告。置き場の値は残す | 再実行可 |

### 単体テストの観点

| 関数 | 正常 | 境界値 | 異常 |
| --- | --- | --- | --- |
| `encode_selection` | 取り込みの選択から値を作り、`pin_aws_env` の結果が入る | 固定の値が無い（警告） | 行が無い・秘密鍵・上限超過で `None`、置き場を変えない |
| `collect` | 選んだ内容が取り込みの選択と置き場に入る | `Host` が 0 件 | 手元の設定が無い |

## 復元（`entrypoint.sh`）

満たす決定: 決定 2・3・4・6、受け入れ条件 2〜7・10〜13

### 関数の仕様

| 関数 | 保存先 | 種類 | シグネチャ | 責務 |
| --- | --- | --- | --- | --- |
| `devbase_setup_ssh_config` | `containers/base/entrypoint.sh` | 新設 | `devbase_setup_ssh_config [conf_dir] [bin_dir]`（既定は `/etc/ssh/ssh_config.d` と `/usr/local/bin`。テストが一時のディレクトリを渡す） | `SSH_CONFIG_BASE64` を検査して復元する。無ければ置いたコマンドの一覧のものを消す。常に 0 を返す |
| `devbase_ssh_install_file` | 同上 | 新設 | `devbase_ssh_install_file <元> <先> <権限>` | `sudo install` で置く。`sudo` が無い・失敗なら、親のディレクトリが書けるときだけ `install` で置く。失敗は 1 を返す（呼び出し側が警告にする） |

- `devbase_setup_ssh_config`
  - 事前条件: `SSH_CONFIG_BASE64` が空でも呼んでよい
  - 事後条件: 置いたものはすべて置いたコマンドの一覧（`50-devbase.bin.list`）にあるか、`50-devbase.conf` である。`~/.ssh` と共通ボリュームには何も書かない
  - 警告の規則: `ProxyCommand` の行は、先頭の `env` と、それに続く `K=V` の形の語を読み飛ばし、最初に残った語（実コマンド）を `PATH` で確かめる。絶対パスと `%` で始まる語は見ない
  - 副作用: `sudo install`・`sudo rm`・`ssh -G`・`tar`

### 異常系の処理

| 関数 | 失敗 | 原因 | 検出する場所 | 扱い | 利用者に見える出力と終了コード | 後始末と再実行の可否 |
| --- | --- | --- | --- | --- | --- | --- |
| `devbase_setup_ssh_config` | base64・tar が読めない・64 KiB 超 | 値の破損 | 展開の前（長さ 65536 文字）・展開（展開後 256 KiB・メンバー 32 個） | 既定値で続ける（何も置かない） | `Warning: SSH_CONFIG_BASE64 を読めない（<理由>）`。0 | 一時ディレクトリを消す。次の起動で再実行 |
| 同上 | 不正なメンバー・秘密鍵 | 値の作り手の誤り | メンバーの検査 | そのメンバーだけ置かない | `Warning: 置かないメンバー: <名前>`。0 | 同上 |
| 同上 | `ssh -G -F` が非 0 | `UseKeychain` など | 置く前 | config を置かない（スクリプトは置く） | `Warning: ssh の設定を読めないため置きません`。0 | 前の起動の config が残っていれば消す |
| 同上 | 管理外の同名のコマンド | 利用者が置いた | 置く前（置いたコマンドの一覧に無く `/usr/local/bin` に存在する） | そのスクリプトだけ置かない | `Warning: <名前> は devbase が置いたものでないため置きません`。0 | — |
| 同上 | システムのコマンドと同名 | 値の作り手の誤りか悪意 | 置く前（`type -P <名前>` が `/usr/local/bin` 以外のパスを返す。`type -P` は組み込み・関数・エイリアスを除いて実行ファイルだけを引くので、`/usr/bin` に実体がある `true`・`test`・`kill`・`printf`・`echo`・`pwd` なども拒む。`command -v` は組み込みではパスを返さないので使わない） | そのスクリプトだけ置かない | `Warning: <名前> は PATH 上の既存のコマンドを隠すため置きません`。0 | — |
| 同上 | シンボリックリンク・ハードリンク・デバイスなど通常のファイルでないメンバー | 値の作り手の誤りか悪意 | 展開の前に `tar -tvf` で種類を見る。展開の後は `[ -f ] && ! [ -L ]` で確かめる | 置かない。リンクの先は読まない | `Warning: 置かないメンバー: <名前>`。0 | 同上 |
| 同上 | 置き先がマウント点 | プロジェクトのマウント | `mountpoint -q` | 置かない・消さない | `Warning: <パス> はマウント点のため置きません`。0 | — |
| `devbase_ssh_install_file` | `sudo` が無い・失敗 | 権限 | `install` の終了コード | 1 を返す | 呼び出し側の警告。0 | — |
| `devbase_setup_ssh_config` | `ProxyCommand` の実コマンドが `PATH` に無い | 道具が無い | 置いた後の `command -v`（対象は、先頭の `env` と `K=V` の語を読み飛ばした最初の語。配る側が `env K=V <X>` に書き換えるため、先頭の語は常に `env` である） | 警告だけ | `Warning: ProxyCommand の <コマンド> が PATH にありません`。0 | — |

### 処理の手順

| 関数 | 条件の組み合わせ | 結果 |
| --- | --- | --- |
| `devbase_setup_ssh_config` | 値が無い・置いたコマンドの一覧がある | 一覧のコマンドと `50-devbase.conf`・一覧を消す（マウント点は消さない） |
| 同上 | 値が無い・一覧が無い | 何もしない（今の起動と同じ） |
| 同上 | 値がある・検査を通る | 前の起動の一覧のうち今回の値に無いコマンドを消し、`config` と `bin/*` を置き、一覧を書き直す |
| 同上 | 値がある・config が検査に落ちる | config は置かず（前のものは消す）、スクリプトは通常どおり置く |

### 並行と排他

| 同時に走りうる処理 | 共有する資源 | 排他の取り方 | 冪等性と中断からの再開 |
| --- | --- | --- | --- |
| 同じコンテナの起動 | `/etc/ssh/ssh_config.d` と `/usr/local/bin` | 取らない（コンテナの層で、起動の処理は 1 回だけ走る） | 起動のたびに値から作り直すので冪等。中断しても次の起動で直る |
| 別のコンテナ | 無し（層が別） | — | — |

### ログと記録の出力

| 関数 | 出すもの | レベルまたは書き先 | 出さないもの |
| --- | --- | --- | --- |
| `devbase_setup_ssh_config` | 置いたファイルの名前の数と警告 | 標準出力・標準エラー | 値の中身・config の本文・スクリプトの本文 |

### 単体テストの観点

| 関数 | 正常 | 境界値 | 異常 |
| --- | --- | --- | --- |
| `devbase_setup_ssh_config` | 一時のディレクトリへ復元し、`ssh -G` が `hostname` と固定の `ProxyCommand` を返す。環境に別の `AWS_REGION` を入れても偽のスクリプトが固定の値を見る | 値が無い・一覧のものだけ消える。64 KiB ちょうどと超過 | 不正な tar・`UseKeychain`（置かない）・管理外の同名・PATH 上のシステムのコマンドと同名（`sudo` など。組み込みと同名の `true`・`test` も含む）・リンクのメンバー（`/etc/shadow` へのシンボリックリンクの `config` と `bin/x`。置かれず、先の中身が写らない）・秘密鍵のメンバー・マウント点（`mountpoint` を偽の実装にする）・`sudo` の失敗。すべて終了コード 0 |
| `devbase_ssh_install_file` | `sudo` の偽の実装で置く | 親が書けるときの経路 | 書けない親で 1 を返す |
