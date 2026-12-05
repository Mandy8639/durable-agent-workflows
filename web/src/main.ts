import "./style.css";
import data from "./data.json";

interface Evidence {
  field: string;
  submission: unknown;
  candidate: unknown;
  verdict: string;
  detail: string;
}
interface Decision {
  submission_id: string;
  decision: "auto_resolved" | "review" | "no_match";
  matched_entity_id: string | null;
  confidence: number;
  reasons: string[];
  fabricated_evidence: { ref: string; type: string; reason: string }[];
  evidence: Evidence[];
  alternatives: { entity_id: string; score: number }[];
  write_status: string;
  writes: { idempotency_key: string; basis: string; approver: string | null }[];
  write_detail: string;
}
interface CaseRec {
  name: string;
  category: string;
  submission: Record<string, unknown>;
  candidates: Record<string, unknown>[];
  result: Decision;
}

const cases = data.cases as unknown as CaseRec[];
const summary = data.summary as { passed: number; total: number; by_category: Record<string, { passed: number; total: number }> };

const DECISION_LABEL: Record<string, string> = {
  auto_resolved: "Auto-resolved",
  review: "Human review",
  no_match: "No match",
};

const counts = { auto: 0, review: 0, nomatch: 0, written: 0, fabricated: 0 };
for (const c of cases) {
  if (c.result.decision === "auto_resolved") counts.auto++;
  if (c.result.decision === "review") counts.review++;
  if (c.result.decision === "no_match") counts.nomatch++;
  if (c.result.write_status === "written") counts.written++;
  if (c.result.fabricated_evidence.length) counts.fabricated++;
}

