"""Smoke test for the OpenSCAD compile + auto-repair pipeline.

    python backend/test_smoke.py

Test 1 compiles a valid cube.
Test 2 feeds deliberately broken code and checks that the repair loop heals it.
        With an AI key set (OPENAI_API_KEY or GEMINI_API_KEY), the real model does the repair.
        Without a key, a local stand-in repair function is used, so the loop
        itself (compile -> fail -> repair -> recompile) is still verified.
Test 3 checks that code producing no geometry is rejected (the >84 byte rule).
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import main  # noqa: E402

VALID_CUBE = "$fn = 64;\ncube([20, 20, 20], center = true);\n"

# Missing closing bracket, missing semicolon, undefined module.
BROKEN = "$fn = 64;\ndifference() {\n  cube([30, 30, 10], center = true)\n  cylindr(h = 20, r = 5, center = true;\n}\n"

FIXED_BY_STUB = (
    "$fn = 64;\ndifference() {\n  cube([30, 30, 10], center = true);\n"
    "  cylinder(h = 20, r = 5, center = true);\n}\n"
)

EMPTY_GEOMETRY = "$fn = 64;\nside = 20;\n"  # valid syntax, no solid


def stub_repair(broken_code: str, error: str) -> str:
    assert error, "the repair step must receive OpenSCAD's error output"
    return FIXED_BY_STUB


def check(label: str, condition: bool, detail: str = "") -> bool:
    print(f"  [{'PASS' if condition else 'FAIL'}] {label}" + (f" - {detail}" if detail else ""))
    return condition


def main_test() -> int:
    openscad = main.find_openscad()
    print(f"OpenSCAD binary: {openscad}")
    if not openscad:
        print("FAIL: OpenSCAD not found. Install it (see README) or set OPENSCAD_BIN in .env.")
        return 1

    ok = True

    print("\n1. Valid cube")
    r = main.compile_openscad_with_retry(VALID_CUBE, repair_fn=stub_repair)
    size = r.stl_path.stat().st_size if r.stl_path else 0
    ok &= check("compiles", r.ok, r.error or "")
    ok &= check("STL is larger than 84 bytes", size > 84, f"{size} bytes")
    ok &= check("needed no repair", r.repair_attempts == 0)

    use_ai = main.ai_configured()
    repairer = f"{main.ai_provider()} {main.ai_model()}" if use_ai else "local stand-in (no AI key set)"
    print(f"\n2. Broken code, repaired by: {repairer}")
    first = main.compile_openscad(BROKEN)
    ok &= check("broken code fails on its own", not first.ok, (first.error or "").splitlines()[0][:90])
    r = main.compile_openscad_with_retry(BROKEN, repair_fn=None if use_ai else stub_repair)
    size = r.stl_path.stat().st_size if r.stl_path else 0
    ok &= check("healed and compiled", r.ok, r.error or f"{size} bytes")
    ok &= check("took 1-2 repair attempts", 1 <= r.repair_attempts <= 2, f"{r.repair_attempts} attempt(s)")
    ok &= check("returned code was updated", r.cad_code.strip() != BROKEN.strip())

    print("\n3. Code with no geometry")
    r = main.compile_openscad(EMPTY_GEOMETRY)
    ok &= check("rejected as empty", not r.ok, (r.error or "").splitlines()[0][:90])
    r = main.compile_openscad_with_retry(EMPTY_GEOMETRY, repair_fn=lambda code, err: code)
    ok &= check("gives up after 2 retries", not r.ok and r.repair_attempts == 2)

    print("\n" + ("ALL SMOKE TESTS PASSED" if ok else "SOME SMOKE TESTS FAILED"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main_test())
