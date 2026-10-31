// Viento animado (fase 2 P3, GRID-003): partículas que avanza la GPU con el viento de un modelo.
// Código propio inspirado en mapbox/webgl-wind (ISC, © Mapbox; THIRD_PARTY_NOTICES.md): el estado de cada partícula
// (posición, edad) vive en una textura que un shader avanza con la malla de viento, y otro shader las dibuja.
// Diferencias: WebGL2 con texturas float; sin rastro en pantalla (cada partícula es un trazo corto en la dirección del
// viento, así nada se emborrona al mover la cámara), y la proyección la pone el motor: MapLibre con su `projectTile`
// (también en globo) o Cesium con la matriz de su cámara. Las partículas solo nacen en la parte visible de la malla.

const QUAD_VS = `#version 300 es
void main() { vec2 p = vec2((gl_VertexID << 1) & 2, gl_VertexID & 2); gl_Position = vec4(p * 2.0 - 1.0, 0.0, 1.0); }`;

// Malla → textura: los centros de las celdas van de 0 a 1 en cada eje (de oeste a este y de norte a sur)
const COMMON = `
uniform sampler2D u_state;
uniform sampler2D u_wind;
uniform vec4 u_tex;     // de 0..1 (centros de la malla) a coordenadas de textura: escala y desplazamiento en x e y
uniform vec4 u_geo;     // oeste, norte, ancho y alto de la malla en grados
vec3 windAt(vec2 p) { return texture(u_wind, vec2(p.x * u_tex.x + u_tex.y, p.y * u_tex.z + u_tex.w)).rgb; }
// Metros → grados en cada eje, a esa latitud
vec2 degPerMeter(float latDeg) { return vec2(1.0 / (111320.0 * max(cos(radians(latDeg)), 0.05)), 1.0 / 110574.0); }
`;

const UPDATE_FS = `#version 300 es
precision highp float;
precision highp sampler2D;
${COMMON}
uniform vec4 u_spawn;   // dónde nacen (0..1): x0, y0, x1, y1
uniform float u_step;   // metros que avanza cada m/s de viento en este fotograma
uniform float u_seed;
uniform float u_drop;
uniform float u_frozen; // 1: movimiento reducido (no avanzan; solo se recolocan si salen de la vista)
out vec4 o;
float rand(vec2 co) { float t = dot(vec2(12.9898, 78.233), co); return fract(sin(t) * (4375.85453 + t)); }
void main() {
  vec4 st = texelFetch(u_state, ivec2(gl_FragCoord.xy), 0);
  vec2 p = st.xy;
  vec3 w = windAt(p);
  vec2 d = w.rg * degPerMeter(u_geo.y - p.y * u_geo.w) / u_geo.zw * vec2(1.0, -1.0) * u_step;
  vec2 np = p + d * (1.0 - u_frozen);
  float age = st.z + 1.0;
  vec2 seed = (gl_FragCoord.xy + u_seed) * 0.0013 + st.w;
  bool outside = np.x < u_spawn.x || np.x > u_spawn.z || np.y < u_spawn.y || np.y > u_spawn.w || w.b < 0.5;
  bool expired = u_frozen < 0.5 && (age > 240.0 || rand(seed) < u_drop + length(w.rg) * 0.0004);
  if (outside || expired) {
    np = vec2(mix(u_spawn.x, u_spawn.z, rand(seed + 1.3)), mix(u_spawn.y, u_spawn.w, rand(seed + 2.1)));
    age = u_frozen > 0.5 ? 40.0 : 0.0;
  }
  o = vec4(np, age, st.w);
}`;

// Dibujo: dos vértices por partícula (cabeza y cola) sin búferes; la cola, hacia atrás en la dirección del viento
const DRAW_MAIN = `
${COMMON}
uniform int u_size;
uniform float u_tail;   // metros de cola por cada m/s
out float v_a;
out vec3 v_c;
void main() {
  int i = gl_VertexID >> 1;
  bool tail = (gl_VertexID & 1) == 1;
  vec4 st = texelFetch(u_state, ivec2(i % u_size, i / u_size), 0);
  vec3 w = windAt(st.xy);
  vec2 ll = vec2(u_geo.x + st.x * u_geo.z, u_geo.y - st.y * u_geo.w);
  float speed = length(w.rg);
  if (tail) ll -= w.rg * degPerMeter(ll.y) * u_tail;
  float fade = smoothstep(0.0, 12.0, st.z) * step(0.5, w.b);
  v_a = (tail ? 0.0 : 1.0) * fade * mix(0.5, 0.95, clamp(speed / 15.0, 0.0, 1.0));
  v_c = mix(vec3(0.78, 0.9, 1.0), vec3(1.0, 1.0, 0.86), clamp(speed / 20.0, 0.0, 1.0));
  gl_Position = project(ll);
}`;

