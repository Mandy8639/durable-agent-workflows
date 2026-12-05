Suite `entity-resolution-v1` (sha256 `3259aeafa8160aa4…`), 27 cases, 2026-12-04 23:59:48 UTC, Linux x86_64, Python 3.12.3. Each case ran twice through the engine; both runs must agree and match the frozen expectation.

| Category | Passed |
|---|---|
| exact | 5/5 |
| fabricated_evidence | 4/4 |
| missing_field | 5/5 |
| non_match | 5/5 |
| review_queue | 2/2 |
| variant | 6/6 |
| **Total** | **27/27** |

| Case | Category | Decision | Matched | Confidence | Write-back | Result |
|---|---|---|---|---|---|---|
| exact-parcel-evidence | exact | auto_resolved | ENT-1001 | 1.00 | written | pass |
| exact-plain | exact | auto_resolved | ENT-2002 | 1.00 | written | pass |
| exact-phone-lease | exact | auto_resolved | ENT-3003 | 1.00 | written | pass |
| exact-warehouse | exact | auto_resolved | ENT-4004 | 1.00 | written | pass |
| exact-retail | exact | auto_resolved | ENT-5005 | 1.00 | written | pass |
| variant-suffix-abbrev | variant | auto_resolved | ENT-1001 | 0.88 | written | pass |
| variant-typo-parcel | variant | auto_resolved | ENT-3003 | 0.91 | written | pass |
| variant-address-full-words | variant | auto_resolved | ENT-2002 | 0.88 | written | pass |
| variant-missing-zip | variant | auto_resolved | ENT-4004 | 1.00 | written | pass |
| variant-name-reorder | variant | auto_resolved | ENT-1001 | 0.98 | written | pass |
| variant-initial-vs-full-name | variant | review | ENT-6006 | 0.73 | pending_approval | pass |
| nonmatch-similar-name | non_match | no_match | - | 0.36 | no_write | pass |
| nonmatch-parcel-conflict | non_match | no_match | - | 0.39 | no_write | pass |
| nonmatch-same-name-other-city | non_match | review | ENT-3003 | 0.75 | pending_approval | pass |
| nonmatch-unit-conflict | non_match | review | ENT-1001B | 0.84 | pending_approval | pass |
| nonmatch-unrelated | non_match | no_match | - | 0.00 | no_write | pass |
| missing-optional-ids | missing_field | auto_resolved | ENT-5005 | 0.88 | written | pass |
| missing-number-with-parcel | missing_field | auto_resolved | ENT-4004 | 1.00 | written | pass |
| missing-number-no-parcel | missing_field | review | ENT-2002 | 0.82 | pending_approval | pass |
| missing-owner-name | missing_field | review | ENT-1001 | 0.58 | pending_approval | pass |
| missing-zip-and-city | missing_field | review | ENT-3003 | 0.82 | pending_approval | pass |
| fabricated-unknown-ref | fabricated_evidence | review | ENT-1001 | 1.00 | pending_approval | pass |
| fabricated-wrong-parcel | fabricated_evidence | review | ENT-1001 | 1.00 | pending_approval | pass |
| fabricated-type-mismatch | fabricated_evidence | review | ENT-3003 | 1.00 | pending_approval | pass |
| fabricated-approved-anyway | fabricated_evidence | review | ENT-2002 | 1.00 | written | pass |
| review-approved | review_queue | review | ENT-3003 | 0.84 | written | pass |
| review-ambiguous-duplicates | review_queue | review | ENT-1001 | 0.88 | pending_approval | pass |
