import { useEffect, useRef } from 'react'

type EvidenceFlowCanvasProps = {
  className?: string
  variant?: 'hero' | 'panel'
}

type FlowTarget = {
  framebuffer: WebGLFramebuffer
  texture: WebGLTexture
}

type GridPoint = {
  restX: number
  restY: number
  vx: number
  vy: number
  x: number
  y: number
}

function seededValue(seed: number): number {
  const value = Math.sin(seed * 12.9898) * 43758.5453
  return value - Math.floor(value)
}

const VERTEX_SHADER = `#version 300 es
in vec2 a_position;
out vec2 v_uv;

void main() {
  v_uv = a_position * 0.5 + 0.5;
  gl_Position = vec4(a_position, 0.0, 1.0);
}`

const FLOW_SHADER = `#version 300 es
precision mediump float;

in vec2 v_uv;
uniform sampler2D u_previous;
uniform vec2 u_pointer;
uniform vec2 u_velocity;
uniform float u_radius;
uniform float u_strength;
uniform float u_decay;
out vec4 out_color;

void main() {
  vec4 previous = texture(u_previous, v_uv);
  previous.r *= u_decay;
  previous.gb = mix(vec2(0.5), previous.gb, u_decay);

  vec2 delta = v_uv - u_pointer;
  float influence = exp(-dot(delta, delta) / max(u_radius * u_radius * 0.5, 0.0001));
  influence = max(influence - 0.01, 0.0);

  float speed = length(u_velocity);
  float energy = u_strength * (0.3 + min(speed * 3.0, 0.7));
  previous.r = max(previous.r, influence * energy);

  float directionMix = influence * min(energy, 0.4) * 0.3;
  vec2 encodedVelocity = clamp(u_velocity * 2.0 + 0.5, 0.0, 1.0);
  previous.gb = mix(previous.gb, encodedVelocity, directionMix);
  out_color = previous;
}`

