// An engraved stack of sheets, one for each document in the session context.
export function folio(sheets) {
  const canvas = document.createElement("canvas");
  canvas.className = "folio";
  canvas.setAttribute("aria-hidden", "true");
  const scale = Math.min(3, window.devicePixelRatio || 1);
  const w = 280,
    h = 226;
  canvas.width = w * scale;
  canvas.height = h * scale;
  const ctx = canvas.getContext("2d");
  ctx.scale(scale, scale);
  const count = Math.min(12, sheets);
  for (let layer = 0; layer < count; layer++) {
    const top = layer === count - 1;
    const y0 = 132 - (layer - (count - 1) / 2) * Math.min(13, 105 / count);
    const project = (u, v) => [
      142 + (u - v) * 57,
      y0 + (u + v) * 24 - 28 * Math.cos(u * 2.4 + v * 1.4 + layer * 0.05) * Math.cos(v * 1.6),
    ];
    const line = (a, b, start) => {
      for (let i = 0; i <= 32; i++) {
        const t = i / 32;
        const p = project(a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t);
        if (start && i === 0) ctx.moveTo(...p);
        else ctx.lineTo(...p);
      }
    };
    const corners = [
      [-1, -1],
      [1, -1],
      [1, 1],
      [-1, 1],
    ];
    ctx.beginPath();
    corners.forEach((p, i) => line(p, corners[(i + 1) % 4], i === 0));
    ctx.closePath();
    ctx.fillStyle = "#1a1b1e";
    ctx.fill();
    ctx.lineWidth = top ? 1 : 0.8;
    ctx.strokeStyle = top ? "#e7b994" : "#aa7f61";
    ctx.stroke();
    ctx.beginPath();
    for (let step = 1; step < 23; step++) {
      const t = -1 + (2 * step) / 23;
      line([t, -1], [t, 1], true);
      if (top) line([-1, t], [1, t], true);
    }
    ctx.lineWidth = 0.55;
    ctx.strokeStyle = top ? "#ae896f" : "#745a49";
    ctx.stroke();
  }
  return canvas;
}
