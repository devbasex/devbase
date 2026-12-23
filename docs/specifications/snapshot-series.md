# スナップショットの世代の系列（アカウントグループごとの保持と差分の積み先）

## 概要

スナップショットの世代は、控える**対象ボリュームの組**ごとの**系列**に分かれる。組は共通
ボリューム `devbase_home_ubuntu` とグループのボリューム `devbase_home_<group>` からなり、
共通ボリュームは固定のため、系列はアカウントグループと 1 対 1 に対応する。

- `devbase up` の自動スナップショットは、起動するグループの系列の**最新の世代**へ差分を積む。
  別のグループを起動してから戻っても、`full.tar.zst` を取り直さない
- 自動スナップショットの最小間隔（`DEVBASE_SNAPSHOT_MIN_INTERVAL_MINUTES`）は系列ごとに判定する
- ローテーションは系列ごとに `keep` 世代を残し、全体の上限（既定 `keep × 3`）を超えた分を系列を
  またいで古い順に消す。**各系列の最新の世代は消さない**
- ローテーションは消す前に世代の場所を検証し、`backups/` の外やシンボリックリンクの先を消さない

系列はどこにも保存しない。`snapshot.yml` のエントリの `volumes` からその場で導く。

新しい世代を積む系列のグループは、`up` の自動スナップショットでは起動するプロジェクトの宣言、
`snapshot create` では `--group` か実行時のプロジェクトの宣言から決まり、既定の値は無い（TUI の作成は
先にグループを選ばせる）。グループ名の規則は `volume.manager.validate_account_group` のもので、
予約語 `default` の系列は新しく作られない。旧既定のボリューム `devbase_home_default` の系列は、メタの
検証で名指しで許し、一覧・元のボリュームへの復元・コピー・削除・ローテーションができる
（[secret-backend.md](secret-backend.md) の「ボリュームの移行（`devbase project migrate-volume`）」）。

