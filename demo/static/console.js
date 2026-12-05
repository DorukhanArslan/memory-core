import { icon } from "./icons.js";
import { folio } from "./folio.js";
import { renderMap } from "./map.js";

const $ = (id) => document.getElementById(id);
const book = document.body.dataset.book;
const prefix = "/api/" + book;
const state = {
  data: null,
  doc: null,
  editing: false,
  request: 0,
  tool: null,
  running: false,
  turns: [],
  selected: null,
  session: null,
  pane: "context",
  group: "",
  key: "",
  access: "",
  older: false,
};
const fieldLabels = {
  query: "Search query",
  path: "File path",
  from: "First line",
  lines: "Line count",
  corpus: "Search scope",
  minScore: "Minimum score",
  maxResults: "Result limit",
  section: "Section heading",
  text: "Text",
  old: "Current note",
  new: "New note",
  entry: "Note to remove",
  supersede: "Previous preference",
  date: "Date",
  kind: "Session type",
  role: "Speaker",
  phase: "Consolidation phase",
  reply: "Test reply",
  job_id: "Job ID",
  minutes: "Interval in minutes",
  tool: "Session tool",
  session_id: "Session ID (defaults to this session)",
  subject: "Subject ID",
  transcript: "Transcript",
};
const fieldDefaults = { section: "Notes", path: "MEMORY.md", subject: "project", corpus: "memory" };
function el(tag, cls, text) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text !== undefined) n.textContent = text;
  return n;
}
function button(cls, label, fn) {
  const b = el("button", cls, label);
  b.type = "button";
  b.onclick = fn;
  return b;
}
function message(text) {
  $("toast").textContent = text;
  $("toast").hidden = false;
  clearTimeout(message.timer);
  message.timer = setTimeout(() => ($("toast").hidden = true), 4300);
}
function error(text = "") {
  $("error").hidden = !text;
  $("error").textContent = text;
}
async function api(path, method = "GET", data) {
  const response = await fetch(prefix + path, {
    method,
    headers: data ? { "Content-Type": "application/json" } : {},
    body: data ? JSON.stringify(data) : undefined,
    cache: "no-store",
  });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok)
    throw Error(
      typeof payload.detail === "string"
        ? payload.detail
        : "Request failed (" + response.status + ").",
    );
  return payload;
}
function counted(n, label) {
  return n + " " + label + (n === 1 ? "" : "s");
}
function size(bytes) {
  return bytes < 1024
    ? bytes + " B"
    : (bytes / 1024).toLocaleString("en", { maximumFractionDigits: 1 }) + " KB";
}
function showMap() {
  if (state.data) renderMap(state.data.files, state.doc?.path, book, openFile);
}
function pane(name, reveal = false) {
  state.pane = name;
  for (const id of ["file", "trace", "context"]) $(id + "-pane").hidden = id !== name;
  document.querySelectorAll("[data-pane]").forEach((b) => {
    if (b.dataset.pane === name) b.setAttribute("aria-current", "page");
    else b.removeAttribute("aria-current");
  });
  if (name === "context") showMap();
  if (reveal && matchMedia("(max-width:960px)").matches) {
    $("inspector").classList.add("mobile-open");
    $("close-inspector").focus();
  }
}
function tree() {
  const filter = $("filter").value.toLocaleLowerCase("en");
  const expanded = new Set(
    [...$("tree").querySelectorAll("details[open]")].map((d) => d.dataset.path),
  );
  const root = { dirs: new Map(), files: [] };
  for (const file of state.data.files.filter((f) =>
    f.path.toLocaleLowerCase("en").includes(filter),
  )) {
    let node = root;
    const parts = file.path.split("/");
    for (const dir of parts.slice(0, -1)) {
      if (!node.dirs.has(dir)) node.dirs.set(dir, { dirs: new Map(), files: [] });
      node = node.dirs.get(dir);
    }
    node.files.push(file);
  }
  function fill(folder, base) {
    const bucket = el("div");
    for (const [dir, child] of folder.dirs) {
      const path = base + dir + "/";
      const d = el("details");
      d.dataset.path = path;
      d.open = Boolean(filter || expanded.has(path) || state.doc?.path.startsWith(path));
      const s = el("summary");
      s.append(icon("next"), icon("folder"), el("span", "", dir));
      d.append(s, fill(child, path));
      bucket.append(d);
    }
    for (const f of folder.files) {
      const b = button("", "", () => openFile(f.path));
      b.title = f.path;
      b.setAttribute("aria-pressed", String(state.doc?.path === f.path));
      b.append(icon("file"), el("span", "", f.path.split("/").pop()));
      bucket.append(b);
    }
    return bucket;
  }
  $("tree").replaceChildren(
    root.dirs.size || root.files.length ? fill(root, "") : el("p", "empty", "No matching files."),
  );
}
function renderFile(line = 0, last = line) {
  const doc = state.doc,
    meta = state.data.files.find((f) => f.path === doc?.path);
  if (!doc || !meta) return;
  $("file-name").textContent = doc.path.split("/").pop();
  $("file-path").textContent = "./" + doc.path;
  $("file-tags").replaceChildren(
    ...[
      meta.injected && el("span", "tag ctx", "Model context"),
      meta.source && el("span", "tag src", "Search source"),
      !meta.source && !meta.injected && el("span", "tag", "Workspace file"),
    ].filter(Boolean),
  );
  const lines = doc.content ? doc.content.split(/\r?\n/) : [];
  if (lines.at(-1) === "") lines.pop();
  $("source").replaceChildren();
  // Keep large Markdown files readable without mounting thousands of DOM rows at once.
  let cursor = Math.max(0, line - 30);
  function more() {
    const end = Math.min(cursor + 160, lines.length),
      batch = document.createDocumentFragment();
    while (cursor < end) {
      const n = cursor + 1,
        text = lines[cursor++];
      const row = el(
        "div",
        "code-line" +
          (text.startsWith("#") ? " heading" : "") +
          (line && n >= line && n <= last ? " focused" : ""),
      );
      row.append(el("span", "line-no", n), el("code", "", text || " "));
      batch.append(row);
    }
    $("source").append(batch);
    if (cursor < lines.length) {
      const next = button("text-btn", "Load more lines", () => {
        next.remove();
        more();
      });
      $("source").append(next);
    }
  }
  more();
  if (!lines.length) $("source").append(el("p", "empty", "This file is empty."));
  $("file-foot").replaceChildren(
    el("span", "", counted(lines.length, "line")),
    el("span", "", size(meta.size)),
  );
  $("file-info").textContent = meta.injected
    ? "Included in the main session’s model context."
    : meta.source
      ? "The SDK indexes this file for retrieval."
      : "Open and edit this Markdown file in the explorer.";
  $("edit").disabled = false;
}
function edit(on) {
  state.editing = on;
  $("source").hidden = on;
  $("editor").hidden = !on;
  $("edit-controls").hidden = !on;
  $("edit").hidden = on;
  if (on) {
    $("editor").value = state.doc.content;
    $("editor").focus();
  }
}
function mayDiscard() {
  return (
    !state.editing ||
    $("editor").value === state.doc.content ||
    confirm("Discard your unsaved file edits?")
  );
}
async function openFile(path, line = 0, reveal = true, last = line) {
  if (!mayDiscard()) return;
  const seq = ++state.request;
  try {
    const doc = await api("/file?" + new URLSearchParams({ path }));
    if (seq !== state.request) return;
    edit(false);
    state.doc = doc;
    renderFile(line, last);
    tree();
    showMap();
    if (reveal) {
      closeFiles();
      pane("file", true);
    }
    if (line) $("source").querySelector(".focused")?.scrollIntoView({ block: "nearest" });
  } catch (err) {
    error(err.message);
  }
}
const groupIcons = {
  recall: "search",
  write: "edit",
  session: "chat",
  maintenance: "database",
  live: "activity",
};
const guidance = {
  memory_search: "Search for a word or phrase…",
  add_memory_entry: "What should the workspace remember?",
  append_daily_note: "Write a daily note…",
  chat: "Ask a question or leave a memory…",
  upsert_user_directive: "What preference should the assistant remember?",
};
const timeLabel = (at) =>
  new Date(at).toLocaleTimeString("en", { hour: "2-digit", minute: "2-digit" });
