# Step 3 Coverage Matrix

**Batch:** `step3-admin-20261203`  
**Scope:** `found` means the normalized candidate artifacts contain a matching typed candidate or a text-only source observation. A text-only mention remains `Needs Review` and is not a normalized inventory item. `conflict` reflects an existing unresolved `Source Conflict`. `not_found` means this run produced no matching candidate evidence; it does not assert that a facility is absent.

Candidate artifacts are in the existing research-batch workspace. The candidate normalizer retained source IDs, URLs, fetch/extraction provenance, and existing review statuses. No authoritative MongoDB collection was written. All campus references below are `campus_id` values from `campuses`, not directory IDs.

| Directory ID | College | campus_id | Buildings (names/count) | Floors per building | Classrooms | Labs (names) | Seminar halls | Study areas/library | Equipment/devices |
|---:|---|---:|---|---|---|---|---|---|---|
| 1 | Sir M. Visvesvaraya Institute of Technology (Sir MVIT) | 11 | conflict (1 unresolved conflict records) | found (2 typed candidates) | found (70 typed candidates) | found (57 typed candidates) | found (text only; 70 Needs Review observations) | found (text only; 48 Needs Review observations) | conflict (2 unresolved conflict records) |
| 2 | R.V. College of Engineering | 5 | not_found | not_found | not_found | not_found | not_found | not_found | not_found |
| 3 | B.M.S. College of Engineering | 6 | conflict (6 unresolved conflict records) | conflict (8 unresolved conflict records) | conflict (1 unresolved conflict records) | conflict (2 unresolved conflict records) | not_found | not_found | conflict (15 unresolved conflict records) |
| 4 | Ramaiah Institute of Technology | 59 | found (text only; 1 Needs Review observations) | not_found | not_found | found (text only; 10 Needs Review observations) | not_found | not_found | found (text only; 5 Needs Review observations) |
| 5 | PES University | 60 | found (text only; 9 Needs Review observations) | not_found | found (text only; 3 Needs Review observations) | found (text only; 16 Needs Review observations) | found (text only; 1 Needs Review observations) | found (text only; 2 Needs Review observations) | found (text only; 20 Needs Review observations) |
| 6 | Bangalore Institute of Technology | 61 | not_found | not_found | not_found | not_found | not_found | not_found | not_found |
| 7 | Dayananda Sagar College of Engineering | 62 | not_found | not_found | not_found | not_found | not_found | not_found | not_found |
| 8 | Nitte Meenakshi Institute of Technology | 9 | found (text only; 9 Needs Review observations) | found (text only; 2 Needs Review observations) | found (text only; 12 Needs Review observations) | found (text only; 29 Needs Review observations) | found (text only; 11 Needs Review observations) | found (text only; 20 Needs Review observations) | found (1 typed candidates) |
| 9 | Cambridge Institute of Technology | 63 | found (text only; 1 Needs Review observations) | found (text only; 1 Needs Review observations) | found (text only; 8 Needs Review observations) | found (text only; 28 Needs Review observations) | found (text only; 1 Needs Review observations) | found (text only; 65 Needs Review observations) | found (text only; 10 Needs Review observations) |
| 10 | MVJ College of Engineering | 64 | not_found | not_found | not_found | not_found | not_found | not_found | not_found |
| 11 | New Horizon College of Engineering | 65 | found (text only; 7 Needs Review observations) | not_found | found (text only; 6 Needs Review observations) | found (text only; 83 Needs Review observations) | found (text only; 11 Needs Review observations) | found (text only; 4 Needs Review observations) | found (text only; 23 Needs Review observations) |
| 12 | CMR Institute of Technology | 66 | not_found | not_found | not_found | not_found | not_found | not_found | not_found |
| 13 | Dr. Ambedkar Institute of Technology | 67 | not_found | not_found | not_found | not_found | not_found | not_found | not_found |
| 14 | IIIT Bangalore | 68 | not_found | not_found | not_found | not_found | not_found | not_found | not_found |
| 15 | Christ University | 69 | not_found | found (text only; 1 Needs Review observations) | not_found | not_found | not_found | found (text only; 15 Needs Review observations) | not_found |
| 16 | Jain University | 45 | found (text only; 5 Needs Review observations) | not_found | found (text only; 3 Needs Review observations) | found (text only; 1 Needs Review observations) | found (text only; 2 Needs Review observations) | found (text only; 12 Needs Review observations) | found (text only; 5 Needs Review observations) |
| 17 | Bangalore University | 70 | not_found | not_found | not_found | not_found | not_found | not_found | not_found |
| 18 | St. Joseph's University | 71 | not_found | not_found | not_found | not_found | not_found | not_found | not_found |
| 19 | Mount Carmel College | 46 | not_found | not_found | not_found | not_found | not_found | not_found | not_found |
| 20 | NMKRV College for Women | 72 | found (text only; 6 Needs Review observations) | not_found | found (text only; 2 Needs Review observations) | found (text only; 1 Needs Review observations) | not_found | found (text only; 64 Needs Review observations) | found (text only; 1 Needs Review observations) |
| 21 | Vijaya College | 73 | found (text only; 8 Needs Review observations) | not_found | not_found | not_found | not_found | not_found | not_found |
| 22 | National College | 74 | not_found | not_found | not_found | not_found | not_found | not_found | not_found |
| 23 | MES College | 75 | not_found | not_found | found (text only; 1 Needs Review observations) | found (text only; 1 Needs Review observations) | found (text only; 1 Needs Review observations) | found (text only; 1 Needs Review observations) | not_found |
| 24 | Seshadripuram College | 51 | found (text only; 12 Needs Review observations) | found (text only; 1 Needs Review observations) | found (text only; 19 Needs Review observations) | found (text only; 18 Needs Review observations) | found (text only; 7 Needs Review observations) | found (text only; 27 Needs Review observations) | found (1 typed candidates) |

