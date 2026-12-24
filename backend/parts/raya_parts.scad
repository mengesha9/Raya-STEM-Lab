// raya_parts.scad - tested parametric parts for Raya STEM Lab.
//
// Use from generated code with:   use <raya_parts.scad>;
// All sizes are millimeters. Every part sits on the z = 0 plane, ready to print.
//
// Lines that start with "//@" are the catalog shown to the AI tutor and to
// students. Keep each part's "//@" block directly above its module, and keep
// the first line a call that compiles with the default values.

// ---------------------------------------------------------------- helpers

//@ gear_center_distance(teeth1, teeth2, mod)   [function]
//@   Distance between the shaft centres of two meshing gears = (teeth1 + teeth2) * mod / 2.
function gear_center_distance(teeth1, teeth2, mod = 2) = (teeth1 + teeth2) * mod / 2;

//@ gear_outer_diameter(teeth, mod)   [function]
//@   Tip-to-tip diameter of a spur_gear = (teeth + 2) * mod.
function gear_outer_diameter(teeth, mod = 2) = (teeth + 2) * mod;

function gear_pitch_diameter(teeth, mod = 2) = teeth * mod;

function _inv(a) = tan(a) * 180 / PI - a;            // involute function, degrees
function _polar(r, a) = [r * cos(a), r * sin(a)];

// ---------------------------------------------------------------- assemblies

//@ place(name, at = [0, 0, 0], rot = [0, 0, 0]) piece();   [helper]
//@   Puts one piece of an assembly in position: it is turned by rot (degrees about x, y, z)
//@   and then moved to at. Give every piece a different name, for example
//@   place("left_wheel", at = [0, 40, 20], rot = [90, 0, 0]) wheel(diameter = 40);
//@   The app shows each named piece in its own colour and makes a separate print file for it.
module place(name, at = [0, 0, 0], rot = [0, 0, 0]) {
  // The app sets $only to build a single piece, and $flat to leave it lying in print position.
  if (is_undef($only) || $only == name) {
    if (!is_undef($flat) && $flat) children();
    else translate(at) rotate(rot) children();
  }
}

// ---------------------------------------------------------------- gears

module _gear_tooth(teeth, mod, pressure_angle) {
  rp = mod * teeth / 2;                 // pitch radius
  rb = rp * cos(pressure_angle);        // base radius
  ro = rp + mod;                        // tip radius
  rr = rp - 1.25 * mod;                 // root radius
  half = 90 / teeth + _inv(pressure_angle);   // half tooth angle on the base circle
  r0 = max(rb, rr);
  steps = 12;
  flank = [for (i = [0:steps])
    let (r = r0 + (ro - r0) * i / steps,
         a = max(half - _inv(acos(min(1, rb / r))), 0))
    [r, a]];
  polygon(concat(
    [_polar(rr * 0.9, flank[0][1])],
    [for (p = flank) _polar(p[0], p[1])],
    [for (i = [steps:-1:0]) _polar(flank[i][0], -flank[i][1])],
    [_polar(rr * 0.9, -flank[0][1])]
  ));
}

//@ spur_gear(teeth = 20, mod = 2, thickness = 6, bore_d = 5)
//@   Involute spur gear with a centre hole. mod is the tooth size: pitch diameter = teeth * mod,
//@   outer diameter = (teeth + 2) * mod. Two gears mesh only if they have the same mod.
//@   teeth must be 8 or more.
module spur_gear(teeth = 20, mod = 2, thickness = 6, bore_d = 5, pressure_angle = 20) {
  assert(teeth >= 8, "spur_gear: teeth must be 8 or more");
  assert(mod > 0 && thickness > 0, "spur_gear: mod and thickness must be positive");
  rr = mod * teeth / 2 - 1.25 * mod;
  assert(bore_d < 2 * rr - 2, "spur_gear: bore_d is too big for this gear");
  linear_extrude(thickness)
    difference() {
      union() {
        circle(r = rr);
        for (i = [0:teeth - 1])
          rotate(i * 360 / teeth) _gear_tooth(teeth, mod, pressure_angle);
      }
      if (bore_d > 0) circle(d = bore_d);
    }
}

// ---------------------------------------------------------------- wheels and pulleys

