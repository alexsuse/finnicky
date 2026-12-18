# Finnicky agent working agreements

Read `docs/product-spec.md`, `docs/architecture.md`, and your issue in
`docs/work-plan.md` before implementation. Read `docs/api.md` for API work and
`docs/data-model.md` for persistence or financial logic.

## Coordination
- The coordinator may delegate independent implementation and review tasks.
- Use at most six implementation workers concurrently. Workers do not delegate.
- Implementation workers use separate worktrees provisioned by the orchestration tool.
- Do not start the implementation swarm until the foundation is integrated into a commit.
- The coordinator owns shared import/API contracts, migrations, dependency manifests,
  lockfiles, the work tracker, and the decision log. Propose changes before editing them.
- A worker edits only its assigned scope and returns a structured handoff using
  `docs/agent-workflow.md`. Do not rewrite other workers' changes.
- Scope conflicts and contract gaps go to the coordinator; routine internal choices
  do not require user approval.
- The coordinator integrates and verifies each change. A worker's completion alone
  does not close an issue.

## Financial invariants
- All monetary values are integer centavos; never use floating point for accounting.
- Reporting month is the statement due month, not purchase month or filename date.
- Spending = purchases + fees + IOF - refunds. Payments, prior balances, future
  installments, and financing offers are not spending transactions.
- Preserve raw date text; do not invent a purchase year for ambiguous installments.
- Preserve source provenance, duplicate-looking legitimate purchases, and manual edits.
- Never identify people solely from similar names or identify cards globally by last four digits.
- Imports with unexplained reconciliation differences require review and do not enter reports.

## Security and privacy
- Never commit real statements, extracted personal data, databases, or credentials,
  except real statements inside the encrypted private fixture bundle (D20). Never commit
  its key, its decrypted contents, or an expectations file in plaintext.
- Workers never set `FINNICKY_PRIVATE_TESTS`, read the private fixture key, or unpack
  the bundle; only the coordinator runs the private test, on the owner's machine.
- Do not put real financial data in test output, logs, issue bodies, or delegated briefs.
- Synthetic fixtures must be visibly identified as synthetic.
- Backend authentication protects every financial endpoint and original-file download.
- The initial demo accepts only built-in synthetic fixtures, binds to loopback, and
  must not be exposed to the network before the authentication issue is complete.
- Do not claim frontend route guards are access control.

## Verification
- Backend: `python -m pytest` and `ruff check .` from `backend`.
- Frontend: `pnpm typecheck` and `pnpm build` from `frontend`.
- End-to-end: `pnpm exec playwright test` from `frontend`; set `FINNICKY_E2E_PORT` to a
  free port when 8765 is taken by another checkout.
- Regenerate API artifacts with `python scripts/export_contracts.py` from the root
  and `pnpm generate:api` from `frontend` after API changes.
- Test financial behavior against independently specified fixture expectations.
- Record commands, outcomes, limitations, and follow-up issues. Never claim unrun checks passed.
