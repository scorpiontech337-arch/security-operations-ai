# V2 limitations and deployment gate

- The 100 SQL references execute against an in-memory SQLite shadow of the
  supplied private dump and pass SQLGlot validation. This does not certify
  MariaDB-specific behavior or agreement with owner-defined business meanings.
- The 120-case replay injects known SQL and uses mocked model translation.
  It cannot measure model accuracy or multilingual generation.
- Live MariaDB, LLM provider, full document index, application PostgreSQL
  and Redis services were unavailable. Complete real service and model tests
  before deployment. No live accuracy percentage is claimed.
- The relational compiler supports a constrained subset and currently runs
  only for admins; validated raw SQL remains a fallback. Correct syntax and
  structural checks cannot establish semantic correctness.
- Client-role SQL has been made fail-closed until a verified customer-to-login
  identity mapping and customer-level row policy are implemented. Guard
  personal queries with nested scopes or OR predicates are conservatively denied.
  Further security testing (permissions, tenant/customer separation, audit,
  stale permissions, retrieval ACLs, and abuse testing) is required.
- Citation marker and numeric checks reduce unsupported answers but do not
  prove document semantic entailment; the fallback clearly labels a retrieved
  excerpt. The actual policy corpus needs a reviewed QA benchmark.
- Historical private evaluation fixtures are not shipped. Use separate owner-
  provided data and an independently reviewed held-out test set.
- The frontend and full service/container installation require separate
  deployment verification. No production certification is claimed.
