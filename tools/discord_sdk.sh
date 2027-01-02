#!/usr/bin/env bash
# Bundle Discord's Embedded App SDK into one file the Activity page loads
# (decision 0019: no build step on deploy, so the bundle is kept in the repo).
# Needs Node and npm on this machine only. Usage: tools/discord_sdk.sh [version]
# It builds in a fresh temporary folder and leaves it there (the system clears
# its temp folder); only the bundle is written into the repo.
set -euo pipefail
version="${1:-2.5.0}"
out="$(cd "$(dirname "$0")/.." && pwd)/butterbot/features/activity/static/discord-sdk.js"
work="$(mktemp -d)"
cd "$work"
npm init -y >/dev/null
npm install --silent --no-audit --no-fund "@discord/embedded-app-sdk@$version" esbuild@0.24
echo 'export { DiscordSDK, Events } from "@discord/embedded-app-sdk";' > entry.js
npx esbuild entry.js --bundle --format=esm --minify --target=es2020 --outfile=sdk.js
{ echo "// @discord/embedded-app-sdk $version (MIT), bundled by tools/discord_sdk.sh: do not edit"; cat sdk.js; } > "$out"
echo "Wrote $out ($(wc -c < "$out") bytes), built in $work"
