# ssh の設定の配布（`SSH_CONFIG_BASE64`）

## 概要

devbase は、手元の `~/.ssh/config` から選んだ `Host` の区画と、その `ProxyCommand` が呼ぶスクリプトを、
機密の置き場の値 `SSH_CONFIG_BASE64` に入れて dev コンテナへ渡す。コンテナの起動のたびに、entrypoint がその値を検査し、
コンテナ自身の層（`/etc/ssh/ssh_config.d/50-devbase.conf` と `/usr/local/bin`）へ復元する。

- 全グループ共通のボリュームの `~/.ssh` には書かない。値を置いたアカウントグループのコンテナだけに効く
- 秘密鍵は配らない。鍵は利用者が手で `~/.ssh` へ置く
- `ProxyCommand` の `AWS_PROFILE`・`AWS_REGION`・`AWS_DEFAULT_REGION` は、配る側が固定して書く
- どの失敗でもコンテナの起動は止めず、警告を出して次へ進む

使い方（利用者向け）は [環境変数ガイド](../user/environment-variables.md) の「ssh -- ssh の設定の配布」にある。

| 担い手 | 行うこと |
| --- | --- |
| `devbase env init` | 手元の `Host` の行・スクリプト・固定の AWS 環境を選ばせ、取り込みの選択（`.env.sources.yml` の `ssh` の項目）に残し、値を書く |
| `devbase env sync` | 取り込みの選択から値を作り直し、手元の内容が変わったときだけ機密の置き場へ書く |
| コンテナの entrypoint（`devbase_setup_ssh_config`） | 値を検査して復元する。値が無ければ、前に置いたものを消す |

## 用語

語の定義は用語集にある。