const FIELD_SHADER = `#version 300 es
precision mediump float;

in vec2 v_uv;
uniform sampler2D u_flow;
uniform vec2 u_resolution;
uniform vec2 u_light;
uniform float u_time;
uniform float u_panel;
out vec4 out_color;

vec3 mod289v3(vec3 value) {
  return value - floor(value * (1.0 / 289.0)) * 289.0;
}

vec4 mod289v4(vec4 value) {
  return value - floor(value * (1.0 / 289.0)) * 289.0;
}

vec4 permute(vec4 value) {
  return mod289v4(((value * 34.0) + 1.0) * value);
}

vec4 taylorInverseSqrt(vec4 value) {
  return 1.79284291400159 - 0.85373472095314 * value;
}

float simplexNoise(vec3 point) {
  const vec2 c = vec2(1.0 / 6.0, 1.0 / 3.0);
  const vec4 d = vec4(0.0, 0.5, 1.0, 2.0);
  vec3 cell = floor(point + dot(point, c.yyy));
  vec3 x0 = point - cell + dot(cell, c.xxx);
  vec3 greater = step(x0.yzx, x0.xyz);
  vec3 lower = 1.0 - greater;
  vec3 i1 = min(greater.xyz, lower.zxy);
  vec3 i2 = max(greater.xyz, lower.zxy);
  vec3 x1 = x0 - i1 + c.xxx;
  vec3 x2 = x0 - i2 + c.yyy;
  vec3 x3 = x0 - d.yyy;
  cell = mod289v3(cell);
  vec4 permutation = permute(
    permute(
      permute(cell.z + vec4(0.0, i1.z, i2.z, 1.0))
      + cell.y + vec4(0.0, i1.y, i2.y, 1.0)
    ) + cell.x + vec4(0.0, i1.x, i2.x, 1.0)
  );
  float inverseSeven = 0.142857142857;
  vec3 ns = inverseSeven * d.wyz - d.xzx;
  vec4 j = permutation - 49.0 * floor(permutation * ns.z * ns.z);
  vec4 xBase = floor(j * ns.z);
  vec4 yBase = floor(j - 7.0 * xBase);
  vec4 x = xBase * ns.x + ns.yyyy;
  vec4 y = yBase * ns.x + ns.yyyy;
  vec4 h = 1.0 - abs(x) - abs(y);
  vec4 b0 = vec4(x.xy, y.xy);
  vec4 b1 = vec4(x.zw, y.zw);
  vec4 s0 = floor(b0) * 2.0 + 1.0;
  vec4 s1 = floor(b1) * 2.0 + 1.0;
  vec4 sh = -step(h, vec4(0.0));
  vec4 a0 = b0.xzyw + s0.xzyw * sh.xxyy;
  vec4 a1 = b1.xzyw + s1.xzyw * sh.zzww;
  vec3 p0 = vec3(a0.xy, h.x);
  vec3 p1 = vec3(a0.zw, h.y);
  vec3 p2 = vec3(a1.xy, h.z);
  vec3 p3 = vec3(a1.zw, h.w);
  vec4 normalization = taylorInverseSqrt(vec4(
    dot(p0, p0),
    dot(p1, p1),
    dot(p2, p2),
    dot(p3, p3)
  ));
  p0 *= normalization.x;
  p1 *= normalization.y;
  p2 *= normalization.z;
  p3 *= normalization.w;
  vec4 mask = max(
    0.6 - vec4(dot(x0, x0), dot(x1, x1), dot(x2, x2), dot(x3, x3)),
    0.0
  );
  mask *= mask;
  return 42.0 * dot(
    mask * mask,
    vec4(dot(p0, x0), dot(p1, x1), dot(p2, x2), dot(p3, x3))
  );
}

float hash21(vec2 point) {
  vec3 p3 = fract(vec3(point.xyx) * 0.1031);
  p3 += dot(p3, p3.yzx + 33.33);
  return fract((p3.x + p3.y) * p3.z);
}

float singleOctave(vec3 point) {
  return 0.6 * simplexNoise(point);
}

float fluidNoise(vec2 point, float time) {
  float first = singleOctave(vec3(point * 0.6, time * 0.06));
  float second = singleOctave(vec3(point * 0.6 + 5.2, time * 0.06 + 1.3));
  vec2 firstWarp = vec2(first, second) * 0.6;
  return singleOctave(vec3((point + firstWarp) * 0.5, time * 0.04));
}

void main() {
  vec2 uv = v_uv;
  float aspect = u_resolution.x / max(u_resolution.y, 1.0);
  float time = u_time * 0.28;
  vec2 baseField = vec2(uv.x * aspect, uv.y) * 1.77;
  vec2 field = baseField + vec2(-1.24, -0.48);

  vec4 flow = texture(u_flow, uv);
  float influence = flow.r;
  vec2 flowDirection = (flow.gb - 0.5) * 2.0;
  field += flowDirection * influence * 1.76;

  float swirlAngle = influence * 2.0;
  float cosine = cos(swirlAngle);
  float sine = sin(swirlAngle);
  vec2 delta = field - baseField;
  field += (mat2(cosine, sine, -sine, cosine) * delta - delta) * influence;

  vec2 curledField = field + vec2(
    sin(field.y * 1.35 + time * 0.035),
    cos(field.x * 1.18 - time * 0.028)
  ) * 0.034;
  float fluid = fluidNoise(curledField, time);
  float swirl = simplexNoise(vec3(curledField * 0.8 + fluid * 1.5, time * 0.035)) * 0.5 + 0.5;
  float normalizedFluid = fluid * 0.5 + 0.5;

  vec3 black = vec3(0.0);
  vec3 deepCobalt = vec3(0.102, 0.220, 0.439);
  vec3 clearBlue = vec3(0.125, 0.290, 0.494);
  vec3 warmSilver = vec3(0.933, 0.847, 0.667);
  vec3 color = mix(black, deepCobalt, smoothstep(0.20, 0.50, normalizedFluid));
  color = mix(color, clearBlue, smoothstep(0.35, 0.65, normalizedFluid + swirl * 0.25));
  color = mix(
    color,
    warmSilver,
    smoothstep(0.60, 0.85, swirl) * (0.55 - u_panel * 0.20)
  );
  color = mix(color, black, smoothstep(0.50, 0.80, normalizedFluid * swirl) * 0.35);

  float glow = smoothstep(0.0, 0.8, influence);
  float glowNoise = mix(normalizedFluid, swirl, 0.62);
  float glowDistance = smoothstep(0.0, 1.0, influence);
  vec3 glowColor = mix(vec3(0.176, 0.267, 0.545), vec3(0.325, 0.553, 0.792), glowDistance);
  glowColor = mix(glowColor, vec3(1.0, 0.969, 0.820), glowDistance * glowNoise);
  color = mix(color, glowColor, glow * 0.13);

  vec2 flowOffset = (curledField - field) * u_resolution.y;
  float grain = hash21(floor((gl_FragCoord.xy + flowOffset) / 5.0)) * 2.0 - 1.0;
  color += grain * 0.005;

  float luminance = dot(color, vec3(0.299, 0.587, 0.114));
  float bloom = smoothstep(0.43, 0.79, luminance);
  color += (color * 0.85 + vec3(0.15, 0.145, 0.13)) * bloom * 0.40;

  float lightDistance = length((uv - u_light) * vec2(aspect, 1.0));
  float lightCore = exp(-lightDistance * lightDistance * 4.5);
  float lightHalo = exp(-lightDistance * 1.8);
  color += vec3(1.0, 0.97, 0.90) * lightCore * (0.14 - u_panel * 0.05);
  color += vec3(0.72, 0.80, 1.0) * lightHalo * (0.20 - u_panel * 0.06);

  float vignette = 1.0 - smoothstep(0.35, 0.75, length(uv - 0.5));
  color = mix(color * 0.62, color, vignette);
  float verticalAlpha = mix(min(uv.y / 0.91, 1.0), 1.0, u_panel);
  out_color = vec4(color, verticalAlpha);
}`

const BRAND_VERTEX_SHADER = `#version 300 es
precision highp float;

in vec2 a_corner;
in vec2 a_target;
in vec2 a_scatter;
in float a_tone;
in float a_seed;

uniform vec2 u_resolution;
uniform vec2 u_center;
uniform vec2 u_mouse;
uniform float u_size;
uniform float u_pixel_ratio;
uniform float u_time;
uniform float u_assembly;
uniform float u_mouse_radius;
uniform float u_mouse_strength;
uniform float u_light_x;
uniform float u_scroll;

out float v_tone;
out float v_light;
out float v_seed;
out float v_glow;

void main() {
  float assembly = smoothstep(0.0, 1.0, u_assembly);
  vec2 target = u_center + a_target * u_size;
  vec2 center = mix(target + a_scatter * u_size, target, assembly);

  // Loosen the silhouette into its source field while the hero leaves.
  float scrollScatter = 1.6 * min(1.0, 1.5 * u_scroll);
  float edgeBias = mix(0.5, 1.0, a_seed);
  center += a_scatter * u_size * scrollScatter * edgeBias;

  if (assembly > 0.8 && u_mouse_strength > 0.001) {
    vec2 toMouse = center - u_mouse;
    float mouseDistance = length(toMouse);
    if (mouseDistance < u_mouse_radius && mouseDistance > 0.1) {
      float falloff = 1.0 - mouseDistance / u_mouse_radius;
      float force = falloff * falloff * falloff * u_mouse_strength;
      vec2 radial = toMouse / mouseDistance;
      float noiseAngle = sin(a_seed * 41.37 + u_time * 0.5) * 4.8;
      float cosine = cos(noiseAngle);
      float sine = sin(noiseAngle);
      vec2 pushDirection = vec2(
        radial.x * cosine - radial.y * sine,
        radial.x * sine + radial.y * cosine
      );
      center += pushDirection * force * u_mouse_radius * 0.82;
    }
  }

  float loose = assembly * (0.38 + a_seed * 0.62);
  center.x += sin(u_time * 0.50 + a_seed * 18.0) * 0.86 * loose * u_pixel_ratio;
  center.y += cos(u_time * 0.42 + a_seed * 23.0) * 0.74 * loose * u_pixel_ratio;

  float scaleRandom = fract(sin(a_seed * 91.73 + 3.17) * 43758.5453);
  float scaleVariation = 0.5 + scaleRandom;
  float tileSize = 1.20 * scaleVariation * u_pixel_ratio;
  vec2 position = center + a_corner * tileSize * 2.0;
  vec2 clip = position / u_resolution * 2.0 - 1.0;
  gl_Position = vec4(clip.x, -clip.y, 0.0, 1.0);

  vec2 normalizedCenter = center / u_resolution;
  float normalizedLightDistance = length(
    (normalizedCenter - vec2(u_light_x, 0.20)) * vec2(1.28, 1.0)
  );
  float lit = clamp(1.0 - normalizedLightDistance / 0.76, 0.0, 1.0);
  v_light = mix(0.28, 2.55, lit * lit);
  v_tone = a_tone;
  v_seed = a_seed;
  v_glow = smoothstep(0.62, 0.0, length((center - u_center) / u_size))
    * 0.22 * assembly;
}`

