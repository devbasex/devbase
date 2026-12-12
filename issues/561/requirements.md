# AI CLI の起動定義: 利用者やツールが置いた同じ名前の定義が効くようにする（#561）

> この文書は設計時点の記録である。`claude` の起動定義は、PR #565（ https://github.com/devbasex/devbase/pull/565 ）で廃止した。現在の振る舞いは確定仕様 [ai-cli-alias-loading.md](../../docs/specifications/ai-cli-alias-loading.md) にある。

元の Issue: https://github.com/devbasex/devbase/issues/561

## 何が起きたか

これまで（この変更の前）、開発コンテナの対話シェルで `claude` を打つと、本物の Claude Code が `--dangerously-skip-permissions` 付きで
直接起動していた。利用者やツールが `~/.shellrc.d/*.sh` に置いた `claude` 関数は通らなかった。`~/.shellrc.d/` は、
コンテナを作り直しても残るシェルの設定を置くディレクトリで、以下「置き場所」と呼ぶ。

実際に当たったのは Claude Code のプラグイン NDF のラッパーである。NDF は `~/.shellrc.d/ndf.sh` に
`function claude { ... }` を置き、`claude` を中継（`ndf relay run`）を通して起動させる。ところが base イメージの
`/etc/devbase/ai-cli-aliases.sh` が `alias claude='claude --dangerously-skip-permissions'` を定義していた。
そのため、どのコンテナでも `type claude` が `claude is aliased to ...` になり、中継が働かなかった。
この不具合を報告した利用者は、`~/.shellrc.d/unalias-claude.sh` に `unalias claude 2>/dev/null || true` を置いて回避していた。

報告した利用者の補足（2026-12-07）: 「そもそも、claude の alias 自体不要になっているかもしれません」。
この利用者の 9 台のコンテナの `~/.claude/settings.json` には、本人が入れた `permissions.defaultMode: "bypassPermissions"` と
`skipDangerousModePermissionPrompt: true` が既にある。この利用者の環境では、alias の `--dangerously-skip-permissions` と同じ働きを
設定で満たせている。ほかの利用者が同じ設定を書いているかは分からない。

`claude` の定義を廃止するかは、まだ決まっていない（設計承認ゲートで決める）。廃止すると決めた場合、設定を書いていない利用者の `claude` では、Claude Code がファイルの編集やコマンドの実行の前に許可を求める確認（以下「確認プロンプト」）が、操作のたびに出るようになる。
その場合に何を書けば今と同じに使えるかを案内することも、この要求に含める（受け入れ条件 7・8）。

## 種類

不具合。

仕様「[作り直しても残るシェルの設定](../../docs/specifications/shellrc-dir.md)」は、置き場所を「設定を足すツールの置き場」として約束し、
使う例に NDF の中継を挙げている。利用者向け文書も、置き場所を alias と関数を置く場所として案内している。その約束が `claude` などの名前で守られていない。

## 今の姿

