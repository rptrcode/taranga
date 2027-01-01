# ADR 006: Remember an Admin Browser

## Context

Admins asked to avoid entering the shared admin password on every return from the same browser. The existing eight-hour opaque session cookie is intentionally short-lived and in-memory.

## Decision

Offer an opt-in 30-day remember credential stored in an HttpOnly, SameSite=Strict cookie. Store only its SHA-256 digest in the auth service, rotate the credential whenever it resumes a session, and revoke it on logout or a subsequent password login that does not opt in. Keep the existing eight-hour session cookie and authentication checks.

## Trade-offs

This avoids storing credentials in browser-accessible JavaScript storage and gives logout an explicit revocation path. A stolen remember cookie can still be used until revoked or expired. Remember state is in memory, so server restarts revoke remembered browsers. Durable revocation would require a persistent auth-token store and its operational lifecycle.
