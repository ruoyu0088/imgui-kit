"""Pure-Python WebGL2 remote UI bridge for imgui-kit DesktopApp.

Supports two web modes without any C/C++ extension:
1. Mirror mode (``web_port=PORT, web_only=False``): runs alongside the native
   desktop window on the same asyncio loop, streaming ImDrawData + textures to
   connected browsers and injecting remote mouse/keyboard/IME input back into
   the shared ImGui context.
2. Headless mode (``web_port=PORT, web_only=True``): runs DesktopApp without an
   OS window or OpenGL context, driving ImGui 1.93's ``ImTextureData`` and
   ``GLTexture`` virtual textures directly into WebGL2 browsers.

Security model:
- If ``web_token`` is set, binds ``0.0.0.0`` by default and requires the token
  (via ``?token=...``, login form, or session cookie) for all HTTP/WS access.
- If ``web_token`` is empty/None, binds ``127.0.0.1`` by default and strictly
  rejects non-loopback remote peers (HTTP 403), so external PCs cannot connect.
"""

from __future__ import annotations

import asyncio
from collections import deque
import ctypes
import hmac
import html
import json
from pathlib import Path
import struct
import time
from typing import Any, Callable

from imgui_bundle import imgui

from .gl_texture import configure_web_texture_bridge, get_cached_textures

# Binary wire protocol
PKT_TEXTURE = 1
PKT_FRAME = 2
TEX_OP_CREATE = 1
TEX_OP_UPDATE = 2
TEX_OP_DESTROY = 3

COMP_NONE = 0
COMP_ZSTD_SHUFFLE = 2
COMP_LZ4_SHUFFLE = 3

# Optional compression backends (Python 3.14 stdlib compression.zstd / zstandard / lz4)
_zstd_compress_fn: Callable[[bytes], bytes] | None = None
try:
    from compression import zstd as _stdlib_zstd  # type: ignore[import-not-found]

    _zstd_compress_fn = lambda data: _stdlib_zstd.compress(data, level=1)
except Exception:
    try:
        import zstandard as _zstandard  # type: ignore[import-not-found]

        _zstd_cctx = _zstandard.ZstdCompressor(level=1)
        _zstd_compress_fn = _zstd_cctx.compress
    except Exception:
        _zstd_compress_fn = None

_lz4_compress_fn: Callable[[bytes], bytes] | None = None
try:
    import lz4.block as _lz4_block  # type: ignore[import-not-found]

    _lz4_compress_fn = lambda data: _lz4_block.compress(data, mode="fast", acceleration=1, store_size=True)
except Exception:
    _lz4_compress_fn = None

_FZSTD_JS_PATH = Path(__file__).resolve().parent / "_vendor" / "fzstd.min.js"


def resolve_compress_mode(requested: str | None = None) -> str:
    """Resolve requested URL/default compression mode against installed backends.

    Supported values: ``"zstd"`` (default: 20B/4B byte-shuffle + Zstd L1),
    ``"lz4"`` (20B/4B byte-shuffle + LZ4 block), ``"none"`` / ``"raw"`` / ``"off"``.
    Automatically falls back when a requested codec is not installed.
    """
    req = (requested or "zstd").strip().lower()
    if req in ("none", "raw", "off", "0", "false"):
        return "none"
    if req == "lz4":
        if _lz4_compress_fn is not None:
            return "lz4"
        if _zstd_compress_fn is not None:
            return "zstd"
        return "none"
    # Default: zstd
    if _zstd_compress_fn is not None:
        return "zstd"
    if _lz4_compress_fn is not None:
        return "lz4"
    return "none"


def _shuffle_bytes(raw: bytes, stride: int) -> bytes:
    if not raw:
        return b""
    return b"".join(raw[i::stride] for i in range(stride))

# <BBIIHHHH>: type(1), op(1..3), tex_id(u32), tex_flags(u32: bit0=nearest), x(u16), y(u16), w(u16), h(u16)
_TEX_HDR = struct.Struct("<BBIIHHHH")
# <BBffffffIHfff>: type(2), compressed(0|1), disp(x,y,w,h), fb_scale(x,y),
#                  frame_id(u32), flags_word(u16: low8=cursor, bit8=want_ime, bit9=mirror_mode),
#                  ime(x,y,h)
_FRAME_HDR = struct.Struct("<BBffffffIHfff")
_LIST_HDR = struct.Struct("<III")
_CMD_FMT = struct.Struct("<ffffIIII")

_COOKIE_NAME = "imgui_kit_token"
_LOOPBACK_ADDRS = {"127.0.0.1", "::1", "::ffff:127.0.0.1", "localhost"}

_DOM_KEY_MAP: dict[str, Any] = {
    "Tab": imgui.Key.tab,
    "ArrowLeft": imgui.Key.left_arrow,
    "ArrowRight": imgui.Key.right_arrow,
    "ArrowUp": imgui.Key.up_arrow,
    "ArrowDown": imgui.Key.down_arrow,
    "PageUp": imgui.Key.page_up,
    "PageDown": imgui.Key.page_down,
    "Home": imgui.Key.home,
    "End": imgui.Key.end,
    "Insert": imgui.Key.insert,
    "Delete": imgui.Key.delete,
    "Backspace": imgui.Key.backspace,
    "Space": imgui.Key.space,
    "Enter": imgui.Key.enter,
    "NumpadEnter": imgui.Key.keypad_enter,
    "Escape": imgui.Key.escape,
    "ControlLeft": imgui.Key.left_ctrl,
    "ControlRight": imgui.Key.right_ctrl,
    "ShiftLeft": imgui.Key.left_shift,
    "ShiftRight": imgui.Key.right_shift,
    "AltLeft": imgui.Key.left_alt,
    "AltRight": imgui.Key.right_alt,
    "MetaLeft": imgui.Key.left_super,
    "MetaRight": imgui.Key.right_super,
    "KeyA": imgui.Key.a,
    "KeyC": imgui.Key.c,
    "KeyV": imgui.Key.v,
    "KeyX": imgui.Key.x,
    "KeyY": imgui.Key.y,
    "KeyZ": imgui.Key.z,
    "F1": imgui.Key.f1,
    "F2": imgui.Key.f2,
    "F3": imgui.Key.f3,
    "F4": imgui.Key.f4,
    "F5": imgui.Key.f5,
    "F11": imgui.Key.f11,
    "F12": imgui.Key.f12,
}


def resolve_web_bind_host(web_host: str | None, web_token: str | None) -> str:
    """Resolve the default bind address according to token presence."""
    if web_host:
        return str(web_host)
    return "0.0.0.0" if web_token else "127.0.0.1"


def is_loopback_peer(remote: str | None) -> bool:
    """Return ``True`` if the remote peer address is local loopback."""
    if not remote:
        return False
    return str(remote).strip().lower() in _LOOPBACK_ADDRS


def check_web_access(
    *,
    remote: str | None,
    web_token: str | None,
    provided_token: str | None,
) -> bool:
    """Verify whether a remote peer is permitted to access the Web UI.

    - Without ``web_token``: strictly loopback-only (external PCs are rejected).
    - With ``web_token``: requires constant-time token match.
    """
    if not web_token:
        return is_loopback_peer(remote)
    if not provided_token:
        return False
    return hmac.compare_digest(str(provided_token), str(web_token))


