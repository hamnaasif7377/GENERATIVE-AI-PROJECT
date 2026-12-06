# Plan2Walk Investor Pitch

**Elevator pitch:** Plan2Walk turns a chat prompt or a 2D floor plan into a validated, editable 3D walkthrough in minutes, so homeowners and small builders can see, change, and approve a home before construction starts.

---

## Slide 1 — Title

**Plan2Walk**
**Describe your home. Walk through it before it's built.**

- Hamna Asif · Ayesha Noor
- AI-4009 Generative AI
- Supervisor: Dr. Akhtar Jamil

---

## Slide 2 — The Problem

- 2D plans are hard for clients to read; space and proportions are unclear.
- 3D renders are expensive and slow; every revision repeats the cost.
- Small builders and homeowners in Pakistan rely on one-page draftsman plans.
- Mistakes surface late, when changes are costly.

**Result:** slow approvals, rework, and lost trust.

---

## Slide 3 — The Solution

- Start with chat or upload an existing plan.
- AI proposes a 2D layout.
- Deterministic code checks geometry and builds the wall graph.
- Get an instant browser 3D walkthrough.
- Refine in chat; export or share.

**Core design rule:** AI proposes. Deterministic code validates and builds.

---

## Slide 4 — How It Works (The Tech)

- **AI layer:** LLM writes layout; VLM reads plans; edit agent selects typed tools.
- **Deterministic layer:** wall graph, validator/repair, 3D builder.
- **Guardrail:** AI never writes 3D geometry directly.
- **Why it matters:** fewer hallucinations, editable plans, repeatable output.

**Measured proof:** 92.7% generation valid after repair; 98/100 plans read with 98% valid import; 86.4% edit success.

---

## Slide 5 — Target Market

- **Primary:** homeowners planning or building; small builders and contractors; property agents.
- **Secondary:** architects and interior designers needing fast first drafts.
- **Beachhead:** one or two local builders for a free pilot.
- **Expansion:** housing schemes, real-estate groups, white-label embeds.

**Market reality:** Pakistan's informal construction market still runs on paper plans and low 3D adoption.

---

## Slide 6 — Competition

- **Architects/studios:** high quality, but slow, expensive, and revision-heavy.
- **Planner 5D / Floorplanner:** easy 3D, but manual drawing, no automatic plan import, limited chat control.
- **Manual CAD:** precise, but expert-only and no AI understanding.
- **Plan2Walk:** chat/upload → validated 2D → 3D walkthrough; fast, low-cost revisions.

**Our edge:** we validate geometry, not just visualise it.

---

## Slide 7 — Business Model

- **B2C freemium:** free designs with a watermark; pay-per-design or monthly plan.
- **B2B:** builder/agent subscriptions; batch processing; white-label 3D embed.
- **Land-and-expand:** free pilot → paid seats and usage.
- **Revenue hypothesis:** per-design fee plus monthly SaaS; validate in pilot.

**Low marginal cost:** $0.00008–$0.00044 per AI request.

---

## Slide 8 — Costs & Funding

- **Course prototype:** $0/month on free tiers.
- **Pilot:** about 300 designs and 3,000 edit commands per month.
- **Indicative monthly cost: $20–$145.**
  - Hosting: $0–20
  - Model API: $15–40
  - Optional GPU: $0–60
  - Storage/domain: $5–15
  - Frontend/monitoring: $0–10
- **Funding ask:** $25,000 seed for a 12-month runway: two paid pilots, local plan data, model/API, and part-time support.

**Why now:** capital-light pilot, real usage data, clear path to paid builder subscriptions.

---

## Slide 9 — Team

- **Hamna Asif — AI & Research Lead:** prompts, VLM, edit agent, evaluation.
- **Ayesha Noor — Backend & Geometry Lead:** wall graph, validator, FastAPI, Three.js.
- **Dr. Akhtar Jamil — Supervisor:** AI-4009 Generative AI.

**Two builders, one working MVP, one research question.**

---

# Lean Canvas

| Box | Content |
| --- | --- |
| **Problem** | 2D plans are hard to visualise; 3D renders are slow and expensive; revisions cause rework; small builders and homeowners are underserved. |
| **Solution** | Chat/upload → AI layout or plan reading → deterministic wall graph + validation/repair → 3D walkthrough → chat edits → export/share. |
| **Key Metrics** | Designs per month; % plans valid with no manual repair; time to first 3D view; edit success; repeat usage; paid conversion. Current proof: 92.7% generation valid, 98% import valid, 86.4% edit success. |
| **Unique Value Proposition** | Describe or upload a plan; get a validated, editable 3D walkthrough in minutes — geometry checked by code, not guessed by AI. |
| **Unfair Advantage** | Validated layout schema and CubiCasa5K conversion pipeline; measured AI/deterministic split; tested edit toolset; local plan/requirement dataset; early builder relationships. |
| **Channels** | Direct builder pilots; real-estate groups; builder associations; social media; white-label embed; referrals. |
| **Customer Segments** | Primary: homeowners, small builders/contractors, property agents. Secondary: architects and interior designers. Beachhead: local builders. |
| **Cost Structure** | Hosting, model API, optional GPU, storage/domain, support, data labelling. $0 now on free tiers; $20–$145/month for the pilot tier. |
| **Revenue Streams** | Freemium; pay-per-design; monthly builder/agent subscription; batch processing; white-label embed. |

---

## Appendix — Numbers to Remember

- Generation: 92.7% geometry-valid after repair.
- Import: 98/100 plans read; 98% valid after repair.
- Edit: 86.4% success; 100% tool and argument accuracy.
- Cost: $0.00008–$0.00044 per AI request.
- Pilot cost: $20–$145 per month.
