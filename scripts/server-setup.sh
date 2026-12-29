#!/usr/bin/env bash
# 空の Ubuntu（24.04・x86_64）に、このアプリを動かすのに必要なものを入れる。何度実行しても安全。
#
#   sudo bash server-setup.sh --user ubuntu --ssh-from 203.0.113.10
#
#   --user      アプリを動かす利用者（すでにある利用者。鍵でログインできること）
#   --ssh-from  SSH（22）を許す IP。省くと 22 はどこからでも届く（事業者側のファイアウォールで絞る）
#   --no-firewall  サーバーの中のファイアウォール（ufw）に触らない（事業者側だけで絞るとき）
#
# やること：Docker・ファイアウォール（80・443・22）・SSH は鍵だけ・自動セキュリティ更新・スワップ・置き場。
# 鍵や .env には触らない。勝手な再起動もしない。
set -euo pipefail

APP_DIR=/opt/rehearsal
SWAP_FILE=/swapfile
SWAP_SIZE=2G
APP_USER=""
SSH_FROM=""
NO_FIREWALL=""

while [ $# -gt 0 ]; do
  case "$1" in
    --user) APP_USER="${2:?--user の値がありません}"; shift 2 ;;
    --ssh-from) SSH_FROM="${2:?--ssh-from の値がありません}"; shift 2 ;;
    --no-firewall) NO_FIREWALL=1; shift ;;
    *) echo "知らない指定です：$1" >&2; exit 2 ;;
  esac
done

say() { printf '\n== %s\n' "$1"; }
fail() { echo "失敗：$1" >&2; exit 1; }

# 中身が違うときだけ書く（標準入力 → ファイル）。変えたら 0、同じなら 1
write_if_changed() {
  local tmp
  tmp="$(mktemp)"
  cat >"$tmp"
  if [ -f "$1" ] && cmp -s "$tmp" "$1"; then rm -f "$tmp"; return 1; fi
  install -m 0644 "$tmp" "$1"
  rm -f "$tmp"
}

[ "$(id -u)" = 0 ] || fail "sudo を付けて実行してください"
# shellcheck source=/dev/null
. /etc/os-release
[ "$ID" = ubuntu ] || fail "Ubuntu で実行してください"
[ "$(uname -m)" = x86_64 ] || fail "x86_64 のサーバーで実行してください"
[ -n "$APP_USER" ] || fail "--user を指定してください"
[ -z "$NO_FIREWALL" ] || [ -z "$SSH_FROM" ] || fail "--no-firewall と --ssh-from は一緒に使えません"
USER_HOME="$(getent passwd "$APP_USER" | cut -d: -f6)" || fail "利用者 $APP_USER がいません"
export DEBIAN_FRONTEND=noninteractive

say "基本の道具"
apt-get update -q
apt-get install -y -q ca-certificates curl make python3 ufw unattended-upgrades

say "Docker"
if ! docker compose version >/dev/null 2>&1; then
  install -m 0755 -d /etc/apt/keyrings
  curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
  chmod a+r /etc/apt/keyrings/docker.asc
  echo "deb [arch=amd64 signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu $VERSION_CODENAME stable" \
    >/etc/apt/sources.list.d/docker.list
  apt-get update -q
  apt-get install -y -q docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
fi
systemctl enable --now docker
usermod -aG docker "$APP_USER"
docker compose version

say "自動セキュリティ更新（再起動は自動でしない）"
write_if_changed /etc/apt/apt.conf.d/20auto-upgrades <<'CONF' || true
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
CONF
systemctl enable --now unattended-upgrades

say "SSH は鍵だけ"
if [ -s "$USER_HOME/.ssh/authorized_keys" ]; then
  # 名前の順で先に読まれたものが勝つので 00- にする
  if write_if_changed /etc/ssh/sshd_config.d/00-rehearsal.conf <<'CONF'
PasswordAuthentication no
KbdInteractiveAuthentication no
PermitRootLogin prohibit-password
CONF
  then
    mkdir -p /run/sshd
    if ! sshd -t; then
      rm -f /etc/ssh/sshd_config.d/00-rehearsal.conf
      fail "SSH の設定が正しくないので、元に戻しました"
    fi
    systemctl reload ssh 2>/dev/null || systemctl restart ssh
  fi
else
  # 鍵が無いまま切り替えると、誰も入れなくなる
  echo "注意：$APP_USER の公開鍵が登録されていないので、SSH の設定は変えていません" >&2
fi

say "ファイアウォール"
if [ -n "$NO_FIREWALL" ]; then
  echo "サーバーの中のファイアウォールには触りません。事業者側で 80・443・22 だけを許可してください"
else
  ufw default deny incoming
  ufw default allow outgoing
  ufw allow 80/tcp
  ufw allow 443/tcp
  if [ -n "$SSH_FROM" ]; then
    ufw allow from "$SSH_FROM" to any port 22 proto tcp
    ufw delete allow 22/tcp >/dev/null 2>&1 || true
  else
    ufw allow 22/tcp
    echo "注意：22 はどこからでも届きます。事業者側のファイアウォールで自分の IP だけに絞ってください" >&2
  fi
  ufw --force enable
  ufw status
fi

say "スワップ（ビルドのときのメモリ不足よけ）"
if [ -z "$(swapon --show --noheadings)" ]; then
  if [ ! -f "$SWAP_FILE" ]; then
    fallocate -l "$SWAP_SIZE" "$SWAP_FILE"
    chmod 600 "$SWAP_FILE"
    mkswap "$SWAP_FILE"
  fi
  swapon "$SWAP_FILE"
  grep -q "^$SWAP_FILE " /etc/fstab || echo "$SWAP_FILE none swap sw 0 0" >>/etc/fstab
fi

say "アプリの置き場 $APP_DIR"
install -d -m 0755 -o "$APP_USER" -g "$(id -gn "$APP_USER")" "$APP_DIR"

say "終わり。docker を使うため、いちどログアウトして入り直してください"
