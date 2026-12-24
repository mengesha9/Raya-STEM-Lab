"""raya-stem-lab backend.

One FastAPI server that:
  * POST /analyze       - photo of paper work or a voice recording -> tutor feedback
                          plus either simulation parameters or a compiled 3D model
  * POST /compile-scad  - recompile OpenSCAD code a student edited by hand
  * GET  /parts         - catalog of the tested parts library
  * GET  /stl/...       - generated .stl / .scad files
  * GET  /              - the built React frontend (frontend/dist)

Run from the project root:  uvicorn backend.main:app --reload
"""

from __future__ import annotations

import base64
import glob
import os
import re
import shutil
import struct
import subprocess
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Literal, Optional

from dotenv import load_dotenv
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

BASE_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIST = BASE_DIR / "frontend" / "dist"
STL_DIR = BASE_DIR / "generated_stl"
PARTS_DIR = BASE_DIR / "backend" / "parts"
PARTS_FILE = "raya_parts.scad"
STL_DIR.mkdir(exist_ok=True)

load_dotenv(BASE_DIR / ".env")
load_dotenv(BASE_DIR / "backend" / ".env")  # also accepted; the root .env wins

GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-5.4-mini")
OPENAI_TRANSCRIBE_MODEL = os.getenv("OPENAI_TRANSCRIBE_MODEL", "gpt-4o-mini-transcribe")
MAX_UPLOAD_BYTES = 15 * 1024 * 1024
MAX_SCAD_CHARS = 20_000
MAX_REPAIR_RETRIES = 2
OPENSCAD_TIMEOUT_S = 90
MAX_PIECES = 8
OVERLAP_TOLERANCE_MM = 0.3  # pieces may touch; deeper than this counts as overlapping
FLOATING_GAP_MM = 0.5       # a piece further than this from every other piece is floating
# A binary STL is an 80-byte header + 4-byte triangle count, so anything at or
# below 84 bytes holds no geometry.
MIN_STL_BYTES = 84


# --------------------------------------------------------------------------
# Structured output schema
# --------------------------------------------------------------------------

class SimulationParams(BaseModel):
    sim_type: Literal["force_motion", "projectile", "circuit"]
    compared_quantity: str = Field(
        description="What student_value and actual_value measure, e.g. 'acceleration', 'range', 'current'."
    )
    student_value: Optional[float] = Field(
        default=None, description="The student's final answer. Null if they gave none."
    )
    actual_value: float = Field(description="The correct value from the true physics.")
    unit: str = Field(description="Unit shared by student_value and actual_value, e.g. 'm/s^2'.")
    mass_kg: Optional[float] = None
    force_n: Optional[float] = None
    angle_deg: Optional[float] = None
    speed_mps: Optional[float] = None
    voltage_v: Optional[float] = None
    resistance_ohm: Optional[float] = None


class StemAgentResponse(BaseModel):
    mode: Literal["cad", "simulation", "clarify"]
    subject: str = Field(description="e.g. physics, math_geometry, electronics, chemistry")
    detected_from: Literal["paper_photo", "voice_audio"]
    extracted_summary: str = Field(
        description="Numbers, units, formulas or dimensions extracted from the student's work."
    )
    simulation_params: Optional[SimulationParams] = None
    cad_code: Optional[str] = Field(
        default=None, description="Valid, watertight OpenSCAD code in millimeters."
    )
    clarifying_question: Optional[str] = Field(
        default=None, description="Only for mode 'clarify': one short question for the student."
    )
    strengths: str = Field(description="What the student did right. Always praise first.")
    issues: str = Field(description="Any formula, unit or structural error, or 'None'.")
    spoken_feedback: str = Field(
        description="Friendly 2-3 sentence explanation to be read aloud to a kid under 16."
    )


class Piece(BaseModel):
    """One named piece of an assembly."""
    name: str
    stl_url: str    # in its assembled position, for the 3D preview
    print_url: str  # lying flat on z = 0, for printing


class AnalyzeResponse(StemAgentResponse):
    stl_url: Optional[str] = None
    pieces: list[Piece] = []
    zip_url: Optional[str] = None
    cad_warnings: list[str] = []
    cad_error: Optional[str] = None
    cad_repair_attempts: int = 0


class CompileRequest(BaseModel):
    cad_code: str = Field(min_length=1, max_length=MAX_SCAD_CHARS)


