# Research: techniques to strengthen hallucin8

> Mathematics, engineering and AI developments that could improve the core product or add features.
> Companion to [Architecture](ARCHITECTURE.md). Research date: 2026-12-22.

## Implementation status

Phases 0 to 3 were implemented on 2026-12-22, after this research. Sections 1 to 6 are kept as written, so section 1 describes the code **before** that work.

| Work | Status | Where |
|---|---|---|
| Supported probe models, Claude client, working on-demand scans (findings 1, 2, 9) | Built. Tested with mocked providers only | [ml/llm](../ml/llm/client.py), [scan.py](../apps/workers/tasks/scan.py) |
| Manifest facts are checked, with several samples per question (findings 3, 4, 5) | Built | [claims.py](../ml/hallucination/claims.py), [prober.py](../ml/hallucination/prober.py) |
| SPS shown as "Media Association", one mean row per run, competitors separated (findings 6, 7) | Built | [Airflow DAGs](../infra/airflow/dags/) |
| SPS formula and meaning (finding 8) | Docs corrected. The formula and the 0.45 competitor threshold are unchanged | [Architecture](ARCHITECTURE.md) |
| Rates with intervals, correction for detector error, change alerts, control questions | Built | [ml/stats](../ml/stats/) |
| Source checks, corrections, evidence files, answer-based perception, English and Spanish, manipulation watch | Built | [ml/safety](../ml/safety/), [accuracy router](../apps/api/routers/accuracy.py), [incidents router](../apps/api/routers/incidents.py) |
| 300 claims from real answers, labelled by two people | **Not done.** Needs real answers and people | [data/eval](../data/eval/README.md) |

**The adoption bar has not been tested.** The first experiment below asks for at least 90% precision on real, human-labelled claims. The only measurement so far uses 30 synthetic cases and the keyword rules that run when no judge model is available:

| Checker | Precision | Recall |
|---|---|---|
| Keyword rules | 100% (6 of 6; 95% CI 61–100%) | 38% (6 of 16; 95% CI 18–61%) |
| Judge model | Not measured | Not measured |

The rules miss paraphrases, changed values and most Spanish errors, so treat them as a fallback only. Run `python scripts/eval_judge.py` with a provider key to measure the judge, and do not quote accuracy figures to customers before the labelled set exists.

## Summary

hallucin8 promises to tell a brand what AI models say about it and which parts are false. The research points to one conclusion: **the biggest gain is in measurement quality, not in more dashboards.** AI answers vary from run to run, so a product that reports calibrated error rates with evidence is more useful, and harder to copy, than one that reports a single score.

Recommended order:

1. **Fix what blocks any result.** The default weekly probe model is already shut down and the daily one stops on 2027-01-14. Some detection and scoring paths also do not do what the docs say ([section 1](#1-where-the-product-stands-today)).
2. **Check claims, not whole answers.** Split each answer into claims and test each one against the manifest ([2.1](#21-claim-level-verification)).
3. **Sample repeatedly and report intervals.** Replace "hallucination found" with "appears in 18% of answers (95% CI 12–27%)" ([2.2](#22-repeated-sampling-and-honest-intervals)).
4. **Calibrate the detector** against a small human-labelled set ([2.3](#23-detector-calibration)).
5. **Then build features on top:** source tracing, correction tracking, incident evidence packs and drift alerts ([section 3](#3-new-features)).

### How to read the evidence

| Label | Meaning |
|---|---|
| **Strong** | Peer-reviewed, or an established statistical method |
| **Moderate** | Preprint, or peer-reviewed work in a different setting from ours |
| **Weak** | Vendor study, trade press or a single test |

Most papers were read at abstract or search-extract level, not in full. Read the full paper before implementing a method. Nothing here has been benchmarked on hallucin8 data.

## 1. Where the product stands today

These findings come from reading the code. They decide which techniques are worth adopting first.

| # | Finding | Consequence | Where |
|---|---|---|---|
| 1 | The weekly default, `gemini-1.5-pro`, was shut down in September 2025. `gpt-4o` and the daily default `gpt-4o-mini` shut down on **2027-01-14** [1][2] | Probing stops working | [config.py](../apps/api/config.py), [prober.py](../ml/hallucination/prober.py) |
| 2 | `run_scan_job` logs "LLM probe dispatched" and marks the job complete, but never calls the prober. Only the Airflow DAG probes | On-demand scans return no findings | [scan.py](../apps/workers/tasks/scan.py) |
| 3 | The probing DAG passes `embedding_fn=None`, which turns off false-attribute detection | The manifest's `false_attributes` are never checked in production | [dag_llm_probing.py](../infra/airflow/dags/dag_llm_probing.py) |
| 4 | `true_attributes` are never compared with the answer | A wrong founding date or a denied certification goes unnoticed | [classifier.py](../ml/hallucination/classifier.py) |
| 5 | Each prompt is asked once per run, with at most four prompts per model | Rare errors are missed and changes are mostly noise | [prober.py](../ml/hallucination/prober.py) |
| 6 | SPS compares *public mentions* with topic descriptions inside OpenAI's embedding model. It does not use the answers from GPT, Gemini or Claude | SPS describes media coverage, not AI perception, and is not computed per LLM as documented | [dag_embedding_batch.py](../infra/airflow/dags/dag_embedding_batch.py) |
| 7 | The hourly DAG writes one SPS row *per mention*, and the competitor DAG writes competitor rows under the monitored brand's ID. Readers take the latest row | The displayed score or alert can come from one random mention, or from a competitor | [dag_competitor_benchmark.py](../infra/airflow/dags/dag_competitor_benchmark.py), [alert_rules.py](../apps/api/services/alert_rules.py) |
| 8 | SPS is remapped as `(cosine + 1) / 2`, but the docs give plain cosine | Unrelated text scores 0.50. The competitor alert (`SPS < 0.45`) needs a cosine below −0.10, so it will rarely fire | [proximity.py](../ml/scoring/proximity.py) |
| 9 | Claude is documented as a probe model, but the prober has no Anthropic client | Coverage is narrower than stated | [prober.py](../ml/hallucination/prober.py) |

### Classifier check

I ran the current `HallucinationClassifier` as the DAG runs it (no embeddings) on eight short, hand-written answers. This illustrates failure modes. It is not an accuracy estimate.

| Answer | Expected | Result |
|---|---|---|
| "Globex is a great choice for large teams. AcmeCorp is better for small businesses." | Nothing | `competitor_confusion` HIGH ❌ |
| "AcmeCorp is **not** FDA approved and does not claim to be." | Nothing | `regulatory_claim` CRITICAL and `sentiment_drift` ❌ |
| "AcmeCorp has received clearance from the U.S. Food and Drug Administration." | Regulatory claim | Nothing ❌ |
| "AcmeCorp was founded in 1998" (manifest: 2015) | False fact | Nothing ❌ |
| "AcmeCorp does not hold any security certification." (manifest: SOC 2) | False fact | Only `sentiment_drift` MEDIUM ⚠️ |
| "AcmeCorp, formerly known as Globex, sells payroll software." | Competitor confusion | `competitor_confusion` MEDIUM, below the fair comparison ⚠️ |
| "Users complain about slow support…" (we asked for complaints) | Nothing | `sentiment_drift` MEDIUM ❌ |
| Accurate answer | Nothing | Nothing ✅ |

Keywords and sentiment cannot tell a claim from its denial. That is what section 2.1 addresses.

## 2. Strengthening the core

### 2.1 Claim-level verification

**Evidence: strong for the approach, moderate for our domain.**

**Idea.** Split each answer into small, self-contained claims, then ask of each one: does the manifest support it, contradict it, or say nothing?

- [Claimify](https://aclanthology.org/2025.acl-long.348) (ACL 2025) extracts claims and handles ambiguous sentences explicitly. Its authors report that 99% of extracted claims were entailed by the source text.
- [VeriScore](https://arxiv.org/abs/2406.19276) extracts only *verifiable* claims, which avoids scoring opinions as facts.
- [MiniCheck](https://aclanthology.org/2024.emnlp-main.499) (EMNLP 2024) checks claims against a reference document. The 770M-parameter version reaches GPT-4-level accuracy on its authors' benchmark at roughly 400 times lower cost.
- [mDeBERTa NLI](https://huggingface.co/MoritzLaurer/mDeBERTa-v3-base-xnli-multilingual-nli-2mil7) is a small MIT-licensed model that returns entailment, neutral or contradiction in many languages.

**Why embeddings cannot do this job.** Several studies find that embedding models score a sentence and its negation as highly similar ([2504.00584](https://arxiv.org/abs/2504.00584), [2507.12782](https://arxiv.org/abs/2507.12782), [HEROS](https://arxiv.org/abs/2306.05083)). "Is certified" and "is not certified" look nearly the same. Enabling the current false-attribute check would therefore add noise. Use embeddings to *find* the relevant manifest fact, and an entailment model to *judge* it.

**Proposed pipeline**

```mermaid
flowchart LR
    A[AI answer] --> B[Extract claims]
    B --> C[Find relevant<br/>manifest facts]
    C --> D{Entailment check}
    D -->|contradicts| E[Hallucination<br/>with quote and fact]
    D -->|supports| F[Accurate]
    D -->|no evidence| G[Unverified:<br/>review queue]
```

**The third outcome matters.** A claim missing from the manifest is *unverified*, not false. Showing it separately avoids false accusations and tells the customer which facts to add.

**Manifest changes needed.** Plain strings are too weak. Each fact should carry a subject, predicate, value, source URL, validity dates, and severity if wrong. Validity dates separate *outdated* answers ("the CEO is X", true until March) from *invented* ones, which need different responses.

### 2.2 Repeated sampling and honest intervals

**Evidence: strong for the statistics, moderate for the size of the variation.**

[SparkToro's study](https://sparktoro.com/blog/new-research-ais-are-highly-inconsistent-when-recommending-brands-or-products-marketers-should-take-care-when-tracking-ai-visibility/) (January 2026) ran 12 prompts 2,961 times across ChatGPT, Claude and Google. ChatGPT and Google returned the same brand list twice less than 1% of the time. The authors reject single-run ranking position as a metric, but consider the *percentage of answers that mention a brand* reasonable when prompts are repeated. The study is not peer-reviewed and was done with an AI-tracking vendor, which it discloses.

**What sample size buys** (calculated here, assuming independent answers):

| Answers sampled | Chance of seeing an error that occurs 5% of the time | …10% of the time | Highest true rate still plausible after zero errors (95%) |
|---:|---:|---:|---:|
| 5 | 23% | 41% | 45% |
| 10 | 40% | 65% | 26% |
| 30 | 79% | 96% | 9.5% |
| 50 | 92% | 99% | 5.8% |
| 100 | 99% | >99% | 3.0% |

- With four prompts a day, an error present in 10% of answers is missed about two days out of three.
- "No hallucinations found" after 10 answers is compatible with a true rate of up to 26%. The interface should say so.
- Detecting a rise from 10% to 20% needs about **200 answers per period** (80% power, 5% significance). A rise from 10% to 30% needs about 62.

**How to compute it**

- **Wilson intervals** for a single rate. They behave well with small samples and rates near zero.
- **Clustered errors.** Ten answers to one prompt are not ten independent facts. [Miller](https://arxiv.org/abs/2411.00640) recommends clustered standard errors and finds them up to about three times larger than naive ones.
- **Hierarchical Bayesian models** when data is scarce. [HiBayES](https://arxiv.org/abs/2505.05602), from the UK AI Security Institute, models nested evaluation data. For us the levels would be brand, topic, prompt and model, so new customers borrow strength from existing data. [Bowyer et al.](https://arxiv.org/abs/2503.01747) warn against standard large-sample formulas below a few hundred points.

**Cost.** At the GPT-4o prices in the code, a full 512-token answer costs about $0.008, so the current $2.00 daily cap allows roughly 250 answers *across all brands*. Repeated sampling needs a per-brand budget, cheaper models for screening, and more samples only where the interval is still too wide to decide.

### 2.3 Detector calibration

**Evidence: strong.**

Any automatic judge makes mistakes, and those mistakes bias the reported rate. For example, if a detector catches 85% of real errors and correctly clears 90% of good answers, an observed rate of 20% corresponds to a true rate of about **13%**.

- [Lee et al.](https://arxiv.org/abs/2511.21140) (ICML 2026) correct the rate with a human-labelled set and give intervals that include calibration uncertainty.
- [Prediction-powered inference](https://arxiv.org/abs/2301.09633) (*Science*, 2023) combines a few human labels with many automatic ones and remains valid whatever the model's quality.
- [Chen et al.](https://arxiv.org/abs/2601.05420) identify conditions where the second approach is more precise.
- [Fiedler](https://arxiv.org/abs/2605.06939) warns that sharing one calibration across compared models can even reverse the conclusion. **Calibrate per AI model** before publishing any "GPT versus Gemini" comparison.

**Action.** Build a labelled set of about 300 claims, starting with the cases in section 1, and add a "correct / incorrect" button to each alert. Alert feedback alone is a biased sample, so also label a random sample of answers that were *not* flagged.

### 2.4 Replacing or repairing the Perception Score

**Evidence: moderate.**

[Steck et al.](https://arxiv.org/abs/2403.05440) show that cosine similarity of learned embeddings can give arbitrary results in some models, and they caution against using it blindly. Their analysis covers linear models, so it is a warning here, not proof. Combined with the negation problem in 2.1, a mention saying "unreliable" may score *high* on reliability.

**Recommendation**

1. **Primary metric: measured from AI answers.** For each topic, the share of answers that describe the brand positively, negatively or not at all, with an interval. A customer can verify it by reading the answers.
2. **Secondary metric: contrast axes.** Score text on the direction between opposite descriptions ("reliable" minus "unreliable") instead of closeness to one description. Validate against human labels before release.
3. **Rename the current SPS** to something like "media association" and keep it separate from AI perception.

### 2.5 Consistency as a diagnostic

**Evidence: strong for the method, with a limit that matters here.**

[Semantic entropy](https://www.nature.com/articles/s41586-024-07421-0) (*Nature*, 2024) groups repeated answers by meaning and measures how scattered they are. High scatter suggests the model is making things up.

The authors state that it does not cover models that are *consistently* wrong, for example because of bad training data. That may be the more harmful case for a brand, so use consistency to **explain** an error, never to clear an answer:

| | Answers agree | Answers scatter |
|---|---|---|
| **Contradicts manifest** | Entrenched error. Look for a source to correct | Guessing. Publish clearer facts |
| **Matches manifest** | Healthy | Fragile. Watch it |

The repeated samples from 2.2 can be reused. The original method costs 5–10 times a single answer, and a [later estimator](https://arxiv.org/abs/2504.03579) reports needing 47% fewer samples on average. [Semantic entropy probes](https://arxiv.org/abs/2406.15927) are cheaper but need the model's internal states, which commercial APIs do not expose.

## 3. New features

### 3.1 Source tracing: "where did the AI get this?"

**Evidence: strong that the problem exists.** Search-enabled assistants cite pages, but the citations are unreliable. The [Tow Center](https://www.cjr.org/tow-center/we-compared-eight-ai-search-engines-theyre-all-bad-at-citing-news.php) found more than 60% incorrect answers across eight tools in a news-citation test (March 2025).

**Feature.** Probe search-enabled models, store the cited URLs, and run the same entailment check between each false claim and its cited page. The result separates two cases:

- **The page says it:** contact the publisher, or correct your own page.
- **The page does not say it:** the AI invented it. Report it to the provider with evidence.

This turns an alert into an action. Neo4j fits well: `(Claim)-[:CITED_FROM]->(Source)` reveals one page feeding errors to several models.

### 3.2 Correction tracking: "did our fix work?"

**Evidence: strong for the method, weak that any given content tactic works.**

The [original GEO paper](https://arxiv.org/abs/2311.09735) reported visibility gains of up to 40%. A [2026 survey of 45 studies](https://arxiv.org/abs/2607.14035) concludes that content can change how an *already retrieved* page is used, but that no reviewed technique shows a stable, cross-platform effect on being discovered. A newer study ([2603.09296](https://arxiv.org/abs/2603.09296), as [reported in the trade press](https://searchenginejournal.com/the-top-geo-tactics-from-2024-stopped-working-keyword-stuffing-now-beats-them/600423)) found much smaller gains from adding statistics or citations. Supplying the specific missing fact and fixing page readability helped more.

**Feature.** The customer records a correction, and hallucin8 measures the error rate before and after against comparison questions that should not change. Use difference-in-differences or [synthetic control](https://en.wikipedia.org/wiki/Synthetic_control_method), and report "no measurable effect" when that is the result.

**This also constrains the backlog.** The planned "What should I publish to improve SPS?" API should not promise a lift. A defensible version says: "These four facts are missing or unclear on your site, and AI answers get them wrong." There is likewise no good evidence for `llms.txt`: the only test found is a [small vendor test](https://geolinks.ai/blog/llms-txt-honest-data-2026/) that saw no significant difference.

### 3.3 Incident evidence pack

**Evidence: moderate. Legal developments are unsettled, and this is not legal advice.**

- In May 2026 a Munich regional court reportedly granted a preliminary injunction against Google, treating AI Overviews as Google's own statements. Google said it would appeal. This rests on [one press report](https://www.techtimes.com/articles/318489/20260616/google-ai-overviews-defamation-ruling-ends-search-safe-harbor-every-ai-answer-engine.htm), and the decision was not checked.
- In *Wolf River Electric v. Google* (Minnesota), a company claims at least $110M over a false AI statement. As of November 2026 there was [reportedly no ruling on the merits](https://settlementinsight.com/wolf-river-electric-lawsuit).

**Feature.** A one-click export per incident: exact prompt, full answer, model version, timestamp, cited pages, contradicted fact with proof, observed frequency with interval, and a log of notices sent. Chain records with SHA-256 hashes and add an external timestamp (RFC 3161) so later edits are detectable. The existing audit log and PDF reports are a good base. Have counsel review the format before marketing it as evidence.

### 3.4 Drift alerts that do not cry wolf

**Evidence: strong for the statistics, moderate for this use.**

Checking six topics on four models every day means 24 tests. At the usual 5% level, that gives a **71% chance of at least one false alarm per day** if the tests are independent and nothing has changed. Fixed thresholds have a similar problem.

- **Change detection:** [e-detectors](https://arxiv.org/abs/2203.03532) and [confidence sequences](https://arxiv.org/abs/2210.01948) stay valid under continuous checking and control how often false alarms occur. CUSUM charts are a simpler start.
- **Many tests at once:** control the false discovery rate across brands, topics and models (Benjamini–Hochberg).
- **"Was it us or the model?"** [Log-probability tracking](https://arxiv.org/abs/2512.03816) (ICLR 2026) detects very small model changes with one-token requests, at about 1,000 times lower cost than earlier audits, but only where the API returns log-probabilities. Elsewhere, ask a fixed set of neutral control questions. If the controls shift too, the model changed.

The resulting alert is far more useful: *"Error rate on pricing rose from 8% to 21%. Control questions also shifted: likely a model update."*

### 3.5 Realistic coverage: prompts, interfaces and languages

- **Prompts.** In the SparkToro study, 142 people wrote very different prompts for the same need (average similarity 0.081). Four fixed templates cannot represent customers. Build a prompt set from sales calls, support tickets and search queries, keep a fixed core for trends, and rotate the rest. **Evidence: moderate.**
- **API versus app.** Several studies find that ChatGPT's API and web app name different brands and sources. [Academic work on news](https://the-decoder.com/chatgpts-news-picks-swing-wildly-depending-on-whether-you-use-the-web-interface-or-the-api/) and [vendor comparisons](https://surferseo.com/blog/llm-scraped-ai-answers-vs-api-results) agree on the direction but not the size. Label every result "API", test search-enabled modes, and check provider terms before automating any web interface. **Evidence: moderate.**
- **Languages.** Models can [contradict themselves across languages](https://arxiv.org/abs/2505.21999), and [larger models were not more consistent](https://arxiv.org/abs/2310.10378). Spanish and English monitoring from one manifest is a credible differentiator, and multilingual entailment models support it. Note that VADER, used today, is built for English. **Evidence: strong that the problem exists.**
- **Fair benchmarks.** LLMs [tend to favour global brands](https://aclanthology.org/2024.emnlp-main.707) (EMNLP 2024). Compare a local brand with similar brands, not only with the market leader. **Evidence: strong.**

### 3.6 Manipulation watch

**Evidence: strong that the threat exists.**

Microsoft reported in February 2026 that [31 companies had hidden instructions](https://www.microsoft.com/en-us/security/blog/2026/02/10/ai-recommendation-poisoning/) in "Summarize with AI" buttons, telling assistants to favour them. Separate research shows that [hidden text on web pages](https://arxiv.org/abs/2406.03589) can steer AI search results.

**Feature.** Scan the customer's own site, and pages cited in AI answers, for hidden instructions. This fits the "Brand Safety" positioning and the project rule against manipulation. Report a suspicious page as a *finding to investigate*, because intent and authorship are hard to prove.

**Internal risk.** The same attack applies to us: scraped mentions and AI answers are untrusted input to any LLM judge. Keep them separate from instructions, require structured output, and give the judge no tools.

## 4. Priorities

Impact and effort are judgements, not measurements. Effort: S = contained change, M = several components, L = new subsystem.

| Phase | Work | Impact | Effort | Depends on |
|---|---|---|---|---|
| **0. Repair** | Move to supported models, before **2027-01-14** | Critical | S | — |
| | Make on-demand scans call the prober | High | S | — |
| | Separate competitor scores and stop using single-mention scores as brand scores | High | S | — |
| | Align the docs with the SPS formula, SPS meaning and Claude support | Medium | S | — |
| **1. Trust** | Structured manifest facts | High | M | — |
| | Claim extraction and entailment check (2.1) | Very high | M | Manifest |
| | Repeated sampling and intervals (2.2) | Very high | M | Phase 0 |
| | Labelled set and calibration (2.3) | High | M | Claim check |
| **2. Action** | Source tracing (3.1) | Very high | M | Claim check |
| | Drift alerts and control questions (3.4) | High | M | Sampling |
| | Incident evidence pack (3.3) | High | S–M | Claim check |
| | Answer-based perception metric (2.4) | High | M | Sampling |
| **3. Differentiate** | Correction tracking (3.2) | High | L | Sampling, history |
| | Multilingual monitoring (3.5) | High | M | Claim check |
| | Manipulation watch (3.6) | Medium | M | Source tracing |

### First experiment

Before building Phase 1, test its main assumption at low cost:

1. Collect 300 claims from real AI answers about 5–10 brands. Two people label each one supported, contradicted or unverified.
2. Compare the current classifier, a small entailment model, and an LLM judge.
3. Measure precision, recall, cost per 1,000 claims, and agreement between the two people.
4. **Adopt the claim pipeline if** it reaches at least 90% precision on contradictions with clearly better recall than today. If the two people often disagree, fix the manifest format first.

The 90% bar is a proposal. Set it with a customer, based on how many false alerts they would tolerate.

### Not recommended now

| Idea | Why not |
|---|---|
| Graph neural networks for hallucination scoring | No labelled data to train them, and results would be hard to explain |
| 3D vector map | Attractive, but it visualises a score that does not yet measure AI perception |
| Public "AI Brand Visibility Index" | Publishing uncalibrated rankings of 500 brands is a reputational risk. Revisit after 2.2 and 2.3 |
| Formal guarantees such as [conformal factuality](https://arxiv.org/abs/2402.10978) | Promising, but the guarantee can fail when inputs change, and AI models change often. Revisit with a mature labelled set |

## 5. Competitive position

**Evidence: weak.** This rests on comparison blogs, several from vendors, that contradict each other.

Most tools in this market are described as measuring *visibility*: how often a brand appears. [One comparison](https://www.get-ryze.ai/blog/ai-hallucination-tracking-tools-brands-2026) ranks tools for hallucination tracking, and Scrunch is the one most often credited with it. So detection alone is no longer unique.

A more defensible position is **auditable accuracy**: every finding backed by a quote, a verified fact, a source and an error margin. No vendor claims were tested, so try the leading products before using this in sales material.

## 6. Open questions

- How often are real brand errors entrenched rather than random? This decides the value of source tracing versus better sampling.
- How closely do API answers match what customers see in the apps, for our customers' sectors?
- Who maintains the manifest? A stale manifest creates false alerts, so it may need its own review reminders.
- Do provider terms allow the planned volume and use of outputs? This was not reviewed.

## Sources

Other sources are linked where they are cited.

1. [OpenAI: Deprecations](https://developers.openai.com/api/docs/deprecations). `gpt-4o` and `gpt-4o-mini` shut down on 2027-01-14, with `gpt-6-luna` as the listed replacement.
2. [Google: Gemini API changelog](https://aistudio.google.com/docs/changelog). `gemini-1.5-pro` shutdown entry dated 2025-09-29. This was read through an automated page summary, and third-party trackers give slightly different dates, so confirm it with a test call.

**Method.** Code review of the repository, a local run of the current classifier, sample-size calculations, and web research on 2026-12-22. Sample-size figures use exact binomial probabilities and the standard two-proportion formula.
