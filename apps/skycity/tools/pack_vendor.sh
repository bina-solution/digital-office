#!/usr/bin/env bash
# pack_vendor.sh <empty work dir> — the two packed files of others' work, as they stand in static/vendor/: three.js (MIT) and NASA's
# 3d-tiles-renderer (Apache-2.0, the globe of earth.js). To take a newer version: change its number here, run, look at the world, commit.
# It needs node and the network. The tiles' other formats (pmtiles, vector tiles, models) are left out: nothing here reads them. Of three.js
# only the names somebody here asks for are packed (a seventh of the first screen's weight): who writes `THREE.` and a new name runs this
# again, and tests/test_shelf.py says so when he forgot.
set -euo pipefail
THREE=0.188.0 TILES=0.5.5 ESBUILD=0.25.0
APP="$(cd "$(dirname "$0")/.." && pwd)"
OUT="$(cd "$(dirname "$0")/../static/vendor" && pwd)"; mkdir -p "$1"; cd "$1"; [ -z "$(ls -A)" ] || { echo "not empty: $1" >&2; exit 1; }
take() { mkdir -p "node_modules/$1"; curl -fsSL "https://registry.npmjs.org/$1/-/${1##*/}-$2.tgz" | tar xz -C "node_modules/$1" --strip-components=1; }
take three "$THREE"; take 3d-tiles-renderer "$TILES"; take "@esbuild/linux-x64" "$ESBUILD"
for none in pbf pmtiles @mapbox/vector-tile; do mkdir -p "node_modules/$none"; echo 'export default class {} export class Pbf {} export class PbfReader {} export class PMTiles {} export class VectorTile {}' > "node_modules/$none/index.js"; echo "{\"name\":\"$none\",\"type\":\"module\",\"main\":\"index.js\"}" > "node_modules/$none/package.json"; done
pack() { node_modules/@esbuild/linux-x64/bin/esbuild "$@" --bundle --minify --format=esm --legal-comments=inline --target=es2022; }
mkdir -p node_modules/no-models; echo 'export class GLTFLoader {}' > node_modules/no-models/index.js; echo '{"name":"no-models","type":"module","main":"index.js"}' > node_modules/no-models/package.json
cat > tiles.js <<'J'
export { TilesRenderer, GlobeControls } from "3d-tiles-renderer/three";
export { TerrariumMeshPlugin, XYZTilesOverlay, TilesFadePlugin } from "3d-tiles-renderer/three/plugins";
J
pack tiles.js --outfile="$OUT/earth-tiles.min.js" --external:three --alias:three/addons/loaders/GLTFLoader.js=no-models --alias:three/addons=./node_modules/three/examples/jsm
{ echo 'export {'; { cat "$APP"/static/world/*.js "$APP"/tests/*.mjs | grep -oE '\bTHREE\.[A-Za-z_][A-Za-z0-9_]*' | cut -d. -f2; grep -oE 'import\{[^}]*\}from"three"' "$OUT/earth-tiles.min.js" | sed 's/^import{//; s/}from"three"$//' | tr ',' '\n' | sed 's/ as .*//'; } | sort -u | paste -sd,; echo '} from "./node_modules/three/build/three.module.js";'; } > names.js
pack names.js --outfile="$OUT/three.min.js"
ls -l "$OUT"
