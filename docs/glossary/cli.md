# 用語集: コマンドの入口（`cli`）

この文書は `docs/glossary/glossary.json` から作る。手で直さない。索引は `docs/glossary.md` にある。

bin/devbase の位置引数の解決とビルドの入口（docs/specifications/cli-argument-resolution.md）

| 語 | 識別子 | 意味 | 廃止した語 | 廃止した識別子 | SSOT |
| --- | --- | --- | --- | --- | --- |
| 名前の形 | — | 親ディレクトリの直下の 1 つの名前として受け付ける形。[A-Za-z0-9][A-Za-z0-9._-]* の全体一致 | — | — | `docs/specifications/cli-argument-resolution.md` |
| name 解決 | — | 位置引数を名前として解釈し、projects/<name> へ cd して引数から取り除く処理 | — | — | `docs/specifications/cli-argument-resolution.md` |
| ラッパー | — | bin/devbase（bash 実装の入口。Python 実装のコマンドへ run_python で振り分ける） | — | — | `docs/specifications/cli-argument-resolution.md` |
| ショートカット | — | devbase up のように project を省いたトップレベルの同義語 | — | — | `docs/specifications/cli-argument-resolution.md` |
| 単体ビルド | — | $DEVBASE_ROOT/containers/<image> を devbase-<image>:latest として 1 つだけ作るビルド | — | — | `docs/specifications/cli-argument-resolution.md` |
| プロジェクトとして数える名前 | — | projects/ の直下の名前のうち、同期・一覧・状態・機密の操作がプロジェクトとして扱うもの。空でなく . で始まらない名前（utils/names.py の counts_as_project） | — | — | `docs/specifications/cli-argument-resolution.md` |
| 名前の形の説明 | — | 名前の形を利用者へ説明する文（utils/names.py の NAME_FORM_HINT） | — | — | `docs/specifications/cli-argument-resolution.md` |
| 列挙の正本 | — | [name] と --context を受け付けるサブコマンドの集合を決める唯一の場所。argparse の _create_parser()（トップレベルの build の --context だけはラッパー） | — | — | `docs/specifications/cli-argument-resolution.md` |
| 一致テスト | — | 列挙の正本を走査して得た集合と、写し（ラッパーのリスト・補完・確定仕様の表）を比べ、差があれば写しの場所と差を挙げて落ちるテスト | — | — | `docs/specifications/cli-argument-resolution.md` |
| 写し | — | 列挙の正本から手で写した集合（ラッパーの 2 つのリスト・bash と zsh の補完・確定仕様の 2 つの表） | — | — | `docs/specifications/cli-argument-resolution.md` |
| 補完の例外 | — | 列挙の正本では [name] を取るが、補完がプロジェクト名を出さないと決めたコマンドの道と理由の組。一致テストが一覧として持つ | — | — | `docs/specifications/cli-argument-resolution.md` |
| 補完の実行テスト | — | zsh を起動して補完のファイルを読み込み、行を打って補完が実際に出した候補を期待と比べるテスト。一致テストが内容を読んで比べるのに対し、候補そのものを見る | — | — | `docs/specifications/cli-argument-resolution.md` |
