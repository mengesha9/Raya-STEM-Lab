# Raya STEM Lab

An interactive STEM learning station for students under 16 in Raya Azebo, Ethiopia.

A student puts handwritten pen-and-paper work under a webcam (or uploads a photo), or
holds a button and speaks. The app answers with encouraging spoken feedback and either:

- a **2D simulation** comparing the student's answer with the true physics
  (carts, projectiles or a circuit), or
- a **3D model** built from their sketch, with editable OpenSCAD code and a
  downloadable `.stl` for 3D printing, or
- a **clarifying question** when the work is unclear.

## Requirements

- macOS (Apple Silicon or Intel), Python 3.10+, Node.js 18+
- An OpenAI API key (<https://platform.openai.com/api-keys>) or a Gemini API
  key (<https://aistudio.google.com/apikey>)
- OpenSCAD (only needed for 3D models)
- Chrome, Edge or Safari
- Internet access for the server to call the AI model (the page itself has no
  CDN dependencies)

## Setup

```bash
cd raya-stem-lab

# 1. Python environment
python3 -m venv .venv
.venv/bin/pip install -r backend/requirements.txt

# 2. Build the React frontend (writes frontend/dist)
cd frontend
npm install
npm run build
cd ..

# 3. Settings
cp .env.example .env
# open .env and paste your OPENAI_API_KEY or GEMINI_API_KEY
```

The server uses whichever key is set. If both are set it uses OpenAI, unless
`LLM_PROVIDER=gemini` is in `.env`. Defaults are `gpt-5.4-mini` (with
`gpt-4o-mini-transcribe` for voice) and `gemini-2.5-flash`; change them with
`OPENAI_MODEL`, `OPENAI_TRANSCRIBE_MODEL` and `GEMINI_MODEL`. A `.env` file in
`backend/` is read too.

### 4. OpenSCAD

```bash
brew install --cask openscad@snapshot
```

Homebrew has disabled the old stable cask (`brew install --cask openscad`,
version 2021.01) because it fails the macOS Gatekeeper check, so use the
snapshot build, which also runs natively on Apple Silicon.

If Homebrew reports a **checksum mismatch** for the snapshot, the nightly build
was replaced before the cask was updated. Run `brew update` and try again later,
or download the macOS build from <https://openscad.org/downloads.html> and drag
it into `/Applications`.

The server finds OpenSCAD in this order:

1. `OPENSCAD_BIN` in `.env`
2. `openscad` on your `PATH`
3. `/Applications/OpenSCAD*.app/Contents/MacOS/OpenSCAD`

If yours lives somewhere else, set it in `.env`:

```bash
OPENSCAD_BIN=/path/to/OpenSCAD.app/Contents/MacOS/OpenSCAD
```

## Run

```bash
.venv/bin/uvicorn backend.main:app --reload
```

Open <http://localhost:8000> and allow the camera and microphone.
Use `localhost` (not the machine's IP address): browsers only allow camera and
microphone access on `localhost` or HTTPS.

FastAPI serves the built React app, so this one command runs everything.
After changing frontend code, run `npm run build` again and reload the page.

The badge in the top-right corner says **Ready**, or tells you what is missing.
The small **demo** buttons work without a camera or an API key, which is handy
for checking the speaker and the screen.

## Frontend development

For live reload while editing the UI, run the backend as above and, in a second
terminal:

```bash
cd frontend
npm run dev
```

Open <http://localhost:5173>. Vite forwards `/analyze`, `/compile-scad`, `/stl`
and `/health` to the backend on port 8000.

## Test

```bash
.venv/bin/python backend/test_smoke.py
```

.venv/bin/python backend/test_parts.py
```

`test_smoke.py` compiles a valid cube, feeds in deliberately broken OpenSCAD code and checks
that the repair loop heals it, and checks that code with no geometry is rejected.
With an AI key set, the real model does the repair; without a key, a local
stand-in is used so the loop itself is still tested.

`test_parts.py` checks the parts library with real OpenSCAD and needs no AI key:
every part compiles, its measured size matches its parameters, two gears mesh
without overlapping, bad parameters are rejected, code that reaches outside
the library is blocked, and assemblies produce correctly placed pieces, flat
print files and accurate fit warnings.

## How it works

```
backend/main.py                   FastAPI server
backend/test_smoke.py             smoke test for the OpenSCAD pipeline
backend/test_parts.py             tests for the parts library
backend/parts/raya_parts.scad     tested parametric parts (gears, wheels, mounts, ...)
frontend/                         React app (Vite)
  src/App.jsx                     page state: answer, busy, error
  src/components/InputPanel.jsx   webcam, upload, hold-to-speak
  src/components/FeedbackCard.jsx tutor feedback and Replay Voice
  src/components/Stage.jsx        picks simulation, 3D model or question
  src/components/SimStage.jsx     Matter.js canvas and Replay Simulation
  src/components/CadStage.jsx     code editor, Recompile & Download .STL
  src/components/StlViewer.jsx    Three.js orbit preview
  src/lib/                        API calls, simulations, WAV encoder, speech, demos
  dist/                           build output served by FastAPI (git-ignored)
generated_stl/                    compiled .scad / .stl files (git-ignored)
```

| Endpoint | What it does |
| --- | --- |
| `POST /analyze` | Takes one `image/*` or `audio/*` file. The AI model returns a `StemAgentResponse` (enforced JSON schema). In `cad` mode the code is compiled and `stl_url` is added; assemblies also get `pieces`, `zip_url` and `cad_warnings`. |
| `POST /compile-scad` | Body `{"cad_code": "..."}`. Compiles code the student edited and returns `stl_url` (plus `pieces`, `zip_url` and fit `warnings` for assemblies) or OpenSCAD's error. |
| `GET /parts` | Catalog of the parts library. |
| `GET /stl/<file>` | Generated models. |
| `GET /health` | Shows which AI provider and model are in use and whether OpenSCAD was found. |
| `GET /` | The built React frontend (`frontend/dist`). |

**Auto-repair.** `compile_openscad_with_retry` writes the `.scad` file, runs
OpenSCAD, and accepts the result only if the exit code is 0 *and* the STL is
larger than 84 bytes (an empty binary STL is exactly 84). Otherwise the broken
code and OpenSCAD's error go back to the AI model, up to 2 times (fit problems in an assembly use the same retries), and the fixed code
replaces `cad_code` in the response.

**Parts library.** `backend/parts/raya_parts.scad` holds tested parametric
parts, so the model fills in the student's numbers instead of inventing hard
geometry each time:

| Part | What it is |
| --- | --- |
| `spur_gear` | Involute gear; two gears with the same `mod` mesh |
| `wheel` | Robot wheel with rim, hub and spokes |
| `pulley` | V-groove pulley |
| `chassis_plate` | Flat base with a grid of mounting holes |
| `l_bracket` | Right-angle bracket |
| `linkage_bar` | Bar with rounded ends and evenly spaced holes |
| `gripper_finger` | Gripper finger with pivot holes and grip teeth |
| `bearing_holder` | Pillow block for a ball bearing |
| `servo_mount` | Frame for a servo (defaults fit an SG90) |
| `motor_mount` | Upright plate for a DC motor |

Generated code starts with `use <raya_parts.scad>;` and calls a part, for example
`spur_gear(teeth = 24, mod = 2, thickness = 8, bore_d = 6);`. Students see the
same list under "Ready-made parts you can use" beside the code editor.

To add a part, write its module in `raya_parts.scad` with a `//@` comment block
above it (the first line is an example call, the next lines describe it), add an
expected size to `test_parts.py`, and restart the server. The `//@` lines are the
catalog: they go into the AI prompt and the editor's help panel automatically.

**Assemblies.** An object made of several pieces is written as one line per
piece, using the library's `place()` helper:

```openscad
use <raya_parts.scad>;
gap = gear_center_distance(20, 12, 2);
place("big_gear")                                          spur_gear(teeth = 20, mod = 2);
place("small_gear", at = [gap, 0, 0], rot = [0, 0, 15])    spur_gear(teeth = 12, mod = 2);
```

`place()` turns a piece by `rot` and then moves it to `at`. From that one file
the server builds the whole assembly, each piece in position (shown in its own
colour in the preview, with a chip to hide or show it), and each piece lying
flat for printing (one `.stl` per piece, plus a zip of all of them with the
code). An assembly has 2 to 8 pieces with unique names.

After building, the server measures every piece and checks the fit: pieces that
cut into each other by more than 0.3 mm, and pieces floating more than 0.5 mm
from every other piece. Each problem comes with the move that fixes it, for
example `"wheel_fl" cuts 4.0 mm into "base". Fix: move it +4.0 mm along y.`
In `/analyze` these go back to the AI model (within the same 2 retries as
compile errors); in `/compile-scad` they are shown to the student. Fit problems
are warnings: the model is still built and shown. The floating check compares
bounding boxes, so it is approximate for pieces with large hollows.

`include`, `import()` and any other `use` are rejected before compiling, so
generated or student-edited code cannot read other files on the machine.

**Simulations.** The model returns the student's value and the true value for one
quantity. The Matter.js stage scales motion by those values: carts accelerate in
proportion, projectiles land at proportional distances, and circuit charges
drift at proportional speeds.

## Notes

- Voice is recorded with `MediaRecorder` and converted to 16 kHz WAV in the
  browser before upload, so it works the same in Chrome and Safari.
- With Gemini the recording goes straight to the model. With OpenAI it is
  transcribed first, then the transcript is analyzed, so voice accuracy depends
  on how well the transcription model handles the student's language.
- Feedback is spoken with the browser's `speechSynthesis` in English. Students
  may write or speak in Amharic or Tigrinya; the tutor answers in simple English.
- OpenSCAD code written by the model or a student is compiled on this machine.
  File access from that code is blocked, but still run the app on a trusted
  local network, not on the public internet.
- `generated_stl/` grows over time; it is safe to empty.