const hasModel = () => Boolean(state.key || state.data?.provider);
const spec = (name) => state.data.tools.find((t) => t.name === name);
const block = (title, node, open = false) => {
  const d = el("details", "disclosure");
  d.open = open;
  d.append(el("summary", "", title), node);
  return d;
};
const json = (value) => el("pre", "json-output", JSON.stringify(value, null, 2));
function link(path, line = 0, end = line) {
  const b = button("file-link", "", () => {
    if (state.data.files.some((f) => f.path === path)) openFile(path, line, true, end);
    else {
      choose("memory_get", {
        path,
        from: line || 1,
        lines: Math.max(1, end - line + 1),
        corpus: "sessions",
      });
    }
  });
  b.append(
    icon("file"),
    document.createTextNode(path + (line ? " · L" + line + (end > line ? "–" + end : "") : "")),
  );
  return b;
}
function contextPanel() {
  const d = state.data,
    files = d.files.filter((f) => f.injected);
  $("context-count").textContent = files.length;
  $("context-files").replaceChildren(...files.map((f) => link(f.path)));
  $("index-facts").replaceChildren(
    el("span", "", counted(d.files.length, "Markdown file")),
    el("span", "", counted(d.chunks, "indexed chunk")),
  );
  showMap();
}
function catalog() {
  $("capabilities").replaceChildren(
    ...Object.entries(state.data.groups).map(([key, title]) => {
      const b = button("", "", () => openPicker(key));
      b.append(
        icon(groupIcons[key]),
        el("span", "", title),
        el("small", "", state.data.tools.filter((t) => t.group === key).length),
      );
      return b;
    }),
  );
}
function openPicker(group = "") {
  closeFiles();
  if (state.running || state.session !== state.data?.session) return;
  state.group = group;
  $("tool-picker").hidden = false;
  $("tool-filter").value = "";
  filterTools();
  $("tool-filter").focus();
}
function filterTools() {
  const groups = [["", "All tools"], ...Object.entries(state.data.groups)];
  $("tool-groups").replaceChildren(
    ...groups.map(([key, title]) => {
      const b = button("group-filter", title, () => {
        state.group = key;
        filterTools();
      });
      b.setAttribute("aria-pressed", String(state.group === key));
      return b;
    }),
  );
  const q = $("tool-filter").value.toLocaleLowerCase("en");
  const list = state.data.tools.filter(
    (t) =>
      (!state.group || t.group === state.group) &&
      (t.label + " " + t.name).toLocaleLowerCase("en").includes(q),
  );
  $("tool-list").replaceChildren(
    ...list.map((t) => {
      const b = button("tool-option", "", () => choose(t.name));
      b.append(icon(groupIcons[t.group]), el("span", "", t.label), el("code", "", t.method));
      return b;
    }),
  );
  if (!list.length) $("tool-list").append(el("p", "empty", "No matching tools."));
}
const primaryKeys = ["text", "query", "transcript", "entry", "new", "reply", "path", "job_id"];
function mainParam(t) {
  return primaryKeys.find((k) => k in t.parameters.properties);
}
function choose(name, values = {}, focus = true) {
  if (!state.data || state.running || state.session !== state.data.session) return;
  state.tool = name ? spec(name) : null;
  $("tool-picker").hidden = true;
  const t = state.tool,
    main = t ? mainParam(t) : "text",
    field = $("utterance");
  $("selected-tool").replaceChildren();
  $("selected-tool").hidden = !t;
  if (t) {
    const clear = button("icon-button", "", () => choose(null));
    clear.title = "Return to chat";
    clear.append(icon("x"));
    $("selected-tool").append(
      icon("terminal"),
      el("strong", "", t.label),
      el("code", "", t.method),
      clear,
    );
  }
  $("extra-fields").replaceChildren();
  let advanced = null;
  for (const [key, f] of Object.entries(t?.parameters.properties || {})) {
    if (key === main) continue;
    const required = (t.parameters.required || []).includes(key),
      label = el("label", "", fieldLabels[key] || key);
    const choices = f.enum || (key === "corpus" ? ["memory", "sessions", "all"] : null);
    const input = el(choices ? "select" : "input");
    input.name = key;
    input.required = required;
    if (choices) for (const choice of choices) input.add(new Option(choice, choice));
    if (["integer", "number"].includes(f.type)) {
      input.type = "number";
      input.step = f.type === "integer" ? "1" : "any";
    }
    if (key === "date") input.type = "date";
    input.value = values[key] ?? f.default ?? fieldDefaults[key] ?? "";
    label.append(input);
    if (required) $("extra-fields").append(label);
    else {
      if (!advanced) {
        advanced = el("div", "fields");
        $("extra-fields").append(block("Options", advanced));
      }
      advanced.append(label);
    }
  }
  field.hidden = Boolean(t && !main);
  field.required = !t || Boolean(main && (t.parameters.required || []).includes(main));
  field.value =
    values[main] ?? (main === "path" && t?.name !== "create_document" ? "MEMORY.md" : "");
  field.placeholder = t
    ? guidance[t.name] || fieldLabels[main] || "Enter a value…"
    : hasModel()
      ? guidance.chat
      : "Search your memory, or use /remember to save a note…";
  field.name = main || "message";
  $("send").firstChild.textContent = "Send ";
  updateMode();
  if (focus && !field.hidden) field.focus();
}
function updateMode() {
  const model = hasModel();
  if (!state.tool)
    $("utterance").placeholder = model
      ? guidance.chat
      : "Search your memory, or use /remember to save a note…";
  const status = $("provider-status");
  status.disabled = $("model").disabled = false;
  status.querySelector("span").textContent =
    state.access || (model ? "Key configured" : "GPT offline");
  status.classList.toggle("verified", Boolean(state.access));
  $("model").querySelector("span").textContent = model ? state.data.model : "Connect GPT";
  $("mode-note").textContent =
    state.session !== state.data.session
      ? "Archived session"
      : state.tool
        ? "This tool runs in the current conversation."
        : model
          ? "The model can use this workspace’s memory tools."
          : "Local search · /remember, /journal, /prefer";
}
function contextIntro() {
  const card = el("div", "welcome");
  const intro = el("div", "intro");
  const text = el("div", "intro-copy");
  const label = el("div", "eyebrow");
  label.append(icon("book"), book === "personal" ? "Personal notebook" : "Work notebook");
  const title = el("h2", "", "What should we ");
  title.append(el("em", "", "remember?"));
  text.append(label, title);
  intro.append(text, folio(state.data.files.filter((f) => f.injected).length));
  card.append(intro);
  const suggestions = el("div", "examples");
  const presets = [
    ["plus", "Remember a detail", "Our project review is on Thursday.", "add_memory_entry"],
    ["search", "Recall a memory", "project review", "memory_search"],
    ["book", "Write a daily note", "We finished the project plan today.", "append_daily_note"],
  ];
  for (const [ic, label, value, name] of presets) {
    const b = button("example", "", () => {
      choose(hasModel() ? null : name);
      $("utterance").value = hasModel()
        ? {
            add_memory_entry: value + " Please remember this.",
            memory_search: "When is our project review?",
            append_daily_note: "Add this to my journal: " + value,
          }[name]
        : value;
      $("utterance").focus();
    });
    const copy = el("span", "example-copy");
    copy.append(el("strong", "", label), el("small", "", value));
    b.append(icon(ic), copy, icon("arrow"));
    suggestions.append(b);
  }
  card.append(suggestions);
  return card;
}
function resultSources(result) {
  return Array.isArray(result?.results) ? result.results : [];
}
function diffBody(change) {
  if (change.diff === undefined)
    return el("p", "hint", "A line diff is unavailable for this file.");
  const pre = el("pre", "patch");
  for (const line of change.diff.split("\n"))
    pre.append(
      el(
        "span",
        line.startsWith("+")
          ? "added"
          : line.startsWith("-")
            ? "removed"
            : line.startsWith("@@")
              ? "range"
              : "",
        line + "\n",
      ),
    );
  if (change.partial) pre.append(el("span", "range", "… open the file to read more"));
  return pre;
}
function renderHits(container, hits) {
  for (const hit of hits) {
    const row = el("div", "hit");
    row.append(
      link(hit.path, hit.startLine, hit.endLine),
      el("p", "", (hit.snippet || "").split("\n\nSource: ")[0]),
    );
    container.append(row);
  }
}
function summary(turn) {
  const r = turn.result || {};
  if (!turn.ok)
    return (
      turn.error ||
      r.error ||
      r.failures?.[0]?.message ||
      r.warning ||
      "The SDK could not complete this operation."
    );
  if (turn.name === "chat") return r.reply || "Turn complete.";
  if (Array.isArray(r.results))
    return r.results.length
      ? counted(r.results.length, "matching source") + "."
      : "No matching sources.";
  if (turn.name === "new_session") return "Conversation archived. A new session is ready.";
  if (r.text) return r.text;
  if (turn.name === "prompt") return "The system prompt is ready to inspect.";
  if (turn.name === "stream")
    return (
      (r.events || [])
        .filter((e) => e.type === "sentence")
        .map((e) => e.text)
        .join(" ") || "Live turn complete."
    );
  if (turn.name === "manual_turn") return "Session tool complete. Index status: " + r.index + ".";
  const titles = {
    add_memory_entry: "Saved to long-term memory.",
    append_daily_note: "Added to the daily journal.",
    replace_memory_entry: "Note updated.",
    remove_memory_entry: "Note removed.",
    upsert_user_directive: "Preference saved.",
    subject_note: "Subject note saved.",
    create_document: "Markdown file created.",
    reindex: "Search index refreshed.",
    edit_document: "File saved and index refreshed.",
    history: "Saved conversation reopened.",
    flush: "Journal flush complete.",
  };
  return titles[turn.name] || (spec(turn.name)?.label || turn.name) + " complete.";
}
function inspectTurn(turn, reveal = true) {
  state.selected = turn;
  const box = $("trace-content");
  box.replaceChildren();
  const head = el("div", "ins-title");
  head.append(el("h2", "", "Turn details"), el("span", "tag", timeLabel(turn.at)));
  box.append(head);
  box.append(el("p", "trace-summary", summary(turn)));
  const facts = el("div", "index-facts");
  facts.append(
    el("span", "", turn.ms + " ms"),
    el("span", "", counted((turn.changes || []).length, "file") + " changed"),
  );
  box.append(facts);
  const calls =
    turn.name === "chat"
      ? turn.calls || []
      : [{ name: turn.name, arguments: turn.arguments, result: turn.result }];
  for (const c of calls) {
    const detail = el("div");
    detail.append(el("b", "", "Input"), json(c.arguments), el("b", "", "Output"), json(c.result));
    box.append(block(c.name + "()", detail));
  }
  for (const c of turn.changes || []) {
    if (c.action !== "deleted") box.append(link(c.path));
    box.append(block("Changes · " + c.path, diffBody(c), true));
  }
  if (turn.prompt)
    box.append(block("System prompt sent to the model", el("pre", "json-output", turn.prompt)));
  if (turn.context?.length) {
    const group = el("div");
    for (const f of turn.context) group.append(link(f));
    box.append(block("Context files at the start of the turn", group));
  }
  if (reveal) pane("trace", true);
}
function turnCard(turn) {
  const card = el("article", "turn");
  const from = el("div", "who");
  from.append(icon("user"), el("strong", "", "You"), el("time", "", timeLabel(turn.at)));
  card.append(from, el("div", "utterance", turn.message));
  const body = el("div", "answer");
  const author = el("div", "who");
  author.append(
    icon(turn.name === "chat" ? "chat" : "terminal"),
    el("strong", "", turn.name === "chat" ? "Assistant" : "SDK"),
    el("time", "", turn.ms + " ms"),
  );
  body.append(author, el("p", turn.ok ? "answer-text" : "answer-text failed", summary(turn)));
  if (turn.name === "memory_get" && turn.result?.path)
    body.append(
      link(
        turn.result.path,
        turn.arguments.from || 1,
        (turn.arguments.from || 1) + (turn.result.lines || 1) - 1,
      ),
    );
  renderHits(body, resultSources(turn.result));
  for (const c of turn.calls || []) {
    body.append(block(c.name + "()", json(c.result)));
    renderHits(body, resultSources(c.result));
    if (c.name === "memory_get" && c.result?.path)
      body.append(
        link(
          c.result.path,
          c.arguments.from || 1,
          (c.arguments.from || 1) + (c.result.lines || 1) - 1,
        ),
      );
  }
  if (turn.name !== "chat" && turn.result !== undefined)
    body.append(block(turn.name + "() · SDK response", json(turn.result)));
  for (const c of turn.changes || []) {
    const row = el("div", "changed-doc");
    row.append(
      el(
        "span",
        "change-type",
        c.action === "created" ? "Created" : c.action === "deleted" ? "Deleted" : "Updated",
      ),
    );
    row.append(c.action === "deleted" ? el("code", "", c.path) : link(c.path));
    body.append(row, block("View changes", diffBody(c)));
  }
  const inspect = button("text-btn trace-link", "", () => inspectTurn(turn));
  inspect.append(icon("activity"), document.createTextNode("Inspect turn"));
  body.append(inspect);
  card.append(body);
  return card;
}
function drawThread(bottom = true) {
  const box = $("thread");
  box.replaceChildren();
  if (state.older) {
    box.append(button("text-btn", "Load earlier messages", () => loadTurns(true)));
  }
  if (!state.turns.length)
    box.append(
      state.session === state.data.session
        ? contextIntro()
        : el("p", "empty", "No turns recorded for this session."),
    );
  for (const turn of state.turns) box.append(turnCard(turn));
  if (bottom) box.scrollTop = state.turns.length ? box.scrollHeight : 0;
}
async function loadTurns(older = false) {
  const session = state.session;
  const params = new URLSearchParams({ session });
  if (older && state.turns.length) params.set("before", state.turns[0].id);
  const data = await api("/conversation?" + params);
  if (session !== state.session) return;
  state.turns = older ? [...data.turns, ...state.turns] : data.turns;
  state.older = data.older;
  drawThread(!older);
  if (!older) {
    if (state.turns.length) inspectTurn(state.turns.at(-1), false);
    else
      $("trace-content").replaceChildren(
        el("p", "empty", "Send a message to inspect its tools, sources, and file changes."),
      );
  }
}
function sessions() {
  const list = [state.data.session, ...(state.data.sessions || [])];
  $("sessions").replaceChildren(
    ...[...new Set(list)].map(
      (id) =>
        new Option(
          (id === state.data.session ? "Active" : "Archived") + " · " + id.slice(0, 7),
          id,
          false,
          state.session === id,
        ),
    ),
  );
  const archived = state.session !== state.data.session;
  $("new-label").textContent = archived ? "Return to active session" : "New session";
  $("composer").inert = archived;
  $("composer").classList.toggle("archived", archived);
  updateMode();
}
async function refresh(initial = false) {
  const data = await api("/workspace");
  if (
    state.data &&
    (data.model !== state.data.model ||
      data.providerHost !== state.data.providerHost ||
      data.provider !== state.data.provider)
  )
    state.access = "";
  state.data = data;
  if (!state.session) state.session = state.data.session;
  $("connection").className = "connection ok";
  $("connection").textContent = "SDK online";
  $("file-count").textContent = state.data.files.length;
  tree();
  catalog();
  contextPanel();
  const chosen =
    state.data.files.find((f) => f.path === state.doc?.path) ||
    state.data.files.find((f) => f.path === "MEMORY.md") ||
    state.data.files[0];
  if (chosen && !state.editing) await openFile(chosen.path, 0, false);
  if (initial) {
    await loadTurns();
    choose(null, {}, false);
    if (state.turns.length) pane("trace");
  }
  sessions();
}
function localCommand(text) {
  const command = text.match(
    /^\/(remember|search|journal|prefer|hatırla|günlük|tercih|ara)\s+([\s\S]+)/i,
  );
  if (command) {
    const name = {
      remember: "add_memory_entry",
      search: "memory_search",
      journal: "append_daily_note",
      prefer: "upsert_user_directive",
      hatırla: "add_memory_entry",
      günlük: "append_daily_note",
      tercih: "upsert_user_directive",
      ara: "memory_search",
    }[command[1].toLocaleLowerCase("en")];
    return [name, command[2].trim()];
  }
  return [hasModel() ? "chat" : "memory_search", text];
}
function pendingCard(message, name) {
  const item = el("article", "turn pending");
  const from = el("div", "who");
  from.append(icon("user"), el("strong", "", "You"));
  item.append(from, el("div", "utterance", message));
  const body = el("div", "answer");
  const header = el("div", "who");
  header.append(icon("activity"), el("strong", "", name === "chat" ? "Assistant" : "SDK"));
  const steps = el("div", "live-steps"),
    text = el("p", "answer-text");
  body.append(header, steps, text);
  item.append(body);
  $("thread").append(item);
  $("thread").scrollTop = $("thread").scrollHeight;
  return (event) => {
    if (event.type === "text") text.append(document.createTextNode(event.text));
    if (event.type === "start")
      steps.append(
        el("div", "live-step", counted(event.context.length, "context file") + " ready"),
      );
    if (event.type === "tool_start")
      steps.append(el("div", "live-step", event.name + "() running…"));
    if (event.type === "tool_end")
      steps.append(el("div", "live-step", event.name + "() returned a result"));
    if (event.type === "live" && event.event.type === "sentence")
      text.append(document.createTextNode(event.event.text + " "));
    $("thread").scrollTop = $("thread").scrollHeight;
  };
}
async function run(name, args, msg) {
  if (!state.data || state.running || state.session !== state.data.session) return;
  if (spec(name)?.provider && !hasModel()) {
    providerDialog();
    return;
  }
  if (
    ["remove_memory_entry", "repair", "new_session", "unschedule"].includes(name) &&
    !confirm((spec(name)?.label || name) + " — run this operation?")
  )
    return;
  state.running = true;
  $("send").disabled = true;
  $("sessions").disabled = $("new-session").disabled = true;
  $("tool-picker").hidden = true;
  error();
  $("thread").querySelector(".welcome")?.remove();
  const update = pendingCard(msg, name);
  const turnKey = state.key;
  try {
    const headers = { "Content-Type": "application/json" };
    if (state.key && spec(name)?.provider) headers["X-Model-Key"] = state.key;
    const res = await fetch(prefix + "/conversation", {
      method: "POST",
      headers,
      body: JSON.stringify({ session: state.session, name, arguments: args, message: msg }),
    });
    if (!res.ok) throw Error("Request failed (" + res.status + ").");
    const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
    let buf = "",
      final;
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += value;
      let i;
      while ((i = buf.indexOf("\n")) >= 0) {
        const frame = JSON.parse(buf.slice(0, i));
        buf = buf.slice(i + 1);
        if (frame.type === "error") throw Error(frame.message);
        if (frame.type === "done") final = frame;
        else update(frame);
      }
    }
    if (!final) throw Error("Connection lost. Reload the conversation to check the turn.");
    if (final.turn.ok) $("utterance").value = "";
    if (name === "chat" && turnKey === state.key)
      state.access = final.turn.ok ? "Chat verified" : "";
    await refresh();
    const newId = final.session;
    state.session = newId;
    sessions();
    await loadTurns();
    inspectTurn(final.turn, false);
    pane("trace");
    if (name === "new_session")
      message("New session opened. Earlier conversations are in the session menu.");
  } catch (err) {
    error(err.message);
    await loadTurns().catch(() => {});
  } finally {
    state.running = false;
    $("send").disabled = false;
    $("sessions").disabled = $("new-session").disabled = false;
    if (!state.tool && state.session === state.data.session) $("utterance").focus();
  }
}
$("composer").onsubmit = (e) => {
  e.preventDefault();
  const text = $("utterance").value.trim(),
    t = state.tool;
  if (!t) {
    const [name, value] = localCommand(text);
    const args = name === "memory_search" ? { query: value, corpus: "memory" } : { text: value };
    if (name === "add_memory_entry") args.section = "Notes";
    run(name, args, text);
    return;
  }
  const args = {};
  for (const [key, value] of new FormData($("composer"))) {
    if (!(key in t.parameters.properties) || !String(value).trim()) continue;
    const type = t.parameters.properties[key].type;
    args[key] = ["number", "integer"].includes(type) ? Number(value) : value;
  }
  const main = mainParam(t);
  run(t.name, args, t.label + (main && args[main] ? " · " + args[main] : ""));
};
let lookup = 0;
let checkedKey = null;
function resetLookup() {
  lookup++;
  checkedKey = null;
  $("check-provider").disabled = false;
  $("provider-result").textContent = "";
}
function providerDialog() {
  if (!state.data) return;
  resetLookup();
  $("page-key").value = "";
  $("provider-info").textContent =
    state.data.model +
    " on " +
    state.data.providerHost +
    ". " +
    (state.key
      ? "Using a key from this tab."
      : state.data.provider
        ? "Using the server key."
        : "No key is configured.");
  $("clear-provider").disabled = !state.key;
  $("provider-dialog").showModal();
}
$("page-key").oninput = resetLookup;
$("check-provider").onclick = async () => {
  const key = $("page-key").value.trim() || state.key;
  const result = $("provider-result");
  if (!key && !state.data.provider) {
    result.textContent = "Enter a tab key or set OPENAI_API_KEY on the server.";
    return;
  }
  const id = ++lookup;
  $("check-provider").disabled = true;
  result.textContent = "Checking model access…";
  try {
    const res = await fetch(prefix + "/model/check", {
      method: "POST",
      headers: key ? { "X-Model-Key": key } : {},
      cache: "no-store",
    });
    const data = await res.json();
    if (id !== lookup) return;
    if (!res.ok) throw Error(data.detail || "Model access could not be verified.");
    checkedKey = key;
    result.textContent = "Model accessible · " + data.model;
    if (key === state.key && state.access !== "Chat verified") state.access = "Model accessible";
  } catch (err) {
    if (id !== lookup) return;
    checkedKey = null;
    if (key === state.key) state.access = "";
    result.textContent = err.message;
  } finally {
    if (id === lookup) {
      $("check-provider").disabled = false;
      updateMode();
    }
  }
};
$("provider-form").onsubmit = (e) => {
  e.preventDefault();
  const key = $("page-key").value.trim() || state.key;
  if (key !== state.key) state.access = "";
  if (checkedKey === key && !state.access) state.access = "Model accessible";
  state.key = key;
  $("provider-dialog").close();
  updateMode();
};
$("clear-provider").onclick = () => {
  state.key = "";
  state.access = "";
  $("provider-dialog").close();
  updateMode();
};
$("close-provider").onclick = () => $("provider-dialog").close();
$("provider-dialog").addEventListener("close", () => {
  $("page-key").value = "";
  resetLookup();
});
$("model").onclick = $("provider-status").onclick = providerDialog;
function closeFiles() {
  $("sidebar").classList.remove("mobile-open");
  $("open-files").setAttribute("aria-expanded", "false");
}
$("open-files").onclick = () => {
  $("sidebar").classList.add("mobile-open");
  $("open-files").setAttribute("aria-expanded", "true");
  $("close-files").focus();
};
$("close-files").onclick = () => {
  closeFiles();
  $("open-files").focus();
};
$("go-chat").onclick = () => {
  closeFiles();
  $("tool-picker").hidden = true;
  choose(null);
};
$("pick").onclick = () => openPicker();
$("go-tools").onclick = () => openPicker();
$("close-picker").onclick = () => {
  $("tool-picker").hidden = true;
  $("utterance").focus();
};
$("tool-filter").oninput = filterTools;
$("preview-prompt").onclick = () => run("prompt", {}, "Show the model context.");
$("new-session").onclick = async () => {
  if (state.session !== state.data.session) {
    state.session = state.data.session;
    sessions();
    await loadTurns();
    return;
  }
  run("new_session", {}, "Start a new session.");
};
$("inspect-btn").onclick = () => pane(state.pane, true);
$("sessions").onchange = async () => {
  state.session = $("sessions").value;
  sessions();
  await loadTurns();
  pane(state.turns.length ? "trace" : "context");
};
$("book").onchange = () => {
  if (state.running || !mayDiscard()) {
    $("book").value = book;
    return;
  }
  location.assign("?" + new URLSearchParams({ book: $("book").value }));
};
$("filter").oninput = () => {
  if (state.data) tree();
};
$("save").onclick = async () => {
  const doc = state.doc;
  $("save").disabled = true;
  try {
    state.doc = await api("/file", "PUT", {
      path: doc.path,
      revision: doc.revision,
      content: $("editor").value,
    });
    edit(false);
    await refresh();
    await loadTurns();
    message("File saved and index refreshed.");
  } catch (err) {
    error(err.message);
    message(err.message);
  } finally {
    $("save").disabled = false;
  }
};
$("edit").onclick = () => edit(true);
$("cancel").onclick = () => {
  edit(false);
  openFile(state.doc.path, 0, false);
};
$("close-inspector").onclick = () => $("inspector").classList.remove("mobile-open");
document.querySelectorAll("[data-pane]").forEach((b) => (b.onclick = () => pane(b.dataset.pane)));
$("utterance").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
    e.preventDefault();
    $("composer").requestSubmit();
  }
  if (e.key === "Escape") choose(null);
});
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") {
    if ($("sidebar").classList.contains("mobile-open")) $("close-files").click();
    $("tool-picker").hidden = true;
    $("inspector").classList.remove("mobile-open");
  }
  if (e.key === "/" && !["TEXTAREA", "INPUT", "SELECT"].includes(document.activeElement.tagName)) {
    e.preventDefault();
    openPicker();
  }
});
window.addEventListener("beforeunload", (e) => {
  if (state.editing && $("editor").value !== state.doc.content) {
    e.preventDefault();
    e.returnValue = "";
  }
});
refresh(true).catch((err) => {
  error(err.message);
  $("connection").textContent = "SDK offline";
});