//@ wheel(diameter = 60, width = 12, bore_d = 5, spokes = 5)
//@   Robot wheel with a rim, a hub and spokes. spokes = 0 makes a solid disc.
module wheel(diameter = 60, width = 12, bore_d = 5, spokes = 5) {
  assert(diameter > bore_d + 12, "wheel: diameter is too small for this bore_d");
  r = diameter / 2;
  rim = max(3, diameter * 0.08);
  hub_r = max(bore_d / 2 + 3, diameter * 0.14);
  spoke_w = max(3, diameter * 0.07);
  difference() {
    union() {
      if (spokes <= 0) {
        cylinder(h = width, r = r);
      } else {
        difference() {
          cylinder(h = width, r = r);
          translate([0, 0, -1]) cylinder(h = width + 2, r = r - rim);
        }
        cylinder(h = width, r = hub_r);
        for (i = [0:spokes - 1])
          rotate(i * 360 / spokes)
            translate([0, -spoke_w / 2, 0]) cube([r - rim / 2, spoke_w, width]);
      }
    }
    if (bore_d > 0) translate([0, 0, -1]) cylinder(h = width + 2, d = bore_d);
  }
}

//@ pulley(diameter = 40, width = 10, bore_d = 5, groove_depth = 3)
//@   Pulley with a V groove for a string or a round belt.
module pulley(diameter = 40, width = 10, bore_d = 5, groove_depth = 3) {
  r = diameter / 2;
  b = max(bore_d, 0) / 2;
  assert(r - groove_depth > b + 2, "pulley: groove_depth or bore_d is too big for this diameter");
  rotate_extrude()
    polygon([
      [b, 0], [r, 0], [r, width * 0.2], [r - groove_depth, width / 2],
      [r, width * 0.8], [r, width], [b, width]
    ]);
}

// ---------------------------------------------------------------- plates, brackets and bars

//@ chassis_plate(length = 120, width = 80, thickness = 3, hole_d = 3.2, hole_spacing = 10, corner_r = 6)
//@   Flat robot base with rounded corners and a grid of mounting holes, centred on the origin.
module chassis_plate(length = 120, width = 80, thickness = 3, hole_d = 3.2, hole_spacing = 10, corner_r = 6) {
  assert(hole_spacing > hole_d + 1, "chassis_plate: hole_spacing must be bigger than hole_d");
  cr = min(corner_r, length / 2 - 0.1, width / 2 - 0.1);
  edge = max(hole_d * 1.5, 5);
  nx = max(0, floor((length - 2 * edge) / hole_spacing));
  ny = max(0, floor((width - 2 * edge) / hole_spacing));
  linear_extrude(thickness)
    difference() {
      offset(r = cr) square([length - 2 * cr, width - 2 * cr], center = true);
      for (i = [0:nx], j = [0:ny])
        translate([(i - nx / 2) * hole_spacing, (j - ny / 2) * hole_spacing]) circle(d = hole_d);
    }
}

//@ l_bracket(length = 40, width = 20, height = 30, thickness = 4, hole_d = 4)
//@   Right-angle bracket: a base of length x width and an upright wall of height, one screw hole in each.
module l_bracket(length = 40, width = 20, height = 30, thickness = 4, hole_d = 4) {
  assert(length > thickness + hole_d + 4 && height > thickness + hole_d + 4,
         "l_bracket: length and height must leave room for the holes");
  difference() {
    union() {
      cube([length, width, thickness]);
      cube([thickness, width, height]);
    }
    translate([thickness + (length - thickness) / 2, width / 2, -1])
      cylinder(h = thickness + 2, d = hole_d);
    translate([-1, width / 2, thickness + (height - thickness) / 2])
      rotate([0, 90, 0]) cylinder(h = thickness + 2, d = hole_d);
  }
}

//@ linkage_bar(length = 60, width = 12, thickness = 4, hole_d = 4, holes = 2)
//@   Flat bar with rounded ends for arms and linkages. length is the distance between the two
//@   end holes (overall length = length + width). holes are spaced evenly along the bar.
module linkage_bar(length = 60, width = 12, thickness = 4, hole_d = 4, holes = 2) {
  assert(width > hole_d + 3, "linkage_bar: width must be bigger than hole_d + 3");
  n = max(2, holes);
  linear_extrude(thickness)
    difference() {
      hull() {
        circle(d = width);
        translate([length, 0]) circle(d = width);
      }
      for (i = [0:n - 1]) translate([i * length / (n - 1), 0]) circle(d = hole_d);
    }
}

