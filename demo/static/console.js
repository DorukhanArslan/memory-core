import { icon } from "./icons.js";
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
  older: false,
};
const fieldLabels = {
  query: "Aranacak ifade",
  path: "Dosya yolu",
  from: "Başlangıç satırı",
  lines: "Satır sayısı",
  corpus: "Arama kapsamı",
  minScore: "En düşük puan",
  maxResults: "Sonuç sınırı",
  section: "Bölüm başlığı",
  text: "Metin",
  old: "Mevcut not",
  new: "Yeni not",
  entry: "Silinecek not",
  supersede: "Önceki tercih",
  date: "Tarih",
  kind: "Oturum türü",
  role: "Konuşan",
  phase: "Pekiştirme aşaması",
  reply: "Deneme yanıtı",
  job_id: "Görev kimliği",
  minutes: "Aralık (dakika)",
  tool: "Oturum aracı",
  session_id: "Oturum kimliği (boşsa güncel oturum)",
  subject: "Konu kimliği",
  transcript: "Konuşma metni",
};
const fieldDefaults = { section: "Notlarım", path: "MEMORY.md", subject: "proje", corpus: "memory" };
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
        : "İstek tamamlanamadı (" + response.status + ").",
    );
  return payload;
}
function size(bytes) {
  return bytes < 1024
    ? bytes + " B"
    : (bytes / 1024).toLocaleString("tr", { maximumFractionDigits: 1 }) + " KB";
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
  const filter = $("filter").value.toLocaleLowerCase("tr");
  const expanded = new Set([...$("tree").querySelectorAll("details[open]")].map((d) => d.dataset.path));
  const root = { dirs: new Map(), files: [] };
  for (const file of state.data.files.filter((f) => f.path.toLocaleLowerCase("tr").includes(filter))) {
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
    root.dirs.size || root.files.length ? fill(root, "") : el("p", "empty", "Dosya bulunamadı."),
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
      meta.injected && el("span", "tag ctx", "Model bağlamı"),
      meta.source && el("span", "tag src", "Arama kaynağı"),
      !meta.source && !meta.injected && el("span", "tag", "Yalnızca dosya"),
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
      const next = button("text-btn", "Sonraki satırlar", () => {
        next.remove();
        more();
      });
      $("source").append(next);
    }
  }
  more();
  if (!lines.length) $("source").append(el("p", "empty", "Bu dosya boş."));
  $("file-foot").replaceChildren(
    el("span", "", lines.length + " satır"),
    el("span", "", size(meta.size)),
  );
  $("file-info").textContent = meta.injected
    ? "Bu dosyanın içeriği ana oturumun model bağlamına girer."
    : meta.source
      ? "SDK bu dosyayı arama için tarar."
      : "Bu Markdown dosyasını gezginden okuyup düzenleyebilirsin.";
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
    confirm("Kaydedilmemiş dosya değişiklikleri bırakılsın mı?")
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
    if (reveal) pane("file", true);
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
  memory_search: "Bir kelime veya soru yaz…",
  add_memory_entry: "Hatırlanacak bilgiyi yaz…",
  append_daily_note: "Günlüğe eklemek istediğin bilgiyi yaz…",
  chat: "Bir şey sor veya hatırlamasını iste…",
  upsert_user_directive: "Asistanın hatırlayacağı tercihi yaz…",
};
const timeLabel = (at) => new Date(at).toLocaleTimeString("tr", { hour: "2-digit", minute: "2-digit" });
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
    el("span", "", d.files.length + " Markdown dosyası"),
    el("span", "", d.chunks + " dizin parçası"),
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
  if (state.running || state.session !== state.data?.session) return;
  state.group = group;
  $("tool-picker").hidden = false;
  $("tool-filter").value = "";
  filterTools();
  $("tool-filter").focus();
}
function filterTools() {
  const groups = [["", "Tümü"], ...Object.entries(state.data.groups)];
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
  const q = $("tool-filter").value.toLocaleLowerCase("tr");
  const list = state.data.tools.filter(
    (t) =>
      (!state.group || t.group === state.group) &&
      (t.label + " " + t.name).toLocaleLowerCase("tr").includes(q),
  );
  $("tool-list").replaceChildren(
    ...list.map((t) => {
      const b = button("tool-option", "", () => choose(t.name));
      b.append(icon(groupIcons[t.group]), el("span", "", t.label), el("code", "", t.method));
      return b;
    }),
  );
  if (!list.length) $("tool-list").append(el("p", "empty", "Eşleşen araç yok."));
}
const primaryKeys = ["text", "query", "transcript", "entry", "new", "reply", "path", "job_id"];
function mainParam(t) {
  return primaryKeys.find((k) => k in t.parameters.properties);
}
function choose(name, values = {}) {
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
    clear.title = "Normal sohbete dön";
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
        $("extra-fields").append(block("Seçenekler", advanced));
      }
      advanced.append(label);
    }
  }
  field.hidden = Boolean(t && !main);
  field.required = !t || Boolean(main && (t.parameters.required || []).includes(main));
  field.value = values[main] ?? (main === "path" && t?.name !== "create_document" ? "MEMORY.md" : "");
  field.placeholder = t
    ? guidance[t.name] || fieldLabels[main] || "İşleme bir değer gir…"
    : hasModel()
      ? guidance.chat
      : "Bir bilgi ara veya /hatırla ile not bırak…";
  field.name = main || "message";
  $("send").firstChild.textContent = "Gönder ";
  updateMode();
  if (!field.hidden) field.focus();
}
function updateMode() {
  const model = hasModel();
  if (!state.tool)
    $("utterance").placeholder = model ? guidance.chat : "Bir bilgi ara veya /hatırla ile not bırak…";
  $("model").querySelector("span").textContent = model ? state.data.model : "Model bağla";
  $("mode-note").textContent =
    state.session !== state.data.session
      ? "Arşivlenmiş oturum"
      : state.tool
        ? "Seçtiğin araç konuşma içinde çalışır."
        : model
          ? "Model, bu çalışma alanının bellek araçlarını kullanabilir."
          : "Yerel mod · Sözcük araması ve /hatırla, /günlük, /tercih komutları";
}
function contextIntro() {
  const card = el("div", "welcome");
  const sign = el("span", "welcome-icon");
  sign.append(icon("chat"));
  const text = el("div");
  text.append(
    el("h2", "", "İlk mesajını gönder"),
    el(
      "p",
      "",
      hasModel()
        ? "Bir bilgi hatırlat, ardından ne hatırladığını sor."
        : "Bir not bırakıp aynı konuşmada kaynağıyla geri çağırabilirsin.",
    ),
  );
  card.append(sign, text);
  const suggestions = el("div", "examples");
  const presets = [
    ["plus", "Bir bilgi hatırlat", "Toplantımız perşembe günü.", "add_memory_entry"],
    ["search", "Hatırladığını sor", "Toplantı", "memory_search"],
    ["book", "Günlüğe yaz", "Bugün proje planını tamamladık.", "append_daily_note"],
  ];
  for (const [ic, label, value, name] of presets) {
    const b = button("example", "", () => {
      choose(hasModel() ? null : name);
      $("utterance").value = hasModel()
        ? {
            add_memory_entry: value + " Bunu hatırla.",
            memory_search: "Toplantımız ne zamandı?",
            append_daily_note: "Günlüğe ekle: " + value,
          }[name]
        : value;
      $("utterance").focus();
    });
    b.append(icon(ic), el("span", "", label), icon("next"));
    suggestions.append(b);
  }
  card.append(suggestions);
  return card;
}
function resultSources(result) {
  return Array.isArray(result?.results) ? result.results : [];
}
function diffBody(change) {
  if (change.diff === undefined) return el("p", "hint", "Bu dosya için satır farkı kaydedilemedi.");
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
  if (change.partial) pre.append(el("span", "range", "… devamı dosyada"));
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
      "SDK işlem için sonuç üretemedi."
    );
  if (turn.name === "chat") return r.reply || "Tur tamamlandı.";
  if (Array.isArray(r.results))
    return r.results.length
      ? r.results.length + " eşleşen kaynak bulundu."
      : "Bu ifadeyle eşleşen kaynak bulunamadı.";
  if (turn.name === "new_session") return "Konuşma arşivlendi ve yeni bir oturum açıldı.";
  if (r.text) return r.text;
  if (turn.name === "prompt") return "Modelin alacağı sistem istemi hazır.";
  if (turn.name === "stream")
    return (
      (r.events || [])
        .filter((e) => e.type === "sentence")
        .map((e) => e.text)
        .join(" ") || "Canlı tur tamamlandı."
    );
  if (turn.name === "manual_turn") return "Oturum aracı çalıştı. Dizin durumu: " + r.index + ".";
  const titles = {
    add_memory_entry: "Not kalıcı belleğe kaydedildi.",
    append_daily_note: "Not günlüğe eklendi.",
    replace_memory_entry: "Not güncellendi.",
    remove_memory_entry: "Not kaldırıldı.",
    upsert_user_directive: "Tercih kaydedildi.",
    subject_note: "Konuya ait not kaydedildi.",
    create_document: "Markdown dosyası oluşturuldu.",
    reindex: "Arama dizini yenilendi.",
    edit_document: "Dosya kaydedildi ve dizin yenilendi.",
    history: "Kaydedilmiş konuşma geri açıldı.",
    flush: "Günlük aktarımı tamamlandı.",
  };
  return titles[turn.name] || (spec(turn.name)?.label || turn.name) + " tamamlandı.";
}
function inspectTurn(turn, reveal = true) {
  state.selected = turn;
  const box = $("trace-content");
  box.replaceChildren();
  const head = el("div", "ins-title");
  head.append(el("h2", "", "Tur ayrıntısı"), el("span", "tag", timeLabel(turn.at)));
  box.append(head);
  box.append(el("p", "trace-summary", summary(turn)));
  const facts = el("div", "index-facts");
  facts.append(
    el("span", "", turn.ms + " ms"),
    el("span", "", (turn.changes || []).length + " dosya değişti"),
  );
  box.append(facts);
  const calls =
    turn.name === "chat"
      ? turn.calls || []
      : [{ name: turn.name, arguments: turn.arguments, result: turn.result }];
  for (const c of calls) {
    const detail = el("div");
    detail.append(el("b", "", "Girdi"), json(c.arguments), el("b", "", "Çıktı"), json(c.result));
    box.append(block(c.name + "()", detail));
  }
  for (const c of turn.changes || []) {
    if (c.action !== "deleted") box.append(link(c.path));
    box.append(block("Satır farkı · " + c.path, diffBody(c), true));
  }
  if (turn.prompt)
    box.append(block("Bu turda modele gönderilen istem", el("pre", "json-output", turn.prompt)));
  if (turn.context?.length) {
    const group = el("div");
    for (const f of turn.context) group.append(link(f));
    box.append(block("Tur başındaki bağlam dosyaları", group));
  }
  if (reveal) pane("trace", true);
}
function turnCard(turn) {
  const card = el("article", "turn");
  const from = el("div", "who");
  from.append(icon("user"), el("strong", "", "Sen"), el("time", "", timeLabel(turn.at)));
  card.append(from, el("div", "utterance", turn.message));
  const body = el("div", "answer");
  const author = el("div", "who");
  author.append(
    icon(turn.name === "chat" ? "chat" : "terminal"),
    el("strong", "", turn.name === "chat" ? "Asistan" : "SDK"),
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
        link(c.result.path, c.arguments.from || 1, (c.arguments.from || 1) + (c.result.lines || 1) - 1),
      );
  }
  if (turn.name !== "chat" && turn.result !== undefined)
    body.append(block(turn.name + "() · SDK yanıtı", json(turn.result)));
  for (const c of turn.changes || []) {
    const row = el("div", "changed-doc");
    row.append(
      el(
        "span",
        "change-type",
        c.action === "created" ? "Oluştu" : c.action === "deleted" ? "Silindi" : "Yazıldı",
      ),
    );
    row.append(c.action === "deleted" ? el("code", "", c.path) : link(c.path));
    body.append(row, block("Satır farkını gör", diffBody(c)));
  }
  const inspect = button("text-btn trace-link", "", () => inspectTurn(turn));
  inspect.append(icon("activity"), document.createTextNode("Turu incele"));
  body.append(inspect);
  card.append(body);
  return card;
}
function drawThread(bottom = true) {
  const box = $("thread");
  box.replaceChildren();
  if (state.older) {
    box.append(button("text-btn", "Önceki mesajları yükle", () => loadTurns(true)));
  }
  if (!state.turns.length)
    box.append(
      state.session === state.data.session
        ? contextIntro()
        : el("p", "empty", "Bu oturum için konsolda kayıtlı tur yok."),
    );
  for (const turn of state.turns) box.append(turnCard(turn));
  if (bottom) box.scrollTop = box.scrollHeight;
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
        el(
          "p",
          "empty",
          "Mesaj gönderdiğinde bu turda kullanılan araçlar ve dosya değişiklikleri burada görünür.",
        ),
      );
  }
}
function sessions() {
  const list = [state.data.session, ...(state.data.sessions || [])];
  $("sessions").replaceChildren(
    ...[...new Set(list)].map(
      (id) =>
        new Option(
          (id === state.data.session ? "Etkin" : "Arşiv") + " · " + id.slice(0, 7),
          id,
          false,
          state.session === id,
        ),
    ),
  );
  const archived = state.session !== state.data.session;
  $("new-label").textContent = archived ? "Etkin oturuma dön" : "Yeni";
  $("composer").inert = archived;
  $("composer").classList.toggle("archived", archived);
  updateMode();
}
async function refresh(initial = false) {
  state.data = await api("/workspace");
  if (!state.session) state.session = state.data.session;
  $("connection").className = "connection ok";
  $("connection").textContent = "Yerel bağlantı";
  $("file-count").textContent = state.data.files.length;
  tree();
  catalog();
  contextPanel();
  sessions();
  const chosen =
    state.data.files.find((f) => f.path === state.doc?.path) ||
    state.data.files.find((f) => f.path === "MEMORY.md") ||
    state.data.files[0];
  if (chosen && !state.editing) await openFile(chosen.path, 0, false);
  if (initial) {
    choose(null);
    await loadTurns();
    if (state.turns.length) pane("trace");
  }
}
function localCommand(text) {
  const command = text.match(/^\/(hatırla|günlük|tercih|ara)\s+([\s\S]+)/i);
  if (command) {
    const name = {
      hatırla: "add_memory_entry",
      günlük: "append_daily_note",
      tercih: "upsert_user_directive",
      ara: "memory_search",
    }[command[1].toLocaleLowerCase("tr")];
    return [name, command[2].trim()];
  }
  return [hasModel() ? "chat" : "memory_search", text];
}
function pendingCard(message, name) {
  const item = el("article", "turn pending");
  const from = el("div", "who");
  from.append(icon("user"), el("strong", "", "Sen"));
  item.append(from, el("div", "utterance", message));
  const body = el("div", "answer");
  const header = el("div", "who");
  header.append(icon("activity"), el("strong", "", name === "chat" ? "Asistan" : "SDK"));
  const steps = el("div", "live-steps"),
    text = el("p", "answer-text");
  body.append(header, steps, text);
  item.append(body);
  $("thread").append(item);
  $("thread").scrollTop = $("thread").scrollHeight;
  return (event) => {
    if (event.type === "text") text.append(document.createTextNode(event.text));
    if (event.type === "start")
      steps.append(el("div", "live-step", event.context.length + " bağlam dosyası hazır"));
    if (event.type === "tool_start") steps.append(el("div", "live-step", event.name + "() çalışıyor…"));
    if (event.type === "tool_end")
      steps.append(el("div", "live-step", event.name + "() sonuç döndürdü"));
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
    !confirm((spec(name)?.label || name) + " işlemi uygulansın mı?")
  )
    return;
  state.running = true;
  $("send").disabled = true;
  $("sessions").disabled = $("new-session").disabled = true;
  $("tool-picker").hidden = true;
  error();
  $("thread").querySelector(".welcome")?.remove();
  const update = pendingCard(msg, name);
  try {
    const headers = { "Content-Type": "application/json" };
    if (state.key && spec(name)?.provider) headers["X-Model-Key"] = state.key;
    const res = await fetch(prefix + "/conversation", {
      method: "POST",
      headers,
      body: JSON.stringify({ session: state.session, name, arguments: args, message: msg }),
    });
    if (!res.ok) throw Error("İstek başarısız (" + res.status + ").");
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
    if (!final) throw Error("Bağlantı kesildi. Konuşmayı yenileyerek tur kaydını kontrol et.");
    if (final.turn.ok) $("utterance").value = "";
    await refresh();
    const newId = final.session;
    state.session = newId;
    sessions();
    await loadTurns();
    inspectTurn(final.turn, false);
    pane("trace");
    if (name === "new_session")
      message("Yeni oturum açıldı. Önceki konuşmaya oturum listesinden ulaşabilirsin.");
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
    if (name === "add_memory_entry") args.section = "Notlarım";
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
function providerDialog() {
  const dialog = $("provider-dialog");
  $("page-key").value = "";
  $("provider-info").textContent =
    state.data.model +
    " · " +
    state.data.providerHost +
    ". Anahtar bu sekmenin belleğinde tutulur ve yalnızca seçtiğin model işlemlerinde kullanılır.";
  dialog.showModal();
  $("page-key").focus();
}
$("provider-form").onsubmit = (e) => {
  e.preventDefault();
  if ($("page-key").value.trim()) state.key = $("page-key").value.trim();
  $("page-key").value = "";
  $("provider-dialog").close();
  updateMode();
  if (!state.turns.length) drawThread();
};
$("clear-provider").onclick = () => {
  state.key = "";
  $("page-key").value = "";
  $("provider-dialog").close();
  updateMode();
};
$("close-provider").onclick = () => $("provider-dialog").close();
$("provider-dialog").addEventListener("close", () => {
  $("page-key").value = "";
});
$("model").onclick = providerDialog;
$("go-chat").onclick = () => {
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
$("preview-prompt").onclick = () => run("prompt", {}, "Model bağlamını göster.");
$("new-session").onclick = async () => {
  if (state.session !== state.data.session) {
    state.session = state.data.session;
    sessions();
    await loadTurns();
    return;
  }
  run("new_session", {}, "Yeni oturum aç.");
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
    message("Dosya kaydedildi ve dizin yenilendi.");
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
  $("connection").textContent = "Bağlantı kurulamadı";
});
