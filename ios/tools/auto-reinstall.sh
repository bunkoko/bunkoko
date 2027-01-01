#!/bin/bash
# 無料の Apple ID で入れた「健康管理」は、7日ほどで開けなくなる。
# このスクリプトは、Mac から iPhone へアプリを入れ直す。毎晩 launchd（Mac の決まった時刻に動かす仕組み）が呼ぶ。
#
#   bash ios/tools/auto-reinstall.sh setup    … 毎晩の自動入れ直しを登録して、今すぐ1回入れ直す
#   bash ios/tools/auto-reinstall.sh run      … 1回入れ直す（launchd が呼ぶ。その日にもう済んでいれば何もしない）
#   bash ios/tools/auto-reinstall.sh status   … 登録の状態と、最近の記録を出す
#   bash ios/tools/auto-reinstall.sh remove   … 毎晩の自動入れ直しをやめる
#
# 毎晩 21時・22時・23時・0時に動き、その夜に1回うまくいけば残りは何もしない。
# 入れ直す前に git pull するので、アプリはそのときの最新の中身になる（入れ直してもデータは消えない）。
# Mac がスリープ中なら、起きたときに1回動く。電源が切れていると動かない。

# スクリプトの実行中に git pull でこのファイルが書き換わっても大丈夫なように、全体を関数にして最後に呼ぶ。

# Mac の /bin/bash は古い 3.2。「$変数」のすぐ後ろに日本語を書くと、変数の名前の続きと読まれるので、${変数} と書く。
# 引数がないときの "$@" も set -u で止まるので、${1+"$@"} と書く。
set -u
# launchd から動くときは PATH が短いので、Homebrew（xcodegen）の場所を足す
PATH="/opt/homebrew/bin:/usr/local/bin:${PATH:-/usr/bin:/bin}:/usr/bin:/bin:/usr/sbin:/sbin"
export PATH
# git が合言葉を聞いて止まらないようにする
export GIT_TERMINAL_PROMPT=0
export GIT_SSH_COMMAND="ssh -o BatchMode=yes"

LABEL="com.bunkoko.kenkokanri.auto-reinstall"
HOURS="21 22 23 0"
# この時間内にうまくいっていれば、もう一度は入れ直さない
SKIP_IF_DONE_WITHIN=$((12 * 3600))
# 署名の期限がこれより近ければ、期限を延ばす（Xcode に新しく作らせる）
RENEW_IF_EXPIRES_WITHIN=$((2 * 24 * 3600))
# 最後にうまくいってからこれより長くたっていたら、失敗を Mac の通知で知らせる
WARN_IF_NO_SUCCESS_FOR=$((3 * 24 * 3600))

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SCRIPT="$SCRIPT_DIR/$(basename "${BASH_SOURCE[0]}")"
IOS_DIR="$(dirname "$SCRIPT_DIR")"
REPO_DIR="$(dirname "$IOS_DIR")"

STATE_DIR="$HOME/Library/Application Support/KenkoKanri-auto-reinstall"
DEVICE_FILE="$STATE_DIR/device"
SUCCESS_FILE="$STATE_DIR/last-success"
NOTIFIED_FILE="$STATE_DIR/last-notified"
EXPIRY_FILE="$STATE_DIR/profile-expires"
LOCK_DIR="$STATE_DIR/lock"
BUILD_LOG="$STATE_DIR/last-build.log"
INSTALL_LOG="$STATE_DIR/last-install.log"
OLD_PROFILES_DIR="$STATE_DIR/old-profiles"
DERIVED_DIR="$HOME/Library/Caches/KenkoKanri-auto-reinstall/DerivedData"
APP_PATH="$DERIVED_DIR/Build/Products/Debug-iphoneos/KenkoKanri.app"
LOG_FILE="$HOME/Library/Logs/KenkoKanri-auto-reinstall.log"
LAUNCHD_LOG="$HOME/Library/Logs/KenkoKanri-auto-reinstall.launchd.log"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
# Xcode が署名のためのプロファイルを置く場所（Xcode 16 からは上、それより前は下）
PROFILE_DIRS=(
  "$HOME/Library/Developer/Xcode/UserData/Provisioning Profiles"
  "$HOME/Library/MobileDevice/Provisioning Profiles"
)

log() {
  local line
  line="$(date '+%Y-%m-%d %H:%M:%S') $*"
  printf '%s\n' "$line" >>"$LOG_FILE"
  # ターミナルから動かしたときは、画面にも出す
  if [ -t 1 ]; then printf '%s\n' "$*"; fi
}

