#!/usr/bin/env bash
# Candidate runner based on the verified Wine11/Xvfb solo-practice procedure.
# Requires separately authorized normal network startup and solo practice.
# No imported replay, auth, paid provisioning, package install or upload.
set -euo pipefail
umask 077

fail() { printf '%s\n' "$*" >&2; exit 1; }
disk_guard() {
  test "$(df -Pk "$1" | awk 'NR==2{print $4}')" -ge 1048576
}
if [ "${1:-}" = "--inside" ]; then
  shift
  [ "$#" -eq 0 ] && [ "$0" = /practice_runner.sh ] && [ "${VG_PRACTICE_SANDBOX:-}" = 1 ] || fail "invalid isolated invocation"
  client=/practice_lab/client; runtime=/practice_lab/runtime; prefix=/practice_lab/prefix; home=/practice_lab/home; tools=/practice_lab/x11utils; out=/practice_lab/out
  # This helper is intended ONLY inside the dedicated minimal bwrap sandbox.
  [ ! -e /home/codespace ] && [ ! -e /root/.config ] || fail "private host path visible"
  test -z "$(find "$prefix" "$home" -type f -iname '*.vgr' -print -quit)" || fail "existing replay visible"
  disk_guard "$out" || fail "disk guard"
  printf 'NO_EXISTING_VGR\n' > "$out/isolation"
  bin="$runtime/bin"
  export HOME="$home" WINEPREFIX="$prefix" WINEARCH=wow64
  export PATH="$tools/usr/bin:$bin:$PATH" WINESERVER="$bin/wineserver" WINELOADER="$bin/wine"
  export WINEDLLOVERRIDES='mscoree,mshtml=' WINEDEBUG=+seh,+timestamp
  export SteamAppId=1025580 SteamGameId=1025580 LIBGL_ALWAYS_SOFTWARE=1
  export LD_LIBRARY_PATH="$tools/usr/lib/x86_64-linux-gnu"
  # Harmless local X11 focus and input test, prior to starting the game.
  stdbuf -oL xev -geometry 300x200+10+10 -event mouse -event keyboard > "$out/xev.log" 2>&1 &
  ev=$!
  sleep 2
  xwininfo -root -tree > "$out/xev-tree.txt"
  wid=$(xdotool search --onlyvisible --name 'Event Tester' | tail -1 || true)
  test -n "$wid" || { kill "$ev"; fail "X11 test window missing"; }
  timeout 3 xdotool windowfocus --sync "$wid"
  xdotool mousemove 100 100 mousedown 1; sleep .25; xdotool mouseup 1
  xdotool key a
  sleep 1
  kill "$ev"; wait "$ev" 2>/dev/null || true
  for event in ButtonPress ButtonRelease KeyPress KeyRelease; do
    grep -q "$event event" "$out/xev.log" || fail "missing X11 event: $event"
  done
  echo XTEST_MOUSE_KEY_PASS > "$out/status"
  cd "$client"
  cleanup() { rc=$?; "$WINESERVER" -k >/dev/null 2>&1 || true; echo "RUNNER_EXIT=$rc" >> "$out/status"; }
  trap cleanup EXIT
  trap 'exit 124' TERM INT
  ulimit -f 65536
  wine Vainglory.exe > "$out/wine.log" 2>&1 &
  wp=$!
  printf '%s\n' "$wp" > "$out/wine.pid"
  echo STARTED >> "$out/status"
  start=$(date +%s); seq=0; next=5; last=0
  capture() {
    seq=$((seq+1))
    key=$(printf '%03d' "$seq")
    xwininfo -root -tree > "$out/tree-$key.txt"
    xdotool getwindowfocus > "$out/focus-$key.txt" 2>&1 || true
    xwd -root -silent -out "$out/sample-$key.tmp"
    mv -- "$out/sample-$key.tmp" "$out/sample-$key.xwd"
    printf '%s %s %s\n' "$seq" "$elapsed" "$(date -u +%FT%TZ)" >> "$out/samples.tsv"
    ps -p "$wp" -o pid,stat,etime,rss,comm >> "$out/liveness.log" || true
    next=$((elapsed+15))
  }
  # The coordinate/sequence allowlist mirrors the reviewed state machine.
  # No arbitrary click/keyboard input. The operator must inspect screenshots
  # and run the companion controller; unexpected screens require stop-now.
  while kill -0 "$wp" 2>/dev/null; do
    elapsed=$(($(date +%s)-start))
    if ! disk_guard "$out"; then echo DISK_GUARD >> "$out/status"; break; fi
    if [ "$elapsed" -gt 1200 ]; then echo PRACTICE_LIMIT >> "$out/status"; break; fi
    if [ -e "$out/stop-now" ]; then echo OPERATOR_STOP >> "$out/status"; break; fi
    if [ -f "$out/action" ]; then
      read -r id cmd x y extra < "$out/action" || fail "incomplete action"
      [[ "$id" =~ ^[0-9]+$ ]] || fail "invalid action ID"
      if [ "$id" -gt "$last" ]; then
        [ "$id" -eq "$((last+1))" ] && [ -z "${extra:-}" ] || fail "invalid action sequence"
        case "$id $cmd $x ${y:-}" in
          "1 focus "*)
            [[ "$x" =~ ^0x[0-9a-fA-F]+$ ]] && [ -z "${y:-}" ] || fail "invalid window"
            xwininfo -root -tree > "$out/current-tree.txt"
            grep -Ei "^[[:space:]]*$x \(has no name\): \(\"vainglory.exe\" \"vainglory.exe\"\)[[:space:]]+1282x722" "$out/current-tree.txt" >/dev/null || fail "game window mismatch"
            timeout 3 xdotool windowfocus --sync "$x"
            xdotool getwindowfocus >> "$out/action-focus.log"
            ;;
          "2 click 1120 650"|"3 click 1009 306"|"4 click 641 684"|"5 click 642 69"|\
          "6 click 625 369"|"7 click 1193 486"|"8 click 1193 486"|"9 click 1198 692"|\
          "10 click 79 416"|"11 click 80 418"|"12 click 640 699"|"13 click 640 690"|\
          "14 click 122 690"|"15 click 122 690")
            xdotool mousemove "$x" "$y" mousedown 1; sleep .25; xdotool mouseup 1
            sleep 2
            ;;
          *) fail "rejected action outside solo-practice allowlist";;
        esac
        last=$id
        printf '%s %s %s %s\n' "$id" "$cmd" "$x" "${y:-}" >> "$out/actions.tsv"
        next=0
      fi
    fi
    if [ "$elapsed" -ge "$next" ]; then capture; fi
    sleep 1
  done
  if ! kill -0 "$wp" 2>/dev/null; then
    rc=0; wait "$wp" || rc=$?
    echo "PROCESS_EXIT=$rc" >> "$out/status"
  fi
  echo STOPPED >> "$out/status"
  exit