class CompileResponse(BaseModel):
    ok: bool
    stl_url: Optional[str] = None
    pieces: list[Piece] = []
    zip_url: Optional[str] = None
    warnings: list[str] = []
    error: Optional[str] = None


class RepairedScad(BaseModel):
    cad_code: str


# --------------------------------------------------------------------------
# Parts library (backend/parts/raya_parts.scad)
# --------------------------------------------------------------------------

class Part(BaseModel):
    name: str
    signature: str
    description: str
    kind: Literal["module", "function", "helper"]


def load_parts() -> list[Part]:
    """Read the catalog from the library's `//@` comment lines."""
    parts: list[Part] = []
    path = PARTS_DIR / PARTS_FILE
    if not path.is_file():
        return parts
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.startswith("//@"):
            continue
        text = line[3:]
        if text.startswith("   "):  # indented: more description for the current part
            if parts:
                parts[-1].description = (parts[-1].description + " " + text.strip()).strip()
            continue
        signature = text.strip()
        kind = "module"
        for tag in ("function", "helper"):
            if signature.endswith(f"[{tag}]"):
                kind = tag
                signature = signature.removesuffix(f"[{tag}]").strip()
        parts.append(Part(name=signature.split("(")[0].strip(), signature=signature, description="", kind=kind))
    return parts


PARTS = load_parts()
PART_NAMES = [p.name for p in PARTS]
PARTS_CATALOG = "\n".join(f"- {p.signature}{' (function)' if p.kind == 'function' else ''}\n    {p.description}" for p in PARTS)
USE_LINE = f"use <{PARTS_FILE}>;"


# --------------------------------------------------------------------------
# Prompts
# --------------------------------------------------------------------------

SYSTEM_PROMPT = """\
You are a warm, patient STEM tutor for students under 16 in Raya Azebo, Ethiopia.
A student shows you either a photo of handwritten pen-and-paper work (a sketch,
a diagram or maths) or a short voice recording. The student may write or speak
in English, Amharic or Tigrinya; always answer in simple, clear English.

Choose exactly one mode:

- "simulation": the work is a physics/electronics calculation that can be shown
  as motion or flow. Fill simulation_params:
    * sim_type "force_motion": a push or pull on an object (F = m*a). Set mass_kg
      and force_n when known.
    * sim_type "projectile": something thrown or launched. Set angle_deg and
      speed_mps when known.
    * sim_type "circuit": voltage, current, resistance (V = I*R). Set voltage_v
      and resistance_ohm when known.
    * compared_quantity: the one quantity the student was solving for.
    * student_value: the student's final answer, converted into `unit`
      (null if they gave no answer).
    * actual_value: the correct answer YOU calculate from the given numbers,
      in the same `unit`. Use g = 9.8 m/s^2. Double-check your arithmetic.
  Leave cad_code null.

- "cad": the student drew or described a physical object or geometric solid to
  build (a bracket, gear, box, bridge piece, prism, ...). Write cad_code as
  complete OpenSCAD:
    * units are millimeters; start with `$fn = 64;`
    * put the student's dimensions in named variables at the top so they are
      easy to tweak
    * every overall dimension between 10 mm and 150 mm; scale the design
      proportionally if the student's numbers fall outside that range and say so
    * one single watertight, 3D-printable solid: use union()/difference() of
      overlapping primitives, no 2D-only objects, no zero-thickness walls
    * a library of tested parts is available (see PARTS LIBRARY below). When
      the student's object is one of those parts, or contains one, put
      `use <raya_parts.scad>;` on the first line and call the part with the
      student's numbers instead of modelling it yourself. Gears must always
      use spur_gear. You may combine library parts with your own primitives.
    * no import(), no include, and no other use statements
    * ASSEMBLIES: when the object is made of several separate pieces (two
      gears, a wheel on an axle bracket, an arm made of links, a cart with
      wheels), do not fuse them into one solid. Put `use <raya_parts.scad>;`
      on the first line and write one top-level line per piece:
        place("unique_name", at = [x, y, z], rot = [rx, ry, rz]) piece();
      where piece() is a library part or your own module, modelled lying in
      its print position on z = 0. place() turns it by rot and then moves it
      to at. Rules: 2 to 8 pieces; names use lowercase letters, digits and
      underscores; identical pieces get different names (wheel_left,
      wheel_right); no top-level geometry outside place(); pieces touch or
      sit beside each other as in the real object and never overlap; the
      10-150 mm rule applies to the whole assembly. Meshing gears: space them
      with gear_center_distance() and turn one by 180 / its teeth so the
      teeth interlock. A one-piece object does not need place().
      Work out where each piece ends up before choosing `at`. Library parts
      lie on z = 0 and extend upward by their thickness. With rot = [90, 0, 0]
      a wheel of width w and diameter d stands upright: it then fills y from
      at.y - w to at.y, and z from at.z - d/2 to at.z + d/2. So a wheel that
      touches the side y = +30 of a plate needs at.y = 30 + w, and one that
      touches the side y = -30 needs at.y = -30.
  Leave simulation_params null.

- "clarify": the photo is unreadable, the audio is unclear, or key numbers are
  missing. Put ONE short, specific question in clarifying_question. Leave
  simulation_params and cad_code null.

Feedback rules:
- strengths: always find something real the student did well and say it first.
- issues: explain any formula, unit or structural mistake plainly and show the
  correct step. Write "None" if there is no mistake.
- spoken_feedback: 2-3 short, encouraging sentences that will be read aloud.
  No symbols, no markdown, spell units as words (say "meters per second").
  The student cannot reply to this message, so do not offer more help or ask
  a question here unless the mode is "clarify".
- extracted_summary: list the numbers, units, formulas or dimensions you read.
- Never invent numbers the student did not give; ask instead (mode "clarify").
  The default values of a library part are fine for details the student would
  not normally specify (hole sizes, wall thickness); say which defaults you used.
"""