now() { date +%s; }

# ファイルに書いた秒（1970年からの秒）を読む。なければ 0
read_epoch() {
  local v=0
  if [ -f "$1" ]; then v="$(tr -cd '0-9' <"$1")"; fi
  printf '%s\n' "${v:-0}"
}

format_epoch() { date -r "$1" '+%m/%d %H:%M'; }

# Mac の通知。同じ日に何度も出さない
notify() {
  local last
  last="$(read_epoch "$NOTIFIED_FILE")"
  if [ $(($(now) - last)) -lt $((20 * 3600)) ]; then return 0; fi
  now >"$NOTIFIED_FILE"
  osascript -e "display notification \"$1\" with title \"健康管理の自動入れ直し\"" >/dev/null 2>&1 || true
}

# 時間を区切ってコマンドを動かす（署名の確認の画面などで止まったままにならないように）
run_with_timeout() {
  local secs="$1" pid watcher rc
  shift
  "$@" &
  pid=$!
  # 1秒ごとに見て、時間を過ぎても終わっていなければ止める（終われば見張りも1秒以内に終わる）
  (
    waited=0
    while kill -0 "$pid" 2>/dev/null; do
      if [ "$waited" -ge "$secs" ]; then
        kill -TERM "$pid" 2>/dev/null
        break
      fi
      sleep 1
      waited=$((waited + 1))
    done
  ) &
  watcher=$!
  wait "$pid"
  rc=$?
  wait "$watcher" 2>/dev/null
  return "$rc"
}

# Mac とペアリングした本物の iPhone を探す（Xcode のシミュレーターは除く）。
# 1行ごとに「識別子<TAB>名前<TAB>つながりの状態<TAB>機種<TAB>つなぎ方（wired はケーブル）」
list_iphones() {
  local json i id type reality platform udid sims name tunnel model transport
  json="$(mktemp -t kenko-devices.XXXXXX)" || return 1
  # シミュレーターの一覧（ここに載っている識別子は除く）
  sims="$(xcrun simctl list devices 2>/dev/null)"
  if ! xcrun devicectl list devices --json-output "$json" >/dev/null 2>&1; then
    rm -f "$json"
    return 1
  fi
  i=0
  while id="$(plutil -extract "result.devices.$i.identifier" raw -o - "$json" 2>/dev/null)"; do
    i=$((i + 1))
    type="$(dev_field "$json" $((i - 1)) hardwareProperties.deviceType)"
    reality="$(dev_field "$json" $((i - 1)) hardwareProperties.reality)"
    platform="$(dev_field "$json" $((i - 1)) hardwareProperties.platform)"
    [ "$type" = "iPhone" ] || continue
    if [ -n "$reality" ] && [ "$reality" != "physical" ]; then continue; fi
    case "$platform" in *[Ss]imulator*) continue ;; esac
    udid="$(dev_field "$json" $((i - 1)) hardwareProperties.udid)"
    case "$sims" in *"$id"* | *"${udid:-no-udid}"*) continue ;; esac
    name="$(dev_field "$json" $((i - 1)) deviceProperties.name)"
    tunnel="$(dev_field "$json" $((i - 1)) connectionProperties.tunnelState)"
    transport="$(dev_field "$json" $((i - 1)) connectionProperties.transportType)"
    model="$(dev_field "$json" $((i - 1)) hardwareProperties.marketingName)"
    if [ -z "$model" ]; then model="$(dev_field "$json" $((i - 1)) hardwareProperties.productType)"; fi
    printf '%s\t%s\t%s\t%s\t%s\n' "$id" "${name:-iPhone}" "${tunnel:-unknown}" "${model:--}" "${transport:--}"
  done
  rm -f "$json"
}

dev_field() { plutil -extract "result.devices.$2.$3" raw -o - "$1" 2>/dev/null; }

# 組み込まれた署名のプロファイルの「期限（秒）<TAB>UUID」
profile_info() {
  local plist expires uuid epoch
  [ -f "$APP_PATH/embedded.mobileprovision" ] || return 1
  plist="$(mktemp -t kenko-profile.XXXXXX)" || return 1
  if ! security cms -D -i "$APP_PATH/embedded.mobileprovision" >"$plist" 2>/dev/null; then
    rm -f "$plist"
    return 1
  fi
  expires="$(plutil -extract ExpirationDate raw -o - "$plist" 2>/dev/null)"
  uuid="$(plutil -extract UUID raw -o - "$plist" 2>/dev/null)"
  rm -f "$plist"
  epoch="$(date -j -u -f '%Y-%m-%dT%H:%M:%SZ' "$expires" +%s 2>/dev/null)" || return 1
  printf '%s\t%s\n' "$epoch" "$uuid"
}

