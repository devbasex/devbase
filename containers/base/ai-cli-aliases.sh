# ~/.bashrc から bash が source する。実行しないため shebang を置かない
# shellcheck shell=bash
# AI CLI の起動定義。対話シェルの ~/.bashrc から読み込まれる。
#
# ここに置くのは関数と補完の登録だけで、副作用を持つ処理は書かない。
# ~/.bashrc へ直接書き出すのをやめてファイルにしているのは、Docker を起動せずに
# tests/containers/test_ai_cli_aliases.py で振る舞いを固定するためである。
# ファイル名は alias だった頃のまま保つ (#561 の決定 5)。
#
# - alias ではなく関数で定義する (#561)。~/.bashrc はこのファイルの後に置き場所
#   (DEVBASE_SHELLRC_DIR、空なら ~/.shellrc.d) を読むので、置き場所に同じ名前の
#   関数 (function <名前> { ... } でも <名前>() { ... } でも) を置けば、そちらが勝つ。
#   起動定義を外すには unset -f <名前> を使う
# - claude は定義しない。確認プロンプトを省くかは Claude Code の利用者の設定
#   (~/.claude/settings.json の permissions.defaultMode) に任せる。設定は端末・
#   VS Code の拡張・claude -p・ラッパーのどの起動にも同じに効く (#561 の決定 2)
# - 引数は関数の "$@" で、固定オプションの後ろへその順で渡す
# - 置き場所の *.sh が unalias で挙げている名前 (unalias -a ならすべて) は定義しない。
#   unalias は関数を外さないので、置き場所の unalias で固定オプションを外していた
#   利用者に、オプションが黙って戻るのを防ぐ (#561 の決定 6)
#
# 認証方式を決める環境変数もここでは設定しない。プロジェクトが env で選んだ値を
# 起動定義が上書きしてしまうため (PLAN50)。gemini の Vertex AI / OAuth の
# 切り替えは GOOGLE_GENAI_USE_VERTEXAI で行う。

# --- 置き場所の unalias を調べる (決定 6) ---------------------------------------
# 関数にしないのは、利用者のシェルに補助の関数の名前を残さないため。外部コマンドも
# サブシェルも使わず、変数は __devbase_ で始めて最後に消す。名前は行に文字列が
# 含まれるかで見る (unalias "gemini" や行末の \r も拾う)。誤って拾っても、固定
# オプションの付かない素の CLI が起動するだけで、確認やサンドボックスは失われない。
__devbase_skip_claudb=
__devbase_skip_gemini=
__devbase_skip_codex=
__devbase_skip_kiro=
__devbase_skip_agy=
__devbase_rc_dir="${DEVBASE_SHELLRC_DIR:-$HOME/.shellrc.d}"
if [ -d "$__devbase_rc_dir" ]; then
    # 読み込み器 (shellrc-dir.sh) と同じく、glob の状態を 1 つずつ控えてから切る
    __devbase_rc_failglob=
    __devbase_rc_dotglob=
    shopt -q failglob && __devbase_rc_failglob=1
    shopt -q dotglob && __devbase_rc_dotglob=1
    shopt -u failglob dotglob
    __devbase_rc_files=("$__devbase_rc_dir"/*.sh)
    [ -n "$__devbase_rc_failglob" ] && shopt -s failglob
    [ -n "$__devbase_rc_dotglob" ] && shopt -s dotglob
    for __devbase_rc_file in "${__devbase_rc_files[@]}"; do
        if [ -f "$__devbase_rc_file" ] && [ -r "$__devbase_rc_file" ]; then
            # 最後の行に改行が無くても読む
            while IFS= read -r __devbase_rc_line || [ -n "$__devbase_rc_line" ]; do
                case "${__devbase_rc_line#"${__devbase_rc_line%%[![:space:]]*}"}" in
                    '#'*) continue ;;
                    *unalias*) ;;
                    *) continue ;;
                esac
                # -a は短く他の語に含まれやすいので、語として現れるときだけ拾う
                case "$__devbase_rc_line" in
                    *[[:space:]\"\']-a | *[[:space:]\"\']-a[[:space:]\"\'\;\&\|\)\>\<]*)
                        __devbase_skip_claudb=1
                        __devbase_skip_gemini=1
                        __devbase_skip_codex=1
                        __devbase_skip_kiro=1
                        __devbase_skip_agy=1
                        ;;
                esac
                case "$__devbase_rc_line" in *claudb*) __devbase_skip_claudb=1 ;; esac
                case "$__devbase_rc_line" in *gemini*) __devbase_skip_gemini=1 ;; esac
                case "$__devbase_rc_line" in *codex*) __devbase_skip_codex=1 ;; esac
                case "$__devbase_rc_line" in *kiro*) __devbase_skip_kiro=1 ;; esac
                case "$__devbase_rc_line" in *agy*) __devbase_skip_agy=1 ;; esac
            done < "$__devbase_rc_file"
        fi
    done
fi

# --- 起動定義 -------------------------------------------------------------------
# 各 CLI は開発コンテナの中でだけ使う前提のため、確認プロンプトを省くオプションを
# 既定で付ける。コンテナの外へ影響しない。`command` で関数を通らずに実体を呼ぶ。
# 環境変数は単純コマンドの前置で渡し、呼んだシェルに残さない。
if [ -z "$__devbase_skip_claudb" ]; then
    claudb() { CLAUDE_CODE_USE_BEDROCK=1 AWS_REGION=us-west-2 command claude --dangerously-skip-permissions "$@"; }
fi
if [ -z "$__devbase_skip_gemini" ]; then
    gemini() { command gemini --yolo "$@"; }
fi
if [ -z "$__devbase_skip_codex" ]; then
    codex() { command codex --dangerously-bypass-approvals-and-sandbox "$@"; }
fi
if [ -z "$__devbase_skip_kiro" ]; then
    kiro() { command kiro-cli chat --trust-all-tools "$@"; }
fi
if [ -z "$__devbase_skip_agy" ]; then
    agy() { command agy --dangerously-skip-permissions "$@"; }
fi

# 関数の無い名前でも、素の CLI の補完として害がない
complete -o default claudb kiro

# 終了状態を 0 にする役も兼ねる
unset __devbase_skip_claudb __devbase_skip_gemini __devbase_skip_codex \
    __devbase_skip_kiro __devbase_skip_agy __devbase_rc_dir __devbase_rc_file \
    __devbase_rc_files __devbase_rc_line __devbase_rc_failglob __devbase_rc_dotglob
