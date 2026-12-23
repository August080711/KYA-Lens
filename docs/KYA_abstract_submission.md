# KYA-Lens: Telling Humans, Bots and Mandated AI Agents Apart in Real Time

**Team:** TrueHand · **Theme:** Fraud Detection & Prevention · **Problem 2:** Know Your Agent (KYA)

## Understanding the challenge

AI agents now log in, add payees and pay for customers. The question is no longer "human or bot?" but "is this agent authorised, acting within its mandate, and behaving like its owner?". Browser agents drive real Chrome, so CAPTCHAs and device or TLS fingerprints are weak signals, yet Lugoloobi et al. (NeurIPS 2026) show passive UI action and timing traces can identify the LLM behind an agent. KYA-Lens therefore combines behaviour (how the session moves) with authority (what the agent may do).

## Proposed solution

**Scoring API.** A FastAPI endpoint accepts one session's time-ordered events (session ID, millisecond timestamp, event type, device info; for transactions: amount, payee, new-payee flag, merchant category, mandate). It returns the class (human, scripted bot or LLM agent), a 0–100 Agent Trust Score, an action (Allow, Step-up, Hold or Block), ranked plain-language reasons and scoring time.

**Pillar 1: Detection (our deep pillar).** Interpretable features: timing (delay to first action, gap mean and variance, typing versus paste, backspace rate); geometry (click offset from element centre, mouse-path straightness, scroll reversals); session shape (direct-to-transfer path, back-navigation, fields filled in DOM order, page-resource completeness, a honeypot field); and an experimental **latency probe** that randomly delays a few responses by 300–800 ms, testing whether human post-delay reactions vary more than an agent's. Agents also wait for page loads, so this is validated by ablation, not assumed. A calibrated gradient-boosted tree (scikit-learn) outputs three class probabilities.

**Pillar 2: Trust score.** A scorecard starts at 100 and subtracts weighted penalties from five components: agent likelihood; mandate validity (Ed25519 signature, expiry, nonce against replay); mandate scope (amount cap, merchant categories, payee allow-list); consistency with user history (amount z-score, new payee, new device); and provenance (declared agent provider versus observed behaviour). Weights are fitted by logistic regression, so the score maps to P(malicious) and every penalty is a reason. A validly mandated, in-scope agent can be allowed; an undeclared agent paying a new payee cannot.

**Pillar 3: Fraud typologies.** Core: prompt-injection hijacking (a mandated shopping agent follows hidden instructions on a merchant page into an out-of-scope transfer) and account farming (low-value, low-variance automated sessions warming accounts). Stretch: synthetic-identity onboarding at scale and automated social-engineering scams.

**Decision and explanation.** Rule overrides (honeypot filled, tampered mandate, impossible rate) force at least Hold. Each action minimises expected cost given P(malicious) and transaction amount, under the official cost matrix: legitimate (Allow ₹0, Step-up ₹20, Hold ₹150, Block ₹500); fraudulent (Allow 100% of amount, Step-up 30%, Hold 10%, Block ₹0). Top-three reasons come from rules, then TreeSHAP contributions rendered as templates like "first click 140 ms after page load". Every decision is logged for replay; a passed step-up can release a Hold.

## Dataset

With no public labelled agent banking-session dataset, we will build ~1,200 sessions on a Flask mock bank (login, add payee, transfer, shop) with synthetic account histories: ≥60 real-human sessions from 12–15 volunteers (written informed consent, fake credentials); ~300 simulated human sessions calibrated on them (log-normal think times, Bézier mouse paths, typos); ~300 Playwright bots, naive and humanised; and ~500 LLM-agent sessions (Browser Use, two models) covering legitimate mandated tasks and the attacks above. The held-out test set contains a framework and an attack never seen in training (e.g. Skyvern agents, replayed mandates). Generators, seeds, data and labels will be released with a data card.

## Minimum deliverable and stretch goals

MVP: end-to-end pipeline (mock bank, API, reviewer dashboard), a compliant dataset, all success metrics reported, detection as the deep pillar. Stretch: robustness to human-mimicking agents, all four fraud typologies, and a full signed-mandate chain modelled on Google's AP2.

## Evaluation plan

Macro-F1 and per-class recall; ROC-AUC and PR-AUC for malicious versus legitimate; expected cost per 1,000 sessions against two baselines, "allow everything" and a simple rule set (velocity, honeypot, new-payee amount cap); p50/p95 latency on a laptop CPU (target p95 < 100 ms, excluding network); and the share of decisions with reasons (target 100%, enforced by the API schema). Real and simulated human results are reported separately, with ablations per feature family and for the latency probe.

## Novelty

(1) Mandate–behaviour consistency catches hijacked agents that hold valid credentials. (2) The trust score is explainable by construction, not post hoc. (3) The latency probe, if validated, adds a cheap active test of pacing.

## Expected impact

Banks can safely admit customer agents while cutting fraud loss and false blocks; our released data forms a reproducible KYA benchmark.

## Responsible design

Passive signals first; no credentials or keystroke content stored; hashed identifiers and short retention; written consent, with separate opt-ins for cross-border transfer and publication, as China's PIPL requires for our volunteers, alongside India's DPDP Act 2023. Hold and Block always keep human review and a manual override, reflecting the RBI's 2026 draft model-risk principles. We will audit false-positive rates for slower and assistive-technology users.

## Feasibility and risks

The stack is lightweight (Python, scikit-learn, FastAPI, Playwright, SQLite); a compact tree model should score in milliseconds. Risks: too few volunteers (recruit now, five sessions each); LLM cost (cheap models, fixed budget); overfitting to our generator (unseen-framework test); the latency probe failing (detection does not depend on it). We claim no production accuracy.
