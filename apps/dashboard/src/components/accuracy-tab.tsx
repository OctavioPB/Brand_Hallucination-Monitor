"use client";

import { useState } from "react";
import { brandTokens as t } from "@/lib/brand-tokens";
import {
  createIncident,
  drawReviewQueue,
  reviewClaim,
  type AccuracyReport,
  type Claim,
  type Rate,
} from "@/lib/api-client";
import { useBrandAction, useBrandResource } from "@/hooks/use-accuracy";
import { SeverityBadge } from "@/components/severity-badge";
import { Button, ErrorNote, mutedStyle, Panel, percent, Table, textStyle } from "@/components/panel";

function RateText({ value }: { value: Rate | null }) {
  if (!value) return <>—</>;
  return (
    <>
      <strong>{percent(value.rate)}</strong>{" "}
      <span style={mutedStyle}>
        ({percent(value.low)} to {percent(value.high)})
      </span>
    </>
  );
}

const modelLabel = (model: string, mode: string) =>
  mode === "search" ? `${model} with web search` : model;

const DIAGNOSIS = {
  repeated_error: "Same error most times. Look for the source and correct it.",
  unstable_answers: "Answers vary. The model may lack the information; publish it clearly.",
} as const;

function Summary({ report }: { report: AccuracyReport }) {
  if (!report.error_rate) {
    return (
      <p style={textStyle}>
        No verified answers in the last {report.days} days. Run a scan to measure accuracy.
      </p>
    );
  }
  return (
    <>
      <p style={{ ...textStyle, fontSize: 15 }}>
        <RateText value={report.error_rate} /> of {report.answers} answers contained at least one
        wrong claim.
      </p>
      <p style={{ ...mutedStyle, margin: "4px 0 20px" }}>
        The range is the 95% interval. Questions about unrelated subjects, used as a control:{" "}
        <RateText value={report.control_error_rate} />.
      </p>
      <Table
        head={["Model", "Answers with an error", "Wrong claims", "After human review"]}
        rows={report.models.map((m) => [
          modelLabel(m.model, m.mode),
          <RateText key="e" value={m.error_rate} />,
          <RateText key="r" value={m.claims.raw} />,
          m.claims.corrected ? (
            <RateText key="c" value={m.claims.corrected} />
          ) : (
            <span key="c" style={mutedStyle}>
              Reviewed {m.claims.reviews.flagged} flagged and {m.claims.reviews.unflagged} other
              claims; needs {m.claims.reviews.needed} of each
            </span>
          ),
        ])}
      />
    </>
  );
}

