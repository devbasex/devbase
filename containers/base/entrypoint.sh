#!/bin/bash

set -e

# ===================================================================
# PLAN32: 複数リポジトリの clone / workspace 生成
# ===================================================================
# ホスト側 (devbase up) が projects/<name>/project.yml を正規化し、clone プランを
# base64 のレコード列 (DEVBASE_REPOS) としてコンテナへ渡す。ここでは 1 行ずつ読んで clone
# するだけなので、コンテナイメージへ YAML/JSON パーサ依存を増やさずに済む。
#
# DEVBASE_REPOS         : base64 の行区切りレコード。1 行 = url / dir / branch / init を
#                         US (0x1f) 区切りで並べたもの。branch は空可、init は 1/0。
#                         行区切りは LF で末尾にも LF が付く (符号化側の契約:
#                         lib/devbase/project/config.py の encode_repo_plan)
# DEVBASE_PRIMARY_DIR   : 起動後に cd する /work 配下のディレクトリ名
# DEVBASE_WORKSPACE     : 書き出す *.code-workspace の絶対パス (複数 repo 時)
# DEVBASE_WORKSPACE_FOLDERS
#                       : base64 の行区切りレコード。1 行 = <dir> と folder オブジェクトの
#                         JSON を US (0x1f) で並べたもの。clone できた dir の行だけを
#                         連結して workspace にする (PLAN37)
# DEVBASE_WORKSPACE_B64 : 完成済みの workspace (base64 JSON)。DEVBASE_WORKSPACE_FOLDERS を
#                         渡さない古いホスト向けの fallback
#
# 関数定義だけを読み込みたいテストからは
# `DEVBASE_ENTRYPOINT_LIB_ONLY=1 . entrypoint.sh` で source する。

# clone プランを復号して 1 行 1 repo で出力する (未設定なら何も出さない)。
devbase_repo_plan_lines() {
    [ -n "${DEVBASE_REPOS:-}" ] || return 0
    printf '%s' "$DEVBASE_REPOS" | base64 -d
}

# clone プランの各リポジトリを <work_root>/<dir> へ clone する。
#
# 個々の失敗 (clone / checkout / init.sh) は warning に留めて次の repo へ進む。
# 1 つ落ちただけでコンテナが起動しないと、他リポジトリでの作業まで止まるため。
devbase_clone_repos() {
    local work_root="${1:-/work}"
    local plan url dir branch init target cloned

    if ! plan="$(devbase_repo_plan_lines 2>/dev/null)"; then
        echo "Warning: Failed to decode DEVBASE_REPOS (skipping repository setup)"
        return 0
    fi
    if [ -z "$plan" ]; then
        echo "No repositories configured (DEVBASE_REPOS is empty)"
        return 0
    fi

    mkdir -p "$work_root"
    local extra index=0
    # フィールド区切りは US (0x1f)。タブだと IFS の空白扱いで連続する区切りが 1 つに
    # 畳まれ、branch 未指定 (空フィールド) の行で init の値がずれる。
    while IFS=$'\x1f' read -r url dir branch init extra; do
        # 末尾の空行 (符号化側が付ける末尾改行) は読み飛ばす
        [ -n "$url$dir$branch$init$extra" ] || continue
        index=$((index + 1))
        if [ -z "$url" ] || [ -z "$dir" ] || [ -n "$extra" ] ||
           { [ "$init" != "1" ] && [ "$init" != "0" ]; }; then
            echo "Warning: Ignoring malformed clone plan entry (line $index)"
            continue
        fi
        target="$work_root/$dir"

        cloned=0
        if [ -d "$target/.git" ]; then
            echo "Repository already exists: $dir"
        else
            echo "Cloning repository: $url -> $target"
            if ! git clone "$url" "$target"; then
                echo "Warning: Failed to clone repository: $url"
                continue
            fi
            cloned=1
        fi

        # checkout は clone 直後だけ。既存 clone に対して毎回実行すると、コンテナ内で
        # 作業ブランチへ切り替えたユーザが再起動のたびに引き戻されてしまう。
        # 失敗したら意図しない branch で init.sh を走らせないよう この repo は打ち切る。
        if [ "$cloned" = "1" ] && [ -n "$branch" ]; then
            if ! git -C "$target" checkout "$branch"; then
                echo "Warning: Failed to checkout branch '$branch' in $dir (skipping)"
                continue
            fi
        fi

        if [ "$init" = "1" ] && [ -f "$target/init.sh" ]; then
            echo "Running init.sh in $dir"
            (cd "$target" && ./init.sh) || echo "Warning: init.sh failed in $dir"
        fi
    done <<EOF
$plan
EOF
}

# 複数 repo をまとめて開くための *.code-workspace を書き出す。
#
# clone できなかった repo のフォルダを載せると、VS Code のエクスプローラに開けない
# フォルダが並ぶ (PLAN37)。そこで DEVBASE_WORKSPACE_FOLDERS の各行を見て、
# <work_root>/<dir> が実在する行の JSON だけを連結する。
#
# 各 folder の JSON はホスト側が直列化済みなので、ここで組み立てるのは外枠 (
# `{"folders": [` … `]}`) とカンマだけ。dir に " や \ が入っていてもシェルで
# エスケープを考えずに済む。
devbase_write_workspace() {
    local work_root="${1:-/work}"
    [ -n "${DEVBASE_WORKSPACE:-}" ] || return 0

    local dest="$DEVBASE_WORKSPACE"
    mkdir -p "$(dirname "$dest")"

    if [ -z "${DEVBASE_WORKSPACE_FOLDERS:-}" ]; then
        # 旧ホスト (PLAN37 前) から起動された場合。完成品をそのまま置く。
        devbase_write_workspace_verbatim "$dest"
        return 0
    fi

    local records dir folder extra first=1
    if ! records="$(printf '%s' "$DEVBASE_WORKSPACE_FOLDERS" | base64 -d 2>/dev/null)"; then
        echo "Warning: Failed to decode DEVBASE_WORKSPACE_FOLDERS"
        devbase_write_workspace_verbatim "$dest"
        return 0
    fi

    {
        printf '{\n  "folders": [\n'
        while IFS=$'\x1f' read -r dir folder extra; do
            [ -n "$dir$folder$extra" ] || continue
            if [ -z "$dir" ] || [ -z "$folder" ] || [ -n "$extra" ]; then
                echo "Warning: Ignoring malformed workspace folder record" >&2
                continue
            fi
            if [ ! -d "$work_root/$dir" ]; then
                echo "Warning: Skipping workspace folder (not cloned): $dir" >&2
                continue
            fi
            [ "$first" = "1" ] || printf ',\n'
            printf '    %s' "$folder"
            first=0
        done <<EOF
$records
EOF
        printf '\n  ]\n}\n'
    } > "$dest.tmp"

    mv "$dest.tmp" "$dest"
    echo "Workspace file written: $dest"
}

# ホストが組み立て済みの workspace (DEVBASE_WORKSPACE_B64) をそのまま書き出す。
devbase_write_workspace_verbatim() {
    local dest="$1"
    [ -n "${DEVBASE_WORKSPACE_B64:-}" ] || return 0

    if printf '%s' "$DEVBASE_WORKSPACE_B64" | base64 -d > "$dest.tmp" 2>/dev/null; then
        mv "$dest.tmp" "$dest"
        echo "Workspace file written: $dest"
    else
        rm -f "$dest.tmp"
        echo "Warning: Failed to write workspace file: $dest"
    fi
}

# primary リポジトリのディレクトリへ移動する (ログイン直後の作業場所)。
devbase_enter_primary_dir() {
    local work_root="${1:-/work}"
    local target="$work_root/${DEVBASE_PRIMARY_DIR:-}"

    if [ -z "${DEVBASE_PRIMARY_DIR:-}" ]; then
        return 0
    fi
    if [ -d "$target" ]; then
        cd "$target"
        echo "Current directory: $(pwd)"
    else
        echo "Warning: Primary directory does not exist: $target"
    fi
}

