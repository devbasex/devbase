# 用語集: 機密の置き場（`secret`）

この文書は `docs/glossary/glossary.json` から作る。手で直さない。索引は `docs/glossary.md` にある。

機密の backend・参照・グループ・キャッシュ（docs/specifications/secret-backend.md）

| 語 | 識別子 | 意味 | 廃止した語 | 廃止した識別子 | SSOT |
| --- | --- | --- | --- | --- | --- |
| 参照 | — | 機密の宛先（SecretRef）。適用範囲（global / project）と持ち主（team / user）の組み合わせで 4 種。version: 2 ではグループも持つ | — | — | `docs/specifications/secret-backend.md` |
| アカウントグループ | — | DEVBASE_ACCOUNT_GROUP の値。プロジェクトの env での宣言が必須で、既定の値を持たない。default は予約語。ボリューム devbase_home_<group> の単位でもある | — | — | `docs/specifications/secret-backend.md` |
| グループの宣言 | — | projects/<name>/env に書いた空でない DEVBASE_ACCOUNT_GROUP の行。プロジェクトの所属グループを決める唯一の出所（操作の対象は --group・TUI の選択でも明示できる） | — | — | `docs/specifications/secret-backend.md` |
| グループのボリューム | — | アカウントグループごとの devbase_home_<group>。コンテナの /persistent/group にマウントされる | — | — | `docs/specifications/secret-backend.md` |
| グループを決めるコマンド | — | 宣言か --group からグループを決めないと先へ進めないコマンド。up / scale / 機密のコマンド / snapshot create | — | — | `docs/specifications/secret-backend.md` |
| ボリュームの移行 | — | 旧既定のボリュームの中身を、利用者が指定したグループのボリュームへ写す操作。元を残す | — | — | `docs/specifications/secret-backend.md` |
| 旧既定のボリューム | — | この変更より前に、宣言の無いプロジェクトが使っていた devbase_home_default。移行の元で、スナップショットの系列にも残る | — | — | `docs/specifications/secret-backend.md` |
| レイアウト | — | 置き場のパスの並び（layout）。flat（version: 1）と group（version: 2） | — | — | `docs/specifications/secret-backend.md` |
| 置き場のグループ名 | — | パスに入れる名前。グループ名を group_aliases で読み替えた後の名前 | — | — | `docs/specifications/secret-backend.md` |
| 対象のグループ | — | 1 回の操作が読み書きするグループ | — | — | `docs/specifications/secret-backend.md` |
| チーム単位の機密 | — | チームの全員が同じ値を使う機密 | — | — | `docs/specifications/secret-backend.md` |
| 個人単位の機密 | — | 利用者ごとに値が違う機密 | — | — | `docs/specifications/secret-backend.md` |
| backend | — | 参照に対して機密を読み書きする実装。plaintext / age / openbao。auto は存在による判定 | — | — | `docs/specifications/secret-backend.md` |
| ブートストラップ機密 | — | サーバ backend が接続に使う AppRole の role_id / secret_id。secrets/bootstrap.env.age に置く | — | — | `docs/specifications/secret-backend.md` |
| キャッシュ | — | サーバの内容と一致すると確かめられた機密を、参照ごとに age で暗号化して手元に控えたもの | — | — | `docs/specifications/secret-backend.md` |
| 機密の書き込みの知らせ | — | ファイルの backend へプロジェクトの機密を書くとき、名前が名前の形に合わなければ標準エラーへ出す 1 行 | — | — | `docs/specifications/cli-argument-resolution.md` |
| キーの行 | — | TUI の env の一覧の 1 行。キーと、そのキーがある参照（グループ・持ち主・適用範囲）の組。値の平文を持たない | — | — | `docs/specifications/secret-backend.md` |
| 同期の書き込み先 | — | env sync がキーごとに選ぶ参照。--user なら個人共通、無ければキーが現にある参照（両方なら個人共通、どちらにも無ければ個人共通。個人単位の参照を持たない backend では常にチーム共通） | — | — | `docs/specifications/secret-backend.md` |
| 同期済みハッシュの控え | — | env sync がソースファイルの位置とハッシュを記録する .env.sources[.<g>].yml。キャッシュ（機密の控え）とは別のもの | — | — | `docs/specifications/secret-backend.md` |
| 取り込み | — | ホストの資格情報ファイルから読んだ値を、対象のグループの参照へ書くこと。利用者がキーボードで入れた値を書くことは含まない | — | — | `docs/specifications/secret-backend.md` |
| 取り込みの候補 | — | collector がホストで見つけた、取り込める値のまとまり。GCP は鍵ファイル 1 つ、AWS はプロファイル 1 つ、Git はホストの Git の設定の全体が 1 件 | — | — | `docs/specifications/secret-backend.md` |
| 取り込みの方針 | — | 対象のグループについて、取り込みの候補を「尋ねる」「取り込まない」「取り込む」のどれで扱うか。呼び出し側が決めて collector へ渡す | — | — | `docs/specifications/secret-backend.md` |
| 取り込みを許すグループの設定 | — | 取り込みの方針をグループごとに名指しする端末の設定。$DEVBASE_ROOT/secrets/host-import.yml に置く。名指しの無いグループは「尋ねる」 | — | — | `docs/specifications/secret-backend.md` |
| AWS のプロファイル | — | ~/.aws/config の [default] または [profile <名前>] の節。compose のプロファイルとは別のもの | — | — | `docs/specifications/secret-backend.md` |
| 取り込みの選択 | — | 取り込みの候補のうち、利用者が選んだもの。AWS は選んだプロファイルの名前の並び、GCP は参照に書いたプロファイル。同期済みハッシュの控えに残り、sync はこの範囲だけを入れ直す | — | — | `docs/specifications/secret-backend.md` |
| AWS の丸ごとの取り込み | — | ~/.aws/config と ~/.aws/credentials を切り出さずにそのまま 1 つの tar にして AWS_CONFIG_BASE64 へ書くこと。#314 より前の振る舞い | — | — | `docs/specifications/secret-backend.md` |
| AWS のプロファイルの連なり | — | 選んだ AWS のプロファイルが動くのに要る節。sso_session が指す [sso-session <名前>] と、source_profile が指すプロファイル（たどれる限り） | — | — | `docs/specifications/secret-backend.md` |
| グループ名の例 | — | エラー文・使い方の文言がグループ名の書き方として示す名前。lib/devbase/env/groups.py の定義 1 か所から出す | — | — | `docs/specifications/secret-backend.md` |
| プロファイル名の正規化 | — | GCP の鍵ファイル名の拡張子を除いた部分のうち [A-Za-z0-9_] 以外を _ へ置き換え、GCP のプロファイル名（GCP_CREDENTIALS_BASE64_<名前> の <名前>）にすること | — | — | `docs/specifications/secret-backend.md` |
| ホストの region | — | ホストの ~/.aws/config の、選んだ AWS のプロファイルの節にある region の値。方法 3（Access Key）は [default]、方法 2（SSO Profile）は利用者が入れたプロファイル | — | — | `docs/specifications/secret-backend.md` |
| region の出所 | — | 参照の AWS_DEFAULT_REGION へ書く値をどこから得たか。参照に既にある・ホストの region・利用者の入力・既定の値（ap-northeast-1）の 4 つ | — | — | `docs/specifications/secret-backend.md` |
| 鍵の確認の結果 | — | AWS の方法 3 で、ホストの [default] の鍵を取り込むかを決めた結果。受け入れた・断った・確認しなかった（ホストに鍵が無い）の 3 つ。方針が import なら受け入れた。skip ならホストに鍵があれば断った、無ければ確認しなかったになる | — | — | `docs/specifications/secret-backend.md` |
| 鍵ファイルの発見 | — | ~/gcp-credentials/ の *.json を読み、正規化したプロファイル名から鍵ファイルへの対応を作ること。出力を持たない | — | — | `docs/specifications/secret-backend.md` |
| 利用の形 | — | OpenBao サーバの持ち方の 3 つの区分。個人の形（1 人で 1 台）・チームの形（チームで 1 台、チーム共通と個人の置き場を分ける）・既存のサーバの形（組織が運用するサーバへ接続する） | — | — | `docs/specifications/secret-backend.md` |
| ポリシーの雛形 | — | devbase が前提にする権限を OpenBao のポリシー（HCL）として書いた、docs/user/openbao/policies/ のファイル。管理する人が自分のサーバへ書き込んで使う | — | — | `docs/specifications/secret-backend.md` |
| 試用の構成 | — | docs/user/openbao/compose.yml で開発モードの OpenBao を手元に立て、devbase の接続を試して片付けるまでの最小の構成 | — | — | `docs/specifications/secret-backend.md` |
| 利用者の識別子 | — | secrets/backend.yml の openbao.user。サーバの entity 名と同じ値にし、個人単位の置き場のパスに使う | — | — | `docs/specifications/secret-backend.md` |
| コンテナから見た接続先 | — | dev コンテナへ BAO_ADDR として渡す OpenBao の接続先。openbao.url が http の loopback でローカル扱いのときはホストを host.docker.internal に置き換えた値、それ以外（https を含む）は openbao.url のまま | — | — | `docs/specifications/secret-backend.md` |
| 管理する人 | — | 利用者の OpenBao サーバで、マウント・AppRole・ポリシー・entity を作る人。個人の形では利用者本人 | — | — | `docs/specifications/secret-backend.md` |
| 配布された ssh の設定 | — | SSH_CONFIG_BASE64 から復元され、コンテナの層（/etc/ssh/ssh_config.d と /usr/local/bin）に置かれる Host の区画とスクリプト。共通ボリュームの ~/.ssh には置かない | — | — | `docs/specifications/ssh-config-distribution.md` |
| 固定の AWS 環境 | — | 配る側が ProxyCommand の先頭へ足す AWS_PROFILE・AWS_REGION・AWS_DEFAULT_REGION の指定。コンテナの環境の値に負けないための固定 | — | — | `docs/specifications/ssh-config-distribution.md` |
