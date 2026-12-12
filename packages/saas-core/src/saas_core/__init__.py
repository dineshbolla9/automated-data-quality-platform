"""Shared SaaS foundation used by each product backend.

Accounts and sessions are delegated to the established `fastapi-users`
library (Argon2 password hashing, database-backed sessions that logout
revokes, signed single-use verification and reset tokens). This package adds
organisations, role-based access control, API keys, an append-only audit log,
rate limiting and security middleware.
"""
