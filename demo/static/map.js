import { icon } from "./icons.js";

const diagram = document.querySelector("#diagram");
const layer = document.querySelector("#nodes");
const canvas = diagram.querySelector("canvas");
let vertices = [];

function draw() {
  const width = diagram.clientWidth,
    height = diagram.clientHeight;
  if (!width || !height) return;
  const dpr = window.devicePixelRatio || 1;
  canvas.width = Math.round(width * dpr);
  canvas.height = Math.round(height * dpr);
  const ctx = canvas.getContext("2d");
  ctx.scale(dpr, dpr);
  const cx = width / 2,
    cy = height / 2 - 8;
  // The two orbits mark the workspace and its attached documents.
  for (const scale of [0.58, 1]) {
    ctx.beginPath();
    ctx.ellipse(cx, cy, width * 0.37 * scale, height * 0.34 * scale, 0, 0, 2 * Math.PI);
    ctx.strokeStyle = "#30433a";
    ctx.lineWidth = 0.85;
    ctx.setLineDash([2, 5]);
    ctx.stroke();
  }
  for (const { x, y, file } of vertices) {
    const dx = (width * x) / 100,
      dy = (height * y) / 100 - 8;
    ctx.beginPath();
    ctx.moveTo(cx, cy);
    ctx.lineTo(cx + (dx - cx) * 0.42, cy + (dy - cy) * 0.42);
    ctx.lineTo(cx + (dx - cx) * 0.62, cy + (dy - cy) * 0.42);
    ctx.lineTo(dx, dy);
    ctx.setLineDash(file.source ? [] : [4, 3]);
    ctx.strokeStyle = file.source ? "#958468" : file.injected ? "#648874" : "#576561";
    ctx.lineWidth = 1.1;
    ctx.stroke();
  }
}

new ResizeObserver(draw).observe(diagram);
export function renderMap(files, active, book, open) {
  layer.replaceChildren();
  const node = (label, glyph, type, x, y, onClick) => {
    const el = document.createElement(onClick ? "button" : "div");
    el.className = "node " + type;
    el.style.left = x + "%";
    el.style.top = y + "%";
    const mark = document.createElement("span");
    mark.className = "node-symbol";
    mark.append(icon(glyph));
    const caption = document.createElement("span");
    caption.className = "node-label";
    caption.textContent = label;
    el.append(mark, caption);
    if (onClick) el.onclick = onClick;
    layer.append(el);
    return el;
  };
  const order = (f) => (f.path === "MEMORY.md" ? 0 : f.path === active ? 1 : 2);
  const visible = [...files].sort((a, b) => order(a) - order(b)).slice(0, 8);
  const count = visible.length;
  vertices = visible.map((file, i) => {
    const angle = (i / count) * 2 * Math.PI + Math.PI;
    const x = 50 + Math.cos(angle) * 36,
      y = 50 + Math.sin(angle) * 34;
    const type = file.source ? "indexed" : file.injected ? "context" : "other";
    const el = node(
      file.path.split("/").pop(),
      "file",
      type + (file.path === active ? " active" : ""),
      x,
      y,
      () => open(file.path),
    );
    el.title = file.path;
    el.setAttribute("aria-label", "Dosyayı aç: " + file.path);
    el.setAttribute("aria-pressed", String(file.path === active));
    return { x, y, file };
  });
  node(book === "personal" ? "Kişisel alan" : "İş alanı", "layers", "core", 50, 50);
  document.querySelector("#map-meta").textContent = count + " / " + files.length + " dosya";
  draw();
}
