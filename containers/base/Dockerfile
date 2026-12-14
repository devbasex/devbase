# ==================================
# devbase-base: 共通基盤イメージ
# Ubuntu 26.04 LTS (resolute) + 共通ツール群
# ==================================
# 26.04 は 2026-04 リリースの最新 LTS (サポート 2031-04 まで)。
# 24.04 (noble) からの主な差分は system python が 3.12 -> 3.14 になること。
# 3.12/3.13 は既定リポジトリに無いため、必要なら `uv python install 3.12` を使う。
FROM ubuntu:26.04

ENV DEBIAN_FRONTEND=noninteractive

# 文書の除外 (#400)。Ubuntu の excludes より後に読まれ、copyright を残して changelog・info・man・
# Node.js のヘッダを展開しない。最初の apt-get install より前に置き、派生イメージにも効かせる
COPY --chmod=0644 dpkg-excludes /etc/dpkg/dpkg.cfg.d/excludes-devbase

# APT パッケージ + Node.js + ロケール（1レイヤーにまとめる）
RUN --mount=type=cache,target=/var/cache/apt,sharing=locked \
    --mount=type=cache,target=/var/lib/apt,sharing=locked \
    set -eux; \
    apt-get update; \
    apt-get install -y --no-install-recommends \
    locales git wget vim sudo nano jq make unzip tmux \
    openssh-client \
    curl ca-certificates gnupg lsb-release \
    libnss3 libxrandr2 libxss1 \
    fonts-noto-cjk \
    # fc-match の解決先 (Arial -> Liberation Sans、WenQuanYi Zen Hei・IPAPGothic の名指し) を保つ。
    # Playwright の --with-deps に頼らず明示する。追加の太さの fonts-noto-cjk-extra と
    # Chromium はブラウザの派生イメージ (containers/browser) に置く (#402)
    fonts-liberation fonts-ipafont-gothic fonts-wqy-zenhei \
    # 欧文の metric 互換 (Calibri -> Carlito / Cambria -> Caladea)。
    # 30-metric-aliases.conf が既に対応を持っており、実体が無いと中国語フォントへ落ちる。
    fonts-crosextra-carlito fonts-crosextra-caladea \
    # 文書を扱う軽量の道具 (#160)。PDF を画像にする・調べる、OOXML を壊さずに読み書きする。
    # LibreOffice (展開 372〜459MB) と pip は入れない。Python パッケージは uv / uvx で賄う。
    poppler-utils python3-pil python3-defusedxml python3-lxml \
    # プロセスの一覧と資源の量を読む (NDF のスクリプトがシステムの python3 で import する)。
    python3-psutil \
    # Bash の静的検査 (#249)。bash-language-server は診断を shellcheck に任せており、
    # 無いとエラーも警告も出さずに診断が空になる。
    shellcheck; \
    # ロケール設定
    locale-gen en_US.UTF-8; \
    update-locale LANG=en_US.UTF-8 LC_ALL=en_US.UTF-8; \
    # Docker リポジトリ
    install -m 0755 -d /etc/apt/keyrings; \
    curl -fsSL https://download.docker.com/linux/ubuntu/gpg \
    | gpg --dearmor -o /etc/apt/keyrings/docker.gpg; \
    chmod a+r /etc/apt/keyrings/docker.gpg; \
    echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] https://download.docker.com/linux/ubuntu $(lsb_release -cs) stable" \
    > /etc/apt/sources.list.d/docker.list; \
    # terraform と HashiCorp の取得元は入れない。要るプロジェクトは自分の Dockerfile かフックで入れる (#402)
    # GitHub CLI リポジトリ
    curl -fsSL https://cli.github.com/packages/githubcli-archive-keyring.gpg \
    | dd of=/usr/share/keyrings/githubcli-archive-keyring.gpg; \
    echo "deb [arch=$(dpkg --print-architecture) signed-by=/usr/share/keyrings/githubcli-archive-keyring.gpg] https://cli.github.com/packages stable main" \
    > /etc/apt/sources.list.d/github-cli.list; \
    # NodeSource リポジトリ (Active LTS を追従。バージョン固定しない)
    curl -fsSL https://deb.nodesource.com/setup_lts.x | bash -; \
    # base はブラウザを入れない。Playwright の Chromium とその依存パッケージはブラウザの派生イメージ
    # (containers/browser) が /opt/ms-playwright へ取得する (#402)。システムの Chrome
    # (google-chrome-stable) は入れない (#401)。Ubuntu の chromium-browser は snap スタブで
    # コンテナの中では起動しないため入れない (#220)
    apt-get update; \
    # パッケージインストール
    apt-get install -y --no-install-recommends \
    docker-ce-cli \
    docker-buildx-plugin docker-compose-plugin \
    gh nodejs; \
    # クリーンアップ。/usr/share/doc は copyright とディレクトリを指す symlink
    # (copyright への経路) だけを残す。除外の設定より前から ubuntu:26.04 にある物も消す (#400)
    apt-get clean; \
    find /usr/share/doc -mindepth 1 ! -type d ! -xtype d ! -name copyright -delete; \
    rm -rf /usr/share/info/*; \
    rm -rf /var/lib/apt/lists/* /var/cache/apt/archives/* /tmp/* /var/tmp/*

# ユーザー設定
# npm グローバル領域 (後述の NPM_CONFIG_PREFIX) を sudo なしで更新できるようにするため、
# ユーザーとグループは npm パッケージのインストールより「前」に作っておく。
# こうすると所有者・パーミッションの変更を install と同じ RUN 内で完結でき、
# 数百MBの node_modules がメタデータ変更だけのために新しいレイヤーへ
# 丸ごと複製されるのを避けられる。
ARG USERNAME="ubuntu"
# npm グループの GID は、建て直しても npm のグローバル領域とブラウザの置き場の数値の所有者が
# 変わらないよう固定する。
# 2000 は Ubuntu の system group (<1000) とも既定ユーザー ubuntu (1000) とも衝突しない。
ARG NPM_GID="2000"
RUN set -eux; \
    groupadd -f users; \
    groupadd -f docker; \
    groupadd -g "$NPM_GID" npm; \
    if ! id -u $USERNAME >/dev/null 2>&1; then \
    useradd -m -s /bin/bash $USERNAME; \
    fi; \
    usermod -aG users,docker,npm $USERNAME; \
    echo '%users ALL=(ALL:ALL) NOPASSWD: ALL' > /etc/sudoers.d/users; \
    echo "$USERNAME ALL=(ALL:ALL) NOPASSWD: ALL" > /etc/sudoers.d/$USERNAME; \
    chmod 0440 /etc/sudoers.d/users /etc/sudoers.d/$USERNAME

# npm のグローバル prefix を /usr/local/share/npm-global に置く。
# 既定の /usr/lib/node_modules + /usr/bin は root しか書けず、ubuntu ユーザでの
# `npm i -g`（codex などの自動バージョンアップ）が EACCES で失敗するため。
# 置き場所とパーミッション設計は Dev Containers 標準
# (devcontainers/images の javascript-node) に合わせている。
# ディレクトリは ubuntu:npm 所有 + setgid で作る（下の RUN で実施）。
ENV NPM_CONFIG_PREFIX=/usr/local/share/npm-global
ENV PATH="/usr/local/share/npm-global/bin:${PATH}"

# Playwright のブラウザの置き場。base では空のまま作り、中身 (Chromium) はブラウザの派生
# イメージ (containers/browser) が持つ (#402)。~/.cache の既定の置き場は片付けで消えるため、
# 片付けの対象外の /opt に置く (#220)。ENV にするのは docker exec の非対話の処理と、
# 実行時に取得する道具からも同じ置き場を使うため。
ENV PLAYWRIGHT_BROWSERS_PATH=/opt/ms-playwright

# AWS CLI + gcloud SDK + npm globals（1レイヤーにまとめる）
RUN set -eux; \
    # 所有を $USERNAME:npm、ディレクトリへ setgid を付けて作る。
    # 後から誰が入れてもグループが npm のまま揃う
    # (UID/GID を振り直しても壊れない Dev Containers 方式)。
    install -d -m 2775 -o "$USERNAME" -g npm "$NPM_CONFIG_PREFIX"; \
    # Playwright のブラウザの置き場も同じ形で作る。ブラウザの派生イメージが取得し、
    # playwright-kit などが実行時に別の版を同じ置き場へ取得する (#220, #402)
    install -d -m 2775 -o "$USERNAME" -g npm "$PLAYWRIGHT_BROWSERS_PATH"; \
    # AWS CLI v2
    curl -fsSL "https://awscli.amazonaws.com/awscli-exe-linux-$(uname -m).zip" -o /tmp/awscliv2.zip; \
    unzip -q /tmp/awscliv2.zip -d /tmp; \
    /tmp/aws/install; \
    rm -rf /tmp/awscliv2.zip /tmp/aws; \
    # AWS Session Manager plugin
    case "$(dpkg --print-architecture)" in \
    amd64) ssm_arch="ubuntu_64bit" ;; \
    arm64) ssm_arch="ubuntu_arm64" ;; \
    *) echo "Unsupported architecture for session-manager-plugin: $(dpkg --print-architecture)" && exit 1 ;; \
    esac; \
    curl -fsSL "https://s3.amazonaws.com/session-manager-downloads/plugin/latest/${ssm_arch}/session-manager-plugin.deb" -o /tmp/session-manager-plugin.deb; \
    dpkg -i /tmp/session-manager-plugin.deb; \
    rm -f /tmp/session-manager-plugin.deb; \
    # gcloud SDK
    arch="$(uname -m)"; \
    case "${arch}" in \
    x86_64) gcloud_arch="x86_64" ;; \
    aarch64) gcloud_arch="arm" ;; \
    *) echo "Unsupported architecture: ${arch}" && exit 1 ;; \
    esac; \
    curl -fsSL "https://dl.google.com/dl/cloudsdk/channels/rapid/downloads/google-cloud-cli-linux-${gcloud_arch}.tar.gz" \
    | tar -xzf - -C /opt; \
    /opt/google-cloud-sdk/install.sh --quiet --path-update=true --usage-reporting=false; \
    /opt/google-cloud-sdk/bin/gcloud components remove --quiet \
    alpha beta anthoscli \
    app-engine-java app-engine-python app-engine-python-extras app-engine-go \
    cloud-datastore-emulator pubsub-emulator \
    kubectl kustomize skaffold minikube \
    docker-credential-gcr cloud-run-proxy 2>&1 || true; \
    # npm グローバルパッケージ（umask 0002 で npm グループにも書き込み権を残す）
    umask 0002; \
    npm i -g yarn @playwright/test aws-cdk typescript @google/gemini-cli @openai/codex @googleworkspace/cli; \
    # root が作ったファイルも ubuntu が上書きできるように揃える。
    # install レイヤーと同じ RUN なのでレイヤーの複製は発生しない。
    chown -R "$USERNAME":npm "$NPM_CONFIG_PREFIX"; \
    chmod -R g+rwX "$NPM_CONFIG_PREFIX"; \
    find "$NPM_CONFIG_PREFIX" -type d -exec chmod g+s {} +; \
    # クリーンアップ
    rm -rf /tmp/* /var/tmp/* \
    /root/.npm /root/.cache /root/.config \
    /root/.local/share \
    /opt/google-cloud-sdk/help \
    /opt/google-cloud-sdk/.install \
    /opt/google-cloud-sdk/.git* \
    /opt/google-cloud-sdk/bin/.gsutil \
    /opt/google-cloud-sdk/platform/gsutil/third_party \
    /var/cache/* \
    /var/log/*

ENV PATH="/opt/google-cloud-sdk/bin:${PATH}"

# gitleaks。コミットやファイルに機密が混ざっていないかを調べる。git のフックや AI が呼べるように base に置く。
# 版と CPU ごとの sha256 は ARG にしない。ARG はビルドの引数で検証の基準値ごと変えられる。
# 配布元のリリースは後から差し替えられるので、確かめた sha256 をここに固定し、一致しなければ
# 展開せずにビルドを止める。版を上げるときは版と 2 つの sha256 を一緒に直す。
RUN set -eux; \
    GITLEAKS_VERSION=8.30.1; \
    GITLEAKS_SHA256_AMD64=551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb; \
    GITLEAKS_SHA256_ARM64=e4a487ee7ccd7d3a7f7ec08657610aa3606637dab924210b3aee62570fb4b080; \
    case "$(dpkg --print-architecture)" in \
    amd64) gitleaks_arch="x64"; gitleaks_sha="${GITLEAKS_SHA256_AMD64}" ;; \
    arm64) gitleaks_arch="arm64"; gitleaks_sha="${GITLEAKS_SHA256_ARM64}" ;; \
    *) echo "Unsupported architecture for gitleaks: $(dpkg --print-architecture)"; exit 1 ;; \
    esac; \
    gitleaks_tar="gitleaks_${GITLEAKS_VERSION}_linux_${gitleaks_arch}.tar.gz"; \
    cd /tmp; \
    curl -fsSL "https://github.com/gitleaks/gitleaks/releases/download/v${GITLEAKS_VERSION}/${gitleaks_tar}" -o "${gitleaks_tar}"; \
    echo "${gitleaks_sha}  ${gitleaks_tar}" | sha256sum -c -; \
    tar -xzf "${gitleaks_tar}" --no-same-owner -C /usr/local/bin gitleaks; \
    rm -f "${gitleaks_tar}"; \
    gitleaks version

# OpenBao CLI (bao)。devbase の機密のサーバ backend と同じ 2.6 系に固定する (PLAN54)。
# 起動中のコンテナから自分の機密を読み書きし、管理者は管理スクリプトをここから実行する。
# .deb は systemd ユニットやシステムユーザーを伴うため使わず、tar.gz から bao だけを置く。
# 同じリリースの checksums.txt で検証し、一致しなければ展開せずにビルドを止める。
ARG BAO_VERSION=2.6.2
RUN set -eux; \
    case "$(dpkg --print-architecture)" in \
    amd64) bao_arch="amd64" ;; \
    arm64) bao_arch="arm64" ;; \
    *) echo "Unsupported architecture for bao: $(dpkg --print-architecture)" && exit 1 ;; \
    esac; \
    bao_tar="openbao_${BAO_VERSION}_linux_${bao_arch}.tar.gz"; \
    bao_base="https://github.com/openbao/openbao/releases/download/v${BAO_VERSION}"; \
    cd /tmp; \
    curl -fsSL "${bao_base}/${bao_tar}" -o "${bao_tar}"; \
    curl -fsSL "${bao_base}/checksums.txt" -o bao-checksums.txt; \
    bao_sum="$(grep " ${bao_tar}\$" bao-checksums.txt)"; \
    echo "${bao_sum}" | sha256sum -c -; \
    tar -xzf "${bao_tar}" -C /usr/local/bin bao; \
    rm -f "${bao_tar}" bao-checksums.txt; \
    bao version

# Redmine の CLI (redmine)。NDF の工程と人がコンテナの中でチケットを読み書きする (#566)。
# 版と CPU ごとの sha256 は ARG にしない。ARG はビルドの引数で検証の基準値ごと変えられる。
# 配布元のリリースは後から差し替えられるので、同じリリースの checksums に加えて、承認のときに
# 確かめた sha256 とも照らしてから展開する。版を上げるときは版と 2 つの sha256 を一緒に直す。
# 版はここで固定し、コンテナの中では上げられないので、新しい版を知らせる表示は止める。
ENV REDMINE_NO_UPDATE_CHECK=1
RUN set -eux; \
    REDMINE_CLI_VERSION=2.20.3; \
    REDMINE_CLI_SHA256_AMD64=fff2e601ab37953ce0a3e195b188c157bd83b39e28d80fbd79dd8df6d9ed5c22; \
    REDMINE_CLI_SHA256_ARM64=e026194ca43c506304d8731085461278897460e74c0ae9a0dfcac02ab155d31c; \
    case "$(dpkg --print-architecture)" in \
    amd64) redmine_arch="amd64"; redmine_sha="${REDMINE_CLI_SHA256_AMD64}" ;; \
    arm64) redmine_arch="arm64"; redmine_sha="${REDMINE_CLI_SHA256_ARM64}" ;; \
    *) echo "Unsupported architecture for redmine-cli: $(dpkg --print-architecture)"; exit 1 ;; \
    esac; \
    redmine_tar="redmine-cli-linux-${redmine_arch}.tar.gz"; \
    redmine_base="https://github.com/aarondpn/redmine-cli/releases/download/v${REDMINE_CLI_VERSION}"; \
    cd /tmp; \
    curl -fsSL "${redmine_base}/${redmine_tar}" -o "${redmine_tar}"; \
    curl -fsSL "${redmine_base}/redmine-cli_${REDMINE_CLI_VERSION}_checksums.txt" -o redmine-checksums.txt; \
    redmine_sum="$(grep " ${redmine_tar}\$" redmine-checksums.txt)"; \
    echo "${redmine_sum}" | sha256sum -c -; \
    echo "${redmine_sha}  ${redmine_tar}" | sha256sum -c -; \
    tar -xzf "${redmine_tar}" --no-same-owner -C /usr/local/bin redmine; \
    rm -f "${redmine_tar}" redmine-checksums.txt; \
    redmine --version

# 確認。shellcheck は CI (.github/workflows/ci.yml の SHELLCHECK_VERSION) と同じ版であることも止める (#247)。
# 一致は tests/containers/test_base_dockerfile_shellcheck.py が固定する
RUN gh --version && node --version && npm --version && aws --version && gcloud --version && session-manager-plugin --version && shellcheck --version | grep -Fx "version: 0.11.0"

USER ${USERNAME}
WORKDIR /tmp

# ユーザー用ツール（uv, claude, agy, kiro）
RUN set -eux; \
    # uv for user
    curl -LsSf https://astral.sh/uv/install.sh | sh; \
    # Claude Code CLI
    curl -fsSL https://claude.ai/install.sh | bash; \
    # Antigravity CLI (agy)。~/.local/bin へ単体バイナリを置く方式で、
    # インストーラは SHA512 を検証し linux の amd64 / arm64 どちらでも動く。
    # 併せて .bashrc / .zshrc / .profile へ PATH 行を足すため、下の RUN が入れる
    # 同じ行と重複するが、内容が同一なので実害は無い (--skip-path 相当の口は無い)。
    # パイプ直結だと既定 shell に pipefail が無く curl の失敗を bash の成功が覆い隠すため、
    # 一度ファイルへ落としてから実行し、最後にバイナリの実体を検証する。
    curl -fsSL https://antigravity.google/cli/install.sh -o agy-install.sh; \
    bash agy-install.sh; \
    rm -f agy-install.sh; \
    "$HOME/.local/bin/agy" --version; \
    # Kiro CLI (Linux ZIP method for x86_64 and aarch64)
    ARCH=$(uname -m); \
    if [ "$ARCH" = "x86_64" ] || [ "$ARCH" = "aarch64" ]; then \
    curl --proto '=https' --tlsv1.2 -sSf "https://desktop-release.q.us-east-1.amazonaws.com/latest/kirocli-${ARCH}-linux.zip" -o 'kirocli.zip' && \
    unzip kirocli.zip && \
    KIRO_CLI_SKIP_SETUP=1 ./kirocli/install.sh && \
    rm -rf kirocli.zip kirocli; \
    else \
    echo "Unsupported architecture: $ARCH, skipping Kiro CLI installation"; \
    fi; \
    # クリーンアップ。Node24/npm11 の /tmp/node-compile-cache などが root 所有ファイルを
    # 残すため sudo で削除する (非 root の rm では Permission denied になりビルドが失敗する)。
    # apt の一覧と、/usr/share/doc の copyright でない物も消す (#400)。
    # ブラウザの置き場 ($PLAYWRIGHT_BROWSERS_PATH) は消さない。
    sudo find /usr/share/doc -mindepth 1 ! -type d ! -xtype d ! -name copyright -delete; \
    sudo rm -rf /tmp/* \
    /var/lib/apt/lists/* \
    ~/.cache \
    ~/.npm \
    ~/.config/yarn \
    ~/.local/share/pnpm \
    ~/.claude.json.backup*

# AI CLI の起動定義。~/.bashrc へ直接書かずファイルにしているのは、Docker を
# 起動せずに tests/containers/test_ai_cli_aliases.py で振る舞いを固定するため。
RUN sudo install -d -m 0755 /etc/devbase
COPY --chmod=0644 ai-cli-aliases.sh /etc/devbase/ai-cli-aliases.sh

# 作り直しても残るシェルの設定の読み込み器 (PLAN70)。置き場所の実体はアカウント
# グループのボリュームにあり、entrypoint.sh が ~/.shellrc.d を張る。パスを ENV で
# 示すのは、docker exec の非対話の処理 (Claude Code の Bash など) からも置き場所を
# 見つけられるようにするため。~/.bashrc の export では非対話の処理に届かない。
ENV DEVBASE_SHELLRC_DIR=/home/${USERNAME}/.shellrc.d
COPY --chmod=0644 shellrc-dir.sh /etc/devbase/shellrc-dir.sh

RUN set -eux; \
    echo 'export PATH="$HOME/.local/bin:$PATH"' >> ~/.bashrc; \
    echo '. /etc/devbase/ai-cli-aliases.sh' >> ~/.bashrc; \
    # 起動定義の後に読み、置き場所の定義が devbase の定義より勝つようにする
    echo '. /etc/devbase/shellrc-dir.sh' >> ~/.bashrc; \
    git config --global credential.helper store; \
    # Configure Claude Code hooks
    mkdir -p ~/.claude; \
    echo '{"hooks":{"SessionStart":[{"hooks":[{"type":"command","command":"echo '\''unset AWS_REGION'\'' >> \"$CLAUDE_ENV_FILE\""}]}]}}' > ~/.claude/settings.json;

# tmux の既定設定。素の tmux は履歴 2000 行・マウス無効・フォーカス通知を転送しない
# ため、代替画面へ切り替わったあとの出力履歴に実質手が届かない。/etc/tmux.conf は
# ~/.tmux.conf より先に読まれるので、利用者は個人設定で上書きできる。
COPY --chmod=0644 tmux.conf /etc/tmux.conf

# tmux.conf は update-environment の先頭 ([0]) が DISPLAY である前提で、そこだけを置き換えて
# tmux の中へ DISPLAY を引き継がない (#547)。base の tmux が上がって先頭が変わると、別の変数を
# 黙って落とすため、設定を読まない tmux の既定の [0] が DISPLAY でなければビルドを止める。
RUN set -eu; \
    first="$(env -u TMUX tmux -f /dev/null -S /tmp/devbase-tmux-check start-server \; show -gv 'update-environment[0]')"; \
    rm -f /tmp/devbase-tmux-check; \
    if [ "$first" != DISPLAY ]; then \
        echo "tmux の update-environment の既定の [0] が DISPLAY でない ($first)。tmux.conf の #547 の行を見直す" >&2; \
        exit 1; \
    fi

# tmux セッションの整理コマンド。tmux-first は居座りクライアントを切断して
# 一番若い番号のセッションへ切り替え、tmux-clean は置き去りのセッションを削除する。
# tmux-session は 1 つのセッションを名指しで移る・調べる・落とす (#234)。prefix S の
# 一覧とメニュー (tmux.conf) からも呼ばれる。一覧は tmux-menu でも開く (#270)。
# 背景と使い方は各スクリプト冒頭のコメントと docs/user/environment-variables.md を参照。
COPY --chmod=0755 tmux-first /usr/local/bin/tmux-first
COPY --chmod=0755 tmux-clean /usr/local/bin/tmux-clean
COPY --chmod=0755 tmux-session /usr/local/bin/tmux-session

# 短縮名は alias ではなく symlink で用意する。alias は bash の対話シェルにしか効かず、
# zsh などの他シェルや非対話実行 (docker exec など) では使えないため。
# tmux-go / tmux-peek / tmux-kill / tmux-menu は呼ばれた名前で tmux-session のサブコマンドになる。
RUN sudo ln -sf tmux-first /usr/local/bin/tmux1 \
 && sudo ln -sf tmux-clean /usr/local/bin/tmuxc \
 && sudo ln -sf tmux-session /usr/local/bin/tmux-go \
 && sudo ln -sf tmux-session /usr/local/bin/tmux-peek \
 && sudo ln -sf tmux-session /usr/local/bin/tmux-kill \
 && sudo ln -sf tmux-session /usr/local/bin/tmux-menu

# フォントの既定。素の fontconfig は sans-serif を中国語フェイス (WenQuanYi Zen Hei) へ
# 向けるため、日本語を描くと中国語の字形で写る (#161)。/etc/fonts/local.conf は
# conf.d/51-local.conf 経由で読まれ、これを中国語へ向けている 64 / 65 より「先」になる。
# conf.d/99-*.conf へ置くと <alias><prefer> が効かない。理由と実測は fonts-local.conf の
# 先頭のコメントにある。利用者は ~/.config/fontconfig/fonts.conf (スロット 50) で上書きできる。
COPY --chmod=0644 fonts-local.conf /etc/fonts/local.conf

# フォントのキャッシュを作り直す。上の local.conf の COPY の「後」に置き、利用者の RUN が
# ~/.cache を消した後でもキャッシュが残るよう、ここで /var/cache/fontconfig を作り直して
# コンテナ初回起動時の生成を避ける。ブラウザの派生イメージは足したフォントのために
# 自分でもう一度作り直す (#402)。
RUN sudo fc-cache -f

# entrypoint
COPY --chmod=755 entrypoint.sh /entrypoint.sh

WORKDIR /work
ENTRYPOINT ["/entrypoint.sh"]
