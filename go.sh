#!/bin/bash
# go.sh WORKER: makes a key pair of its own, lays the public half on a branch, waits for the answer locked for it, opens the kit with it and
# walks one open part after another; whoever comes takes the next. Each result goes back locked. Everything a program says goes into the result; the public log gets only
# the fixed lines of say(). No saved secret: the private half lies in this computer's scratch folder until the answer is open.
set -u; [ "$(uname)" = Darwin ] && MAC=1 || MAC=  # a Mac walks the iPhone, a Linux computer the Android phone; everything else is the same
W=${1:-}; [[ $W =~ ^[0-9]+$ ]] || exit 2
TOKEN=${GITHUB_TOKEN:-}; unset GITHUB_TOKEN; START=$(date +%s); RUN=${PARENT:-${GITHUB_RUN_ID:-0}}; RELAY=; [ "$MAC" ] || RELAY=${PARENT:-}; [[ $RUN =~ ^[0-9]+$ ]] || exit 2; REPO=https://github.com/${GITHUB_REPOSITORY:-}.git
cd "$(dirname "$0")" || exit 2; HERE=$PWD; umask 077; T=$(mktemp -d "${RUNNER_TEMP:-/tmp}/w.XXXXXX"); WHO="worker $W"
exec 3>&1 >"$T/log.txt" 2>&1
say() { printf '%s: %s\n' "$WHO" "$1" >&3; }
stop() { say "$1"; exit 3; }
auth() { GIT_CONFIG_VALUE_0="AUTHORIZATION: basic $(printf 'x-access-token:%s' "$TOKEN" | base64 | tr -d '\n')"; export GIT_CONFIG_VALUE_0 GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=http.extraheader; }
lay() ( # BRANCH FOLDER [OLD]: the folder becomes one commit, its subject the number of the run. OLD = only when that commit still lies there (none = no branch yet)
  F=-f N="1 2 3"; [ -z "${3:-}" ] || F="--force-with-lease=refs/heads/$1:${3#none}" N=1
  cd "$2" && rm -rf .git && git init -q . && git add . && git -c user.name=walk -c user.email=walk@walk.invalid commit -qm "$RUN" || exit 1
  auth
  for _ in $N; do git push -q "$F" "$REPO" "HEAD:refs/heads/$1" && exit 0; [ "$(git ls-remote "$REPO" "refs/heads/$1" | cut -f1)" != "$(git rev-parse HEAD)" ] || exit 0; [ "$N" = 1 ] || sleep 20; done; exit 1
)
# the names of the branches stay the same in every run; what lies there belongs to the run in its subject, and an older one's is free
whose() { git -C "$IN" fetch -q --depth 1 "$REPO" "refs/heads/$1" && git -C "$IN" log -1 --format='%s %ct %H' FETCH_HEAD; }
taken() { local r; read -r r _ <<< "$(whose "$1")"; [[ $r =~ ^[0-9]+$ ]] && [ "$r" "${2:--ge}" "$RUN" ]; }
mark() { local r s; read -r r _ s <<< "$(whose "c/$1")"; [[ $r =~ ^[0-9]+$ ]] && [ "$r" -ge "$RUN" ] && return 1; lay "c/$1" "$T/pub" "${s:-none}"; } # the key in the folder makes the commit this worker's own

