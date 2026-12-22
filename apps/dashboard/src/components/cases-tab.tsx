"use client";

import { useState, type FormEvent } from "react";
import {
  addIncidentEvent,
  createCorrection,
  createSourceCheck,
  exportIncident,
  type Correction,
  type Incident,
  type IncidentEventCreate,
} from "@/lib/api-client";
import { useBrandAction, useBrandResource } from "@/hooks/use-accuracy";
import { SeverityBadge } from "@/components/severity-badge";
import { Button, ErrorNote, inputStyle, mutedStyle, Panel, percent, Table, textStyle } from "@/components/panel";

const formStyle = { display: "flex", flexWrap: "wrap", gap: 8, marginBottom: 20 } as const;
const date = (iso: string) => new Date(iso).toLocaleDateString("en-US", { dateStyle: "medium" });

async function download(brandId: string, incident: Incident) {
  const file = await exportIncident(brandId, incident.id);
  const url = URL.createObjectURL(
    new Blob([JSON.stringify(file, null, 2)], { type: "application/json" })
  );
  const link = document.createElement("a");
  link.href = url;
  link.download = `case-${incident.id}.json`;
  link.click();
  URL.revokeObjectURL(url);
}

const EVENTS: Record<IncidentEventCreate["event_type"], string> = {
  notice: "Notice sent to provider",
  vendor_reply: "Provider replied",
  note: "Note",
  resolved: "Resolved",
  reopened: "Reopened",
};