//@ gripper_finger(length = 60, width = 14, thickness = 5, pivot_d = 3.2)
//@   One finger of a robot gripper: pivot hole at the wide end, a second hole for the push rod,
//@   a tapered tip and grip teeth on the flat inner edge. Print two and mirror one.
module gripper_finger(length = 60, width = 14, thickness = 5, pivot_d = 3.2) {
  assert(length > 2 * width, "gripper_finger: length must be more than twice the width");
  assert(width > pivot_d + 4, "gripper_finger: width must be bigger than pivot_d + 4");
  teeth = max(3, floor(length * 0.4 / 3));
  linear_extrude(thickness)
    difference() {
      hull() {
        circle(d = width);
        translate([0, -width / 2]) square([width / 2, width / 2]);
        translate([length - 2, -width / 2]) square([2, width * 0.45]);
      }
      circle(d = pivot_d);
      translate([length * 0.3, 0]) circle(d = pivot_d);
      for (i = [0:teeth - 1])
        translate([length - 2.5 - i * 3, -width / 2]) rotate(45) square(1.5, center = true);
    }
}

// ---------------------------------------------------------------- holders and mounts

//@ bearing_holder(bearing_od = 22, bearing_w = 7, wall = 4, hole_d = 4)
//@   Pillow block that holds a ball bearing upright (608 bearing: od 22, width 7), with two
//@   screw holes in the base. The shaft runs along the y axis.
module bearing_holder(bearing_od = 22, bearing_w = 7, wall = 4, hole_d = 4) {
  R = bearing_od / 2 + wall;
  ear = hole_d * 3;
  W = 2 * R + 2 * ear;
  ch = R;                                // height of the bearing centre
  difference() {
    translate([0, bearing_w / 2, 0])
      rotate([90, 0, 0])
        linear_extrude(bearing_w)
          difference() {
            union() {
              hull() {
                translate([0, ch]) circle(r = R);
                translate([-R, 0]) square([2 * R, 1]);
              }
              translate([-W / 2, 0]) square([W, wall]);
            }
            translate([0, ch]) circle(d = bearing_od);
          }
    for (s = [-1, 1])
      translate([s * (W / 2 - ear / 2), 0, -1]) cylinder(h = wall + 2, d = hole_d);
  }
}

//@ servo_mount(body_w = 23, body_d = 12.5, hole_spacing = 28, hole_d = 2.2, thickness = 3)
//@   Upright frame with a window for a servo body and its two screw holes, on a foot with two
//@   mounting holes. Defaults fit an SG90 micro servo.
module servo_mount(body_w = 23, body_d = 12.5, hole_spacing = 28, hole_d = 2.2, thickness = 3) {
  assert(hole_spacing > body_w + hole_d, "servo_mount: hole_spacing must be wider than the servo body");
  pw = hole_spacing + 10;
  foot = 16;
  z0 = thickness + 4;                    // bottom of the servo window
  ph = z0 + body_d + 5;
  difference() {
    union() {
      translate([-pw / 2, 0, 0]) cube([pw, thickness, ph]);
      translate([-pw / 2, 0, 0]) cube([pw, foot, thickness]);
    }
    translate([-(body_w + 0.4) / 2, -1, z0]) cube([body_w + 0.4, thickness + 2, body_d + 0.4]);
    for (s = [-1, 1]) {
      translate([s * hole_spacing / 2, -1, z0 + body_d / 2])
        rotate([-90, 0, 0]) cylinder(h = thickness + 2, d = hole_d);
      translate([s * pw / 4, thickness + (foot - thickness) / 2, -1])
        cylinder(h = thickness + 2, d = 3.2);
    }
  }
}

//@ motor_mount(motor_d = 24, thickness = 3, screw_spacing = 0, screw_d = 3.2)
//@   Upright plate with a round hole for a DC motor body, on a foot with two mounting holes.
//@   Set screw_spacing above 0 to add two motor face screw holes that far apart.
module motor_mount(motor_d = 24, thickness = 3, screw_spacing = 0, screw_d = 3.2) {
  pw = max(motor_d, screw_spacing + screw_d) + 14;
  foot = 16;
  cz = thickness + 5 + motor_d / 2;      // height of the motor centre
  ph = cz + motor_d / 2 + 5;
  difference() {
    union() {
      translate([-pw / 2, 0, 0]) cube([pw, thickness, ph]);
      translate([-pw / 2, 0, 0]) cube([pw, foot, thickness]);
    }
    translate([0, -1, cz]) rotate([-90, 0, 0]) cylinder(h = thickness + 2, d = motor_d);
    for (s = [-1, 1]) {
      if (screw_spacing > 0)
        translate([s * screw_spacing / 2, -1, cz])
          rotate([-90, 0, 0]) cylinder(h = thickness + 2, d = screw_d);
      translate([s * pw / 4, thickness + (foot - thickness) / 2, -1])
        cylinder(h = thickness + 2, d = 3.2);
    }
  }
}