function WrongClaims({ brandId, claims }: { brandId: string; claims: Claim[] }) {
  const [selected, setSelected] = useState<string[]>([]);
  const open = useBrandAction(brandId, (ids: string[]) => {
    const first = claims.find((c) => c.id === ids[0]);
    return createIncident(brandId, (first?.claim ?? "Wrong AI answer").slice(0, 200), ids);
  });
  if (!claims.length) return <p style={textStyle}>No wrong claims recorded.</p>;

  const toggle = (id: string) =>
    setSelected((ids) => (ids.includes(id) ? ids.filter((i) => i !== id) : [...ids, id]));

  return (
    <>
      <Table
        head={["", "What the AI said", "Conflicts with", "Severity", "Model", "Cited pages"]}
        rows={claims.map((c) => [
          <input
            key="s"
            type="checkbox"
            aria-label={`Select: ${c.quote}`}
            checked={selected.includes(c.id)}
            onChange={() => toggle(c.id)}
          />,
          <span key="q">
            “{c.quote}”
            <span style={{ ...mutedStyle, display: "block" }}>Asked: {c.probe_prompt}</span>
          </span>,
          c.confused_with
            ? `Mistaken for ${c.confused_with}`
            : `${c.verdict === "outdated" ? "Outdated: " : ""}${c.fact_statement ?? ""}`,
          <SeverityBadge key="v" severity={c.severity ?? "LOW"} />,
          modelLabel(c.model_name, c.mode),
          c.citations.length
            ? c.citations.slice(0, 3).map((s) => (
                <a
                  key={s.url}
                  href={/^https?:\/\//.test(s.url) ? s.url : undefined}
                  target="_blank"
                  rel="noopener noreferrer nofollow"
                  style={{ color: t.colors.primary60, display: "block" }}
                >
                  {s.title || s.url.slice(0, 40)}
                </a>
              ))
            : "—",
        ])}
      />
      <div style={{ marginTop: 16 }}>
        <Button
          disabled={!selected.length || open.isPending}
          onClick={() => open.mutate(selected, { onSuccess: () => setSelected([]) })}
        >
          Open a case with {selected.length || "selected"} claims
        </Button>
        {open.isSuccess && <p style={{ ...mutedStyle, marginTop: 8 }}>Case opened. See Cases.</p>}
        <ErrorNote error={open.error} />
      </div>
    </>
  );
}

function Review({ brandId }: { brandId: string }) {
  const [queue, setQueue] = useState<Claim[] | null>(null);
  const draw = useBrandAction(brandId, () => drawReviewQueue(brandId));
  const answer = useBrandAction(brandId, (a: { id: string; isFalse: boolean }) =>
    reviewClaim(brandId, a.id, a.isFalse)
  );
  const current = queue?.[0];
  if (!current) {
    return (
      <>
        {queue && <p style={{ ...textStyle, marginBottom: 12 }}>Nothing left in this batch.</p>}
        <Button
          disabled={draw.isPending}
          onClick={() => draw.mutate(undefined, { onSuccess: setQueue })}
        >
          Review 10 random claims
        </Button>
        <ErrorNote error={draw.error} />
      </>
    );
  }
  const reply = (isFalse: boolean) =>
    answer.mutate(
      { id: current.id, isFalse },
      { onSuccess: () => setQueue((q) => (q ? q.slice(1) : q)) }
    );
  return (
    <>
      <p style={textStyle}>“{current.quote}”</p>
      <p style={{ ...mutedStyle, margin: "4px 0 16px" }}>
        Asked: {current.probe_prompt} · {queue.length} left
      </p>
      <div style={{ display: "flex", gap: 8 }}>
        <Button disabled={answer.isPending} onClick={() => reply(true)}>
          This is false
        </Button>
        <Button quiet disabled={answer.isPending} onClick={() => reply(false)}>
          Not false
        </Button>
      </div>
      <ErrorNote error={answer.error} />
    </>
  );
}

export function AccuracyTab({ brandId }: { brandId: string }) {
  const accuracy = useBrandResource(brandId, "accuracy");
  const claims = useBrandResource(brandId, "claims");
  const report = accuracy.data;
  if (accuracy.isError) return <ErrorNote error={accuracy.error} />;
  if (!report) return <p style={mutedStyle}>Loading accuracy…</p>;

  return (
    <div>
      <Panel eyebrow="Accuracy" title={`What AI gets wrong, last ${report.days} days`}>
        <Summary report={report} />
      </Panel>

      {report.weekly_changes.length > 0 && (
        <Panel
          eyebrow="Change"
          title="This week against last week"
          description="Same questions in both weeks. Small differences are normal, because answers vary."
        >
          <Table
            head={["Model", "Last week", "This week", "Result"]}
            rows={report.weekly_changes.map((c) => [
              modelLabel(c.model, c.mode),
              <RateText key="b" value={c.before} />,
              <RateText key="a" value={c.after} />,
              !c.significant
                ? "No clear change"
                : c.after.rate > c.before.rate
                  ? "More errors"
                  : "Fewer errors",
            ])}
          />
        </Panel>
      )}

      <Panel eyebrow="Claims" title="Wrong claims">
        <WrongClaims brandId={brandId} claims={claims.data ?? []} />
        <ErrorNote error={claims.error} />
      </Panel>

      {report.diagnosis.length > 0 && (
        <Panel eyebrow="Diagnosis" title="Where to act first">
          <Table
            head={["Question", "Model", "Wrong answers", "Suggestion"]}
            rows={report.diagnosis.slice(0, 10).map((d) => [
              d.prompt_key,
              modelLabel(d.model, d.mode),
              `${d.wrong_answers} of ${d.answers}`,
              DIAGNOSIS[d.diagnosis],
            ])}
          />
        </Panel>
      )}

      {report.perception.length > 0 && (
        <Panel
          eyebrow="Perception"
          title="How answers portray the brand"
          description="Share of positive claims among those that take a side."
        >
          <Table
            head={["Topic", "Positive"]}
            rows={report.perception.map((p) => [
              p.topic.replace(/_/g, " "),
              <RateText key="p" value={p.positive_share} />,
            ])}
          />
        </Panel>
      )}

      <Panel
        eyebrow="Human review"
        title="Check the checker"
        description="Automatic checks make mistakes. Reviewing random claims measures how many, and corrects the rate above."
      >
        <Review brandId={brandId} />
      </Panel>
    </div>
  );
}