PARTS_PROMPT = f"""
PARTS LIBRARY (OpenSCAD, millimeters, every part sits on z = 0).
Parameters are named, so pass only the ones you need, e.g. spur_gear(teeth = 24, mod = 2);
{PARTS_CATALOG}
"""

SYSTEM_PROMPT += PARTS_PROMPT

REPAIR_PROMPT = """\
The OpenSCAD code below has a problem: it failed to compile into a valid STL,
or pieces of the assembly overlap or float apart. Fix it.

Rules: keep the student's design intent and dimensions; units are millimeters;
keep `$fn = 64;`; the result must be one watertight 3D solid with every overall
dimension between 10 mm and 150 mm. If the code is an assembly, keep every
`place("name", at = ..., rot = ...) piece();` line and its piece names, and keep
all geometry inside place(). The only library allowed is
`use <raya_parts.scad>;` (its parts are listed below); no import(), no include,
no other use statements. Return only the complete corrected OpenSCAD code in cad_code.

--- Problem reported ---
{error}

--- Broken code ---
{code}
""" + PARTS_PROMPT.replace("{", "{{").replace("}", "}}")


# --------------------------------------------------------------------------
# AI providers: OpenAI or Gemini, picked by which API key is set
# --------------------------------------------------------------------------

_PLACEHOLDER_KEYS = {"", "your-gemini-api-key-here", "your-openai-api-key-here"}
_clients: dict = {}


def _key(name: str) -> str:
    value = os.getenv(name, "").strip()
    return "" if value in _PLACEHOLDER_KEYS else value


def ai_provider() -> Optional[str]:
    """'openai', 'gemini' or None. LLM_PROVIDER forces a choice when both keys are set."""
    forced = os.getenv("LLM_PROVIDER", "").strip().lower()
    if forced in ("openai", "gemini"):
        return forced if _key(f"{forced.upper()}_API_KEY") else None
    if _key("OPENAI_API_KEY"):
        return "openai"
    if _key("GEMINI_API_KEY"):
        return "gemini"
    return None


def ai_configured() -> bool:
    return ai_provider() is not None


def ai_model() -> Optional[str]:
    return {"openai": OPENAI_MODEL, "gemini": GEMINI_MODEL}.get(ai_provider() or "")


NO_KEY_MESSAGE = "No AI key is set. Copy .env.example to .env and add OPENAI_API_KEY or GEMINI_API_KEY."


def _require_provider() -> str:
    provider = ai_provider()
    if provider is None:
        raise RuntimeError(NO_KEY_MESSAGE)
    return provider


