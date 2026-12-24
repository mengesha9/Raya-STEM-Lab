"""Checks every part in backend/parts/raya_parts.scad with real OpenSCAD.

    python backend/test_parts.py

For each part: the catalog example compiles, and the compiled model's measured
size (x, y, z in mm) matches what its parameters should produce. Also checks
that bad parameters are rejected, that the `use` line is added automatically,
and that code reaching outside the library is blocked.
"""

import re
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import main  # noqa: E402

# call -> expected bounding-box size (x, y, z) in mm
EXPECTED = {
    "spur_gear(teeth = 20, mod = 2, thickness = 6, bore_d = 5)": (44, 44, 6),          # (teeth + 2) * mod
    "spur_gear(teeth = 12, mod = 3, thickness = 8, bore_d = 6)": (42, 42, 8),
    "wheel(diameter = 60, width = 12, bore_d = 5, spokes = 5)": (60, 60, 12),
    "wheel(diameter = 40, width = 8, bore_d = 4, spokes = 0)": (40, 40, 8),
    "pulley(diameter = 40, width = 10, bore_d = 5, groove_depth = 3)": (40, 40, 10),
    "chassis_plate(length = 120, width = 80, thickness = 3, hole_d = 3.2, hole_spacing = 10, corner_r = 6)": (120, 80, 3),
    "l_bracket(length = 40, width = 20, height = 30, thickness = 4, hole_d = 4)": (40, 20, 30),
    "linkage_bar(length = 60, width = 12, thickness = 4, hole_d = 4, holes = 2)": (72, 12, 4),   # length + width
    "gripper_finger(length = 60, width = 14, thickness = 5, pivot_d = 3.2)": (67, 14, 5),        # length + width / 2
    "bearing_holder(bearing_od = 22, bearing_w = 7, wall = 4, hole_d = 4)": (54, 7, 30),
    "servo_mount(body_w = 23, body_d = 12.5, hole_spacing = 28, hole_d = 2.2, thickness = 3)": (38, 16, 24.5),
    "motor_mount(motor_d = 24, thickness = 3, screw_spacing = 0, screw_d = 3.2)": (38, 16, 37),
}

REJECTED = [
    "spur_gear(teeth = 5);",
    "spur_gear(teeth = 10, mod = 1, bore_d = 9);",
    "linkage_bar(width = 5, hole_d = 4);",
]


def stl_size(path: Path) -> tuple[float, float, float]:
    """Bounding-box size of an ASCII or binary STL."""
    data = path.read_bytes()
    if data[:5] == b"solid" and b"vertex" in data[:1000]:
        pts = [tuple(map(float, m)) for m in re.findall(rb"vertex\s+(\S+)\s+(\S+)\s+(\S+)", data)]
    else:
        count = struct.unpack_from("<I", data, 80)[0]
        pts = [struct.unpack_from("<3f", data, 84 + 50 * t + 12 + 12 * v) for t in range(count) for v in range(3)]
    return tuple(max(p[i] for p in pts) - min(p[i] for p in pts) for i in range(3))


def check(label: str, condition: bool, detail: str = "") -> bool:
    print(f"  [{'PASS' if condition else 'FAIL'}] {label}" + (f" - {detail}" if detail else ""))
    return condition


