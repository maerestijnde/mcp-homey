#!/usr/bin/env bash
# Is Homey Schedules out of beta in the homey-api SDK? Part of the beta-exit checklist.
#
#   scripts/check_sdk_schedules.sh            # newest stable version (dist-tag "latest")
#   scripts/check_sdk_schedules.sh <version>  # e.g. 4.0.0-beta.3
#
# Reports whether ManagerSchedules is in the PUBLIC typings and whether its options changed since
# homey-api@4.0.0-beta.2. The SDK source is proprietary to Athom, so git only keeps a hash of that
# model (tests/fixtures/); the text itself is cached locally in ref/ (git-ignored) to show a diff.
set -euo pipefail
cd "$(dirname "$0")/.."
HASH=tests/fixtures/homey-api-schedules.sha256
SNAPSHOT=ref/homey-api-schedules.d.ts

npm view homey-api dist-tags --json
VERSION="${1:-$(npm view homey-api dist-tags.latest)}"
echo "Checking homey-api@$VERSION"

WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT
(cd "$WORK" && npm pack "homey-api@$VERSION" --ignore-scripts --silent >/dev/null && tar xzf homey-api-*.tgz)
TYPES="$WORK/package/assets/types"

extract() {  # first "export namespace ManagerSchedules" block: the operation options and data model
  awk '/^  export namespace ManagerSchedules \{/{f=1} f{print} f&&/^  }$/{exit}' "$1"
}

if grep -q "export namespace ManagerSchedules" "$TYPES/homey-api.d.ts"; then
  echo "✅ ManagerSchedules is in the public typings"
  SOURCE="$TYPES/homey-api.d.ts"
elif grep -q "export namespace ManagerSchedules" "$TYPES/homey-api.private.d.ts" 2>/dev/null; then
  echo "⏳ ManagerSchedules is only in the private typings (still beta)"
  SOURCE="$TYPES/homey-api.private.d.ts"
else
  echo "❌ No ManagerSchedules in this version"
  exit 0
fi

extract "$SOURCE" > "$WORK/model.d.ts"
if [ "$(shasum -a 256 "$WORK/model.d.ts" | cut -d' ' -f1)" = "$(cat "$HASH")" ]; then
  echo "✅ Data model unchanged since homey-api@4.0.0-beta.2"
else
  echo "⚠️  Data model changed; update validate_schedule, its tests, the skill reference and $HASH."
  if [ -f "$SNAPSHOT" ]; then
    diff -u "$SNAPSHOT" "$WORK/model.d.ts" || true
  else
    echo "   (no local $SNAPSHOT to diff against: run this once with 4.0.0-beta.2 to create it)"
  fi
fi
[ -f "$SNAPSHOT" ] || { mkdir -p ref && [ "$VERSION" = "4.0.0-beta.2" ] && cp "$WORK/model.d.ts" "$SNAPSHOT"; } || true