const DRAW_FS = `#version 300 es
precision mediump float;
uniform float u_opacity;
in float v_a;
in vec3 v_c;
out vec4 o;
void main() { float a = v_a * u_opacity; o = vec4(v_c * a, a); }`;

/** Proyección de MapLibre (Mercator o globo): su preludio da `projectTile` sobre coordenadas Mercator 0..1. */
export const MAPLIBRE_PROJECT = `
vec4 project(vec2 ll) {
  float y = clamp(ll.y, -85.0, 85.0);
  return projectTile(vec2((ll.x + 180.0) / 360.0, 0.5 - log(tan(PI * 0.25 + radians(y) * 0.5)) / (2.0 * PI)));
}`;
/** Proyección para Cesium: elipsoide WGS84 relativo al ojo (precisión de float) y lo de detrás del horizonte, fuera. */
export const CESIUM_PROJECT = `
uniform mat4 u_mvp;     // proyección × vista × traslación al ojo
uniform vec3 u_eye;
vec4 project(vec2 ll) {
  float lon = radians(ll.x), lat = radians(ll.y), sl = sin(lat);
  float n = 6378137.0 / sqrt(1.0 - 0.00669437999014 * sl * sl);
  vec3 p = vec3(n * cos(lat) * cos(lon), n * cos(lat) * sin(lon), n * (1.0 - 0.00669437999014) * sl);
  if (dot(p, u_eye - p) < 0.0) return vec4(2.0, 2.0, 2.0, 1.0);
  return u_mvp * vec4(p - u_eye, 1.0);
}`;

function compile(gl, vs, fs) {
  const prog = gl.createProgram();
  for (const [type, src] of [[gl.VERTEX_SHADER, vs], [gl.FRAGMENT_SHADER, fs]]) {
    const sh = gl.createShader(type);
    gl.shaderSource(sh, src);
    gl.compileShader(sh);
    if (!gl.getShaderParameter(sh, gl.COMPILE_STATUS)) throw new Error(`viento: ${gl.getShaderInfoLog(sh)}`);
    gl.attachShader(prog, sh);
  }
  gl.linkProgram(prog);
  if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) throw new Error(`viento: ${gl.getProgramInfoLog(prog)}`);
  const loc = {};
  const n = gl.getProgramParameter(prog, gl.ACTIVE_UNIFORMS);
  for (let i = 0; i < n; i++) { const { name } = gl.getActiveUniform(prog, i); loc[name] = gl.getUniformLocation(prog, name); }
  return { prog, loc };
}

/**
 * Partículas de viento sobre un contexto WebGL2. Devuelve null si el navegador no puede escribir en texturas float.
 * `count` partículas (por defecto 50.176 = 224²). Uso: setField(campo) → en cada fotograma step(…) y draw(…).
 */