def run() -> int:
    if not main.find_openscad():
        print("FAIL: OpenSCAD not found. Install it (see README) or set OPENSCAD_BIN in .env.")
        return 1
    ok = True

    modules = [p for p in main.PARTS if p.kind == "module"]
    print(f"Catalog: {len(modules)} parts, {len(main.PARTS) - len(modules)} helpers")
    ok &= check("every part has a description", all(p.description for p in main.PARTS))
    ok &= check("every part has a size test", {c.split("(")[0] for c in EXPECTED} == {p.name for p in modules})

    print("\n1. Catalog examples compile exactly as written")
    for p in modules:
        r = main.compile_openscad(f"$fn = 64;\n{main.USE_LINE}\n{p.signature};")
        ok &= check(p.name, r.ok, (r.error or "").splitlines()[0][:100] if not r.ok else "")

    print("\n2. Measured size matches the parameters")
    for call, want in EXPECTED.items():
        r = main.compile_openscad(f"$fn = 64;\n{main.USE_LINE}\n{call};")
        if not r.ok:
            ok &= check(call, False, (r.error or "").splitlines()[0][:100])
            continue
        got = stl_size(r.stl_path)
        close = all(abs(g - w) <= max(0.3, 0.01 * w) for g, w in zip(got, want))
        ok &= check(call.split(",")[0] + ", ...)", close,
                    f"{got[0]:.1f} x {got[1]:.1f} x {got[2]:.1f} mm" + ("" if close else f", expected {want}"))

    print("\n3. Two gears mesh at the library's centre distance")
    def shared_volume(offset: float) -> main.CompileResult:
        """Compile only the volume the two gears have in common."""
        return main.compile_openscad(
            f"$fn = 64;\n{main.USE_LINE}\n"
            f"d = gear_center_distance(20, 12, 2) + {offset};\n"
            "intersection() {\n  spur_gear(teeth = 20, mod = 2);\n"
            "  translate([d, 0, 0]) rotate(180 / 12) spur_gear(teeth = 12, mod = 2);\n}"
        )
    r = shared_volume(0)
    ok &= check("teeth interlock without overlapping", not r.ok and "empty" in (r.error or ""))
    r = shared_volume(-1)
    ok &= check("pushing them 1 mm closer does collide (the check is sensitive)", r.ok)

    print("\n4. Bad parameters are rejected with a clear message")
    for call in REJECTED:
        r = main.compile_openscad(f"{main.USE_LINE}\n{call}")
        message = next((ln for ln in (r.error or "").splitlines() if "Assertion" in ln or "assert" in ln.lower()), "")
        ok &= check(call, not r.ok and bool(message), message[:110])

    print("\n5. Safety and convenience")
    r = main.compile_openscad("$fn = 64;\nwheel(diameter = 50);")
    ok &= check("`use` line is added when missing", r.ok and r.cad_code.startswith(main.USE_LINE))
    r = main.compile_openscad("include <../main.py>\ncube(10);")
    ok &= check("include is blocked", not r.ok, (r.error or "")[:70])
    r = main.compile_openscad('import("/etc/hosts");')
    ok &= check("import() is blocked", not r.ok, (r.error or "")[:70])
    r = main.compile_openscad("use <other_lib.scad>;\ncube(10);")
    ok &= check("other libraries are blocked", not r.ok)

    print("\n6. Assemblies")
    assembly = (
        f"{main.USE_LINE}\n$fn = 64;\n"
        "d = gear_center_distance(20, 12, 2);\n"
        'place("big_gear") spur_gear(teeth = 20, mod = 2);\n'
        'place("small_gear", at = [d, 0, 0], rot = [0, 0, 180 / 12]) spur_gear(teeth = 12, mod = 2);\n'
        'place("wheel_up", at = [0, 30, 20], rot = [90, 0, 0]) wheel(diameter = 40, width = 8);\n'
    )
    r = main.compile_openscad(assembly)
    ok &= check("assembly compiles", r.ok, (r.error or "")[:120] if not r.ok else "")
    ok &= check("three pieces found, in order", [p.name for p in r.pieces] == ["big_gear", "small_gear", "wheel_up"])
    if r.ok and len(r.pieces) == 3:
        local = lambda url: main.STL_DIR / url.rsplit("/", 1)[1]
        whole = stl_size(local(r.stl_url))
        ok &= check("whole assembly size", abs(whole[0] - 68) < 1 and abs(whole[2] - 40) < 0.5,
                    f"{whole[0]:.1f} x {whole[1]:.1f} x {whole[2]:.1f} mm")
        placed = stl_size(local(r.pieces[2].stl_url))
        flat = stl_size(local(r.pieces[2].print_url))
        ok &= check("placed wheel stands upright", abs(placed[1] - 8) < 0.3 and abs(placed[2] - 40) < 0.3,
                    f"{placed[0]:.1f} x {placed[1]:.1f} x {placed[2]:.1f} mm")
        ok &= check("its print file lies flat", abs(flat[2] - 8) < 0.3 and abs(flat[0] - 40) < 0.3,
                    f"{flat[0]:.1f} x {flat[1]:.1f} x {flat[2]:.1f} mm")
        import zipfile
        names = sorted(zipfile.ZipFile(local(r.zip_url)).namelist())
        ok &= check("zip holds each piece, the code and the library",
                    names == ["big_gear.stl", "model.scad", "raya_parts.scad", "small_gear.stl", "wheel_up.stl"], ", ".join(names))
    ok &= check("meshing gears and a touching wheel raise no fit problems", r.ok and r.warnings == [],
                "; ".join(r.warnings)[:120])
    r = main.compile_openscad(
        f'{main.USE_LINE}\nplace("plate") cube([60, 40, 3]);\n'
        'place("post_touching", at = [0, 0, 3]) cube([10, 10, 20]);\n'
        'place("post_sunk", at = [30, 10, 1]) cube([10, 10, 20]);'
    )
    ok &= check("a sunk piece is reported, a touching one is not",
                r.ok and r.warnings == ['"post_sunk" cuts 2.0 mm into "plate". Fix: move it +2.0 mm along z.'],
                (r.warnings[0] if r.warnings else "no warning")[:150])
    r = main.compile_openscad(
        f'{main.USE_LINE}\nplace("plate") cube([60, 40, 3]);\n'
        'place("post_far", at = [20, 10, 11]) cube([10, 10, 20]);'
    )
    ok &= check("a floating piece is reported once, with the move that fixes it",
                r.ok and r.warnings == ['"post_far" is floating 8.0 mm away from "plate". Fix: move it -8.0 mm along z.'],
                (r.warnings[0] if r.warnings else "no warning")[:110])
    fixed = lambda code, problem: code.replace("at = [30, 10, 1]", "at = [30, 10, 3]")
    r = main.compile_openscad_with_retry(
        f'{main.USE_LINE}\nplace("plate") cube([60, 40, 3]);\nplace("post_sunk", at = [30, 10, 1]) cube([10, 10, 20]);',
        repair_fn=fixed,
    )
    ok &= check("the retry loop sends overlaps for repair and keeps the fixed build",
                r.ok and r.warnings == [] and r.repair_attempts == 1)
    r = main.compile_openscad(f'{main.USE_LINE}\nplace("a") cube(10);\nplace("a") translate([20, 0, 0]) cube(10);')
    ok &= check("repeated piece names are rejected", not r.ok, (r.error or "")[:60])
    r = main.compile_openscad(f'{main.USE_LINE}\nplace("bad name!") cube(10);\nplace("b") cube(10);')
    ok &= check("unsafe piece names are rejected", not r.ok, (r.error or "")[:60])
    r = main.compile_openscad(f'{main.USE_LINE}\nplace("only_one") cube(10);')
    ok &= check("a single place() is an ordinary one-piece model", r.ok and r.pieces == [])

    print("\n" + ("ALL PART TESTS PASSED" if ok else "SOME PART TESTS FAILED"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(run())
