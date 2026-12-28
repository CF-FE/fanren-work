#!/bin/zsh -f
# One-time installation, from the trusted checkout on the visual Mac.
set -eu
set -o pipefail
export PATH=/usr/bin:/bin:/usr/sbin:/sbin
umask 077
repo=${0:A:h:h:h}
dst='/Library/Application Support/FanrenVisual'
label=com.cf-fe.fanren-visual
plist=/Library/LaunchDaemons/$label.plist
account=_fanrenvisual
if [[ $EUID != 0 ]]; then
  exec sudo /bin/zsh -f "${0:A}"
fi
owner=$(stat -f '%Su' /dev/console)
[[ "$owner" != root && "$owner" != loginwindow && "$owner" == ${SUDO_USER:-$owner} ]]
home=/Users/$owner
runtime="$home/.local/share/uv/python/cpython-3.11.15-macos-aarch64-none"
pil="$home/.venvs/fanren-skills/lib/python3.11/site-packages/PIL"
guard="$home/.config/authorization-guard"
platform="$repo/../multica-platform"
platform_git() {
  sudo -H -u "$owner" /usr/bin/git --no-replace-objects -C "$platform" "$@"
}
origin=$(platform_git remote get-url origin)
case "$origin" in
  git@github.com:CF-FE/multica-platform.git|https://github.com/CF-FE/multica-platform.git) ;;
  *) print -u2 'Unexpected platform repository'; exit 1 ;;
esac
cards_rev=$(platform_git rev-parse --verify 'refs/remotes/origin/main^{commit}')
[[ "$(platform_git ls-remote --exit-code origin refs/heads/main | cut -f1)" == "$cards_rev" ]]
client_repo="$repo/../workflow-by-multica"
client_rev=3d42f2682020329f6ae1bbda6ac3afdf026c8063
pin=29c3a7d4b4e325f05b7154b05c7c1ce1aed7aedc79b43e67705b24a10366c853
# Read the original audited client as the console user, never from mutable HEAD.
stage=$(mktemp -d /private/tmp/fanren-visual-guard.XXXXXXXX)
client="$stage/guard_writer.py"
cards="$stage/cards.json"
trap '/bin/rm -f "$client" "$cards"; /bin/rmdir "$stage"' EXIT
platform_git cat-file blob "${cards_rev}:deployment/fanren-visual/cards.json" > "$cards"
[[ -s "$cards" ]]
sudo -H -u "$owner" /usr/bin/git -C "$client_repo" cat-file blob "${client_rev}:authorization/guard_writer.py" > "$client"
[[ $(shasum -a 256 "$client" | cut -d' ' -f1) == "$pin" ]]
[[ -x "$runtime/bin/python3.11" && -d "$pil" && -s "$guard/cert.pem" && -s "$guard/endpoint.json" ]]
if [[ -e "$dst" || -L "$dst" || -e "$plist" || -L "$plist" ]] || id -u "$account" >/dev/null 2>&1; then
  print -u2 'Existing installation or account, inspect before continuing'
  exit 1
fi
ids=$(dscl . -list /Users UniqueID | awk '{print $2}')
[[ -n "$ids" ]]
for number in {399..350}; do
  if ! grep -qx "$number" <<< "$ids" && ! id -u "$number" >/dev/null 2>&1; then
    chosen=$number
    break
  fi
done
: ${chosen:?No free service uid}
install -d -o root -g wheel -m 755 "$dst"
install -d -o root -g wheel -m 755 "$dst/bin"
cp -R "$runtime" "$dst/python"
cp -R "$pil" "$dst/bin/PIL"
chown -RP root:wheel "$dst/python" "$dst/bin"
chmod -RP go-w,a+rX "$dst/python" "$dst/bin"
install -o root -g wheel -m 644 "$cards" "$dst/cards.json"
install -m 644 "$client" "$dst/bin/guard_writer.py"
install -m 644 "$guard"/{cert.pem,endpoint.json} \
  "$repo/skills/fanren-visual/scripts"/{visual_ai,visual_writer,image_transport}.py "$dst/bin/"
[[ $(shasum -a 256 "$dst/bin/guard_writer.py" | cut -d' ' -f1) == "$pin" ]]
user=/Users/$account
dscl . -create "$user"
dscl . -create "$user" UniqueID "$chosen"
dscl . -create "$user" PrimaryGroupID 20
dscl . -create "$user" NFSHomeDirectory /var/empty
dscl . -create "$user" UserShell /usr/bin/false
dscl . -create "$user" IsHidden 1
[[ $(id -u "$account") == "$chosen" ]]
install -d -o "$account" -g staff -m 750 "$dst/run"
install -d -o "$account" -g staff -m 700 "$dst/receipts"
# Do not print, expose in argv, or hand the credential to the Run.
sudo -H -u "$owner" ssh -o BatchMode=yes -o ConnectTimeout=8 tencent sudo -n cat /etc/fanren-visual/openai.key > "$dst/openai.key"
[[ -s "$dst/openai.key" ]]
chmod 400 "$dst/openai.key"
chown "$account":wheel "$dst/openai.key"
sudo -u "$account" "$dst/python/bin/python3.11" -I -S -B -c 'import sys; sys.path.insert(0,sys.argv[1]);import visual_writer as w; import visual_ai; visual_ai.registry(); assert w.png and w.guard and w.STATE.is_dir()' "$dst/bin"
install -m 644 "$repo/deployment/fanren-visual/writer.plist" "$plist"
launchctl bootstrap system "$plist"
for n in {1..20}; do
  if [[ -S "$dst/run/writer.sock" && ! -e "$dst/enabled" ]]; then
    print 'Writer installed. Image generation disabled.'
    exit 0
  fi
  sleep 0.5
done
print -u2 'Service socket unavailable'
exit 1
