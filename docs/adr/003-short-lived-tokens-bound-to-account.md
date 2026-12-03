# 003: Short-lived access tokens, bound to the account

## Context
Tokens live in the browser's localStorage and cannot be revoked server-side. Postgres ids are never
reused, but a token could still outlive its account.

## Decision
Access tokens last 120 minutes by default (`access_token_minutes`) and carry a claim tying them to the
account they were minted for. A token without the claim, or for an earlier account, is rejected.
A wrong password on delete-account returns 403, not 401, because the UI treats a 401 as an expired session.

## Why
Short lifetime limits the damage of a stolen token. The binding stops an old token from working for a
different account created later.
