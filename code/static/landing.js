/**
 * Sentinel landing page: the message stream in the hero, the scroll-driven
 * walkthrough, and one-time reveals. No dependencies.
 */
const reduced = window.matchMedia('(prefers-reduced-motion: reduce)');
const clamp = (v, lo = 0, hi = 1) => Math.min(hi, Math.max(lo, v));
const smooth = (a, b, v) => { const t = clamp((v - a) / (b - a)); return t * t * (3 - 2 * t); };
const mix = (a, b, t) => a + (b - a) * t;

// ── Hero stream ──────────────────────────────────────────────────────────────
// Every line runs from a noisy crowd on the left, through one gate, into a lane.
// Messages ride the same lines, so the whole picture bends as one fluid.
const LANES = {
  notify: { y: 0.12, spread: 0.05, wobble: 0.004, color: [242, 179, 61], alpha: 0.75, lines: 9 },
  digest: { y: 0.5, spread: 0.13, wobble: 0.014, color: [161, 161, 166], alpha: 0.4, lines: 15 },
  mute: { y: 0.84, spread: 0.24, wobble: 0.035, color: [110, 110, 116], alpha: 0.3, lines: 26 },
};
const MESSAGES = [
  ['digest', 'Free this weekend?'], ['scam', 'Send your OTP now'], ['mute', 'FLAT 50% OFF'], ['notify', 'Pickup moved to 4'],
  ['mute', 'Good morning all'], ['digest', 'Photos from Sunday'], ['mute', 'You won a prize'], ['notify', 'Server is down'],
  ['scam', 'KYC expires today'], ['digest', 'Minutes attached'], ['mute', 'Forwarded many times'], ['digest', 'Book club, 7ish?'],
  ['notify', 'Call me before 3'], ['mute', 'New loan offer'],
];