# ===================================================================
# PLAN39: AI 設定の永続化 (共通 / アカウントグループの 2 層)
# ===================================================================
# /persistent/ai    … 全コンテナ共通 (分類 A)。plugins / skills のように
#                     契約やテナントに紐づかない資産。グループ数だけ重複させない
# /persistent/group … アカウントグループ単位 (分類 B)。認証情報と会話履歴のように
#                     企業テナントへ紐づくもの。グループをまたいで共有しない
#
# ~/.claude の既定は**グループ側**にする。Claude Code は projects / sessions /
# tasks のようなディレクトリを随時作るため、永続化するエントリを列挙する方式だと
# 列挙漏れが黙って揮発する。既定をグループ側に倒し、共通にしたいものだけを
# 名指しで共通側へ張る。

# 分類 A: ホーム直下
DEVBASE_SHARED_SETTINGS=(
    ".codex"
    ".serena"
    ".ssh"
    ".kiro"
    "share"
)

# 分類 B: ホーム直下
DEVBASE_GROUP_SETTINGS=(
    ".claude.json"
    ".claude"
    ".gemini"
    ".local/share/kiro-cli"
    # 作り直しても残るシェルの設定の置き場所 (PLAN70)。~/.bashrc が
    # /etc/devbase/shellrc-dir.sh 経由で中の *.sh を読む。ai-plugins の中継の本体が
    # ~/.claude にあるので、同じグループの単位にそろえる
    ".shellrc.d"
    # Redmine の CLI の設定ファイル (#566)。資格情報は企業テナントに紐づく
    ".redmine-cli.yaml"
)

# 分類 B のうち、既存コンテナのホームから初回だけ取り込むもの。
# Kiro CLI 2.x は認証状態を ~/.local/share/kiro-cli にも保存するため、symlink へ
# 張り替える前にコピーしないと、初回適用時のログイン状態を失う。
DEVBASE_GROUP_HOME_SEED_SETTINGS=(
    ".local/share/kiro-cli"
)

# 分類 A のうち ~/.claude 配下にあるもの (グループ側の .claude から共通側へ張る)
DEVBASE_SHARED_CLAUDE_SETTINGS=(
    "plugins"
    "skills"
    "commands"
    "CLAUDE.md"
    "settings.json"
)

# ファイルとして作るエントリ (末尾の要素名で判定する)。ここに無いものは
# ディレクトリとして作る。
#
# 拡張子で判定していた頃は `.jsonl` が `*.json` にマッチせず、history.jsonl が
# **ディレクトリとして**作られて Claude Code が追記できなくなっていた。
# 新しいファイルのエントリを足すときはこの一覧にも足すこと。
DEVBASE_FILE_ENTRIES=(
    ".claude.json"
    ".credentials.json"
    "history.jsonl"
    "CLAUDE.md"
    "settings.json"
    ".redmine-cli.yaml"
)

# 空で作ると**不正な JSON** になるエントリ。プレースホルダは `{}` にする。
#
# 空ファイルを置くと Claude Code が
# `The configuration file at ~/.claude.json contains invalid JSON.` で起動を
# 拒否する。グループ側は /persistent/ai から取り込まない (#315) ため、グループの
# ボリュームへ初めて付けたときは必ずプレースホルダになる (issue #136)。
#
# `history.jsonl` は JSON Lines なので**入れない**。`{}` を書くと 1 行目が
# 履歴の 1 件として読まれる。`CLAUDE.md` も Markdown なので空でよい。
#
# 拡張子 (`*.json`) で判定しないのは `DEVBASE_FILE_ENTRIES` と同じ理由である。
# かつて `.jsonl` が `*.json` にマッチせず history.jsonl がディレクトリとして
# 作られた。エントリ名の列挙で揃えておけば、ファイルを足す人が「ファイルか
# ディレクトリか」「空でよいか JSON か」を同じ場所で判断できる。
DEVBASE_JSON_FILE_ENTRIES=(
    ".claude.json"
    ".credentials.json"
    "settings.json"
)

# Redmine の CLI の設定ファイル (#566)。この一覧に載ったエントリには 2 つの扱いが当たる。
#
# - プレースホルダは `profiles: {}` にする。空のファイルを置くと、CLI は古い形式の設定と
#   して読み、サーバが空の使えない `default` プロファイルを作って書き戻す
# - ホームに既にあるものは、devbase が張ったリンクでなければ消さずに残す
#   (devbase_home_entry_is_kept)
DEVBASE_REDMINE_CONFIG_ENTRIES=(
    ".redmine-cli.yaml"
)

# パスの末尾要素が一覧に載っているか判定する (第 2 引数以降が一覧)。
devbase_entry_name_in() {
    local name="${1##*/}" entry
    shift
    for entry in "$@"; do
        [ "$name" = "$entry" ] && return 0
    done
    return 1
}

# パスの末尾要素がファイルとして作るエントリか判定する。
devbase_is_file_entry() {
    devbase_entry_name_in "$1" "${DEVBASE_FILE_ENTRIES[@]}"
}

# パスの末尾要素が JSON として作るエントリか判定する。
devbase_is_json_file_entry() {
    devbase_entry_name_in "$1" "${DEVBASE_JSON_FILE_ENTRIES[@]}"
}

# 永続領域のルートを用意する。
#
# 空の named volume は **root 所有**で作られ uid 1000 では書き込めないため、
# 書けなければ chown する。テストのように最初から書ける場所では sudo を呼ばない。
devbase_ensure_persistent_root() {
    local root="$1" owner="${2:-${USERNAME:-ubuntu}}"

    if [ ! -d "$root" ]; then
        mkdir -p "$root" 2>/dev/null || sudo mkdir -p "$root"
    fi
    if [ ! -w "$root" ]; then
        sudo chown "${owner}:${owner}" "$root"
    fi
}

# リンクの段のロックを待つ秒数の上限 (#357)。超えたら警告を出してロックなしで進む。
# 止まったまま終わらない持ち主が 1 つあるだけで、ほかのすべてのコンテナの起動が
# 止まるのを避ける。ロックなしでも、張り替えの試行と排他の作成で結果は壊れない。
DEVBASE_LINK_LOCK_WAIT=10

# 張り替えの試行の上限 (#357)。修正前のイメージのコンテナは 1 つにつき 1 回だけ
# 正しいリンクを消すため、同時起動 8 個なら試行は 9 回までに収まる。その 2 倍の余裕
DEVBASE_LINK_TRIES=20

# エントリを**無いときだけ**作る (排他の作成、#357)。
#
# 第 1 引数は file か dir。終了コードは 作れた 0 / 既にあった 1 / 作れない 2。
# 同時に呼んでも 0 を返すのは 1 つのプロセスだけで、そのプロセスだけが中身を書く。
# 通常のファイルは noclobber の `>` で作る。ディレクトリは perl から mkdir(2) を呼ぶ。
# base イメージの mkdir (uutils) は同時に呼ぶと 2 つ以上が 0 で終わり、作れた
# プロセスを 1 つに決められないため使わない。perl が無い環境では mkdir で作る。
devbase_create_entry() {
    local kind="$1" path="$2" err

    if [ "$kind" = "file" ]; then
        err=$( { set -C; : > "$path"; } 2>&1 ) && return 0
    elif command -v perl >/dev/null 2>&1; then
        err=$(perl -e 'mkdir($ARGV[0]) or die "mkdir: $!\n"' "$path" 2>&1) && return 0
    else
        err=$(mkdir "$path" 2>&1) && return 0
    fi
    # 作る操作の終了コードではなく、読み直して決める
    if [ -e "$path" ] || [ -L "$path" ]; then
        return 1
    fi
    echo "ERROR: エントリを作れない: ${path} (${err})" >&2
    return 2
}

# 実体が無ければプレースホルダを作る (親ディレクトリごと)。
devbase_ensure_entry() {
    local path="$1" rc=0

    mkdir -p "$(dirname "$path")"
    if [ -e "$path" ]; then
        return 0
    fi
    if devbase_is_file_entry "$path"; then
        devbase_create_entry file "$path" || rc=$?
        # 作れたプロセスだけが中身を書く。ほかのプロセスが作ったものは触らない
        if [ "$rc" -eq 0 ]; then
            if devbase_is_json_file_entry "$path"; then
                printf '{}' > "$path"
            elif devbase_entry_name_in "$path" "${DEVBASE_REDMINE_CONFIG_ENTRIES[@]}"; then
                printf 'profiles: {}\n' > "$path"
            fi
        fi
    else
        devbase_create_entry dir "$path" || rc=$?
    fi
    [ "$rc" -ne 2 ]
}

