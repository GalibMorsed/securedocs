# Synthetic evaluation corpus

All policy details in this directory are fabricated for local retrieval and citation checks. Do not treat them as real SecureDocs policy.

Upload the four `.txt` files, `incident_response.pdf`, `temporary_access.docx`, and `emergency_contacts_scanned.pdf` into a disposable evaluation organization. Keep `other_organization_private.txt` in a separate organization and never upload it to the primary test organization. Run the questions in `../search-evaluation.json` against the primary organization. The expected-document fields identify the exact fixture, and the expected passages provide answer checks.

After replacing any exposed provider credentials, create a disposable test account, upload the primary fixtures, and set its bearer token without putting it in source control. Run `python scripts/evaluate_search.py --output docs/search-evaluation-results.json`. The report records HTTP status, latency, top-five document names/scores, expected-source recall, and forbidden-source leakage without copying chunk text. Use the Chat page or API separately to check answer support and citations; the script runs retrieval calls only.

The PDF has a cover page and a procedure on page 2. The scanned PDF is image-only and should be OCR-processed into page 1. The DOCX is ordinary selectable text. After testing, delete the uploaded files and the disposable organizations.