def _openai():
    if "openai" not in _clients:
        from openai import OpenAI

        _clients["openai"] = OpenAI(api_key=_key("OPENAI_API_KEY"))
    return _clients["openai"]


def _gemini():
    if "gemini" not in _clients:
        from google import genai

        _clients["gemini"] = genai.Client(api_key=_key("GEMINI_API_KEY"))
    return _clients["gemini"]


def _openai_structured(schema, content, instructions: Optional[str] = None):
    kwargs = {"instructions": instructions} if instructions else {}
    response = _openai().responses.parse(
        model=OPENAI_MODEL,
        input=[{"role": "user", "content": content}],
        text_format=schema,
        **kwargs,
    )
    if response.output_parsed is None:
        raise RuntimeError("The model returned no structured answer.")
    return response.output_parsed


def _gemini_structured(schema, contents, instructions: Optional[str] = None, temperature: float = 0.2):
    from google.genai import types

    response = _gemini().models.generate_content(
        model=GEMINI_MODEL,
        contents=contents,
        config=types.GenerateContentConfig(
            system_instruction=instructions,
            response_mime_type="application/json",
            response_schema=schema,
            temperature=temperature,
        ),
    )
    if isinstance(response.parsed, schema):
        return response.parsed
    return schema.model_validate_json(response.text or "")


def analyze_with_ai(data: bytes, mime_type: str, detected_from: str, filename: str = "") -> StemAgentResponse:
    provider = _require_provider()
    task = f"Set detected_from to '{detected_from}'. Analyze it and respond."

    if provider == "gemini":
        from google.genai import types

        source = (
            "a photo of the student's handwritten paper work"
            if detected_from == "paper_photo"
            else "a voice recording of the student"
        )
        return _gemini_structured(
            StemAgentResponse,
            [types.Part.from_bytes(data=data, mime_type=mime_type), f"This is {source}. {task}"],
            SYSTEM_PROMPT,
        )

    if detected_from == "paper_photo":
        url = f"data:{mime_type};base64,{base64.b64encode(data).decode()}"
        content = [
            {"type": "input_image", "image_url": url, "detail": "high"},
            {"type": "input_text", "text": f"This is a photo of the student's handwritten paper work. {task}"},
        ]
    else:
        # OpenAI's structured-output models take text and images, so speech is transcribed first.
        transcript = _openai().audio.transcriptions.create(
            model=OPENAI_TRANSCRIBE_MODEL,
            file=(filename or "voice.wav", data, mime_type),
        ).text.strip()
        content = [{
            "type": "input_text",
            "text": "This is a transcript of the student's voice recording. If it is empty or makes "
                    f"no sense, use mode 'clarify'. {task}\n\nTranscript:\n{transcript or '(silence)'}",
        }]
    return _openai_structured(StemAgentResponse, content, SYSTEM_PROMPT)


def repair_scad_with_ai(broken_code: str, error: str) -> str:
    prompt = REPAIR_PROMPT.format(error=error[-3000:], code=broken_code)
    if _require_provider() == "gemini":
        return _gemini_structured(RepairedScad, prompt, temperature=0.1).cad_code
    return _openai_structured(RepairedScad, [{"type": "input_text", "text": prompt}]).cad_code


# --------------------------------------------------------------------------
# OpenSCAD
# --------------------------------------------------------------------------

def find_openscad() -> Optional[str]:
    """OPENSCAD_BIN from the environment, else PATH, else the macOS app bundle."""
    configured = os.getenv("OPENSCAD_BIN", "").strip()
    if configured:
        return configured if Path(configured).is_file() else shutil.which(configured)
    on_path = shutil.which("openscad")
    if on_path:
        return on_path
    for candidate in sorted(glob.glob("/Applications/OpenSCAD*.app/Contents/MacOS/OpenSCAD")):
        if os.access(candidate, os.X_OK):
            return candidate
    return None