# <link_path> が <target_path> を指す symlink か判定する (何も出力しない)。
devbase_link_is_set() {
    [ -L "$1" ] && [ "$(readlink "$1")" = "$2" ]
}

# ホームの <entry> を、グループのボリュームへ張らずに残すか判定する (#566)。
#
# devbase が張ったリンク (<target_path> を直接指す symlink) でないものがあれば、起動の
# ログに 1 行出して 0 を返す。devbase_link_setting は既存のものを消して張り直すので、
# 利用者の資格情報を断りなく消したり、別のアカウントの設定へ黙って切り替えたりしない
# ために、呼ぶ前に確かめる。ここでは種類を見るだけで、中身を読まず、消さず、写さない。
devbase_home_entry_is_kept() {
    local home_root="$1" entry="$2" target_path="$3"
    local path="$home_root/$entry" kind

    [ -e "$path" ] || [ -L "$path" ] || return 1
    devbase_link_is_set "$path" "$target_path" && return 1

    # -d と -f はリンクの先をたどるため、-L を先に見る
    if [ -L "$path" ]; then
        kind="別の場所を指すリンク"
    elif [ -d "$path" ]; then
        kind="ディレクトリ"
    elif [ -f "$path" ]; then
        kind="ファイル"
    else
        kind="ファイル・ディレクトリ以外"
    fi
    echo "  ~/${entry} は既にホームにあるため（種類: ${kind}）、グループのボリュームへ張らずに残す"
}

# <link_path> を <target_path> への symlink にする。
#
# **link 側と実体側の双方**で親ディレクトリを作るのが要点。入れ子パス
# (.claude/plugins) ではどちらの親も無いことがあり、以前は実体側の作成が
# `No such file or directory` で落ちて壊れた symlink が残っていた。
#
# 既存の実体は `rm -rf` してから張り直す。symlink に対する `rm -rf` は
# **リンクだけ**を消すので、共通側の実体は巻き添えにならない。
#
# 同じグループのコンテナは同じ共有のリンクを同時に張り直す (#357)。成否は `ln` と
# `rm` の終了コードではなく、張った後に読み直した結果で決め、正しくなるまで
# DEVBASE_LINK_TRIES 回まで繰り返す。`ln` に -n を付けるのは、相手が先に張った
# ディレクトリへのリンクの中へ、入れ子のリンクを作らないためである。
devbase_link_setting() {
    local link_path="$1" target_path="$2" owner="${3:-${USERNAME:-ubuntu}}"
    local try=1 err=""

    devbase_ensure_entry "$target_path"

    if devbase_link_is_set "$link_path" "$target_path"; then
        echo "  ✓ ${link_path} (symlink exists)"
        return 0
    fi

    mkdir -p "$(dirname "$link_path")" 2>/dev/null || true
    while :; do
        if [ -e "$link_path" ] || [ -L "$link_path" ]; then
            [ "$try" -eq 1 ] && echo "  Removing existing ${link_path}..."
            err=$(rm -rf "$link_path" 2>&1) || true
        fi
        [ "$try" -eq 1 ] && echo "  Creating symlink: ${link_path} -> ${target_path}"
        err=$(ln -sn "$target_path" "$link_path" 2>&1) || true
        if devbase_link_is_set "$link_path" "$target_path"; then
            chown -h "${owner}:${owner}" "$link_path" 2>/dev/null || true
            return 0
        fi
        if [ "$try" -ge "$DEVBASE_LINK_TRIES" ]; then
            echo "ERROR: symlink を張れない: ${link_path} -> ${target_path} (${err})" >&2
            return 1
        fi
        try=$((try + 1))
    done
}

# シード元から 1 エントリを**コピー**する (既にあれば何もしない)。
#
# 第 3 引数以降は「コピーしない直下の名前」。分類 A の共通資産をグループ側へ
# 複製しないために使う。
#
# コピー先は排他の作成で作り、作れたプロセスだけが中身をコピーする (#357)。
# 同時に走る 2 つが同じディレクトリへ重ねてコピーすると、子のディレクトリの中に
# 同じ名前のディレクトリがもう 1 つ残る。
devbase_seed_entry() {
    local src="$1" dest="$2" rc=0
    shift 2

    if [ -e "$dest" ]; then
        return 0
    fi
    if [ ! -e "$src" ]; then
        echo "  skip (シード元なし): $src"
        return 0
    fi

    mkdir -p "$(dirname "$dest")"
    if [ ! -d "$src" ]; then
        devbase_create_entry file "$dest" || rc=$?
        case "$rc" in
            0) ;;
            1) return 0 ;;
            *) return 1 ;;
        esac
        cp -a "$src" "$dest"
        echo "  seeded: $dest"
        return 0
    fi

    devbase_create_entry dir "$dest" || rc=$?
    case "$rc" in
        0) ;;
        1) return 0 ;;
        *) return 1 ;;
    esac
    local child name excluded skip
    # `.[!.]*` と `..?*` で隠しファイルも拾う (`.credentials.json` 等)。
    for child in "$src"/* "$src"/.[!.]* "$src"/..?*; do
        [ -e "$child" ] || [ -L "$child" ] || continue
        name="${child##*/}"
        skip=0
        for excluded in "$@"; do
            if [ "$name" = "$excluded" ]; then
                skip=1
                break
            fi
        done
        [ "$skip" = "1" ] && continue
        cp -a "$child" "$dest/$name"
    done
    echo "  seeded: $dest"
}

# イメージが焼き込んだ ~/.claude の初期設定を共通側へ退避する。
#
# Dockerfile は ~/.claude/settings.json に hooks 設定を書き込むが、この直後の
# symlink 張り替えは ~/.claude を `rm -rf` するため、拾わないと初回起動で失われる
# (共通側には空のプレースホルダだけが残る)。実体が入っているのは初回だけなので、
# ~/.claude が既に symlink なら 2 回目以降の起動と見なして何もしない。
devbase_seed_image_claude_settings() {
    local home_root="$1" ai_root="$2"
    local entry

    if [ -L "$home_root/.claude" ] || [ ! -d "$home_root/.claude" ]; then
        return 0
    fi

    for entry in "${DEVBASE_SHARED_CLAUDE_SETTINGS[@]}"; do
        [ -e "$home_root/.claude/$entry" ] || continue
        devbase_seed_entry "$home_root/.claude/$entry" "$ai_root/.claude/$entry"
    done
}

# AI 設定の symlink を 2 系統ぶん張る (初回シードを含む)。
#
# 第 4 引数はアカウントグループ名 (呼び出しの形を保つために受け取るが使わない)。
# グループ側は /persistent/ai から取り込まない (#315 I13)。取り込み元は PLAN39 より前の
# 置き場で、グループの実名化と合わせて初回シードを無くした。
#
# 同じボリュームを共有するコンテナは同時に起動する (#357)。共通のボリュームの
# ルートのディレクトリそのものに flock を掛け、リンクの段どうしを 1 つずつ順に
# 走らせる。ロックのためのファイルは作らない。ロックはサブシェルの fd でだけ持ち、
# サブシェルを抜ければ (成功でも失敗でも) 外れ、最後に exec するコマンドへ
# 引き継がない。flock が無い・待ち切れないときはロックなしで進む。
devbase_setup_ai_settings() {
    local home_root="$1" ai_root="$2" group_root="$3"
    local owner="${5:-${USERNAME:-ubuntu}}"

    devbase_ensure_persistent_root "$ai_root" "$owner"
    devbase_ensure_persistent_root "$group_root" "$owner"

    (
        if command -v flock >/dev/null 2>&1; then
            exec 9<"$ai_root"
            if ! flock -w "$DEVBASE_LINK_LOCK_WAIT" 9; then
                echo "WARNING: リンクの段のロックを ${DEVBASE_LINK_LOCK_WAIT} 秒待っても取れないため、ロックなしで進める: ${ai_root}" >&2
            fi
        fi
        devbase_apply_ai_settings "$home_root" "$ai_root" "$group_root" "$owner"
    )
}