## Coverage totals

- Coverage matrix cells classified: **168/168** (24 colleges x 7 field groups).
- College identity decisions: **24/24 confirmed for research**; no `needs_clarification` or `rejected` identities remain.
- Normalized candidate artifacts: **24/24 colleges**.
- Candidate records: **7,193**; existing status counts: `{'Candidate for Import': 19, 'Needs Review': 6832, 'Parent Relationship Unconfirmed': 303, 'Source Conflict': 39}`.
- Normalizer run result: `{"blocked_campus_association": 0, "candidate_count": 7193, "failed": 0, "partial": 1, "succeeded": 23}`.
- Latest source registry statuses: `{'succeeded': 50, 'blocked_robots': 61, 'not_retrieved': 1, 'failed': 6}`.
- Successful cached retrieval content types: `{'text/html': 43, 'application/pdf': 7}`.
- Latest source failures by policy/result: `{'robots_denied': 3, 'robots_unavailable': 58, 'response_too_large': 1, 'dns_failed': 5}`.
- Extraction artifacts: `{('succeeded', 'text/html'): 38, ('succeeded', 'application/pdf'): 7, ('failed', 'text/html'): 4}`. Four HTML extraction attempts failed and one college normalization was partial; their existing statuses are preserved and their field gaps remain `not_found` where no candidate evidence exists.
- Legacy candidates can have `extraction_timestamp: null`; absent fetch times were not filled with invented timestamps.

## Identity scope for the eight reviewed colleges

- **PES University (directory 5, campus_id 60):** Ring Road is the representative university campus in the official university profile; Electronic City and Hanumantha Nagar are distinct and excluded from site-specific attribution. Sources: [PES profile](https://pes.edu/wp-content/uploads/2025/09/PROFILE_OF_PES_UNIVERSITY.pdf), [official campus contacts](https://pes.edu/contact/).
- **Cambridge Institute of Technology (9, 63):** official Main Campus at KR Puram selected; North Campus is separate and excluded. Sources: [official contact](https://engg.cambridge.edu.in/contact-us/), [infrastructure](https://engg.cambridge.edu.in/infrastructure/).
- **CHRIST University (15, 69):** Bangalore Central Campus selected as the university head-office campus; other Bengaluru campuses are excluded from site-specific attribution. Sources: [official campus contacts](https://christuniversity.in/admission/application-queries), [Central Campus library](https://library.christuniversity.in/christ_library/campus-central.php).
- **JAIN (16, 45):** existing public OSM campus record maps the New Mission Road/JC Road area. Official School of Sciences contact material at JC Road supports this urban campus scope; the address/postcode discrepancy is retained. Sources: [official contact list](https://www.jainuniversity.ac.in/contact), [School of Sciences contact](https://sos.jainuniversity.ac.in/contact).
- **St Joseph?s University (18, 71):** the officially named Main Campus at 36 Lalbagh Road is selected; B-Block Bannerghatta is separate and excluded. Source: [official campus contacts](https://www.sju.edu.in/about/contact-us).
- **Vijaya College (21, 73):** R.V. Road, Basavanagudi selected because Bengaluru City University lists the exact ?Vijaya College? name at that address and BHS separately labels Jayanagar. Sources: [BCU affiliated colleges](https://eng-version.bcu.in/index.php/academics/affiliated_colleges), [BHS institutions](https://www.vcj.edu.in/institutions).
- **National College (22, 74):** The National College, Jayanagar selected from the official SSR address and the already registered official source for that exact directory entity; National College Basavanagudi remains a separate institution and is excluded. Source: [official SSR](https://ncjayanagar.com/wp-content/uploads/2024/05/SSR-NCJ-2024.pdf). Retrieval failed on DNS, so its facts are not included in candidate artifacts.
- **Seshadripuram College (24, 51):** same institution and postal locality matched; official Nagappa Street mailing address and OSM Serpentine Road geometry are retained as a location discrepancy. Sources: [official contact](https://www.spmcollege.ac.in/contact-us), [official AQAR](https://www.spmcollege.ac.in/downloads/AQAR-2022-2023.pdf).

## Remaining discovery gaps

- `not_found` cells remain where no relevant candidate was produced. Most official pages extracted as raw text-only `Needs Review` observations; they do not contain stable, structured tables that the current candidate normalizer can safely map into room/building/equipment entities.
- Source retrieval is incomplete. Domains with unreadable/disallowed robots policies, TLS certificate errors, DNS failures, or response-size limits were not bypassed. See latest source errors above.
- Do not infer building-to-floor, floor-to-room, or equipment parent links from page proximity or labels. No candidate was approved or imported.
- More source-backed facts require accessible official disclosures plus human candidate review.
- OSM footprints were not used as facility candidates. The linked campus records provide OSM object references for only a few campuses, and the existing SafeFetcher/extractor accepts HTML/PDF rather than OSM geometry responses; campus polygons are not building footprints. Footprint cells without separately sourced evidence remain `not_found`.
