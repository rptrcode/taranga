# ADR 006: Remember an Admin Browser

## Context

Admins asked to avoid entering the shared admin password on every return from the same browser. The existing eight-hour opaque session cookie is intentionally short-lived and in-memory.

## Decision

Offer a 30-day remember credential stored in an HttpOnly, SameSite=Strict cookie. The Web UI opts in explicitly, while CLI login opts in by default and supports `--no-remember`. Store only its SHA-256 digest and absolute expiry in the auth-owned atomic JSON runtime store, rotate the credential whenever it resumes a session, and revoke it on logout or a subsequent password login that does not opt in. Keep the existing eight-hour in-memory session cookie and authentication checks. Browser HTTP clients recover the remembered session after a protected request receives 401. The sync job-log stream checks `/api/admin/session` and reconnects once at its last received byte offset. The CLI client resumes and persists rotated cookies in its mode-0600 session file.

## Trade-offs

This avoids storing credentials in browser-accessible JavaScript storage and gives logout an explicit revocation path. A stolen remember cookie can still be used until revoked or expired. Persistence adds a small runtime file and follows the existing single-process `JsonFileStore` lifecycle. Active sessions still require a new session cookie after API process restart. Clients retry a protected HTTP request at most once after recovery, and a selected live log stream reconnects at most once.
