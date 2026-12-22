"use client";

import { useState, type FormEvent } from "react";
import {
  createCustomPrompt,
  deleteCustomPrompt,
  updateBrandManifest,
  type BrandFact,
  type BrandManifest,
  type FactKind,
  type Severity,
} from "@/lib/api-client";
import { useBrand } from "@/hooks/use-brands";
import { useBrandAction, useBrandResource } from "@/hooks/use-accuracy";
import { Button, ErrorNote, inputStyle, mutedStyle, Panel, Table } from "@/components/panel";

const KIND_LABEL: Record<FactKind, string> = {
  true: "True",
  false: "Not true",
  regulatory: "Must not be claimed",
};
const EMPTY: BrandFact = { statement: "", kind: "true" };

function Facts({ brandId, manifest }: { brandId: string; manifest: BrandManifest }) {
  const [draft, setDraft] = useState<BrandFact>(EMPTY);
  const save = useBrandAction(brandId, (next: BrandManifest) => updateBrandManifest(brandId, next));
  const facts = manifest.facts ?? [];
  const set = (change: Partial<BrandFact>) => setDraft((d) => ({ ...d, ...change }));

  function add(e: FormEvent) {
    e.preventDefault();
    const fact = { ...draft, statement: draft.statement.trim() };
    if (!fact.statement) return;
    save.mutate({ ...manifest, facts: [...facts, fact] }, { onSuccess: () => setDraft(EMPTY) });
  }

  return (
    <>
      <form onSubmit={add} style={{ display: "flex", flexWrap: "wrap", gap: 8, marginBottom: 20 }}>
        <input
          aria-label="Statement"
          required
          maxLength={500}
          placeholder="One fact, e.g. Founded in 2015"
          value={draft.statement}
          onChange={(e) => set({ statement: e.target.value })}
          style={{ ...inputStyle, flex: "1 1 260px" }}
        />
        <select
          aria-label="Type"
          value={draft.kind}
          onChange={(e) => set({ kind: e.target.value as FactKind })}
          style={inputStyle}
        >
          {Object.entries(KIND_LABEL).map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </select>
        <select
          aria-label="Severity if wrong"
          value={draft.severity ?? ""}
          onChange={(e) => set({ severity: (e.target.value || null) as Severity | null })}
          style={inputStyle}
        >
          <option value="">Default severity</option>
          {["LOW", "MEDIUM", "HIGH", "CRITICAL"].map((s) => (
            <option key={s}>{s}</option>
          ))}
        </select>
        <input
          type="url"
          aria-label="Source page"
          placeholder="https:// source"
          value={draft.source_url ?? ""}
          onChange={(e) => set({ source_url: e.target.value || null })}
          style={inputStyle}
        />
        <label style={{ ...mutedStyle, display: "flex", alignItems: "center", gap: 6 }}>
          Valid until
          <input
            type="date"
            value={draft.valid_until ?? ""}
            onChange={(e) => set({ valid_until: e.target.value || null })}
            style={inputStyle}
          />
        </label>
        <Button type="submit" disabled={save.isPending}>
          Add fact
        </Button>
      </form>
      <ErrorNote error={save.error} />
      {facts.length > 0 && (
        <Table
          head={["Fact", "Type", "Severity", "Valid until", ""]}
          rows={facts.map((f) => [
            f.statement,
            KIND_LABEL[f.kind],
            f.severity ?? "—",
            f.valid_until ?? "—",
            <Button
              key="r"
              quiet
              disabled={save.isPending}
              onClick={() =>
                save.mutate({ ...manifest, facts: facts.filter((x) => x.id !== f.id) })
              }
            >
              Remove
            </Button>,
          ])}
        />
      )}
      <p style={{ ...mutedStyle, marginTop: 16 }}>
        Also checked, from the original manifest:{" "}
        {[
          ...manifest.true_attributes,
          ...manifest.false_attributes.map((a) => `not ${a}`),
          ...manifest.regulatory_claims_to_avoid.map((a) => `never ${a}`),
        ].join("; ") || "nothing"}
        .
      </p>
    </>
  );
}

function Questions({ brandId }: { brandId: string }) {
  const { data: prompts = [], error } = useBrandResource(brandId, "prompts");
  const [text, setText] = useState("");
  const [language, setLanguage] = useState("en");
  const add = useBrandAction(brandId, () => createCustomPrompt(brandId, text.trim(), language));
  const remove = useBrandAction(brandId, (id: string) => deleteCustomPrompt(brandId, id));
  return (
    <>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          add.mutate(undefined, { onSuccess: () => setText("") });
        }}
        style={{ display: "flex", flexWrap: "wrap", gap: 8, marginBottom: 20 }}
      >
        <input
          aria-label="Question"
          required
          minLength={5}
          maxLength={1000}
          placeholder="Is {brand} suitable for hospitals?"
          value={text}
          onChange={(e) => setText(e.target.value)}
          style={{ ...inputStyle, flex: "1 1 320px" }}
        />
        <select
          aria-label="Language"
          value={language}
          onChange={(e) => setLanguage(e.target.value)}
          style={inputStyle}
        >
          <option value="en">English</option>
          <option value="es">Spanish</option>
        </select>
        <Button type="submit" disabled={add.isPending}>
          Add question
        </Button>
      </form>
      <ErrorNote error={add.error ?? remove.error ?? error} />
      {prompts.length > 0 && (
        <Table
          head={["Question", "Language", ""]}
          rows={prompts.map((p) => [
            p.text,
            p.language,
            <Button key="r" quiet onClick={() => remove.mutate(p.id)} disabled={remove.isPending}>
              Remove
            </Button>,
          ])}
        />
      )}
    </>
  );
}

export function FactsTab({ brandId }: { brandId: string }) {
  const { data: brand, error } = useBrand(brandId);
  if (error) return <ErrorNote error={error} />;
  if (!brand) return <p style={mutedStyle}>Loading facts…</p>;
  const manifest: BrandManifest = brand.manifest ?? {
    true_attributes: [],
    false_attributes: [],
    competitor_list: [],
    regulatory_claims_to_avoid: [],
  };
  return (
    <div>
      <Panel
        eyebrow="Ground truth"
        title="Facts AI answers are checked against"
        description="Short, single facts work best. An answer that repeats a fact after its end date is reported as outdated."
      >
        <Facts brandId={brandId} manifest={manifest} />
      </Panel>
      <Panel
        eyebrow="Questions"
        title="Your own questions"
        description="Asked in every scan, together with the built-in ones. {brand} becomes the brand name."
      >
        <Questions brandId={brandId} />
      </Panel>
    </div>
  );
}
