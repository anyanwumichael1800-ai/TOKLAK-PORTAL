# Known issues and limitations

| # | Issue | Impact | Plan |
|---|---|---|---|
| K1 | Not yet deployed to a live Render + Supabase project | Deploy steps are written and the build was tested locally on Postgres 16, but not on Render itself | Sprint 2, step 1 |
| K2 | ~~No email verification~~ | **Fixed in Sprint 5** (enforced once Resend is configured) | — |
| K3 | Emails (invitations, password reset) need `RESEND_API_KEY`; Resend delivery not tested with a live key | Without it, invitation links must be copied by hand; reset emails aren't sent (the app says so) | Add key, send a real test |
| K4 | ~~No role editor~~ | **Fixed in Sprint 5** | — |
| K5 | ~~No 2FA~~ | **Fixed in Sprint 5**; required for platform admins, recommended to Head Admins on their dashboard. Note: rotating DJANGO_SECRET_KEY resets everyone's 2FA | — |
| K6 | CSP added in Sprint 5, but scripts still allow `'unsafe-inline'`/`'unsafe-eval'` (inline handlers + Alpine) | Weaker than a strict CSP | Move handlers to files, use Alpine's CSP build (Phase J) |
| K7 | ~~Entitlements/subscriptions not built~~ | **Fixed in 0.8.0** | — |
| K8 | ~~Owner meter~~ | **Fixed in Sprint 5**; AI tokens measured since 0.8.0 | — |
| K9 | ~~Can't re-add removed members~~ | **Fixed in Sprint 5** (Restore) | — |
| K11 | ~~Teachers see whole directory~~ | **Fixed in Sprint 3** | — |
| K12 | ~~Free-text class~~ | **Fixed in Sprint 3** (real classes; one-click conversion of old labels) | — |
| K16 | ~~No promotion~~ | **Fixed in Sprint 4** | — |
| K20 | Report card "class average"/positions are computed live; no frozen snapshot at publication | If a published sheet is reopened and changed, the report changes too (history records why) | Consider snapshotting at publish |
| K21 | Whole-class printing added in Sprint 5 (browser Print → Save as PDF); no server-generated PDF files | Fine for printing; can't email PDFs automatically | Server PDFs later |
| K22 | ~~No character ratings~~ | **Fixed in Sprint 5** | — |
| K17 | ~~No edit window~~ | **Fixed in Sprint 5** (default 7 days, per school) | — |
| K18 | No timetable, period-by-period attendance or staff attendance (early departures fixed in Sprint 5) | Daily register only | Timetable later; staff attendance with HR (H) |
| K19 | ~~No absence notices~~ | **Fixed in Sprint 6** | — |
| K13 | ~~No merge tool~~ | **Fixed in Sprint 5** | — |
| K14 | Guardian invitations need an email address | Parents without email can't get a login yet | SMS/WhatsApp invitations once Termii/WhatsApp are configured |
| K15 | Student profile photos and document uploads not built yet (storage now exists) | — | Next batch |
| K23 | Messages refresh every 10 seconds (polling), not instant push | Fine for school messaging; slightly more server requests | Supabase Realtime later if needed |
| K24 | Voice notes and video in chats aren't supported (photos/PDFs are) | — | Later |
| K25 | Emails are plain text | Works everywhere, but unbranded | HTML templates later |
| K26 | Announcements can't be edited or recalled after sending | By design (they've been delivered); send a correction | — |
| K27 | Supabase Storage backend written to the documented REST API but **not tested against a live bucket** | First upload in production is the real test | Upload one photo right after deploying (DEPLOY_ONCE.md step 7) |
| K28 | With `FILE_STORAGE=local` on Render, uploads are lost on every redeploy | Render's disk is temporary | Always use `FILE_STORAGE=supabase` in production |
| K29 | Files are streamed through the app (not direct from storage) | Uses Render bandwidth; keeps files private and CSP strict | Signed direct URLs later if bandwidth matters |
| K30 | Photo consent per child isn't recorded; reviewers check manually | Reviewer prompt reminds them | Add a consent flag on Student |
| K10 | 1 of 30 modules is a "not yet built" page (Help & Documentation) | Clearly labelled | Phase J |
| K31 | Paystack integration tested only with simulated responses | First real payment is the live test | Test-mode payment right after deploy (DEPLOY_ONCE.md 4a) |
| K32 | OpenAI integration tested only with simulated responses | First real question is the live test | DEPLOY_ONCE.md 4b |
| K33 | Plan prices are the spec's *proposed* prices, not confirmed commercial prices | Shown to schools as-is | Set real prices at Super Admin → Plans before taking payments |
| K34 | Store sales share the school's receipt number sequence with fee receipts | Numbers are unique but skip (e.g. SALE/…/00002 after RCT/…/00001) | Separate sequence if schools ask |
| K35 | No online payment for school fees or store sales (client decision: fees are records only) | Parents pay at the bank/office; staff record it | Only if the client changes the policy |
| K36 | Operations records can be added and progressed but not edited or deleted (except health profiles, which update) | Mistakes are corrected with the next action or a new record; everything is audited | Edit screens later |
| K37 | Omega can't read uploaded documents/images or audio yet; spreadsheet import is separate | — | Later |
| K39 | Termii SMS and WhatsApp tested only with simulated responses; WhatsApp needs an approved template | First real notice is the live test | DEPLOY_ONCE.md 4c |
| K40 | Omega's on-screen walk-through finds fields by their names; if a page changes, a step is skipped (the Confirm card and the server action still work) | Cosmetic only | Keep selectors in sync when pages change |
| K41 | Yorùbá/Igbo/Hausa cover navigation and the main parent pages only (82 strings), written without native-speaker review | Other pages stay in English | Native review; extend with `{% translate %}` |
| K42 | PAYE uses tax bands the school enters; TOKLAK ships none (Nigeria's rules changed recently) | PAYE shows ₦0 until set | Accountant sets bands |
| K43 | "Delete my data" requests are handled by the school by hand; there's no automatic erasure (records like results and receipts must often be kept) | — | Admin tooling later |
| K44 | Offline mode shows an offline page; it doesn't let people keep working offline (privacy on shared phones) | — | By design for now |
| K45 | The privacy notice is a plain-language template, not legal advice | — | Lawyer review before launch |
| K38 | Library fines are recorded, not invoiced; transport/boarding fees aren't linked to invoices automatically | Add them as optional fee items | Link in a later phase |
| K40 | Firebase push, Google Maps, Daily calls, Sentry, PostHog and Google Cloud Vision are **configured, not verified** live | Each is tested with simulated responses only | Add the keys (DEPLOY_ONCE.md 4d) and try each once |
| K41 | iPhone push only works when TOKLAK is added to the Home Screen (iOS 16.4+) | iPhone users who use Safari tabs get no push | Explained on the preferences page |
| K42 | Route maps use stop names, so vague stop names can map to the wrong place | Wrong pins | Use specific stop names; pick-on-map editor later |
| K43 | Omega's voice and "My own voice" are **configured, not verified** live | Tested with simulated responses only | Talk to Omega once after deploy; make your own voice once if ElevenLabs is added |
| K44 | OpenAI's preset voices are tuned for English; other languages are spoken with a slight English-style accent | Yorùbá, Igbo and Hausa may sound less natural | "My own voice" (ElevenLabs multilingual) sounds more natural; native-speaker review planned |
| K45 | A copied voice can only be checked by what was said (the consent statement with the person's name), not by who said it | Someone reading the statement in another person's presence with that person's name could still try | Adults only, audited, owner-only use, one-tap delete; report misuse to the Head Admin |
