# ホストの userns の制限（devbase init と devbase userns）

## 概要

Ubuntu 23.10 以降などの AppArmor を持つカーネルでは、`kernel.apparmor_restrict_unprivileged_userns = 1` が、
AppArmor のプロファイルを持たない特権の無いプロセスに user namespace を作らせない。dev コンテナはホスト（dockerd が動く
カーネル）を共有するので、この制限はコンテナの中の bubblewrap（codex のサンドボックスなど）も止める。

devbase は、この制限を外す・戻す・確かめる処理を提供する。

- `devbase init`（`install.sh` が呼ぶ）は最後に `devbase userns apply` と同じ処理を 1 回呼ぶ。Linux のホストに制限があれば、
  説明を出してから devbase の sysctl の設定ファイル（`/etc/sysctl.d/60-devbase-userns.conf`）を置き、その場で値を 0 にする。
  権限が得られなければ変えずに手順を出し、インストールは止めない
- `devbase userns status` は、ホストの値・devbase のファイル・コンテナが動くカーネルの値を出す。何も変えない
- `devbase userns revert` は、devbase が置いたファイルだけを消し、このキーだけを設定ファイルの上の値へ戻す
- macOS など、コンテナが VM の中で動く端末では、コンテナが動くカーネルの値を読み、制限があれば変え方の案内だけを出す

利用者向けの説明は [導入の手引き](../user/getting-started.md)・[環境変数](../user/environment-variables.md)・
[CLI リファレンス（トップレベル）](../user/cli-reference/01-toplevel.md)・[トラブルシューティング](../user/troubleshooting.md) にある。

## 用語