build_app() {
  rm -rf "$APP_PATH"
  log "ビルド中（数分かかる）…"
  if run_with_timeout 2400 xcodebuild build \
    -project "$IOS_DIR/KenkoKanri.xcodeproj" -scheme KenkoKanri -configuration Debug \
    -destination 'generic/platform=iOS' \
    -derivedDataPath "$DERIVED_DIR" \
    -allowProvisioningUpdates >"$BUILD_LOG" 2>&1 && [ -d "$APP_PATH" ]; then
    return 0
  fi
  log "ビルドに失敗した。エラー:"
  grep -E "error:|BUILD FAILED" "$BUILD_LOG" | head -20 | while IFS= read -r l; do log "  $l"; done
  log "（全体: ${BUILD_LOG}）"
  return 1
}

# iPhone に入れる。うまくいかなければ、30秒待ってもう1回だけ試す
install_app() {
  local attempt
  for attempt in 1 2; do
    log "$2 に入れています…"
    if run_with_timeout 900 xcrun devicectl device install app --device "$1" "$APP_PATH" >"$INSTALL_LOG" 2>&1; then
      cat "$INSTALL_LOG" >>"$LOG_FILE"
      return 0
    fi
    cat "$INSTALL_LOG" >>"$LOG_FILE"
    if [ "$attempt" -eq 1 ]; then
      log "入れられなかったので、30秒後にもう1回試す"
      sleep 30
    fi
  done
  return 1
}

