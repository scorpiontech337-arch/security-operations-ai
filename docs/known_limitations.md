# V2 validation status

- The production database, LLM keys, vector index and service dependencies
  were unavailable in the build environment. No live end-to-end percentage
  is claimed.
- The optional structured SQL compiler supports a constrained relational
  subset and currently runs only for administrators; raw model-generated
  SQL remains a separately validated fallback.
- Correct execution and structural verification do not prove correct business
  semantics. Independent expected results are required.
- Guard queries with nested scopes or OR predicates are conservatively denied.
  Complete tenant/customer isolation and all other role-policy paths need a
  security review before deployment.
- The original project modules are retained, but historical test cases
  requiring private datasets are not shipped. Run integration tests with
  owner-provided private fixtures.
- Multilingual answer quality, document-grounding accuracy and load behavior
  remain to be measured.