# リンクの段の本体。退避・ホームのリンク・共有のリンクをこの順で行う。
devbase_apply_ai_settings() {
    local home_root="$1" ai_root="$2" group_root="$3" owner="$4"
    local entry

    # symlink を張る**前**にシードする。張ったあとに走らせると、共通側を指す
    # symlink の中身へコピーしてしまう。
    devbase_seed_image_claude_settings "$home_root" "$ai_root"
    for entry in "${DEVBASE_GROUP_HOME_SEED_SETTINGS[@]}"; do
        # 既存リンクは以前選択したグループを指す可能性がある。リンク先を辿って
        # 新しいグループへ認証状態をコピーしてはならない。
        [ -L "$home_root/$entry" ] && continue
        devbase_seed_entry "$home_root/$entry" "$group_root/$entry"
    done

    for entry in "${DEVBASE_SHARED_SETTINGS[@]}"; do
        devbase_link_setting "$home_root/$entry" "$ai_root/$entry" "$owner"
    done
    for entry in "${DEVBASE_GROUP_SETTINGS[@]}"; do
        if devbase_entry_name_in "$entry" "${DEVBASE_REDMINE_CONFIG_ENTRIES[@]}" &&
            devbase_home_entry_is_kept "$home_root" "$entry" "$group_root/$entry"; then
            continue
        fi
        devbase_link_setting "$home_root/$entry" "$group_root/$entry" "$owner"
    done
    for entry in "${DEVBASE_SHARED_CLAUDE_SETTINGS[@]}"; do
        # ファイルのエントリは、置き換わった共有のリンクの中身を控えに残してから張る
        # (#372)。控えを作れなければ、そのリンクだけ張らずに残す。
        if devbase_is_file_entry "$entry" &&
            ! devbase_keep_replaced_link "$group_root/.claude/$entry" \
                "$ai_root/.claude/$entry"; then
            continue
        fi
        devbase_link_setting "$group_root/.claude/$entry" \
            "$ai_root/.claude/$entry" "$owner"
    done
}

# <link_path>.replaced-* のどれかが <link_path> と同じ中身か判定する (何も出力しない)。
devbase_same_copy_exists() {
    local link_path="$1" copy

    for copy in "$link_path".replaced-*; do
        [ -f "$copy" ] && [ ! -L "$copy" ] || continue
        if cmp -s "$link_path" "$copy"; then
            return 0
        fi
    done
    return 1
}

# 置き換わった共有のリンクの中身を控えに残す (#372)。
#
# 共有のリンクの位置が symlink でない通常のファイルで、中身が共通のボリュームの
# 実体とも既にある控えとも違うときだけ、同じ `.claude` の下へ
# `<link_path>.replaced-<UTC の時刻>` をハードリンクで作り、WARNING の行を出す。
# ハードリンクなので中身・所有者・権限は元と同じで、既にある名前を上書きしない。
# 位置そのものは書き換えない (消して張るのは devbase_link_setting)。共通のボリュームへは
# 書かない。
#
# 終了コードは 張ってよい 0 / 控えを作れないため張らずに残す 1。`ln` に失敗したときは
# 終了コードではなく読み直して決める (ロックなしで同時に走った相手が先に位置を消した・
# 同じ中身の控えを先に作ったときは 0)。
devbase_keep_replaced_link() {
    local link_path="$1" target_path="$2" copy err

    if [ -L "$link_path" ] || [ ! -f "$link_path" ]; then
        return 0
    fi
    # cmp は 同じ 0 / 違う 1 / 読めない・相手が無い 2。0 だけを「同じ」とする
    if cmp -s "$link_path" "$target_path"; then
        return 0
    fi
    if devbase_same_copy_exists "$link_path"; then
        return 0
    fi

    copy="${link_path}.replaced-$(date -u +%Y%m%dT%H%M%SZ)"
    # -P: symlink をたどらない (GNU と BSD で既定が違う)
    if err=$(ln -P "$link_path" "$copy" 2>&1); then
        # 見た後に相手が位置を張り直していると、symlink そのもののハードリンクが残る。
        # 中身を持たない控えなので消す
        if [ -L "$copy" ]; then
            rm -f "$copy"
            return 0
        fi
        echo "WARNING: 共有のリンクが通常のファイルに置き換わっていたため、中身を控えに残して張り直す: ${copy}" >&2
        return 0
    fi
    # 読み直す
    if [ -L "$link_path" ] || [ ! -f "$link_path" ]; then
        return 0
    fi
    if devbase_same_copy_exists "$link_path"; then
        return 0
    fi
    echo "WARNING: 共有のリンクが通常のファイルに置き換わっているが、控えに残せないため張り直さずに残す: ${link_path} (${err})" >&2
    return 1
}

# ===================================================================
# PLAN36 / #463: VS Code Server の本体の置き場
# ===================================================================
# ~/.vscode-server/bin には全コンテナ共通の named volume (devbase_vscode-server-bin)
# が付く。本体の版 (bin/<commit>) だけを持ち、extensions/・data/ などはコンテナの
# 書き込みレイヤーに残る。空のボリュームは root 所有で付き、マウント先の親
# ~/.vscode-server も Docker が root 所有で作るため、そのままでは開発ユーザーが
# VS Code Server を置けない。
#
# マウントが無い構成でもディレクトリを作るだけで済み、VS Code の動作は変わらない。

# bin/ に残す本体の版の数 (#463)。1 版は約 0.6GB。VS Code はおおむね月に 1 版のため、
# 別の端末の VS Code が数か月更新されずに古い版で attach していても消しにくい数にする
DEVBASE_VSCODE_SERVER_KEEP=5

# 展開の途中のディレクトリ (bin/<commit>_<ミリ秒>) を残りと見なすまでの分数。
# 展開に 60 分かかることは無いため、動いている展開を消さない
DEVBASE_VSCODE_SERVER_STALE_MINUTES=60

devbase_setup_vscode_server_dir() {
    local home_root="$1" owner="${2:-${USERNAME:-ubuntu}}"

    devbase_ensure_persistent_root "${home_root}/.vscode-server" "$owner"
    devbase_ensure_persistent_root "${home_root}/.vscode-server/bin" "$owner"
    devbase_prune_vscode_server_bin "${home_root}/.vscode-server/bin"
}

# ファイルの更新時刻 (UNIX 秒)。GNU / uutils の stat と BSD の stat の両方で読む。
devbase_file_mtime() {
    stat -c %Y "$1" 2>/dev/null || stat -f %m "$1" 2>/dev/null
}

# 片付けの 1 つのパスを消す。消せずに残ったときだけ WARNING を出す。
#
# ほかのコンテナの片付けが同時に同じパスを消すことがある。そのとき rm が途中で
# 失敗しても、パスが無くなっていれば WARNING を出さない。終了コードは常に 0。
devbase_remove_vscode_server_path() {
    local path="$1" err

    err=$(rm -rf -- "$path" 2>&1) && return 0
    # ほかのコンテナが消している途中なら、もう一度で消え切る
    if [ -e "$path" ] || [ -L "$path" ]; then
        err=$(rm -rf -- "$path" 2>&1) && return 0
    fi
    if [ -e "$path" ] || [ -L "$path" ]; then
        echo "WARNING: VS Code Server の片付けで消せなかった: ${path} (${err%%$'\n'*})" >&2
    fi
    return 0
}

# bin/ の版のうち、残す版の数を超えた古い版を消し、残した版の名前を新しい順に 1 行ずつ
# 標準出力へ出す (#463 の片付けの規則 1)。版は 40 桁の 16 進の名前で product.json を
# 持つディレクトリ。product.json の更新時刻の新しい順 (同じなら名前の順) に並べる。
# product.json は片付けが書き換えないため、同時に走る片付けどうしで並びが同じになり、
# 残る版が残す数より減らない (ディレクトリの更新時刻では減った)
devbase_prune_vscode_server_old_versions() {
    local bin="$1" keep="$2"
    local entry name mtime listing="" count=0

    for entry in "$bin"/*; do
        name="${entry##*/}"
        [[ "$name" =~ ^[0-9a-f]{40}$ ]] || continue
        [ -d "$entry" ] && [ ! -L "$entry" ] || continue
        [ -f "$entry/product.json" ] || continue
        mtime=$(devbase_file_mtime "$entry/product.json") || continue
        listing+="${mtime} ${name}"$'\n'
    done

    while read -r mtime name; do
        [ -n "$name" ] || continue
        count=$((count + 1))
        if [ "$count" -le "$keep" ]; then
            printf '%s\n' "$name"
        else
            devbase_remove_vscode_server_path "${bin}/${name}"
        fi
    done < <(printf '%s' "$listing" | LC_ALL=C sort -k1,1nr -k2,2)

    return 0
}