function Incidents({ brandId }: { brandId: string }) {
  const { data: incidents = [], error } = useBrandResource(brandId, "incidents");
  const [incidentId, setIncidentId] = useState("");
  const [type, setType] = useState<IncidentEventCreate["event_type"]>("notice");
  const [text, setText] = useState("");
  const add = useBrandAction(brandId, () =>
    addIncidentEvent(brandId, incidentId, { event_type: type, text: text.trim() })
  );
  const save = useBrandAction(brandId, (i: Incident) => download(brandId, i));
  if (error) return <ErrorNote error={error} />;
  if (!incidents.length) {
    return <p style={textStyle}>No cases. Select wrong claims in Accuracy to open one.</p>;
  }
  return (
    <>
      <Table
        head={["Case", "Severity", "Status", "Opened", ""]}
        rows={incidents.map((i) => [
          i.title,
          <SeverityBadge key="s" severity={i.severity} />,
          i.status,
          date(i.created_at),
          <Button key="d" quiet disabled={save.isPending} onClick={() => save.mutate(i)}>
            Download file
          </Button>,
        ])}
      />
      <form
        onSubmit={(e: FormEvent) => {
          e.preventDefault();
          add.mutate(undefined, { onSuccess: () => setText("") });
        }}
        style={{ ...formStyle, margin: "20px 0 0" }}
      >
        <select
          aria-label="Case"
          required
          value={incidentId}
          onChange={(e) => setIncidentId(e.target.value)}
          style={{ ...inputStyle, maxWidth: 260 }}
        >
          <option value="">Choose a case</option>
          {incidents.map((i) => (
            <option key={i.id} value={i.id}>
              {i.title}
            </option>
          ))}
        </select>
        <select
          aria-label="Entry type"
          value={type}
          onChange={(e) => setType(e.target.value as IncidentEventCreate["event_type"])}
          style={inputStyle}
        >
          {Object.entries(EVENTS).map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </select>
        <input
          aria-label="Details"
          required
          placeholder="What happened"
          value={text}
          onChange={(e) => setText(e.target.value)}
          style={{ ...inputStyle, flex: "1 1 240px" }}
        />
        <Button type="submit" disabled={add.isPending}>
          Add entry
        </Button>
      </form>
      <ErrorNote error={add.error ?? save.error} />
    </>
  );
}

function effectText({ effect }: Correction): string {
  if (effect.verdict === "not_enough_data") {
    return `Not enough answers yet (${effect.answers_before} before, ${effect.answers_after} after)`;
  }
  if (effect.verdict === "no_measurable_effect") return "No measurable effect";
  const size = percent(Math.abs(effect.effect ?? 0)).replace("%", " points");
  return effect.verdict === "improved" ? `Error down ${size}` : `Error up ${size}`;
}

function Corrections({ brandId }: { brandId: string }) {
  const { data: corrections = [], error } = useBrandResource(brandId, "corrections");
  const { data: claims = [] } = useBrandResource(brandId, "claims");
  const [factId, setFactId] = useState("");
  const [description, setDescription] = useState("");
  const [url, setUrl] = useState("");
  const add = useBrandAction(brandId, () =>
    createCorrection(brandId, { fact_id: factId, description, url: url || undefined })
  );
  const facts = new Map(
    claims.flatMap((c) => (c.fact_id ? [[c.fact_id, c.fact_statement ?? c.fact_id] as const] : []))
  );
  return (
    <>
      <form
        onSubmit={(e: FormEvent) => {
          e.preventDefault();
          add.mutate(undefined, {
            onSuccess: () => {
              setDescription("");
              setUrl("");
            },
          });
        }}
        style={formStyle}
      >
        <select
          aria-label="Fact answered wrongly"
          required
          value={factId}
          onChange={(e) => setFactId(e.target.value)}
          style={{ ...inputStyle, maxWidth: 260 }}
        >
          <option value="">Fact answered wrongly</option>
          {Array.from(facts, ([id, statement]) => (
            <option key={id} value={id}>
              {statement}
            </option>
          ))}
        </select>
        <input
          aria-label="What you changed"
          required
          minLength={3}
          placeholder="What you changed today"
          value={description}
          onChange={(e) => setDescription(e.target.value)}
          style={{ ...inputStyle, flex: "1 1 240px" }}
        />
        <input
          type="url"
          aria-label="Page"
          placeholder="https:// page (optional)"
          value={url}
          onChange={(e) => setUrl(e.target.value)}
          style={inputStyle}
        />
        <Button type="submit" disabled={add.isPending}>
          Record correction
        </Button>
      </form>
      <ErrorNote error={add.error ?? error} />
      {corrections.length > 0 && (
        <Table
          head={["Correction", "Fact", "Date", "Effect"]}
          rows={corrections.map((c) => [
            c.description,
            c.fact_statement,
            date(c.applied_at),
            effectText(c),
          ])}
        />
      )}
    </>
  );
}

function Sources({ brandId }: { brandId: string }) {
  const { data: checks = [], error } = useBrandResource(brandId, "source-checks");
  const [url, setUrl] = useState("");
  const check = useBrandAction(brandId, () => createSourceCheck(brandId, url.trim()));
  return (
    <>
      <form
        onSubmit={(e: FormEvent) => {
          e.preventDefault();
          check.mutate(undefined, { onSuccess: () => setUrl("") });
        }}
        style={formStyle}
      >
        <input
          type="url"
          aria-label="Page to check"
          required
          placeholder="https:// a page an AI cited, or one of yours"
          value={url}
          onChange={(e) => setUrl(e.target.value)}
          style={{ ...inputStyle, flex: "1 1 320px" }}
        />
        <Button type="submit" disabled={check.isPending}>
          {check.isPending ? "Checking…" : "Check page"}
        </Button>
      </form>
      <ErrorNote error={check.error ?? error} />
      {checks.length > 0 && (
        <Table
          head={["Page", "Facts it gets wrong", "Text aimed at AI models"]}
          rows={checks.map((c) => {
            const wrong = c.fact_findings.filter((f) => f.verdict !== "supported");
            return [
              <span key="u" style={{ wordBreak: "break-all" }}>
                {c.final_url}
                {c.method === "rules" && (
                  <span style={{ ...mutedStyle, display: "block" }}>Keyword check only</span>
                )}
              </span>,
              wrong.length ? wrong.map((f) => `“${f.quote}”`).join(" ") : "None found",
              c.safety_findings.length
                ? c.safety_findings.map((f, i) => (
                    <span key={i} style={{ display: "block" }}>
                      {f.kind.replace(/_/g, " ")}
                      {f.hidden ? " (hidden)" : ""}: “{f.excerpt}”
                    </span>
                  ))
                : "None found",
            ];
          })}
        />
      )}
    </>
  );
}

export function CasesTab({ brandId }: { brandId: string }) {
  return (
    <div>
      <Panel
        eyebrow="Cases"
        title="Evidence and follow-up"
        description="Each case keeps the full answers and a log that cannot be edited. The file is a technical record, not legal advice."
      >
        <Incidents brandId={brandId} />
      </Panel>
      <Panel
        eyebrow="Corrections"
        title="Did the fix work?"
        description="Compares the error 28 days before and after, minus the change in unrelated control questions."
      >
        <Corrections brandId={brandId} />
      </Panel>
      <Panel
        eyebrow="Sources"
        title="Check a page"
        description="Finds facts the page gets wrong and text that seems written to steer AI models. The second is a lead to investigate, not proof of intent."
      >
        <Sources brandId={brandId} />
      </Panel>
    </div>
  );
}
