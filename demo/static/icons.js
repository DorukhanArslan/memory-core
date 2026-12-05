// Small interface glyphs, drawn on one consistent 24-unit grid.
const paths = {
  chat: "M3 4h18v13H9l-6 4z M7 9h10 M7 12h6",
  user: "M15 7a3 3 0 1 0-6 0a3 3 0 1 0 6 0 M4 21v-2a8 7 0 0 1 16 0v2",
  layers: "M3 8l9-5 9 5-9 5z M3 12l9 5 9-5 M3 16l9 5 9-5",
  folder: "M3 6h6l2 2h10v11H3z",
  file: "M5 3h9l5 5v13H5z M14 3v6h5 M8 13h8 M8 16h6",
  files: "M8 3h8l4 4v12H8z M4 7v15h12 M15 3v5h5",
  network: "M5 5h4v4H5z M15 15h4v4h-4z M3 16h4v4H3z M8 9l7 7 M6 9l-1 7",
  database: "M3 6a9 3 0 1 0 18 0a9 3 0 1 0-18 0 M3 6v12a9 3 0 0 0 18 0V6 M3 12a9 3 0 0 0 18 0",
  cpu: "M6 6h12v12H6z M9 9h6v6H9z M9 3v3 M15 3v3 M9 18v3 M15 18v3 M3 9h3 M3 15h3 M18 9h3 M18 15h3",
  search: "M15.5 15.5l5 5 M18 10.5a7.5 7.5 0 1 0-15 0a7.5 7.5 0 1 0 15 0",
  terminal: "M3 4h18v16H3z M6 8l4 4-4 4 M12 16h5",
  activity: "M2 12h5l3-8 4 16 3-8h5",
  arrow: "M4 12h15 M14 7l5 5-5 5",
  next: "M8 5l7 7-7 7",
  down: "M5 9l7 7 7-7",
  refresh: "M20 10a8 8 0 1 0-2 8 M20 4v6h-6",
  list: "M8 6h13 M8 12h13 M8 18h13 M3 6h1 M3 12h1 M3 18h1",
  panel: "M3 4h18v16H3z M15 4v16",
  edit: "M4 16l-1 5 5-1L20 8l-4-4z M13 7l4 4",
  braces: "M9 3H7v6l-3 3 3 3v6h2 M15 3h2v6l3 3-3 3v6h-2",
  x: "M5 5l14 14 M19 5L5 19",
  plus: "M12 4v16 M4 12h16",
  clock: "M21 12a9 9 0 1 0-18 0a9 9 0 1 0 18 0 M12 6v6l4 2",
  play: "M7 4l13 8-13 8z",
  book: "M3 4h7l2 2 2-2h7v15h-7l-2 2-2-2H3z M12 6v14",
};
export function icon(name) {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  const path = document.createElementNS(ns, "path");
  path.setAttribute("d", paths[name] || paths.file);
  svg.append(path);
  return svg;
}
for (const el of document.querySelectorAll("[data-icon]")) el.replaceWith(icon(el.dataset.icon));
