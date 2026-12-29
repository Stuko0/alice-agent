# Incident Response Runbook (template)

Adapt to your organization before use. Do not paste secrets or personal data
into tickets or chat.

## 1. Triage
- Record detection ID, timestamp, affected actor/service and evidence path.
- Confirm the event against raw audit logs (`AuditLog` chain hash intact?).
- Classify severity using the rule level + data sensitivity of the target.

## 2. Containment
- Revoke or rotate the affected credential (do not just delete the log).
- Disable the compromised integration/allowlist entry or isolate the workload.
- Preserve evidence (read-only snapshot of logs and configs).

## 3. Eradication & Recovery
- Remove malicious skills/packages/dependencies; pin to known-good versions.
- Patch the root cause and re-run `secure-diff-review` + `ast10-skill-review`.
- Restore service from verified artifacts; monitor for recurrence.

## 4. Post-incident
- Write a blameless timeline with detection gap and mitigation owner.
- Update detection rules and threat model from `threat-model-project`.