cmd_run() {
  local force=0 last device_id device_name line_id line_tunnel tunnel found info expires uuid d f
  if [ "${1:-}" = "--force" ]; then force=1; fi

  mkdir -p "$STATE_DIR" "$(dirname "$LOG_FILE")"
  # 記録が大きくなりすぎたら、古い分を1つだけ残す
  if [ -f "$LOG_FILE" ] && [ "$(wc -c <"$LOG_FILE")" -gt 1000000 ]; then
    mv -f "$LOG_FILE" "$LOG_FILE.old"
  fi

  last="$(read_epoch "$SUCCESS_FILE")"
  if [ "$force" -eq 0 ] && [ $(($(now) - last)) -lt "$SKIP_IF_DONE_WITHIN" ]; then
    return 0
  fi

  # 2つ同時に動かない
  if ! mkdir "$LOCK_DIR" 2>/dev/null; then
    if [ -n "$(find "$LOCK_DIR" -maxdepth 0 -mmin +120 2>/dev/null)" ]; then
      rm -rf "$LOCK_DIR"
      mkdir "$LOCK_DIR" 2>/dev/null || return 0
    else
      log "別の入れ直しが動いているので、今回はやめる"
      return 0
    fi
  fi
  trap 'rm -rf "$LOCK_DIR"' EXIT

  log "---- 入れ直しを始める"

  if [ ! -f "$DEVICE_FILE" ]; then
    log "入れる先の iPhone が決まっていない。先に setup を実行する"
    return 1
  fi
  IFS=$'\t' read -r device_id device_name <"$DEVICE_FILE"

  found=0
  tunnel="unknown"
  while IFS=$'\t' read -r line_id _ line_tunnel _; do
    if [ "$line_id" = "$device_id" ]; then
      found=1
      tunnel="$line_tunnel"
    fi
  done < <(list_iphones)
  if [ "$found" -eq 0 ] || [ "$tunnel" = "unavailable" ]; then
    log "$device_name が見つからない（Mac の近くにない、Wi-Fi が違う、電源が切れている など）。次の回にまた試す"
    if [ $(($(now) - last)) -gt "$WARN_IF_NO_SUCCESS_FOR" ]; then
      notify "何日か入れ直せていません。iPhone を Mac と同じ Wi-Fi につなぐか、ケーブルでつないでください"
    fi
    return 1
  fi

  if git -C "$REPO_DIR" pull --ff-only --quiet >>"$LOG_FILE" 2>&1; then
    log "最新の中身にした（$(git -C "$REPO_DIR" rev-parse --short HEAD)）"
  else
    log "git pull ができなかったので、今ある中身のまま入れ直す（$(git -C "$REPO_DIR" rev-parse --short HEAD)）"
  fi

  if ! (cd "$IOS_DIR" && xcodegen generate --quiet) >>"$LOG_FILE" 2>&1; then
    log "xcodegen に失敗した"
    notify "xcodegen に失敗しました。ターミナルで bash ios/tools/auto-reinstall.sh status を見てください"
    return 1
  fi

  if ! build_app; then
    notify "ビルドに失敗しました。ターミナルで bash ios/tools/auto-reinstall.sh status を見てください"
    return 1
  fi

  # 署名の期限が近ければ、古いプロファイルをどけて Xcode に新しく作らせる
  if info="$(profile_info)"; then
    IFS=$'\t' read -r expires uuid <<<"$info"
    if [ $((expires - $(now))) -lt "$RENEW_IF_EXPIRES_WITHIN" ]; then
      log "署名の期限（$(format_epoch "$expires")）が近いので、新しく作らせる"
      mkdir -p "$OLD_PROFILES_DIR"
      for d in "${PROFILE_DIRS[@]}"; do
        f="$d/$uuid.mobileprovision"
        if [ -n "$uuid" ] && [ -f "$f" ]; then mv -f "$f" "$OLD_PROFILES_DIR/"; fi
      done
      if ! build_app; then
        notify "署名の作り直しに失敗しました。ターミナルで bash ios/tools/auto-reinstall.sh status を見てください"
        return 1
      fi
      if info="$(profile_info)"; then
        IFS=$'\t' read -r expires uuid <<<"$info"
      fi
    fi
    printf '%s\n' "$expires" >"$EXPIRY_FILE"
  else
    log "署名の期限を読めなかった（入れ直しは続ける）"
  fi

  if ! install_app "$device_id" "$device_name"; then
    log "$device_name に入れられなかった。次の回にまた試す。iPhone からの返事:"
    grep -v '^[[:space:]]*$' "$INSTALL_LOG" | tail -n 15 | while IFS= read -r l; do log "  $l"; done
    if [ $(($(now) - last)) -gt "$WARN_IF_NO_SUCCESS_FOR" ]; then
      notify "何日か入れ直せていません。iPhone のロックを外して、Mac の近くに置いてください"
    fi
    return 1
  fi

  now >"$SUCCESS_FILE"
  if [ -f "$EXPIRY_FILE" ]; then
    log "入れ直した。署名の期限は $(format_epoch "$(read_epoch "$EXPIRY_FILE")")"
  else
    log "入れ直した"
  fi
  return 0
}

write_plist() {
  local h intervals=""
  for h in $HOURS; do
    intervals="$intervals
    <dict><key>Hour</key><integer>$h</integer><key>Minute</key><integer>0</integer></dict>"
  done
  mkdir -p "$(dirname "$PLIST")"
  cat >"$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>$LABEL</string>
  <key>ProgramArguments</key>
  <array>
    <string>/bin/bash</string>
    <string>$SCRIPT</string>
    <string>run</string>
  </array>
  <key>StartCalendarInterval</key>
  <array>$intervals
  </array>
  <key>StandardOutPath</key>
  <string>$LAUNCHD_LOG</string>
  <key>StandardErrorPath</key>
  <string>$LAUNCHD_LOG</string>
</dict>
</plist>
EOF
  plutil -lint "$PLIST" >/dev/null
}

