# Plans Archive

Historical planning documents for the Uyuni Backend project. These are **never auto-loaded** into agent context. Load explicitly with `@.agents/plans/archive/<file>` only when you need the original reasoning behind an architectural decision.

## Contents

- `1776174314502-sunny-knight.md` — original project skeleton plan
- `1778856093470-cosmic-squid.md` — commerce module expansion plan
- `1783393494555-stack-recommendation-from-scratch-saas.md` — SaaS multi-tenant stack analysis

## Why archived

These plans documented decisions that have already been implemented. Keeping them in the active `.agents/plans/` folder caused AI agents to auto-include ~11K tokens of historical context in every request. Moving them here keeps the active context lean while preserving the historical record for reference.
