/* light.js — the light of the building, as it was computed once (tools/bake_light.py, DGO-4581): what comes to every point of
   the air, off the sky, the lamps, the wood and the floor, and what falls on the great hall's floor, a point every six
   centimetres. The phone only reads it: the grids stand where three.js keeps its own light probes, the floor is a picture in the floor's material. */
import * as THREE from "three";

// inside a grid its light stands in place of the sky's, never on top of it; and a mirror in a dark corner is a dark mirror
{
  const C = THREE.ShaderChunk, swap = (k, a, b) => { if (!C[k].includes(a)) throw new Error("light: " + k); C[k] = C[k].replace(a, b); };
  swap("lights_fragment_begin", "if ( probeGrid == UNROLLED_LOOP_INDEX ) irradiance += getLightProbeGridIrradiance(", "if ( probeGrid == UNROLLED_LOOP_INDEX ) irradiance = getLightProbeGridIrradiance(");
  // two bands are kept, read as Geomerics reads them: light from one side stays bright there and never turns black behind (three.js' own
  // reading asks for three bands, seven pictures a point; this one asks for three pictures)
  { const k = "lightprobes_pars_fragment", from = C[k].indexOf("float atlasDepth"), to = C[k].indexOf("return max( result"); if (from < 0 || to < 0) throw new Error("light: " + k);
    C[k] = C[k].slice(0, from) + `float atlasDepth = 3.0 * paddedSlices, uvZBase = uvw.z * nz + 1.0;
      vec4 s0 = textureLod( probesSH, vec3( uvw.xy, uvZBase / atlasDepth ), 0.0 ), s1 = textureLod( probesSH, vec3( uvw.xy, ( uvZBase + paddedSlices ) / atlasDepth ), 0.0 ), s2 = textureLod( probesSH, vec3( uvw.xy, ( uvZBase + 2.0 * paddedSlices ) / atlasDepth ), 0.0 );
      vec3 r0 = max( s0.xyz * 0.282095, vec3( 1e-5 ) ), bx = s2.yzw * 0.244302, by = vec3( s0.w, s1.xy ) * 0.244302, bz = vec3( s1.zw, s2.x ) * 0.244302;
      vec3 len = sqrt( bx * bx + by * by + bz * bz ) + 1e-6, k = min( len / r0, vec3( 0.98 ) ), q = 0.5 + 0.5 * ( bx * worldNormal.x + by * worldNormal.y + bz * worldNormal.z ) / len, p = 1.0 + 2.0 * k, a = ( 1.0 - k ) / ( 1.0 + k );
      vec3 result = 3.141593 * r0 * ( a + ( 1.0 - a ) * ( p + 1.0 ) * pow( clamp( q, 0.0, 1.0 ), p ) );
      result = mix( vec3( dot( result, vec3( 0.3, 0.5, 0.2 ) ) ), result, 0.62 );                 // an eye gets used to a warm room
      ` + C[k].slice(to); }
  swap("lights_fragment_maps", "irradiance += getIBLIrradiance( geometryNormal );", `
    #if NUM_LIGHT_PROBE_GRIDS > 0
      if ( probeGrid < 0 ) irradiance += getIBLIrradiance( geometryNormal );
    #else
      irradiance += getIBLIrradiance( geometryNormal );
    #endif
    #ifdef FLOOR_LIGHT
      if ( abs( vStands.y ) < 0.05 ) { vec2 at = ( vStands.xz - floorBox.xy ) / ( floorBox.zw - floorBox.xy ); if ( all( greaterThan( at, vec2( 0.0 ) ) ) && all( lessThan( at, vec2( 1.0 ) ) ) ) { vec3 f = texture2D( floorLight, at ).rgb; f *= f * floorTop; irradiance = mix( vec3( dot( f, vec3( 0.3, 0.5, 0.2 ) ) ), f, 0.62 ); } }
    #endif`);
  swap("lights_fragment_maps", "radiance += iblRadiance;", `
    #if NUM_LIGHT_PROBE_GRIDS > 0
      if ( probeGrid >= 0 ) iblRadiance *= clamp( dot( irradiance, vec3( 0.33 ) ) / 1.6, 0.12, 1.5 );
    #endif
    radiance += iblRadiance;`);
}