# the lock: a small open program, one version, taken only when its sum is the known one
if [ "$MAC" ]; then LOCK=darwin-arm64 SUM=4df1e454ac5385da12332df159e74c1c834cd59aac80dc084d0dcac3a9ce4876
else LOCK=linux-amd64 SUM=63d2f666efd5456eff86c956449ecb322f2b6eb6c5a5af4714ebb318650867cd; fi
curl -fsSL -o "$T/age.tgz" https://github.com/FiloSottile/age/releases/download/v1.4.0/age-v1.4.0-$LOCK.tar.gz
[ "$(shasum -a 256 < "$T/age.tgz" | cut -c1-64)" = $SUM ] || stop "the lock is another file"
tar xzf "$T/age.tgz" -C "$T"; AGE=$T/age
"$AGE/age-keygen" -o "$T/key"; mkdir "$T/pub"; "$AGE/age-keygen" -y "$T/key" > "$T/pub/key.txt"
KEY=k/$((W + ${PARENT:+100} + 0)) # who was asked for later has a name of its own beside the first ones
IN=$T/in; git init -q "$IN"; lay "$KEY" "$T/pub" || stop "the key was not laid down"
say "key is laid down"; NONE=none-$LOCK MACS=none-darwin-arm64
over() { # a newer push is there, or the run that asked for this one has ended (no answer from there = not over)
  local m; m=$(auth; git ls-remote "$REPO" refs/heads/main | cut -f1); [ -n "$m" ] && [ "$m" != "${GITHUB_SHA:-}" ] && return 0
  curl -fsS -H "authorization: Bearer $TOKEN" "$RUNS/$RUN" | grep '"status": *"completed"' > /dev/null
}
RUNS=https://api.github.com/repos/${GITHUB_REPOSITORY:-}/actions/runs
if [ "${PARENT:-}" ]; then ( while kill -0 $$; do ! over || { say "the run is over"; kill $$; break; }; sleep "${NAP:-40}"; done ) &
elif [ ! "$MAC" ]; then # Macs asked for by an older run wait in GitHub's line and would each hold a place for 90 minutes: the number just below this run's sends them home, and none of this run
  read -r r _ s <<< "$(whose "c/$MACS")"; [[ $r =~ ^[0-9]+$ ]] && [ "$r" -ge $((RUN - 1)) ] || RUN=$((RUN - 1)) lay "c/$MACS" "$T/pub" "${s:-none}"
fi
answer() { git -C "$IN" fetch -q --depth 1 "$REPO" refs/heads/answer && git -C "$IN" show FETCH_HEAD:answer.txt > "$T/answer.txt"; }
until answer && A=$("$AGE/age" -d -i "$T/key" "$T/answer.txt"); do
  [ "$RELAY" ] || ! taken "c/$NONE" || { say "worker ended"; exit 0; } # the others have taken every part
  [ $(($(date +%s) - START)) -lt "${WAIT:-5400}" ] || stop "no answer"; sleep "${NAP:-15}"
  read -r r _ <<< "$(whose "$KEY")"; [[ $r =~ ^[0-9]+$ ]] && [ "$r" -ge "$RUN" ] || lay "$KEY" "$T/pub" # one of an older run laid its key over this one
done
rm "$T/key"; URL=$(sed -n "$((MAC ? 2 : 3))p" <<< "$A")
K=$T/kit; mkdir "$K"; (set -o pipefail; for f in kit-*.txt; do "$AGE/age" -d -i <(head -1 <<< "$A") "$f" || exit 1; done | tar xJf - -C "$K") || stop "the kit does not open"
say "kit is open"
parts() { python3 -c 'import json,sys; print(*[n for n, j in enumerate(json.load(open(sys.argv[1]+"/jobs.json")), 1) if j.get("platform", "") == sys.argv[2]])' "$K" "$1"; }

