// studio-vendor.mjs — how web/vendor/cloth.min.js and its two weights are made (the studio of «עזריה בגוף», DGO-4756).
//
// Not a part of the office's build: it is run by hand when three.js or nedo-web-sim moves to a new version, in an empty folder:
//
//   git clone https://github.com/scottstts/NeDO-Web-Sim src && git -C src checkout c212dd2e7b111f5761053e7db6a81b5aaef56c4c
//   npm init -y && npm i three@0.188.0 esbuild@0.25 && cp <this file> build.mjs && node build.mjs
//
// → out/cloth.min.js, and the weights out of src/assets/weights (checkpoint of 8 December 2026) beside it. The licences of both
// are web/vendor/LICENSE. WGSL is taken as text, without its comments; the weights are read by cloth.js itself, so that a page
// takes one of the two and never both.
import { build } from "esbuild";
import { readFile } from "node:fs/promises";
import path from "node:path";

const ENTRY = `
export * as THREE from "three/webgpu";
export * as TSL from "three/tsl";
export { OrbitControls } from "three/addons/controls/OrbitControls.js";
export { RoomEnvironment } from "three/addons/environments/RoomEnvironment.js";
export { createWorld, weldSurfaceMesh, validateClothMesh, ClothPresets } from "./src/src/index.ts";
export { createThreeBinding, createThreeSyncGroup, createGeometryFromCloth, getWebGPUDevice } from "./src/src/three/index.ts";
export { loadWeights20261208 } from "./src/src/weights/index.ts";`;
const wgsl = { name: "wgsl", setup(b) {
  b.onResolve({ filter: /\?raw$/ }, (a) => ({ path: path.resolve(a.resolveDir, a.path.slice(0, -4)), namespace: "raw" }));
  b.onLoad({ filter: /.*/, namespace: "raw" }, async (a) => ({ contents: (await readFile(a.path, "utf8")).split("\n").map((l) => l.replace(/^\s+/, "").replace(/\s*\/\/(?!\/?#).*$/, "")).filter(Boolean).join("\n"), loader: "text" }));
  b.onLoad({ filter: /weights[\\/]index\.ts$/ }, async (a) => ({ contents: (await readFile(a.path, "utf8")).replaceAll("../../assets/weights/", "./").replaceAll("?no-inline", ""), loader: "ts" }));
} };
await build({ stdin: { contents: ENTRY, resolveDir: process.cwd(), loader: "ts" }, bundle: true, format: "esm", minify: true, target: "es2022", outfile: "out/cloth.min.js", plugins: [wgsl], legalComments: "none", logLevel: "info",
  banner: { js: "/* three.js (MIT, Three.js Authors) and nedo-web-sim (Apache-2.0, github.com/scottstts/NeDO-Web-Sim, commit c212dd2e): see LICENSE beside this file */" } });