const LIFT = 2;                                            // an eye that came in from the sun opens: the rooms are read this much brighter than they are measured
class Grid extends THREE.Light {                             // three.js looks for exactly these names
  constructor({ min, max, n, top }, q) {
    super(0xffffff, LIFT); this.isLightProbeGrid = true; this.priority = 0; this.boundingBox = new THREE.Box3(new THREE.Vector3(...min), new THREE.Vector3(...max)); this.resolution = new THREE.Vector3(...n);
    const [nx, ny, nz] = n, deep = nz + 2, half = THREE.DataUtils.toHalfFloat, one = nx * ny * nz, d = new Uint16Array(nx * ny * deep * 3 * 4), c = new Float32Array(12);
    for (let z = 0; z < deep; z++) for (let y = 0; y < ny; y++) for (let x = 0; x < nx; x++) {
      const i = Math.min(nz - 1, Math.max(0, z - 1)) * nx * ny + y * nx + x, o = z * nx * ny + y * nx + x;
      for (let k = 0; k < 3; k++) { const v = q[k * one + i] / 255; c[k] = v * v * top; for (let b = 1; b < 4; b++) c[b * 3 + k] = (q[(b * 3 + k) * one + i] - 128) / 127 * 1.75 * c[k]; }
      for (let k = 0; k < 12; k++) d[((k >> 2) * deep * nx * ny + o) * 4 + (k & 3)] = half(c[k]);
    }
    const t = this.texture = new THREE.Data3DTexture(d, nx, ny, deep * 3); t.format = THREE.RGBAFormat; t.type = THREE.HalfFloatType; t.minFilter = t.magFilter = THREE.LinearFilter; t.needsUpdate = true;
  }
}

export async function light(bring, floor) {                  // → the grids, and the floor's material reads its picture
  const [raw, pic] = await Promise.all([bring("baked/light.bin"), bring("baked/floor.webp")]), n = new DataView(raw).getUint32(0, true), head = JSON.parse(new TextDecoder().decode(new Uint8Array(raw, 4, n)));
  let at = 4 + n; const root = new THREE.Group();
  for (const g of head.grids) { const size = g.n[0] * g.n[1] * g.n[2] * 12; root.add(new Grid(g, new Uint8Array(raw, at, size))); at += size; }
  const t = new THREE.Texture(await createImageBitmap(new Blob([pic], { type: "image/webp" }), { premultiplyAlpha: "none", colorSpaceConversion: "none" })); t.flipY = false; t.anisotropy = 4; t.needsUpdate = true;
  const old = floor.onBeforeCompile, key = floor.customProgramCacheKey; floor.defines = { ...floor.defines, FLOOR_LIGHT: "" }; floor.customProgramCacheKey = () => key() + "-lit";
  floor.onBeforeCompile = (s) => {
    old(s); s.uniforms.floorLight = { value: t }; s.uniforms.floorBox = { value: new THREE.Vector4(...head.floor.min, ...head.floor.max) }; s.uniforms.floorTop = { value: head.floor.top * LIFT };
    s.vertexShader = s.vertexShader.replace("void main() {", "varying vec3 vStands;\nvoid main() {").replace("#include <begin_vertex>", "#include <begin_vertex>\nvStands = (modelMatrix * vec4(position, 1.0)).xyz;");
    s.fragmentShader = s.fragmentShader.replace("void main() {", "varying vec3 vStands; uniform sampler2D floorLight; uniform vec4 floorBox; uniform float floorTop;\nvoid main() {");
  };
  return root;
}
