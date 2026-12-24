// Matter.js stages that compare the student's answer with the true physics.
import Matter from 'matter-js';

const { Engine, Render, Runner, Bodies, Body, Composite, Events } = Matter;

export const SIM_WIDTH = 900;
export const SIM_HEIGHT = 440;
export const YOU_COLOR = '#ffd23f';
export const TRUE_COLOR = '#3ddc84';

const W = SIM_WIDTH;
const H = SIM_HEIGHT;
const DT = 1000 / 60;

const fmt = (v, unit) => `${Number(v.toPrecision(4))} ${unit || ''}`.trim();
const hasNumber = (v) => typeof v === 'number' && Number.isFinite(v);

export function verdictText(p) {
  const quantity = (p.compared_quantity || 'answer').replace(/_/g, ' ');
  if (!hasNumber(p.student_value)) return `The true ${quantity} is ${fmt(p.actual_value, p.unit)}.`;
  const close = Math.abs(p.student_value - p.actual_value) <= 0.02 * Math.max(Math.abs(p.actual_value), 1e-9);
  if (close) return `🎉 Your ${quantity} matches the true physics: ${fmt(p.actual_value, p.unit)}!`;
  return `Your ${quantity}: ${fmt(p.student_value, p.unit)}  →  true physics: ${fmt(p.actual_value, p.unit)}`;
}

function label(ctx, text, x, y, color, align = 'left') {
  ctx.font = '700 20px system-ui, sans-serif';
  ctx.textAlign = align;
  ctx.fillStyle = color;
  ctx.fillText(text, x, y);
}

function title(ctx, text) {
  ctx.font = '700 17px system-ui, sans-serif';
  ctx.textAlign = 'left';
  ctx.fillStyle = '#9fb3d9';
  ctx.fillText(text, 16, 26);
}

/** Start a simulation on `canvas`. Returns a function that stops and frees it. */
export function runSimulation(canvas, p) {
  const actual = Math.abs(p.actual_value) || 0;
  const student = hasNumber(p.student_value) ? Math.abs(p.student_value) : null;
  const max = Math.max(actual, student || 0);

  const sides = [];
  if (student !== null) sides.push({ who: 'Your answer', value: student, shown: p.student_value, color: YOU_COLOR });
  sides.push({ who: 'True physics', value: actual, shown: p.actual_value, color: TRUE_COLOR });

  const engine = Engine.create();
  const render = Render.create({
    canvas,
    engine,
    options: { width: W, height: H, wireframes: false, background: '#0b1736', pixelRatio: 1 },
  });
  const runner = Runner.create({ isFixed: true, delta: DT });
  const finish = () => Runner.stop(runner);

  if (max <= 0) {
    Events.on(render, 'afterRender', () =>
      label(render.context, 'Nothing moves: the value is zero.', W / 2, H / 2, '#fff', 'center'));
  } else if (p.sim_type === 'projectile') {
    projectile(p, sides, max, engine, render, finish);
  } else if (p.sim_type === 'circuit') {
    circuit(p, sides, max, engine, render);
  } else {
    carts(p, sides, max, engine, render, finish);
  }

  Render.run(render);
  Runner.run(runner, engine);

  return () => {
    Render.stop(render);
    Runner.stop(runner);
    Events.off(render);
    Events.off(engine);
    Engine.clear(engine);
  };
}

// Two carts pushed by a constant force; acceleration is proportional to each value.
function carts(p, sides, max, engine, render, finish) {
  engine.gravity.y = 0;
  const x0 = 70;
  const xEnd = W - 70;
  const steps = 210; // the leader crosses in about 3.5 s
  const aMax = (2 * (xEnd - x0)) / (steps * steps); // px per step^2
  const laneY = sides.length === 2 ? [150, 330] : [240];

  sides.forEach((s, i) => {
    s.y = laneY[i];
    s.a = (aMax * s.value) / max;
    s.body = Bodies.rectangle(x0, s.y, 84, 40, {
      frictionAir: 0,
      chamfer: { radius: 8 },
      render: { fillStyle: s.color, strokeStyle: '#fff', lineWidth: 3 },
    });
    Composite.add(engine.world, [
      Bodies.rectangle(W / 2, s.y + 34, W - 40, 6, { isStatic: true, isSensor: true, render: { fillStyle: '#42558a' } }),
      Bodies.rectangle(xEnd + 42, s.y - 6, 6, 80, { isStatic: true, isSensor: true, render: { fillStyle: '#fff' } }),
      s.body,
    ]);
  });

  let done = false;
  Events.on(engine, 'beforeUpdate', () => {
    if (done) return;
    for (const s of sides) {
      Body.applyForce(s.body, s.body.position, { x: (s.body.mass * s.a) / (DT * DT), y: 0 });
    }
  });
  Events.on(engine, 'afterUpdate', () => {
    if (!done && sides.some((s) => s.body.position.x >= xEnd)) {
      done = true;
      sides.forEach((s) => Body.setVelocity(s.body, { x: 0, y: 0 }));
      finish();
    }
  });
  Events.on(render, 'afterRender', () => {
    const ctx = render.context;
    const given = [p.force_n != null && `push = ${p.force_n} N`, p.mass_kg != null && `mass = ${p.mass_kg} kg`]
      .filter(Boolean).join('   ');
    title(ctx, 'Same push, same cart. Which one is right?' + (given ? '   ' + given : ''));
    for (const s of sides) label(ctx, `${s.who}: ${fmt(s.shown, p.unit)}`, 28, s.y - 44, s.color);
  });
}