# 残した版の直下の入れ子の本体 (product.json を持つディレクトリ) を消す (#463 の片付けの
# 規則 2)。本体の同時の展開で、遅れた側の中身が bin/<commit>/vscode-server-linux-<arch>/
# に残ったもの。残した版の名前は標準入力から 1 行ずつ読む
devbase_prune_vscode_server_nested() {
    local bin="$1"
    local name nested

    while IFS= read -r name; do
        [ -n "$name" ] || continue
        # 数えた後にリンクへ置き換わっていれば、リンク先を辿らない
        [ ! -L "$bin" ] && [ ! -L "${bin}/${name}" ] || continue
        for nested in "${bin}/${name}"/*/; do
            nested="${nested%/}"
            [ -d "$nested" ] && [ ! -L "$nested" ] || continue
            [ -f "${nested}/product.json" ] || continue
            devbase_remove_vscode_server_path "$nested"
        done
    done

    return 0
}

# 60 分より古い展開の途中のディレクトリ bin/<commit>_<数字> を消す (#463 の片付けの
# 規則 3)
devbase_prune_vscode_server_partial() {
    local bin="$1"
    local entry name

    while IFS= read -r entry; do
        name="${entry##*/}"
        [[ "$name" =~ ^[0-9a-f]{40}_[0-9]+$ ]] || continue
        devbase_remove_vscode_server_path "$entry"
    done < <(find "$bin" -mindepth 1 -maxdepth 1 -type d \
        -mmin "+${DEVBASE_VSCODE_SERVER_STALE_MINUTES}" 2>/dev/null)

    return 0
}

# 共通のボリュームの bin/ を片付ける (#463)。消すのは次の 3 種だけで、bin/ のほかの
# もの・~/.vscode-server の bin 以外には触らない。終了コードは常に 0。
#
# 1. 残す版の数を超えた古い版 (devbase_prune_vscode_server_old_versions)
# 2. 残った版の直下の入れ子の本体 (devbase_prune_vscode_server_nested)
# 3. 60 分より古い展開の途中のディレクトリ (devbase_prune_vscode_server_partial)
#
# シンボリックリンクは辿らない。bin/ 自身・bin/<commit>・入れ子がリンクなら、版にも
# 片付けの対象にも数えない。リンク先の bin の外のものを消さないためである
devbase_prune_vscode_server_bin() {
    local bin="$1" keep="${2:-$DEVBASE_VSCODE_SERVER_KEEP}"
    local kept

    [ -d "$bin" ] && [ ! -L "$bin" ] || return 0

    kept=$(devbase_prune_vscode_server_old_versions "$bin" "$keep")
    devbase_prune_vscode_server_nested "$bin" <<< "$kept"
    devbase_prune_vscode_server_partial "$bin"

    return 0
}

# ===================================================================
# PLAN39: GCP の認証モードと gcloud / gws の設定ディレクトリ
# ===================================================================
# 設定ディレクトリはグループボリューム配下 (CLOUDSDK_CONFIG /
# GOOGLE_WORKSPACE_CLI_CONFIG_DIR) をホストから渡される。これにより
# credentials.db / access_tokens.db / application_default_credentials.json と
# gws の credentials.enc / .encryption_key がグループ単位に分かれる。
#
# 変数そのものはホスト側 (生成 compose) が渡す。entrypoint の export は PID 1 の
# 子プロセスにしか効かず、docker exec のシェルには届かないため。ここでは
# **ディレクトリの用意**だけを行う。

# gcloud / gws の設定ディレクトリを用意する (空の named volume は root 所有)。
devbase_setup_cloud_config_dirs() {
    local owner="${1:-${USERNAME:-ubuntu}}"
    local dir

    for dir in "${CLOUDSDK_CONFIG:-}" "${GOOGLE_WORKSPACE_CLI_CONFIG_DIR:-}"; do
        [ -n "$dir" ] || continue
        devbase_ensure_persistent_root "$dir" "$owner"
    done
}

# サービスアカウント鍵を env から書き出す (鍵モードのみ)。
#
# `adc` では鍵を書かず、GOOGLE_APPLICATION_CREDENTIALS / BIGQUERY_KEY_FILE を
# unset する。値だけ残して実体が無いと ADC はユーザー認証へフォールバックせず
# DefaultCredentialsError で落ちる。ただし **unset が効くのは PID 1 の子孫だけ**で、
# docker exec のシェルから消すのはホスト側の役目 (lib/devbase/env/gcp_auth.py)。
# ここでの unset は、ホストが古い場合や env ファイル直書きに対する保険である。
#
# 鍵の出力先 ~/.config/gcloud は CLOUDSDK_CONFIG を向け直した後は
# **gcloud の設定ディレクトリではなく単なる鍵の置き場**であり、コンテナ層に残る。
# したがって鍵は毎起動 env から書き直され、永続領域には残らない。
devbase_setup_gcp_credentials() {
    local home_root="${1:-/home/${USERNAME:-ubuntu}}"
    local mode="${GCP_AUTH_MODE:-}"
    local profile="${GCP_ACTIVE_PROFILE:-default}"
    local var="GCP_CREDENTIALS_BASE64__${profile}"
    local creds_b64="${!var:-${GOOGLE_APPLICATION_CREDENTIALS_BASE64:-}}"

    # 未設定・未知の値は auto 判定 (鍵の env があれば key、無ければ adc)
    if [ "$mode" != "key" ] && [ "$mode" != "adc" ]; then
        if [ -n "$creds_b64" ]; then
            mode="key"
        else
            mode="adc"
        fi
    fi

    if [ "$mode" = "key" ] && [ -z "$creds_b64" ]; then
        echo "Warning: GCP_AUTH_MODE=key ですが ${var} が設定されていません。ADC へ切り替えます"
        mode="adc"
    fi

    if [ "$mode" = "adc" ]; then
        unset GOOGLE_APPLICATION_CREDENTIALS
        unset BIGQUERY_KEY_FILE
        echo "GCP auth mode: adc (サービスアカウント鍵は書き出しません)"
        return 0
    fi

    echo "GCP auth mode: key (profile: ${profile})"
    local default_creds_path="${home_root}/.config/gcloud/credentials.json"
    local creds_content gac_path bq_path

    creds_content=$(printf '%s' "$creds_b64" | base64 -d)

    gac_path="${GOOGLE_APPLICATION_CREDENTIALS:-$default_creds_path}"
    mkdir -p "$(dirname "$gac_path")"
    printf '%s' "$creds_content" > "$gac_path"
    chmod 600 "$gac_path"
    export GOOGLE_APPLICATION_CREDENTIALS="$gac_path"
    echo "Google Cloud credentials saved to: $gac_path"

    bq_path="${BIGQUERY_KEY_FILE:-$default_creds_path}"
    if [ "$bq_path" != "$gac_path" ]; then
        mkdir -p "$(dirname "$bq_path")"
        printf '%s' "$creds_content" > "$bq_path"
        chmod 600 "$bq_path"
        echo "BigQuery key file saved to: $bq_path"
    fi
    export BIGQUERY_KEY_FILE="$bq_path"
}

# アカウントグループが渡っているかを確かめる (#315 I8)。
#
# 渡っていなければ理由を標準エラーへ出して 1 を返す。呼び出し側はリンクを張る前に
# 止める。既定のグループへ落とすと、別のグループのボリュームの認証で動くコンテナが
# できるため、既定の名前は持たない。
devbase_require_account_group() {
    if [ -n "${DEVBASE_ACCOUNT_GROUP:-}" ]; then
        return 0
    fi
    echo "ERROR: DEVBASE_ACCOUNT_GROUP が渡っていません。devbase up で起動してください" \
         "(プロジェクトの env に DEVBASE_ACCOUNT_GROUP=<グループ> が要ります)" >&2
    return 1
}

