let data = { tenders: [] }, ready;
const URL_ = new URL("tenders.json", import.meta.url);
export const load = () => ready ||= fetch(URL_, { cache: "no-cache" }).then(r => { if (!r.ok) throw new Error("Could not load tenders"); return r.json(); }).then(j => data = j).catch(e => { ready = null; throw e; });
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
const brief = list => ({ total: list.length, showing: Math.min(list.length, 15), dataUpdated: data.updated, tenders: list.slice(0, 15) });
const none = { type: "object", additionalProperties: false };
export const actions = [
  { name: "search_tenders", description: "Search open Kenya government tenders by keywords matched in title, buyer and reference. All words must match, so use few. Returns up to 15, soonest closing first.",
    inputSchema: { ...none, properties: { query: { type: "string" }, sector: { type: "string", description: "Sector code such as ict, roads_works, water_sanitation, medical_health" }, withinDays: { type: "integer", minimum: 0 } } },
    execute: async args => { await load(); return brief(App.page.search(args)); } },
  { name: "get_tender", description: "Get one open tender by the id from a search result.",
    inputSchema: { ...none, required: ["id"], properties: { id: { type: "string" } } },
    execute: async args => { await load(); return App.page.getTender(args); } },
  { name: "closing_soon", description: "List tenders closing within a number of days (default 7).",
    inputSchema: { ...none, properties: { days: { type: "integer", minimum: 1, maximum: 60 } } },
    execute: async args => { await load(); return brief(App.page.closingSoon(args)); } },
].map(x => ({ ...x, effect: "read" }));
