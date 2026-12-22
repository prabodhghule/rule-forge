(() => {
  "use strict";
  const cfg = Object.assign({ owner: "", repo: "", siteTitle: "Rule Forge" }, window.RULE_FORGE || {});
  if (!cfg.owner && location.hostname.endsWith(".github.io")) {
    cfg.owner = location.hostname.split(".")[0];
    cfg.repo = cfg.repo || location.pathname.split("/").filter(Boolean)[0] || location.hostname;
  }
  const repoUrl = cfg.owner && cfg.repo ? `https://github.com/${cfg.owner}/${cfg.repo}` : "";
  const $ = (s, el = document) => el.querySelector(s);
  const el = (tag, text, cls) => { const n = document.createElement(tag); if (text != null) n.textContent = text; if (cls) n.className = cls; return n; };
  const link = (text, href) => { const a = el("a", text); a.href = href; a.target = "_blank"; a.rel = "noopener"; return a; };
  $("#site-title").textContent = cfg.siteTitle;
  if (repoUrl) $("#repo-link").href = repoUrl; else $("#repo-link").hidden = true;

  const MAX_ROWS = 200, MAX_FILE = 5e6, MAX_URL = 7500, MAX_BODY = 63000; // GitHub's limit is 65,536

  // ---------- Reading the file (nothing leaves the browser here) ----------
  // Column headings are matched loosely so small wording changes in the sample still work.
  const COLUMNS = [
    ["name", /^(rule|use ?case|detection|alert)?\s*(name|title)\b|^(use ?case|rule)s?$/i],
    ["detect", /detect|description|requirement|objective/i],
    ["source", /source|dataset|log/i],
    ["logic", /logic|condition|threshold/i],
    ["mitre", /mitre|att&?ck|technique/i],
    ["severity", /severity|priority/i],
  ];

  function readCsv(text) {
    text = text.replace(/^\uFEFF/, "");
    const first = text.split("\n", 1)[0];
    const sep = [",", ";", "\t"].sort((a, b) => first.split(b).length - first.split(a).length)[0];
    const rows = []; let row = [], cell = "", quoted = false;
    for (let i = 0; i < text.length; i++) {
      const c = text[i];
      if (quoted) { if (c === '"') { if (text[i + 1] === '"') { cell += '"'; i++; } else quoted = false; } else cell += c; }
      else if (c === '"' && !cell) quoted = true;
      else if (c === sep) { row.push(cell); cell = ""; }
      else if (c === "\n" || c === "\r") { if (c === "\r" && text[i + 1] === "\n") i++; row.push(cell); rows.push(row); row = []; cell = ""; }
      else cell += c;
    }
    row.push(cell); rows.push(row);
    return rows;
  }

  function readXlsx(bytes) {
    let files;
    let total = 0;
    try {
      files = fflate.unzipSync(bytes, { filter: (f) => {
        if (!/^xl\/(workbook\.xml|_rels\/workbook\.xml\.rels|sharedStrings\.xml|worksheets\/[^/]+\.xml)$/.test(f.name)) return false;
        total += f.originalSize;
        if (total > 60e6) throw new Error("too big");
        return true;
      } });
    } catch { throw new Error("This file can't be read. Save it as .xlsx or .csv without a password, then upload it again."); }
    const xml = (name) => files[name] && new DOMParser().parseFromString(fflate.strFromU8(files[name]), "application/xml");
    const tags = (node, name) => (node ? [...node.getElementsByTagNameNS("*", name)] : []);
    const textOf = (node) => tags(node, "t").filter((t) => t.parentNode.localName !== "rPh").map((t) => t.textContent).join("");
    const shared = tags(xml("xl/sharedStrings.xml"), "si").map(textOf);
    const rels = Object.fromEntries(tags(xml("xl/_rels/workbook.xml.rels"), "Relationship").map((r) => [r.getAttribute("Id"), r.getAttribute("Target")]));
    const sheets = tags(xml("xl/workbook.xml"), "sheet").map((s) => {
      const id = [...s.attributes].find((a) => a.localName === "id");
      return "xl/" + (rels[id && id.value] || "").replace(/^\/?(xl\/)?/, "");
    }).filter((p) => files[p]);
    const readSheet = (path) => tags(xml(path), "row").map((r) => {
      const out = [];
      tags(r, "c").forEach((c, i) => {
        const letters = (c.getAttribute("r") || "").replace(/\d+/g, "");
        const col = letters ? [...letters].reduce((n, ch) => n * 26 + ch.charCodeAt(0) - 64, 0) - 1 : i;
        const type = c.getAttribute("t"), v = tags(c, "v")[0];
        out[col] = type === "inlineStr" ? textOf(c) : v ? (type === "s" ? shared[+v.textContent] || "" : v.textContent) : "";
      });
      return Array.from(out, (x) => x || "");
    });
    // Use the first sheet that has the expected headings.
    const all = sheets.map(readSheet);
    return all.find((rows) => findHeader(rows)) || all[0] || [];
  }

  function findHeader(rows) {
    for (let i = 0; i < Math.min(rows.length, 15); i++) {
      const map = {}, used = new Set();
      for (const [key, re] of COLUMNS) {
        const c = rows[i].findIndex((h, j) => !used.has(j) && re.test(String(h).trim()));
        if (c >= 0) { map[key] = c; used.add(c); }
      }
      if (map.name !== undefined && map.detect !== undefined) return { row: i, map };
    }
    return null;
  }

  // ---------- Masking (same kinds of data as scripts/redact.py) ----------
  const TLDS = "com|in|net|org|io|co|ai|gov|edu|mil|cloud|app|dev|biz|info|us|uk|eu|au|sg|ae|de|fr|jp|local|internal|corp|lan|intra|xyz|site|online|tech|bank|insurance|finance";
  const MASKS = [
    [/\b(?!HK|AUTHORITY\\|BUILTIN\\)[A-Z][A-Z0-9-]{1,14}\\+[A-Za-z][\w.$-]{2,}/g, "[USER]"],  // DOMAIN\user
    [/\b[A-Z][A-Z-]{4,}\d{1,4}\b/g, "[SERVER]"],                                             // e.g. MUMSRVDC01
    [/\b(?:https?|ftp):\/\/[^\s"'<>)\]]+/gi, "[URL]"],
    [/\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b/g, "[EMAIL]"],
    [/\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b/gi, "[ID]"],
    [/(?<![\w:])(?:[0-9a-f]{1,4}:){3,7}(?::?[0-9a-f]{1,4})+(?![\w:])/gi, "[IP]"],
    [/(?<![/\w.])(?:25[0-5]|2[0-4]\d|1?\d?\d)(?:\.(?:25[0-5]|2[0-4]\d|1?\d?\d)){3}(?:\/\d{1,2})?\b/g, "[IP]"],
    [new RegExp(`\\b(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\\.)+(?:${TLDS})\\b`, "gi"), "[HOST]"],
    [/\b(?:\d{4}[ -]){2,3}\d{4}\b/g, "[NUMBER]"],
    [/\b[A-Z]{5}\d{4}[A-Z]\b/g, "[ID]"],
    [/(?<![\w.])\+\d{1,3}[ -]?\d{4,5}[ -]?\d{4,6}\b|\b[6-9]\d{9}\b/g, "[PHONE]"],
    [/((?:password|passwd|pwd|secret|api[_-]?key|token)\s*[:=]\s*)\S+/gi, "$1[SECRET]"],
  ];
  function mask(text, terms) {
    let n = 0;
    for (const [re, to] of MASKS) text = text.replace(re, (...a) => { n++; return to.replace("$1", typeof a[1] === "string" ? a[1] : ""); });
    for (const t of terms) text = text.replace(new RegExp(t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), "gi"), () => { n++; return "[CLIENT]"; });
    return [text, n];
  }

  // SIEM exports (QRadar) repeat the same phrases in every rule. Shortening them keeps the meaning and saves space.
  function shorten(logic, name) {
    let s = logic.replace(/^apply .{0,200}? on (?:events|flows|events or flows|offenses)(?: which are detected by the \w+ system)?\s*/i, "");
    if (s === logic && name && logic.toLowerCase().startsWith(name.toLowerCase())) s = logic.slice(name.length);
    return s.replace(/\band when (?:an?|the) (?:event|flow)(?:\(s\))? match(?:es)? any of the following /gi, "; matches ")
      .replace(/\band (not )?when /gi, (_, not) => (not ? "; not " : "; ")).replace(/ is one of the following /gi, " = ")
      .replace(/ - AlphaNumeric(?: \(Ignore Case\))?/gi, "").replace(/\bBB:/g, "").replace(/^[;\s]+/, "").replace(/\s+/g, " ").trim();
  }
  const PLACEHOLDER = /^(?:to be .*|tbd|n\/?a|none|unknown|not sure|[-?.]+)$/i;

  // A word that ends many rule names after a dash ("Malware found - Acme") is often a client name.
  function repeatedEnding() {
    const count = {};
    ready.forEach((r) => { const m = r.name.match(/[-–]\s*([A-Za-z][\w ]{2,30})$/); if (m) { const k = m[1].trim(); count[k] = (count[k] || 0) + 1; } });
    const [word, n] = Object.entries(count).sort((a, b) => b[1] - a[1])[0] || [];
    return n >= 3 ? [word, n] : null;
  }

  // ---------- Preview ----------
  let raw = [], fileName = "", ready = [];
  const fail = (msg) => { $("#error").textContent = msg; $("#error").hidden = false; $("#preview").hidden = true; ready = []; };

  $("#file").addEventListener("change", async (e) => {
    const file = e.target.files[0];
    $("#error").hidden = true; $("#preview").hidden = true; $("#paste-help").hidden = true;
    raw = []; ready = [];
    if (!file) return;
    if (file.size > MAX_FILE) return fail("This file is larger than 5 MB. Keep only the rule list in it.");
    fileName = file.name;
    try {
      const rows = /\.csv$/i.test(file.name) ? readCsv(await file.text())
        : /\.xlsx$/i.test(file.name) ? readXlsx(new Uint8Array(await file.arrayBuffer())) : null;
      if (!rows) return fail("Upload an .xlsx or .csv file. If yours is .xls, save it as .xlsx in Excel first.");
      const head = findHeader(rows);
      if (!head) return fail('The headings weren\'t found. Keep the "Rule name" and "What should it detect" columns from the sample file.');
      raw = rows.slice(head.row + 1).map((r) => {
        const o = {};
        for (const [key] of COLUMNS) o[key] = head.map[key] === undefined ? "" : String(r[head.map[key]] || "").replace(/\s+/g, " ").replace(/\|/g, "/").replace(/`/g, "'").trim();
        for (const k of ["source", "logic", "mitre", "severity"]) if (PLACEHOLDER.test(o[k])) o[k] = "";
        o.logic = shorten(o.logic, o.name);
        return o;
      }).filter((o) => o.name || o.detect);
    } catch (err) { return fail(err.message); }
    if (!raw.length) return fail("No rules were found under the headings. Fill in at least one row.");
    if (raw.length > MAX_ROWS) return fail(`This file has ${raw.length} rules. The limit is ${MAX_ROWS} per check, so split it into smaller files.`);
    $("#check-title").value = mask(fileName.replace(/\.(xlsx|csv)$/i, "").replace(/[_-]+/g, " ").trim(), terms())[0];
    preview();
  });
  const terms = () => $("#terms").value.split(",").map((t) => t.trim()).filter((t) => t.length > 1).sort((a, b) => b.length - a.length);
  $("#terms").addEventListener("input", () => { if (raw.length) preview(); });

  function preview() {
    const t = terms(); let masked = 0;
    ready = raw.map((r) => Object.fromEntries(Object.entries(r).map(([k, v]) => { const [text, n] = mask(v, t); masked += n; return [k, text.slice(0, k === "logic" ? 600 : 300)]; })));
    // Fit the list into one GitHub issue by trimming only the longest logic texts.
    let cut = 600;
    while (cut > 0 && listText().length > MAX_BODY) { cut -= 20; ready.forEach((r) => { if (r.logic.length > cut) r.logic = r.logic.slice(0, cut); }); }
    const trimmed = cut < 600 ? ready.filter((r) => r.logic.length === cut).length : 0;
    const ending = repeatedEnding();
    $("#name-warning").hidden = !ending;
    if (ending) $("#name-warning").textContent = `“${ending[0]}” is at the end of ${ending[1]} rule names. If it is a client, add it to “Client names to remove”.`;
    const thin = ready.filter((r) => !r.name || !r.detect).length;
    $("#preview-title").textContent = `${ready.length} rule${ready.length === 1 ? "" : "s"} found`;
    $("#preview-note").textContent = [
      masked ? `${masked} sensitive value${masked === 1 ? " was" : "s were"} replaced.` : "",
      thin ? `${thin} row${thin === 1 ? " has" : "s have"} no name or description, so the match will be less accurate.` : "",
      trimmed ? `Long logic in ${trimmed} rule${trimmed === 1 ? " was" : "s was"} shortened to fit GitHub's limit.` : "",
    ].filter(Boolean).join(" ");
    const body = $("#preview-rows"); body.replaceChildren();
    ready.forEach((r, i) => { const tr = el("tr"); [i + 1, r.name, r.detect, r.source].forEach((v) => tr.appendChild(el("td", String(v)))); body.appendChild(tr); });
    $("#submit-hint").textContent = issueUrl(true).length <= MAX_URL ? "Opens a filled-in GitHub issue. Press Create there." : "Long list: it is copied for you, and you paste it into the GitHub issue.";
    $("#preview").hidden = false;
  }

  // ---------- Submit ----------
  const listText = () => ready.map((r, i) => [i + 1, r.name, r.detect, r.source, r.logic, r.mitre, r.severity].join(" | ")).join("\n");
  function issueUrl(withRules) {
    const title = mask($("#check-title").value.trim() || "Rule list", terms())[0];
    const p = new URLSearchParams({ template: "coverage-check.yml", title: `[Check] ${title}` });
    if (withRules) p.set("rules", listText());
    return `${repoUrl}/issues/new?${p}`;
  }
  function copy(text) {
    const ta = el("textarea"); ta.value = text; ta.style.position = "fixed"; ta.style.opacity = "0";
    document.body.appendChild(ta); ta.select();
    let ok = false; try { ok = document.execCommand("copy"); } catch { /* not allowed */ }
    ta.remove(); return ok;
  }
  $("#submit").addEventListener("click", () => {
    if (!ready.length) return;
    if (!repoUrl) return fail("Repository not configured. Set owner and repo in docs/config.js.");
    if (listText().length > MAX_BODY) return fail("This list has too much text for one check. Split it into two files.");
    const full = issueUrl(true), long = full.length > MAX_URL;
    if (long) {
      $("#copy-status").textContent = copy(listText()) ? "Your list is copied." : "Your browser blocked copying. Press “Copy the list again”.";
      $("#paste-help").hidden = false;
    }
    window.open(long ? issueUrl(false) : full, "_blank", "noopener");
  });
  $("#copy-again").addEventListener("click", () => { $("#copy-status").textContent = copy(listText()) ? "Your list is copied." : "Copying is blocked in this browser."; });

  // ---------- Results ----------
  const ORDER = ["Built-in", "Partial", "Custom"];
  const LABEL = { "Built-in": "Built-in", Partial: "Partly built-in", Custom: "Custom needed" };
  const slug = (v) => v.toLowerCase().replace(/[^a-z]/g, "");

  function renderCheck(rec) {
    const node = el("article", null, "rule"); node.id = `check-${rec.issue}`;
    const head = el("button", null, "rule-head"); head.type = "button"; head.setAttribute("aria-expanded", "false");
    head.appendChild(el("span", rec.title, "rule-title"));
    const n = (v) => rec.results.filter((r) => r.verdict === v).length;
    ORDER.forEach((v) => { if (n(v)) head.appendChild(el("span", `${n(v)} ${LABEL[v].toLowerCase()}`, `verdict v-${slug(v)}`)); });
    head.appendChild(el("span", "▾", "chev"));
    const body = el("div", null, "rule-body"); body.hidden = true;

    const bar = el("div", null, "check-bar");
    const dl = el("a", "Download result (.xlsx)", "primary btn"); dl.href = `downloads/coverage-check-${rec.issue}.xlsx`; dl.setAttribute("download", ""); bar.appendChild(dl);
    const sel = el("select"); sel.setAttribute("aria-label", "Show");
    [["", `All ${rec.results.length} rules`], ...ORDER.filter(n).map((v) => [v, `${LABEL[v]} (${n(v)})`])].forEach(([v, t]) => { const o = el("option", t); o.value = v; sel.appendChild(o); });
    bar.appendChild(sel); body.appendChild(bar);
    if (!rec.bioc_checked) body.appendChild(el("p", "Compared with built-in Analytics only. Palo Alto Networks doesn't publish its global BIOC list, so check the BIOC page in your tenant before building a custom rule.", "hint"));

    const wrap = el("div", null, "table-wrap"), table = el("table", null, "grid-table");
    const thead = el("tr"); ["#", "Required rule", "Result", "Built-in match", "Why"].forEach((h) => thead.appendChild(el("th", h)));
    table.appendChild(el("thead")).appendChild(thead);
    const tbody = table.appendChild(el("tbody"));
    rec.results.forEach((r) => {
      const tr = el("tr"); tr.dataset.v = r.verdict;
      tr.appendChild(el("td", String(r.row)));
      const req = tr.appendChild(el("td", r.name)), sug = r.suggested || [];
      const facts = [["source", r.source], ["mitre", r.mitre], ["severity", r.severity]].filter(([k, v]) => v && sug.includes(k)).map(([, v]) => v);
      if (facts.length) req.appendChild(el("small", `Suggested: ${facts.join(" · ")}`));
      tr.appendChild(el("td")).appendChild(el("span", LABEL[r.verdict] || r.verdict, `verdict v-${slug(r.verdict)}`));
      const m = tr.appendChild(el("td"));
      (r.matches || []).forEach((x) => { const d = m.appendChild(el("div")); d.appendChild(x.url ? link(x.name, x.url) : el("span", x.name)); d.appendChild(el("small", [x.type, x.severity].filter(Boolean).join(" · "))); });
      if (!(r.matches || []).length) m.textContent = "–";
      const why = tr.appendChild(el("td")); why.appendChild(el("div", r.reason));
      if (r.action) why.appendChild(el("small", r.action));
      tbody.appendChild(tr);
    });
    wrap.appendChild(table); body.appendChild(wrap);
    sel.addEventListener("change", () => [...tbody.rows].forEach((tr) => { tr.hidden = !!sel.value && tr.dataset.v !== sel.value; }));

    const meta = el("div", null, "meta");
    if (rec.issue_url) meta.appendChild(link(`Issue #${rec.issue}`, rec.issue_url));
    if (rec.requested_by) meta.appendChild(el("span", `by @${rec.requested_by}`));
    meta.appendChild(el("span", new Date(rec.updated_at).toLocaleString()));
    body.appendChild(meta);
    head.addEventListener("click", () => { const open = head.getAttribute("aria-expanded") !== "true"; head.setAttribute("aria-expanded", String(open)); body.hidden = !open; });
    node.append(head, body);
    return node;
  }

  const getJson = (url, fallback) => fetch(url).then((r) => (r.ok ? r.json() : fallback)).catch(() => fallback);
  getJson(`data/catalog.json?t=${Date.now()}`, null).then((c) => {
    if (!c) return;
    $("#catalog-note").textContent = `Compared with ${c.analytics_count.toLocaleString()} built-in Analytics alerts` + (c.bioc_count ? ` and ${c.bioc_count.toLocaleString()} BIOC rules` : "") + `, updated ${c.analytics_updated}.`;
  });
  getJson(`data/checks.json?t=${Date.now()}`, []).then((checks) => {
    checks.forEach((c) => $("#list").appendChild(renderCheck(c)));
    $("#count").textContent = checks.length ? `(${checks.length})` : "";
    $("#empty").hidden = checks.length > 0;
    const m = location.hash.match(/^#check-(\d+)$/), target = m ? document.getElementById(`check-${m[1]}`) : null;
    if (target) { $(".rule-head", target).click(); target.scrollIntoView(); }
    if (!repoUrl) return;
    const done = new Set(checks.map((c) => c.issue));
    getJson(`https://api.github.com/repos/${cfg.owner}/${cfg.repo}/issues?labels=coverage-check&state=open&per_page=20`, []).then((issues) => {
      const waiting = issues.filter((i) => !i.pull_request && !done.has(i.number));
      if (!waiting.length) return;
      const box = $("#pending"); box.appendChild(el("h4", "Waiting for a result"));
      waiting.forEach((i) => box.appendChild(link(`#${i.number} ${i.title.replace(/^\[Check\]\s*/, "")}`, i.html_url)));
      box.hidden = false;
    });
  });
})();