left() { # is there a part of the Macs that nobody has taken?
  local n r; git -C "$IN" fetch -q --depth 1 "$REPO" '+refs/heads/c/*:refs/c/*'
  for n in $(parts ""); do r=$(git -C "$IN" log -1 --format=%s "refs/c/$n" 2> /dev/null); [[ $r =~ ^[0-9]+$ ]] && [ "$r" -ge "$RUN" ] || return 0; done; return 1
}
held() { local r t; read -r r t _ <<< "$(whose c/hand)"; [[ $r =~ ^[0-9]+$ ]] && [ "$r" -ge "$RUN" ] && [ $(($(date +%s) - t)) -lt "${DEAD:-400}" ]; }
call() { curl -fsS -H "authorization: Bearer $TOKEN" -d '{"event_type":"'"$1"'","client_payload":{"run":"'"$RUN"'"}}' "${RUNS%/actions/runs}/dispatches"; }
late() { # one Linux computer at a time: who comes late gets the answer too, and at night new Macs are asked for while a part of theirs is not taken
  # a computer lives 6 hours and Macs stand in line for longer: before it goes, the one that answers calls another, which gets the answer from it and goes on answering
  IN=$T/in2; MY='' GIVEN='' LAST=$START CALLED='' n=''; git init -q "$IN"; mkdir "$T/hand" "$T/ans"; cp "$T/pub/key.txt" "$T/hand/"
  while :; do
    read -r r t s <<< "$(whose c/hand)"; NOW=$(date +%s)
    if [ "$s" ] && [ "$s" != "$MY" ] && [[ $r =~ ^[0-9]+$ ]] && [ "$r" -ge "$RUN" ] && [ $((NOW - t)) -lt "${DEAD:-400}" ]; then rm -f "$T/keeper" # another one has it and is alive
    elif [ "$s" ] && [ "$s" = "$MY" ] && [ $((NOW - t)) -lt 120 ]; then :
    elif touch "$T/keeper"; lay c/hand "$T/hand" "${s:-none}"; then MY=$(git -C "$T/hand" rev-parse HEAD) # the mark first: the last loop below must not go home in between
    elif [ "$s" != "$MY" ] || [ $((NOW - ${t:-0})) -ge "${DEAD:-400}" ]; then rm -f "$T/keeper" # the claim was not laid down
    fi
    if [ "$MY" ] && [ -e "$T/keeper" ]; then
      NEW=$(git ls-remote "$REPO" 'refs/heads/k/*' | sort)
      if [ "$NEW" != "$GIVEN" ] && git -C "$IN" fetch -q --depth 1 "$REPO" '+refs/heads/k/*:refs/k/*'; then
        for b in $(git -C "$IN" for-each-ref --format='%(refname)=%(subject)' refs/k | sed -n "s/=$RUN\$//p"); do git -C "$IN" show "$b:key.txt" | grep -Ex 'age1([02-9ac-hj-np-z]{58}|pq1[02-9ac-hj-np-z]{1952})' | head -1; done > "$T/keys"
        "$AGE/age" -a -R "$T/keys" <<< "$A" > "$T/ans/answer.txt" && lay answer "$T/ans" && GIVEN=$NEW
      fi
      if [ -z "$CALLED" ] && [ $((NOW - START)) -gt "${RELIEF:-14400}" ] && ! taken "c/$MACS"; then ! call keep || CALLED=1; fi
      if [ $((NOW - LAST)) -gt "${EVERY:-4200}" ] && [ "$(date -u +%H)" -lt "${TILL:-6}" ] && left; then
        LAST=$NOW # three calls a run and no more: each needs one of three marks. And none while one that was asked for is not at its end
        ! curl -fsS -H "authorization: Bearer $TOKEN" "$RUNS?event=repository_dispatch&per_page=30" | python3 -c 'import json,sys; sys.exit(any(r["status"] != "completed" and r.get("display_title") != "keep" for r in json.load(sys.stdin)["workflow_runs"]))' || for n in 1 2 3; do
          ! mark "more-$n" || { call more; break; }
        done
      fi
    fi
    sleep "${NAP:-30}"
  done
}
[ "$MAC" ] || { late & LATE=$!; trap 'kill "$LATE"' EXIT; }
unset A
conf() { python3 -c 'import json,sys; print(json.load(open(sys.argv[1]+"/conf.json"))[sys.argv[2]])' "$K" "$1"; }
want() { python3 -c 'import json,sys; print(json.load(open(sys.argv[1]+"/jobs.json"))[int(sys.argv[2])-1].get(sys.argv[3], ""))' "$K" "$PART" "$1"; }
send() ( # what can be read is packed, what cannot is named; which step failed is said in the open log
  rm -rf "$T/box"; mkdir "$T/box"; cp "$T/log.txt" "$O/"; sudo chmod -R a+rwX "$O" # the stand-in's record belongs to root
  find "$O" -type f | while read -r f; do [ -r "$f" ] || echo "${f##*/}"; done > "$T/missing"; [ ! -s "$T/missing" ] || { say "a file was not packed"; cp "$T/missing" "$O/MISSING.txt"; }
  tar czf - --exclude x.bmp -C "$O" . | "$AGE/age" -r "$(conf result)" | split -b 90m - "$T/box/out."; P=("${PIPESTATUS[@]}")
  [ "${P[1]}" = 0 ] || { say "the lock failed"; exit 1; }; [ "${P[2]}" = 0 ] || { say "the cutting failed"; exit 1; }
  ! taken "c/$PART" -gt || exit 1; lay "r/$PART" "$T/box" || { say "the laying failed"; exit 1; }
)
end() {
  local rc=$?; while [ -e "$T/busy" ]; do sleep 1; done; kill "${EARLY:-}"; kill "${DRIVER:-}" "${NET:-}"; sudo pkill -f "$K/stand.py"; if [ "$MAC" ]; then pkill -f WebDriverAgent.xcodeproj; xcrun simctl shutdown "${U:-none}"; xcrun simctl delete "${U:-none}"; else adb emu kill; sleep 5; kill -9 "${EMU:-}"; fi
  if send; then say "result is laid down"; else say "result was not laid down"; rc=3; fi; exit $rc
}
HOST=$(conf host); PORTS=$(conf "ports$MAC")