利用者向けの読み方は [スナップショットガイド: 系列](../user/snapshot-guide.md#系列) と
[CLI リファレンス: `devbase snapshot rotate`](../user/cli-reference/05-snapshot.md#devbase-snapshot-rotate)
にある。

## 対象範囲

- 自動スナップショットの積み先・新しい世代を作る条件・最小間隔の判定
- `devbase up` / `devbase down` / `devbase snapshot rotate` / TUI のローテーションの規則
- 世代の場所の検証（`_safe_snap_dir`）。`create` / `restore` / `copy` / `delete` / `rotate` が共有する。
  `list` は `rotate` と同じ判定で不正なエントリを一覧から外す
- 世代の作り直し（既にある世代のディレクトリへ full を作るときの手順・失敗の扱い・作り直しの途中の世代の復元の拒否）
- 復元の前の、復元先のボリュームを付けた稼働中のコンテナの検査
- ログの文言

含まない:

- 世代を名前で区別すること。`--name` の世代・`copy` の世代・`pre-restore-*` も対象ボリュームの組で
  系列に入り、同じ規則で消える。`pre-restore-*` は復元する世代の対象ボリュームの組で作られるため、
  復元した世代と同じ系列に入り、その系列の最新の世代になる（次の自動スナップショットはそこへ差分を積む）。
  名前付きの世代・`copy` の世代を守る仕組みは持たない。長く残す世代は `backups/` の外へ複製する
- 復元の対象・順序・失敗時の案内（作り直しの途中の印を持つ世代と、復元先のボリュームが使われているときに、復元の前に止めることを除く）
- `devbase snapshot list` / `devbase status` の表示（場所が不正なエントリを外すことを除く）。`status` の「最新」は `snapshot.yml` の最後の
  エントリ（最も新しく**作られた**世代）で、直前に差分を積んだ世代とは一致しないことがある
- 保持をバイト数で制限すること
- リモート扱いの `up`（自動スナップショットを作らない。[別ホストの Docker への dev コンテナ起動](remote-docker-context.md#自動スナップショット)）

## 用語

| 用語 | 意味 |
| --- | --- |
| 世代 | `backups/<名前>/` の 1 つ。`full.tar.zst` 1 つと、0 個以上の `incr-NNN.tar.zst` からなる |
| 対象ボリュームの組 | `snapshot.yml` のエントリの `volumes`（マウント名 → ボリューム名）。現行は `{ai: devbase_home_ubuntu, group: devbase_home_<group>}` |
| 系列 | 対象ボリュームの組が同じ世代の集まり。`volumes` が無い・空・dict でないエントリ（PLAN39 より前の旧レイアウト）は `{'': devbase_home_ubuntu}` の組として 1 つの系列になる |
| 系列の最新の世代 | 系列の中で `created_at` が最も新しい世代。同じ値なら `snapshot.yml` で後ろのもの |
| 全体の上限 | 系列をまたいで数えた世代の数の上限（`max_total`） |
| 復元前バックアップ | `restore` が書き戻す前に自動で作るフルの世代 `pre-restore-<時刻>`。復元する世代の対象ボリュームの組を控える。実行時の `DEVBASE_ACCOUNT_GROUP` には依らない。名前が既にある世代（ディレクトリ・シンボリックリンク・`snapshot.yml` のエントリ）と重なったら、その世代を作り直さず、末尾に通し番号を付けた名前（`pre-restore-<時刻>-2`、それも重なれば `-3` …）で新しく作る。通し番号の名前もほかの `pre-restore-*` と同じ系列・保持の規則で扱う。控えに失敗したら警告を出し、その呼び出しで作ったディレクトリだけを消して、控え無しで復元を続ける |
| 世代の作り直し | [用語集](../glossary.md)の語。起きる場面と手順は下の「[世代の作り直し](#世代の作り直し)」 |

## 構成要素

| 要素 | 置き場所 | 責務 |
| --- | --- | --- |
| 系列の解決 | `lib/devbase/snapshot/manager.py` の `SnapshotManager.series_key` / `series_label` / `_entry_volumes` / `_series_entries` / `series_latest` | エントリを系列に分け、系列の最新の世代を返す。系列の表示名を作る |
| 積み先の判定 | 同 `auto_snapshot_target` | 積み先の世代の名前か、新しい世代を作るべきこと（`None`）を返し、理由をログへ出す |
| 最小間隔の元 | 同 `last_snapshot_time(volumes=None)` | 渡された組の系列の世代のアーカイブの mtime の最大を返す |
| 保持 | 同 `rotate(keep, max_total)` と、副作用の無い `_rotation_plan` | 削除候補を決め、場所を検証してから消す |
| 世代の作り直し | 同 `_create_full` / `_has_previous_files` / `checked_backup_command` / `_install_rebuilt_full` / `_replace_snap_meta` / `_discard_rebuild_temps`、`restore`（印の検査）。仮の名前は定数 `FULL_ARCHIVE_TMP`・`SNAR_FILE_TMP`・`META_FILE_TMP`、印は `REBUILDING_KEY` | 前のファイルを持つ世代へ full を作るとき、仮の名前へ控えてから決まった順で入れ替える。作り直しの途中の印を持つ世代の復元を止める（下の「世代の作り直し」） |
| 復元先を使うコンテナの検査 | 同 `_reject_volumes_in_use`。調べるのは移行と共有の `lib/devbase/volume/manager.py` の `running_container_problems` | 復元先のボリュームを付けた稼働中のコンテナがあれば復元を止める（下の「復元先を使う稼働中のコンテナ」） |
| 世代の場所の検証 | 同 `_safe_snap_dir` | 名前・シンボリックリンク・`backups/` の外を `SnapshotError` で止める |
| 差分の作成 | 同 `_create_incremental` / `_reject_blocked_incremental` / `checked_backup_command` / `_install_incremental` / `_complete_pending_incremental` / `_discard_incremental_temps` / `_record_incremental`。仮のファイルの削除は作り直しと共有の `_discard_temps`。仮の名前は定数 `INCR_ARCHIVE_TMP`・`SNAR_FILE_TMP`、組の snar は `snar_pending_name`・`SNAR_PENDING_GLOB` | 既存の世代へ差分を積むとき、世代の snar の写しと仮の名前の差分へ控え、成功してから差分 → snar の順に改名で置く。置き終えなかった組は次の差分の作成が先に揃える（下の「差分の作成」） |
| 自動スナップショット | `lib/devbase/commands/container.py` の `_auto_snapshot` / `_should_skip_by_interval` | 最小間隔を系列で判定し、判定の結果に従って `create` と `rotate()` を呼ぶ |
| 自動ローテーション | 同 `cmd_down` | `mgr.rotate()` を既定の引数で呼ぶ |
| 手動ローテーション | `lib/devbase/cli.py`（`--keep` / `--max-total`）、`lib/devbase/commands/snapshot.py` の `cmd_snapshot` / `_snapshot_rotate` | 引数を `rotate` へ渡す。`max_total` は `getattr(args, 'max_total', None)` で受ける |
| TUI | `lib/devbase/tui/actions_snapshot.py` の `_op_rotate` | 「グループごとに保持する世代数 (--keep)」だけを問い、`max_total` は渡さない |

世代の規則は `manager.py` に置き、`container.py` は判定の結果に従って作成を呼ぶだけにする。

```mermaid
classDiagram
    class SnapshotManager {
        +volumes: dict
        +series_key(volumes)$ tuple
        +series_label(volumes)$ str
        +series_latest(volumes) dict|None
        +auto_snapshot_target(max_incrementals) str|None
        +last_snapshot_time(volumes) datetime|None
        +rotate(keep, max_total) RotateResult
        -_rotation_plan(snapshots, keep, max_total) list
        -_safe_snap_dir(name) Path
        -_series_entries(volumes) list
        -_entry_volumes(entry)$ dict
        -_entry_age(entry, index)$ tuple
    }
    class 世代のエントリ {
        +name
        +created_at
        +updated_at
        +incremental_count
        +volumes
    }
    SnapshotManager ..> 世代のエントリ : snapshot.yml から読む
```

`系列` は型として持たない。`series_key(volumes)` が返すタプルを辞書のキーにして、その場で
エントリを束ねる。

系列の判定とローテーションはホストの Python の中だけで完結し、Docker を呼ばない。Docker を
呼ぶのは既存の `create` のアーカイブ作成だけで、この規則は呼ぶ回数（full か差分か）を決める。

## 仕様

### 系列の識別

- `series_key(volumes)` は `tuple(sorted((str(k), str(v)) ...))`。値は検証しない。キーとして比べる
  だけで、マウントには使わないためである。マウントに使う値は従来どおり `snapshot_volumes` が
  `meta.yml` から検証して返す
- 判定には `meta.yml` ではなく `snapshot.yml` を使う。ローテーションが全世代の `meta.yml` を読まずに
  済み、壊れた `meta.yml` の検証エラーでローテーション全体が止まらない
- `series_label(volumes)` は `group` があれば `グループ <名前>`（`devbase_home_` を外した名前）、
  無ければ `旧レイアウト（共通ボリュームのみ）`
- 世代の新旧は `(created_at, snapshot.yml での位置)` で比べる（`_entry_age`）。`created_at` が無い
  エントリは空文字として最も古い。引用符なしの日時は YAML が `datetime` で返すため、`isoformat()` の
  文字列に揃えて比べる

**系列を保存しない理由**: エントリは PLAN39 以降すべて `volumes` を持ち、系列はそこから一意に決まる。
別に保存すると `volumes` と食い違ったときの規則と既存の `snapshot.yml` の移行が要る。導けば移行が
無く、変更前の devbase へ戻しても同じ `snapshot.yml` を読める。

### 差分の積み先

`auto_snapshot_target(max_incrementals=10)` は次の順に判定する。対象は `self.volumes`（起動する
グループの組）の系列である。

| 順 | 条件 | 結果 | ログ |
| --- | --- | --- | --- |
| 1 | 系列に世代が無い | `None` | INFO `{系列} の世代がまだ無いため、新しい世代を作成します` |
| 2 | 系列の最新の世代が `_safe_snap_dir` を通らない（不正な名前・シンボリックリンク・`backups/` の外） | `None` | WARNING `{系列} の最新の世代 '{名前}' は扱えないため、新しい世代を作成します: {理由}` |
| 3 | 最新の世代のディレクトリがあり、その `meta.yml` の組が `self.volumes` と違う | `None` | INFO `世代 {名前} の meta.yml の対象ボリューム ({組}) が {系列} と一致しないため、新しい世代を作成します` |
| 4 | 最新の世代のディレクトリがあり、その `meta.yml` の `archive_root` が `members` でない | `None` | INFO `世代 {名前} は控えの起点が古い形 (/source) のため、新しい世代を作成します` |
| 4a | 最新の世代のディレクトリがあり、その `meta.yml` の `exclude` が無い（除外を持たない世代）か、`backups/exclude.yml` を読めて今の除外の一覧と集合として違う | `None` | INFO `世代 {名前} は今と違う除外の一覧で作られているため、新しい世代を作成します` |
| 5 | 最新の世代の `incremental_count` が上限以上 | `None` | INFO `世代 {名前}（{系列}）の差分が上限 ({上限}) に達したため、新しい世代を作成します` |
| 6 | それ以外 | 最新の世代の名前 | 出さない |

- 順 2 は、通らない世代へ積もうとすると `create` が止まり、`rotate` は系列の最新を消さないため、
  起動のたびに同じ失敗を繰り返すことを防ぐ。新しい世代を作れば、扱えない世代は最新でなくなり、
  次のローテーションで一覧から外れる
- ディレクトリが無い世代の名前を返したときは、`create(name=...)` が新しいディレクトリとして
  full を作る
- 順 4 は控えの起点の違いを見る。tar の起点は各ボリュームのマウント先（`-C /source ai group`）で、
  `full` を作るときに `meta.yml` へ `archive_root: members` を書く。以前の起点 `/source`（`.`）は
  コンテナを起動するたびに作られて inode が変わるため、GNU tar が毎回新しいディレクトリとみなし、
  差分がボリューム全体になっていた。その形の snar へ積んでも同じく全体が入るため、新しい世代へ倒す。
  名前を明示してその形の世代へ差分を作ろうとすると、`_create_incremental` が理由を示して `SnapshotError` で
  止める。旧レイアウト（ルートへ直接マウント）の `full` は起点が `.` のままなので `archive_root` を書かない
- 名前を明示して組の違う世代へ差分を作ろうとすると、`_create_incremental` が理由を示して
  `SnapshotError` で止める（旧レイアウトの世代へは差分を積まない）
- 順 4a は除外の一覧（既定の除外と `backups/exclude.yml`。[スナップショットの除外の一覧](snapshot-exclude.md)）の違いを見る。1 つの世代は full を
  作ったときの一覧で差分も積む。違う一覧の差分を積むと、外したパスが full の時点の中身で復元されるためである。
  `backups/exclude.yml` を読めない間は、記録を持つ世代を違うと判定せず順 5 へ進み、その記録の一覧で積む
  （読めない設定で新しい世代ができ、ローテーションで古い世代が消えるのを防ぐ）。名前を明示して除外の一覧の
  違う世代（記録の無い世代を含む）へ差分を作ろうとすると、`_create_incremental` が snar に触る前に
  `SnapshotError` で止める。比べる順は組 → `archive_root` → 除外の一覧で、snar 無しのフォールバックより前に置く

**間に別グループの起動を挟んでも、系列の最新の世代へ積む。** `snapshot.snar` は世代ごとにあり、
系列が同じならアーカイブのレイアウト（`/source/ai` と `/source/group`）もマウントするボリュームも
同じで、snar の記録と今のツリーのパスが対応する。間に変わった共通ボリュームの中身は「前回の差分
からの変更」として次の差分に入るだけである。代償として、共通ボリュームの変化は系列ごとに別々に
控えられる。

### 差分の作成

既存の世代へ差分を積むとき（`create --name <名前>` の `--full` なし・`devbase up` の自動スナップショット）、`_create_incremental` は
組・控えの起点・除外の一覧の検査を通った後に次の順で進む。

1. 前の中断で置き終えなかった組の snar（`snapshot.snar.pending-NNN`）を片付ける。組の差分 `incr-NNN.tar.zst` が置かれていて世代が
   `snapshot.snar` を持てば、組の snar を `snapshot.snar` へ改名して組を揃える。そうでなければ組の snar を消す。どちらもできなければ
   `SnapshotError` で止め、古い snar から次の差分を作らない
2. 前の中断の残りの仮のファイル（`incr.tar.zst.new`・`snapshot.snar.new`）を消す。snar の有無の判定より前に消し、snar の無い世代の
   作り直しにも持ち込まない
3. `snapshot.snar` が無ければ full へ切り替える（「世代の作り直し」）
4. ホストで `snapshot.snar` を `snapshot.snar.new` へ写し、`checked_backup_command(backup_command('incr.tar.zst.new', …, snar='snapshot.snar.new'))`
   を docker で打つ。tar は世代の `snapshot.snar` に触らない。失敗の定義は作り直しと同じ（tar が 2 以上、または zstd が 0 以外。tar の 1 は通す）
5. 成功したら `snapshot.snar.new` → `snapshot.snar.pending-NNN`、`incr.tar.zst.new` → `incr-NNN.tar.zst`、`snapshot.snar.pending-NNN` →
   `snapshot.snar` の順に改名する。NNN は置く差分の番号で、今までどおり `incr-*.tar.zst` の本数から決める。差分の改名で止まれば
   組の snar を消す
6. `meta.yml`（`type: incremental`・`files` に足す・`incremental_count`）と `snapshot.yml` のエントリを更新する

写し・控え・改名のどこで失敗しても、仮のファイルを消して `SnapshotError` を返す（「エラー処理」）。差分を置いた後の snar の改名で止まったときだけ、組の snar を残す。差分の作成は `snapshot.snar.bak` を作らない。
前の devbase が作った `snapshot.snar.bak` には触らず、世代の作り直しが消す。

常に成り立つ条件:

- 控えのコマンドか snar の写しが失敗したら、世代のファイルの一覧と各ファイルのバイト列は打つ前と同じで、`snapshot.yml` も変わらない
- `snapshot.snar` は、その状態を作った控えの差分が `incr-NNN.tar.zst` として置かれた後でだけ進む。どこで止まっても世代は
  (a) snar も差分の列も打つ前と同じ、(b) 新しい差分が置かれ snar は打つ前と同じで、その差分の組の snar が `snapshot.snar.pending-NNN` に残る、
  (c) 新しい差分が置かれ snar が進んだ、のどれかである。「snar が進み新しい差分が無い」にはならない
- (b) で止まった世代へ次の差分を作ると、先に組の snar を `snapshot.snar` へ置いてから控える。打つ前の snar から控えて (b) の差分の分を
  重ねて含むと、ディレクトリの改名（A→B を (b) の差分に、B→C を次の差分に持つ）が次の差分で A→C になり、A の無い復元で失敗して C が欠ける。
  復元は (b) の差分とその後の差分を番号の順に当てて、最後の差分の時点になる。(b) の `meta.yml` の `files` と `incremental_count` は
  置かれた差分を数えないが、`files` を読む処理は無く、`incremental_count` は次の差分の成功で本数どおりに戻る
- 組の snar の名前は `incr-*.tar.zst` の glob・`is_archive_file`・`_has_previous_files` に当たらない。世代の作り直しは `snapshot.snar` と一緒に消す
- 仮のファイルの名前は `incr-*.tar.zst` の glob・`is_archive_file`・`_has_previous_files` に当たらず、番号の決め方・最小間隔・復元の差分の列に入らない
- 成功した差分の作成の結果（アーカイブの一覧・`snapshot.snar`・`meta.yml`・`snapshot.yml` のエントリ）は、この規則の前と同じである

`_create_incremental` を呼ぶのは `create` だけで、`devbase up` の自動スナップショットは `create(name=…, full=False)` を通る。
`create` は世代を書き終えてから `_update_global_metadata` で `snapshot.yml` を更新するため、差分の作成が例外で止まると一覧は更新されない。

```mermaid
sequenceDiagram
    participant CR as create
    participant CI as _create_incremental
    participant G as backups/名前/
    participant D as docker の tar・zstd
    participant IN as _install_incremental
    CR->>CI: 差分を積む(名前)
    CI->>CI: 組・控えの起点・除外の一覧の検査（_reject_blocked_incremental。止まれば SnapshotError）
    CI->>G: 置き終えなかった組を揃える（_complete_pending_incremental。できなければ SnapshotError）
    CI->>G: 前の中断の仮のファイルを消す（_discard_incremental_temps）
    alt snapshot.snar が無い
        CI->>CR: _create_full へ切り替える（世代の作り直し）
    end
    CI->>G: snapshot.snar を snapshot.snar.new へ写す
    CI->>D: checked(tar --listed-incremental=snapshot.snar.new | zstd -o incr.tar.zst.new)
    CI->>IN: 置く(NNN)
    IN->>G: snapshot.snar.new → snapshot.snar.pending-NNN
    IN->>G: incr.tar.zst.new → incr-NNN.tar.zst（失敗なら組の snar を消す）
    IN->>G: snapshot.snar.pending-NNN → snapshot.snar
    alt 写し・控え・改名のどれかが失敗
        CI->>G: 仮のファイルを消す（組の snar は残す）
        CI-->>CR: SnapshotError
    end
    CI->>G: meta.yml を更新（_record_incremental）
    CR->>CR: _update_global_metadata
```

差分の作成の間の世代の状態（(a)〜(c) は上の常に成り立つ条件のもの）:

```mermaid
stateDiagram-v2
    [*] --> 打つ前: 検査を通り、組を揃え、仮のファイルを消した
    打つ前 --> 打つ前: 写しか控えが失敗し仮のファイルを消した（a）
    打つ前 --> 控えた: 写しと控えが成功
    控えた --> 打つ前: snar の組の名前への改名か差分の改名が失敗し、組の snar と仮のファイルを消した（a）
    控えた --> 差分を置いた: 差分を改名した
    差分を置いた --> 差分を置いた: snar の改名が失敗し、組の snar が残った（b）
    差分を置いた --> snarを進めた: 組の snar を snapshot.snar へ改名した（c）
    snarを進めた --> [*]: meta.yml と snapshot.yml を更新
```

「打つ前」「控えた」の間、世代の本来の名前のファイルは 1 つも変わらない。描いていない遷移（「打つ前」から snar だけが進む、
「控えた」から snar が先に進む）は起こらない。「snar を進めた」の後で `meta.yml` か `snapshot.yml` の書き込みに失敗したときの扱いは
この規則の外である。

**仮の名前へ控える理由**: tar は zstd の成否に関わらず `--listed-incremental` に渡した snar を書き換える。世代の `snapshot.snar` を渡さず
写した仮の snar を渡せば、控えが失敗してもプロセスが止められても世代の本来の名前のファイルは変わらない。`snapshot.snar.bak` から戻す形は、
戻す操作そのものが失敗し得て、プロセスが止められたときは走らないため採らない。

**差分を先に置き、間の snar を組の名前で残す理由**: snar を先に進めると、間で止まった世代は「snar が進み新しい差分が無い」になり、
次の差分が失敗の前の変更を欠く。差分を先に置いて止まった世代へ打つ前の snar から次の差分を控えると、置いた差分の分を重ねて含み、
ディレクトリの改名が復元で当てられない（常に成り立つ条件の 3 つ目）。組の snar を残せば、次の差分の作成が先に組を揃えてから控えられる。

**snar をホストで写す理由**: 控えのコマンドが作り直しと同じ `checked_backup_command(backup_command(…))` の形のままになり、写しの失敗が
docker の前の `OSError` として分かれる。コンテナの中で `cp … &&` を前に付けると、`cp` の失敗が `PIPESTATUS` の判定を読みにくい経路で
偽にする。写すのは KB の桁の snar 1 本だけである。

**仮の名前を番号の無い固定の名前にする理由**: 前の中断の残りが名前 1 つを消すだけで片づき、番号が変わった後の残りを探す処理が要らない。
状態ファイルの仮の名前は作り直しと同じ `snapshot.snar.new` を使い、どちらの経路も控えの前に消すため、互いの残りを取り違えない。
名前を指定した `--full` の作り直しは `incr.tar.zst.new` を消さない。残っても世代のどの読み手にも当たらず、次の差分の作成が消す。

**`snapshot.snar.bak` を作らない理由**: 差分の作成が失敗で snar を変えなくなり、`.bak` から戻す場面が無い。作り続けると、読む処理の無い
ファイルが差分のたびに書き換わり、戻す手がかりと読み違える。前の devbase も `.bak` を読まないため、作らなくなっても戻した devbase で困らない。

**仮のファイルを消せないときに続け、改名の失敗を `SnapshotError` に包む理由**: 仮のファイルの削除は本来の名前のファイルに触らないため、
消せなくても世代は (a)〜(c) のどれかのままである。消せない残りは次の控えの前に消し直し、それでも消せなければ zstd が既にある出力を拒んで
控えが失敗するため、残りが差分として使われない。`cmd_snapshot` は `SnapshotError` しか受けないため、`OSError` のまま出すと `create --name` が
終了コード 1 でなく異常終了になる。

### 最小間隔

`_auto_snapshot` は `last_snapshot_time(mgr.volumes)` で、起動するグループの系列の世代だけを見る。

- 系列の世代（`snapshot.yml` のエントリ）のうち、名前が単一の要素で、シンボリックリンクでない
  実ディレクトリだけを走査する。`volumes` を省くと `backups/` の全ディレクトリを走査する
- 数えるのはアーカイブ（`full.tar.zst` / `incr-*.tar.zst`）の mtime だけで、`meta.yml` /
  `snapshot.snar` / `*.bak` は数えない。作成に失敗しても残りうるためである
- `間隔 > 0` かつ `0 ≤ 経過 < 間隔` なら飛ばす。経過が負（mtime が未来）なら飛ばさない。
  `DEVBASE_SNAPSHOT_MIN_INTERVAL_MINUTES=0` はどの系列でも飛ばさない

**系列ごとにする理由**: 全体で判定すると、acme を控えた直後に initech を起動したとき、initech の
系列は何時間も控えていなくても飛ばされる。系列ごとにして控える回数が増えても、2 回目以降は差分になる。

### 保持

`rotate(keep=3, max_total=None)`:

1. `max_total` を省けば `keep × 3`。`keep < 1` か `max_total < 1` なら `SnapshotError`（何も消さない）
2. エントリを `series_key` で束ね、各系列を古い順に並べ、古い側から `len - keep` 件を削除候補にする
   （理由: 系列ごとの保持）
3. 残りの総数が `max_total` を超える間、残りが 2 件以上の系列の最古の世代のうち最も古い 1 件を
   削除候補にする（理由: 全体の上限）。そうした系列が無ければ警告して打ち切る
4. 候補が無ければ消した数・外した数とも 0 を返し、`snapshot.yml` を書かない
5. 候補ごとに `_safe_snap_dir` で検証し、通ればディレクトリを消す。通らなければディレクトリを
   消さず、一覧からだけ外して警告する
6. 残りを古い順に並べて `snapshot.yml` へ保存し、`max_generations` に `keep` を書く。
   `RotateResult` を返す。`deleted` は検証を通って消した（ディレクトリが既に無かったものを含む）数、
   `removed` は場所が不正なため一覧からだけ外したエントリの数で、互いに重ならない

常に成り立つこと:

- **各系列の最新の世代は `rotate` では消えない。** 次の差分の積み先であり、消すとそのグループの次の
  起動で full を取り直すことになる。使わなくなったグループや旧レイアウトの系列の最新の世代も残り、
  不要なら `devbase snapshot delete` で消す
- ディスクに載る世代の数は、`rotate` の後に `max(max_total, 系列の数)` を超えない
- 旧レイアウトの系列は 1 つの系列として数え、他の系列の保持に影響しない

**全体の上限を持つ理由**: 系列ごとの保持だけでは、使わなくなった系列が 3 世代ずつ残り続け、
グループの数だけディスクの使用量が増える。既定を `keep` と独立した定数にしないのは、`--keep` を
増やした利用者の上限が黙って指定より少なくなるためである。バイト数で持たないのは、1 世代の大きさが
差分の数で 1 桁以上振れ、何世代残るかを予測できないためである。

`devbase up`（作成の後）と `devbase down` は `rotate()` を既定の引数（系列ごと 3・全体 9）で呼ぶ。
手動の `--keep` / `--max-total` は保存せず、その 1 回だけに効く。4 グループ以上の端末では、
自動のローテーションで各系列の世代が 3 未満になりうる。自動のローテーションの上限を変える手段は
持たない。

### `devbase snapshot rotate`

| 項目 | 内容 |
| --- | --- |
| 形 | `devbase snapshot rotate [--keep N] [--max-total M]` |
| `--keep N` | 系列（グループ）ごとに残す数。既定 3 |
| `--max-total M` | 全体の上限。既定 `N × 3`。各グループの最新の世代は上限を超えても残す |
| 失敗 | `N < 1` / `M < 1` は `SnapshotError` → `cmd_snapshot` がエラーを出して終了コード 1 |
| TUI | `keep` だけを問い、`max_total` を渡さない。`cmd_snapshot` は `getattr` で受け、既定の `keep × 3` で動く |
| 締めの 1 行 | `_snapshot_rotate` は `rotate` が返す消した数と外した数で決める。どちらも 0 なら `ローテーション不要です`。消した世代は無いが場所が不正なエントリを一覧から外したときは、外した数と「削除した世代はありません」を伝える行を出す。消した世代があるときは `rotate` の INFO に続けて、外したエントリがあれば外した数の行を添える。どの場合も、何かを消すか外したら `ローテーション不要です` は出さない |

**`--keep` の意味を「全体で残す数」から「系列ごとに残す数」へ変えた。** 自動のローテーション
（系列ごと）と同じ語を同じ意味にするためである。同じ値で残る世代の**数**は変更前より減らないが、
**どの世代が残るか**は変わりうる（全体の上限は、世代の多い系列の古い世代を、他の系列の最新の世代より
先に消す）。

### 世代の場所の検証

`_safe_snap_dir(name)` は次の順に判定し、通らなければ `SnapshotError` にする。

1. 名前が `is_single_segment_name` を満たさない（`../outside` など）
2. `backups/<名前>` がシンボリックリンク（リンク先が `backups/` の外・兄弟の `backups-outside/`・
   `backups/` の中の別の世代のどれでも）
3. 解決後のパスが `Path.is_relative_to(backups_dir.resolve())` でない

- 包含は文字列の前方一致ではなく**パスの要素の単位**で比べる。前方一致では兄弟の
  `backups-outside/` が `backups` で始まるため通ってしまう
- devbase はリンクの世代を作らない。リンクを通すと、リンク先がどこでも `delete` が実体を消しうる
- `backups/` 自体をリンクにした構成は、解決後の `backups/` と比べるため使える
- `create` / `restore` / `copy` / `delete` はこの検証で止まり、ボリュームへの書き込みもディレクトリの
  作成・削除も起こさない。`rotate` だけは止まらず、そのエントリを一覧から外して警告する。不正な
  エントリ 1 つで `devbase down` のたびにローテーション全体が止まるのを避けるためである
- `list()`（`devbase snapshot list`・`devbase status`・TUI の選択）は `rotate` と同じ検証の段 `_entry_dir`
  （`name` が無い・上の 3 つ・場所にディレクトリ以外がある）で不正なエントリを判定し、中を読まずに警告して
  一覧から外す。`snapshot.yml` は書き換えない

### 世代の作り直し

`_create_full` は、世代に前のファイル（`full.tar.zst`・`snapshot.snar`・`incr-*.tar.zst` のどれか）があれば
世代の作り直しとして控える（`_has_previous_files`）。無ければ本来の名前（`full.tar.zst`・`snapshot.snar`）へ直接控え、最後に
`meta.yml` を書く。どちらの控えのコマンドも `checked_backup_command` で包み、tar の終了コードが 2 以上なら失敗とする。

作り直しになる場面は、`_create_full` を呼ぶ経路のうち、世代のディレクトリに前のファイルがあるものである。
復元前バックアップ（`_backup_before_restore`）は毎回新しいディレクトリへ作るため、作り直しにならない。

| 場面 | 呼び出し元 |
| --- | --- |
| 既にある世代の名前へ `devbase snapshot create --name <名前> --full` を打つ | `create` |
| `snapshot.snar` の無い世代へ差分を指定する（`create --name <名前>`・自動スナップショット）。組・控えの起点・除外の一覧の検査を通った後で full へ切り替わる | `_create_incremental` |

既にある名前への `--full` は拒まずに受け付ける。利用者の文書が名前付きの `--full` を例に挙げ、同じ名前で取り直す
使い方を禁じていないためである。前の時点を残したい利用者は、別の名前で作るか、先に `snapshot copy` で写す。

**判定を前のファイルの有無に置く理由**: 新しい世代のアーカイブと `meta.yml` を変えずに済む。
`create` の `is_new` で分けると、snar の無い世代への差分の切り替えを拾えない。

作り直しの手順:

1. 前の中断の残りの仮の名前のファイル（`full.tar.zst.new`・`snapshot.snar.new`・`meta.yml.new`）を消す
2. 前の `snapshot.snar` を tar に渡さず、空から始まる `snapshot.snar.new` と `full.tar.zst.new` へ控える
   （tar はレベル 0 でボリュームの全体を控える）。除外の一覧は新しい世代と同じ規則（`_excludes_for`）で決める。
   控えのコマンドは `checked_backup_command` で包み、tar の終了コードが 2 以上、または zstd の終了コードが
   0 以外のときに失敗とする。パイプ全体の終了コード（zstd のもの）だけでは判定しない。tar が読み取りで
   止まっても zstd は成功するため、パイプの終了コードだけで判定すると、壊れた控えで前の full と差分を消してしまう。
   tar の 1（読む間にファイルが変わった）は通す。新しい世代へ直接控えるときも同じ判定を使う
3. 控えが成功したら `_install_rebuilt_full` が次の順に 1 つずつ入れ替える。改名は同じディレクトリの中の
   `os.replace` で、ファイルを写さない
   1. 差分の組の snar（`snapshot.snar.pending-NNN`）と `snapshot.snar.bak` と `snapshot.snar` を消す
   2. `incr-*.tar.zst` を番号の大きい順に消す
   3. `meta.yml` を新しい控えの内容に `rebuilding: true` を足した形へ置き換える
   4. `full.tar.zst.new` を `full.tar.zst` へ改名する
   5. `meta.yml` を新しい控えの内容（印無し）へ置き換える
   6. `snapshot.snar.new` を `snapshot.snar` へ改名する
4. INFO を 1 行出す（名前と除いた差分の本数）。`snapshot.yml` のエントリは `create` が
   今の規則（`_update_global_metadata`）で更新する。`incremental_count` は 0、`updated_at` は今の時刻、`volumes` は
   作り直した `meta.yml` の組になり、`created_at` は変えない。エントリは 1 件のままである

`meta.yml` の置き換えは `meta.yml.new` へ書いてから改名し（`_replace_snap_meta`）、途中まで書いた `meta.yml` を残さない。
作り直した `meta.yml` は `type: full`・`files: [full.tar.zst]`・`incremental_count: 0`・作り直した時点の
`volumes`・`exclude`・`created_at` を持つ（新しい世代と同じ `_full_meta` で組む）。`meta.yml` の `created_at` を読む処理は無く、
系列の新旧とローテーションは `snapshot.yml` の `created_at` だけで決まる。

**仮の名前へ控える理由**: 前の `snapshot.snar` を控えのコマンドに渡すと、tar は zstd の成否に関わらず snar を書き換え、
zstd は既にある `full.tar.zst` を上書きしない。仮の名前と空の状態ファイルへ書けば、控えが失敗しても前のファイルは変わらない。

**入れ替えの順の理由**: 最初に snar を消すと、以後どこで止まっても次の `create` が snar の無い経路で作り直す。差分を
番号の大きい順に消すと、残るのは前の full から番号の小さい順に続く差分で、ある時点へ順に戻せる。`restore` は消すボリュームと
書き戻す起点を `meta.yml` から読むため、`full.tar.zst` と `meta.yml` が別の控えのものになる間は印を立てて復元を拒む
（`meta.yml` を消して印の代わりにすると、`snapshot_volumes` が旧レイアウトとして読み、別の組のボリュームを消す）。
状態ファイルを最後に入れ替えるのは、印を外せずに止まった世代へ差分を積ませず、作り直しで印を外させるためである。

入れ替えの途中で止まった世代の状態:

| 止まった所 | 復元で戻る時点 | 次の `create`（名前の指定・自動スナップショット） |
| --- | --- | --- |
| 3.1 の後（snar 無し） | 前の世代と同じ（前の full と全部の差分。`meta.yml` は前のまま） | snar の無い世代の経路で作り直す |
| 3.2 の途中（差分を減らした） | 前の full と、残った番号の小さい差分の時点（`meta.yml` は前のまま） | 同上 |
| 3.3 の後（印付き） | 復元しない（`meta.yml` は新しい組、`full.tar.zst` は前の組） | 同上 |
| 3.4 の後（新しい full） | 復元しない（印を外す前に止まった） | 同上 |
| 3.5 の後（印無し） | 新しい full の時点 | 同上 |

復元は `incr-*.tar.zst` を glob で拾うため、`meta.yml` の `files` が前のままでも、残った差分だけを当てる。

常に成り立つ条件:

- 控えのコマンドが失敗したら（手順 2 の定義: tar が 2 以上、または zstd が 0 以外）、仮の名前のファイルを消して `SnapshotError` を投げ直す。世代の既存のファイルは
  1 バイトも変わらず、ファイルは増えない。`snapshot.yml` も変わらない
- 作り直しに成功した世代は、`full.tar.zst` と `snapshot.snar` が同じ 1 回の控えから作られ、`incr-*.tar.zst`・
  `snapshot.snar.bak`・差分の組の snar（`snapshot.snar.pending-NNN`）・作り直しの仮の名前のファイル（`full.tar.zst.new`・`snapshot.snar.new`・`meta.yml.new`）を持たない。
  前の中断で残った差分の作成の `incr.tar.zst.new` は作り直しが消さず、次の差分の作成が消す
- 入れ替え（手順 3）の途中で止まった世代は `snapshot.snar` を持たない。次の `create`（名前の指定・自動
  スナップショット）は snar の無い世代の経路で作り直す
- 入れ替えの途中で止まった世代は、次のどちらかである
  - `meta.yml` に印が無く、`full.tar.zst` と `meta.yml` が同じ 1 回の控えのもので、前の full から番号の
    小さい順に続く差分とともにある時点へ戻せる
  - `meta.yml` が `rebuilding: true` を持つ。`restore` はこの世代を、復元前バックアップとボリュームの消去の前に
    `SnapshotError` で止める
- 作り直しても `snapshot.yml` のエントリは 1 件のままで、`created_at` は変わらない
- 前のファイルを持たない世代の full の作成（新しい名前・`devbase up` の新しい世代・復元前バックアップ）は、
  本来の名前へ直接控え、アーカイブと `meta.yml` の形がこの規則の前と同じで、作り直しの INFO を出さない。
  控えのコマンドが失敗したら（tar が 2 以上、または zstd が 0 以外）、`meta.yml` と `snapshot.yml` に記録しない
- 作り直しの間に `backups/<名前>/` が一時に使うディスクは、最大で前の世代の大きさと新しい full の大きさの和である
  （仮の名前のファイルを同じディレクトリに置き、改名で入れ替える）
- 作り直した後は、その世代から前の時点へ戻す手段は無い

入れ替えの途中で失敗したときは、成功として返さず `SnapshotError` で知らせる（「エラー処理」）。世代は上の表のどれかの状態で残り、
同じ名前への `--full` か次の `create` で作り直せる。仮の名前のファイルを消せないときだけは「ファイルは増えない」が破れる。
そのときは警告を出して残し、次の作り直しが控えの前に消す。

同じ秒に復元前バックアップの名前が重なっても、既にある `pre-restore-<時刻>` の世代は作り直さず、通し番号の名前で新しく作る
（用語の表の「復元前バックアップ」）。復元する世代がその名前の世代そのものでも、展開するのは打つ前のその世代の中身であり、
同じ秒に復元を 2 回打つと復元前バックアップが 2 つ残る。

### 復元先を使う稼働中のコンテナ

`restore` は復元先のボリュームの直下をすべて消してから書き戻す。復元先には共通ボリューム `devbase_home_ubuntu` が
入るため、どのグループの世代を戻しても、別のグループのプロジェクトのコンテナに影響する。

- 復元する世代の対象ボリュームの組を読んだ後、復元前バックアップと消去の前に、組のボリュームごとに
  `docker ps --filter volume=<ボリューム>` で稼働中のコンテナを調べる。1 つでもあれば、ボリュームとコンテナの名前を挙げ、
  `devbase down` を案内して `SnapshotError` で止まる。復元前バックアップは作らず、ボリュームは変えない
- `devbase down` は `rotate()` も呼び、これから復元する世代を消し得る（手動の `create` で保持の数を超えた後に、最も古い世代を
  戻すときなど）。そのため、世代を減らさない `docker stop <コンテナ名>` での止め方も同じエラーで案内する
- 稼働中のコンテナを確かめられない（`docker ps` の失敗・`docker` が無い）ときも、同じく何もせずに止まる
- 承知のうえで進めるオプションは持たない。動いているプロセスの書き込みが戻した中身と混ざり、復元の結果を保証できないため
- 止まっているコンテナは妨げない
- 調べるのは 1 回で、調べた後に起動したコンテナは拾わない。復元が終わるまで起動しないことを利用者の文書に書く

## データ・設定

**形は変えていない。** 移行は無く、変更前の devbase も同じファイルを読める。各世代の `meta.yml` に
足した `exclude`（#368）は、変更前の devbase が読み捨てる。作り直しの途中だけ `meta.yml` に立つ `rebuilding` も
キーを持たない世代は今のとおり読め、変更前の devbase は読み捨てる（印を見ずに復元する）。

| 保存先 | 系列の規則での扱い |
| --- | --- |
| `backups/snapshot.yml` の `snapshots[].volumes` | 系列の識別子の元 |
| 同 `snapshots[].created_at` | 世代の新旧。差分を積んでも変わらない（差分は `updated_at` と `incremental_count` を更新する） |
| 同 `snapshots[].incremental_count` | 差分の上限の判定 |
| 同 `max_generations` | `rotate` が消したときに `keep` を書く。読む側は無い |
| 各世代の `meta.yml` の `volumes` | 系列の判定には使わない。積む直前の検証（`auto_snapshot_target` の順 3 と `_create_incremental`）でだけ読む |
| 各世代の `meta.yml` の `rebuilding` | 世代の作り直しの入れ替えの途中だけ `true`。持つ世代は `restore` が止める。作り直しを終えた世代と新しい世代は持たない |
| 各世代の `meta.yml` の `exclude` | full を作ったときの除外の一覧（並べ替え済み）。差分では書き換えない。積む直前の検証（順 4a と `_create_incremental`）でだけ読む |
| アーカイブの mtime | 最小間隔の判定 |
| 各世代の `incr.tar.zst.new`・`snapshot.snar.new` | 差分の作成の間だけある仮のファイル。成功でも失敗でも残さず、プロセスが止められたときだけ残って次の差分の作成が控えの前に消す。アーカイブとして数えない |
| 各世代の `snapshot.snar.pending-NNN` | 差分 `incr-NNN.tar.zst` と組の snar。差分を置く間だけあり、差分を置いた後の snar の改名で止まったときだけ残る。次の差分の作成が控えの前に `snapshot.snar` へ置くか消し、世代の作り直しが消す。アーカイブとして数えない |

| 設定 | 値 |
| --- | --- |
| `DEFAULT_MAX_GENERATIONS` | 3（系列ごとの保持数の既定） |
| 全体の上限の既定 | `keep × 3`（既定 9） |
| `DEFAULT_MAX_INCREMENTALS` | 10（1 世代の差分の上限） |
| `DEVBASE_SNAPSHOT_MIN_INTERVAL_MINUTES` | 既定 60。0 で無効。不正な値は既定へ戻す |

### ログの文言

| 場面 | 水準 | 文言 |
| --- | --- | --- |
| 最小間隔で飛ばす | INFO | `[0/6] {系列} の直近のスナップショット ({時刻}) から{分}分以内のためスキップします` |
| 新しい世代を作る | INFO | `[0/6] 新しいスナップショット世代を作成中 ({系列})...`（直前に積み先の判定の理由の 1 行） |
| 差分を積む | INFO | `[0/6] スナップショットを差分更新中: {名前} ({系列})` |
| 系列ごとの保持で消した | INFO | `ローテーション: {系列} の {数} 世代を削除しました（グループごとに {keep} 世代保持）` |
| 全体の上限で消した | INFO | `ローテーション: 全体の上限 {max_total} 世代を超えたため、{系列} の {名前} を削除しました` |
| 全体の上限を満たせない | WARNING | `全体の上限 {max_total} 世代を超えていますが、各グループの最新の世代は消さないため {残り} 世代を残します` |
| 場所が不正なエントリ | WARNING | `snapshot.yml の世代 '{名前}' は場所が不正なため、ディレクトリを消さずに一覧からだけ外します: {理由}` |
| 世代を作り直した | INFO | `世代 {名前} を今のボリュームの全体で作り直しました（前の差分 {本数} 本を除きました）` |
| 差分の作成が置き終えなかった組を揃えた | INFO | `前回置き終えなかった差分 {名前}/incr-NNN.tar.zst の状態ファイルを置きました`（`_complete_pending_incremental`） |
| `snapshot rotate` で消す候補が無い | INFO | `ローテーション不要です`（`_snapshot_rotate`。消した数も外した数も 0 のときだけ） |
| `snapshot rotate` で一覧から外しただけ | INFO | `ローテーション: 場所が不正な {数} 世代を一覧から外しました（削除した世代はありません）`（`_snapshot_rotate`） |
| `snapshot rotate` で世代を消し、一覧からも外した | INFO | `ローテーション: 場所が不正な {数} 世代を一覧から外しました`（`_snapshot_rotate`。`rotate` の削除の INFO の後） |

`{系列}` は `series_label` の値（例: `グループ acme`）。グループの切替は新しい世代を作る理由では
ないため、切替を理由とする行は無い。文言に直前の世代を作ったプロジェクトは添えない。世代は
プロジェクトではなくボリュームの組に属し、同じグループの複数のプロジェクトが 1 つの世代へ積む。

## エラー処理

| 場面 | 扱い |
| --- | --- |
| `_auto_snapshot` の中の例外（グループ名の不正による `DevbaseError`、`SnapshotError` など） | 警告 1 行に変えて起動を続ける。`snapshot.yml` を作らない |
| `cmd_down` の `rotate()` の失敗 | 警告 1 行。コンテナの停止は済んでおり、終了コード 0 |
| `rotate` の `keep` / `max_total` が 1 未満 | `SnapshotError`。何も消さず `snapshot.yml` も書かない |
| `rotate` の候補が `_safe_snap_dir` を通らない | ディレクトリを消さず、一覧から外して警告。他の候補の削除は続ける |
| `create` / `restore` / `copy` / `delete` の世代が `_safe_snap_dir` を通らない | `SnapshotError` → CLI は終了コード 1 |
| 新しい世代の full の控えのコマンドが失敗（tar の終了コードが 2 以上、または zstd が 0 以外。`checked_backup_command`） | `SnapshotError`（`Dockerでのtar操作に失敗しました: {stderr}`）→ `create` は終了コード 1、`devbase up` は警告 1 行で起動を続ける。`snapshot.yml` に書かず、その呼び出しで作った `backups/<名前>/` を消す。既にあったディレクトリは消さない |
| 新しい世代の作成が控えのコマンドの他で失敗（`meta.yml`・`snapshot.yml` の書き込みの `OSError` など） | その呼び出しで作った `backups/<名前>/` を消して `SnapshotError`（`世代 '{名前}' を作れませんでした: {理由}`。元が `SnapshotError` ならその文言のまま）→ 同上 |
| 失敗した新しい世代のディレクトリを消せない | 警告 1 行（`新しい世代の作りかけ {パス} を消せませんでした: {理由}`）を出し、控えの失敗の `SnapshotError` を返す。残ったディレクトリは一覧にもローテーションの対象にも入らない |
| 復元前バックアップの控えのコマンドが失敗（同上） | 警告（`復元前バックアップに失敗しましたが続行します: {理由}`）を出し、作りかけのディレクトリを消して、控え無しで復元を続ける。続く展開も失敗したら、`SnapshotError` の文言で復元前の自動バックアップを作成できていないことを案内する |
| 世代の作り直しの控えのコマンドが失敗（tar の終了コードが 2 以上、または zstd が 0 以外。`checked_backup_command`） | 仮の名前のファイルを消して `SnapshotError`（`Dockerでのtar操作に失敗しました: {stderr}`）→ CLI は終了コード 1。世代は打つ前のまま |
| 世代の作り直しの入れ替えが失敗 | 仮の名前のファイルを消して `SnapshotError`（`世代 '{名前}' の作り直しを終えられませんでした: {理由}。もう一度 devbase snapshot create --name {名前} --full を打ってください`）→ CLI は終了コード 1 |
| `meta.yml` に `rebuilding: true` を持つ世代の `restore` | 復元前バックアップを作らず、ボリュームを消さずに `SnapshotError`（`世代 '{名前}' は作り直しの途中で止まっているため復元できません。devbase snapshot create --name {名前} --full を打って作り直してください`）→ CLI は終了コード 1 |
| 復元先のボリュームを付けた稼働中のコンテナがある `restore` | 復元前バックアップを作らず、ボリュームを消さずに `SnapshotError`（`復元先のボリュームが使われているため、復元せずに止めました` と、ボリュームごとに `{ボリューム} を使うコンテナが動いています: {名前}。devbase down で止めてから打ち直してください`、最後に `devbase down は古い世代も消します。戻したい世代が保持の数から外れるときは、代わりに docker stop <コンテナ名> で止めてください`）→ CLI は終了コード 1 |
| `restore` で稼働中のコンテナを確かめられない | 同じく何もせずに `SnapshotError`（`{理由}。復元せずに止めました`）→ CLI は終了コード 1 |
| 仮の名前のファイルを消せない | 警告 1 行で続ける。次の作り直しが控えの前に消す |
| 差分の作成の控えのコマンドが失敗（tar の終了コードが 2 以上、または zstd が 0 以外。`checked_backup_command`） | 差分の作成の仮のファイルを消して `SnapshotError`（`Dockerでのtar操作に失敗しました: {stderr}`）→ `create` は終了コード 1、`devbase up` は警告 1 行で起動を続ける。世代と `snapshot.yml` は打つ前のまま |
| 差分の作成の snar の写し・差分の改名・snar の改名が失敗（`OSError`） | 差分の作成の仮のファイルを消して `SnapshotError`（`世代 '{名前}' に差分を作れませんでした: {理由}`）→ 同上。snar の改名で止まったときだけ新しい差分が置かれ、snar は打つ前のまま |
| 差分の作成の仮のファイルを消せない | 警告 1 行（`差分の作成の仮のファイル {パス} を消せませんでした: {理由}`）で続ける。次の差分の作成が控えの前に消す |
| 置き終えなかった組の snar を `snapshot.snar` へ置けない・消せない（`OSError`） | docker を呼ばずに `SnapshotError`（`世代 '{名前}' の前回の差分の状態ファイル snapshot.snar.pending-NNN を片付けられませんでした: {理由}`）→ `create` は終了コード 1、`devbase up` は警告 1 行で起動を続ける。古い snar から次の差分を作らない |

## 運用

- 次の `devbase up` から新しい規則で動く。利用者の操作は要らない
- 使わなくなったグループや旧レイアウトの系列の最新の世代は自動では消えない。
  `devbase snapshot list` の「対象ボリューム」とサイズの列で見て、`devbase snapshot delete` で消す
- 長く残したい世代は `backups/` の外へ複製する。`copy` の世代も系列に入り、ローテーションの対象になる
- 切り戻し（この変更の前の devbase へ戻す）では、最初の `devbase down` で全体 3 世代の旧規則の
  ローテーションが走り、系列ごとに残っていた世代が消える。`snapshot copy` の退避では守れないため、
  `backups/` の外へ複製してから戻す
- 別グループの起動を挟んで積んだ差分を実際の `devbase-snapshot` で復元し、最後の差分の時点の
  共通ボリュームに戻ることは、自動テストでは確かめていない（tar は差し替えている）
- 世代の作り直しが入る前の devbase で、既にある世代の名前へ `--full` を打って失敗し、その後に同じ世代へ差分を
  積んだことがあれば、その世代の差分は失敗の前の変更を欠き得る（失敗した回に `snapshot.snar` だけが進んでいた）。
  ファイルの形からは見分けられないため、見つける処理は持たない。案内は `CHANGELOG.md` にあり、新しい世代を作り直す
- 差分の作成（`_create_incremental`）は、控え・写し・改名のどこで失敗しても `snapshot.snar` を進めたまま残さず、
  作りかけの差分も残さない（「差分の作成」）。失敗の後の差分は失敗の前の変更も含む
- 差分の作成の失敗の扱いが入る前の devbase で差分の作成が失敗した世代は、その後の差分が失敗の前の変更を欠き得る
  （失敗した回に `snapshot.snar` だけが進んでいた）。作りかけの `incr-NNN.tar.zst` が残った世代は、復元がそのアーカイブで止まる。
  どちらもファイルの形からは見分けられないため、見つける処理は持たない。作りかけの差分で復元が止まる世代は
  `devbase snapshot restore <名前> --point <その前の番号>` でその前の時点へ戻せる。欠けを避けるには新しい世代を作り直す
- 控えのコマンドは、新しい世代・復元前バックアップ・世代の作り直し・差分の作成のどれも `checked_backup_command` で包み、
  tar の致命的な失敗（終了コード 2 以上）を成功として記録しない
- 新しい世代の full と復元前バックアップの tar の終了コードを見る前の devbase で作った世代は、tar の失敗で中身が欠けていても
  成功として記録されていることがある。記録からは見分けられないため、見つける処理は持たない。欠けを避けるには新しい世代を作り直す

## テスト観点

自動テストは `DEVBASE_ROOT` を `tmp_path` へ向け、`SnapshotManager._run_docker_tar` を差し替えて
Docker を起動しない。`snapshot.yml` を直接書くテストは、世代のディレクトリと `meta.yml` も書く。

積み先（`tests/snapshot/test_manager_series.py`、`tests/snapshot/test_manager_volumes.py`）:

- acme の世代の後に initech の世代を作っても、acme の積み先は acme の最新の世代であること
- 系列に世代が無いグループは `None` と理由の行。差分の上限は系列ごとに数え、他の系列の差分数を
  使わないこと
- 旧レイアウトの世代だけなら `None`。組の違う世代を名前で指定した差分は `SnapshotError`
- `meta.yml` の組が食い違う最新の世代では `None`。`created_at` の新旧（引用符なしの YAML の日時を含む）
- 系列の最新がシンボリックリンクか `../outside` のとき、`None` と WARNING 1 行。新しい世代を作った後は
  それが積み先になり、`rotate` で扱えないエントリが一覧から外れ、外の中身が残ること

最小間隔と `_auto_snapshot` の流れ（`tests/snapshot/test_auto_snapshot_series.py`）:

- グループを行き来した後の起動で `create(name=..., full=False)` が呼ばれ、世代の数が変わらないこと。
  出力に切替を理由とする行が無く、`グループ acme` を含むこと
- 10 分前の系列は飛ばし、2 時間前の系列は積むこと。間隔 0 なら飛ばさないこと。mtime が未来なら
  飛ばさないこと
- 新しい世代の作成の後の `rotate()` が、その系列の最古だけを消し、他の系列を残すこと
- 不正なグループ名では警告 1 行で、`snapshot.yml` を作らないこと

保持（`tests/snapshot/test_manager_series.py`）:

- acme 4・initech 1 で acme の最古 1 世代だけが消え、消した数が 1
- acme と initech を交互に 4 つずつで、各 3 世代が残ること
- 4 系列 × 3 世代（A1〜D3 の順）で A1・B1・C1 が消えること。A の 3 世代が最古のときは A の古い 2 と
  B の最古が消え、A の最新が残ること
- 10 系列 × 1 世代で `rotate(keep=3, max_total=9)` が何も消さず、WARNING が 1 件
- 旧レイアウト 3 世代と acme 3 世代で何も消さないこと
- `keep=0` / `max_total=0` が `SnapshotError` で何も消さないこと
- 既存と同じ 3 エントリ（acme 2・initech 1）の `snapshot.yml` で 0 を返し、ファイルのバイト列が
  変わらないこと
- 系列ごとの削除と全体の上限の削除のログにグループ名があること

場所の検証（`tests/snapshot/test_manager_series.py`）:

- `../outside` のエントリが削除の対象でも `backups/` の外が残り、エントリが外れ、WARNING 1 件
- 兄弟の `backups-outside/` を指すリンク、`backups/` の中の最新の世代を指すリンクのどちらでも、
  リンク先の中身が残り、エントリが外れ、WARNING 1 件。`_safe_snap_dir('old')` が `SnapshotError`
- 同じリンクで `cmd_snapshot` の `delete` が終了コード 1 でリンク先が残ること。`restore` / `copy` /
  `create(name=...)` が `SnapshotError` で、tar を呼ばず `backups/new` も作らないこと

CLI と TUI:

- `--keep` / `--max-total` / 別名の parse（`tests/cli/test_snapshot_rotate_args.py`）
- `cmd_snapshot` に `keep=2, max_total=2` を渡すと上限が効くこと。`max_total` を省くと上限が
  `keep × 3` になること。0 以下で終了コード 1（`tests/snapshot/test_manager_series.py`）
- TUI の問いの文言と、`max_total` を渡さないこと（`tests/cli/tui/test_actions_snapshot.py`）
- `cmd_down` の `rotate()` の失敗で終了コード 0（`tests/commands/test_container_down_snapshot.py`）

世代の作り直し（`tests/snapshot/test_rebuild_generation.py`、`tests/snapshot/test_backup_real_tar.py`）:

- 実の GNU tar と zstd で、`a`・`b` の full と `incr-001` を持つ世代へ `c` を足して `create(name='g', full=True)` を打つと、
  `full.tar.zst` の中身の一覧に `a`・`b`・`c` がすべて入ること
- その世代を復元すると `a`・`b`・`c` が戻り、`a`・`b` の中身が作り直した時点の中身であること（前の `incr-001` の中身へ戻らないこと）
- 作り直した後の世代が、前の中断で残った差分の作成の `incr.tar.zst.new` を除いて `full.tar.zst`・`snapshot.snar`・`meta.yml` だけを持ち
  （`incr-*`・`snapshot.snar.bak`・作り直しの仮の名前のファイルが無い）、
  `meta.yml` が `type: full`・`files: [full.tar.zst]`・`incremental_count: 0`・作り直した時点の除外の一覧を持ち、印を持たないこと
- `snapshot.yml` のその世代のエントリが 1 件のまま、`incremental_count` が 0 で、`created_at` が作り直す前と同じであること
- 控えのコマンドが前の snar を受け取らず仮の名前へ書き、tar の終了コード（`PIPESTATUS`）も見ること
- 控えのコマンドが失敗すると `SnapshotError`（CLI は終了コード 1）になり、世代のファイルのバイト列とディレクトリの一覧と
  `snapshot.yml` が打つ前と同じであること。前の中断の残りの仮の名前のファイルは控えの前に消えること
- 実の GNU tar と zstd で、tar が読み取りで止まり（終了コード 2）zstd が成功しても、作り直しが `SnapshotError` で止まり、
  前の full と差分のバイト列が変わらないこと
- 控えには成功し、入れ替えの各段で止めると `SnapshotError` になり、世代が snar と仮の名前のファイルを持たず、
  次の差分の指定が作り直して印を外すこと。差分が番号の大きい順に消えること
- 別のボリュームの組で作り直して止めた世代は、印があれば `restore` が docker（復元前バックアップ・消去・展開）を 1 回も呼ばずに
  `SnapshotError` で止まり、印が無ければ `full.tar.zst` と `meta.yml` の組が合って復元できること
- 作り直した後に `create(name='g')` を打つと `incr-001.tar.zst` ができ、実の GNU tar と zstd でその中身が作り直した後の変更だけであること
- `snapshot.snar` の無い世代（`incr-*` を持つ）への差分の指定が full へ切り替わり、前の `incr-*` が残らないこと
- 同じ秒に重なった復元前バックアップが既にある世代とそのエントリを変えず、通し番号の名前（`-2`、重なれば `-3` …）で作ってその名前を返すこと
- 復元する世代が同じ秒の `pre-restore-*` でも、展開の時点でその世代の full が打つ前の中身であること
- 同じ秒に復元を 2 回打つと、復元前バックアップが 2 つ残ること
- 作り直したときに、名前と除いた差分の本数を含む INFO が 1 行出ること
- 前のファイルを持たない世代の `create`（`--full` の有無とも）が `checked_backup_command` で包んだコマンドで本来の名前へ直接控え、
  `meta.yml`・`snapshot.yml` がこの規則の前と同じで、作り直しの INFO を出さないこと

tar の失敗（`tests/snapshot/test_full_tar_failure.py`。実の GNU tar と、必ず 0 で終わる zstd の代役で走らせる）:

- tar が終了コード 2 で終わると、新しい世代・復元前バックアップ・世代の作り直し・差分の作成のどれも `snapshot.yml` に記録しないこと
- 新しい世代の `create` が `SnapshotError` になること。tar の 1 では成功として記録すること
- 復元前バックアップの tar と続く展開が失敗すると、警告と控えが無い旨の案内を出し、`pre-restore-*` を残さないこと

新しい世代の失敗（`tests/snapshot/test_new_generation_failure.py`）:

- 控えのコマンド・`meta.yml`・`snapshot.yml` のどこで失敗しても `SnapshotError` になり、その呼び出しで作ったディレクトリだけが消えること
- 既にあったディレクトリは、アーカイブの有無に関わらず消えないこと
- 作ったディレクトリを消せないときは場所を示す警告が出て、控えの失敗の理由が返ること

実の GNU tar と zstd を使うテストは、どちらかが無ければ飛ぶ（CI の ubuntu では走る）。利用者の文書
（[スナップショットガイド](../user/snapshot-guide.md)・[CLI リファレンス](../user/cli-reference/05-snapshot.md)）に、既にある世代の名前への
`--full` がその世代を今のボリュームの全体で作り直し、前の差分が消えて前の時点へは戻せないことが書かれていること。

実機で確かめる観点（作り直し）: 作業用の名前の世代へ間にファイルを足して `devbase snapshot create --name <作業用> --full` を 2 回打ち、
作業用のボリュームへ `snapshot restore` して全ファイルが戻ること。Linux の実機で、コンテナが root で書いた仮の名前のファイルを
ホストの利用者が改名・削除できること。

復元のテスト（`tests/snapshot/test_restore_incremental.py`、`test_manager_volumes.py` の復元）は
変えずに通ること。ただし `test_restore_incremental.py` の実の Docker で入れ替える場所は、既定の除外
（#368）に入らない `data/cache` に置く。

実機で確かめる観点: 2 つのグループのプロジェクトを `DEVBASE_SNAPSHOT_MIN_INTERVAL_MINUTES=0` で
交互に `devbase up` し、それぞれの系列の最新の世代に `incr-001` が積まれ、世代の数が変わらないことを
`devbase snapshot list` で見る。

差分の作成（`tests/snapshot/test_incremental_failure.py`）:

- full と差分 0 本・2 本の世代へ差分を作り、控えのコマンドが失敗する（tar が 2・zstd が 1・書く途中で止まる 141 と 153。
  失敗の前に仮の名前のファイルを書く形）と `SnapshotError` になり、世代のファイルの一覧と各ファイルのバイト列と
  `snapshot.yml` が打つ前と同じであること。tar が 1・zstd が 0 の控えは成功として `incr-(N+1).tar.zst` と進んだ snar が残ること
- snar の写しの失敗で、docker を呼ばずに `SnapshotError`（`世代 '{名前}' に差分を作れませんでした: {理由}`）になり、世代が打つ前と同じであること
- 差分の改名で止めると世代が打つ前と同じで、snar の改名で止めると新しい差分が置かれ snar が打つ前のままであること。
  その後の差分が次の番号で作られ、snar が進むこと
- 仮の名前（`incr.tar.zst.new`・`snapshot.snar.new`）が `incr-*.tar.zst` の glob・`is_archive_file`・`_has_previous_files` に当たらないこと。
  前の中断で残った仮のファイルが控えの前に消え、最小間隔の判定と復元の差分の列に入らないこと
- 成功した差分の作成の後の世代が `full.tar.zst`・`incr-*.tar.zst`・`snapshot.snar`・`meta.yml` を持ち、`snapshot.snar.bak` を作らないこと。
  前からある `snapshot.snar.bak` には触らないこと。控えに渡す仮の snar が世代の snar の写しから始まること
- 差分の作成の失敗（控え・写し・改名）で、`create --name` が終了コード 1、`devbase up` の自動スナップショットが警告 1 行で続き、世代が変わらないこと
- 実の GNU tar と zstd で、`c` を足して控えを失敗させ（tar が 2・zstd が 1 のそれぞれ）、`e` を足して次の差分を作ると、
  `incr-002.tar.zst` の中身が `ai/c` と `ai/e` の両方であること
- 実の GNU tar と zstd で、snar の改名で止めた世代へ追加・書き換え・削除の後に次の差分を積んで復元すると、復元先が元のツリーと同じであること
- 実の GNU tar と zstd で、snar の改名で止めた差分がディレクトリを A→B と改名し、次の差分が B→C と改名しても、復元先が C を持つこと
- snar の改名で止めた世代へ次の差分を作ると、控えが組の snar から始まり（打つ前の snar から重ねて控えない）、番号が重ならず、
  終わった後に仮のファイルと組の snar が残らないこと
- 差分の改名で止めると組の snar が残らないこと。組の差分が置かれていない組の snar は使わずに消えること
- 組の snar を `snapshot.snar` へ置けなければ、docker を呼ばずに組の名前を含む `SnapshotError` で止まり、世代が変わらないこと
- 世代の作り直しが組の snar も消すこと。組の snar の名前が `incr-*.tar.zst` の glob・`is_archive_file`・`_has_previous_files` に当たらないこと
- 仮のファイルを消せないときに警告 1 行で続き、控えの失敗はその失敗の `SnapshotError` のまま返ること

復元先を使う稼働中のコンテナ（`tests/snapshot/test_restore_running_containers.py`）:

- 共通ボリュームとグループのボリュームのどちらを付けた稼働中のコンテナでも、`restore` が終了コード 1 でコンテナの名前と
  `devbase down`・`docker stop` を示し、`docker run` を 1 回も呼ばず、復元前バックアップを作らないこと。無関係のコンテナは挙げないこと
- 使うコンテナが無ければ、消去の前に調べたうえで復元が進むこと
- `docker ps` が失敗したら、`docker run` を呼ばずに終了コード 1 で止まること

## 関連リンク

- [スナップショットガイド](../user/snapshot-guide.md)
- [CLI リファレンス: snapshot (ss) グループ](../user/cli-reference/05-snapshot.md)
- [コンテナ運用ガイド](../user/container-operations.md)
- [別ホストの Docker への dev コンテナ起動（docker context）](remote-docker-context.md)
- [位置引数の解決（プロジェクト名・イメージ名）](cli-argument-resolution.md)（スナップショットの名前の規則）
- [スナップショットの除外の一覧](snapshot-exclude.md)
