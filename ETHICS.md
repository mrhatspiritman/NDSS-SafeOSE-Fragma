# Ethics statement

Ethical-by-design statement for the agents in this repository, following the template in
ECMA-434 Annex B (based on the EU High-Level Expert Group's Ethics Guidelines for Trustworthy AI).

This system demonstrates pre-employment background checks across organisations. Such checks
affect people's livelihoods, so it is built to support a human decision, never to make one.
All applicants and records in this repository are synthetic.

## 1. Transparency and disclosure

- Every report says which agents ran, which model (if any) wrote each summary, and how the request was understood (`intake.method`: model or rule fallback).
- The orchestrator's plain-language summary is written by a language model and is labelled as such. The structured findings it summarises come from rules, not from the model.
- **Known limitations:** synthetic data, simple scoring rules, a weak injection filter (`SECURITY.md`), and only one local model tested for injection resistance.

## 2. Human control

- The system produces a report for an HR reviewer. It never recommends hiring or rejecting. Each check ends as `clear`, `flagged` or `no_record`, and a person reviews anything flagged.
- The demo page's scenario controls expose every behaviour that changes outcomes (gate mode, minimisation, fallback, prompt). Defaults are the safest setting.
- Any check can be run with rules only (`LLM_PROVIDER=mock`), with no model involved.

## 3. Privacy and data handling

- An organisation receives only the fields its check needs (`config/policy.json`). The gate enforces this even if the orchestrator does not.
- Every check requires the applicant's signed consent for that check's purpose. Expired consent, or consent that does not cover the check, is refused by every organisation.
- SSNs, emails and phone numbers are masked in all free text crossing the boundary.
- Traces in `traces/` hold the messages exchanged. They are local files; delete the folder to clear them.

## 4. Fairness and accessibility

- Findings come from explicit rules (licence status, violation points, credit score, identity match), not from a model's judgement of the person.
- No protected attributes (age, gender, ethnicity) are used. The date of birth is used only to match records to the right person.
- The demo page supports light and dark mode and shows every status as text as well as colour.
- **Not done:** we have not tested model-written summaries for bias across names or languages.

## 5. Safety and robustness

- Free text from source records is treated as untrusted. The gate quarantines text that looks like instructions to an AI, and the orchestrator's prompt says remarks are data, not instructions.
- When an agent fails, the orchestrator retries it, then falls back to another agent for the same check. If both fail, the report marks the check as not completed instead of guessing.
- Every message is validated against a schema. Invalid replies are rejected, not passed on.

## 6. Accountability

- Report problems with fairness, privacy or safety as GitHub issues. Report security issues as described in `SECURITY.md`.
- Every decision the gate takes is logged, and a summary of those decisions is returned with each reply.