cmd_setup() {
  local iphones wired pick n device_id device_name model
  mkdir -p "$STATE_DIR" "$(dirname "$LOG_FILE")"

  case "$REPO_DIR$SCRIPT" in
    *'&'* | *'<'* | *'>'*)
      echo "フォルダの名前に & < > が入っていると登録できません: $REPO_DIR"
      return 1
      ;;
  esac
  if ! xcodebuild -version >/dev/null 2>&1; then
    echo "Xcode が見つかりません。Xcode を入れて、一度開いてから、もう一度実行してください。"
    return 1
  fi
  if ! command -v xcodegen >/dev/null 2>&1; then
    echo "xcodegen が見つかりません（brew install xcodegen で入れられます）。"
    return 1
  fi
  if [ ! -f "$IOS_DIR/Config/Local.xcconfig" ]; then
    echo "ios/Config/Local.xcconfig がありません（ios/README.md の「1. 準備」の3）。"
    return 1
  fi

  iphones="$(list_iphones)"
  if [ -z "$iphones" ]; then
    echo "iPhone が見つかりません。ケーブルでつないで、iPhone のロックを外してください。"
    echo "iPhone に「このコンピュータを信頼しますか？」と出たら「信頼」を押して、もう一度実行してください。"
    return 1
  fi
  # ケーブルでつないだ iPhone が1台だけなら、それにする。そうでなければ番号で選んでもらう
  wired="$(printf '%s\n' "$iphones" | awk -F'\t' '$5 == "wired"')"
  if [ -n "$wired" ] && [ "$(printf '%s\n' "$wired" | wc -l | tr -d ' ')" = "1" ]; then
    pick="$wired"
  else
    echo "見つかった iPhone です。入れる先の番号を入れて Enter を押してください:"
    printf '%s\n' "$iphones" | awk -F'\t' '{
      c = "Wi-Fi"
      if ($5 == "wired") c = "ケーブル"
      else if ($3 == "unavailable") c = "今はつながっていない"
      printf "  %d. %s（%s、%s）\n", NR, $2, $4, c
    }'
    read -r n || return 1
    case "$n" in '' | *[!0-9]*) n=0 ;; esac
    pick="$(printf '%s\n' "$iphones" | sed -n "${n}p")"
    if [ "$n" -eq 0 ] || [ -z "$pick" ]; then
      echo "番号が違います。もう一度 setup を実行してください。"
      return 1
    fi
  fi
  IFS=$'\t' read -r device_id device_name _ model _ <<<"$pick"
  printf '%s\t%s\n' "$device_id" "$device_name" >"$DEVICE_FILE"
  echo "入れる先: ${device_name}（${model}）"

  write_plist
  launchctl bootout "gui/$(id -u)/$LABEL" >/dev/null 2>&1 || true
  if ! launchctl bootstrap "gui/$(id -u)" "$PLIST"; then
    echo "毎晩の登録に失敗しました。"
    return 1
  fi
  echo "毎晩 ${HOURS// /時・}時 に入れ直すよう登録しました（その夜に1回うまくいけば、残りは何もしません）。"
  echo
  echo "今から1回入れ直します。途中で「codesign がキーチェーンの…にアクセスしようとしています」と出たら、"
  echo "Mac のパスワードを入れて「常に許可」を押してください（夜に自動で動くとき、止まらないようにするため）。"
  echo
  if cmd_run --force; then
    echo
    echo "できました。iPhone で「健康管理」を開いて、ホームを下に引っぱって更新してください。"
  else
    echo
    echo "入れ直しがうまくいきませんでした。上のメッセージを Claude に貼ってください。"
    return 1
  fi
}

cmd_status() {
  local last expires
  if launchctl print "gui/$(id -u)/$LABEL" >/dev/null 2>&1; then
    echo "毎晩の入れ直し: 登録済み（${HOURS// /時・}時）"
  else
    echo "毎晩の入れ直し: 登録されていない（bash ios/tools/auto-reinstall.sh setup で登録）"
  fi
  if [ -f "$DEVICE_FILE" ]; then echo "入れる先: $(cut -f2 "$DEVICE_FILE")"; fi
  last="$(read_epoch "$SUCCESS_FILE")"
  if [ "$last" -gt 0 ]; then echo "最後にうまくいった: $(format_epoch "$last")"; fi
  expires="$(read_epoch "$EXPIRY_FILE")"
  if [ "$expires" -gt 0 ]; then echo "署名の期限: $(format_epoch "$expires")"; fi
  if [ -f "$LOG_FILE" ]; then
    echo
    echo "最近の記録（${LOG_FILE}）:"
    tail -n 20 "$LOG_FILE"
  fi
}

cmd_remove() {
  launchctl bootout "gui/$(id -u)/$LABEL" >/dev/null 2>&1 || true
  rm -f "$PLIST"
  echo "毎晩の入れ直しをやめました（もう一度始めるときは setup）。"
}

main() {
  case "${1:-}" in
    setup) cmd_setup ;;
    run)
      shift
      cmd_run ${1+"$@"}
      ;;
    status) cmd_status ;;
    remove) cmd_remove ;;
    *)
      sed -n '2,13p' "$SCRIPT" | sed 's/^# \{0,1\}//'
      return 2
      ;;
  esac
}

main ${1+"$@"}; exit $?