// Two balls launched at the same angle; each lands at a distance proportional to its value.
function projectile(p, sides, max, engine, render, finish) {
  engine.gravity.y = 1;
  const g = engine.gravity.scale * DT * DT; // px per step^2
  const deg = Math.min(85, Math.max(5, Math.abs(p.angle_deg ?? 45)));
  const th = (deg * Math.PI) / 180;
  const groundY = H - 60;
  const x0 = 60;
  const r = 14;
  const maxRange = Math.min(W - x0 - 80, (4 * (groundY - 70)) / Math.tan(th)); // keep the peak on screen

  Composite.add(engine.world, Bodies.rectangle(W / 2, groundY + 20, W, 40, {
    isStatic: true, isSensor: true, render: { fillStyle: '#2a7d46' },
  }));
  sides.forEach((s) => {
    const range = (maxRange * s.value) / max;
    const speed = Math.sqrt((range * g) / Math.sin(2 * th));
    s.trail = [];
    s.landed = false;
    s.body = Bodies.circle(x0, groundY - r, r, {
      frictionAir: 0, isSensor: true, render: { fillStyle: s.color, strokeStyle: '#fff', lineWidth: 3 },
    });
    Body.setVelocity(s.body, { x: speed * Math.cos(th), y: -speed * Math.sin(th) });
    Composite.add(engine.world, s.body);
  });

  Events.on(engine, 'afterUpdate', () => {
    for (const s of sides) {
      if (s.landed) continue;
      s.trail.push({ x: s.body.position.x, y: s.body.position.y });
      if (s.body.velocity.y > 0 && s.body.position.y >= groundY - r) {
        s.landed = true;
        Body.setStatic(s.body, true);
        Body.setPosition(s.body, { x: s.body.position.x, y: groundY - r });
      }
    }
    if (sides.every((s) => s.landed)) finish();
  });
  Events.on(render, 'afterRender', () => {
    const ctx = render.context;
    const given = [`angle = ${deg}°`, p.speed_mps != null && `speed = ${p.speed_mps} m/s`].filter(Boolean).join('   ');
    title(ctx, 'Same throw. Where does it land?   ' + given);
    sides.forEach((s, i) => {
      ctx.fillStyle = s.color;
      ctx.globalAlpha = 0.7;
      s.trail.forEach((pt, k) => {
        if (k % 3 === 0) { ctx.beginPath(); ctx.arc(pt.x, pt.y, 3, 0, 7); ctx.fill(); }
      });
      ctx.globalAlpha = 1;
      label(ctx, `${s.who}: ${fmt(s.shown, p.unit)}`, 28, 58 + i * 28, s.color);
      if (s.landed) ctx.fillRect(s.body.position.x - 2, groundY, 4, 26);
    });
  });
}

// Two wires; charges drift at a speed proportional to each value and the bulb glows to match.
function circuit(p, sides, max, engine, render) {
  engine.gravity.y = 0;
  const xa = 60;
  const xb = W - 150;
  const count = 12;
  const vMax = 5;
  const laneY = sides.length === 2 ? [150, 330] : [240];

  sides.forEach((s, i) => {
    s.y = laneY[i];
    s.v = (vMax * s.value) / max;
    Composite.add(engine.world, Bodies.rectangle((xa + xb) / 2, s.y, xb - xa, 30, {
      isStatic: true, isSensor: true, render: { fillStyle: '#22325e', strokeStyle: '#b87333', lineWidth: 4 },
    }));
    s.charges = Array.from({ length: count }, (_, k) => {
      const b = Bodies.circle(xa + ((xb - xa) * k) / count, s.y, 8, {
        frictionAir: 0, isSensor: true, render: { fillStyle: s.color },
      });
      Body.setVelocity(b, { x: s.v, y: 0 });
      return b;
    });
    Composite.add(engine.world, s.charges);
  });

  Events.on(engine, 'afterUpdate', () => {
    for (const s of sides) {
      for (const b of s.charges) {
        if (b.position.x > xb) Body.setPosition(b, { x: xa, y: s.y });
        Body.setVelocity(b, { x: s.v, y: 0 });
      }
    }
  });
  Events.on(render, 'afterRender', () => {
    const ctx = render.context;
    const given = [
      p.voltage_v != null && `battery = ${p.voltage_v} V`,
      p.resistance_ohm != null && `resistance = ${p.resistance_ohm} Ω`,
    ].filter(Boolean).join('   ');
    title(ctx, 'Faster charges, brighter bulb.' + (given ? '   ' + given : ''));
    for (const s of sides) {
      label(ctx, `${s.who}: ${fmt(s.shown, p.unit)}`, 28, s.y - 34, s.color);
      const glow = s.value / max;
      const bx = xb + 60;
      ctx.beginPath(); ctx.arc(bx, s.y, 26 + 30 * glow, 0, 7);
      ctx.fillStyle = `rgba(255,230,120,${0.35 * glow})`; ctx.fill();
      ctx.beginPath(); ctx.arc(bx, s.y, 26, 0, 7);
      ctx.fillStyle = `rgba(255,220,80,${0.15 + 0.85 * glow})`; ctx.fill();
      ctx.lineWidth = 3; ctx.strokeStyle = '#fff'; ctx.stroke();
    }
  });
}