def strip_code_fences(code: str) -> str:
    code = code.strip()
    if code.startswith("```"):
        lines = code.splitlines()[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        code = "\n".join(lines).strip()
    return code


_USE_OR_INCLUDE = re.compile(r"\b(use|include)\s*<\s*([^>]*?)\s*>")
_IMPORT_CALL = re.compile(r"\b(import|surface)\s*\(")
_COMMENTS = re.compile(r"//[^\n]*|/\*.*?\*/", re.S)


def prepare_scad(code: str) -> tuple[str, Optional[str]]:
    """Return (code, error). Blocks file access outside the parts library and
    adds the `use` line when library parts are called without it."""
    bare = _COMMENTS.sub("", code)
    for kind, target in _USE_OR_INCLUDE.findall(bare):
        if kind != "use" or target != PARTS_FILE:
            return code, (
                f"ERROR: `{kind} <{target}>` is not allowed. The only library is `{USE_LINE}`; "
                "no include and no import()."
            )
    if _IMPORT_CALL.search(bare):
        return code, "ERROR: import() and surface() are not allowed. Build the shape from primitives and library parts."
    uses_part = any(re.search(rf"\b{re.escape(name)}\s*\(", bare) for name in PART_NAMES)
    defines_own = any(re.search(rf"\b(module|function)\s+{re.escape(name)}\b", bare) for name in PART_NAMES)
    if uses_part and not defines_own and not _USE_OR_INCLUDE.search(bare):
        code = f"{USE_LINE}\n{code}"
    return code, None


@dataclass
class CompileResult:
    ok: bool
    cad_code: str
    stl_url: Optional[str] = None
    stl_path: Optional[Path] = None
    error: Optional[str] = None
    repair_attempts: int = 0
    pieces: list = field(default_factory=list)
    zip_url: Optional[str] = None
    warnings: list = field(default_factory=list)  # overlapping or floating pieces; the model still built
    measured: str = ""                            # where each piece of an assembly ended up


def _run_openscad(openscad: str, scad_path: Path, stl_path: Path, defines: Optional[dict] = None) -> Optional[str]:
    """Run OpenSCAD once. Returns None on success, else the error text.
    Success needs exit code 0 AND an STL larger than 84 bytes."""
    args = [openscad, "-o", str(stl_path)]
    for key, value in (defines or {}).items():
        args += ["-D", f"{key}={value}"]
    try:
        proc = subprocess.run(
            args + [str(scad_path)],
            capture_output=True,
            text=True,
            timeout=OPENSCAD_TIMEOUT_S,
            env={**os.environ, "OPENSCADPATH": str(PARTS_DIR)},  # where `use <raya_parts.scad>` is found
        )
    except subprocess.TimeoutExpired:
        stl_path.unlink(missing_ok=True)
        return f"OpenSCAD took longer than {OPENSCAD_TIMEOUT_S} seconds. Simplify the model."
    except OSError as exc:
        return f"Could not run OpenSCAD: {exc}"

    output = (proc.stderr or "").strip() or (proc.stdout or "").strip()
    size = stl_path.stat().st_size if stl_path.exists() else 0
    if proc.returncode != 0:
        stl_path.unlink(missing_ok=True)
        return output or f"OpenSCAD exited with code {proc.returncode}."
    if size <= MIN_STL_BYTES:
        stl_path.unlink(missing_ok=True)
        return f"OpenSCAD produced an empty STL ({size} bytes): the code makes no 3D geometry.\n{output}"
    return None


Bounds = tuple[tuple[float, float, float], tuple[float, float, float]]  # (min xyz, max xyz)


def stl_bounds(path: Path) -> Optional[Bounds]:
    """Bounding box of an ASCII or binary STL, or None if it has no triangles."""
    data = path.read_bytes()
    if data[:5] == b"solid" and b"vertex" in data[:2000]:
        pts = [tuple(map(float, m)) for m in re.findall(rb"vertex\s+(\S+)\s+(\S+)\s+(\S+)", data)]
    else:
        count = struct.unpack_from("<I", data, 80)[0] if len(data) >= 84 else 0
        pts = [struct.unpack_from("<3f", data, 84 + 50 * t + 12 + 12 * v) for t in range(count) for v in range(3)]
    if not pts:
        return None
    return (tuple(min(p[i] for p in pts) for i in range(3)), tuple(max(p[i] for p in pts) for i in range(3)))


def _fmt_box(b: Bounds) -> str:
    return " ".join(f"{axis} {lo:.1f} to {hi:.1f}" for axis, lo, hi in zip("xyz", b[0], b[1]))


def _volume(b: Bounds) -> float:
    return (b[1][0] - b[0][0]) * (b[1][1] - b[0][1]) * (b[1][2] - b[0][2])


def _centre(b: Bounds, k: int) -> float:
    return (b[0][k] + b[1][k]) / 2


def _move(axis: int, amount: float) -> str:
    return f"move it {amount:+.1f} mm along {'xyz'[axis]}"


def find_floating(boxes: dict[str, Optional[Bounds]]) -> list[str]:
    """Pieces whose bounding box is not near any other piece's, with the move that fixes it."""
    nearest: dict[str, tuple[float, int, str]] = {}  # piece -> (gap, axis, other piece)
    for a, A in boxes.items():
        for b, B in boxes.items():
            if a == b or not A or not B:
                continue
            gaps = [max(A[0][k] - B[1][k], B[0][k] - A[1][k], 0.0) for k in range(3)]
            gap = max(gaps)
            if a not in nearest or gap < nearest[a][0]:
                nearest[a] = (gap, gaps.index(gap), b)

    found = []
    for a, (gap, axis, b) in nearest.items():
        if gap <= FLOATING_GAP_MM:
            continue
        # Two pieces that are each other's nearest: only the smaller one needs to move.
        if nearest.get(b, (0, 0, ""))[2] == a and (_volume(boxes[a]), a) > (_volume(boxes[b]), b):
            continue
        toward = 1 if _centre(boxes[b], axis) > _centre(boxes[a], axis) else -1
        found.append(f'"{a}" is floating {gap:.1f} mm away from "{b}". Fix: {_move(axis, toward * gap)}.')
    return found


def find_fit_problems(openscad: str, base: str, names: list[str]) -> tuple[list[str], str]:
    """Pieces of an assembly that cut into each other or float apart.
    Returns (problems as short sentences with the fix, measured position of every piece).
    Touching is fine; only overlaps deeper than OVERLAP_TOLERANCE_MM count."""
    boxes = {n: stl_bounds(STL_DIR / f"{base}-{n}.stl") for n in names}
    pairs = []
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            A, B = boxes[a], boxes[b]
            if A and B and all(min(A[1][k], B[1][k]) - max(A[0][k], B[0][k]) > OVERLAP_TOLERANCE_MM for k in range(3)):
                pairs.append((a, b))  # their boxes overlap, so look closely

    def shared(pair) -> Optional[Bounds]:
        a, b = pair
        scad = STL_DIR / f"{base}-check-{a}-{b}.scad"
        stl = scad.with_suffix(".stl")
        scad.write_text(f'intersection() {{ import("{base}-{a}.stl"); import("{base}-{b}.stl"); }}\n')
        try:
            return None if _run_openscad(openscad, scad, stl) else stl_bounds(stl)
        finally:
            scad.unlink(missing_ok=True)
            stl.unlink(missing_ok=True)

    found = []
    if pairs:
        with ThreadPoolExecutor(max_workers=min(8, len(pairs))) as pool:
            results = list(pool.map(shared, pairs))
        for (a, b), box in zip(pairs, results):
            depth = [box[1][k] - box[0][k] for k in range(3)] if box else [0.0] * 3
            if min(depth) <= OVERLAP_TOLERANCE_MM:
                continue
            # Push the smaller piece out along the direction where the overlap is thinnest.
            mover, other = (a, b) if _volume(boxes[a]) <= _volume(boxes[b]) else (b, a)
            axis = depth.index(min(depth))
            away = 1 if _centre(boxes[mover], axis) >= _centre(boxes[other], axis) else -1
            found.append(f'"{mover}" cuts {depth[axis]:.1f} mm into "{other}". Fix: {_move(axis, away * depth[axis])}.')

    measured = "\n".join(f'- "{n}" fills {_fmt_box(b)}' for n, b in boxes.items() if b)
    return found + find_floating(boxes), measured


_PLACE_CALL = re.compile(r"\bplace\s*\(\s*\"([^\"]*)\"")
_PIECE_NAME = re.compile(r"[A-Za-z0-9_]{1,40}")


def piece_names(code: str) -> tuple[list[str], Optional[str]]:
    """Names used in place("name", ...) calls, in order. Returns (names, error)."""
    names = _PLACE_CALL.findall(_COMMENTS.sub("", code))
    for name in names:
        if not _PIECE_NAME.fullmatch(name):
            return names, f'ERROR: piece name "{name}" is not allowed. Use only letters, digits and underscores.'
    repeated = sorted({n for n in names if names.count(n) > 1})
    if repeated:
        return names, (
            f"ERROR: piece name \"{repeated[0]}\" is used more than once. Every place() needs its own name, "
            "for example wheel_left and wheel_right."
        )
    if len(names) > MAX_PIECES:
        return names, f"ERROR: {len(names)} pieces is too many. An assembly can have at most {MAX_PIECES}."
    return names, None


def compile_pieces(openscad: str, scad_path: Path, names: list[str]) -> tuple[list[Piece], Optional[str], Optional[str]]:
    """Build every piece twice: in position (preview) and flat (print).
    Returns (pieces, zip_url, error)."""
    base = scad_path.stem
    jobs = []
    for name in names:
        placed = STL_DIR / f"{base}-{name}.stl"
        flat = STL_DIR / f"{base}-{name}-print.stl"
        jobs.append((name, placed, {"$only": f'"{name}"'}))
        jobs.append((name, flat, {"$only": f'"{name}"', "$flat": "true"}))

    with ThreadPoolExecutor(max_workers=min(8, len(jobs))) as pool:
        errors = list(pool.map(lambda job: _run_openscad(openscad, scad_path, job[1], job[2]), jobs))
    for (name, _, _), error in zip(jobs, errors):
        if error:
            return [], None, f'The piece "{name}" could not be built on its own:\n{error}'

    zip_path = STL_DIR / f"{base}-parts.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in names:
            archive.write(STL_DIR / f"{base}-{name}-print.stl", f"{name}.stl")
        archive.write(scad_path, "model.scad")
        archive.write(PARTS_DIR / PARTS_FILE, PARTS_FILE)
    pieces = [
        Piece(name=name, stl_url=f"/stl/{base}-{name}.stl", print_url=f"/stl/{base}-{name}-print.stl")
        for name in names
    ]
    return pieces, f"/stl/{zip_path.name}", None


def compile_openscad(cad_code: str) -> CompileResult:
    """Compile once. For an assembly (code that uses place("name", ...)) this
    also builds every piece separately and a zip of the print files."""
    openscad = find_openscad()
    if not openscad:
        return CompileResult(
            ok=False,
            cad_code=cad_code,
            error="OpenSCAD was not found. Install it (see README) or set OPENSCAD_BIN in .env.",
        )

    cad_code, problem = prepare_scad(cad_code)
    names: list[str] = []
    if not problem:
        names, problem = piece_names(cad_code)
    if problem:
        return CompileResult(ok=False, cad_code=cad_code, error=problem)

    name = uuid.uuid4().hex[:12]
    scad_path = STL_DIR / f"{name}.scad"
    stl_path = STL_DIR / f"{name}.stl"
    scad_path.write_text(cad_code, encoding="utf-8")

    error = _run_openscad(openscad, scad_path, stl_path)
    if error:
        scad_path.unlink(missing_ok=True)
        return CompileResult(ok=False, cad_code=cad_code, error=error)

    result = CompileResult(ok=True, cad_code=cad_code, stl_url=f"/stl/{stl_path.name}", stl_path=stl_path)
    if len(names) >= 2:
        result.pieces, result.zip_url, error = compile_pieces(openscad, scad_path, names)
        if error:
            return CompileResult(ok=False, cad_code=cad_code, error=error)
        result.warnings, result.measured = find_fit_problems(openscad, scad_path.stem, names)
    return result


def compile_openscad_with_retry(
    cad_code: str,
    max_retries: int = MAX_REPAIR_RETRIES,
    repair_fn: Optional[Callable[[str, str], str]] = None,
) -> CompileResult:
    """Compile; on failure hand the broken code + error to the AI model and try again.

    repair_fn(broken_code, error) -> fixed_code. Defaults to the configured AI provider; injectable
    so the pipeline can be tested without an API key.
    """
    repair = repair_fn or repair_scad_with_ai
    code = strip_code_fences(cad_code)
    result = compile_openscad(code)
    best = result if result.ok else None  # the working build with the fewest overlaps
    attempts = 0

    while (not result.ok or result.warnings) and attempts < max_retries:
        if find_openscad() is None:
            break  # nothing a rewrite can fix
        if result.ok:
            problem = (
                "The code compiles, but some pieces of the assembly do not fit together. Apply exactly the "
                "moves listed below by changing the `at` value of those place() calls (\"move it +4.0 mm "
                "along y\" means add 4 to the y number of `at`). Do not change any other piece.\n- "
                + "\n- ".join(result.warnings)
                + "\n\nMeasured position of every piece now:\n" + result.measured
            )
        else:
            problem = result.error or "unknown error"
        attempts += 1
        try:
            code = strip_code_fences(repair(result.cad_code, problem))
        except Exception as exc:  # repair model unavailable: keep what we have
            if not result.ok:
                result.error = f"{result.error}\n(Auto-repair failed: {exc})"
            break
        result = compile_openscad(code)
        if result.ok and (best is None or len(result.warnings) < len(best.warnings)):
            best = result

    final = best or result
    final.repair_attempts = attempts
    return final


# --------------------------------------------------------------------------
# API
# --------------------------------------------------------------------------

app = FastAPI(title="raya-stem-lab")


@app.get("/health")
def health():
    return {
        "ok": True,
        "ai_configured": ai_configured(),
        "ai_provider": ai_provider(),
        "model": ai_model(),
        "openscad_bin": find_openscad(),
    }


@app.post("/analyze", response_model=AnalyzeResponse)
def analyze(file: UploadFile = File(...)):
    mime_type = (file.content_type or "").split(";")[0].strip().lower()
    if mime_type.startswith("image/"):
        detected_from = "paper_photo"
    elif mime_type.startswith("audio/"):
        detected_from = "voice_audio"
    else:
        raise HTTPException(415, "Please send a photo (image/*) or a voice recording (audio/*).")

    data = file.file.read(MAX_UPLOAD_BYTES + 1)
    if not data:
        raise HTTPException(400, "The file was empty.")
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "That file is too big (15 MB max).")
    if not ai_configured():
        raise HTTPException(503, NO_KEY_MESSAGE)

    try:
        result = analyze_with_ai(data, mime_type, detected_from, file.filename or "")
    except Exception as exc:
        raise HTTPException(502, f"The AI tutor could not answer: {exc}") from exc

    out = AnalyzeResponse(**result.model_dump())
    out.detected_from = detected_from  # we know this for certain; don't trust the model

    if out.mode == "cad":
        out.simulation_params = None
        if out.cad_code and out.cad_code.strip():
            compiled = compile_openscad_with_retry(out.cad_code)
            out.cad_code = compiled.cad_code
            out.stl_url = compiled.stl_url
            out.pieces = compiled.pieces
            out.zip_url = compiled.zip_url
            out.cad_warnings = compiled.warnings
            out.cad_repair_attempts = compiled.repair_attempts
            out.cad_error = None if compiled.ok else compiled.error
        else:
            out.cad_error = "The tutor did not produce any 3D model code. Try again."
    else:
        out.cad_code = None
        if out.mode == "simulation" and out.simulation_params is None:
            out.mode = "clarify"
        if out.mode == "clarify":
            out.simulation_params = None
            out.clarifying_question = out.clarifying_question or out.spoken_feedback
    return out


@app.get("/parts", response_model=list[Part])
def parts():
    """The parts library catalog, for the code editor's help panel."""
    return PARTS


@app.post("/compile-scad", response_model=CompileResponse)
def compile_scad(req: CompileRequest):
    """Compile code the student edited. No AI repair here: they see the real error."""
    result = compile_openscad(strip_code_fences(req.cad_code))
    return CompileResponse(
        ok=result.ok, stl_url=result.stl_url, pieces=result.pieces, zip_url=result.zip_url,
        warnings=result.warnings, error=result.error
    )


app.mount("/stl", StaticFiles(directory=STL_DIR), name="stl")
# The React app is built by `npm run build` into frontend/dist.
app.mount("/assets", StaticFiles(directory=FRONTEND_DIST / "assets", check_dir=False), name="assets")


@app.get("/", include_in_schema=False)
def index():
    page = FRONTEND_DIST / "index.html"
    if not page.is_file():
        return HTMLResponse(
            "<h1>Raya STEM Lab</h1><p>The frontend is not built yet. Run "
            "<code>cd frontend &amp;&amp; npm install &amp;&amp; npm run build</code>, "
            "then reload this page.</p>",
            status_code=503,
        )
    return FileResponse(page, headers={"Cache-Control": "no-store"})
