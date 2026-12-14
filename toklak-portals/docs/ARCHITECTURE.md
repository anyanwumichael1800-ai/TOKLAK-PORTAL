# Architecture

## Shape

One Django project (a **modular monolith**), one Postgres database (Supabase), deployed as one Render web service. No microservices: the project's scale doesn't need them, and one deployable is far easier to run.

```
config/            settings, root URLs, WSGI
apps/
  core/            shared services: audit log, integration registry, email, health check, base models
  tenants/         School (the tenant) + TenantMiddleware
  accounts/        User, Role, Permission, Membership, Invitation; membership rules (services.py); settings screens
  navigation/      registry of the 30 modules, permission-aware sidebar, "not yet built" pages
  dashboard/       role-aware dashboard
  platform_admin/  Super Admin Console (/platform/)
templates/         server-rendered HTML (one design system, shared layouts)
static/            toklak.css design tokens/components; vendored Alpine.js
tests/             automated tests
```

Frontend: server-rendered Django templates + small Alpine.js sprinkles (HTMX planned where partial page updates help). No separate SPA.

## Shared services (modules must reuse these, never re-implement)

| Concern | Where | How to use |
|---|---|---|
| Tenant resolution | `apps/tenants/middleware.py` | Read `request.school` and `request.membership`. Never take a school id from the request. |
| Tenant-owned data | `apps/core/models.py` → `TenantScopedModel` | Subclass it; query with `Model.objects.for_school(request.school)`. |
| Authorization | `apps/accounts/decorators.py` | `@school_required`, `@require_perm("finance.view")`, `@platform_admin_required`. In code: `request.membership.has_perm(code)`. |
| Membership rules | `apps/accounts/services.py` | All joins/removals/role changes go through here. |
| Audit logging | `apps/core/audit.py` | `audit.record("module.action", request=request, target=obj, summary="…")`. Secret-looking keys are redacted. |
| Integrations | `apps/core/integrations.py` | `is_configured("paystack")` before using a provider; never read secrets elsewhere. |
| Email | `apps/core/email.py` | `send_email(to, subject, text)` → returns True only if Resend accepted it. |
| Navigation | `apps/navigation/registry.py` | Flip a module's `status`/`url_name` when it ships. |

Still to add as their phases arrive: notification service (D), file storage on Supabase Storage with signed URLs (E/G), workflow/approval engine (E), AI tool layer (G), reporting (I), entitlement engine (F).

## Tenancy model

- `School` is the tenant. A `User` can belong to several schools through `Membership` (one role per school).
- The active school id lives **only in the server-side session**. `TenantMiddleware` re-checks on every request that the user has an *active* membership in an *active* school; otherwise `request.school` is `None`.
- Every school-scoped lookup filters by `request.school`, so a guessed id from another school returns 404.
- Suspended schools: members are redirected to a "suspended" page.

## Authorization model

- `Permission` rows (`<module>.view` for each module plus action codes like `users.manage`) are seeded from the registry by `sync_permissions`.
- `Role` is **per school**; system roles are copied from `ROLE_TEMPLATES` when a school is provisioned, so each school can later customise its roles without code changes.
- Navigation shows only modules whose `.view` permission the role has; views enforce the same codes server-side.
- Super Admin access is a separate flag (`User.is_platform_admin`), never granted through school roles.

## Database security on Supabase

Django connects as the database owner and enforces tenant isolation in the application layer (above). Because Supabase also exposes the `public` schema through its Data API, `harden_supabase` enables Row Level Security on every table with **no policies**: the `anon`/`authenticated` API roles see nothing, while Django (table owner) is unaffected. Verified on Postgres 16: an `anon` role with SELECT grants reads 0 rows.

## Decisions

| # | Decision | Why |
|---|---|---|
| D1 | Django + server-rendered templates (HTMX/Alpine) instead of the spec's Next.js | Product owner's choice; one codebase, simpler hosting. |
| D2 | Supabase used as managed Postgres via `DATABASE_URL`; Supabase Auth not used | Django auth already provides sessions, hashing, password reset; avoids two user stores. |
| D3 | Five sign-up doors: Head Admin (registers school), Admin (Head Admin's invite link), Teacher (teacher code), Staff (a join code per staff role, 0.9.6), Parent (email invitation) | Product owner's rules. Parents can't self-join, to protect children's data. |
| D4 | Head Admin cannot be removed or changed; only Head Admin removes/changes Admins; nobody manages themselves | Product owner's rules, enforced in `services.check_can_manage` and by a DB constraint (one head per school). |
| D5 | Admin invite link visible only to Head Admin (`join.admin_link`); teacher code visible to Head Admin and Admins | Otherwise any Admin could mint more Admins. It's a DB permission, so it can be changed per school. |
| D6 | Super Admin Console at `/platform/`, outside school navigation | Spec §5.30. |
| D7 | Database cache (not Redis) for throttling | Shared across Gunicorn workers with no extra paid service. Revisit if load grows. |
| D8 | Alpine.js vendored locally, no CDN | Works offline/behind restrictive networks; no third-party script at runtime. |
| D9 | Money as integer kobo (`BigIntegerField`), formatted by the `naira` filter | No float rounding; Paystack also uses kobo. |
| D10 | Plan entitlement checked in middleware by URL prefix → module, in addition to role permissions | One server-side gate for every page, including ones added later under `/app/ops/<module>/`. |
| D11 | OpenAI called over plain HTTPS (`requests`), no SDK | Fewer dependencies; easy to mock; model chosen by `OPENAI_MODEL`. |
| D12 | AI may only *propose* changes; people confirm | Spec rule: consequential actions need explicit confirmation; permissions re-checked at execution. |
| D13 | Operations modules (Phase H) built on one declarative section framework (`apps/ops/sections.py`) | Consistent permissions, scoping, auditing and tenant-safe forms across 11 modules with little code. |
| D14 | Staff join codes (`apps/accounts/joincodes.py`): one platform-unique code per role (`DRV-7K2P`), off until turned on, approval on by default; never for Head Admin, Admin, Parent, Student or any role holding `users.manage`, `roles.manage`, `school.settings`, `join.*`, `subscription.manage` or `integrations.view` (re-checked at join and at approval). Teacher code value stays in `School.teacher_join_code`. Waiting members use `Membership.status = pending`, which every access check already treats as "no access" (all checks require `active`). | Lets any staff role self-join without opening a path to admin powers; 4 random characters are guessable only with the rate limit and approval in place, so approval is the default. |
