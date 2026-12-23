// The page's buttons and the future agent tools both call App.page.
let data = { tenders: [] }, limit = 50;
const $ = id => document.getElementById(id);
const open = () => data.tenders.filter(t => new Date(t.closes) > new Date());
export const App = { page: {
  search({ query = "", sector = "", withinDays = 0 } = {}) {
    const words = query.toLowerCase().split(/\s+/).filter(Boolean);
    const max = withinDays ? Date.now() + withinDays * 864e5 : Infinity;
    return open().filter(t => (!sector || t.sector === sector) && new Date(t.closes) <= max &&
      words.every(w => `${t.title} ${t.buyer} ${t.ref}`.toLowerCase().includes(w)));
  },
  getTender({ id }) { return open().find(t => t.id === id) || { ok: false, reason: "Not found or closed" }; },
  closingSoon({ days = 7 } = {}) { return this.search({ withinDays: days }); },
  sectors() { return [...new Set(open().map(t => t.sector))].sort(); }
}};
const label = s => (s === "ict" ? "ICT" : s.replace(/_/g, " ").replace(/^./, c => c.toUpperCase()));
const fmt = (d, o) => new Intl.DateTimeFormat("en-KE", { timeZone: "Africa/Nairobi", ...o }).format(new Date(d));
const el = (tag, text, cls) => { const e = document.createElement(tag); if (text) e.textContent = text; if (cls) e.className = cls; return e; };
function render() {
  const found = App.page.search({ query: $("q").value, sector: $("sector").value, withinDays: +$("days").value });
  $("count").textContent = found.length ? `${found.length} open tenders` : "No open tenders match. Try fewer words or a wider closing date.";
  const list = $("list"); list.replaceChildren();
  let day = "", ul;
  for (const t of found.slice(0, limit)) {
    const d = fmt(t.closes, { weekday: "short", day: "numeric", month: "short", year: "numeric" });
    if (d !== day) { day = d; const s = el("section"); ul = el("ul"); s.append(el("h2", "Closes " + d), ul); list.append(s); }
    const li = el("li"), copy = el("button", "Copy " + t.ref, "ref");
    copy.onclick = () => navigator.clipboard.writeText(t.ref).then(() => copy.textContent = "Copied " + t.ref);
    const when = t.hasTime ? fmt(t.closes, { hour: "2-digit", minute: "2-digit" }) : "end of day";
    li.append(el("h3", t.title), el("p", `${t.buyer}. ${label(t.sector)}. Closes ${when}.`));
    if (t.addendum) li.append(el("p", "Addendum issued: check the deadline.", "warn"));
    li.append(copy); ul.append(li);
  }
  $("more").hidden = found.length <= limit;
}
fetch("tenders.json", { cache: "no-cache" }).then(r => { if (!r.ok) throw 0; return r.json(); }).then(j => {
  data = j;
  for (const s of App.page.sectors()) $("sector").append(new Option(label(s), s));
  $("updated").textContent = "Data updated " + fmt(j.updated, { dateStyle: "medium", timeStyle: "short" }) + " (Nairobi).";
  for (const id of ["q", "sector", "days"]) $(id).oninput = () => { limit = 50; render(); };
  $("more").onclick = () => { limit += 50; render(); };
  render();
}).catch(() => $("count").textContent = "Couldn’t load tenders. Refresh the page.");
