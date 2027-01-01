import type { AvatarPose } from "./motion";

export const PORTRAIT_WIDTH = 864;
export const PORTRAIT_HEIGHT = 1152;

const VERTEX_SHADER = `
attribute vec2 aPosition;
varying vec2 vUv;
void main() {
  vUv = vec2(aPosition.x * 0.5 + 0.5, 0.5 - aPosition.y * 0.5);
  gl_Position = vec4(aPosition, 0.0, 1.0);
}
`;

const FRAGMENT_SHADER = `
precision highp float;
varying vec2 vUv;
uniform sampler2D uImage;
uniform float uOpen;
uniform float uRound;
uniform float uBlink;
uniform float uBrow;
uniform float uSmile;
uniform vec2 uGaze;
uniform vec2 uHead;
uniform float uTilt;
uniform float uBreath;

const vec2 SIZE = vec2(864.0, 1152.0);

vec3 pick(vec2 p) {
  return texture2D(uImage, p / SIZE).rgb;
}

float bump(vec2 p, vec2 centre, vec2 radius) {
  vec2 d = (p - centre) / radius;
  return exp(-dot(d, d));
}

vec2 moveHead(vec2 p) {
  vec2 d = (p - vec2(432.0, 340.0)) / vec2(190.0, 265.0);
  float weight = 1.0 - smoothstep(0.75, 1.5, length(d));
  vec2 pivot = vec2(432.0, 590.0);
  vec2 rel = p - pivot;
  float c = cos(uTilt);
  float s = sin(uTilt);
  vec2 rotated = vec2(c * rel.x + s * rel.y, -s * rel.x + c * rel.y) + pivot - uHead;
  vec2 q = mix(p, rotated, weight);
  float chest = smoothstep(560.0, 720.0, p.y);
  q.y += uBreath * 3.0 * chest;
  q.x -= (p.x - 432.0) * uBreath * 0.004 * chest;
  return q;
}

vec2 moveBrows(vec2 q) {
  float w = bump(q, vec2(372.0, 318.0), vec2(40.0, 16.0)) + bump(q, vec2(500.0, 320.0), vec2(40.0, 16.0));
  q.y += uBrow * w;
  return q;
}

vec3 drawEye(vec3 colour, vec2 q, vec2 centre, float halfWidth, float cornerY, float topY, float bottomY) {
  float u = (q.x - centre.x) / halfWidth;
  if (abs(u) >= 1.0) return colour;
  float arc = 1.0 - u * u;
  float top = cornerY - (cornerY - topY) * arc;
  float bottom = cornerY + (bottomY - cornerY) * arc;

  float inside = smoothstep(top - 1.0, top + 2.0, q.y) * (1.0 - smoothstep(bottom - 2.0, bottom + 1.0, q.y));
  if (inside > 0.0) {
    vec2 shifted = q - uGaze;
    shifted.y = clamp(shifted.y, top + 0.5, bottom - 0.5);
    colour = mix(colour, pick(shifted), inside);
  }

  if (uBlink < 0.02) return colour;
  float lid = mix(top, bottom + 2.0, uBlink);
  float anchor = top - 13.0;
  if (q.y > anchor && q.y < lid + 1.5) {
    float sourceY = anchor + (q.y - anchor) * (top - 2.0 - anchor) / max(lid - anchor, 1.0);
    vec3 skin = pick(vec2(q.x, sourceY));
    float lash = exp(-pow((q.y - lid + 0.5) / 1.7, 2.0)) * smoothstep(0.1, 0.5, uBlink);
    skin = mix(skin, vec3(0.13, 0.07, 0.06), lash * 0.85 * smoothstep(0.0, 0.25, arc));
    float cover = (1.0 - smoothstep(lid - 0.5, lid + 1.5, q.y)) * smoothstep(0.0, 0.12, arc);
    colour = mix(colour, skin, cover);
  }
  return colour;
}

vec3 drawMouth(vec2 q) {
  float dx = q.x - 433.0;
  float around = bump(q, vec2(433.0, 491.0), vec2(62.0, 34.0));
  q.x += dx * uRound * 0.17 * around;
  q.y += uSmile * 2.2 * (bump(q, vec2(378.0, 479.0), vec2(20.0, 17.0)) + bump(q, vec2(490.0, 481.0), vec2(20.0, 17.0)));

  dx = q.x - 433.0;
  float lip = 489.0 - 9.0 * min(pow(dx / 57.0, 2.0), 1.4);
  float profile = pow(max(0.0, 1.0 - pow(dx / 50.0, 2.0)), 0.8);
  float gap = uOpen * 19.0 * profile;
  float lift = uOpen * 2.5 * profile;
  float upper = lip - lift;
  float lower = lip + gap;

  if (q.y <= upper) {
    float w = smoothstep(lip - 42.0, upper, q.y);
    return pick(vec2(q.x, q.y + lift * w));
  }

  float jaw = uOpen * 15.0 * exp(-pow(dx / 88.0, 2.0));
  float shift = mix(gap, jaw, smoothstep(lower, lower + 42.0, q.y));
  shift *= 1.0 - smoothstep(558.0, 640.0, q.y);

  if (q.y >= lower) {
    return pick(vec2(q.x, q.y - shift));
  }

  float span = max(lower - upper, 0.001);
  float t = (q.y - upper) / span;
  vec3 inner = mix(vec3(0.17, 0.055, 0.055), vec3(0.09, 0.03, 0.035), profile);
  float teeth = (1.0 - smoothstep(0.3, 0.46, t)) * (1.0 - smoothstep(18.0, 37.0, abs(dx))) * smoothstep(3.5, 8.0, span);
  vec3 enamel = vec3(0.74, 0.67, 0.62) * (1.0 - 0.3 * pow(dx / 37.0, 2.0));
  enamel *= 1.0 - 0.07 * smoothstep(0.75, 1.0, abs(sin(dx * 0.34)));
  inner = mix(inner, enamel, teeth);
  float tongue = smoothstep(0.55, 0.92, t) * bump(q, vec2(433.0, lower), vec2(28.0, 14.0));
  inner = mix(inner, vec3(0.47, 0.2, 0.2), tongue * 0.8);

  vec3 upperLip = pick(vec2(q.x, lip - 2.0));
  vec3 lowerLip = pick(vec2(q.x, lip + 2.0));
  inner = mix(upperLip * 0.8, inner, smoothstep(0.0, 2.2, q.y - upper));
  inner = mix(lowerLip * 0.85, inner, smoothstep(0.0, 2.2, lower - q.y));
  vec3 closed = pick(vec2(q.x, lip));
  return mix(closed, inner, smoothstep(0.4, 2.6, span));
}

void main() {
  vec2 p = vUv * SIZE;
  vec2 q = moveBrows(moveHead(p));
  vec3 colour;
  if (q.x > 340.0 && q.x < 526.0 && q.y > 448.0 && q.y < 645.0) {
    colour = drawMouth(q);
  } else {
    colour = pick(q);
  }
  colour = drawEye(colour, q, vec2(374.0, 353.0), 29.0, 358.0, 342.0, 364.0);
  colour = drawEye(colour, q, vec2(498.5, 356.0), 29.0, 361.0, 345.0, 367.0);
  gl_FragColor = vec4(colour, 1.0);
}
`;