userns の制限・devbase の sysctl の設定ファイル・設定ファイルの上の値・コンテナが動くカーネルの定義は
[用語集: ホストの userns の制限（`host-userns`）](../glossary.md#ホストの-userns-の制限host-userns) にある。

## コンテキスト

変更はホストの userns の制限（`host-userns`）のコンテキストに閉じる。生成物（`.docker-compose.scale.yml`）と
プラグインには触らない。コンテナの中で user namespace を作るには、この設定に加えて dev のインスタンスの
`security_opt` も要る（[dev のインスタンスの security_opt](dev-security-opt.md)）。

## 背景

利用者はホストごとに手で sysctl を入れていた。手順はどこにも書かれておらず、端末を変えるたびに同じ調査をやり直していた（ホストの userns の制限を自動で外す課題 <https://github.com/devbasex/devbase/issues/533>）。

ホストの設定だけでは codex のサンドボックスは動かない。0 にした後も Docker の既定の seccomp と AppArmor がコンテナの中の
`unshare` と `mount` を止める。こちらは [dev のインスタンスの security_opt](dev-security-opt.md) が扱う。

設計で決めたことと理由:

- **新しいコマンド `devbase userns` に置き、`init` から `apply` を呼ぶ。** 戻す入口と確かめる入口を同じ場所に置くためである。
  `install.sh` に bash で書く形は、`git pull` の後に `init` を打つ利用者に届かず、pytest で分岐を縛れないので採らない
- **`apply` の失敗で `init` の終了コードを変えない。** 制限は codex のサンドボックスにだけ効き、devbase のほかの使い方を
  止める理由にならない。`init` を失敗にすると `install.sh` が `set -e` で止まり、最後の案内が出ない
- **変える前に毎回説明を出し、y/N は尋ねない。** 利用者の依頼は「自動的に」で、tty の無いインストールでは尋ねられない。
  tty があるときは sudo のパスワードが同意の場になる。止めたい利用者は `DEVBASE_SKIP_USERNS` で止める
- **ファイルは `/etc/sysctl.d/60-devbase-userns.conf` の 1 つだけを、目印つきで置く。** 再起動の後も効き、devbase のものだけを
  戻せるようにするためである。番号は途中（60）に置き、利用者や管理者が後の番号で入れた硬化の設定を黙って上書きしない。
  負けたときは警告で知らせる。`/etc/sysctl.conf` へ行を足す形と、`sysctl -w` だけで今の値を変える形（再起動で戻る）は採らない
- **`revert` は `sysctl --system` を打たない。** sysctl.d の全ファイルを読み直すと、利用者が `sysctl -w` で変えた他のキーの値まで
  戻すためである。このキーだけを `sysctl -w` で戻す
- **VM・リモート・コンテナの中は変えない。** VM の再起動で戻り、永続の置き場が製品ごとに違う。特権のコンテナから `nsenter` で
  VM を書き換える操作は、利用者の環境を黙って書き換えるのに近い。値を読むためにイメージを取得することもしない（`init` が通信と
  ディスクを使い、非対話の macOS ではキーチェーンで取得が止まる）
- **bubblewrap だけに user namespace を許す AppArmor のプロファイル（`bwrap-userns-restrict`）は採らない。** codex の手引きと
  Ubuntu はこちらを先に勧めるが、dev コンテナの中の `/usr/bin/bwrap` にホストのプロファイルが当たるかを確かめておらず、
  当てるには compose の `security_opt` でプロファイルを名指すことになる。代わりにホスト全体の制限が外れることを、説明の
  「緩むこと」で毎回知らせる

## 対象範囲

- `devbase init` の最後の処理と、`devbase userns status` / `apply` / `revert`
- Linux のホスト: キーがある（1 / 0）・キーが無い・root で動く・パスワード無しの sudo・端末で sudo のパスワードを尋ねる・どれも無い、の扱い
- コンテナが動くカーネルの値を、手元に既にあるイメージを使うコンテナから読むこと（取得しない）
- 変えることを止める環境変数 `DEVBASE_SKIP_USERNS`
- テストが実のホストの sysctl と sudo に触らないこと

含まない:

- 生成物の `security_opt`（[dev のインスタンスの security_opt](dev-security-opt.md)）
- macOS の Docker Desktop・Colima・OrbStack などの VM の中の設定を devbase が変えること。案内だけを出す
- リモートの docker context（[別ホストの Docker への dev コンテナ起動](remote-docker-context.md)）の接続先のホストの設定を変えること・確かめること
- `kernel.unprivileged_userns_clone`（古い Debian）・`user.max_user_namespaces` など、ほかの user namespace の制限
- bubblewrap だけに user namespace を許す AppArmor のプロファイル
- `devbase up` や `devbase build` の中で値を確かめること

## 構成要素

| 要素 | 置き場所 | 責務 |
| --- | --- | --- |
| userns の判定と変更 | `lib/devbase/utils/userns.py` | ホストの値・設定ファイルの上の値・コンテナが動くカーネルの値を読み、権限を選び、devbase のファイルを置く・消す。表示は持たず、行を `Report` に足すたびに `emit` で出す。依存は標準ライブラリと `devbase.log` だけ |
| userns のコマンド | `lib/devbase/commands/userns.py` の `cmd_userns` | `status` / `apply` / `revert` の出力と終了コード |
| `init` の最後の処理 | `lib/devbase/commands/init.py` の `_apply_userns` | 補完の登録の後に `apply` を呼ぶ。`DEVBASE_SKIP_USERNS` があれば飛ばす。結果・例外・`KeyboardInterrupt` で `init` の終了コードを変えない |
| CLI の登録 | `lib/devbase/cli.py`・`bin/devbase`・`etc/devbase-completion.bash`・`etc/_devbase` | トップレベルの `userns` と、サブコマンド `status` / `apply` / `revert`。`u` は `up` に解決する（`TOP_PREFIX_PREFERENCES` と `bin/devbase` の `resolve_command` の優先）。機密は注入しない（`_NO_SECRET_INJECTION`） |
| テストの隔離 | `tests/conftest.py` | autouse の fixture で、既定のパスを tmp へ、既定の runner を呼ばれたら `UnexpectedHostCall` を出すものへ、実効ユーザー ID を root でない値へ差し替え、`DEVBASE_SKIP_USERNS=1` を置く |

```mermaid
flowchart LR
    I[install.sh] --> N[devbase init]
    N -->|最後に 1 回<br>失敗しても 0| A[apply]
    CLI[devbase userns<br>status / apply / revert] --> M[utils/userns.py]
    A --> M
    M -->|読む| H[(/proc/sys/kernel/…)]
    M -->|読む| SD[(sysctl.d の各ディレクトリ)]
    M -->|書く・消す<br>root か sudo| F[(/etc/sysctl.d/<br>60-devbase-userns.conf)]
    M -->|sysctl -p / -w| H
    M -->|--pull never の<br>コンテナで読む| DK[コンテナが動くカーネル]
```

## 仕様

### コマンドと終了コード

| コマンド（終了コード） | 変えるもの | その終了コードになる場合 |
| --- | --- | --- |
| `devbase userns status`（0） | 無し | 常に |
| `devbase userns apply`（0） | 無し、または devbase のファイルと今の値 | 制限が無い・外した・変えないと決めた（キーが無い・コンテナの中・既に 0） |
| `devbase userns apply`（1） | 無し（書いた後に失敗したら置く前の状態へ戻す） | 権限が得られない・sudo の認証が通らない・パスワードの入力を中断した・同じパスに目印の無いファイルがある・書き込みが失敗した・`sysctl -p` が失敗した・値が 0 にならない |
| `devbase userns revert`（0） | 無し、または devbase のファイルと、このキーの今の値 | 消した・ファイルが無い |
| `devbase userns revert`（1） | 無し、または devbase のファイル（消した後に値を戻せないとき） | 目印が無い・権限が得られない・sudo の認証が通らない・パスワードの入力を中断した・消せない・消した後に値を戻せない |
| `devbase userns`（2） | 無し | サブコマンドが無い（使い方を出す） |

`devbase init` は、`apply` の結果に依らず、`apply` を足す前と同じ規則で終了コードを決める。

### 値の読み方

| 値 | 読み方 |
| --- | --- |
| 今の値 | `/proc/sys/kernel/apparmor_restrict_unprivileged_userns` を読む。無ければ「キーが無い」（制限は効かない）。読めない・0 / 1 以外なら理由を出し、キーが無いときと同じ扱いにする |
| 設定ファイルの上の値 | `/etc/sysctl.d`・`/run/sysctl.d`・`/usr/local/lib/sysctl.d`・`/usr/lib/sysctl.d` の `*.conf` を、同じ名前は先のディレクトリのものだけ残し、名前の辞書順に並べ、最後にキーを書くファイルの値をとる（sysctl.d(5)）。`=` の前後の空白とキーの `.` / `/` の違いを同じに扱い、行頭の `-` を外して読む。読めないファイルは飛ばす |
| 後のファイル | devbase のファイルより辞書順で後にあり、キーへ 0 以外を書くファイル |
| コンテナの中 | `/.dockerenv` か `/run/.containerenv` がある |

コンテナが動くカーネルの値は、次の順に読む。docker の呼び出しは 1 回あたり 20 秒で打ち切る。

| 手元の状態 | 読み方 | 出す値 |
| --- | --- | --- |
| docker が無い・daemon に届かない・20 秒で返らない | 読まない | 未確認（理由） |
| `devbase-base:latest` がある（`docker image inspect --format '{{.Id}}' devbase-base:latest` が 0） | `docker run --rm --pull never --network none --entrypoint cat devbase-base:latest /proc/sys/kernel/apparmor_restrict_unprivileged_userns` | 0 / 1。ファイルが無ければ「キーが無い（制限は効かない）」。それ以外の失敗（`--pull never` を知らない古い docker など）は未確認 |
| イメージが無く、`docker info --format '{{json .SecurityOptions}}'` に `apparmor` が無い | 同左 | AppArmor が無い（制限は効かない） |
| イメージが無く、`apparmor` がある | 同上 | 未確認（`devbase build` の後に `devbase userns status` で確かめる） |

イメージは取得しない。docker の向き先は今の docker context なので、リモートを向けた端末では接続先の値が出る。

### status

3 行を出し、何も変えない。並びは次のとおりである。

```text
ホスト:                  1（設定ファイルの上では 1: /usr/lib/sysctl.d/10-apparmor.conf）
devbase のファイル:      無し（/etc/sysctl.d/60-devbase-userns.conf）
コンテナが動くカーネル:  1（devbase-base:latest から読んだ）
```

devbase のファイルの行は「無し」「あり・目印あり」「あり・目印無し（devbase のものではない）」のどれかである。
コンテナの中で動いているときはその旨を 1 行足す。後のファイルがあれば、そのパスを挙げて「再起動の後に 1 へ戻る」と警告する。

### apply

```mermaid
flowchart TD
    S[apply] --> K{今の値を<br>0 か 1 で読めた}
    K -->|無い・読めない| DK
    K -->|ある| CT{コンテナの中}
    CT -->|はい| DK
    CT -->|いいえ| V{今の値 0 で、<br>設定ファイルの上の値 0 か<br>devbase のパスのファイルが 0 を書く}
    V -->|はい| LT
    V -->|いいえ| UM{devbase のパスに<br>目印の無いファイルがある}
    UM -->|ある| NG[書かずに理由を出す<br>終了コード 1]
    UM -->|無い| E[説明を出す]
    E --> PR{権限}
    PR -->|root| W
    PR -->|sudo -n true が通る| W
    PR -->|/dev/tty を開ける| SV[sudo -v で尋ねる]
    SV -->|通った| W
    SV -->|通らない・Ctrl-C で中断| MAN
    PR -->|どれも無い| MAN[打つコマンドを出す<br>終了コード 1]
    W[前の中身を覚えて<br>ファイルを置く<br>sysctl -p] --> OK{今の値 0}
    OK -->|いいえ・失敗| RB[置く前の状態へ戻す<br>終了コード 1]
    OK -->|はい| LT{後のファイルが 1 を書く}
    LT -->|はい| WARN[そのパスを挙げて警告]
    LT -->|いいえ| DK
    WARN --> DK
    DK[コンテナが動くカーネルの値を読む] --> DV{1 で、ホストの値が<br>0 か読めない}
    DV -->|はい| G[変え方の案内を出す]
    DV -->|いいえ・未確認| END[終える]
    G --> END
```

| 条件 | 結果 |
| --- | --- |
| キーが無い・読めない | 変えない。コンテナが動くカーネルの値を読む |
| コンテナの中 | 変えない。ホストで `devbase userns apply` を打つよう出す |
| 今の値 0・設定ファイルの上の値 0 | 変えない。sudo を呼ばない。「既に 0」と出す |
| 今の値 0・devbase のパスのファイル（目印の有無を問わない）が 0 を書く | 変えない。sudo を呼ばない。後のファイルがあればそのパスを挙げて「再起動の後に 1 へ戻る」と警告する。後のファイルが無く設定ファイルの上の値が 0 でなければ、その値へ戻ると警告する |
| 書く必要があり、devbase のパスに目印の無いファイルがある | 書き換えずに理由を出す（終了コード 1） |
| 今の値 0・設定ファイルの上の値 1 | 説明を出し、権限を選んで書く。再起動の後も 0 になることを示す行を出す（後のファイルがあるときは出さず、警告する） |
| 今の値 1 | 説明を出し、権限を選んで書く |

権限は root（実効ユーザー ID が 0）→ `sudo -n true` が通る → `/dev/tty` を読み書きで開ける（`sudo -v` でパスワードを尋ねる）
→ どれも無い、の順に選ぶ。`sudo` が無ければ「どれも無い」である。`sudo -v` の呼び出しで `KeyboardInterrupt` を受けたら、
断ったものとして何も書かずに終了コード 1 で返す（受けないと `init` が SIGINT で死に、`curl | bash` の bash も止まって最後の案内が出ない）。
どれも無いときは、利用者が打つコマンド（`sudo tee` でファイルを置き、`sudo sysctl -p` を打つ）を出す。

書き込みは、一時ファイルに中身を書き、`install -m 0644 <一時ファイル> /etc/sysctl.d/60-devbase-userns.conf`（root でなければ頭に
`sudo`）で置き、`sysctl -p <ファイル>` を打つ。一時ファイルは終わりに消す。`sysctl -p` が失敗するか、その後の値が 0 でなければ、
置く前の状態へ戻す。前にファイルが無ければ消し、目印のある前のファイルがあれば覚えておいた中身を同じ `install` で書き戻す。
戻せなければパスを出す。

変える前に出す説明（root やパスワード無しの sudo で変える前にも、`sudo -v` がパスワードを尋ねる前にも出す）:

```text
==> ホストの userns の制限を外します
    キー:     kernel.apparmor_restrict_unprivileged_userns（今 <今の値>・再起動の後 <設定ファイルの上の値> → どちらも 0）
    ファイル: /etc/sysctl.d/60-devbase-userns.conf（再起動の後も 0 のまま）
    理由:     dev コンテナの中で bubblewrap（codex のサンドボックスなど）が user namespace を作るため
    緩むこと: AppArmor のプロファイルを持たない、ホストのすべての特権の無いプロセスが user namespace を作れるようになる
    戻し方:   devbase userns revert（または sudo rm <ファイル> && sudo sysctl --system）
    止め方:   DEVBASE_SKIP_USERNS=1 で init を打つ
```

後のファイルがあるときは、キーの行が「今 <今の値> → 0。再起動の後は後のファイルの値に戻る」になり、ファイルの行の
「再起動の後も 0 のまま」を出さない。行は `Report` に足すたびに出す。返り値を待って出すと、`sudo -v` がパスワードを尋ねる前に
説明が出ないためである。

コンテナが動くカーネルの値が 1 で、ホストの値が 0 か読めない（キーが無いを含む）ときは、VM の設定を変えずに案内を出す。
案内は、VM の中（Colima なら `colima ssh` の中）で同じファイルを置いて `sysctl -p` を打つコマンドと、VM を作り直すと消えることが
あることである。ホストの値が 1 のときは、ホストの側の案内だけを出す。

### revert

1. ファイルが無ければ、何もせずに終了コード 0 で返す（権限を選ばない）
2. 1 行目が `# devbase:` で始まらなければ、消さずに理由を出して終了コード 1 で返す（権限を選ばない）
3. 消した後の設定ファイルの上の値（devbase のファイルを無いものとして読んだ値）を求め、権限を `apply` と同じ順に選ぶ。
   どれも無いとき、または端末で尋ねた `sudo -v` が通らない・Ctrl-C で中断されたときは、何も消さずに打つコマンド
   （`sudo rm -f <ファイル>` と `sudo sysctl -w <キー>=<消した後の設定ファイルの上の値>`）を出して終了コード 1
4. `rm -f <ファイル>` を打つ
5. 消した後の設定ファイルの上の値があれば、`sysctl -w kernel.apparmor_restrict_unprivileged_userns=<その値>` を打つ。
   値が無い・ホストにキーが無いときは打たず、今の値を変えない（再起動の後はカーネルの既定になると出す）。
   `sysctl -w` が失敗したら、ファイルは消したまま「今の値を戻せなかった。再起動で反映される」と出して終了コード 1
6. その後の値を出す

`revert` は `sysctl --system` を打たない。ほかのキーの値は変えない。

### init

`cmd_init` は、補完の登録の後に `_apply_userns()` を呼ぶ。

| 場面 | 出力 | `init` の終了コード |
| --- | --- | --- |
| `DEVBASE_SKIP_USERNS` に空でない値がある | `apply` を呼ばず、飛ばしたことを 1 行出す | 変えない |
| `apply` が終了コード 1 にあたる結果で返る | 「後で `devbase userns apply` を打つ」と警告する | 変えない |
| 想定外の例外 | 「userns の確かめに失敗した: <例外>」と警告する | 変えない |
| `sudo -v` 以外の所（docker の待ちなど）で Ctrl-C | 「userns の確かめを中断した」と警告する | 変えない |

### 子プロセス

`apply` / `revert` / `status` が起動する子プロセス（sudo・sysctl・install・rm・docker）は、標準入力を受け継がない
（`stdin=subprocess.DEVNULL`）。`curl | bash` の bash は標準入力から残りのスクリプトを読むので、受け継ぐと残りを食う。
`sudo -v` は tty からパスワードを読む。

### 常に成り立つ条件

| # | 条件 | 破れたときの扱い |
| --- | --- | --- |
| I1 | devbase が書く・消すのは `/etc/sysctl.d/60-devbase-userns.conf` の 1 つだけで、ほかの sysctl のファイルは書き換えない | `tests/utils/test_userns.py` が落ちる |
| I2 | `apply` が失敗で返ったとき、devbase のパスのファイルは呼ぶ前と同じである（無かったなら無く、あったなら同じ中身） | 同上 |
| I3 | 目印の無いファイルを devbase は書き換えず、消さない | 同上 |
| I4 | 変える前に必ず説明を出す | 同上 |
| I5 | テストの全体は実のホストの `/etc/sysctl.d`・`/proc/sys` と sudo に触らない。既定の runner を呼ぶと `UnexpectedHostCall`（`BaseException` を継ぎ、`_apply_userns` の `except Exception` に握りつぶされない）でテストが落ちる | `tests/conftest.py` の fixture の下でテストが落ちる |

## データ・設定

devbase の sysctl の設定ファイル `/etc/sysctl.d/60-devbase-userns.conf`（2 行。1 行目が目印）:

```text
# devbase: dev コンテナの中で bubblewrap などが user namespace を作れるようにする。戻すには devbase userns revert
kernel.apparmor_restrict_unprivileged_userns = 0
```

1 行目が `# devbase:` で始まるファイルを devbase のものとして読む。利用者が同じパスに手で置いたファイルでも、1 行目が
`# devbase:` なら devbase のものとして扱う。

| 環境変数 | 意味 |
| --- | --- |
| `DEVBASE_SKIP_USERNS` | 空でない値があれば、`devbase init` は `apply` を呼ばない。`devbase userns apply` を直に打ったときは見ない（明示の操作を優先する） |

定数（`lib/devbase/utils/userns.py`）:

| 名前 | 値 |
| --- | --- |
| `KEY` | `kernel.apparmor_restrict_unprivileged_userns` |
| `MARKER` | `# devbase:` |
| `PROBE_IMAGE` | `devbase-base:latest` |
| `PROBE_TIMEOUT` | 20 秒 |
| `HostPaths` の既定 | `proc_key`・`sysctl_dirs`・`devbase_file`・`container_markers`・`tty`（上の「値の読み方」のパス） |

## セキュリティ

制限を外すと、AppArmor のプロファイルを持たない、ホストのすべての特権の無いプロセスが user namespace を作れるようになる。
AppArmor はこの制限を、特権の無いプロセスからカーネルの攻撃面を減らす手段として置いている。devbase はこのことを、変える前に毎回
説明の「緩むこと」で出す。

root とパスワード無しの sudo の端末（CI の runner など）では、説明を出すだけで尋ねずに外す。止めるには `DEVBASE_SKIP_USERNS` を使う。
この扱いは利用者のローカル環境（ホストのカーネルの設定）を書き換えるので、NDF の共通原則 C6 に当たる判断として設計の承認
（<https://github.com/devbasex/devbase/pull/536>）で人が見て承認した。
devbase は sudo のパスワードを読まない（`sudo -v` が tty から読む）。

## 運用

- 既にインストールした利用者は、`install.sh` を打ち直すか `devbase init` を打ったときに初めて設定が入る。`git pull` だけでは入らない
- 戻し方は `devbase userns revert` と、devbase が無くても打てる手順（ファイルを消して `sudo sysctl --system`）の 2 つがある
- 番号が 60 なので、後の番号で 1 を書く端末では再起動で 1 に戻る。`apply` と `status` がそのパスを挙げて警告し、直すのは利用者に任せる
- 非対話のインストール（CI・`ssh host 'curl … | bash'`）でパスワード無しの sudo が無ければ、制限が残ったまま `install.sh` は
  終わる。警告と打つコマンドが出るので、後で端末から `devbase userns apply` を打つ
- コンテナの中で user namespace を作るには、この設定に加えて dev のインスタンスの `security_opt` が要り、`devbase up` で
  作り直すまで動いているコンテナには効かない（[dev のインスタンスの security_opt](dev-security-opt.md) の「運用」）

### 未確認のまま残ること

次の項目は、確定の時点で確かめていない。macOS 系の項目は、devbase の配布の後に、macOS の端末（Docker Desktop・Colima・OrbStack）で `devbase userns status` を打って確かめ、結果を課題（<https://github.com/devbasex/devbase/issues/533>・<https://github.com/devbasex/devbase/issues/545>）に記録する。結果が出たものは「結果」の列に書く。

| 項目 | 内容 | 外れたときの影響 | 結果 |
| --- | --- | --- | --- |
| Docker Desktop（macOS）の VM の値 | VM のカーネルに `kernel.apparmor_restrict_unprivileged_userns` があるか・値は何か。LinuxKit のカーネルは AppArmor を持たないと推すが、一次情報は見つからなかった。macOS の端末で `devbase userns status` を打って分かる | 1 なら、コンテナの中の bubblewrap が止まる。`apply` は案内を出すだけで、VM の中で利用者が変える | キーが無い（2026-11-29、#545。Docker Desktop・VM のカーネル 6.12.76-linuxkit。`status` は 3 行とも想定どおりで、`apply`・`revert` は sudo を呼ばず終了コード 0） |
| Colima・OrbStack の VM の値と永続の置き場 | Ubuntu の VM のときは 1 のことがある。Lima の containerd の起動のスクリプトが自分で外すという記述（containerd/nerdctl#2847）も確かめていない。案内は Colima だけを名指し、ほかは「VM の中で同じファイルを置く」と書いている | 案内のコマンドが VM の作りに合わない | 未確認（#545 で確かめた端末に無かった） |
| `docker info` の `SecurityOptions` とキーの有無の対応 | `apparmor` が無ければキーも無い、と推している。Docker Desktop で、イメージのある端末と無い端末の出力を比べて分かる | イメージの無い端末で「制限は効かない」と出るが、実は効いている | Docker Desktop では対応した（2026-11-29、#545。`SecurityOptions` に `apparmor` が無く、イメージから読んだキーも無い。イメージを消した端末での確かめはしていない） |
| 実のホストへ書く経路（`apply` と `revert`） | テストは fixture で実のパスへ書く経路を通らない。キーのある Linux の端末で `devbase userns apply` / `revert` を打つ確かめ（root で書く・`sysctl -w` で戻す）の記録は残っていない。読むだけの `devbase userns status` は、ホスト 0・目印ありのファイル・コンテナが動くカーネル 0 を出すことを確かめた | 書き込みか戻しのコマンドが実の環境で失敗する | 未確認 |
| リモートの docker context の接続先 | 確かめない（対象外）。`status` は接続先の値を出すが、`apply` は変えない | — | 対象外 |

## テスト観点

`tests/utils/test_userns.py`（`HostPaths` を tmp へ向け、偽の runner（`tests/utils/userns_fake.py`）を渡す。実のホストに触らない）:

- root で今の値が 1 のとき、目印と 0 の 2 行のファイルが作られ、`sysctl -p <ファイル>` が打たれること
- root でなく `sudo -n true` が通るとき、書き込みと `sysctl -p` が `sudo` を頭に持つこと
- `sudo -n` が通らず tty を開けるとき、説明が `sudo -v` の呼び出しより前に出ること
- `sudo -n` が通らず tty を開けないとき、ファイルが無いまま・`sudo -v` を呼ばず・打つコマンドが出て・終了コード 1 にあたること
- `sudo -v` が通らない・`KeyboardInterrupt` を出すとき、何も書かずに失敗で返ること
- 今の値 0・設定ファイルの上の値 0 のとき、runner が 1 度も呼ばれないこと
- 今の値 0・設定ファイルの上の値 1 のとき、ファイルが書かれ、再起動の後も 0 になる行が出ること
- キーが無いとき、docker 以外で runner が呼ばれず成功すること
- コンテナの印があるとき、ファイルが無いまま成功すること
- 辞書順で後のファイル（`99-hardening.conf`）が 1 を書くとき、そのパスが警告に出て、そのファイルが変わらず、「再起動の後も 0」が出ないこと。
  目印つきの devbase のファイルが 0 を書き今の値が 0 なら、`sudo` も `install` も打たないこと
- `sysctl -p` が失敗する・値が 0 にならないとき、前にファイルが無ければ消え、目印のある前のファイルがあれば中身が戻ること
- 目印の無いファイルがあり書く必要があるとき、そのファイルが変わらず `install` を打たず失敗すること
- `revert` が目印のあるファイルを消し、消した後の設定ファイルの上の値（`/usr/lib` の 10 が 1 を書くなら 1）を `sysctl -w` で渡し、
  `sysctl --system` を渡さないこと。設定ファイルの上の値が無いときは `sysctl` を渡さないこと
- `revert` が目印の無いファイルで runner を呼ばずに失敗し、ファイルが無いとき runner を呼ばずに成功すること
- `status` が 3 行を出し、書き込みが無いこと
- イメージがある runner で `--pull never` を含む `docker run` を打ち、無い runner で `docker run` を打たず `docker info` の結果で出し分けること。
  docker が無い・時間切れ・未知のオプションで未確認になること
- ホストを 0 にした後もコンテナが動くカーネルの値が 1 のとき、案内が出て、VM へ向けた書き込みが runner に渡らないこと
- runner に渡る呼び出しがすべて `stdin=subprocess.DEVNULL` を持つこと
- `config_value` が、同じ名前を先のディレクトリで置き換え、`-` の付いた行と `/` で書いたキーを読むこと
- autouse の fixture の下で、既定の runner を呼ぶと落ち、既定のパスが tmp を指すこと

`tests/commands/test_userns_command.py`:

- `status` が 3 行を出して 0、`apply` が外せたら 0・権限が無ければ 1、`revert` が成功・ファイル無しで 0・目印無しで 1、サブコマンド無しで 2 を返すこと

`tests/commands/test_init_userns.py`:

- `apply` が失敗・例外・`KeyboardInterrupt` で返っても `cmd_init` が 0 を返し、rc と補完が書かれていること
- `DEVBASE_SKIP_USERNS=1` で `apply` を呼ばず飛ばした 1 行を出し、空の値では呼ぶこと

`tests/cli/`:

- `_expand_argv` と `bin/devbase` の `resolve_command` で `u` が `up` に、`us` が `userns` に解決すること（`test_prefix_resolution.py`・`test_wrapper_dispatch.py`）
- `devbase --help`・bash と zsh の補完・`bin/devbase` の振り分けに `userns` が現れること（`test_completion.py`・`test_wrapper_dispatch.py`）

テストの全体（`env -u DEVBASE_ROOT uv run --locked pytest tests/ -q`）は、キーが 1 の Linux の端末で走らせても `/etc/sysctl.d` を
変えず、sudo を起動しない。

手動の確認:

- **未確認**: キーのある Linux の端末で `devbase userns apply` / `revert` を打ち、実のファイルと値が変わり戻ること（上の「未確認のまま残ること」）
- macOS の Docker Desktop で `devbase userns status` / `apply` / `revert` がホストを変えず、sudo を呼ばず、コンテナが動くカーネルの値を
  「キーが無い」と出すことを確かめた（#545）
- **未確認**: macOS で `install.sh` を打ち直す経路（`devbase init`）、Colima・OrbStack での値、VM の値が 1 のときの案内（上の「未確認のまま残ること」）

## 関連リンク

- [dev のインスタンスの security_opt](dev-security-opt.md)（コンテナの側の制限）
- [別ホストの Docker への dev コンテナ起動](remote-docker-context.md)（docker context）
- [導入の手引き](../user/getting-started.md)・[環境変数](../user/environment-variables.md)・[CLI リファレンス（トップレベル）](../user/cli-reference/01-toplevel.md)・[トラブルシューティング](../user/troubleshooting.md)
- 一次情報: sysctl.d(5)（<https://man7.org/linux/man-pages/man5/sysctl.d.5.html>）、Ubuntu 24.04 の `/usr/lib/sysctl.d/10-apparmor.conf` の注記、
  Codex のサンドボックスの手引き（<https://learn.chatgpt.com/docs/sandboxing.md>）、Ubuntu の AppArmor の userns の制限の解説
  （<https://discourse.ubuntu.com/t/understanding-apparmor-user-namespace-restriction/58007>）
- 課題: ホストの userns の制限を自動で外す（<https://github.com/devbasex/devbase/issues/533>）、設計 PR: <https://github.com/devbasex/devbase/pull/536>、実装 PR: <https://github.com/devbasex/devbase/pull/538>