def _pack_texture_packet(
    op: int,
    tex_id: int,
    x: int,
    y: int,
    w: int,
    h: int,
    pixels: bytes = b"",
    *,
    nearest: bool = False,
) -> bytes:
    flags = 1 if nearest else 0
    payload = pixels
    if payload and len(payload) >= 4096 and _zstd_compress_fn is not None:
        z = _zstd_compress_fn(payload)
        if len(z) < len(payload):
            payload = z
            flags |= 2  # bit1 = zstd-compressed RGBA payload
    return _TEX_HDR.pack(PKT_TEXTURE, op, int(tex_id), flags, int(x), int(y), int(w), int(h)) + payload


def _build_auth_html(title: str, error_msg: str = "") -> str:
    safe_title = html.escape(title or "imgui-kit Remote")
    err_html = f'<div class="err">{html.escape(error_msg)}</div>' if error_msg else ""
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>{safe_title} — Token Required</title>
<style>
  html, body {{ margin: 0; height: 100%; display: grid; place-items: center;
    background: #0f172a; color: #e2e8f0; font-family: system-ui, -apple-system, sans-serif; }}
  .card {{ width: 340px; padding: 26px; border-radius: 12px; background: #1e293b;
    border: 1px solid #334155; box-shadow: 0 18px 40px rgba(0,0,0,0.45); }}
  h2 {{ margin: 0 0 8px 0; font-size: 18px; }}
  p {{ margin: 0 0 16px 0; font-size: 13px; color: #94a3b8; }}
  input {{ width: 100%; box-sizing: border-box; padding: 10px 12px; border-radius: 8px;
    border: 1px solid #475569; background: #0f172a; color: #f8fafc; font-size: 14px; }}
  button {{ margin-top: 12px; width: 100%; padding: 10px; border: 0; border-radius: 8px;
    background: #3b82f6; color: #fff; font-weight: 600; font-size: 14px; cursor: pointer; }}
  button:hover {{ background: #2563eb; }}
  .err {{ margin-bottom: 12px; padding: 8px 10px; border-radius: 6px; font-size: 12px;
    background: rgba(239,68,68,0.18); color: #fca5a5; border: 1px solid rgba(239,68,68,0.4); }}
</style>
</head>
<body>
  <form class="card" method="get" action="/">
    <h2>{safe_title}</h2>
    <p>Enter the access token to connect to this remote imgui-kit session.</p>
    {err_html}
    <input name="token" type="password" placeholder="Access token" autofocus required />
    <button type="submit">Connect</button>
  </form>
</body>
</html>"""


def _build_client_html(title: str) -> str:
    safe_title = html.escape(title or "imgui-kit Remote")
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>{safe_title}</title>
<style>
  html, body {{ margin: 0; padding: 0; width: 100%; height: 100%; overflow: hidden; background: #0f1117; }}
  #wrap {{ position: relative; width: 100vw; height: 100vh; display: flex; align-items: center; justify-content: center; }}
  canvas {{ display: block; outline: none; }}
  #ime {{
    position: fixed; left: -9999px; top: 0; opacity: 0; pointer-events: none;
    width: 2px; height: 20px; border: 0; padding: 0; margin: 0;
    background: transparent; color: transparent; caret-color: transparent;
  }}
  #status {{
    position: fixed; right: 10px; bottom: 8px; z-index: 20;
    background: rgba(15, 23, 42, 0.78); color: #cbd5e1; border: 1px solid rgba(148,163,184,0.22);
    border-radius: 6px; padding: 3px 8px; font: 11px/1.4 ui-monospace, Consolas, monospace;
    cursor: pointer; user-select: none;
  }}
</style>
</head>
<body>
<div id="wrap"><canvas id="gl" tabindex="0"></canvas></div>
<div id="status" title="Click to hide">Connecting...</div>
<input id="ime" type="text" autocomplete="off" />
<script src="/fzstd.js"></script>
<script>
const canvas = document.getElementById('gl');
const ime = document.getElementById('ime');
const statusEl = document.getElementById('status');
statusEl.addEventListener('click', () => {{ statusEl.style.display = 'none'; }});

const gl = canvas.getContext('webgl2', {{ alpha: false, antialias: false, premultipliedAlpha: false }});
if (!gl) {{
  document.body.innerHTML = '<h2 style="color:#fff;padding:24px;font-family:sans-serif">WebGL2 is required</h2>';
  throw new Error('WebGL2 unavailable');
}}

const vsSrc = `#version 300 es
layout(location=0) in vec2 a_pos;
layout(location=1) in vec2 a_uv;
layout(location=2) in vec4 a_col;
uniform mat4 u_proj;
out vec2 v_uv;
out vec4 v_col;
void main() {{
  v_uv = a_uv;
  v_col = a_col;
  gl_Position = u_proj * vec4(a_pos, 0.0, 1.0);
}}`;
const fsSrc = `#version 300 es
precision mediump float;
in vec2 v_uv;
in vec4 v_col;
uniform sampler2D u_tex;
out vec4 outColor;
void main() {{
  outColor = v_col * texture(u_tex, v_uv);
}}`;

function compile(type, src) {{
  const s = gl.createShader(type);
  gl.shaderSource(s, src);
  gl.compileShader(s);
  if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s));
  return s;
}}
const prog = gl.createProgram();
gl.attachShader(prog, compile(gl.VERTEX_SHADER, vsSrc));
gl.attachShader(prog, compile(gl.FRAGMENT_SHADER, fsSrc));
gl.linkProgram(prog);
const uProj = gl.getUniformLocation(prog, 'u_proj');
const uTex = gl.getUniformLocation(prog, 'u_tex');

const vbo = gl.createBuffer();
const ibo = gl.createBuffer();
const textures = new Map();
const CURSORS = ['default', 'text', 'move', 'ns-resize', 'ew-resize', 'nesw-resize', 'nwse-resize', 'pointer', 'not-allowed'];

let mirrorMode = false;
let lastDispW = 1024, lastDispH = 680;
let wantTextInput = false;
let lastInputAt = 0, lastRttMs = 0;

function lz4DecompressBlock(src) {{
  const dv = new DataView(src.buffer, src.byteOffset, src.byteLength);
  const outLen = dv.getUint32(0, true);
  const out = new Uint8Array(outLen);
  let i = 4, o = 0, end = src.length;
  while (i < end) {{
    const tok = src[i++];
    let litLen = tok >>> 4;
    if (litLen === 15) {{ let b; do {{ b = src[i++]; litLen += b; }} while (b === 255); }}
    if (litLen > 0) {{ out.set(src.subarray(i, i + litLen), o); i += litLen; o += litLen; }}
    if (i >= end) break;
    const offset = src[i] | (src[i + 1] << 8);
    i += 2;
    let matchLen = (tok & 0x0F) + 4;
    if (matchLen === 19) {{ let b; do {{ b = src[i++]; matchLen += b; }} while (b === 255); }}
    let mPos = o - offset;
    if (offset >= matchLen) {{ out.set(out.subarray(mPos, mPos + matchLen), o); o += matchLen; }}
    else {{ for (let k = 0; k < matchLen; k++) out[o++] = out[mPos++]; }}
  }}
  return out;
}}

function unshuffleBytes(src, stride) {{
  const n = src.length / stride;
  const out = new Uint8Array(src.length);
  for (let lane = 0; lane < stride; lane++) {{
    const base = lane * n;
    for (let j = 0; j < n; j++) out[j * stride + lane] = src[base + j];
  }}
  return out;
}}

function layoutCanvas() {{
  const dpr = window.devicePixelRatio || 1;
  if (mirrorMode) {{
    const vw = window.innerWidth, vh = window.innerHeight;
    // Cap at 1:1 physical pixels (1/dpr in CSS px) so mirror mode stays razor-sharp without upscaling
    const scale = Math.min(1 / dpr, vw / Math.max(1, lastDispW), vh / Math.max(1, lastDispH));
    canvas.style.width = `${{Math.max(1, Math.round(lastDispW * scale))}}px`;
    canvas.style.height = `${{Math.max(1, Math.round(lastDispH * scale))}}px`;
  }} else {{
    canvas.style.width = '100vw';
    canvas.style.height = '100vh';
  }}
}}

function handleTexturePacket(buf) {{
  const dv = new DataView(buf);
  const op = dv.getUint8(1);
  const tid = dv.getUint32(2, true);
  const flags = dv.getUint32(6, true);
  const x = dv.getUint16(10, true);
  const y = dv.getUint16(12, true);
  const w = dv.getUint16(14, true);
  const h = dv.getUint16(16, true);
  let pixels = new Uint8Array(buf, 18);
  if ((flags & 2) && pixels.length > 0) {{
    pixels = fzstd.decompress(pixels);
  }}
  const filt = (flags & 1) ? gl.NEAREST : gl.LINEAR;

  if (op === 1) {{
    let tex = textures.get(tid);
    if (!tex) {{ tex = gl.createTexture(); textures.set(tid, tex); }}
    gl.bindTexture(gl.TEXTURE_2D, tex);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, filt);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, filt);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, w, h, 0, gl.RGBA, gl.UNSIGNED_BYTE, pixels);
  }} else if (op === 2) {{
    const tex = textures.get(tid);
    if (tex) {{
      gl.bindTexture(gl.TEXTURE_2D, tex);
      gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);
      gl.texSubImage2D(gl.TEXTURE_2D, 0, x, y, w, h, gl.RGBA, gl.UNSIGNED_BYTE, pixels);
    }}
  }} else if (op === 3) {{
    const tex = textures.get(tid);
    if (tex) {{ gl.deleteTexture(tex); textures.delete(tid); }}
  }}
}}

async function handleFramePacket(buf) {{
  const dv = new DataView(buf);
  const compressed = dv.getUint8(1);
  const dispX = dv.getFloat32(2, true);
  const dispY = dv.getFloat32(6, true);
  const dispW = dv.getFloat32(10, true);
  const dispH = dv.getFloat32(14, true);
  const fbSx = dv.getFloat32(18, true);
  const fbSy = dv.getFloat32(22, true);
  const frameId = dv.getUint32(26, true);
  const flagsWord = dv.getUint16(30, true);
  const imeX = dv.getFloat32(32, true);
  const imeY = dv.getFloat32(36, true);
  const imeH = dv.getFloat32(40, true);

  mirrorMode = Boolean(flagsWord & 0x200);
  if (dispW !== lastDispW || dispH !== lastDispH) {{
    lastDispW = dispW;
    lastDispH = dispH;
    layoutCanvas();
  }} else if (mirrorMode && canvas.style.width === '100vw') {{
    layoutCanvas();
  }}

  const cursorId = flagsWord & 0xFF;
  canvas.style.cursor = CURSORS[cursorId] || 'default';
  wantTextInput = Boolean(flagsWord & 0x100);
  if (wantTextInput) {{
    const rect = canvas.getBoundingClientRect();
    const sx = rect.width / Math.max(1, dispW);
    const sy = rect.height / Math.max(1, dispH);
    const lx = Math.max(0, Math.round(rect.left + (imeX - dispX) * sx));
    const ly = Math.max(0, Math.round(rect.top + (imeY - dispY) * sy));
    const lh = Math.max(16, Math.round((imeH || 20) * sy));
    ime.style.left = `${{lx}}px`;
    ime.style.top = `${{ly}}px`;
    ime.style.height = `${{lh}}px`;
    ime.style.fontSize = `${{Math.max(12, Math.round(lh * 0.85))}}px`;
    if (document.activeElement !== ime) ime.focus({{ preventScroll: true }});
  }} else if (document.activeElement === ime) {{
    ime.blur();
    ime.style.left = '-9999px';
    canvas.focus({{ preventScroll: true }});
  }}

  let bodyU8 = new Uint8Array(buf, 44);
  if (dispW <= 0 || dispH <= 0 || bodyU8.length < 2) return;
  const shuffled = (compressed === 2 || compressed === 3);
  if (compressed === 2) {{
    bodyU8 = fzstd.decompress(bodyU8);
  }} else if (compressed === 3) {{
    bodyU8 = lz4DecompressBlock(bodyU8);
  }}
  const compLabel = compressed === 2 ? 'zstd' : (compressed === 3 ? 'lz4' : 'raw');

  const bdv = new DataView(bodyU8.buffer, bodyU8.byteOffset, bodyU8.byteLength);
  const listCount = bdv.getUint16(0, true);
  if (listCount === 0) return;

  const fbW = Math.max(1, Math.round(dispW * fbSx));
  const fbH = Math.max(1, Math.round(dispH * fbSy));
  if (canvas.width !== fbW || canvas.height !== fbH) {{
    canvas.width = fbW;
    canvas.height = fbH;
  }}

  gl.viewport(0, 0, fbW, fbH);
  gl.disable(gl.SCISSOR_TEST);
  gl.clearColor(0.06, 0.07, 0.09, 1.0);
  gl.clear(gl.COLOR_BUFFER_BIT);

  gl.enable(gl.BLEND);
  gl.blendEquation(gl.FUNC_ADD);
  gl.blendFuncSeparate(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA, gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
  gl.disable(gl.CULL_FACE);
  gl.disable(gl.DEPTH_TEST);
  gl.enable(gl.SCISSOR_TEST);

  gl.useProgram(prog);
  const L = dispX, R = dispX + dispW, T = dispY, B = dispY + dispH;
  const ortho = new Float32Array([
    2/(R-L), 0, 0, 0,
    0, 2/(T-B), 0, 0,
    0, 0, -1, 0,
    (R+L)/(L-R), (T+B)/(B-T), 0, 1
  ]);
  gl.uniformMatrix4fv(uProj, false, ortho);
  gl.uniform1i(uTex, 0);
  gl.activeTexture(gl.TEXTURE0);

  gl.bindBuffer(gl.ARRAY_BUFFER, vbo);
  gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, ibo);
  gl.enableVertexAttribArray(0);
  gl.enableVertexAttribArray(1);
  gl.enableVertexAttribArray(2);

  let off = 2;
  let missingTex = false;
  for (let li = 0; li < listCount; li++) {{
    const vtxCount = bdv.getUint32(off, true); off += 4;
    const idxCount = bdv.getUint32(off, true); off += 4;
    const cmdCount = bdv.getUint32(off, true); off += 4;

    const vtxBytes = vtxCount * 20;
    const idxBytes = idxCount * 4;
    const vtxSlice = bodyU8.subarray(off, off + vtxBytes);
    off += vtxBytes;
    const idxSlice = bodyU8.subarray(off, off + idxBytes);
    off += idxBytes;
    gl.bufferData(gl.ARRAY_BUFFER, shuffled ? unshuffleBytes(vtxSlice, 20) : vtxSlice, gl.STREAM_DRAW);
    gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, shuffled ? unshuffleBytes(idxSlice, 4) : idxSlice, gl.STREAM_DRAW);

    let lastVtxOff = -1;
    for (let ci = 0; ci < cmdCount; ci++) {{
      const cx0 = bdv.getFloat32(off, true);
      const cy0 = bdv.getFloat32(off + 4, true);
      const cx1 = bdv.getFloat32(off + 8, true);
      const cy1 = bdv.getFloat32(off + 12, true);
      const elemCount = bdv.getUint32(off + 16, true);
      const idxOffset = bdv.getUint32(off + 20, true);
      const vtxOffset = bdv.getUint32(off + 24, true);
      const texId = bdv.getUint32(off + 28, true);
      off += 32;

      const tex = textures.get(texId);
      if (!tex) {{ missingTex = true; continue; }}
      const sx = Math.max(0, Math.floor((cx0 - dispX) * fbSx));
      const sy = Math.max(0, Math.floor(fbH - (cy1 - dispY) * fbSy));
      const sw = Math.max(0, Math.min(fbW - sx, Math.ceil((cx1 - cx0) * fbSx)));
      const sh = Math.max(0, Math.min(fbH - sy, Math.ceil((cy1 - cy0) * fbSy)));
      if (sw <= 0 || sh <= 0) continue;

      if (vtxOffset !== lastVtxOff) {{
        const base = vtxOffset * 20;
        gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 20, base + 0);
        gl.vertexAttribPointer(1, 2, gl.FLOAT, false, 20, base + 8);
        gl.vertexAttribPointer(2, 4, gl.UNSIGNED_BYTE, true, 20, base + 16);
        lastVtxOff = vtxOffset;
      }}
      gl.scissor(sx, sy, sw, sh);
      gl.bindTexture(gl.TEXTURE_2D, tex);
      gl.drawElements(gl.TRIANGLES, elemCount, gl.UNSIGNED_INT, idxOffset * 4);
    }}
  }}
  if (missingTex) {{
    sendEv({{ t: 'sync_tex' }});
  }}
  if (lastInputAt > 0) {{
    lastRttMs = performance.now() - lastInputAt;
    lastInputAt = 0;
  }}
  statusEl.textContent = `${{mirrorMode ? 'Mirror' : 'Web'}} ${{Math.round(dispW)}}x${{Math.round(dispH)}} | F#${{frameId}} | ${{compLabel}} ${{(buf.byteLength/1024).toFixed(1)}}KB | RTT ${{lastRttMs.toFixed(1)}}ms`;
}}

function mapMouse(e) {{
  const rect = canvas.getBoundingClientRect();
  const x = (e.clientX - rect.left) * (lastDispW / Math.max(1, rect.width));
  const y = (e.clientY - rect.top) * (lastDispH / Math.max(1, rect.height));
  return [x, y];
}}

const wsProto = location.protocol === 'https:' ? 'wss:' : 'ws:';
const wsUrl = `${{wsProto}}//${{location.host}}/ws${{location.search}}`;
let ws = null;
let msgQueue = Promise.resolve();

function sendEv(obj) {{
  if (ws && ws.readyState === WebSocket.OPEN) {{
    if (obj.t !== 'mm') lastInputAt = performance.now();
    ws.send(JSON.stringify(obj));
  }}
}}

function sendResize() {{
  layoutCanvas();
  const dpr = window.devicePixelRatio || 1;
  const physW = Math.max(1, Math.round(window.innerWidth * dpr));
  const physH = Math.max(1, Math.round(window.innerHeight * dpr));
  sendEv({{ t: 'rs', w: physW, h: physH, dpr: 1 }});
}}

function connect() {{
  ws = new WebSocket(wsUrl);
  ws.binaryType = 'arraybuffer';
  ws.onopen = () => {{
    statusEl.textContent = 'Connected';
    sendResize();
  }};
  ws.onclose = () => {{
    statusEl.textContent = 'Disconnected — retrying...';
    setTimeout(connect, 1200);
  }};
  ws.onmessage = (ev) => {{
    if (!(ev.data instanceof ArrayBuffer)) return;
    const data = ev.data;
    msgQueue = msgQueue
      .then(async () => {{
        const pktType = new DataView(data).getUint8(0);
        if (pktType === 1) handleTexturePacket(data);
        else if (pktType === 2) await handleFramePacket(data);
      }})
      .catch((err) => {{
        console.error('[imgui-kit web] frame error:', err);
        statusEl.textContent = `Frame error: ${{err && err.message ? err.message : err}}`;
      }});
  }};
}}
connect();

canvas.addEventListener('webglcontextlost', (e) => {{
  e.preventDefault();
  statusEl.textContent = 'WebGL context lost — waiting to restore...';
}});
canvas.addEventListener('webglcontextrestored', () => {{
  textures.clear();
  sendEv({{ t: 'sync_tex' }});
}});

window.addEventListener('resize', sendResize);
canvas.addEventListener('contextmenu', e => e.preventDefault());
canvas.addEventListener('mousemove', e => {{
  const [x, y] = mapMouse(e);
  sendEv({{ t: 'mm', x, y }});
}});
canvas.addEventListener('mousedown', e => {{
  if (!wantTextInput) canvas.focus();
  const [x, y] = mapMouse(e);
  sendEv({{ t: 'mm', x, y }});
  const map = {{ 0: 0, 2: 1, 1: 2 }};
  if (e.button in map) sendEv({{ t: 'mb', b: map[e.button], d: true }});
}});
window.addEventListener('mouseup', e => {{
  const map = {{ 0: 0, 2: 1, 1: 2 }};
  if (e.button in map) sendEv({{ t: 'mb', b: map[e.button], d: false }});
}});
canvas.addEventListener('wheel', e => {{
  e.preventDefault();
  sendEv({{ t: 'mw', dx: -Math.sign(e.deltaX), dy: -Math.sign(e.deltaY) }});
}}, {{ passive: false }});

let composing = false;
ime.addEventListener('compositionstart', () => {{ composing = true; }});
ime.addEventListener('compositionend', e => {{
  composing = false;
  if (e.data) sendEv({{ t: 'txt', s: e.data }});
  ime.value = '';
}});
ime.addEventListener('input', () => {{
  if (!composing && ime.value) {{
    sendEv({{ t: 'txt', s: ime.value }});
    ime.value = '';
  }}
}});

function onKey(e, down) {{
  if (composing) return;
  if (['Tab', 'ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight', 'Backspace'].includes(e.code)) {{
    e.preventDefault();
  }}
  const ch = (document.activeElement === ime) ? '' : (e.key.length === 1 ? e.key : '');
  sendEv({{ t: down ? 'kd' : 'ku', code: e.code, ch, ctrl: e.ctrlKey, shift: e.shiftKey, alt: e.altKey, meta: e.metaKey }});
}}
window.addEventListener('keydown', e => onKey(e, true));
window.addEventListener('keyup', e => onKey(e, false));
</script>
</body>
</html>"""


class WebBridge:
    """Async HTTP + WebSocket WebGL2 bridge for ``DesktopApp`` (mirror or headless mode)."""

    def __init__(
        self,
        *,
        title: str,
        host: str | None = None,
        port: int = 8765,
        token: str | None = None,
        mirror_mode: bool = True,
        default_compress: str = "zstd",
        on_wake: Callable[[], None] | None = None,
    ) -> None:
        self.title = title
        self.token: str | None = token or None
        self.host: str = resolve_web_bind_host(host, self.token)
        self.port: int = int(port)
        self.mirror_mode: bool = bool(mirror_mode)
        self.default_compress: str = resolve_compress_mode(default_compress)
        self._on_wake = on_wake

        self._runner: Any = None
        self._site: Any = None
        self._clients: set[Any] = set()
        self._client_modes: dict[Any, str] = {}
        self._new_clients: set[Any] = set()
        self._input_queue: deque[dict[str, Any]] = deque()
        self._pending_gl_tex_pkts: list[bytes] = []
        self._pending_mirror_tex_pkts: list[bytes] = []
        self._latest_mirror_frame: dict[str, bytes] | None = None
        self._mirror_send_event: asyncio.Event | None = None
        self._mirror_sender_task: asyncio.Task[Any] | None = None
        self._last_input_time: float = 0.0
        self._frame_id: int = 0
        self._next_imgui_tex_id: int = 1
        # ImGui font/internal texture cache: tex_id -> (sig, width, height, rgba_bytes)
        self._imgui_tex_cache: dict[int, tuple[tuple[int, ...], int, int, bytes]] = {}
        self.headless_size: tuple[int, int] = (1060, 720)
        self.headless_dpr: float = 1.0
        self.settle_frames: int = 2
        self._dirty_event: asyncio.Event | None = None

        # Mirror-mode pointer arbitration ("last mover wins"):
        # When the local desktop window is focused, ImGui_ImplGlfw_NewFrame()
        # polls glfwGetCursorPos() every frame after pre_new_frame() and
        # overwrites io.MousePos even when the physical desktop mouse is still.
        self._pointer_owner: str = "desktop"
        self._last_web_mouse_pos: tuple[float, float] | None = None
        self._prev_applied_web_pos: tuple[float, float] | None = None
        self._last_desktop_mouse_pos: tuple[float, float] | None = None
        self._web_buttons_pressed_this_frame: set[int] = set()
        self._web_wheel_this_frame: bool = False

    @property
    def client_count(self) -> int:
        return len(self._clients)

    @property
    def url(self) -> str:
        display_host = "127.0.0.1" if self.host == "0.0.0.0" else self.host
        base = f"http://{display_host}:{self.port}"
        if self.token:
            return f"{base}/?token={self.token}"
        return base

    def is_recently_active(self, window_sec: float = 0.5) -> bool:
        """Return ``True`` if a remote client interacted recently or is awaiting initial frames."""
        if self._new_clients or self._input_queue or self.settle_frames > 0:
            return True
        return (time.perf_counter() - self._last_input_time) < window_sec

    def _on_gl_texture_event(
        self,
        op: str,
        tex_id: int,
        w: int,
        h: int,
        nearest: bool,
        raw: bytes,
    ) -> None:
        if not self._clients:
            return
        if op == "create":
            self._pending_gl_tex_pkts.append(
                _pack_texture_packet(TEX_OP_CREATE, tex_id, 0, 0, w, h, raw, nearest=nearest)
            )
        elif op == "destroy":
            self._pending_gl_tex_pkts.append(_pack_texture_packet(TEX_OP_DESTROY, tex_id, 0, 0, 0, 0))
        self._mark_dirty()

    def _mark_dirty(self) -> None:
        if self._dirty_event is not None:
            self._dirty_event.set()
        if self._on_wake is not None:
            try:
                self._on_wake()
            except Exception:
                pass

    async def start(self) -> None:
        try:
            from aiohttp import WSMsgType, web
        except ImportError as exc:
            raise RuntimeError(
                'Web UI mode requires aiohttp. Install it with: pip install "imgui-kit[web]"'
            ) from exc

        self._dirty_event = asyncio.Event()
        self._dirty_event.set()
        self._mirror_send_event = asyncio.Event()
        if self.mirror_mode:
            self._mirror_sender_task = asyncio.create_task(self._mirror_sender_loop())
        configure_web_texture_bridge(
            virtual_mode=not self.mirror_mode,
            cache_enabled=True,
            observer=self._on_gl_texture_event,
        )

        async def handle_index(request: Any) -> Any:
            q_tok = request.query.get("token")
            c_tok = request.cookies.get(_COOKIE_NAME)
            provided = q_tok or c_tok
            if not self.token:
                if not is_loopback_peer(request.remote):
                    return web.Response(
                        status=403,
                        text="Forbidden: set web_token to allow remote access from other PCs.",
                    )
                return web.Response(text=_build_client_html(self.title), content_type="text/html")

            if check_web_access(remote=request.remote, web_token=self.token, provided_token=provided):
                resp = web.Response(text=_build_client_html(self.title), content_type="text/html")
                if q_tok:
                    resp.set_cookie(_COOKIE_NAME, q_tok, httponly=True, samesite="Lax")
                return resp

            err = "Invalid access token." if provided else ""
            return web.Response(text=_build_auth_html(self.title, err), content_type="text/html", status=401 if provided else 200)

        async def handle_fzstd(_request: Any) -> Any:
            js_text = _FZSTD_JS_PATH.read_text(encoding="utf-8") if _FZSTD_JS_PATH.is_file() else ""
            return web.Response(
                text=js_text,
                content_type="application/javascript",
                headers={"Cache-Control": "public, max-age=86400"},
            )

        async def handle_ws(request: Any) -> Any:
            provided = request.query.get("token") or request.cookies.get(_COOKIE_NAME)
            if not check_web_access(remote=request.remote, web_token=self.token, provided_token=provided):
                return web.Response(status=403, text="Forbidden")

            req_comp = request.query.get("compress")
            mode = resolve_compress_mode(req_comp if req_comp is not None else self.default_compress)

            ws = web.WebSocketResponse(max_msg_size=16 * 1024 * 1024)
            await ws.prepare(request)
            self._clients.add(ws)
            self._client_modes[ws] = mode
            self._new_clients.add(ws)
            self.settle_frames = max(self.settle_frames, 2)
            self._mark_dirty()
            try:
                async for msg in ws:
                    if msg.type == WSMsgType.TEXT:
                        try:
                            ev = json.loads(msg.data)
                            if isinstance(ev, dict):
                                if ev.get("t") == "sync_tex":
                                    self._new_clients.add(ws)
                                    self.settle_frames = max(self.settle_frames, 1)
                                    self._mark_dirty()
                                    continue
                                self._input_queue.append(ev)
                                self._last_input_time = time.perf_counter()
                                if ev.get("t") in ("mb", "mw", "kd", "ku", "txt", "rs"):
                                    self.settle_frames = max(self.settle_frames, 2)
                                self._mark_dirty()
                        except Exception:
                            pass
                    elif msg.type == WSMsgType.ERROR:
                        break
            finally:
                self._clients.discard(ws)
                self._client_modes.pop(ws, None)
                self._new_clients.discard(ws)
                self._input_queue.append({"t": "reset_input"})
                self._mark_dirty()
            return ws

        app = web.Application()
        app.router.add_get("/", handle_index)
        app.router.add_get("/fzstd.js", handle_fzstd)
        app.router.add_get("/ws", handle_ws)
        self._runner = web.AppRunner(app, access_log=None)
        await self._runner.setup()
        self._site = web.TCPSite(self._runner, self.host, self.port)
        await self._site.start()

    async def stop(self) -> None:
        if self._mirror_sender_task is not None:
            self._mirror_sender_task.cancel()
            try:
                await self._mirror_sender_task
            except (asyncio.CancelledError, Exception):
                pass
            self._mirror_sender_task = None
        for ws in list(self._clients):
            try:
                await asyncio.wait_for(ws.close(), timeout=0.2)
            except Exception:
                req = getattr(ws, "_req", None)
                transport = getattr(req, "transport", None) if req is not None else None
                if transport is not None:
                    transport.close()
        self._clients.clear()
        self._client_modes.clear()
        self._new_clients.clear()
        self._pending_mirror_tex_pkts.clear()
        self._latest_mirror_frame = None
        if self._runner is not None:
            try:
                await self._runner.cleanup()
            except Exception:
                pass
            self._runner = None
            self._site = None
        configure_web_texture_bridge(virtual_mode=False, cache_enabled=False, observer=None)

    def drain_inputs(self) -> bool:
        """Apply queued browser events to the active ImGui IO. Returns ``True`` if any event arrived."""
        self._web_buttons_pressed_this_frame.clear()
        self._web_wheel_this_frame = False
        if not self._input_queue:
            return False
        io = imgui.get_io()
        had = False
        while self._input_queue:
            ev = self._input_queue.popleft()
            had = True
            t = ev.get("t")
            if t == "mm":
                wx, wy = float(ev["x"]), float(ev["y"])
                self._last_web_mouse_pos = (wx, wy)
                self._pointer_owner = "web"
                io.add_mouse_pos_event(wx, wy)
            elif t == "mb":
                btn = int(ev["b"])
                if 0 <= btn < 5:
                    down = bool(ev["d"])
                    self._pointer_owner = "web"
                    if down:
                        self._web_buttons_pressed_this_frame.add(btn)
                    io.add_mouse_button_event(btn, down)
            elif t == "mw":
                self._pointer_owner = "web"
                self._web_wheel_this_frame = True
                io.add_mouse_wheel_event(float(ev.get("dx", 0.0)), float(ev.get("dy", 0.0)))
            elif t == "kd" or t == "ku":
                down = t == "kd"
                io.add_key_event(imgui.Key.mod_ctrl, bool(ev.get("ctrl", False)))
                io.add_key_event(imgui.Key.mod_shift, bool(ev.get("shift", False)))
                io.add_key_event(imgui.Key.mod_alt, bool(ev.get("alt", False)))
                io.add_key_event(imgui.Key.mod_super, bool(ev.get("meta", False)))
                key = _DOM_KEY_MAP.get(ev.get("code", ""))
                if key is not None:
                    io.add_key_event(key, down)
                if down:
                    ch = ev.get("ch", "")
                    if ch and not ev.get("ctrl") and not ev.get("alt") and not ev.get("meta"):
                        for c in ch:
                            io.add_input_character(ord(c))
            elif t == "txt":
                for c in str(ev.get("s", "")):
                    io.add_input_character(ord(c))
            elif t == "reset_input":
                for b in (0, 1, 2):
                    io.add_mouse_button_event(b, False)
                io.add_key_event(imgui.Key.mod_ctrl, False)
                io.add_key_event(imgui.Key.mod_shift, False)
                io.add_key_event(imgui.Key.mod_alt, False)
                io.add_key_event(imgui.Key.mod_super, False)
                if not self._clients:
                    self._pointer_owner = "desktop"
                    self._prev_applied_web_pos = None
            elif t == "rs" and not self.mirror_mode:
                w = max(1, int(ev["w"]))
                h = max(1, int(ev["h"]))
                dpr = max(1.0, float(ev.get("dpr", 1.0)))
                self.headless_size = (w, h)
                self.headless_dpr = dpr
                io.display_size = imgui.ImVec2(float(w), float(h))
                io.display_framebuffer_scale = imgui.ImVec2(dpr, dpr)
        return had

    def apply_post_new_frame_pointer(self) -> None:
        """Arbitrate pointer ownership between local desktop GLFW and remote Web clients.

        Must be called in ``post_new_frame`` (after ``ImGui::NewFrame()`` and before
        any GUI widgets render). In mirror mode, when the desktop window is focused,
        ``ImGui_ImplGlfw_NewFrame()`` polls the stationary desktop cursor every frame
        and overwrites ``io.mouse_pos``. This method detects whether the physical
        desktop mouse actually moved/clicked/scrolled; if not and a Web client owns
        the pointer, it restores the Web cursor position and refreshes ImGui's
        hovered-window / capture flags.
        """
        if not self.mirror_mode:
            return
        io = imgui.get_io()
        mx = float(io.mouse_pos.x)
        my = float(io.mouse_pos.y)
        valid_pos = mx > -1e10 and my > -1e10

        web_pos = self._last_web_mouse_pos
        matches_web = (
            valid_pos
            and web_pos is not None
            and abs(mx - web_pos[0]) <= 0.5
            and abs(my - web_pos[1]) <= 0.5
        )

        # Detect genuine physical desktop mouse activity
        desktop_moved = False
        if valid_pos and not matches_web:
            if self._last_desktop_mouse_pos is not None:
                dx = mx - self._last_desktop_mouse_pos[0]
                dy = my - self._last_desktop_mouse_pos[1]
                if abs(dx) > 1.0 or abs(dy) > 1.0:
                    desktop_moved = True
            self._last_desktop_mouse_pos = (mx, my)

        desktop_clicked = any(
            bool(io.mouse_clicked[b]) and b not in self._web_buttons_pressed_this_frame
            for b in range(5)
        )
        desktop_wheeled = (
            (float(io.mouse_wheel) != 0.0 or float(io.mouse_wheel_h) != 0.0)
            and not self._web_wheel_this_frame
        )

        if desktop_moved or desktop_clicked or desktop_wheeled:
            self._pointer_owner = "desktop"
            self._prev_applied_web_pos = None
            return

        if self._pointer_owner == "web" and web_pos is not None:
            wx, wy = web_pos
            prev_wx, prev_wy = self._prev_applied_web_pos if self._prev_applied_web_pos is not None else (wx, wy)
            if not matches_web:
                io.mouse_pos = imgui.ImVec2(wx, wy)
                io.mouse_pos_prev = imgui.ImVec2(prev_wx, prev_wy)
                io.mouse_delta = imgui.ImVec2(wx - prev_wx, wy - prev_wy)
                imgui.internal.update_hovered_window_and_capture_flags(io.mouse_pos)
            self._prev_applied_web_pos = (wx, wy)

    def _collect_headless_textures(self, dd: Any) -> list[bytes]:
        pkts: list[bytes] = []
        if dd.textures is None:
            return pkts
        for tex in dd.textures:
            st = tex.status
            if st == imgui.ImTextureStatus.want_create:
                tid = self._next_imgui_tex_id
                self._next_imgui_tex_id += 1
                raw = tex.get_pixels_array().tobytes()
                ur = tex.used_rect
                sig = (tex.unique_id, tex.width, tex.height, ur.x, ur.y, ur.w, ur.h)
                self._imgui_tex_cache[tid] = (sig, tex.width, tex.height, raw)
                pkts.append(_pack_texture_packet(TEX_OP_CREATE, tid, 0, 0, tex.width, tex.height, raw))
                tex.set_tex_id(tid)
                tex.set_status(imgui.ImTextureStatus.ok)
            elif st == imgui.ImTextureStatus.want_updates:
                tid = int(tex.get_tex_id())
                arr = tex.get_pixels_array().reshape((tex.height, tex.width, tex.bytes_per_pixel))
                full = arr.tobytes()
                ur = tex.used_rect
                sig = (tex.unique_id, tex.width, tex.height, ur.x, ur.y, ur.w, ur.h)
                self._imgui_tex_cache[tid] = (sig, tex.width, tex.height, full)
                rect = tex.update_rect
                if rect.w > 0 and rect.h > 0:
                    sub = arr[rect.y : rect.y + rect.h, rect.x : rect.x + rect.w, :].tobytes()
                    pkts.append(_pack_texture_packet(TEX_OP_UPDATE, tid, rect.x, rect.y, rect.w, rect.h, sub))
                else:
                    pkts.append(_pack_texture_packet(TEX_OP_CREATE, tid, 0, 0, tex.width, tex.height, full))
                tex.set_status(imgui.ImTextureStatus.ok)
            elif st == imgui.ImTextureStatus.want_destroy:
                tid = int(tex.get_tex_id())
                self._imgui_tex_cache.pop(tid, None)
                if tid:
                    pkts.append(_pack_texture_packet(TEX_OP_DESTROY, tid, 0, 0, 0, 0))
                tex.set_tex_id(0)
                tex.set_status(imgui.ImTextureStatus.destroyed)
        return pkts

    def _collect_mirror_textures(self, dd: Any) -> list[bytes]:
        pkts: list[bytes] = []
        if dd.textures is None:
            return pkts
        seen: set[int] = set()
        for tex in dd.textures:
            tid = int(tex.get_tex_id())
            if tid <= 0:
                continue
            seen.add(tid)
            ur = tex.used_rect
            sig = (tex.unique_id, tex.width, tex.height, ur.x, ur.y, ur.w, ur.h)
            cached = self._imgui_tex_cache.get(tid)
            if cached is None or cached[0] != sig:
                arr = tex.get_pixels_array()
                if arr is not None and arr.size > 0:
                    raw = arr.tobytes()
                    self._imgui_tex_cache[tid] = (sig, tex.width, tex.height, raw)
                    pkts.append(_pack_texture_packet(TEX_OP_CREATE, tid, 0, 0, tex.width, tex.height, raw))
        for old_tid in list(self._imgui_tex_cache.keys()):
            if old_tid not in seen:
                self._imgui_tex_cache.pop(old_tid, None)
                pkts.append(_pack_texture_packet(TEX_OP_DESTROY, old_tid, 0, 0, 0, 0))
        return pkts

    def serialize_draw_data(
        self,
        dd: Any,
        modes: set[str] | None = None,
    ) -> tuple[list[bytes], dict[str, bytes]]:
        """Serialize current ``ImDrawData`` into ``(texture_packets, {mode: frame_packet})``."""
        if self.mirror_mode:
            tex_pkts = self._collect_mirror_textures(dd)
        else:
            tex_pkts = self._collect_headless_textures(dd)

        if self._pending_gl_tex_pkts:
            tex_pkts.extend(self._pending_gl_tex_pkts)
            self._pending_gl_tex_pkts.clear()

        want_modes = {resolve_compress_mode(m) for m in (modes or {self.default_compress})}
        need_raw = "none" in want_modes
        need_shuffled = bool(want_modes & {"zstd", "lz4"})

        cmd_lists = dd.cmd_lists
        raw_payload = bytearray(struct.pack("<H", len(cmd_lists))) if need_raw else None
        shuf_payload = bytearray(struct.pack("<H", len(cmd_lists))) if need_shuffled else None

        for dl in cmd_lists:
            vtx_n = dl.vtx_buffer.size()
            idx_n = dl.idx_buffer.size()
            cmds_packed = bytearray()
            cmd_n = 0
            for cmd in dl.cmd_buffer:
                ec = int(cmd.elem_count)
                if ec == 0:
                    continue
                clip = cmd.clip_rect
                tid = int(cmd.get_tex_id())
                cmds_packed.extend(
                    _CMD_FMT.pack(
                        float(clip.x),
                        float(clip.y),
                        float(clip.z),
                        float(clip.w),
                        ec,
                        int(cmd.idx_offset),
                        int(cmd.vtx_offset),
                        tid,
                    )
                )
                cmd_n += 1

            lhdr = _LIST_HDR.pack(vtx_n, idx_n, cmd_n)
            vtx_raw = ctypes.string_at(dl.vtx_buffer.data_address(), vtx_n * 20) if vtx_n > 0 else b""
            idx_raw = ctypes.string_at(dl.idx_buffer.data_address(), idx_n * 4) if idx_n > 0 else b""

            if raw_payload is not None:
                raw_payload.extend(lhdr)
                raw_payload.extend(vtx_raw)
                raw_payload.extend(idx_raw)
                raw_payload.extend(cmds_packed)
            if shuf_payload is not None:
                shuf_payload.extend(lhdr)
                shuf_payload.extend(_shuffle_bytes(vtx_raw, 20))
                shuf_payload.extend(_shuffle_bytes(idx_raw, 4))
                shuf_payload.extend(cmds_packed)

        self._frame_id += 1
        io = imgui.get_io()
        cursor = int(imgui.get_mouse_cursor()) & 0xFF
        ime_data = imgui.get_current_context().platform_ime_data
        want_ime = bool(io.want_text_input or ime_data.want_visible or ime_data.want_text_input)
        flags_word = cursor | (0x100 if want_ime else 0) | (0x200 if self.mirror_mode else 0)

        def _make_pkt(comp_code: int, body: bytes) -> bytes:
            hdr = _FRAME_HDR.pack(
                PKT_FRAME,
                comp_code,
                float(dd.display_pos.x),
                float(dd.display_pos.y),
                float(dd.display_size.x),
                float(dd.display_size.y),
                float(dd.framebuffer_scale.x),
                float(dd.framebuffer_scale.y),
                self._frame_id,
                flags_word,
                float(ime_data.input_pos.x),
                float(ime_data.input_pos.y),
                float(ime_data.input_line_height),
            )
            return hdr + body

        shuf_bytes = bytes(shuf_payload) if shuf_payload is not None else b""
        frame_pkts: dict[str, bytes] = {}
        for m in want_modes:
            if m == "zstd" and _zstd_compress_fn is not None:
                frame_pkts[m] = _make_pkt(COMP_ZSTD_SHUFFLE, _zstd_compress_fn(shuf_bytes))
            elif m == "lz4" and _lz4_compress_fn is not None:
                frame_pkts[m] = _make_pkt(COMP_LZ4_SHUFFLE, _lz4_compress_fn(shuf_bytes))
            else:
                if raw_payload is None:
                    # Fallback if requested codec wasn't available
                    raw_body = shuf_bytes
                    frame_pkts[m] = _make_pkt(COMP_NONE, raw_body)
                else:
                    frame_pkts[m] = _make_pkt(COMP_NONE, bytes(raw_payload))
        return tex_pkts, frame_pkts

    def _build_full_texture_sync(self) -> list[bytes]:
        pkts: list[bytes] = []
        for tid, (_sig, w, h, raw) in self._imgui_tex_cache.items():
            pkts.append(_pack_texture_packet(TEX_OP_CREATE, tid, 0, 0, w, h, raw))
        for tid, (w, h, nearest, raw) in get_cached_textures().items():
            pkts.append(_pack_texture_packet(TEX_OP_CREATE, tid, 0, 0, w, h, raw, nearest=nearest))
        return pkts

    def _active_modes(self) -> set[str]:
        modes = {self._client_modes.get(ws, self.default_compress) for ws in self._clients}
        return modes or {self.default_compress}

    async def _mirror_sender_loop(self) -> None:
        """Single-consumer background sender for mirror mode (drops stale frames, never piles up tasks)."""
        assert self._mirror_send_event is not None
        while True:
            try:
                await self._mirror_send_event.wait()
                self._mirror_send_event.clear()
                frame_pkts = self._latest_mirror_frame
                self._latest_mirror_frame = None
                tex_pkts = self._pending_mirror_tex_pkts
                self._pending_mirror_tex_pkts = []
                if not frame_pkts or not self._clients:
                    continue
                new_clients = list(self._new_clients)
                self._new_clients.clear()
                full_sync = self._build_full_texture_sync() if new_clients else []
                existing = [ws for ws in list(self._clients) if ws not in new_clients]
                await self._send_batch(existing, new_clients, full_sync, tex_pkts, frame_pkts)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                print(f"[imgui-kit web] mirror sender error: {exc!r}")

    def schedule_broadcast(self, dd: Any) -> None:
        """Capture ``ImDrawData`` synchronously and hand latest frame to the single mirror sender."""
        if self.settle_frames > 0:
            self.settle_frames -= 1
        if not self._clients or dd is None:
            return
        if dd.display_size.x <= 0.0 or dd.display_size.y <= 0.0 or len(dd.cmd_lists) == 0:
            return
        tex_pkts, frame_pkts = self.serialize_draw_data(dd, modes=self._active_modes())
        if tex_pkts:
            self._pending_mirror_tex_pkts.extend(tex_pkts)
        self._latest_mirror_frame = frame_pkts
        if self._mirror_send_event is not None:
            self._mirror_send_event.set()

    async def broadcast_now(self, dd: Any) -> None:
        """Capture ``ImDrawData`` and await WebSocket delivery (headless mode)."""
        if dd is None:
            return
        # Always process ImTextureData in headless mode even if 0 clients connected
        if not self._clients:
            self._collect_headless_textures(dd)
            return
        if dd.display_size.x <= 0.0 or dd.display_size.y <= 0.0 or len(dd.cmd_lists) == 0:
            self._collect_headless_textures(dd)
            return
        tex_pkts, frame_pkts = self.serialize_draw_data(dd, modes=self._active_modes())
        new_clients = list(self._new_clients)
        self._new_clients.clear()
        full_sync = self._build_full_texture_sync() if new_clients else []
        existing = [ws for ws in list(self._clients) if ws not in new_clients]
        await self._send_batch(existing, new_clients, full_sync, tex_pkts, frame_pkts)

    async def _safe_send_packets(self, ws: Any, packets: list[bytes]) -> bool:
        if ws.closed:
            return False
        try:
            for p in packets:
                await asyncio.wait_for(ws.send_bytes(p), timeout=1.0)
            return True
        except Exception:
            self._clients.discard(ws)
            self._client_modes.pop(ws, None)
            self._new_clients.discard(ws)
            # Never await ws.close() unconditionally: on a stalled/half-closed socket
            # aiohttp's ws.close() awaits writer.drain() and deadlocks the event loop.
            try:
                req = getattr(ws, "_req", None)
                transport = getattr(req, "transport", None) if req is not None else None
                if transport is not None:
                    transport.close()
                else:
                    await asyncio.wait_for(ws.close(), timeout=0.15)
            except Exception:
                pass
            return False

    async def _send_batch(
        self,
        existing: list[Any],
        new_clients: list[Any],
        full_sync: list[bytes],
        tex_pkts: list[bytes],
        frame_pkts: dict[str, bytes],
    ) -> None:
        default_pkt = next(iter(frame_pkts.values()))
        for ws in new_clients:
            mode = self._client_modes.get(ws, self.default_compress)
            fpkt = frame_pkts.get(mode, default_pkt)
            await self._safe_send_packets(ws, [*full_sync, fpkt])

        for ws in existing:
            mode = self._client_modes.get(ws, self.default_compress)
            fpkt = frame_pkts.get(mode, default_pkt)
            await self._safe_send_packets(ws, [*tex_pkts, fpkt])

    async def wait_next_frame(self, *, active_fps: float = 30.0, idle_timeout: float = 0.25, busy: bool = False) -> None:
        if self._dirty_event is None:
            await asyncio.sleep(1.0 / active_fps)
            return
        if self.settle_frames > 0:
            self.settle_frames -= 1
            self._dirty_event.clear()
            await asyncio.sleep(0)
            return
        if busy:
            self._dirty_event.clear()
            await asyncio.sleep(1.0 / max(1.0, active_fps))
            return
        try:
            await asyncio.wait_for(self._dirty_event.wait(), timeout=idle_timeout)
        except asyncio.TimeoutError:
            pass
        self._dirty_event.clear()