const BRAND_FRAGMENT_SHADER = `#version 300 es
precision highp float;

in float v_tone;
in float v_light;
in float v_seed;
in float v_glow;
uniform float u_time;
uniform float u_assembly;
uniform float u_scroll;
out vec4 out_color;

void main() {
  float baseAlpha = mix(0.45, 0.75, u_assembly);
  float shimmer = sin(u_time * 1.5 + v_seed * 31.0) * 0.10 + 0.90;
  float alpha = v_tone * (baseAlpha + v_glow) * shimmer * min(v_light, 1.0);
  vec3 color = (vec3(0.75, 0.80, 0.90) + v_glow * vec3(0.20, 0.30, 0.50))
    * v_light;
  color = mix(
    color,
    color * vec3(1.07, 1.02, 0.94),
    clamp(v_light - 1.0, 0.0, 1.0)
  );
  color *= max(0.0, 1.0 - 1.5 * u_scroll);
  out_color = vec4(color, alpha);
}`

function compileShader(
  context: WebGL2RenderingContext,
  type: number,
  source: string,
): WebGLShader | null {
  const shader = context.createShader(type)
  if (!shader) return null

  context.shaderSource(shader, source)
  context.compileShader(shader)
  if (context.getShaderParameter(shader, context.COMPILE_STATUS)) return shader

  console.warn('ARTIFEX marketing shader did not compile.', context.getShaderInfoLog(shader))
  context.deleteShader(shader)
  return null
}

function createProgram(
  context: WebGL2RenderingContext,
  fragmentSource: string,
  vertexSource = VERTEX_SHADER,
): WebGLProgram | null {
  const vertex = compileShader(context, context.VERTEX_SHADER, vertexSource)
  const fragment = compileShader(context, context.FRAGMENT_SHADER, fragmentSource)
  if (!vertex || !fragment) return null

  const program = context.createProgram()
  if (!program) return null
  context.attachShader(program, vertex)
  context.attachShader(program, fragment)
  context.linkProgram(program)
  context.deleteShader(vertex)
  context.deleteShader(fragment)

  if (context.getProgramParameter(program, context.LINK_STATUS)) return program
  console.warn('ARTIFEX marketing shader program did not link.', context.getProgramInfoLog(program))
  context.deleteProgram(program)
  return null
}

function createFlowTarget(
  context: WebGL2RenderingContext,
  width: number,
  height: number,
): FlowTarget | null {
  const texture = context.createTexture()
  const framebuffer = context.createFramebuffer()
  if (!texture || !framebuffer) return null

  const initial = new Uint8Array(width * height * 4)
  for (let index = 0; index < width * height; index += 1) {
    initial[index * 4] = 0
    initial[index * 4 + 1] = 128
    initial[index * 4 + 2] = 128
    initial[index * 4 + 3] = 255
  }

  context.bindTexture(context.TEXTURE_2D, texture)
  context.texImage2D(
    context.TEXTURE_2D,
    0,
    context.RGBA,
    width,
    height,
    0,
    context.RGBA,
    context.UNSIGNED_BYTE,
    initial,
  )
  context.texParameteri(context.TEXTURE_2D, context.TEXTURE_MIN_FILTER, context.LINEAR)
  context.texParameteri(context.TEXTURE_2D, context.TEXTURE_MAG_FILTER, context.LINEAR)
  context.texParameteri(context.TEXTURE_2D, context.TEXTURE_WRAP_S, context.CLAMP_TO_EDGE)
  context.texParameteri(context.TEXTURE_2D, context.TEXTURE_WRAP_T, context.CLAMP_TO_EDGE)
  context.bindFramebuffer(context.FRAMEBUFFER, framebuffer)
  context.framebufferTexture2D(
    context.FRAMEBUFFER,
    context.COLOR_ATTACHMENT0,
    context.TEXTURE_2D,
    texture,
    0,
  )
  context.bindFramebuffer(context.FRAMEBUFFER, null)
  return { framebuffer, texture }
}