fi

# All inputs must be explicit owner-approved paths, never the live user profile.
# Runtime is extracted Wine11 directory containing bin/wine; prefix and home
# are disposable lab directories with no saved account or user replay.
[ "$#" -eq 8 ] && [ "$1" = "--approved-solo-practice" ] ||\
  fail "usage: $0 --approved-solo-practice CLIENT RUNTIME PREFIX HOME X11UTILS NEW_OUTPUT ORIGINAL_EXE_SHA256"
shift
client=/practice_lab/client; runtime=/practice_lab/runtime; prefix=/practice_lab/prefix; home=/practice_lab/home; tools=/practice_lab/x11utils; out=/practice_lab/out; expected=$7
[[ "$expected" =~ ^[0-9a-f]{64}$ ]] || fail "explicit original executable SHA256 required"
paths=("$client" "$runtime" "$prefix" "$home" "$tools")
for p in "${paths[@]}"; do
  [[ "$p" = /* ]] && [ "$p" = "$(realpath -e -- "$p")" ] && [ -d "$p" ] || fail "noncanonical input path"
  q=$p
  while [ "$q" != / ]; do
    [ ! -e "$q/.git" ] || fail "private input inside checkout"
    q=$(dirname -- "$q")
  done
done
[[ "$out" = /* ]] && [ "$out" = "$(realpath -m -- "$out")" ] && [ ! -e "$out" ] && [ -d "$(dirname -- "$out")" ] || fail "new canonical output required"
paths+=("$out")
for p in "${paths[@]}"; do
  for q in "${paths[@]}"; do
    [ "$p" = "$q" ] && continue
    case "$p/" in "$q/"*) fail "overlapping mounts";; esac
  done
done
[ "$(printf '%s\n' "${paths[@]}" | sort -u | wc -l)" -eq 6 ] || fail "duplicate mounts"
q=$(dirname -- "$out")
while [ "$q" != / ]; do
  [ ! -e "$q/.git" ] || fail "private output inside checkout"; q=$(dirname -- "$q")
done
[ "$(sha256sum "$client/Vainglory.exe" | cut -d' ' -f1)" = "$expected" ] || fail "original executable hash mismatch"
test -z "$(find "$prefix" "$home" -type f -iname '*.vgr' -print -quit)" || fail "existing replay in lab prefix/home"
test -z "$(find "$client" -type f -iname '*.vgr' -print -quit)" || fail "client directory contains replay"
test -x "$runtime/bin/wine" && test -x "$runtime/bin/wineserver" || fail "missing Wine runtime"
disk_guard "$(dirname -- "$out")" || fail "disk guard"
mkdir -m 700 -- "$out"
exec 9>"$prefix/.practice-harness.lock"
flock -n 9 || fail "lab prefix already in use"
sha256sum "$client/Vainglory.exe" > "$out/original-exe.sha256"
script=$(realpath -- "$0")
mounts=(
  --ro-bind /usr /usr --symlink usr/bin /bin --symlink usr/sbin /sbin
  --symlink usr/lib /lib --symlink usr/lib64 /lib64 --dir /etc
)
for p in ld.so.cache ld.so.conf ld.so.conf.d resolv.conf hosts nsswitch.conf passwd group fonts ssl/certs alternatives localtime machine-id; do
  mounts+=(--ro-bind-try "/etc/$p" "/etc/$p")
done
mounts+=(--ro-bind-try /var/cache/fontconfig /var/cache/fontconfig --ro-bind-try /sys /sys --dev /dev --proc /proc --tmpfs /tmp)
# Only the explicit paths and a read-only script are visible. No host/home,
# workspace source tree, saved replays, auth agent, tokens or external mounts.
mounts+=(--dir /practice_lab --ro-bind "$client" /practice_lab/client --ro-bind "$runtime" /practice_lab/runtime
 --ro-bind "$tools" /practice_lab/x11utils --bind "$prefix" /practice_lab/prefix --bind "$home" /practice_lab/home
 --bind "$out" /practice_lab/out --ro-bind "$script" /practice_runner.sh
 --clearenv --setenv PATH /usr/bin:/bin --setenv HOME /practice_lab/home --setenv VG_PRACTICE_SANDBOX 1 --setenv LANG C.UTF-8
 --setenv USER vg-practice --setenv LOGNAME vg-practice --setenv XDG_RUNTIME_DIR /tmp
 --unshare-all --die-with-parent --share-net)
timeout --kill-after=10 1230 bwrap "${mounts[@]}" -- xvfb-run -a -s '-screen 0 1280x720x24' bash /practice_runner.sh --inside