# 起動時に「どのグループで、どのアカウントとして動いているか」を 1 行出す。
#
# entrypoint は `set -e` で動くため、未ログインで gcloud が非 0 を返しても起動を
# 落とさないようフォールバックする。gcloud を含まないイメージもあるので存在確認も行う。
devbase_log_account_group() {
    local group="$1"
    local account

    if command -v gcloud >/dev/null 2>&1; then
        account="$(gcloud config get account 2>/dev/null || echo unset)"
        [ -n "$account" ] || account="unset"
    else
        account="gcloud not installed"
    fi

    echo "Account group: ${group} (gcloud account: ${account}, CLOUDSDK_CONFIG: ${CLOUDSDK_CONFIG:-unset})"
}

# 一時ファイルの中身を ~/.git-credentials へ権限 600 で置き、一時ファイルを消す。
# sudo install が使えないときは cat + chmod で書く。
devbase_install_git_credentials() {
    local tmp_cred="$1"
    # id が失敗して空を出したとき、引用があると uutils の install が空の持ち主を「変えない」と読み root の持ち主で書くため引用しない
    # shellcheck disable=SC2046
    sudo install -m 600 -o $(id -u) -g $(id -g) "$tmp_cred" ~/.git-credentials 2>/dev/null || \
        (cat "$tmp_cred" > ~/.git-credentials && chmod 600 ~/.git-credentials)
    rm -f "$tmp_cred"
}

# DinD (ENABLE_DIND) の廃止を知らせる (#400)。
#
# base は dockerd を入れなくなった。ENABLE_DIND が true か 1 なら廃止を 1 行出し、それ以外は
# 何も出さない。どちらも 0 を返し、docker.sock・dockerd・docker info には触れない。
# 設定の残りのためにコンテナを使えなくしないよう、起動は止めない。
devbase_notice_dind_removed() {
    case "${ENABLE_DIND:-}" in
        true|1)
            echo "NOTICE: ENABLE_DIND は廃止しました (DinD は起動しません)。ホストの docker.sock を mount して docker を使ってください"
            ;;
    esac
    return 0
}

# ===================================================================
# #552: SSH_CONFIG_BASE64 から ssh の設定とスクリプトをコンテナの層へ復元する
# ===================================================================
# 値は tar.gz の base64 で、メンバーは config (1 つ) と bin/<名前> (0 個以上) だけ。
# 置き先は /etc/ssh/ssh_config.d/50-devbase.conf と /usr/local/bin で、どちらもコンテナの層である。
# 共通ボリュームの ~/.ssh へは書かない (グループをまたぐため)。値の作り手を信用せず、
# 名前・形・秘密鍵・指示語を検査する。どの失敗でも警告して 0 を返し、起動を止めない。
# 仕様は docs/specifications/ssh-config-distribution.md の「復元の流れ」。

DEVBASE_SSH_MAX_VALUE=65536
DEVBASE_SSH_MAX_EXPANDED=262144
DEVBASE_SSH_MAX_MEMBERS=32
DEVBASE_SSH_CONF_HEADER="# devbase が SSH_CONFIG_BASE64 から作った。手で直さない"

# <元> を <先> へ <権限> で置く。sudo が使えないか失敗したら、親が書けるときだけ install で置く。
devbase_ssh_install_file() {
    local src="$1" dst="$2" mode="$3"
    if command -v sudo >/dev/null 2>&1 && sudo -n install -m "$mode" "$src" "$dst" 2>/dev/null; then
        return 0
    fi
    if [ -w "$(dirname "$dst")" ] && install -m "$mode" "$src" "$dst" 2>/dev/null; then
        return 0
    fi
    return 1
}

# パスがマウント点か (mountpoint が無ければ偽)。
devbase_ssh_is_mountpoint() {
    command -v mountpoint >/dev/null 2>&1 && mountpoint -q "$1" 2>/dev/null
}

# devbase が置いたファイルを消す。マウント点は消さない。
devbase_ssh_remove_file() {
    local path="$1"
    if devbase_ssh_is_mountpoint "$path"; then
        echo "Warning: ${path} はマウント点のため置きません" >&2
        return 0
    fi
    if [ -e "$path" ] || [ -L "$path" ]; then
        { command -v sudo >/dev/null 2>&1 && sudo -n rm -f "$path" 2>/dev/null; } \
            || rm -f "$path" 2>/dev/null || true
    fi
    return 0
}

# 置いたコマンドの一覧を読み、名前の形が正しい行だけを出す。
devbase_ssh_read_list() {
    local list="$1" name
    [ -f "$list" ] || return 0
    while IFS= read -r name || [ -n "$name" ]; do
        if printf '%s\n' "$name" | grep -Eq '^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$'; then
            printf '%s\n' "$name"
        fi
    done < "$list"
    return 0
}

# config の行を許可リストで検査する。拒む理由を 1 行出して 1 を返す。
devbase_ssh_config_check() {
    local file="$1" line key lkey rest word seen_host=0
    while IFS= read -r line || [ -n "$line" ]; do
        line="${line#"${line%%[![:space:]]*}"}"
        case "$line" in ''|'#'*) continue ;; esac
        key="${line%%[[:space:]=]*}"
        rest="${line#"$key"}"
        rest="${rest#"${rest%%[![:space:]=]*}"}"
        lkey=$(printf '%s' "$key" | tr '[:upper:]' '[:lower:]')
        if [ "$lkey" != host ] && [ "$seen_host" = 0 ]; then
            echo "最初の Host 行より前の指示語: ${key}"; return 1
        fi
        case "$lkey" in
            host)
                seen_host=1
                set -f
                for word in $rest; do
                    case "$word" in
                        *'*'*|*'?'*|*'!'*) set +f; echo "Host のパターン: ${word}"; return 1 ;;
                    esac
                done
                set +f
                ;;
            proxycommand)
                # 単一引用符の中の `$(` とバッククォートは、展開せず文字として照合する（SC2016 の警告は意図どおり）
                # shellcheck disable=SC2016
                case "$rest" in
                    *';'*|*'|'*|*'&'*|*'`'*|*'$('*|*'>'*|*'<'*)
                        echo "ProxyCommand に使えない文字"; return 1 ;;
                esac
                ;;
            hostname|user|port|identityfile|identitiesonly|proxyjump|serveraliveinterval|serveralivecountmax|stricthostkeychecking|userknownhostsfile)
                ;;
            *)
                echo "許可されない指示語: ${key}"; return 1 ;;
        esac
    done < "$file"
    return 0
}