function FluidField({ variant }: { variant: 'hero' | 'panel' }) {
  const canvasRef = useRef<HTMLCanvasElement>(null)

  useEffect(() => {
    const canvas = canvasRef.current
    if (!canvas || /jsdom/i.test(window.navigator.userAgent)) return

    const gl = canvas.getContext('webgl2', {
      alpha: true,
      antialias: false,
      premultipliedAlpha: false,
      powerPreference: 'high-performance',
    })
    if (!gl) return

    const flowProgram = createProgram(gl, FLOW_SHADER)
    const fieldProgram = createProgram(gl, FIELD_SHADER)
    const buffer = gl.createBuffer()
    if (!flowProgram || !fieldProgram || !buffer) return

    gl.bindBuffer(gl.ARRAY_BUFFER, buffer)
    gl.bufferData(
      gl.ARRAY_BUFFER,
      new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]),
      gl.STATIC_DRAW,
    )
    gl.disable(gl.DEPTH_TEST)

    const flowUniforms = {
      decay: gl.getUniformLocation(flowProgram, 'u_decay'),
      pointer: gl.getUniformLocation(flowProgram, 'u_pointer'),
      previous: gl.getUniformLocation(flowProgram, 'u_previous'),
      radius: gl.getUniformLocation(flowProgram, 'u_radius'),
      strength: gl.getUniformLocation(flowProgram, 'u_strength'),
      velocity: gl.getUniformLocation(flowProgram, 'u_velocity'),
    }
    const fieldUniforms = {
      flow: gl.getUniformLocation(fieldProgram, 'u_flow'),
      light: gl.getUniformLocation(fieldProgram, 'u_light'),
      panel: gl.getUniformLocation(fieldProgram, 'u_panel'),
      resolution: gl.getUniformLocation(fieldProgram, 'u_resolution'),
      time: gl.getUniformLocation(fieldProgram, 'u_time'),
    }

    const bindGeometry = (program: WebGLProgram) => {
      gl.bindBuffer(gl.ARRAY_BUFFER, buffer)
      const location = gl.getAttribLocation(program, 'a_position')
      gl.enableVertexAttribArray(location)
      gl.vertexAttribPointer(location, 2, gl.FLOAT, false, 0, 0)
    }

    const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches
    const coarsePointer = window.matchMedia('(hover: none), (pointer: coarse)').matches
    const pointer = {
      smoothX: 0.52,
      smoothY: 0.48,
      svx: 0,
      svy: 0,
      x: 0.52,
      y: 0.48,
    }
    let width = 1
    let height = 1
    let flowWidth = 1
    let flowHeight = 1
    let targets: [FlowTarget, FlowTarget] | null = null
    let targetIndex = 0
    let frame = 0
    let visible = true
    let inViewport = true
    let pausedByScroll = variant === 'hero'
      && window.scrollY >= window.innerHeight * 0.62
    let lastPointerAt = 0
    let previousFrame = 0

    const destroyTargets = () => {
      targets?.forEach((target) => {
        gl.deleteFramebuffer(target.framebuffer)
        gl.deleteTexture(target.texture)
      })
      targets = null
    }

    const resize = () => {
      const rect = canvas.getBoundingClientRect()
      const densityLimit = variant === 'hero' ? 1 : 0.85
      const pixelBudget = variant === 'hero' ? 650_000 : 420_000
      const pixelBudgetDensity = Math.sqrt(
        pixelBudget / Math.max(rect.width * rect.height, 1),
      )
      const density = Math.min(
        window.devicePixelRatio || 1,
        densityLimit,
        pixelBudgetDensity,
      )
      const nextWidth = Math.max(Math.round(rect.width * density), 1)
      const nextHeight = Math.max(Math.round(rect.height * density), 1)
      if (nextWidth === width && nextHeight === height && targets) return

      width = nextWidth
      height = nextHeight
      canvas.width = width
      canvas.height = height
      flowWidth = Math.max(Math.round(width / 4), 1)
      flowHeight = Math.max(Math.round(height / 4), 1)
      destroyTargets()
      const first = createFlowTarget(gl, flowWidth, flowHeight)
      const second = createFlowTarget(gl, flowWidth, flowHeight)
      targets = first && second ? [first, second] : null
      targetIndex = 0
    }

    const updatePointer = (event: PointerEvent) => {
      if (event.pointerType === 'touch') return
      const rect = canvas.getBoundingClientRect()
      pointer.x = (event.clientX - rect.left) / Math.max(rect.width, 1)
      pointer.y = 1 - (event.clientY - rect.top) / Math.max(rect.height, 1)
      lastPointerAt = window.performance.now()
    }

    const render = (timestamp: number) => {
      frame = visible && !reducedMotion ? window.requestAnimationFrame(render) : 0
      const targetFps = timestamp - lastPointerAt < 1200 ? 30 : 20
      const frameInterval = 1000 / targetFps
      if (!targets || timestamp - previousFrame < frameInterval) return
      previousFrame = timestamp - ((timestamp - previousFrame) % frameInterval)

      pointer.smoothX += (pointer.x - pointer.smoothX) * 0.1
      pointer.smoothY += (pointer.y - pointer.smoothY) * 0.1
      pointer.svx += ((pointer.x - pointer.smoothX) * 0.5 - pointer.svx) * 0.2
      pointer.svy += ((pointer.y - pointer.smoothY) * 0.5 - pointer.svy) * 0.2

      const previous = targets[targetIndex]
      const next = targets[1 - targetIndex]
      targetIndex = 1 - targetIndex

      gl.bindFramebuffer(gl.FRAMEBUFFER, next.framebuffer)
      gl.viewport(0, 0, flowWidth, flowHeight)
      gl.useProgram(flowProgram)
      bindGeometry(flowProgram)
      gl.activeTexture(gl.TEXTURE0)
      gl.bindTexture(gl.TEXTURE_2D, previous.texture)
      gl.uniform1i(flowUniforms.previous, 0)
      gl.uniform2f(flowUniforms.pointer, pointer.smoothX, pointer.smoothY)
      gl.uniform2f(flowUniforms.velocity, pointer.svx, pointer.svy)
      gl.uniform1f(flowUniforms.radius, variant === 'hero' ? 0.09 : 0.12)
      gl.uniform1f(flowUniforms.strength, coarsePointer || reducedMotion ? 0 : 1.8)
      gl.uniform1f(flowUniforms.decay, 0.925)
      gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4)

      gl.bindFramebuffer(gl.FRAMEBUFFER, null)
      gl.viewport(0, 0, width, height)
      gl.useProgram(fieldProgram)
      bindGeometry(fieldProgram)
      gl.activeTexture(gl.TEXTURE0)
      gl.bindTexture(gl.TEXTURE_2D, next.texture)
      gl.uniform1i(fieldUniforms.flow, 0)
      gl.uniform2f(fieldUniforms.resolution, width, height)
      gl.uniform2f(
        fieldUniforms.light,
        0.89 + (pointer.smoothX - 0.89) * 0.63,
        0.46,
      )
      gl.uniform1f(fieldUniforms.time, timestamp / 1000)
      gl.uniform1f(fieldUniforms.panel, variant === 'panel' ? 1 : 0)
      gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4)
    }

    const start = () => {
      visible = true
      if (frame === 0) frame = window.requestAnimationFrame(render)
    }
    const stop = () => {
      visible = false
      if (frame !== 0) window.cancelAnimationFrame(frame)
      frame = 0
    }

    const syncPlayback = () => {
      if (inViewport && !document.hidden && !pausedByScroll) start()
      else stop()
    }

    const updateScrollPlayback = () => {
      if (variant !== 'hero') return
      const nextPaused = window.scrollY >= window.innerHeight * 0.62
      if (nextPaused === pausedByScroll) return
      pausedByScroll = nextPaused
      syncPlayback()
    }

    const visibilityObserver = typeof IntersectionObserver === 'undefined'
      ? null
      : new IntersectionObserver(([entry]) => {
        inViewport = Boolean(entry?.isIntersecting)
        syncPlayback()
      }, { rootMargin: '100px' })
    const resizeObserver = typeof ResizeObserver === 'undefined'
      ? null
      : new ResizeObserver(resize)

    visibilityObserver?.observe(canvas)
    resizeObserver?.observe(canvas)
    window.addEventListener('pointermove', updatePointer, { passive: true })
    if (variant === 'hero') {
      window.addEventListener('scroll', updateScrollPlayback, { passive: true })
    }
    if (!resizeObserver) window.addEventListener('resize', resize)
    document.addEventListener('visibilitychange', syncPlayback)
    resize()
    syncPlayback()

    return () => {
      stop()
      visibilityObserver?.disconnect()
      resizeObserver?.disconnect()
      window.removeEventListener('pointermove', updatePointer)
      if (variant === 'hero') {
        window.removeEventListener('scroll', updateScrollPlayback)
      }
      if (!resizeObserver) window.removeEventListener('resize', resize)
      document.removeEventListener('visibilitychange', syncPlayback)
      destroyTargets()
      gl.deleteBuffer(buffer)
      gl.deleteProgram(flowProgram)
      gl.deleteProgram(fieldProgram)
    }
  }, [variant])

  return <canvas ref={canvasRef} className="evidence-flow__fluid" />
}