export function createWind(gl, { count = 50176 } = {}) {
  if (!(gl instanceof WebGL2RenderingContext) || !gl.getExtension("EXT_color_buffer_float")) return null;
  const size = Math.ceil(Math.sqrt(count)), n = size * size;
  const update = compile(gl, QUAD_VS, UPDATE_FS);
  const draws = new Map();     // variante de proyección → programa
  const stateTex = [], fbo = [];
  const init = new Float32Array(n * 4);
  for (let i = 0; i < n; i++) init.set([Math.random(), Math.random(), Math.random() * 240, Math.random() * 100], i * 4);
  for (let k = 0; k < 2; k++) {
    stateTex[k] = gl.createTexture();
    gl.bindTexture(gl.TEXTURE_2D, stateTex[k]);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA32F, size, size, 0, gl.RGBA, gl.FLOAT, init);
    for (const p of [gl.TEXTURE_MIN_FILTER, gl.TEXTURE_MAG_FILTER]) gl.texParameteri(gl.TEXTURE_2D, p, gl.NEAREST);
    fbo[k] = gl.createFramebuffer();
    gl.bindFramebuffer(gl.FRAMEBUFFER, fbo[k]);
    gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, stateTex[k], 0);
  }
  gl.bindFramebuffer(gl.FRAMEBUFFER, null);
  let cur = 0, windTex = null, field = null, seed = 0;

  const bindCommon = (loc) => {
    gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, stateTex[cur]); gl.uniform1i(loc.u_state, 0);
    gl.activeTexture(gl.TEXTURE1); gl.bindTexture(gl.TEXTURE_2D, windTex); gl.uniform1i(loc.u_wind, 1);
    const { nx, ny, bbox: [w, s, e, nn] } = field;
    gl.uniform4f(loc.u_tex, (nx - 1) / nx, 0.5 / nx, (ny - 1) / ny, 0.5 / ny);
    gl.uniform4f(loc.u_geo, w, nn, e - w, nn - s);
  };

  return {
    count: n,
    get field() { return field; },
    /** Campo de viento: { key, bbox: [oeste, sur, este, norte] de los centros, nx, ny, u, v } (de norte a sur; NaN = sin dato). */
    setField(f) {
      if (!f) { field = null; return; }
      if (field?.key === f.key && windTex) return;
      const data = new Float32Array(f.nx * f.ny * 4);
      for (let i = 0; i < f.nx * f.ny; i++) {
        const u = f.u[i], v = f.v[i], ok = Number.isFinite(u) && Number.isFinite(v);
        data[i * 4] = ok ? u : 0; data[i * 4 + 1] = ok ? v : 0; data[i * 4 + 2] = ok ? 1 : 0; data[i * 4 + 3] = 1;
      }
      windTex ||= gl.createTexture();
      gl.bindTexture(gl.TEXTURE_2D, windTex);
      gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, false);
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA16F, f.nx, f.ny, 0, gl.RGBA, gl.FLOAT, data);
      for (const p of [gl.TEXTURE_MIN_FILTER, gl.TEXTURE_MAG_FILTER]) gl.texParameteri(gl.TEXTURE_2D, p, gl.LINEAR);
      for (const p of [gl.TEXTURE_WRAP_S, gl.TEXTURE_WRAP_T]) gl.texParameteri(gl.TEXTURE_2D, p, gl.CLAMP_TO_EDGE);
      field = f;
    },
    /** Avanza un fotograma. `spawn`: parte visible de la malla en 0..1; `meters`: metros por cada m/s. */
    step({ spawn, meters, frozen }) {
      if (!field || !windTex) return;
      const prev = gl.getParameter(gl.FRAMEBUFFER_BINDING), vp = gl.getParameter(gl.VIEWPORT);
      gl.bindFramebuffer(gl.FRAMEBUFFER, fbo[1 - cur]);
      gl.viewport(0, 0, size, size);
      gl.disable(gl.BLEND); gl.disable(gl.DEPTH_TEST); gl.disable(gl.STENCIL_TEST); gl.disable(gl.SCISSOR_TEST);
      gl.colorMask(true, true, true, true);
      gl.bindVertexArray(null);
      gl.useProgram(update.prog);
      bindCommon(update.loc);
      gl.uniform4f(update.loc.u_spawn, ...spawn);
      gl.uniform1f(update.loc.u_step, frozen ? 0 : meters);
      gl.uniform1f(update.loc.u_seed, (seed = (seed + 1) % 9973));
      gl.uniform1f(update.loc.u_drop, 0.003);
      gl.uniform1f(update.loc.u_frozen, frozen ? 1 : 0);
      gl.drawArrays(gl.TRIANGLES, 0, 3);
      gl.bindFramebuffer(gl.FRAMEBUFFER, prev);
      gl.viewport(vp[0], vp[1], vp[2], vp[3]);
      cur = 1 - cur;
    },
    /** Dibuja con una proyección: `variant` (clave), `header` (preludio GLSL con `project(ll)`) y `uniforms(loc)`. */
    draw({ variant, header, uniforms, tail, opacity = 0.9 }) {
      if (!field || !windTex) return;
      if (!draws.has(variant)) draws.set(variant, compile(gl,
        `#version 300 es\nprecision highp float;\nprecision highp sampler2D;\n${header}\n${DRAW_MAIN}`, DRAW_FS));
      const { prog, loc } = draws.get(variant);
      gl.bindVertexArray(null);
      gl.useProgram(prog);
      bindCommon(loc);
      gl.uniform1i(loc.u_size, size);
      gl.uniform1f(loc.u_tail, tail);
      gl.uniform1f(loc.u_opacity, opacity);
      uniforms(loc);
      gl.disable(gl.DEPTH_TEST); gl.disable(gl.STENCIL_TEST); gl.disable(gl.CULL_FACE);
      gl.enable(gl.BLEND); gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
      gl.drawArrays(gl.LINES, 0, n * 2);
    },
    destroy() {
      for (const t of [...stateTex, windTex]) if (t) gl.deleteTexture(t);
      for (const f of fbo) gl.deleteFramebuffer(f);
      gl.deleteProgram(update.prog);
      for (const { prog } of draws.values()) gl.deleteProgram(prog);
    },
  };
}

/** Parte visible de la malla en 0..1 ([x0, y0, x1, y1], y desde el norte), o null si no se ve nada. */
export function spawnRect(bbox, view) {
  const [w, s, e, n] = bbox, [vw, vs, ve, vn] = view;
  const x0 = Math.max(0, (vw - w) / (e - w)), x1 = Math.min(1, (ve - w) / (e - w));
  const y0 = Math.max(0, (n - vn) / (n - s)), y1 = Math.min(1, (n - vs) / (n - s));
  return x1 > x0 && y1 > y0 ? [x0, y0, x1, y1] : null;
}