- [機密の置き場（`secret`）](../glossary.md#機密の置き場secret): 配布された ssh の設定・固定の AWS 環境・取り込みの選択

この文書は、`/persistent/ai`（`~/.ssh` の実体は中の `.ssh`）を「共通ボリューム」と書く。ホームのボリューム
（`devbase_home_ubuntu`）で、全コンテナで共通である。`/etc` と `/usr/local` はどのボリュームにも載らず、コンテナの層にある。

## 背景

- 機密の置き場から dev コンテナへ渡るファイルは AWS・Git・GCP の 3 種だけだった。`~/.ssh` は共通ボリュームへの symlink で、
  entrypoint は張るだけである。接続先を足すたびに、共通ボリュームへ手でコピーする必要があった
- `ProxyCommand` が呼ぶスクリプトは `aws ec2 describe-instances` を使う。環境の `AWS_REGION` が `AWS_DEFAULT_REGION` に勝つため、
  コンテナの環境が別のリージョンを持つと 0 件になり、「動いているインスタンスが無い」と誤って返す

設計の判断は次のとおりである。

| 判断 | 結論 | 理由 |
| --- | --- | --- |
| 置き場は環境変数 `SSH_CONFIG_BASE64`（`AWS_CONFIG_BASE64` と同じ tar.gz の base64） | ファイル配布の仕組みは取り込まない | 機密の置き場の重ね順・アカウントグループごとの置き場・`devbase env sync` がそのまま使え、`devbase up` の流れの中で渡る。別リポジトリの `secret-files` は置き先が clone 済みのリポジトリで、`~/.ssh` やコンテナの層に届かない |
| 復元先はコンテナの層 | 共通ボリュームの `~/.ssh` へは書かない | 共通ボリュームを見る全グループのコンテナが同じファイルを読み書きし、グループ A の接続先がグループ B に効く。手置きの config も上書きされる |
| `ssh` は `~/.ssh/config` を先に読む | 手で書いた指定が配布された指定に勝つ | 同じ指定は先に得た値が勝つ。`/etc/ssh/ssh_config` の `Include /etc/ssh/ssh_config.d/*.conf` で配布された設定を読ませる |
| 秘密鍵は配らない | config とスクリプトだけを扱う | 環境変数の値は、コンテナの中で `docker inspect` と `/proc/1/environ` から読める。鍵の漏れが全接続先に及ぶ |
| 選ぶ単位は `Host` の区画 | 復元の前に `ssh -G` と許可リストで検査する | 手元だけの指定（`UseKeychain`）を含む config を置くと、コンテナのすべての `ssh`（git の `ssh` を含む）が止まる |
| `ProxyCommand` の AWS 環境は配る側が固定する | `env K=V… <コマンド>` に書き換える | 復元の側で環境を空にすると、コンテナ全体の `aws` が変わる。スクリプトの書き換えは手元と食い違う。警告だけでは誤りが残る |
| base に道具を足さない | `aws` と `session-manager-plugin` は base に入っている。足りなければ警告する | base の道具の変更は人の承認が要る操作で、すでに入っている |

## 対象範囲

含む:

- 手元の `~/.ssh/config` の `Host` の区画とスクリプトを `SSH_CONFIG_BASE64` へ入れる取り込み（`env init` / `env sync`）
- コンテナの起動での検査と復元・片付け
- `ProxyCommand` の AWS のプロファイルとリージョンの固定

含まない:

- 秘密鍵・`known_hosts`・`authorized_keys` の配布
- 任意のファイルを任意の場所へ置く汎用のファイル配布
- AWS の認証情報の配布（既存の `AWS_CONFIG_BASE64`）
- コンテナが受ける ssh の接続（`ENABLE_SSH`）

## 構成要素

| 要素 | 責務 |
| --- | --- |
| `lib/devbase/env/ssh_config.py` | `Host` の区画の取り出し・固定の AWS 環境の書き込み・秘密鍵の拒否・値の組み立てと読み戻し。標準ライブラリだけの純粋な処理 |
| `lib/devbase/env/collectors/ssh.py` | `env init` の選択と、`env sync` の値の作り直し。取り込みの選択から値を作る |
| `lib/devbase/env/keys.py` | 鍵の名前 `SSH_CONFIG_BASE64` |
| `lib/devbase/env/sources.py` | 取り込みの選択の種類 `ssh_blocks` の変更検出（`selection_digest`） |
| `lib/devbase/commands/env.py` | `env init` が選択を控えへ残し、`env sync` が `ssh` の項目から値を書く |
| `containers/base/entrypoint.sh` | `devbase_setup_ssh_config`（検査と復元）・`devbase_ssh_install_file`（置く）ほか。Python に依存せず、標準の道具だけで動く |

Python 側（値を作る）と bash 側（復元）は、名前・秘密鍵・上限の規則を揃える。`unpack_check` は復元側と同じ規則で値を読み、
テストで両側を揃えるために使う。

## 仕様

### 値の形（`SSH_CONFIG_BASE64`）

tar.gz の base64 で、中のメンバーは次の 2 種類だけである。ほかのメンバーは置かずに警告する。

| メンバー | 中身 | 復元先 |
| --- | --- | --- |
| `config`（1 つ） | `Host` の区画の並び。復元の側が置くときに 1 行目へ `# devbase が SSH_CONFIG_BASE64 から作った。手で直さない` を足す | `/etc/ssh/ssh_config.d/50-devbase.conf`（0644） |
| `bin/<名前>`（0 個以上） | スクリプト。名前は `^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$` | `/usr/local/bin/<名前>`（0755） |

devbase が置いたコマンドの名前は、`/etc/ssh/ssh_config.d/50-devbase.bin.list` に 1 行ずつ書く（`*.conf` ではないので `ssh` は読まない）。
次の起動で置き直す対象と、値が無いときに消す対象は、この一覧にあるものだけである。

| 上限 | 値 | 検査する側 |
| --- | --- | --- |
| base64 の文字列 | 65536 文字 | 値を作る側・復元の側 |
| 展開後の合計 | 256 KiB（262144 バイト） | 同上 |
| メンバー数 | 32 | 同上 |
| スクリプトの名前の長さ | 64 文字まで | 復元の側（値を作る側は先頭の形と使える文字を検査する） |

環境変数の 1 つの値は Linux で 128 KiB までしか渡せないため、値の上限は 64 KiB とした。

### 値を作る（`env init` / `env sync`）

- `list_host_lines` は、`~/.ssh/config` の `Host` の行を一覧する。`*`・`?`・`!` を含むパターン（`Host *` など）は除く
- `extract_blocks` は、選んだ `Host` の行から次の `Host` / `Match` の行の手前までを、原文のまま連結する。手元に無い行は名前を挙げて、書き込まずに止める
- `pin_aws_env` は、各 `ProxyCommand <X>` を `ProxyCommand env AWS_PROFILE=… AWS_REGION=… AWS_DEFAULT_REGION=… <X>` に書き換える
  - 先頭がすでに `env` の行は、その直後の `K=V` に無い鍵だけを足す
  - 値に使える文字は `[A-Za-z0-9._-]` だけ。使えない文字は `ValueError`
  - 固定の値が 1 つも掛からない `ProxyCommand` を持つ区画は、「環境の値に負ける」警告を出す（書き込みは止めない）
- `UseKeychain` を含む区画を選ぶと、コンテナの `ssh` が読めないため警告する（書き込みは止めない）
- `pack_value` は、秘密鍵・不正なスクリプト名・上限超過を `ValueError` にする。`is_private_key` は、名前が `id_` で始まるか、本文に `PRIVATE KEY` の行があれば真
- `env sync` は、`.env.sources.yml` の `ssh` の項目（`type: ssh_blocks`・`hosts`・`scripts`・`aws_env`）から値を作る。
  選んだ区画とスクリプトの本文のハッシュ（`selection_digest`）が控えと同じなら書かない。
  値は tar の時刻で毎回変わり得るため、値でなく固定済みの config とスクリプトの本文で比べる
- 選んだ行・スクリプトが手元に無い、秘密鍵、上限超過のときは、理由を挙げた警告を出し、置き場の値を変えない

### 復元の流れ（`devbase_setup_ssh_config`）

entrypoint の手順 4.5 で、AWS の復元の後、`~/.ssh` などのリンクを張るステップの前に 1 回呼ぶ。引数は置き先のディレクトリ（既定は
`/etc/ssh/ssh_config.d` と `/usr/local/bin`）で、テストが一時のディレクトリを渡す。常に終了コード 0 を返す。

```mermaid
flowchart TD
  a["SSH_CONFIG_BASE64 がある?"] -->|無い| z["置いたコマンドの一覧のものと<br>自分の conf を消して終わる"]
  a -->|有る| b["上限 65536 文字・base64・tar の形を確かめる"]
  b -->|不正| w["警告して終わる"]
  b --> c["メンバーを検査し、通ったものだけ一時の場所へ展開"]
  c --> d["config を許可リストと ssh -G -F で検査"]
  d -->|通らない| e0["config は置かず、前の conf を消し、警告する"]
  d -->|通る| e1["conf を置く"]
  e0 --> e
  e1 --> e["スクリプトを 1 つずつ検査して置く"]
  e --> f["ProxyCommand の実コマンドが PATH に無ければ警告"]
  f --> g["新しい値に無い前回のコマンドを消し、一覧を書き直す"]
```

| 値 | 一覧 | 結果 |
| --- | --- | --- |
| 無い | 有る | 一覧のコマンドと `50-devbase.conf`・一覧を消す |
| 無い | 無い | 何もしない。ただし `50-devbase.conf` が自分のヘッダーを持つ（config だけの値を外したとき）なら消す |
| 有る・検査を通る | — | 前の起動の一覧のうち新しい値に無いコマンドを消し、`config` と `bin/*` を置き、一覧を書き直す |
| 有る・config が検査に落ちる | — | config は置かず（前のものは消す）、スクリプトは通常どおり置く |

#### メンバーの検査

展開の前に `tar -tzf` と `tar -tvzf` で名前と種類を読み、次のメンバーは置かずに `Warning: 置かないメンバー: <名前>` を出す。

- 名前が `config` でも `bin/<正しい名前>` でもない
- 通常のファイルでない（シンボリックリンク・ハードリンク・デバイスなど）。展開の後も `[ -f ] && ! [ -L ]` で確かめ、リンクの先は読まない
- 同じ名前の重複
- `bin/id_` で始まる名前
- 本文に `PRIVATE KEY` を含む

展開後の合計が 256 KiB を超える、メンバーが 32 個を超える、`tar -t` の名前の数と種類の数が合わない場合は、値全体を読めないものとして何も置かない。

#### config の検査

`devbase_ssh_config_check` が行ごとに許可リストで検査する。コメントと空行は読み飛ばし、指示語の大文字小文字は区別しない。
次のいずれかで、config 全体を置かない。

- 最初の `Host` の行より前に指示語がある
- 許可リスト以外の指示語がある。許可するのは `Host`・`HostName`・`User`・`Port`・`IdentityFile`・`IdentitiesOnly`・`ProxyCommand`・`ProxyJump`・
  `ServerAliveInterval`・`ServerAliveCountMax`・`StrictHostKeyChecking`・`UserKnownHostsFile` である。`Match`・`Include`・`LocalCommand`・`PermitLocalCommand` は許可リストに無い
- `Host` のパターンに `*`・`?`・`!` を含む
- `ProxyCommand` の値に `;`・`|`・`&`・`` ` ``・`$(`・`>`・`<` を含む（`%h` などの `ssh` の置換は許す）

許可リストを通った config に、`ssh -G -F <一時のファイル> devbase-check` を打ち、終了コードが 0 でなければ置かない。
`ProxyCommand` を許す根拠は、値の作り手が手元の利用者本人に限られ、同じ値が `/usr/local/bin` へ置くスクリプトも運ぶことである。
`ProxyCommand` を外してもコンテナ内で実行できる内容は減らない。`ProxyJump` だけに絞ると SSM 越しの接続先に繋げなくなる。
この検査は、偶発の誤りと、config だけを差し替える改ざんを止めるためのもので、スクリプトの本文は検査しない。

#### スクリプトを置く条件

`bin/<名前>` は、次をすべて満たすときだけ `/usr/local/bin/<名前>` へ置く。満たさなければそのスクリプトだけ置かず、警告して続ける。

| 条件 | 満たさないときの警告 |
| --- | --- |
| 置いたコマンドの一覧にある、または `/usr/local/bin/<名前>` が存在しない | `<名前> は devbase が置いたものでないため置きません` |
| PATH 上に、置き先 `/usr/local/bin/<名前>` 以外の同名の実行ファイルが無い（`type -aP` で引く。`/usr/bin` に実体がある `sudo`・`git`・`true`・`test` なども含む） | `<名前> は PATH 上の既存のコマンドを隠すため置きません` |
| 置き先がマウント点でない（`mountpoint -q`） | `<パス> はマウント点のため置きません` |
| 置ける（`sudo -n install`。失敗なら、親のディレクトリが書けるときだけ `install`） | `<パス> を置けません` |

`type -aP` は組み込み・関数・エイリアスを除き、実行ファイルだけを引く。`command -v` は組み込みでパスを返さないので使わない。
`/usr/local/bin` は PATH の先頭側にあり、同名のものを置くとシステムのコマンドを覆い隠して、開発ユーザーが打つたびに値の作り手のコードが走る。
一覧にあるコマンドが PATH 上の既存のコマンドと衝突して置かれなかったときは、一覧に残す。

#### `ProxyCommand` の道具の確認

config を置いたときだけ、各 `ProxyCommand` の先頭の `env` と、それに続く `K=V` の形の語を読み飛ばし、最初に残った語（実コマンド）を確かめる。
絶対パスと `%` で始まる語は見ない。`PATH` にも `/usr/local/bin/<語>` にも無ければ `Warning: ProxyCommand の <コマンド> が PATH にありません` を出す。
`aws` と `session-manager-plugin` は base に入っている。認証情報が無いときの失敗は `aws` の出力として利用者に見え、devbase は検査しない。

### 常に成り立つ条件

- 共通ボリュームの `~/.ssh` と `/persistent/ai` に何も書かない。書くのはコンテナの層の `/etc/ssh/ssh_config.d` と `/usr/local/bin` だけである
- どの失敗でも終了コードは 0 で、コンテナの起動は止まらない
- 置いたもの（`50-devbase.conf`・一覧にあるコマンド・一覧）以外は、置き直しでも片付けでも変えない
- マウント点のパスは、置かず、消さない
- 秘密鍵は、値を作る側が拒み、復元の側も置かない
- 警告に、値・config の本文・スクリプトの本文は出さない

### コンテナの種類ごとの結果

共通ボリュームを見るコンテナが、同じマウントや同じ entrypoint を持つとは限らない。

| コンテナ | 復元 | 共通ボリュームの `~/.ssh` | 片付け |
| --- | --- | --- | --- |
| 作り直したもの（新しい entrypoint） | 自分の層へ復元する | 読むだけで、書かない | 値が無いとき、置いたコマンドの一覧のものを消す |
| 作り直していないもの（古い entrypoint の base） | しない（`SSH_CONFIG_BASE64` は無視される） | 今のまま | しない |
| プロジェクトが `/etc/ssh` や `/usr/local/bin` へ自分でマウントを付けたもの | マウント点のパスは置かず、警告して続ける | 今のまま | マウント点のパスは消さない |
| プロジェクトが手元の `~/.ssh` を `~/.ssh` へ付けたもの | `~/.ssh` を使わない。付けた手元の config の指定が先に効く | 付けた先のまま | しない |
| 別グループのコンテナ | そのグループの値だけを復元する。互いの層は別 | どちらも書かない | 自分の層だけ |

## データ・設定

| 場所 | 中身 |
| --- | --- |
| 機密の置き場の `SSH_CONFIG_BASE64` | 上の「値の形」。置き場の重ね順（チーム・個人・プロジェクト）とアカウントグループごとの置き場は [機密の置き場の仕様](secret-backend.md) のとおり |
| `.env.sources.yml` の `ssh` の項目（取り込みの選択） | `type: ssh_blocks`・`hosts`（選んだ `Host` の行をそのまま）・`scripts`（手元のパス）・`aws_env`（`AWS_PROFILE`・`AWS_REGION`・`AWS_DEFAULT_REGION` の固定の値）・変更検出のハッシュ |
| コンテナの `/etc/ssh/ssh_config.d/50-devbase.conf`・`50-devbase.bin.list`、`/usr/local/bin/<名前>` | 復元したもの。コンテナを作り直せば消え、次の起動で値から作り直される |

## 外部連携

| 外部の系 | devbase が前提にする形 |
| --- | --- |
| `ssh_config(5)` と `ssh -G` | 設定は `~/.ssh/config`、`/etc/ssh/ssh_config` の順に読み、同じ指定は先に得た値が勝つ。base の `/etc/ssh/ssh_config` は `Include /etc/ssh/ssh_config.d/*.conf` を持つ。存在しない `Include` は終了コード 0 になるため、`ssh -G` の確認では弾けない（許可リストで `Include` を拒む理由の 1 つ）。`UseKeychain yes` を含む config は、base の `ssh` で終了コード 255 になる |
| 機密の置き場 | 環境変数 `SSH_CONFIG_BASE64` として `devbase up` が渡す。既存の AWS の取り込みと同じ層・同じグループの置き場へ書く |
| base イメージ | `aws`・`session-manager-plugin`・`sudo`・`tar`・`ssh` が入っていること。`containers/base/entrypoint.sh` を変えるため、反映には base の建て直しが要る |

## エラー処理

どれも終了コード 0 で起動を続け、警告を標準エラーに出す。

| 場面 | 扱い | 警告 |
| --- | --- | --- |
| base64・tar が読めない、64 KiB 超、展開後 256 KiB 超、メンバー 32 個超 | 何も置かない | `SSH_CONFIG_BASE64 を読めない（<理由>）` |
| 不正なメンバー・秘密鍵 | そのメンバーだけ置かない | `置かないメンバー: <名前>` |
| config が許可リストに落ちる | config は置かず、前の conf を消す。スクリプトは置く | `ssh の設定を置きません（<理由>）` |
| `ssh -G -F` が非 0 | 同上 | `ssh の設定を読めないため置きません` |
| 置き先のディレクトリを作れない | 何も置かない | `<ディレクトリ> を作れないため置きません` |
| `sudo` が無い・失敗で、親も書けない | その 1 つを置かない | `<パス> を置けません` |
| 管理外の同名・PATH 上の既存のコマンドと同名・マウント点 | そのスクリプトだけ置かない | 「スクリプトを置く条件」の表 |
| `ProxyCommand` の実コマンドが無い | 置いたまま警告だけ | `ProxyCommand の <コマンド> が PATH にありません` |

値を作る側の失敗（手元の設定が無い・選んだ行が無い・スクリプトが読めない・秘密鍵・上限超過）は、`env init` では取り込まず、
`env sync` では理由を挙げた警告を出して書き込みを見送る。置き場の値は残り、再実行できる。

## セキュリティ

- 値は環境変数として渡るため、コンテナの中の `docker inspect` と `/proc/1/environ` から読める。秘密鍵を入れない理由である
- 秘密鍵の検査は鍵の形式（`PRIVATE KEY` の行・`id_` で始まる名前）だけを見る。スクリプトの本文に書いたトークンなどは検出されない。
  スクリプトに秘密を書かないことは配る側の責任で、利用者向けの文書に書く
- 復元の側は値の作り手を信用せず、名前・種類・上限・指示語・`ProxyCommand` の文字・PATH 上の同名を検査する。
  スクリプトは配る側が `/usr/local/bin` に置かせるコードで、本文は検査しない
- 共通ボリュームに書かないので、グループをまたいで接続先が効くことも、手で置いた config が上書きされることも無い

## 運用

- 利用者が `~/.ssh/config` に同じ指定を書くと、配布された指定より先に効く。手で共通ボリュームへコピーした区画は、配布した後に消すよう利用者向けの文書で案内する。
  同じ接続先を両方に持つと、手置きの区画が固定の AWS 環境に勝つ。検知して警告する処理は無い
- `Host *` に書いた共通の指定と、`Match` を含む設定は配れない。許可リストに無い指示語（`ForwardAgent`・`Compression` など）を使う区画は、
  復元の側で拒まれる。必要になったら許可リストへ足す
- 環境ごとに AWS のプロファイルやリージョンを変えたい接続先は、区画を分ける
- 鍵で認証する接続先は、鍵を手で `~/.ssh` へ置く
- 実機の `ssh <接続先>` の通しは、base を建て直し、実際の利用者の環境で `devbase up` を打った後でないと確かめられない（`devbase up` は人の承認が要る操作）

## テスト観点

| 観点 | 置き場 |
| --- | --- |
| 選んだ `Host` の区画だけが値に入り、`Host *` は入らないこと。`Host` の行が無い・1 行に複数の名前でも扱えること | `tests/env/test_ssh_config.py` |
| `pin_aws_env` が 3 つの値を足し、すでに `env AWS_…` の行は書かれていない鍵だけを足すこと。`env` の直後が AWS 以外の `K=V` だけの行を固定済みと数えないこと。不正な値は `ValueError`。固定が無い区画の `Host` の行を返すこと | 同上 |
| `is_private_key` が通常のスクリプトで偽、`id_ed25519.pub` と `-----BEGIN OPENSSH PRIVATE KEY-----` で真。`pack_value` が往復で同じ中身を返し、65536 文字ちょうどは通り、超過・秘密鍵・不正な名前・メンバー数・展開後の上限で `ValueError` | 同上 |
| `unpack_check` が、絶対パス・`..`・リンクなど通常のファイルでないメンバーを返さないこと（復元の側と同じ規則） | 同上 |
| `env sync` が取り込みの選択から値を作って置き場へ書くこと。選んだ `Host` の行が手元から消えたら書かないこと。`ssh` の項目が無ければ何も足さないこと | `tests/commands/test_env_sync_ssh.py` |
| 一時のディレクトリへ復元した config が `ssh -G` で `hostname` と固定の `ProxyCommand` を返すこと | `tests/containers/test_entrypoint_ssh_config.py` |
| 復元の前後で、`~/.ssh` に見立てたディレクトリの中身と更新時刻が同じこと。別グループの値を別の層へ復元しても、互いの `ssh -G` に相手の接続先が現れないこと | 同上 |
| 置いたコマンドの一覧に無い同名のコマンドを上書きせず警告すること。`sudo` など PATH 上にある同名、組み込みと同名の `true`・`test` も置かず警告すること | 同上 |
| `UseKeychain` を含む値で config を置かずスクリプトは置き、警告して終了コード 0 | 同上 |
| `Host *` + `ProxyCommand`・`Match exec`・`LocalCommand`・`PermitLocalCommand`・`Include`・許可リスト外の指示語・`;` や `$(` を含む `ProxyCommand`・最初の `Host` の前の指示語が、それぞれ何も置かれず終了コード 0 になること。許可リストの指示語だけの区画は置かれること | 同上 |
| 秘密鍵のメンバーを置かないこと。リンクのメンバー（`/etc/shadow` へのシンボリックリンクの `config` と `bin/x`）が置かれず、先の中身が写らないこと | 同上 |
| 環境に別の `AWS_REGION` を入れても、置いた `ProxyCommand`（環境を表示する偽のスクリプト）が固定の値を見ること | 同上 |
| `PATH` に無い `ProxyCommand` の実コマンドに警告が出て、置いたスクリプトには出ないこと。`env` と `K=V` は読み飛ばし、絶対パスは警告しないこと | 同上 |
| 値が無いとき、一覧のコマンドと conf だけが消え、管理外のものが残ること。config だけの値を外すと conf も消えること。値も一覧も無ければ何もしないこと。値が変わると前回のコマンドのうち今回に無いものが消えること | 同上 |
| 64 KiB ちょうどは読め、超過・不正な base64・不正な tar・展開後の超過・メンバー数の超過は置かず、終了コード 0 | 同上 |
| マウント点（`mountpoint` を偽の実装にする）を置かず消さないこと。`sudo` が失敗しても親が書ければ置き、書けなければ警告して 0。`devbase_ssh_install_file` が書けない親で 1 を返すこと | 同上 |
| 実機で、base を建て直して `devbase up` した後に `ssh <接続先>` が通ること | 手動確認 |

## 関連リンク

- [環境変数ガイド](../user/environment-variables.md)（「ssh -- ssh の設定の配布」。利用者向けの使い方と制限）
- [機密の置き場の仕様](secret-backend.md)（置き場の重ね順とアカウントグループごとの置き場）
- [用語集](../glossary.md)