function ParticleGrid({ variant }: { variant: 'hero' | 'panel' }) {
  const canvasRef = useRef<HTMLCanvasElement>(null)

  useEffect(() => {
    const canvas = canvasRef.current
    if (!canvas || /jsdom/i.test(window.navigator.userAgent)) return
    const context = canvas.getContext('2d')
    if (!context) return

    const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches
    const coarsePointer = window.matchMedia('(hover: none), (pointer: coarse)').matches
    if (coarsePointer) return
    const spacing = variant === 'hero' ? 68 : 62
    const radius = variant === 'hero' ? 152 : 118
    const pointer = { x: Number.NaN, y: Number.NaN }
    let points: GridPoint[] = []
    let columns = 0
    let rows = 0
    let width = 1
    let height = 1
    let density = 1
    let frame = 0
    let visible = true
    let pointerDirty = false
    let previousFrame = 0

    const wake = () => {
      if (visible && frame === 0) frame = window.requestAnimationFrame(render)
    }

    const rebuild = () => {
      const rect = canvas.getBoundingClientRect()
      width = Math.max(rect.width, 1)
      height = Math.max(rect.height, 1)
      density = Math.min(window.devicePixelRatio || 1, 1)
      canvas.width = Math.round(width * density)
      canvas.height = Math.round(height * density)
      context.setTransform(density, 0, 0, density, 0, 0)

      columns = Math.ceil(width / spacing) + 1
      rows = Math.ceil(height / spacing) + 1
      const offsetX = (width - (columns - 1) * spacing) / 2
      const offsetY = (height - (rows - 1) * spacing) / 2
      points = []
      for (let row = 0; row < rows; row += 1) {
        for (let column = 0; column < columns; column += 1) {
          const x = offsetX + column * spacing
          const y = offsetY + row * spacing
          points.push({ restX: x, restY: y, vx: 0, vy: 0, x, y })
        }
      }
      previousFrame = 0
      wake()
    }

    const updatePointer = (event: PointerEvent) => {
      if (event.pointerType === 'touch' || coarsePointer || reducedMotion) return
      const rect = canvas.getBoundingClientRect()
      const x = event.clientX - rect.left
      const y = event.clientY - rect.top
      if (x < -radius || y < -radius || x > rect.width + radius || y > rect.height + radius) {
        pointer.x = Number.NaN
        pointer.y = Number.NaN
      } else {
        pointer.x = x
        pointer.y = y
      }
      pointerDirty = true
      wake()
    }

    const clearPointer = () => {
      pointer.x = Number.NaN
      pointer.y = Number.NaN
      pointerDirty = false
      wake()
    }

    const render = (timestamp: number) => {
      frame = 0
      if (!visible) return
      if (timestamp - previousFrame < 1000 / 30) {
        wake()
        return
      }
      previousFrame = timestamp - ((timestamp - previousFrame) % (1000 / 30))
      context.clearRect(0, 0, width, height)
      const applyPointer = pointerDirty
      pointerDirty = false
      let motion = 0

      points.forEach((point) => {
        if (applyPointer && !Number.isNaN(pointer.x) && !Number.isNaN(pointer.y)) {
          const dx = point.x - pointer.x
          const dy = point.y - pointer.y
          const distance = Math.hypot(dx, dy)
          if (distance < radius && distance > 0.1) {
            const force = (1 - distance / radius) * 30
            point.vx += (dx / distance) * force * 0.1
            point.vy += (dy / distance) * force * 0.1
          }
        }

        point.vx += (point.restX - point.x) * 0.05
        point.vy += (point.restY - point.y) * 0.05
        point.vx *= 0.85
        point.vy *= 0.85
        point.x += point.vx
        point.y += point.vy
        motion += Math.abs(point.vx) + Math.abs(point.vy)
          + (Math.abs(point.restX - point.x) + Math.abs(point.restY - point.y)) * 0.01
      })

      context.lineWidth = 0.55
      context.strokeStyle = variant === 'hero'
        ? 'rgba(215, 229, 249, 0.075)'
        : 'rgba(215, 229, 249, 0.055)'
      const connect = (first: GridPoint, second: GridPoint) => {
        const dx = second.x - first.x
        const dy = second.y - first.y
        const distance = Math.hypot(dx, dy)
        if (distance < 18) return
        const unitX = dx / distance
        const unitY = dy / distance
        context.beginPath()
        context.moveTo(first.x + unitX * 9, first.y + unitY * 9)
        context.lineTo(second.x - unitX * 9, second.y - unitY * 9)
        context.stroke()
      }

      for (let row = 0; row < rows; row += 1) {
        for (let column = 0; column < columns; column += 1) {
          const index = row * columns + column
          if (column < columns - 1) connect(points[index], points[index + 1])
          if (row < rows - 1) connect(points[index], points[index + columns])
        }
      }

      points.forEach((point) => {
        let proximity = 0
        if (!Number.isNaN(pointer.x) && !Number.isNaN(pointer.y)) {
          proximity = Math.max(0, 1 - Math.hypot(point.x - pointer.x, point.y - pointer.y) / radius)
        }
        const size = 1.8 + proximity * 2
        context.globalAlpha = 0.18 + proximity * 0.4
        context.fillStyle = proximity > 0.08 ? '#d9e8ff' : '#a8bddc'
        context.fillRect(point.x - size, point.y - size, size * 2, size * 2)
      })
      context.globalAlpha = 1

      if (!reducedMotion && motion / Math.max(points.length, 1) > 0.012) wake()
    }

    const start = () => {
      visible = true
      wake()
    }

    const stop = () => {
      visible = false
      if (frame !== 0) window.cancelAnimationFrame(frame)
      frame = 0
    }

    const visibilityObserver = typeof IntersectionObserver === 'undefined'
      ? null
      : new IntersectionObserver(([entry]) => {
        if (entry?.isIntersecting) start()
        else stop()
      }, { rootMargin: '100px' })
    const resizeObserver = typeof ResizeObserver === 'undefined'
      ? null
      : new ResizeObserver(rebuild)

    visibilityObserver?.observe(canvas)
    resizeObserver?.observe(canvas)
    window.addEventListener('pointermove', updatePointer, { passive: true })
    if (!resizeObserver) window.addEventListener('resize', rebuild)
    document.addEventListener('mouseleave', clearPointer)
    rebuild()

    return () => {
      stop()
      visibilityObserver?.disconnect()
      resizeObserver?.disconnect()
      window.removeEventListener('pointermove', updatePointer)
      if (!resizeObserver) window.removeEventListener('resize', rebuild)
      document.removeEventListener('mouseleave', clearPointer)
    }
  }, [variant])

  return <canvas ref={canvasRef} className="evidence-flow__particles" />
}

