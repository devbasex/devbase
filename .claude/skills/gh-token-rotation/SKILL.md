---
name: gh-token-rotation
description: GitHub の個人アクセストークン（GH_TOKEN）を新しく発行し、手元の環境変数と devbase のシークレットの値を入れ替える。Use when the GH_TOKEN is about to expire or has to be rotated（GH_TOKEN を入れ替える・トークンの期限切れ・鍵を新しく発行して切り替える）.
---

# GH_TOKEN を入れ替える

GitHub の個人アクセストークン（classic）を新しく発行し、それを読むすべての場所の値を入れ替える。
古いトークンは、すべての場所で新しいトークンが使われていると確かめるまで消さない。

## 守ること

- **トークンの値を画面・ログ・コミット・PR に出さない。** 比べるときは値どうしをシェルの中で比べ、`new` / `old` だけを出す
- **トークンはシークレットの「個人」の場所（`--user`）に置く。** チームの場所に置くと、同じグループを読むほかの人が使える
- コンテナを作り直す（`devbase down` / `devbase up`）のは、利用者の環境での `devbase up`（AGENTS.md の P3）に当たる。利用者の指示を得てから打つ
- 作り直すと、コンテナの中で動いている tmux のセッションや claude は止まる。打つ前に利用者に伝える

## 1. 今の状態を見る

```bash
cd "$DEVBASE_ROOT"
gh auth status 2>&1 | sed -E 's/(Token: ).*/\1<hidden>/'      # どこから読んでいるか・権限
grep -h '^DEVBASE_ACCOUNT_GROUP=' projects/*/env | sort -u     # シークレットのグループの一覧
```

ホストの `gh`（`~/.local/bin/gh`）は、`GH_TOKEN` が無ければ devbase のシークレットから読んで `/usr/bin/gh` へ渡す。
読む順はチームの場所が先、無ければ個人の場所である。

トークンを持ち得る場所は次のとおり。グループごとに `devbase env list --group <グループ>` で名前を見る（値は伏せて出る）。

| 場所 | キー |
| --- | --- |
| 各グループの個人の場所・チームの場所 | `GH_TOKEN`・`GITHUB_PERSONAL_ACCESS_TOKEN` |
| 同上 | `GIT_CREDENTIALS_BASE64`（git の https 認証。base64 を解くと `https://<user>:<token>@github.com` の行がある） |
| ホスト | `~/.git-credentials` の github.com の行 |
| 動いているコンテナ | 作ったときの値を環境変数として持つ |

**`devbase env get --group <g> <キー>`（`--user` なし）は、チームの場所に値が無いと個人の場所の値を返す。**
チームの場所に本当にあるかは `devbase env list --group <g>` の見出しで確かめる。

## 2. 新しいトークンを発行する

GitHub の Settings → Developer settings → Personal access tokens → Tokens (classic) → Generate new token。

| 項目 | 値 |
| --- | --- |
| Note | 用途と発行の年月（例 `for_devbasex_2027-03`）。古いトークンと見分けられる名前にする |
| Expiration | 90 days など。期限を置く |
| Scopes | `repo`・`workflow`・`read:org`・`gist`・`project`。足りない操作が出たら足す |

ブラウザの操作をエージェントに任せるときは、NDF の Skill `chrome-cdp` で利用者の Chrome（ログイン済み）に新しいタブを開いて操作する。
発行した画面からトークンを読み取ったら、その場で `GET https://api.github.com/user` を呼んで 200 と `x-oauth-scopes` を確かめ、
値を出力せずに次の手順へ渡す。

## 3. シークレットの値を入れ替える

新しいトークンを、値を引数に書かずに読み込む（履歴に残さない）。

```bash
cd "$DEVBASE_ROOT"
read -rs NEW                      # 利用者が手で入れるとき。エージェントはプログラムの中の変数から渡す
for g in $(grep -h '^DEVBASE_ACCOUNT_GROUP=' projects/*/env | cut -d= -f2 | sort -u); do
  for k in GH_TOKEN GITHUB_PERSONAL_ACCESS_TOKEN; do
    bin/devbase env set --user --group "$g" "$k=$NEW" >/dev/null
  done
done
```

`GIT_CREDENTIALS_BASE64` は github.com の行だけを替え、ほかのホスト（bitbucket・codecommit など）の行は残す。

```bash
for g in <グループ>...; do
  v=$(bin/devbase env get --user --group "$g" GIT_CREDENTIALS_BASE64 | base64 -d)
  nv=$(printf '%s\n' "$v" | NEW="$NEW" awk '{ if ($0 ~ /^https:\/\/[^:]*:[^@]*@github\.com/) sub(/:[^:@]*@/, ":" ENVIRON["NEW"] "@"); print }' | base64 -w0)
  bin/devbase env set --user --group "$g" "GIT_CREDENTIALS_BASE64=$nv" >/dev/null
done
```

github.com の行のトークンが `gho_` で始まるなら、`gh auth login` で作った別のトークンである。古いトークンを消しても影響しないので替えなくてよい。

ホストの `~/.git-credentials` も同じ形で github.com の行を替える。替える前に複製を取る。

**チームの場所に `GH_TOKEN`・`GITHUB_PERSONAL_ACCESS_TOKEN`・`GIT_CREDENTIALS_BASE64` が残っていたら、** 個人の場所に同じ値があることを確かめてから
`bin/devbase env delete --group <g> <キー>` で消す。

## 4. 確かめる

```bash
gh auth status 2>&1 | sed -E 's/(Token: ).*/\1<hidden>/'   # 権限が新しいトークンのもの
git ls-remote origin HEAD >/dev/null && echo git-ok
```

コンテナは `docker restart` では環境変数が変わらない。`devbase down <名前>` と `devbase up <名前> --no-open` で作り直し、
中で値を比べる。

```bash
NEW=$(bin/devbase env get --user --group <グループ> GH_TOKEN)
docker exec -u ubuntu <コンテナ> printenv GH_TOKEN | { read -r v; [ "$v" = "$NEW" ] && echo new || echo old; }
docker exec -u ubuntu <コンテナ> gh api user -q .login
unset NEW
```

コンテナはプロジェクトの `DEVBASE_ACCOUNT_GROUP` のグループを読む。personal 以外のグループを替え忘れると、作り直しても古い値のままになる。

## 5. 古いトークンを消す

次がすべて済んでから、GitHub の Tokens (classic) の一覧で古いトークンを Delete する。

- すべてのグループの個人の場所の値が新しいトークンである
- ホストの `~/.git-credentials` と、各グループの `GIT_CREDENTIALS_BASE64` の github.com の行が、新しいトークンか `gho_` のトークンである
- 動いているコンテナをすべて作り直し、中で新しいトークンが使われている

## 報告に書くこと

- 新しいトークンの Note・期限・権限（値は書かない）
- 入れ替えた場所（グループと個人・チームの別、キー）と、チームの場所から移した・消したもの
- 作り直したコンテナと、まだ作り直していないコンテナ
- 古いトークンを消したか、消していないなら残っている条件