const esc = (v: unknown): string =>
  String(v ?? "—").replace(/[&<>"']/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch]!));

const addr = (r: Record<string, unknown>): string =>
  [r.street_address, r.city, r.state, r.zip].filter(Boolean).join(", ");

let activeCategory = "all";
let activeCase: CaseRec | null = cases[0] ?? null;

function render(): void {
  const app = document.getElementById("app")!;
  const cats = ["all", ...Object.keys(summary.by_category)];
  const visible = cases.filter((c) => activeCategory === "all" || c.category === activeCategory);
  const reviewQueue = cases.filter((c) => c.result.decision === "review");

  app.innerHTML = `
  <header>
    <p class="kicker">durable-agent-workflows · extension</p>
    <h1>Entity resolution, run as a durable workflow</h1>
    <p class="lede">
      Messy property/owner submissions are matched against a candidate registry by a
      five-step workflow — <em>lookup → score → verify evidence → route → gated write-back</em> —
      checkpointed after every step by the same engine that passes the frozen kill-test suite.
      High-confidence matches auto-resolve; anything ambiguous, conflicting, or citing
      <strong>fabricated evidence</strong> goes to a human review queue; a write-back happens
      only through the gate, and every decision carries its evidence.
    </p>
    <div class="chips">
      <span class="chip"><strong>${summary.passed}/${summary.total}</strong> frozen eval cases pass</span>
      <span class="chip"><strong>${counts.auto}</strong> auto-resolved</span>
      <span class="chip"><strong>${counts.review}</strong> sent to human review</span>
      <span class="chip"><strong>${counts.nomatch}</strong> no match</span>
      <span class="chip"><strong>${counts.fabricated}</strong> fabricated-evidence catches</span>
      <span class="chip"><strong>${counts.written}</strong> gated write-backs</span>
      <span class="chip mono">suite sha256 ${esc(data.suite_sha256.slice(0, 16))}…</span>
    </div>
    <p class="note">This page renders a frozen snapshot produced by running the eval
    (<code>python3 -m daw match-eval</code>). No server, no model calls: the matcher is
    deterministic, so what you see is exactly what the eval measured.</p>
  </header>

  <nav class="filters" aria-label="Category filter">
    ${cats.map((c) => `<button data-cat="${esc(c)}" class="${c === activeCategory ? "on" : ""}">${esc(c.replace("_", " "))}</button>`).join("")}
  </nav>

  <main>
    <section class="cases">
      <table>
        <thead><tr><th>Submission</th><th>Matched entity</th><th>Confidence</th><th>Decision</th><th>Write-back</th></tr></thead>
        <tbody>
        ${visible.map((c) => `
          <tr data-case="${esc(c.name)}" class="${activeCase?.name === c.name ? "sel" : ""}">
            <td><strong>${esc(c.submission.owner_name || "(no owner name)")}</strong><br>
                <span class="dim">${esc(addr(c.submission))}</span><br>
                <span class="tag">${esc(c.category.replace("_", " "))}</span>${c.result.fabricated_evidence.length ? ' <span class="tag warn">fabricated evidence</span>' : ""}</td>
            <td>${c.result.matched_entity_id ? esc(c.result.matched_entity_id) : '<span class="dim">—</span>'}</td>
            <td><span class="bar"><span style="width:${Math.round(c.result.confidence * 100)}%"></span></span>${c.result.confidence.toFixed(2)}</td>
            <td><span class="badge ${c.result.decision}">${DECISION_LABEL[c.result.decision]}</span></td>
            <td>${esc(c.result.write_status.replace("_", " "))}</td>
          </tr>`).join("")}
        </tbody>
      </table>
    </section>
    <section class="detail">${activeCase ? detailHtml(activeCase) : ""}</section>
  </main>

  <section class="queue">
    <h2>Human review queue (${reviewQueue.length})</h2>
    <p>Nothing in this queue was merged automatically. Each item waits for a named human;
    the write-back gate opens only when an approval is recorded.</p>
    <ul>
    ${reviewQueue.map((c) => `<li><strong>${esc(c.submission.owner_name || c.result.submission_id)}</strong>
      — ${esc(c.result.reasons[0] ?? "")}
      <span class="dim">(${esc(c.result.write_status.replace("_", " "))})</span></li>`).join("")}
    </ul>
  </section>

  <footer>
    <p><strong>Honest scope.</strong> The corpus is synthetic CRE-style data written for this
    eval — not real CompStak data and not production traffic. The matcher is a deterministic
    scorer (name/address similarity + parcel/phone signals + conflict caps), not a learned
    model. This demo says nothing about AWS Bedrock or AgentCore in production; it shows the
    workflow shape — MCP tools, review queue, gated write-back, frozen eval — on a local
    durable engine. Source: <span class="mono">daw/matching.py · daw/matchsteps.py · daw/matchtools.py · eval/matching.json</span></p>
  </footer>`;

  app.querySelectorAll<HTMLButtonElement>("button[data-cat]").forEach((b) =>
    b.addEventListener("click", () => { activeCategory = b.dataset.cat!; render(); }));
  app.querySelectorAll<HTMLTableRowElement>("tr[data-case]").forEach((row) =>
    row.addEventListener("click", () => {
      activeCase = cases.find((c) => c.name === row.dataset.case) ?? null;
      render();
    }));
}

function detailHtml(c: CaseRec): string {
  const r = c.result;
  const cand = c.candidates.find((x) => x.entity_id === r.matched_entity_id);
  return `
  <h2>${esc(c.name)}</h2>
  <p class="dim">${esc(c.category.replace("_", " "))} · submission ${esc(r.submission_id)}</p>
  ${r.fabricated_evidence.length ? `<div class="alert"><strong>Fabricated evidence caught.</strong>
    ${r.fabricated_evidence.map((f) => `${esc(f.ref)}: ${esc(f.reason)}`).join("; ")}
    — routed to review no matter how well the record matched.</div>` : ""}
  <h3>Why this decision</h3>
  <ul>${r.reasons.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>
  ${cand ? `<h3>Matched record</h3><p><strong>${esc(cand.owner_name)}</strong><br>${esc(addr(cand))}<br>
    <span class="dim">parcel ${esc(cand.parcel_id ?? "—")} · phone ${esc(cand.phone ?? "—")}</span></p>` : ""}
  <h3>Evidence</h3>
  <table class="ev">
    <thead><tr><th>Field</th><th>Submission</th><th>Candidate</th><th>Verdict</th></tr></thead>
    <tbody>${r.evidence.map((e) => `<tr><td>${esc(e.field)}</td><td>${esc(e.submission)}</td>
      <td>${esc(e.candidate)}</td><td><span class="verdict ${esc(e.verdict)}">${esc(e.verdict)}</span>
      <span class="dim">${esc(e.detail)}</span></td></tr>`).join("")}</tbody>
  </table>
  ${r.alternatives.length ? `<p class="dim">Other candidates: ${r.alternatives.map((a) => `${esc(a.entity_id)} (${a.score.toFixed(2)})`).join(", ")}</p>` : ""}
  <h3>Write-back</h3>
  <p>${esc(r.write_detail)}</p>
  ${r.writes.map((w) => `<p class="mono">key ${esc(w.idempotency_key)} · basis ${esc(w.basis)}${w.approver ? ` · approved by ${esc(w.approver)}` : ""}</p>`).join("")}`;
}

render();
