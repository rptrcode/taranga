# ADR 006: Remember an Admin Browser

## Context

Admins asked to avoid entering the shared admin password on every return from the same browser. The existing eight-hour opaque session cookie is intentionally short-lived and in-memory.

## Decision

Offer an opt-in 30-day remember credential stored in an HttpOnly, SameSite=Strict cookie. Store only its SHA-256 digest and absolute expiry in the auth-owned atomic JSON runtime store, rotate the credential whenever it resumes a session, and revoke it on logout or a subsequent password login that does not opt in. Keep the existing eight-hour in-memory session cookie and authentication checks. The React app checks `/api/admin/session` during startup, which resumes the persistent remember credential after a page or service reload.

## Trade-offs

This avoids storing credentials in browser-accessible JavaScript storage and gives logout an explicit revocation path. A stolen remember cookie can still be used until revoked or expired. Persistence adds a small runtime file and follows the existing single-process `JsonFileStore` lifecycle. Active sessions still require a new session cookie after API process restart, and remember cookies remain valid for their original 30-day lifetime.