function startStream(canvas, hero, pauseButton) {
  const ctx = canvas.getContext('2d');
  const pointer = { x: 0, y: 0, tx: 0, ty: 0, pull: 0, target: 0 };
  let w, h, top, gate, middle, ceiling, compact, gradients;
  let clock = 0, last = 0, frame = 0, visible = true, paused = false;

  // Shuffle the lines so lanes start out mixed together, as messages do
  const lines = Object.entries(LANES).flatMap(([lane, l]) =>
    Array.from({ length: l.lines }, (_, i) => ({ lane, offset: l.lines > 1 ? (i / (l.lines - 1)) * 2 - 1 : 0 })));
  lines.forEach((line, i) => {
    line.start = ((i * 23) % lines.length) / (lines.length - 1);  // 23 and 50 share no factor
    line.phase = i * 1.7;
  });

  function resize() {
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    w = hero.clientWidth;
    h = hero.clientHeight;
    canvas.width = w * dpr;
    canvas.height = h * dpr;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    compact = w < 860;
    const copy = hero.querySelector('.actions').getBoundingClientRect().bottom - hero.getBoundingClientRect().top;
    // Wide screens: the crowd stays below the copy while the lanes rise into the free space beside it
    top = compact ? Math.min(copy + 16, h * 0.74) : h * 0.34;
    ceiling = compact ? 0 : clamp((copy + 20 - top) / (h - top), 0, 0.6);
    middle = compact ? 0.46 : 0.64;
    gate = compact ? 0.4 : 0.44;
    gradients = Object.fromEntries(Object.entries(LANES).map(([name, l]) => {
      const g = ctx.createLinearGradient(0, 0, w, 0);
      const rgba = (c, a) => `rgba(${c.join()},${a})`;
      g.addColorStop(0, 'rgba(150,150,156,0)');
      g.addColorStop(0.12, 'rgba(150,150,156,0.2)');
      g.addColorStop(gate, 'rgba(200,200,205,0.4)');
      g.addColorStop(gate + 0.12, rgba(l.color, l.alpha));
      g.addColorStop(1, rgba(l.color, name === 'mute' ? 0 : l.alpha));
      return [name, g];
    }));
  }

  function lineY(line, u, t) {
    const l = LANES[line.lane];
    const room = h - top;
    const crowd = mix(ceiling, 1, line.start * 1.04 - 0.02)
      + 0.05 * Math.sin(u * 7 + t * 0.7 + line.phase)
      + 0.035 * Math.sin(u * 13 - t * 0.9 + line.phase * 2.3);
    const lane = l.y + line.offset * l.spread / 2 + l.wobble * Math.sin(u * 9 - t * 0.8 + line.phase);
    const y = u < gate
      ? mix(crowd, middle + line.offset * 0.006, smooth(0, gate, u) ** 0.8)
      : mix(middle + line.offset * 0.006, lane, smooth(gate, gate + 0.3, u));
    let py = top + y * room;
    if (pointer.pull > 0.01) {
      const dx = u * w - pointer.x;
      const dy = py - pointer.y;
      py += Math.sign(dy || 1) * 46 * pointer.pull * Math.exp(-(dx * dx) / 26000 - (dy * dy) / 9000);
    }
    return py;
  }

  function draw(t, reach) {
    ctx.clearRect(0, 0, w, h);
    const step = compact ? 10 : 14;
    ctx.lineWidth = 1;
    for (const lane of Object.keys(LANES)) {
      ctx.strokeStyle = gradients[lane];
      ctx.beginPath();
      for (const line of lines) {
        if (line.lane !== lane) continue;
        for (let x = 0; x <= w * reach + step; x += step) {
          const y = lineY(line, x / w, t);
          if (x) ctx.lineTo(x, y); else ctx.moveTo(x, y);
        }
      }
      ctx.stroke();
    }
    drawGate(reach);
    drawMessages(t, reach);
  }

  function drawGate(reach) {
    const x = gate * w;
    const y = top + middle * (h - top);
    ctx.globalAlpha = smooth(gate, gate + 0.1, reach);
    ctx.fillStyle = '#ededed';
    ctx.beginPath();
    ctx.roundRect(x - 2, y - 26, 4, 52, 2);
    ctx.fill();
    ctx.globalAlpha = 1;
  }

  function drawMessages(t, reach) {
    const count = compact ? 7 : MESSAGES.length;
    const size = compact ? 12 : 14;
    ctx.font = `500 ${size}px "IBM Plex Sans", sans-serif`;
    ctx.textBaseline = 'middle';
    for (let i = 0; i < count; i++) {
      const [kind, text] = MESSAGES[i];
      const lane = kind === 'scam' ? 'mute' : kind;
      const laneLines = lines.filter(l => l.lane === lane);
      const line = laneLines[(i * 5 + 2) % laneLines.length];
      const u = ((t / (compact ? 13 : 20) + i / count) % 1) * 1.24 - 0.12;
      if (u > reach) continue;
      const after = u > gate;
      // Each message shrinks to a dot at the gate and opens again as its decision
      const open = after ? smooth(gate + 0.02, gate + 0.11, u) : 1 - smooth(gate - 0.11, gate - 0.02, u);
      let alpha = 1;
      if (after && kind === 'mute') alpha = 1 - smooth(gate + 0.16, gate + 0.44, u);
      if (after && kind === 'scam') alpha = 1 - smooth(gate + 0.13, gate + 0.26, u);
      if (alpha <= 0) continue;

      const x = u * w;
      const y = lineY(line, clamp(u, 0, 1), t);
      const label = after && kind === 'scam' ? 'Scam stopped' : text;
      const boxW = mix(8, ctx.measureText(label).width + size * 1.8, open);
      const boxH = mix(8, size * 2.2, open);
      const [r, g, b] = !after ? [237, 237, 237] : kind === 'scam' ? [242, 123, 126] : LANES[kind].color;
      ctx.globalAlpha = alpha;
      ctx.beginPath();
      ctx.roundRect(x - boxW / 2, y - boxH / 2, boxW, boxH, Math.min(boxH / 2, 10));
      const solid = after && kind === 'notify';
      ctx.fillStyle = solid ? `rgb(${r},${g},${b})` : open < 0.15 ? `rgb(${r},${g},${b})` : '#1b1b1d';
      ctx.fill();
      ctx.strokeStyle = `rgba(${r},${g},${b},${solid ? 1 : after ? 0.6 : 0.28})`;
      ctx.stroke();
      ctx.globalAlpha = alpha * smooth(0.6, 1, open);
      ctx.fillStyle = solid ? '#141415' : after ? `rgb(${kind === 'mute' ? '145,145,151' : [r, g, b].join()})` : '#d0d0d4';
      ctx.textAlign = 'center';
      ctx.fillText(label, x, y + 1);
      ctx.globalAlpha = 1;
    }
  }

  function tick(now) {
    frame = 0;
    const dt = Math.min((now - last) / 1000, 0.05);  // no jump after a hidden tab
    last = now;
    clock += dt;
    const follow = 1 - Math.exp(-dt * 7);
    pointer.x += (pointer.tx - pointer.x) * follow;
    pointer.y += (pointer.ty - pointer.y) * follow;
    pointer.pull += (pointer.target - pointer.pull) * follow;
    draw(clock + 6, 1.12 * (1 - (1 - clamp(clock / 1.8)) ** 3));
    schedule();
  }
  function schedule() {
    if (!frame && visible && !paused && !reduced.matches && !document.hidden) frame = requestAnimationFrame(tick);
  }
  function resume() {
    last = performance.now();
    schedule();
  }
  const still = () => draw(clock + 6, 1.12);

  resize();
  if (reduced.matches) still();
  else resume();
  document.fonts.ready.then(() => { resize(); if (!frame) still(); });
  new ResizeObserver(() => { resize(); if (!frame) still(); }).observe(hero);
  new IntersectionObserver(([entry]) => { visible = entry.isIntersecting; resume(); }).observe(hero);
  document.addEventListener('visibilitychange', resume);
  reduced.addEventListener('change', () => { if (reduced.matches) still(); else resume(); });
  pauseButton.addEventListener('click', () => {
    paused = !paused;
    pauseButton.textContent = paused ? 'Resume motion' : 'Pause motion';
    resume();
  });
  hero.addEventListener('pointermove', (e) => {
    if (e.pointerType === 'touch') return;
    const box = hero.getBoundingClientRect();
    pointer.tx = e.clientX - box.left;
    pointer.ty = e.clientY - box.top;
    if (pointer.pull < 0.02) { pointer.x = pointer.tx; pointer.y = pointer.ty; }
    pointer.target = 1;
  });
  hero.addEventListener('pointerleave', () => { pointer.target = 0; });
}

// ── Walkthrough and reveals ──────────────────────────────────────────────────
function startJourney(section, bar) {
  let queued = false;
  const update = () => {
    queued = false;
    const box = section.getBoundingClientRect();
    const progress = clamp(-box.top / (box.height - window.innerHeight));
    bar.style.transform = `scaleY(${progress})`;
    section.dataset.step = Math.min(4, Math.floor(progress * 4.6 + 0.6));
  };
  const queue = () => { if (!queued) { queued = true; requestAnimationFrame(update); } };
  window.addEventListener('scroll', queue, { passive: true });
  window.addEventListener('resize', queue);
  update();
}

function startReveals() {
  const observer = new IntersectionObserver((entries) => entries.forEach((entry) => {
    if (!entry.isIntersecting) return;
    entry.target.classList.add('in');
    observer.unobserve(entry.target);
  }), { rootMargin: '0px 0px -22% 0px' });
  document.querySelectorAll('[data-reveal]').forEach(el => observer.observe(el));
}

startJourney(document.getElementById('journey'), document.getElementById('progress'));
startReveals();
startStream(document.getElementById('stream'), document.getElementById('hero'), document.getElementById('pause'));
