# 用語集: ホストの userns の制限（`host-userns`）

この文書は `docs/glossary/glossary.json` から作る。手で直さない。索引は `docs/glossary.md` にある。

devbase init と devbase userns が扱う、ホストとコンテナが動くカーネルの user namespace の制限（docs/specifications/host-userns.md）

| 語 | 識別子 | 意味 | 廃止した語 | 廃止した識別子 | SSOT |
| --- | --- | --- | --- | --- | --- |
| userns の制限 | — | kernel.apparmor_restrict_unprivileged_userns が 1 で、AppArmor のプロファイルを持たない特権の無いプロセスが user namespace を作れない状態 | — | — | `docs/specifications/host-userns.md` |
| devbase の sysctl の設定ファイル | — | devbase が置く /etc/sysctl.d/60-devbase-userns.conf。1 行目の目印のコメント（# devbase: で始まる）で devbase が置いたものと見分ける | — | — | `docs/specifications/host-userns.md` |
| 設定ファイルの上の値 | — | sysctl.d の読む順（ファイル名の辞書順で最後のものが勝つ）で、起動のときにキーへ入る値 | — | — | `docs/specifications/host-userns.md` |
| コンテナが動くカーネル | — | dockerd が動くカーネル。Linux の native の dockerd ではホストと同じで、macOS や docker context の接続先では別である | — | — | `docs/specifications/host-userns.md` |
