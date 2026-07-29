# Part 3.2 — Secrets/API Keys & Part 3.3 — Rollback Plan

## Secrets handling

**Principle: no long-lived credentials in GitHub at all if avoidable, and
nothing in code/config either way.**

1. **OIDC federation over static keys (preferred).** The workflow uses
   `aws-actions/configure-aws-credentials` with `role-to-assume` +
   `permissions: id-token: write` — GitHub issues a short-lived OIDC token,
   the cloud provider's trust policy exchanges it for temporary credentials
   scoped to that repo/branch. There is no `AWS_ACCESS_KEY_ID` stored
   anywhere, so there's nothing to leak, rotate, or accidentally commit.
   (Azure and GCP have equivalent OIDC actions if the target isn't AWS.)

2. **Where OIDC isn't available** (third-party SaaS APIs, registries without
   OIDC support): use **GitHub Encrypted Secrets** scoped to a specific
   **Environment** (`staging`), not repo-wide secrets. Environment-scoped
   secrets can require manual approval and only unlock for jobs that
   reference that environment (`environment: name: staging` in the
   workflow) — a PR from a fork can't read them.

3. **Never** put secrets in: repo files, `.env` files committed to git, echo
   statements/logs (mask explicitly if a value could leak into stdout via
   `::add-mask::`), or build args baked into a Docker image layer (use
   runtime env injection / a secrets manager fetch at container start
   instead, since image layers can be pulled and inspected).

4. **Least privilege + rotation**: the assumed IAM role/service principal
   for staging deploys gets exactly the permissions needed (push to one
   ECR repo, update one ECS service) — not account-admin. Rotate any
   static secrets on a schedule and immediately on any suspected exposure
   (e.g., a secret accidentally logged or a fork PR that tried to exfiltrate
   `secrets.*` — GitHub blocks secrets from being passed to fork PR
   workflows by default, but don't rely on that as your only control).

5. **Separate staging vs. production secrets entirely** — different roles,
   different registries, different environment blocks — so a staging
   compromise can't touch production credentials.

## Rollback plan — first 5 minutes if a deploy breaks production

Assumes deploys are tagged by commit SHA (as in the workflow above), so
"previous known-good" always has a concrete, immutable reference.

**Minute 0-1: Stop the bleeding, don't diagnose yet.**
- Immediately roll traffic back to the last known-good SHA/image tag
  (`kubectl rollout undo`, re-point the ECS service to the previous task
  definition revision, or re-deploy the previous tagged image) — this is a
  single command if the deploy step is SHA-tagged, which is exactly why
  the workflow above tags images by `github.sha` rather than `latest`.
- If a full rollback isn't instantly available (e.g. a DB migration is
  involved), the first move is **traffic-level mitigation**: flip a feature
  flag off, or shift the load balancer / router back to the previous
  healthy target group — don't wait on a rebuild.

**Minute 1-3: Confirm the rollback actually worked.**
- Hit the health/smoke endpoint the same way CI does
  (`curl --fail .../health`) against production, not staging.
- Check error rate / latency dashboards return to baseline — a rollback
  that "deployed successfully" but didn't fix the symptom means the actual
  cause wasn't the last deploy (bad rollback target, or the issue is
  downstream — e.g. a DB migration that already ran and isn't reverted by
  rolling back application code).

**Minute 3-5: Communicate and freeze.**
- Post in the incident channel: what broke, what was rolled back to,
  current status — before root-causing. Stakeholders need "we're stable
  again" fast, not a full explanation yet.
- **Freeze further deploys to production** (branch protection / manual
  approval gate) until the bad change is understood, so nobody re-merges
  the same break while you're investigating.

**After minute 5**: root-cause with the Part 2 methodology (logs, trace IDs,
diffing the broken deploy against the last good one), write a
regression test that would have caught it, and only then re-attempt
forward-deploying the fix — never re-apply the same change "to see if it
was a fluke."