# config の各 ProxyCommand の実コマンド (先頭の env と K=V を読み飛ばした最初の語) が
# PATH (と置き先) に無ければ警告する。絶対パスと % で始まる語は見ない。
devbase_ssh_warn_missing_proxy_tools() {
    local file="$1" bin_dir="$2" line key lkey rest word seen_env
    while IFS= read -r line || [ -n "$line" ]; do
        line="${line#"${line%%[![:space:]]*}"}"
        key="${line%%[[:space:]=]*}"
        lkey=$(printf '%s' "$key" | tr '[:upper:]' '[:lower:]')
        [ "$lkey" = proxycommand ] || continue
        rest="${line#"$key"}"
        rest="${rest#"${rest%%[![:space:]=]*}"}"
        seen_env=0
        set -f
        for word in $rest; do
            if [ "$seen_env" = 0 ] && [ "$word" = env ]; then
                seen_env=1
                continue
            fi
            if [ "$seen_env" = 1 ] && printf '%s\n' "$word" | grep -Eq '^[A-Za-z_][A-Za-z0-9_]*='; then
                continue
            fi
            break
        done
        set +f
        case "${word:-}" in ''|/*|%*) continue ;; esac
        if ! command -v "$word" >/dev/null 2>&1 && ! [ -x "${bin_dir}/${word}" ]; then
            echo "Warning: ProxyCommand の ${word} が PATH にありません" >&2
        fi
    done < "$file"
    return 0
}

# 値を展開して検査し、tmp の下の config / bin/<名前> に通ったものを並べる。
# 通ったメンバーの名前 (config または bin/<名前>) を 1 行ずつ標準出力へ出す。
devbase_ssh_unpack() {
    local tmp="$1" tgz="${1}/value.tgz" names types n_names n_types i name type
    local total=0 count=0 remaining size seen=" "
    if ! printf '%s' "$SSH_CONFIG_BASE64" | base64 -d > "$tgz" 2>/dev/null; then
        echo "Warning: SSH_CONFIG_BASE64 を読めない（base64）" >&2
        return 1
    fi
    if ! names=$(tar -tzf "$tgz" 2>/dev/null) || ! types=$(tar -tvzf "$tgz" 2>/dev/null); then
        echo "Warning: SSH_CONFIG_BASE64 を読めない（tar）" >&2
        return 1
    fi
    n_names=$(printf '%s\n' "$names" | wc -l | tr -d ' ')
    n_types=$(printf '%s\n' "$types" | wc -l | tr -d ' ')
    if [ "$n_names" != "$n_types" ] || [ "$n_names" -gt "$DEVBASE_SSH_MAX_MEMBERS" ]; then
        echo "Warning: SSH_CONFIG_BASE64 を読めない（メンバーが多いか形が不正）" >&2
        return 1
    fi
    mkdir -p "${tmp}/out/bin"
    i=0
    while [ "$i" -lt "$n_names" ]; do
        i=$((i + 1))
        name=$(printf '%s\n' "$names" | sed -n "${i}p")
        type=$(printf '%s\n' "$types" | sed -n "${i}p" | cut -c1)
        name="${name#./}"
        case "$name" in bin/|'') continue ;; esac
        case "$name" in
            config) ;;
            bin/*)
                if ! printf '%s\n' "${name#bin/}" | grep -Eq '^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$'; then
                    echo "Warning: 置かないメンバー: ${name}" >&2
                    continue
                fi
                ;;
            *) echo "Warning: 置かないメンバー: ${name}" >&2; continue ;;
        esac
        if [ "$type" != "-" ]; then
            echo "Warning: 置かないメンバー: ${name}" >&2
            continue
        fi
        case "$seen" in *" ${name} "*) echo "Warning: 置かないメンバー: ${name}" >&2; continue ;; esac
        seen="${seen}${name} "
        case "$name" in
            bin/id_*) echo "Warning: 置かないメンバー: ${name}" >&2; continue ;;
        esac
        remaining=$((DEVBASE_SSH_MAX_EXPANDED - total))
        tar -xzOf "$tgz" -- "$name" 2>/dev/null | head -c $((remaining + 1)) > "${tmp}/out/${name}" || true
        size=$(wc -c < "${tmp}/out/${name}" | tr -d ' ')
        if [ "$size" -gt "$remaining" ]; then
            echo "Warning: SSH_CONFIG_BASE64 を読めない（展開後が大きすぎる）" >&2
            return 1
        fi
        total=$((total + size))
        if [ -L "${tmp}/out/${name}" ] || ! [ -f "${tmp}/out/${name}" ]; then
            rm -f "${tmp}/out/${name}"
            echo "Warning: 置かないメンバー: ${name}" >&2
            continue
        fi
        if grep -q 'PRIVATE KEY' "${tmp}/out/${name}"; then
            rm -f "${tmp}/out/${name}"
            echo "Warning: 置かないメンバー: ${name}" >&2
            continue
        fi
        count=$((count + 1))
        printf '%s\n' "$name"
    done
    return 0
}

# SSH_CONFIG_BASE64 を検査して復元する。無ければ、前に置いたものを消す。常に 0 を返す。
#   devbase_setup_ssh_config [conf_dir] [bin_dir]
devbase_setup_ssh_config() {
    local conf_dir="${1:-/etc/ssh/ssh_config.d}" bin_dir="${2:-/usr/local/bin}"
    local conf="${conf_dir}/50-devbase.conf" list="${conf_dir}/50-devbase.bin.list"
    local prev name members tmp reason placed="" skipped_prev="" newlist p dst was_ours shadow found conf_placed=0

    prev=$(devbase_ssh_read_list "$list")

    if [ -z "${SSH_CONFIG_BASE64:-}" ]; then
        if [ -f "$list" ]; then
            for name in $prev; do
                devbase_ssh_remove_file "${bin_dir}/${name}"
            done
            devbase_ssh_remove_file "$list"
        fi
        # 一覧が無くても（config だけの値）、自分のヘッダーを持つ conf は消す
        if [ -f "$conf" ] && [ "$(head -n 1 "$conf" 2>/dev/null)" = "$DEVBASE_SSH_CONF_HEADER" ]; then
            devbase_ssh_remove_file "$conf"
        elif [ -f "$list" ]; then
            devbase_ssh_remove_file "$conf"
        fi
        return 0
    fi

    if [ "${#SSH_CONFIG_BASE64}" -gt "$DEVBASE_SSH_MAX_VALUE" ]; then
        echo "Warning: SSH_CONFIG_BASE64 を読めない（値が大きすぎる。上限 ${DEVBASE_SSH_MAX_VALUE} 文字）" >&2
        return 0
    fi

    tmp=$(mktemp -d 2>/dev/null) || { echo "Warning: SSH_CONFIG_BASE64 を読めない（一時ディレクトリ）" >&2; return 0; }
    if members=$(devbase_ssh_unpack "$tmp"); then
        if ! { mkdir -p "$conf_dir" 2>/dev/null || sudo -n mkdir -p "$conf_dir" 2>/dev/null; }; then
            echo "Warning: ${conf_dir} を作れないため置きません" >&2
            rm -rf "$tmp"
            return 0
        fi

        # config
        if printf '%s\n' "$members" | grep -qx config; then
            if reason=$(devbase_ssh_config_check "${tmp}/out/config"); then
                { printf '%s\n' "$DEVBASE_SSH_CONF_HEADER"; cat "${tmp}/out/config"; } > "${tmp}/conf.out"
                if ssh -G -F "${tmp}/conf.out" devbase-check >/dev/null 2>&1; then
                    if devbase_ssh_is_mountpoint "$conf"; then
                        echo "Warning: ${conf} はマウント点のため置きません" >&2
                    elif devbase_ssh_install_file "${tmp}/conf.out" "$conf" 644; then
                        echo "ssh の設定を置きました: ${conf}"
                        conf_placed=1
                    else
                        echo "Warning: ${conf} を置けません" >&2
                    fi
                else
                    echo "Warning: ssh の設定を読めないため置きません" >&2
                    devbase_ssh_remove_file "$conf"
                fi
            else
                echo "Warning: ssh の設定を置きません（${reason}）" >&2
                devbase_ssh_remove_file "$conf"
            fi
        else
            devbase_ssh_remove_file "$conf"
        fi

        # bin/*
        for p in $(printf '%s\n' "$members" | grep '^bin/' || true); do
            name="${p#bin/}"
            dst="${bin_dir}/${name}"
            was_ours=0
            if printf '%s\n' "$prev" | grep -qx -- "$name"; then was_ours=1; fi
            if [ "$was_ours" = 0 ] && { [ -e "$dst" ] || [ -L "$dst" ]; }; then
                echo "Warning: ${name} は devbase が置いたものでないため置きません" >&2
                continue
            fi
            shadow=0
            for found in $(type -aP "$name" 2>/dev/null); do
                [ "$found" = "$dst" ] || shadow=1
            done
            if [ "$shadow" = 1 ]; then
                echo "Warning: ${name} は PATH 上の既存のコマンドを隠すため置きません" >&2
                [ "$was_ours" = 1 ] && skipped_prev="${skipped_prev}${name}
"
                continue
            fi
            if devbase_ssh_is_mountpoint "$dst"; then
                echo "Warning: ${dst} はマウント点のため置きません" >&2
                continue
            fi
            if devbase_ssh_install_file "${tmp}/out/${p}" "$dst" 755; then
                placed="${placed}${name}
"
            else
                echo "Warning: ${dst} を置けません" >&2
            fi
        done

        # スクリプトを置いた後で、ProxyCommand の道具が PATH にあるか確かめる
        if [ "$conf_placed" = 1 ]; then
            devbase_ssh_warn_missing_proxy_tools "${tmp}/out/config" "$bin_dir"
        fi

        # 今回の値に無い前回のコマンドを消し、一覧を書き直す
        for name in $prev; do
            if ! printf '%s\n' "$members" | grep -qx -- "bin/${name}"; then
                devbase_ssh_remove_file "${bin_dir}/${name}"
            fi
        done
        newlist="${placed}${skipped_prev}"
        if [ -n "$newlist" ]; then
            printf '%s' "$newlist" > "${tmp}/list.out"
            devbase_ssh_install_file "${tmp}/list.out" "$list" 644 \
                || echo "Warning: ${list} を置けません" >&2
        else
            devbase_ssh_remove_file "$list"
        fi
    fi
    rm -rf "$tmp"
    return 0
}

# テストは関数定義だけを使う (source 時のみ有効な return で以降を読み飛ばす)。
if [ -n "${DEVBASE_ENTRYPOINT_LIB_ONLY:-}" ]; then
    # 実行したときは return が失敗して exit へ進む。shellcheck は source を想定せず exit を届かないと読む
    # shellcheck disable=SC2317
    return 0 2>/dev/null || exit 0
fi

# 完了の印は起動 1 回ごとの寿命にする。docker start で再起動したコンテナには前回の印が
# /tmp に残るため、消さないとホスト側 (post-start / wait_for_containers_ready) が
# 今回の初期化の途中でも完了と読んでしまう。値は lib/devbase/utils/docker.py の
# ENTRYPOINT_READY_FILE と揃える。
ENTRYPOINT_READY_FILE=/tmp/entrypoint-ready
rm -f "$ENTRYPOINT_READY_FILE"

# Setup authentication credentials from environment variables
USERNAME="${USERNAME:-ubuntu}"

# 1. Setup Google Cloud credentials / auth mode (PLAN39)
# 設定ディレクトリ (CLOUDSDK_CONFIG / GOOGLE_WORKSPACE_CLI_CONFIG_DIR) と
# 解決済みの GCP_AUTH_MODE はホスト側 (生成 compose) が渡す。
devbase_setup_cloud_config_dirs "$USERNAME"
devbase_setup_gcp_credentials "/home/${USERNAME}"

# 1.5. VS Code Server の本体の置き場と片付け (PLAN36 / #463)
devbase_setup_vscode_server_dir "/home/${USERNAME}" "$USERNAME"

# 2. Setup Git configuration
if [ -n "$GIT_USER_NAME" ]; then
    git config --global user.name "$GIT_USER_NAME" 2>/dev/null || true
fi

if [ -n "$GIT_USER_EMAIL" ]; then
    git config --global user.email "$GIT_USER_EMAIL" 2>/dev/null || true
fi

# 3. Setup Git credentials
# 3.1. Restore .git-credentials from base64 encoded environment variable (preferred method)
if [ -n "$GIT_CREDENTIALS_BASE64" ]; then
    echo "Restoring git credentials from GIT_CREDENTIALS_BASE64..."
    # Remove existing .git-credentials file to avoid stale data
    rm -f ~/.git-credentials
    # Create temporary file and then move to avoid permission issues
    TMP_CRED=$(mktemp)
    echo "$GIT_CREDENTIALS_BASE64" | base64 -d > "$TMP_CRED"
    # Ensure ~/.git-credentials directory is writable
    mkdir -p ~/.config
    devbase_install_git_credentials "$TMP_CRED"
    echo "Git credentials restored successfully"
fi

# 3.2. Setup Git credential helper
if [ -n "$GIT_CREDENTIAL_HELPER" ]; then
    git config --global credential.helper "$GIT_CREDENTIAL_HELPER" 2>/dev/null || true
    echo "Git credential helper configured: $GIT_CREDENTIAL_HELPER"
else
    # Default to store if not specified
    git config --global credential.helper store 2>/dev/null || true
fi

# 3.3. Legacy: Setup Git credentials using GitHub token (backward compatibility)
if [ -z "$GIT_CREDENTIALS_BASE64" ] && [ -n "$GITHUB_PERSONAL_ACCESS_TOKEN" ]; then
    echo "Using legacy GITHUB_PERSONAL_ACCESS_TOKEN..."
    # Create .git-credentials file with username:token format
    TMP_CRED=$(mktemp)
    echo "https://x-access-token:$GITHUB_PERSONAL_ACCESS_TOKEN@github.com" > "$TMP_CRED"
    devbase_install_git_credentials "$TMP_CRED"
    # Configure git to use credential helper
    git config --global credential.helper store 2>/dev/null || true
fi

# 4. Setup AWS configuration
# Priority: AWS_CONFIG_BASE64 (config + credentials) > AWS_PROFILE > AWS_ACCESS_KEY_ID
if [ -n "$AWS_CONFIG_BASE64" ]; then
    # Config files mode - decode and extract tar.gz archive (config + credentials only)
    echo "Restoring AWS configuration from AWS_CONFIG_BASE64..."
    mkdir -p ~/.aws
    # Remove existing config and credentials to avoid stale data
    rm -f ~/.aws/config ~/.aws/credentials
    # Decode base64 and extract tar.gz to ~/.aws
    echo "$AWS_CONFIG_BASE64" | base64 -d | tar -xzf - -C ~/.aws
    chmod 700 ~/.aws
    chmod 600 ~/.aws/config ~/.aws/credentials 2>/dev/null || true
    echo "AWS configuration restored successfully (all profiles available)"
    # List available profiles for reference
    if [ -f ~/.aws/config ]; then
        profiles=$(grep -E '^\[profile |^\[default\]' ~/.aws/config 2>/dev/null | sed 's/\[profile /  - /g; s/\[default\]/  - default/g; s/\]//g')
        if [ -n "$profiles" ]; then
            echo "Available profiles:"
            echo "$profiles"
        fi
    fi
elif [ -n "$AWS_PROFILE" ]; then
    # AWS SSO Profile mode - credentials are managed by aws sso login
    # ~/.aws should be mounted from host to use cached credentials
    echo "Using AWS Profile: $AWS_PROFILE"
elif [ -n "$AWS_ACCESS_KEY_ID" ] && [ -n "$AWS_SECRET_ACCESS_KEY" ]; then
    # Access Key mode - create credentials file
    mkdir -p ~/.aws
    cat > ~/.aws/credentials <<EOF
[default]
aws_access_key_id = $AWS_ACCESS_KEY_ID
aws_secret_access_key = $AWS_SECRET_ACCESS_KEY
EOF
    chmod 600 ~/.aws/credentials

    # Create config file with region
    if [ -n "$AWS_DEFAULT_REGION" ]; then
        cat > ~/.aws/config <<EOF
[default]
region = $AWS_DEFAULT_REGION
EOF
        chmod 600 ~/.aws/config
    fi
fi

# 4.5. ssh の設定とスクリプトの復元 (#552)。AWS の復元の後、リンクの段の前。失敗しても起動は続ける
devbase_setup_ssh_config || true

# 5. DinD は廃止した (#400)。ENABLE_DIND を残した利用者へ 1 行で知らせ、起動は続ける
devbase_notice_dind_removed

# ========================================
# AI Agent Settings Symlink Setup (PLAN39: 共通 / グループの 2 層)
# ========================================
# DEVBASE_ACCOUNT_GROUP はホスト (devbase up) がプロジェクトの宣言から決めて渡す。
# ホスト側で検証済みなので、ここでは渡っていないときに止めるだけにする。既定の
# グループへ落とすと、別のグループのボリュームの認証で動くコンテナができる (#315 I8)。
devbase_require_account_group || exit 1
AI_PERSISTENT_DIR="/persistent/ai"
GROUP_PERSISTENT_DIR="/persistent/group"

echo "Setting up AI agent settings symlinks (account group: ${DEVBASE_ACCOUNT_GROUP})..."
devbase_setup_ai_settings \
    "/home/${USERNAME}" "$AI_PERSISTENT_DIR" "$GROUP_PERSISTENT_DIR" \
    "$DEVBASE_ACCOUNT_GROUP" "$USERNAME"
echo "AI agent settings symlinks setup completed"
devbase_log_account_group "$DEVBASE_ACCOUNT_GROUP"
# ========================================

# Repository setup (PLAN32: 1 project = 複数リポジトリ)
# 個々の失敗はコンテナ起動を止めない (関数内で warning 扱い)。
DEVBASE_WORK_ROOT="${DEVBASE_WORK_ROOT:-/work}"
devbase_clone_repos "$DEVBASE_WORK_ROOT"
devbase_write_workspace "$DEVBASE_WORK_ROOT"
devbase_enter_primary_dir "$DEVBASE_WORK_ROOT"

# Signal that entrypoint setup is complete
touch "$ENTRYPOINT_READY_FILE"

exec "$@"
