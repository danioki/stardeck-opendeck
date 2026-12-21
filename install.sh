#!/usr/bin/env bash
# Convert a StarDeck profile and install it, plus the profile-switching bridge,
# into OpenDeck. Run with OpenDeck fully closed (it rewrites profiles on exit).
#
#   ./install.sh                       # uses the plugin's "StarDeck MK2" profile
#   ./install.sh "StarDeck XL"         # another bundled profile
#   ./install.sh path/to/file.streamDeckProfile
#   ./install.sh --uninstall           # remove the bridge, restore the manifest
#
# Environment: DEVICE=sd-XXXX to pick the OpenDeck device when you have several.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
OD="$HOME/.config/opendeck"
PLUG="$OD/plugins/com.cloudimperiumgames.stardeck.sdPlugin"

if pgrep -x opendeck >/dev/null; then
  echo "OpenDeck is running: quit it completely (including the tray icon) and run this again." >&2
  exit 1
fi
[[ -d "$PLUG" ]] || { echo "StarDeck plugin not found at $PLUG; install it in OpenDeck first." >&2; exit 1; }

if [[ "${1:-}" == "--uninstall" ]]; then
  [[ -f "$PLUG/manifest.json.orig" ]] && mv "$PLUG/manifest.json.orig" "$PLUG/manifest.json"
  rm -rf "$PLUG/bridge"
  echo "Bridge removed and plugin manifest restored. Converted profiles were left in place."
  exit 0
fi

# pick the OpenDeck device
if [[ -z "${DEVICE:-}" ]]; then
  mapfile -t devs < <(find "$OD/profiles" -mindepth 1 -maxdepth 1 -type d -printf '%f\n' | sort)
  if [[ ${#devs[@]} -ne 1 ]]; then
    echo "Found ${#devs[@]} OpenDeck devices (${devs[*]:-none}); set DEVICE=<id>." >&2
    exit 1
  fi
  DEVICE="${devs[0]}"
fi

# pick the source profile
SRC="${1:-StarDeck MK2}"
[[ -f "$SRC" ]] || SRC="$PLUG/profiles/$SRC.streamDeckProfile"
[[ -f "$SRC" ]] || { echo "Profile not found: $SRC" >&2; exit 1; }

OUT="$(mktemp -d)"
trap 'rm -rf "$OUT"' EXIT
python3 -I "$HERE/sd2opendeck.py" "$SRC" "$OUT" --device "$DEVICE"

# 1. bridge
mkdir -p "$PLUG/bridge"
install -m 755 "$HERE/bridge/stardeck-bridge.py" "$PLUG/bridge/stardeck-bridge.py"
install -m 644 "$OUT/pages.json" "$PLUG/bridge/pages.json"

# 2. manifest: have OpenDeck launch the bridge natively instead of the .exe
[[ -f "$PLUG/manifest.json.orig" ]] || cp "$PLUG/manifest.json" "$PLUG/manifest.json.orig"
python3 -I - "$PLUG/manifest.json" <<'EOF'
import json, sys
p = sys.argv[1]
m = json.load(open(p))
m["CodePathLin"] = "bridge/stardeck-bridge.py"
m["OS"] = [o for o in m.get("OS", []) if o.get("Platform") != "linux"] + [{"Platform": "linux", "MinimumVersion": "1"}]
json.dump(m, open(p, "w"), indent=2)
EOF

# 3. profiles (existing ones with the same names are backed up first)
mkdir -p "$OD/profiles/$DEVICE"
BK="$OD/profiles/$DEVICE.bak-$(date +%Y%m%d-%H%M%S)"
for f in "$OUT"/*.json; do
  [[ "$(basename "$f")" == pages.json ]] && continue
  dst="$OD/profiles/$DEVICE/$(basename "$f")"
  if [[ -f "$dst" ]]; then mkdir -p "$BK"; cp "$dst" "$BK/"; fi
  cp "$f" "$dst"
done
[[ -d "$BK" ]] && echo "Previous profiles backed up to $BK"
echo "Done. Start OpenDeck and pick one of the StarDeck profiles."
