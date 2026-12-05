# API cost tracker

No provider prices are written here on purpose: prices change, and the spec forbids fabricated figures. Check each provider's pricing page when budgeting.

## Current usage by this build
| Provider | Used now? | What drives cost |
|---|---|---|
| Render | Yes (hosting) | Instance plan (`render.yaml` uses `starter`); bandwidth |
| Supabase | Yes (database) | Plan tier, database size, egress |
| Resend | Only if configured | Emails sent (invitations, password resets) |
| OpenAI | No | — (Phase G: tokens per model) |
| Paystack | No | — (Phase F: % per transaction) |

## Planned measurement (owner-only cost meter)
Phase G adds a `usage_records` table: provider, feature, quantity, unit, tenant, user, period, **measured** quantity vs **estimated** cost (clearly separated), with budgets and alerts. The cost meter will read it and is visible only to `PLATFORM_OWNER_EMAIL` with platform-admin rights.
