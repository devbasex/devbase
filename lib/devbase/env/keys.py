"""環境変数キー名の一元定義"""

# --- API Keys ---
API_KEYS = ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY",
            "CONTEXT7_API_KEY", "PYPI_API_KEY", "NPM_TOKEN")

# --- AWS ---
AWS_CONFIG_BASE64 = "AWS_CONFIG_BASE64"
AWS_PROFILE = "AWS_PROFILE"
AWS_ACCESS_KEY_ID = "AWS_ACCESS_KEY_ID"
AWS_SECRET_ACCESS_KEY = "AWS_SECRET_ACCESS_KEY"
AWS_DEFAULT_REGION = "AWS_DEFAULT_REGION"
AWS_SSO_URL = "AWS_SSO_URL"
AWS_ALL_KEYS = (AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY,
                AWS_PROFILE, AWS_CONFIG_BASE64, AWS_SSO_URL)

# --- ssh の設定 (#552) ---
# Host の区画とスクリプトの tar.gz の base64。コンテナの起動で ssh の設定の層へ復元する
SSH_CONFIG_BASE64 = "SSH_CONFIG_BASE64"

# --- Devin ---
DEVIN_KEYS = ("DEVIN_API_KEY", "DEVIN_API_ORG_WIDE", "DEVIN_ORG_ID",
              "DEVIN_SERVICE_USER", "DEVIN_SERVICE_ADMIN")

# --- Git ---
GIT_USER_NAME = "GIT_USER_NAME"
GIT_USER_EMAIL = "GIT_USER_EMAIL"
GIT_CREDENTIAL_HELPER = "GIT_CREDENTIAL_HELPER"
GIT_CREDENTIALS_BASE64 = "GIT_CREDENTIALS_BASE64"
GITHUB_PERSONAL_ACCESS_TOKEN = "GITHUB_PERSONAL_ACCESS_TOKEN"
GH_TOKEN = "GH_TOKEN"

# --- GCP / Google Cloud ---
GCP_CREDENTIALS_BASE64_PREFIX = "GCP_CREDENTIALS_BASE64__"
GCP_ACTIVE_PROFILE = "GCP_ACTIVE_PROFILE"
GOOGLE_CLOUD_PROJECT = "GOOGLE_CLOUD_PROJECT"
GOOGLE_CLOUD_LOCATION = "GOOGLE_CLOUD_LOCATION"
GOOGLE_APPLICATION_CREDENTIALS = "GOOGLE_APPLICATION_CREDENTIALS"
# 後方互換の単一プロファイル鍵 (GCP_CREDENTIALS_BASE64__<profile> の前身)
GOOGLE_APPLICATION_CREDENTIALS_BASE64 = "GOOGLE_APPLICATION_CREDENTIALS_BASE64"
BIGQUERY_PROJECT = "BIGQUERY_PROJECT"
BIGQUERY_DATASETS = "BIGQUERY_DATASETS"
BIGQUERY_LOCATION = "BIGQUERY_LOCATION"
BIGQUERY_KEY_FILE = "BIGQUERY_KEY_FILE"
# 認証モード (PLAN39): `adc` = ユーザー認証 (ADC) / `key` = サービスアカウント鍵。
# 未設定なら鍵の env の有無で auto 判定する。詳細: lib/devbase/env/gcp_auth.py
GCP_AUTH_MODE = "GCP_AUTH_MODE"


def gcp_credentials_key(profile: str) -> str:
    """プロファイル名からGCPクレデンシャルのキー名を生成する"""
    return f"{GCP_CREDENTIALS_BASE64_PREFIX}{profile}"


# --- Account group (PLAN39: 永続化ボリュームのアカウントグループ分離) ---
# 使用する Google / AWS アカウントの単位。グループごとに devbase_home_<group> を
# 作り、コンテナへ /persistent/group としてマウントする。既定の値は無く、
# プロジェクトの env (projects/<name>/env) での宣言が必須 (#315)。`default` は予約語。
# 手書きする devbase 動作設定で、$DEVBASE_ROOT/env には書けない。
# 機密の置き場 (.env / age / OpenBao) にあっても注入しない (PLAN62: env/runtime.py が
# 合成から外して警告し、`env set` は拒否する)。
# 詳細: docs/user/environment-variables.md
DEVBASE_ACCOUNT_GROUP = "DEVBASE_ACCOUNT_GROUP"


# --- Slack ---
SLACK_KEYS = ("SLACK_BOT_TOKEN", "SLACK_TEAM_ID",
              "SLACK_CHANNEL_ID", "SLACK_USER_MENTION")

# --- Host (コンテナ→ホスト SSH 接続) ---
HOST_SSH_USER = "HOST_SSH_USER"
HOST_SSH_HOST = "HOST_SSH_HOST"  # 任意。default: host.docker.internal

# --- Editor (devbase up 後の自動オープン / PLAN31_3) ---
# DEVBASE_OPEN_EDITOR は env init (collectors/editor.py) で対話設定する (既定 1)。
# 他はプロジェクト env / グローバル .env に手書きする devbase 動作設定。
# 詳細: docs/user/environment-variables.md
DEVBASE_OPEN_EDITOR = "DEVBASE_OPEN_EDITOR"  # 真偽。up 後にエディタを開くか (env init 既定 1)
DEVBASE_EDITOR = "DEVBASE_EDITOR"            # 任意。起動コマンド (既定 code)
DEVBASE_OPEN_INDEX = "DEVBASE_OPEN_INDEX"    # 任意。開く dev インスタンス番号 (既定 1)
# 任意。attach 先 VS Code の window.title テンプレート ({container} を実コンテナ名へ置換)。
# 未設定なら既定テンプレート、0/false/off/空文字で無効。詳細: editor/window_title.py
DEVBASE_WINDOW_TITLE = "DEVBASE_WINDOW_TITLE"
# Remote-SSH 跨ホスト構成 (Windows VS Code → ssh → Mac のコンテナ) 用。
DEVBASE_EDITOR_SSH_HOST = "DEVBASE_EDITOR_SSH_HOST"            # 任意。ssh-remote ホスト名 (例 mac2)。通常は ~/.vscode-server から自動検出
DEVBASE_EDITOR_DOCKER_CONTEXT = "DEVBASE_EDITOR_DOCKER_CONTEXT"  # 任意。ssh 先 docker context (既定: docker context show)