iphone() {
X=$(ls -d /Applications/Xcode_26*.app | sort -V | tail -1); export DEVELOPER_DIR=${X:-/Applications/Xcode.app}/Contents/Developer; xcodebuild -version
case $(want device) in small) D="iPhone-SE-3rd-generation iPhone-16e";; mid) D="iPhone-16 iPhone-17 iPhone-15";; pad) D="iPad-Air-11-inch-M3 iPad-Air-11-inch-M2 iPad-A16 iPad-10th-generation";; *) D="iPhone-17-Pro-Max iPhone-16-Pro-Max";; esac
OS=$(xcrun simctl list runtimes -j | python3 -c 'import json,sys; r=[d for d in json.load(sys.stdin)["runtimes"] if d["isAvailable"] and d["identifier"].split(".")[-1].startswith("iOS")]; print(max(r, key=lambda d: [int(x) for x in d["version"].split(".")])["identifier"])')
for d in $D; do # the first of the wished types this computer can make
  TYPE=$(xcrun simctl list devicetypes -j | python3 -c 'import json,sys; print(next((d["identifier"] for d in json.load(sys.stdin)["devicetypes"] if d["identifier"].endswith(sys.argv[1])), ""))' "$d")
  [ -n "$TYPE" ] && U=$(xcrun simctl create walk "$TYPE" "$OS") && break
done
[ -n "${U:-}" ] || stop "no iPhone"; echo "$TYPE $OS" | tee "$O/device.txt"
defaults write com.apple.iphonesimulator ConnectHardwareKeyboard -bool false
boot() { xcrun simctl boot "$U"; xcrun simctl bootstatus "$U" -b; }
set_() { xcrun simctl spawn "$U" defaults write "$@"; }
boot
set_ "Apple Global Domain" AppleLanguages -array "$(want lang)"; set_ "Apple Global Domain" AppleLocale "$(want lang)_$(want region | grep . || conf region)"
set_ com.apple.launchservices.schemeapproval "com.apple.CoreSimulator.CoreSimulatorBridge-->$(conf scheme | cut -d: -f1)" "$(conf app)"
set_ com.apple.Preferences DidShowContinuousPathIntroduction -bool true; set_ com.apple.Preferences KeyboardAutocorrection -bool false # a word is typed as the plan says it
xcrun simctl shutdown "$U"; boot; say "phone is on"
xcrun simctl keychain "$U" add-root-cert "$T/ca.pem"; xcrun simctl status_bar "$U" override --time 9:41 --batteryLevel 100
# a rented phone knows no place: "near me" could never answer
xcrun simctl location "$U" set 45.5550,18.6955 || say "no place set"
[ -n "$(want web)" ] || {
  B=$(find "$T/app" -maxdepth 3 -name '*.app' | head -1); V=$K/over; [ -z "$(want before)" ] || V=$K/before; [ -z "$(want plant)" ] || V=$K/plant # other pages for the same app: a newer version, or in a part that shows how it was the older one
  A=$B; [ ! -d "$V" ] || { rm -rf "$T/new"; mkdir "$T/new"; cp -R "$B" "$T/new/"; A=$T/new/${B##*/}; cp -R "$V/." "$A/"; }
  xcrun simctl install "$U" "$A" || stop "the app was not taken"
  [ ! -d "$V" ] || { # it must stand by itself; else this part walks the app as it was built
    stands() { xcrun simctl launch "$U" "$(conf app)"; sleep "${STAND:-20}"; xcrun simctl spawn "$U" launchctl list | grep -F "$(conf app)"; }
    stands || { # once may be the machine: a second start decides, and the phone's own report of the fall is kept
      find ~/Library/Logs/DiagnosticReports -name '*.ips' -mmin -5 -exec head -c 20000 {} \; > "$O/FELL.txt"; stands || { A=$B; echo "THE NEWER PAGES DO NOT STAND" | tee "$O/OLD-APP.txt"; }; }
    xcrun simctl uninstall "$U" "$(conf app)"; xcrun simctl install "$U" "$A" || stop "the app was not taken"; }
}
case $(want look) in dark) xcrun simctl ui "$U" appearance dark;; big) xcrun simctl ui "$U" content_size extra-extra-extra-large;; huge) xcrun simctl ui "$U" content_size accessibility-large;; esac

