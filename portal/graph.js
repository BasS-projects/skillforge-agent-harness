/* Knowledge-graph viewer. Fetches ./graph/graph.json (written by km-exporter)
   and renders an interactive force-directed graph with two views:
   - bipartite: note nodes + entity nodes, edges = note mentions entity
   - notes: collapse entities, link two notes that share >=1 entity
*/

const NOTE_COLORS = {
  decision: "#f0883e",
  source: "#3fb950",
  claim: "#58a6ff",
  comparison: "#bc8cff",
  note: "#8b949e",
};
const ENTITY_COLOR = "#d2a8ff";

const el = (id) => document.getElementById(id);

function buildBipartite(data) {
  const nodes = [];
  for (const n of data.nodes.notes) {
    nodes.push({ id: n.id, label: n.title || n.note_id, group: "note",
      sub: n.note_type, color: NOTE_COLORS[n.note_type] || NOTE_COLORS.note });
  }
  for (const e of data.nodes.entities) {
    nodes.push({ id: e.id, label: e.name, group: "entity", sub: e.kind,
      color: ENTITY_COLOR, weight: e.mention_count || 1 });
  }
  const links = data.edges.map((x) => ({ source: x.source, target: x.target }));
  return { nodes, links };
}

function buildNoteProjection(data) {
  // group note-ids per entity, then connect note pairs that share an entity
  const notesByEntity = new Map();
  for (const e of data.edges) {
    if (!notesByEntity.has(e.target)) notesByEntity.set(e.target, []);
    notesByEntity.get(e.target).push(e.source);
  }
  const pairCount = new Map();
  for (const noteIds of notesByEntity.values()) {
    for (let i = 0; i < noteIds.length; i++) {
      for (let j = i + 1; j < noteIds.length; j++) {
        const key = [noteIds[i], noteIds[j]].sort().join("|");
        pairCount.set(key, (pairCount.get(key) || 0) + 1);
      }
    }
  }
  const nodes = data.nodes.notes.map((n) => ({
    id: n.id, label: n.title || n.note_id, group: "note", sub: n.note_type,
    color: NOTE_COLORS[n.note_type] || NOTE_COLORS.note,
  }));
  const links = [...pairCount.entries()].map(([key, w]) => {
    const [source, target] = key.split("|");
    return { source, target, weight: w };
  });
  return { nodes, links };
}

function degreeMap(graph) {
  const d = new Map();
  for (const l of graph.links) {
    const s = typeof l.source === "object" ? l.source.id : l.source;
    const t = typeof l.target === "object" ? l.target.id : l.target;
    d.set(s, (d.get(s) || 0) + 1);
    d.set(t, (d.get(t) || 0) + 1);
  }
  return d;
}

function renderLegend(mode) {
  const items = mode === "notes"
    ? Object.entries(NOTE_COLORS)
    : [...Object.entries(NOTE_COLORS), ["entity", ENTITY_COLOR]];
  el("legend").innerHTML = items
    .map(([k, c]) => `<div class="item"><span class="dot" style="background:${c}"></span>${k}</div>`)
    .join("");
}

let Graph, raw, currentMode = "bipartite", highlight = "";

function draw(mode) {
  currentMode = mode;
  const graph = mode === "notes" ? buildNoteProjection(raw) : buildBipartite(raw);
  const deg = degreeMap(graph);
  for (const n of graph.nodes) {
    const base = n.group === "entity" ? (n.weight || 1) : 1;
    n.val = Math.max(1.2, Math.sqrt(base + (deg.get(n.id) || 0)));
  }
  el("stat").textContent =
    `${graph.nodes.length} nodes · ${graph.links.length} links · ${mode === "notes" ? "note ↔ note" : "notes + entities"}`;
  renderLegend(mode);

  Graph.graphData(graph)
    .nodeVal("val")
    .nodeLabel((n) => `${n.label}${n.sub ? ` (${n.sub})` : ""}`)
    .nodeColor((n) => {
      if (!highlight) return n.color;
      return n.label.toLowerCase().includes(highlight) ? "#ffffff" : fade(n.color);
    })
    .linkColor(() => "rgba(139,148,158,0.25)")
    .linkWidth((l) => Math.min(3, 0.5 + (l.weight || 1) * 0.4))
    .nodeCanvasObjectMode(() => "after")
    .nodeCanvasObject((n, ctx, scale) => {
      if (scale < 1.5 && (n.val || 0) < 3) return; // declutter when zoomed out
      const fontSize = Math.min(5, 11 / scale);
      ctx.font = `${fontSize}px Inter, sans-serif`;
      ctx.fillStyle = highlight && !n.label.toLowerCase().includes(highlight)
        ? "rgba(230,237,243,0.25)" : "#e6edf3";
      ctx.textAlign = "center";
      ctx.fillText(n.label.slice(0, 28), n.x, n.y + (n.val || 1) + fontSize);
    });
}

function fade(hex) {
  // dim a hex color for non-highlighted nodes
  const m = hex.replace("#", "");
  const r = parseInt(m.slice(0, 2), 16), g = parseInt(m.slice(2, 4), 16), b = parseInt(m.slice(4, 6), 16);
  return `rgba(${r},${g},${b},0.18)`;
}

async function init() {
  try {
    const resp = await fetch("./graph/graph.json", { cache: "no-store" });
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    raw = await resp.json();
  } catch (e) {
    el("overlay").classList.add("show");
    el("stat").textContent = "no data";
    return;
  }
  const total = (raw?.nodes?.notes?.length || 0) + (raw?.nodes?.entities?.length || 0);
  if (!total) {
    el("overlay").classList.add("show");
    el("stat").textContent = "empty";
    return;
  }

  Graph = ForceGraph()(el("graph"))
    .backgroundColor("#0e1117")
    .nodeRelSize(4)
    .onNodeClick((n) => { Graph.centerAt(n.x, n.y, 600); Graph.zoom(4, 600); });
  draw(currentMode);

  el("mode").addEventListener("click", (ev) => {
    const btn = ev.target.closest("button[data-mode]");
    if (!btn) return;
    [...el("mode").children].forEach((b) => b.classList.toggle("active", b === btn));
    draw(btn.dataset.mode);
  });
  el("search").addEventListener("input", (ev) => {
    highlight = ev.target.value.trim().toLowerCase();
    draw(currentMode);
  });
}

init();