function compile(gl: WebGLRenderingContext, type: number, source: string): WebGLShader | null {
  const shader = gl.createShader(type);
  if (!shader) return null;
  gl.shaderSource(shader, source);
  gl.compileShader(shader);
  if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) {
    console.error(gl.getShaderInfoLog(shader));
    return null;
  }
  return shader;
}

export interface AvatarRenderer {
  draw: (pose: AvatarPose) => void;
  destroy: () => void;
}

export function createAvatarRenderer(canvas: HTMLCanvasElement, image: HTMLImageElement): AvatarRenderer | null {
  const gl = canvas.getContext("webgl", { antialias: false, alpha: false });
  if (!gl) return null;

  const vertex = compile(gl, gl.VERTEX_SHADER, VERTEX_SHADER);
  const fragment = compile(gl, gl.FRAGMENT_SHADER, FRAGMENT_SHADER);
  const program = gl.createProgram();
  if (!vertex || !fragment || !program) return null;
  gl.attachShader(program, vertex);
  gl.attachShader(program, fragment);
  gl.linkProgram(program);
  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) return null;
  gl.useProgram(program);

  const buffer = gl.createBuffer();
  gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);
  const position = gl.getAttribLocation(program, "aPosition");
  gl.enableVertexAttribArray(position);
  gl.vertexAttribPointer(position, 2, gl.FLOAT, false, 0, 0);

  const texture = gl.createTexture();
  gl.bindTexture(gl.TEXTURE_2D, texture);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
  gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGB, gl.RGB, gl.UNSIGNED_BYTE, image);

  canvas.width = PORTRAIT_WIDTH;
  canvas.height = PORTRAIT_HEIGHT;
  gl.viewport(0, 0, PORTRAIT_WIDTH, PORTRAIT_HEIGHT);

  const uniform = (name: string) => gl.getUniformLocation(program, name);
  const locations = {
    open: uniform("uOpen"),
    round: uniform("uRound"),
    blink: uniform("uBlink"),
    brow: uniform("uBrow"),
    smile: uniform("uSmile"),
    gaze: uniform("uGaze"),
    head: uniform("uHead"),
    tilt: uniform("uTilt"),
    breath: uniform("uBreath"),
  };

  return {
    draw(pose) {
      gl.uniform1f(locations.open, pose.open);
      gl.uniform1f(locations.round, pose.round);
      gl.uniform1f(locations.blink, pose.blink);
      gl.uniform1f(locations.brow, pose.brow);
      gl.uniform1f(locations.smile, pose.smile);
      gl.uniform2f(locations.gaze, pose.gazeX, pose.gazeY);
      gl.uniform2f(locations.head, pose.headX, pose.headY);
      gl.uniform1f(locations.tilt, pose.tilt);
      gl.uniform1f(locations.breath, pose.breath);
      gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
    },
    destroy() {
      gl.deleteTexture(texture);
      gl.deleteBuffer(buffer);
      gl.deleteProgram(program);
      gl.deleteShader(vertex);
      gl.deleteShader(fragment);
    },
  };
}