# the finger: an open driver that touches and reads a simulator over a local address
[ -d "$T/d" ] || {
curl -fsSL -o "$T/d.tgz" https://registry.npmjs.org/appium-webdriveragent/-/appium-webdriveragent-17.7.1.tgz
[ "$(openssl dgst -sha512 -binary "$T/d.tgz" | base64 | tr -d '\n')" = "xYtTXLMcJs3tnLc9N/U7bvLhwcABUg1xJV3Bs0twv0AZOhpJuMh9dhvlMMjdMfFqVhHZhHQ4MRp3ksrmOiPXwg==" ] || stop "the driver is another file"
mkdir "$T/d"; tar xzf "$T/d.tgz" -C "$T/d"
}
( while :; do xcodebuild test -project "$T/d/package/WebDriverAgent.xcodeproj" -scheme WebDriverAgentRunner -destination "id=$U" -derivedDataPath "$T/dd" CODE_SIGNING_ALLOWED=NO COMPILER_INDEX_STORE_ENABLE=NO GCC_TREAT_WARNINGS_AS_ERRORS=NO; sleep 5; done > "$T/driver.txt" 2>&1 ) & DRIVER=$!
}

droid() {
export ANDROID_HOME=${ANDROID_HOME:-/usr/local/lib/android/sdk} ANDROID_AVD_HOME=$T/avd; export PATH=$ANDROID_HOME/platform-tools:$ANDROID_HOME/emulator:$ANDROID_HOME/cmdline-tools/latest/bin:$PATH
IMAGE="system-images;android-33;google_apis;x86_64"; U=emulator-5554; mkdir -p "$T/avd" # shortcut: Android 13 only, from 14 on the list of trusted signers lies elsewhere
[ -d "$T/d" ] || {
sudo chmod 666 /dev/kvm; sudo chown -R "$(id -u)" "$ANDROID_HOME"; (umask 022; sudo apt-get update -q; sudo apt-get install -qy libjpeg-turbo-progs)
yes | sdkmanager --install emulator platform-tools "$IMAGE" | tail -3
curl -fsSL -o "$T/d.tgz" https://registry.npmjs.org/appium-uiautomator2-server/-/appium-uiautomator2-server-11.10.1.tgz
[ "$(openssl dgst -sha512 -binary "$T/d.tgz" | base64 | tr -d '\n')" = "RiAXw9J2tN5gMWTNihpDwx30ZwDCaimlMc0e5wmXkAcuexZMdYb3BloetX3OaV6QbFQEpgaT3O0oKn6X4Esqdg==" ] || stop "the driver is another file"
mkdir "$T/d"; tar xzf "$T/d.tgz" -C "$T/d"
}
echo no | avdmanager create avd -f -n walk -k "$IMAGE"; I=$T/avd/walk.avd/config.ini
case $(want device) in small) D="720 1280 320";; pad) D="1600 2560 320";; *) D="1080 2400 420";; esac; echo "$D $IMAGE" > "$O/device.txt"
sed -i '/^hw\.lcd\./d; /^hw\.ramSize/d; /^hw\.keyboard/d; /^disk\.dataPartition/d' "$I"; read -r w h k <<< "$D"
printf 'hw.lcd.width=%s\nhw.lcd.height=%s\nhw.lcd.density=%s\nhw.ramSize=3072\nhw.keyboard=no\ndisk.dataPartition.size=4G\n' "$w" "$h" "$k" >> "$I"
# with plain swiftshader the phone dies when a page with much drawing opens
emulator -avd walk -port 5554 -no-window -no-audio -no-boot-anim -no-snapshot -no-metrics -gpu swangle > "$O/phone.txt" 2>&1 & EMU=$!
sh_() { adb -s "$U" shell "$@"; }
way() { for p in ${PORTS//,/ }; do adb -s "$U" reverse "tcp:$p" "tcp:$p" > /dev/null; done; } # the phone's own address leads to the stand-in here
root() { for _ in $(seq 150); do [ "$(sh_ getprop sys.boot_completed | tr -d '\r')" = 1 ] && break; sleep 3; done; adb -s "$U" root; sleep 3; timeout 60 adb -s "$U" wait-for-device; }
root; [ "$(sh_ id -u | tr -d '\r')" = 0 ] || stop "no Android phone"
sh_ "setprop persist.sys.locale $(want lang)-$(want region | grep . || conf region); settings put system system_locales $(want lang)-$(want region | grep . || conf region); settings put secure show_ime_with_hard_keyboard 1; settings put secure immersive_mode_confirmations confirmed; settings put global window_animation_scale 0; settings put global transition_animation_scale 0; settings put global hide_error_dialogs 1; locksettings set-disabled true; svc power stayon true"
B=$(sh_ cat /proc/sys/kernel/random/boot_id); adb -s "$U" reboot; for _ in $(seq 60); do sleep 3; N=$(sh_ cat /proc/sys/kernel/random/boot_id); [ -n "$N" ] && [ "$N" != "$B" ] && break; done; timeout 300 adb -s "$U" wait-for-device; root; [ "$(sh_ id -u | tr -d '\r')" = 0 ] || stop "no Android phone"; sh_ "setenforce 0; input keyevent WAKEUP; wm dismiss-keyguard; logcat -b crash -c"; say "phone is on"
# the phone trusts this computer's own signer and finds the stand-in here; both are laid over the system's files until the phone goes off
N=$(openssl x509 -subject_hash_old -noout -in "$T/ca.pem").0; adb -s "$U" push "$T/ca.pem" "/data/local/tmp/$N"
sh_ "C=/system/etc/security/cacerts; X=/data/local/tmp; cp -r \$C \$X/ca; cp \$X/$N \$X/ca/; mount -t tmpfs tmpfs \$C; cp \$X/ca/* \$C/; chown 0:0 \$C/*; chmod 755 \$C; chmod 644 \$C/*; (echo 127.0.0.1 localhost; echo 127.0.0.1 $HOST) > \$X/hosts; chmod 644 \$X/hosts; mount --bind \$X/hosts /system/etc/hosts; chcon u:object_r:system_file:s0 \$C \$C/* /system/etc/hosts"
sh_ "echo 'chrome --disable-fre --no-first-run --no-default-browser-check' > /data/local/tmp/chrome-command-line; chmod 644 /data/local/tmp/chrome-command-line; am set-debug-app --persistent com.android.chrome"  # else its welcome stands over the page it is to show
OK=; for _ in $(seq 40); do sh_ "ping -c 1 -W 2 $HOST" | grep -q "(127.0.0.1)" && OK=1 && break; sleep 3; done; [ "$OK" ] || stop "the phone does not find the stand-in"
way
A=$T/app/app.apk; V=$K/over-android; [ ! -d "$V" ] || { # the pages of a newer version for the same app, signed anew by this computer
  Z=$(ls -d "$ANDROID_HOME"/build-tools/* | sort -V | tail -1); [ -s "$T/new.apk" ] || { cp "$A" "$T/n.apk" && (cd "$V" && zip -q -0 -D -r "$T/n.apk" .) && "$Z/zipalign" -f -p 4 "$T/n.apk" "$T/new.apk"
    keytool -genkeypair -keystore "$T/new.jks" -storepass walkwalk -alias walk -keyalg RSA -keysize 2048 -validity 30 -dname CN=walk; "$Z/apksigner" sign --ks "$T/new.jks" --ks-pass pass:walkwalk "$T/new.apk" || rm -f "$T/new.apk"; rm -f "$T/n.apk"; }
  # it must stand by itself; else this part walks the app as it was built
  adb -s "$U" install "$T/new.apk" && sh_ monkey -p "$(conf app)" -c android.intent.category.LAUNCHER 1 && sleep "${STAND:-20}" && [ -n "$(sh_ pidof "$(conf app)")" ] && A=$T/new.apk || echo "THE NEWER PAGES DO NOT STAND" | tee "$O/OLD-APP.txt"
  adb -s "$U" uninstall "$(conf app)"; sh_ logcat -b crash -c; }
adb -s "$U" install "$A" || stop "the app was not taken"
case $(want look) in dark) sh_ cmd uimode night yes;; big) sh_ settings put system font_scale 1.3;; esac
for a in "$T"/d/package/apks/*.apk; do adb -s "$U" install -g "$a"; done; adb -s "$U" forward tcp:8100 tcp:6790
( while :; do sh_ am instrument -w -e disableAnalytics true io.appium.uiautomator2.server.test/androidx.test.runner.AndroidJUnitRunner; sleep 5; done > "$T/driver.txt" 2>&1 ) & DRIVER=$!
}

walk() {
O=$T/out-$PART; mkdir "$O"; WHO="part $PART"; trap end EXIT

# the app comes from where it was built, stays on this computer, and must be the one the kit was made for
[ -d "$T/app" ] || {
curl -fsSL -o "$T/app.tgz" "$URL" || stop "the app is not there"
[ "$(shasum -a 256 < "$T/app.tgz" | cut -c1-64)" = "$(conf "app_sum$MAC")" ] || stop "the app is another file"
mkdir "$T/app"; if [ "$MAC" ]; then tar xzf "$T/app.tgz" -C "$T/app"; else mv "$T/app.tgz" "$T/app/app.apk"; fi

# the server the app asks is answered on this computer, from answers kept beforehand; the real one is never asked
openssl req -x509 -newkey rsa:2048 -nodes -days 30 -subj "/CN=Walk" -keyout "$T/ca.key" -out "$T/ca.pem"
openssl req -newkey rsa:2048 -nodes -subj "/CN=$HOST" -keyout "$T/k.pem" -out "$T/r.pem"
printf 'subjectAltName=DNS:%s,DNS:localhost\nextendedKeyUsage=serverAuth\nbasicConstraints=CA:FALSE\n' "$HOST" > "$T/x"
openssl x509 -req -in "$T/r.pem" -CA "$T/ca.pem" -CAkey "$T/ca.key" -CAcreateserial -days 30 -sha256 -extfile "$T/x" -out "$T/c.pem"
echo "127.0.0.1 $HOST" | sudo tee -a /etc/hosts; [ -z "$MAC" ] || sudo dscacheutil -flushcache
}
sudo python3 "$K/stand.py" "$K/answers.txt" "$T/c.pem" "$T/k.pem" "$PORTS" "$O/stand.txt" &
# no --retry: the front page is not recorded, and curl that repeats a 503 into /dev/null ends with an error
for _ in $(seq 20); do curl -sS --cacert "$T/ca.pem" -o /dev/null "https://$HOST/" && [ -s "$O/stand.txt" ] && break; sleep 1; done; [ -s "$O/stand.txt" ] || stop "the stand-in does not answer"

if [ "$MAC" ]; then iphone; else droid; fi
up() { curl -s -m 5 http://127.0.0.1:8100/status | grep -Eq '"ready" ?: ?true'; }
for _ in $(seq 480); do up && break; sleep 5; done
tail -c 200000 "$T/driver.txt" > "$O/driver.txt"; up || stop "the driver does not start"
say "walk begins"
[ -z "$MAC" ] || { sudo tcpdump -i pktap,all -k NP -n -tt -l -c 200000 'udp port 53 or udp port 443 or (tcp[13] & 18) = 2' > "$O/hosts.txt" 2>&1 & } # which program calls which computer: only the first packet of each call
( sleep "${FIRST:-300}"; while :; do : > "$T/busy"; : > "$O/EARLY"; send; rm "$O/EARLY" "$T/busy"; [ "$(want scout)" ] && sleep 150 || sleep 3600; done ) & EARLY=$! # a part that dies leaves what it had after 5 minutes and after each hour, a scout every few minutes
( while :; do # "offline" laid down = no network; taken away again = the network is back
  until [ -e "$O/offline" ]; do sleep 2; [ "$MAC" ] || way; done; [ "$MAC" ] || adb -s "$U" shell "svc wifi disable; svc data disable"; sudo pkill -f "$K/stand.py"
  while [ -e "$O/offline" ]; do sleep 2; done; [ "$MAC" ] || adb -s "$U" shell "svc wifi enable; svc data enable"; sudo python3 "$K/stand.py" "$K/answers.txt" "$T/c.pem" "$T/k.pem" "$PORTS" "$O/stand.txt" &
done ) & NET=$!
WALK_END=$((START + ${LONG:-20400})) python3 "$HERE/walk.py" "$K" "$PART" "$O" "$U"; RC=$?
tail -c 200000 "$T/driver.txt" > "$O/driver.txt"
mkdir -p "$O/falls"; [ "$MAC" ] || { adb -s "$U" logcat -b crash -d > "$O/falls/crash.txt"; ! grep -qF "$(conf app)" "$O/falls/crash.txt" || mv "$O/falls/crash.txt" "$O/falls/crash.ips"; }
[ -z "$MAC" ] || find "$HOME/Library/Logs/DiagnosticReports" -newer "$O/device.txt" -name '*.ips' -exec grep -qF "$(conf app)" {} \; -exec cp {} "$O/falls/" \;
[ $RC != 4 ] || { # what the phone itself says about it
if [ "$MAC" ]; then xcrun simctl spawn "$U" log show --last 5m --style compact | grep -iE "$(conf app)|trust|tls" | tail -2000; else adb -s "$U" reverse --list; sh_ "cat /etc/hosts; ls /system/etc/security/cacerts | wc -l; dumpsys connectivity | head -80; logcat -d -t 3000"; fi > "$O/why.txt"; stop "the app does not ask the stand-in"; }
[ -e "$O/END.json" ] || stop "walk broke off"
say "walk ended"; exit $RC
}

ALL=0 BAD=0
for PART in $(parts "$([ "$MAC" ] || echo android)"); do
  [ $(($(date +%s) - START)) -lt $((${LONG:-20400} - 900)) ] || { say "time is up"; say "worker ended"; exit 1; }
  mark "$PART" || continue
  ( walk ); RC=$?
  [ $RC -lt 3 ] || [ $(($(date +%s) - START)) -gt 9000 ] || { rm -rf "$T/out-$PART"; ( walk ); RC=$?; } # a phone that does not come up is made anew once
  [ $RC -le $ALL ] || ALL=$RC
  [ $RC = 3 ] && BAD=$((BAD + 1)) || BAD=0; [ $BAD -lt 2 ] || { say "worker ended"; exit 3; } # a sick computer leaves the other parts to the healthy ones
done
mark "$NONE"
until [ "$MAC" ] || [ -e "$T/keeper" ] || held; do sleep 2; done # one must have taken the answering on
while [ ! "$MAC" ] && { [ -e "$T/keeper" ] || [ "$RELAY" ]; } && [ "$(parts "")" ] && [ $(($(date +%s) - START)) -lt "${LONG:-20400}" ] && ! taken "c/$MACS"; do sleep "${NAP:-60}"; done # the one that answers stays while Macs may come
say "worker ended"; exit $ALL
