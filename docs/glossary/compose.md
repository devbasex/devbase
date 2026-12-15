# 用語集: Compose の構成（`compose`）

この文書は `docs/glossary/glossary.json` から作る。手で直さない。索引は `docs/glossary.md` にある。

devbase up が作る compose の生成物とプロファイル（docs/specifications/compose-profiles.md）

| 語 | 識別子 | 意味 | 廃止した語 | 廃止した識別子 | SSOT |
| --- | --- | --- | --- | --- | --- |
| プロファイル | — | Compose の profiles: に書いた名前。付随サービス群をまとめる単位 | — | — | `docs/specifications/compose-profiles.md` |
| 既定のサービス | — | profiles: を持たないサービス。devbase up で起動する | — | — | `docs/specifications/compose-profiles.md` |
| プロファイルのサービス | — | そのプロファイルに属し、既定のサービスに含まれないサービス | — | — | `docs/specifications/compose-profiles.md` |
| 打ち消し用のプロファイル名 | — | __devbase_none__（定数 NO_PROFILE）。devbase が子プロセスの COMPOSE_PROFILES へ入れて利用者の指定を無効にする | — | — | `docs/specifications/compose-profiles.md` |
| 生成物 | — | devbase up がプロジェクト直下に作る .docker-compose.scale.yml | — | — | `docs/specifications/compose-profiles.md` |
| 開発サービス名 | — | get_dev_service_name() が返す名前（DEV_SERVICE_NAME。未設定か空なら dev）。生成物では <開発サービス名>-1..-N へ複製される | — | — | `docs/specifications/compose-profiles.md` |
| dev のインスタンス | — | 生成物の中で、開発サービス名のサービスをコンテナの数だけ複製した <開発サービス名>-1..-N。dev コンテナはこれから起動する | — | — | `docs/specifications/dev-security-opt.md` |
| security_opt の種類 | — | security_opt の 1 項目の、最初の = より前の語（= が無ければ最初の : より前、どちらも無ければ項目そのもの）。seccomp・apparmor・no-new-privileges など | — | — | `docs/specifications/dev-security-opt.md` |
| 状態のボリューム | — | dev のインスタンスごとに作り、/persistent/state に付ける devbase_state_<プロジェクト名>_<index>。作り直しでも残すインスタンスごとの状態（NDF の記録）を置く。名前にプロジェクト名を入れ、別のプロジェクトのコンテナには付けない | — | — | `docs/specifications/instance-state.md` |
| 固定するホスト名 | — | 生成物が dev のインスタンスへ書く hostname。<プロジェクト名>-<ホストの要約>-<開発サービス名>-<index>。ホストの要約は docker の接続先（daemon）の ID の sha256 の先頭 8 桁で、別のホストの dev と重ならない。63 文字を超えるときはプロジェクト名を切り詰めて sha256 の先頭 8 桁を挟み 63 文字にし、それでも収まらないか、daemon の ID を読めないか、network_mode が host などなら書かない | — | — | `docs/specifications/instance-state.md` |
| ホストの要約 | — | 固定するホスト名に入れる 8 桁。docker の接続先（daemon）の ID（docker info の ID）の sha256 の先頭 8 桁。作り直しても変わらず、別のホストの同じリポジトリの dev とホスト名を分ける | — | — | `docs/specifications/instance-state.md` |