- base イメージは、AI CLI の起動定義（AI CLI を確認を省くオプション付きで起動させる定義）`containers/base/ai-cli-aliases.sh` を `/etc/devbase/ai-cli-aliases.sh` に置き、
  `~/.bashrc` から読む。中身は 6 つの alias（`claude`・`claudb`・`gemini`・`codex`・`kiro`・`agy`）で、各 CLI に
  確認プロンプトを省くオプションを付ける。`claudb` は Amazon Bedrock 経由で Claude Code を起動する devbase だけの名前、`agy` は Antigravity CLI である（[AI CLI alias の読み込み](../../docs/specifications/ai-cli-alias-loading.md)、
  [コンテナ操作ガイドの「AI CLI の起動定義」](../../docs/user/container-operations.md#ai-cli-の起動定義)）
- `~/.bashrc` は起動定義の**後**に置き場所の `*.sh` を読む処理（読み込み器 `/etc/devbase/shellrc-dir.sh`）を読む。仕様は「同じ名前の **alias** は
  置き場所の定義が勝つ」と定める（[shellrc-dir.md の「読むもの・読む順」](../../docs/specifications/shellrc-dir.md#読むもの読む順)）。
  関数については何も定めていない
- 根本原因: bash はコマンドの名前を引くとき、alias を関数より先に展開する。読む順を後にしても、置き場所の**関数**は
  devbase の alias に勝てない。さらに、alias がある名前で POSIX の形の関数定義（`claude() { ... }`）を書くと、
  定義の行の `claude` が alias として展開され、構文の誤りになる。`function claude { ... }` の形なら定義はできるが、
  呼ばれない
- `claude` の確認プロンプトを省くことは、alias でなく `~/.claude/settings.json` でもできる。`~/.claude/settings.json` は
  全コンテナで共通のボリュームにあり（`containers/base/entrypoint.sh` の `DEVBASE_SHARED_CLAUDE_SETTINGS`）、作り直しでも残る。
  コンテナの起動時、entrypoint は、共通のボリュームに `settings.json` が無いときだけ、hooks だけを書いたイメージの既定の `settings.json` をコピーする（既にあればコピーしない）。devbase のコードに
  `bypassPermissions` を設定する箇所は無い

## 事象

確かめた条件（2026-12-07、`main` の 7560be7、ホストの bash 5.2.21）。起動定義と読み込み器を、置き場所を一時のディレクトリに向けて読む。

```console
$ printf 'function claude { echo wrapped; }\n' > r1/a.sh
$ env -i HOME=$PWD PATH=/usr/bin:/bin DEVBASE_SHELLRC_DIR=$PWD/r1 bash -c \
    'shopt -s expand_aliases; . containers/base/ai-cli-aliases.sh; . containers/base/shellrc-dir.sh; type claude | head -1'
claude is aliased to `claude --dangerously-skip-permissions'

$ printf 'claude() { echo posix; }\n' > r2/b.sh     # 置き場所を r2 に向けて同じく読む
r2/b.sh: line 1: syntax error near unexpected token `('
r2/b.sh: line 1: `claude() { echo posix; }'
claude is aliased to `claude --dangerously-skip-permissions'
```

## 期待する結果

置き場所に `claude` などの関数を置くと、新しい対話シェルでその関数が呼ばれる。根拠は「種類」に書いた置き場所の約束である。

## 再現手順

1. 開発コンテナの対話シェルで、`~/.shellrc.d/x.sh` に `function claude { echo wrapped; }` を置く
2. 新しい対話シェルを開き、`type claude` を打つ

## 環境

- 開発コンテナ（base イメージ。`/etc/devbase/ai-cli-aliases.sh` の更新日 2026-09-26）、Docker 29.10.1 / Docker Compose v5.8.1、bash
- 上の「事象」の確認は `main` の 7560be7 のファイルをホストの bash 5.2.21 で読んで行った

## なぜ困るか

- NDF の中継のように、`claude` を包んで起動するツールが devbase のコンテナでだけ働かない。中継が担う会話の記録やセッションの切り替えが、
  利用者の知らないうちに抜ける（`type claude` を打つまで気づけない）
- 利用者が自分で `unalias` のファイルを置いて回避しており、その回避は devbase の文書に無い。新しく使う人は同じ調査を繰り返す
- POSIX の形で関数を書いた利用者は、シェルを開くたびに構文の誤りを見る
- 同じことは `claudb`・`gemini`・`codex`・`kiro`・`agy` でも起きる。次に別の CLI を包むツールが来たときにも当たる

## 目的

- 置き場所に置いた同じ名前の関数が、devbase の起動定義より優先される状態にする。同じ名前の alias の扱いは設計で決め、変わる振る舞いを「影響」に書く（置き場所は「設定を足すツールの置き場」として約束しており、
  ツールが devbase のファイルを書き換えずに働けるようにするため）
- devbase の起動定義を使いたくない利用者が、置き場所に同じ名前の関数を置けば、devbase の定義の代わりにその関数を使えるようにする。素の CLI を使うときの書き方（`command <名前>` を呼ぶ関数）を利用者向け文書に載せる（今は `unalias` を自分で書くしかなく、その方法は文書に無いため）

## 対象範囲

含む:
- `containers/base/ai-cli-aliases.sh` の 6 つの定義（`claude`・`claudb`・`gemini`・`codex`・`kiro`・`agy`）の形と、`claude` の定義を残すか廃止するかの決定
- 定義を変えることで起きる、置き場所に何も置かない利用者の振る舞いの差と、その移行の案内（CHANGELOG・利用者向け文書）
- 関係する仕様（`ai-cli-alias-loading.md`・`shellrc-dir.md`）と利用者向け文書（`container-operations.md`・`comparison.md`）とテストの更新

含まない:
- 利用者の既存の `~/.claude/settings.json`（共通のボリュームの上にあるもの）を devbase が書き換えること（利用者の設定であり、プロジェクトの価値観 Value 2「利用者やツールが足した設定の置き場を用意し、作り直しでも残す」と、人の承認が要る操作 C3「利用者のデータを変える」に当たるため。案内に留める）
- NDF のラッパーの側の変更（devbasex/ai-plugins の管理で、このリポジトリの外のため）
- zsh（base に zsh が入っておらず、`shellrc-dir.md` も対象外としているため）
- 非対話の処理（`bash -c`・スクリプト）での起動定義（今も読まれず、この不具合と関係しないため）
- 動いているコンテナへの反映（base の建て直しとコンテナの作り直しで反映する。人の承認が要る操作 P3「実際の利用者の環境で `devbase up` を実行する」に当たるため、この変更では行わない）

## 前提

- 前提 1: 置き場所の読み込み器は今の形（起動定義の後に読む）のまま使える。読む順は変えずに解ける（変えると `shellrc-dir.md` の外への約束が変わる）
- 前提 2: `claude` の確認プロンプトを省く同じ働きは、Claude Code の設定 `permissions.defaultMode: "bypassPermissions"` で得られる。この設定で起動したときに 1 度だけ出る警告の画面（確認プロンプトとは別のもの）は `skipDangerousModePermissionPrompt: true` で省ける（報告した利用者の 9 台の環境で動いている設定）

## 受け入れ条件

置き場所の定義が効く:

- [ ] 1. 置き場所に `function claude { echo wrapped; }` を置き、起動定義・読み込み器の順に bash で読む（対話シェルと同じく alias を展開するため `shopt -s expand_aliases` を有効にする）。そのシェルで `type claude` の 1 行目が `claude is a function` になり、`claude` を打つと `wrapped` が出る
- [ ] 2. 置き場所に POSIX の形 `claude() { echo posix; }` を置いて同じく読むと、標準エラーに何も出ず、`claude` を打つと `posix` が出る
- [ ] 3. 条件 1・2 が `claudb`・`gemini`・`codex`・`kiro`・`agy` の名前でも成り立つ
- [ ] 4. 置き場所に `alias claude='echo relayed'` を置いたとき、今と同じく置き場所の alias が残る（退行しない）
      今の `main` でも成り立つ: `tests/containers/test_shellrc_dir.py` の置き場所の `alias claude` が残るテストが `main` で通る
- [ ] 5. 置き場所の `unalias claude 2>/dev/null || true`（利用者の今の回避）を読んでも、標準エラーに何も出ず、読み込み器の直後の終了状態が 0 になる

置き場所に何も置かない利用者の振る舞い:

- [ ] 6. `claudb`・`gemini`・`codex`・`kiro`・`agy` は、今と同じ実体（`PATH` 上の CLI）を、同じ固定オプションと、コマンドの前に付ける同じ環境変数（`claudb` の `CLAUDE_CODE_USE_BEDROCK=1`・`AWS_REGION=us-west-2`）で起動し、渡した引数を後ろへその順で渡す（退行しない）
      今の `main` でも成り立つ: `tests/containers/test_ai_cli_aliases.py` が `main` で通る
- [ ] 7. `claude` を打ったときに付くオプションが、設計の決定の記録（`claude` の定義を残すか廃止するか）のとおりになり、テストで固定されている
- [ ] 8. 条件 7 で今の振る舞い（`--dangerously-skip-permissions` が付く）が変わるときは、CHANGELOG の `[Unreleased]` と利用者向け文書に、変わること・確認プロンプトを省き続けるために `~/.claude/settings.json` へ書く値・書き方が載る
- [ ] 9. `command <名前>` で素の CLI を起動できる（今と同じ。文書の「素の CLI を使いたいときは `command` を前置」が成り立ち続ける）

壊してはいけないこと:

- [ ] 10. devbase は利用者の既存の `~/.claude/settings.json` を書き換えない（entrypoint・イメージのどちらからも）
- [ ] 11. `claudb` と `kiro` の名前に登録したシェルの補完（`complete -p claudb kiro` が返す登録）が今と同じく効く
- [ ] 12. 起動定義のファイルが ShellCheck（CI の `Run ShellCheck on containers/base/`）を通り、認証方式を選ぶ環境変数（`GOOGLE_GENAI_USE_VERTEXAI`）を設定しない（退行しない）

文書:

- [ ] 13. `ai-cli-alias-loading.md`・`shellrc-dir.md`・`container-operations.md`・`comparison.md` が、変えた後の定義の形・置き場所の定義との優先の関係・外し方を正しく書いている

## 非機能の条件

| 大項目 | 条件 |
| --- | --- |
| 移行性 | 反映は base の建て直しとコンテナの作り直しで行い、devbase の側で移行の処理を持たない。利用者が置いた `unalias` の回避は、そのまま置いていても誤りを出さない（条件 5）。切り戻しはコミットの revert と base の建て直しで足りる |
| 性能・拡張性 | 対話シェルの起動で外部コマンドもサブシェルも足さない（起動定義はシェルの組み込みだけで書く） |

## 影響

| 対象 | 影響 |
| --- | --- |
| 公開インタフェース | 対話シェルの `claude` などのコマンドの名前は変わらない。`claude` の既定のオプションは、設計の決定 2（`claude` の起動定義の廃止。設計の推奨の案で、設計承認ゲートで決める）を承認すると変わり、退けると今と同じく `--dangerously-skip-permissions` が付く。廃止した場合、設定を書いていない利用者の `claude` で確認プロンプトが出るようになる（条件 7・8）。置き場所に置いた関数が効くようになる |
| 直す前の影響 | これまで（直す前）は、NDF などのラッパーを使う利用者の `claude` が中継を通らなかった。回避は置き場所の `unalias claude` だった |
| データ | 無い。利用者の設定ファイルを書き換えない |
| 既存の振る舞い | 置き場所に置いたものごとに、下の表のとおり変わる |

下の表の「決定 N」は、設計書（[issue-561-design.md](design.md)）の「決定の記録」の番号である。設計承認ゲートで承認されるまでは案である。

| 置き場所に置いたもの | 名前 | 変えた後の振る舞い |
| --- | --- | --- |
| 同じ名前の関数 | 6 つすべて | その関数が呼ばれるようになる |
| 今の回避 `unalias claude 2>/dev/null \|\| true` | `claude` | 置いたままでも誤りは出ない（条件 5）。`claude` の定義を廃止する場合（決定 2）は、回避が要らなくなる |
| 今の回避 `unalias claude 2>/dev/null \|\| true` | `claude`（決定 2 を退けて `claude` を関数で残す場合） | これまでと同じく、`--dangerously-skip-permissions` の付かない素の `claude` を使い続けられる。`unalias` は関数を外さないが、devbase の起動定義が置き場所のファイルを調べ、`unalias claude` を見つけたら `claude` の関数を定義しないためである（決定 6。`claude` を関数で残す場合は `claude` も調べる） |
| 同じ名前の alias（例 `alias gemini='gemini --model x'`） | `gemini` など 5 つの名前 | alias を展開した後の名前が、devbase が定義する同じ名前の関数を呼ぶ。そのため、これまで付かなかった固定オプションが付くようになる（決定 1「5 つの起動定義を alias から関数に変える」の代償）。条件 4 が確かめるのは置き場所の `claude` の alias が残ることで、この変化は条件 4 の退行として扱わない |
| 同じ名前の alias（例 `alias claude='claude --model x'`） | `claude`（決定 2 を退けて `claude` を関数で残す場合） | 5 つの名前と同じく、alias を展開した後に devbase の `claude` の関数が使われ、`--dangerously-skip-permissions` が新たに付く。`alias claude='echo relayed'` のように別のコマンドへ展開する alias は、今と同じく効く（条件 4） |
| `unalias gemini` など | 5 つの名前 | これまでと同じく、固定オプションの付かない CLI を使い続けられる。devbase の起動定義が、関数を定義する前に置き場所のファイルを調べ、`unalias` で挙がった名前には関数を定義しないためである（決定 6）。ただし、標準エラーを捨てずに `unalias gemini` と書いた場合は、外す alias も関数も無いので、シェルを開くたびに `not found` が出る（行を消すか `2>/dev/null \|\| true` を付ければ出ない） |
| これから起動定義を外したい | 5 つの名前 | 置き場所のファイルに、`unset -f <名前>` を書くか、同じ名前の関数を定義する。この書き方を変更履歴と利用者向けの案内に載せる |
| これから起動定義を外したい | `claude`（決定 2 を退けて `claude` を関数で残す場合） | 5 つの名前と同じく、置き場所のファイルに、`unset -f claude` を書くか、同じ名前の関数を定義する |

## ドメインイベント

| # | イベント | 引き金 | 失敗したとき | 順序の前提 |
| --- | --- | --- | --- | --- |
| E1 | 対話シェルが AI CLI の起動定義を読んだ | `devbase login`・tmux の窓・VS Code の端末が `~/.bashrc` を読む | ファイルが読めなければ bash が誤りを出し、定義が無いまま続く | — |
| E2 | 対話シェルが置き場所のファイルを読んだ | `~/.bashrc` の次の行 | 構文の誤りは標準エラーに出て次のファイルへ進む | E1 |
| E3 | 利用者が AI CLI の名前を打った | 利用者の入力 | 実体が無ければ `command not found` | E1・E2 |

## 検証手段

| 項目 | 手段 |
| --- | --- |
| テスト | `env -u DEVBASE_ROOT uv run --locked pytest tests/containers/test_ai_cli_aliases.py tests/containers/test_shellrc_dir.py tests/containers/test_base_shellcheck_ci.py -q`、全体は `env -u DEVBASE_ROOT uv run --locked pytest tests/ -q` |
| 静的解析・型検査 | `uvx ruff check --select=E9,F63,F7,F82 lib`、`python3 .github/scripts/proper_term_check.py`、CI の ShellCheck |
| 手動確認 | リリース後、利用者が base を建て直して作り直したコンテナで、`~/.shellrc.d/ndf.sh` がある状態の `type claude` が `claude is a function` になることを見る（`devbase up` を伴うため、P3 の承認の後に、承認した人が自分の環境で行う） |

## リリース後の確認の計画

| 条件 | 確認に使う devbase のバージョン | 確かめる時点 |
| --- | --- | --- |
| 1. 置き場所の `claude` 関数が作り直したコンテナで呼ばれる | この変更を含めてリリースしたバージョン | このリリースの後 |

## 前提とする取り決め

| 項目 | 参照先 / 決めたこと |
| --- | --- |
| プロジェクト構造 | `AGENTS.md` の「このリポジトリ」。イメージに入るファイルは `containers/base/`、確定仕様は `docs/specifications/` |
| テスト戦略 | Docker を起動せず、起動定義と読み込み器を bash で source して振る舞いを固定する（`tests/containers/test_ai_cli_aliases.py`・`test_shellrc_dir.py` と同じ方式） |

## 境界

| 区分 | 内容 |
| --- | --- |
| 常に行う | `AGENTS.md` の「検査」の 3 つ、CHANGELOG の `[Unreleased]` |
| 確認してから行う | `claude` の既定のオプションを変えること（設計承認ゲートで、設計を承認する人が決める） |
| 行わない | 利用者の `~/.claude/settings.json` を書き換える、`devbase up` を打つ（P3）、base に入れる道具や版を変える（P1） |

## 未決

| 項目 | 誰が決めるか | 期限 |
| --- | --- | --- |
| `claude` の定義を残すか（関数にする）・廃止するか | 設計を承認する人（設計承認ゲート。推奨は設計の決定の記録に書く） | 設計承認ゲート |

## 起票者の推定

| # | 条件 | 推した出所 | この要求での扱い |
| --- | --- | --- | --- |
| S1 | 少なくとも、alias を使わないことを設定（env など）で選べる | Issue の「期待した動作」 | 採らない。置き場所の定義が起動定義に勝てば、外すための環境変数は要らない。外せることは目的の 2 つ目で扱う |
| S2 | 直し方は env で外す・既存の定義があれば定義しない・関数にするのいずれか | Issue の「直し方の案」 | 設計が利用者の補足（alias の廃止）と並べて比べる |
| S3 | `claudb`・`codex`・`gemini`・`kiro`・`agy` にも同じ問題がある | Issue の「直し方の案」の末尾 | 受け入れ条件 3・6（5 つの名前でも同じ不具合が起きる仕組みであることを、事象の確認と同じ方法で確かめた） |

## リクエスト（原文）

<details>
<summary>Issue #561 の本文</summary>

> ## 概要
>
> `/etc/devbase/ai-cli-aliases.sh` が `alias claude='claude --dangerously-skip-permissions'` を定義している。bash は関数より先に alias を展開するので、利用者やツールが `~/.shellrc.d/*.sh` で定義した `claude` 関数が効かない。利用者側で alias を外す・差し替える方法が用意されていない。
>
> 実際に当たった例: Claude Code のプラグイン（NDF）のラッパーは、`~/.shellrc.d/ndf.sh` に `claude` 関数（`ndf relay run` を通して起動する）を置く。alias が残っていると、端末で打つ `claude` はこの関数を通らず、本物の claude を直接起動する。
>
> ## 再現手順
>
> 1. 開発コンテナの対話シェルで、`~/.shellrc.d/x.sh` に `function claude { echo wrapped; }` を置く
> 2. 新しい対話シェルを開き、`type claude` を打つ
>
> ## 期待した動作
>
> `claude is a function` になる。少なくとも、alias を使わないことを設定（env など）で選べる。
>
> ## 実際の動作
>
> `claude is aliased to 'claude --dangerously-skip-permissions'` になり、関数は呼ばれない。
>
> （中略: `bash -ixc true` で見た読み込みの順、利用者の回避 `unalias claude 2>/dev/null || true`、回避すると `--dangerously-skip-permissions` も自動では付かなくなること）
>
> ## 直し方の案
>
> いずれか（組み合わせも可）:
>
> 1. 環境変数（例 `DEVBASE_AI_CLI_ALIASES=0`、または CLI ごとに外す指定）で、`ai-cli-aliases.sh` の alias を定義しないようにする
> 2. 同名の関数か alias が既にあれば定義しない（`declare -F claude`・`alias claude` で確かめる）。ただし `~/.shellrc.d` は後から読まれるので、効かせるには読み込みの順を入れ替える必要がある
> 3. alias をやめて、`command claude --dangerously-skip-permissions "$@"` を呼ぶ関数にする。`~/.shellrc.d` で同名の関数を定義すれば上書きできる（後に定義した関数が勝つ）
>
> `claudb`・`codex`・`gemini`・`kiro`・`agy` にも同じ問題がある。

</details>

（書き手: 起票者、日付: 2026-12-06）

> そもそも、claude の alias 自体不要になっているかもしれません

（書き手: 報告した利用者。AI へ作業を頼んだ指示の中で引用されていた発言。日付: 2026-12-07）