function BrandParticleWord() {
  const canvasRef = useRef<HTMLCanvasElement>(null)

  useEffect(() => {
    const canvas = canvasRef.current
    if (!canvas || /jsdom/i.test(window.navigator.userAgent)) return
    const gl = canvas.getContext('webgl2', {
      alpha: true,
      antialias: false,
      premultipliedAlpha: false,
      powerPreference: 'high-performance',
    })
    if (!gl) return

    const program = createProgram(gl, BRAND_FRAGMENT_SHADER, BRAND_VERTEX_SHADER)
    const vertexArray = gl.createVertexArray()
    const cornerBuffer = gl.createBuffer()
    const instanceBuffer = gl.createBuffer()
    if (!program || !vertexArray || !cornerBuffer || !instanceBuffer) return

    gl.bindVertexArray(vertexArray)
    gl.bindBuffer(gl.ARRAY_BUFFER, cornerBuffer)
    gl.bufferData(
      gl.ARRAY_BUFFER,
      new Float32Array([-0.5, -0.5, 0.5, -0.5, -0.5, 0.5, 0.5, 0.5]),
      gl.STATIC_DRAW,
    )
    const cornerLocation = gl.getAttribLocation(program, 'a_corner')
    gl.enableVertexAttribArray(cornerLocation)
    gl.vertexAttribPointer(cornerLocation, 2, gl.FLOAT, false, 0, 0)

    gl.bindBuffer(gl.ARRAY_BUFFER, instanceBuffer)
    const stride = 6 * Float32Array.BYTES_PER_ELEMENT
    const bindInstanceAttribute = (name: string, size: number, offset: number) => {
      const location = gl.getAttribLocation(program, name)
      gl.enableVertexAttribArray(location)
      gl.vertexAttribPointer(
        location,
        size,
        gl.FLOAT,
        false,
        stride,
        offset * Float32Array.BYTES_PER_ELEMENT,
      )
      gl.vertexAttribDivisor(location, 1)
    }
    bindInstanceAttribute('a_target', 2, 0)
    bindInstanceAttribute('a_scatter', 2, 2)
    bindInstanceAttribute('a_tone', 1, 4)
    bindInstanceAttribute('a_seed', 1, 5)
    gl.bindVertexArray(null)

    gl.disable(gl.DEPTH_TEST)
    gl.enable(gl.BLEND)
    gl.blendFunc(gl.SRC_ALPHA, gl.ONE)
    gl.clearColor(0, 0, 0, 0)

    const uniforms = {
      assembly: gl.getUniformLocation(program, 'u_assembly'),
      center: gl.getUniformLocation(program, 'u_center'),
      lightX: gl.getUniformLocation(program, 'u_light_x'),
      mouse: gl.getUniformLocation(program, 'u_mouse'),
      mouseRadius: gl.getUniformLocation(program, 'u_mouse_radius'),
      mouseStrength: gl.getUniformLocation(program, 'u_mouse_strength'),
      pixelRatio: gl.getUniformLocation(program, 'u_pixel_ratio'),
      resolution: gl.getUniformLocation(program, 'u_resolution'),
      scroll: gl.getUniformLocation(program, 'u_scroll'),
      size: gl.getUniformLocation(program, 'u_size'),
      time: gl.getUniformLocation(program, 'u_time'),
    }

    const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches
    const coarsePointer = window.matchMedia('(hover: none), (pointer: coarse)').matches
    const animated = !reducedMotion && !coarsePointer
    const pointer = {
      smoothX: -10_000,
      smoothY: -10_000,
      x: -10_000,
      y: -10_000,
    }
    let particleCount = 0
    let width = 1
    let height = 1
    let cssWidth = 1
    let density = 1
    let frame = 0
    let visible = true
    let inViewport = true
    let mouseActive = false
    let mouseHasMoved = false
    let mouseStrength = 0
    let lastPointerAt = 0
    let lastScrollAt = 0
    let scrollProgress = animated
      ? Math.min(1, window.scrollY / Math.max(window.innerHeight, 1))
      : 0
    let previousFrame = 0
    const assemblyStartedAt = window.performance.now()

    const wake = () => {
      if (visible && frame === 0) frame = window.requestAnimationFrame(render)
    }

    const resize = () => {
      const rect = canvas.getBoundingClientRect()
      cssWidth = Math.max(rect.width, 1)
      const cssHeight = Math.max(rect.height, 1)
      const pixelBudgetDensity = Math.sqrt(1_000_000 / Math.max(cssWidth * cssHeight, 1))
      density = Math.min(window.devicePixelRatio || 1, 1.25, pixelBudgetDensity)
      width = Math.max(Math.round(cssWidth * density), 1)
      height = Math.max(Math.round(cssHeight * density), 1)
      if (canvas.width !== width) canvas.width = width
      if (canvas.height !== height) canvas.height = height
      wake()
    }

    const targetGeometry = () => {
      const compact = cssWidth <= 920
      const size = Math.min(
        height * (compact ? 0.6 : 1.8),
        width * (compact ? 1.3 : 1.04),
      )
      return {
        centerX: width * (compact ? 0.56 : 0.61),
        centerY: height * (compact ? 0.24 : 0.34),
        size,
      }
    }

    const updatePointer = (event: PointerEvent) => {
      if (event.pointerType === 'touch' || !animated) return
      const rect = canvas.getBoundingClientRect()
      pointer.x = (event.clientX - rect.left) * density
      pointer.y = (event.clientY - rect.top) * density
      if (!mouseHasMoved || mouseStrength < 0.01) {
        pointer.smoothX = pointer.x
        pointer.smoothY = pointer.y
      }
      mouseHasMoved = true
      mouseActive = true
      lastPointerAt = window.performance.now()
      wake()
    }

    const clearPointer = () => {
      mouseActive = false
      wake()
    }

    const updateScroll = () => {
      if (!animated) return
      scrollProgress = Math.min(
        1,
        window.scrollY / Math.max(window.innerHeight, 1),
      )
      lastScrollAt = window.performance.now()
      wake()
    }

    const render = (timestamp: number) => {
      frame = 0
      if (!visible) return
      const assembling = timestamp - assemblyStartedAt < 2800
      const pointerRecent = timestamp - lastPointerAt < 1200
      const scrollRecent = timestamp - lastScrollAt < 220
      const targetFps = assembling || pointerRecent ? 30 : scrollRecent ? 24 : 18
      const frameInterval = 1000 / targetFps
      if (animated && timestamp - previousFrame < frameInterval) {
        wake()
        return
      }
      const deltaSeconds = Math.min(Math.max((timestamp - previousFrame) / 1000, 0), 0.1) || 1 / 30
      previousFrame = timestamp - ((timestamp - previousFrame) % frameInterval)
      if (mouseHasMoved) {
        pointer.smoothX += (pointer.x - pointer.smoothX) * 0.2
        pointer.smoothY += (pointer.y - pointer.smoothY) * 0.2
      }
      const targetMouseStrength = mouseActive ? 0.8 : 0
      mouseStrength += (targetMouseStrength - mouseStrength)
        * (1 - Math.pow(0.05, deltaSeconds))

      const elapsed = Math.max(0, timestamp - assemblyStartedAt - 300)
      const progress = animated ? Math.min(elapsed / 2500, 1) : 1
      const assembly = 1 - Math.pow(1 - progress, 3)
      const geometry = targetGeometry()
      const scrollScale = 1 - 0.5 * scrollProgress

      gl.viewport(0, 0, width, height)
      gl.clear(gl.COLOR_BUFFER_BIT)
      const hiddenByScroll = scrollProgress >= 0.68
      if (!hiddenByScroll) {
        gl.useProgram(program)
        gl.bindVertexArray(vertexArray)
        gl.uniform1f(uniforms.assembly, assembly)
        gl.uniform2f(
          uniforms.center,
          geometry.centerX,
          geometry.centerY - height * 0.15 * scrollProgress,
        )
        const normalizedPointerX = mouseHasMoved ? pointer.smoothX / width : 0.5
        gl.uniform1f(
          uniforms.lightX,
          Math.min(Math.max(0.72 + (normalizedPointerX - 0.5) * 0.28, 0.58), 0.88),
        )
        gl.uniform2f(uniforms.mouse, pointer.smoothX, pointer.smoothY)
        gl.uniform1f(uniforms.mouseRadius, Math.min(190 * density, geometry.size * 0.16))
        gl.uniform1f(uniforms.mouseStrength, mouseStrength)
        gl.uniform1f(uniforms.pixelRatio, density)
        gl.uniform2f(uniforms.resolution, width, height)
        gl.uniform1f(uniforms.scroll, scrollProgress)
        gl.uniform1f(uniforms.size, geometry.size * scrollScale)
        gl.uniform1f(uniforms.time, timestamp / 1000)
        gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, particleCount)
        gl.bindVertexArray(null)
      }

      if (animated && !hiddenByScroll) wake()
    }

    const start = () => {
      visible = true
      if (frame === 0) frame = window.requestAnimationFrame(render)
    }
    const stop = () => {
      visible = false
      if (frame !== 0) window.cancelAnimationFrame(frame)
      frame = 0
    }

    const buildParticles = () => {
      const sampleCanvas = document.createElement('canvas')
      const sampleContext = sampleCanvas.getContext('2d', { willReadFrequently: true })
      if (!sampleContext) return
      const sampleWidth = 176
      const sampleHeight = 64
      sampleCanvas.width = sampleWidth
      sampleCanvas.height = sampleHeight
      sampleContext.fillStyle = '#fff'
      sampleContext.font = '600 30px Inter, Arial, sans-serif'
      sampleContext.textBaseline = 'middle'

      const glyphs = 'ARTIFEX'.split('')
      const letterSpacing = 5.5
      const glyphWidths = glyphs.map((glyph) => sampleContext.measureText(glyph).width)
      const wordWidth = glyphWidths.reduce((sum, glyphWidth) => sum + glyphWidth, 0)
        + letterSpacing * (glyphs.length - 1)
      let cursor = (sampleWidth - wordWidth) / 2
      glyphs.forEach((glyph, index) => {
        sampleContext.fillText(glyph, cursor, sampleHeight / 2)
        cursor += glyphWidths[index] + letterSpacing
      })

      const pixels = sampleContext.getImageData(0, 0, sampleWidth, sampleHeight).data
      const values: number[] = []
      let index = 0

      for (let y = 0; y < sampleHeight; y += 1) {
        for (let x = 0; x < sampleWidth; x += 1) {
          const pixelIndex = (y * sampleWidth + x) * 4
          const alpha = pixels[pixelIndex + 3]
          if (alpha < 52) continue
          const tone = Math.min(Math.max(alpha / 255, 0.22), 1)
          const nx = (x - sampleWidth / 2) / sampleWidth
          const ny = (y - sampleHeight / 2) / sampleWidth
          const angle = seededValue(index + 31) * Math.PI * 2
          const scatter = 0.075 + seededValue(index * 5 + 17) * 0.19
          const seed = seededValue(index * 7 + 11)
          values.push(
            nx,
            ny,
            Math.cos(angle) * scatter,
            Math.sin(angle) * scatter * 0.72,
            tone,
            seed,
          )
          index += 1
        }
      }
      particleCount = index
      gl.bindBuffer(gl.ARRAY_BUFFER, instanceBuffer)
      gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(values), gl.STATIC_DRAW)
      gl.bindBuffer(gl.ARRAY_BUFFER, null)
      wake()
    }

    const syncPlayback = () => {
      if (inViewport && !document.hidden) start()
      else stop()
    }

    const visibilityObserver = typeof IntersectionObserver === 'undefined'
      ? null
      : new IntersectionObserver(([entry]) => {
        inViewport = Boolean(entry?.isIntersecting)
        syncPlayback()
      }, { rootMargin: '100px' })
    const resizeObserver = typeof ResizeObserver === 'undefined'
      ? null
      : new ResizeObserver(resize)

    visibilityObserver?.observe(canvas)
    resizeObserver?.observe(canvas)
    window.addEventListener('pointermove', updatePointer, { passive: true })
    if (animated) window.addEventListener('scroll', updateScroll, { passive: true })
    if (!resizeObserver) window.addEventListener('resize', resize)
    document.addEventListener('mouseleave', clearPointer)
    document.addEventListener('visibilitychange', syncPlayback)
    resize()
    buildParticles()
    syncPlayback()

    return () => {
      stop()
      visibilityObserver?.disconnect()
      resizeObserver?.disconnect()
      window.removeEventListener('pointermove', updatePointer)
      window.removeEventListener('scroll', updateScroll)
      if (!resizeObserver) window.removeEventListener('resize', resize)
      document.removeEventListener('mouseleave', clearPointer)
      document.removeEventListener('visibilitychange', syncPlayback)
      gl.deleteBuffer(cornerBuffer)
      gl.deleteBuffer(instanceBuffer)
      gl.deleteVertexArray(vertexArray)
      gl.deleteProgram(program)
    }
  }, [])

  return <canvas ref={canvasRef} className="evidence-flow__brand" />
}

export function EvidenceFlowCanvas({
  className,
  variant = 'hero',
}: EvidenceFlowCanvasProps) {
  return (
    <div className={className} aria-hidden="true">
      <FluidField variant={variant} />
      {variant === 'hero' ? <BrandParticleWord /> : null}
      <ParticleGrid variant={variant} />
    </div>
  )
}
