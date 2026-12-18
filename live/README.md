# Live review

The recorded Explorer is public. Request an invitation from the maintainer for the hosted review. No contact details are collected by the app. The invitation is a transferable shared secret, not an identity check.

The six statements in cases.json are unverified claims from the public audit, linked to eight MED identifiers. Only the selected statement and retrieved text are sent to Gemini. No arbitrary URLs, patient submissions, private caches or stored judgments are accepted. Each request checks that Europe PMC still reports CC BY or CC0. The displayed excerpt uses normalized abstract text, with authors and the source record linked for attribution. Provider errors and invalid outputs are not evidence against a claim.

Build with live/Dockerfile from a clean archive of live/ and evidence_review/*.py. Supply GEMINI_MODEL and DEMO_PROJECT, and inject GEMINI_API_KEY and INVITE_SHA256 from Secret Manager. The latter is a lowercase SHA-256 hex digest of a random high-entropy code with no trailing newline. Replace the secret version and deploy a fresh revision to rotate. Existing sessions may last until disconnect.

A Firestore transaction reserves each model attempt before dispatch, including retries. Limits are 5 per minute and 80 per UTC day across all users of this service. Only counters are persisted by the application. Cloud Run can scale to zero. Pages CI publishes the static site only. If the first live revision fails, disable public invocation and use the Explorer.
