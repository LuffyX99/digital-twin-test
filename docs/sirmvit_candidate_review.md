# Sir MVIT infrastructure candidate review

**Prepared:** 2026-11-28  
**Evidence basis:** `docs/sirmvit_infrastructure_research.md` and the official source URLs documented there.  
**Purpose:** Human review of research observations. This document and its JSON companion are not importer input, import approval, or infrastructure verification.

## Candidate totals

| Record type | Count | Scope |
|---|---:|---|
| `building_or_location_label` | 10 | Published location labels; not a distinct-building count |
| `classroom` | 70 | Named room-code/desk rows in Annexure 29 |
| `equipment_or_equipment_group` | 30 | Physical equipment, grouped configuration, setup or facility listing |
| `facility` | 12 | Named campus-level service/facility |
| `facility_claim` | 8 | Aggregate or other facility claim |
| `floor_location_observation` | 1 | Transport Office floor-location fact |
| `floor_observation` | 1 | Library floor-extent fact |
| `laboratory_or_named_space` | 57 | Named Annexure 30 rows, including Survey Stores |
| `software_listing` | 4 | Software listing, not physical equipment |
| `utility_observation` | 4 | Aggregate utility/system claim |

**Total candidate records: 197.**

## Source-count reconciliation

I checked the cited official Corrected Mandatory Disclosure tables against the candidate extraction. Annexure 29 numbers 70 named room rows (1 through 70). The NEW BLOCK rowspan says 22, but only 21 named New Block rows are listed. The final row has blank room and desk cells and shows 2261; the desk counts on the 70 named rows sum to 2261, so this is the aggregate desk total, not an extra or missing classroom. The dataset retains all 70 identifiable room codes and desk counts. [Corrected Mandatory Disclosure, Annexure 29](https://www.sirmvit.edu/wp-content/uploads/2026/03/Corrected-Mandatory-Disclosure_compressed.pdf)

Annexure 30 of the cited PDF has 57 named lab/space observations under the stated exclusions: the blank Mathematics row, three ETE classroom rows, and EEE Department Library/Faradays Seminar Hall are excluded; Survey Stores is retained as a named space. The earlier research-summary count of 56 was an arithmetic error. The candidate set preserves all 57 source observations. [Corrected Mandatory Disclosure, Annexure 30](https://www.sirmvit.edu/wp-content/uploads/2026/03/Corrected-Mandatory-Disclosure_compressed.pdf)

The 34 equipment/software entries are source-list rows, not 34 devices. They include grouped system/equipment rows, software, and facility descriptions.

## Review-status totals

| Status | Count | Interpretation |
|---|---:|---|
| `Needs Review` | 6 | Identity, interpretation, currentness or scope needs review. |
| `Parent Relationship Unconfirmed` | 179 | Required physical/application parent is not established. |
| `Source Conflict` | 8 | Official statements or source counts conflict. |
| `Candidate for Import` | 4 | Explicit source observation for later human review only; not approved or verified. |

No candidate has status `Verified`. Sir MVIT campus identity verification is not infrastructure verification.

## Evidence coverage and extraction rules

All **197** candidates have a unique file-local reference, record type, source-published name/description, HTTPS URL, source section, page/section locator, evidence description, allowed review status, parent field and uncertainty notes. Candidate references are not MongoDB IDs.

- **Building and location labels:** all ten labels from the research report are kept separate. They are labels, not a claim of ten distinct buildings. No alias is asserted among `EE BLOCK` / `Electrical Engineering Block`, `NEW BLOCK` / the solar report?s ?new block?, the independent library block / `New Library Block`, or the combined `MBA/BT/MCA block`.
- **Floors:** only the library?s two-floor extent and the Transport Office?s First floor location are recorded. No other floor numbers/counts or application floor entities are inferred.
- **Classrooms:** the 70 identifiable Annexure 29 rows preserve source room text and desk count. The schedule block is copied as context in a descriptive parent field; it is not an application building reference. Code digits are not interpreted as floors. Desk counts remain distinct from Annexure 31 exam seat capacities.
- **Labs and named spaces:** source names and reported areas are retained, including blank area for Concrete Lab. Department is source context, not a physical parent. Composite slash-separated names remain one candidate row. Survey Stores is retained but noted as a named space rather than necessarily a laboratory.
- **Equipment/software:** 34 listing rows preserve names, stated models/capacities/codes and source descriptions. MATLAB, Cadence, ANSYS and E-Tabs are marked software. CSE?s 20-system configuration and grouped Civil/Mechanical rows are not expanded into unit records. The source spelling ?Rasberry Pi 4 Kit? is preserved.
- **Other campus facilities:** aggregate claims and named services/utilities are retained at the source?s granularity. Capacity claims are not converted to device counts.

## Unconfirmed identities, aliases and parents

The five Annexure 29 labels are `SCIENCE BLOCK`, `ME BLOCK`, `EE BLOCK`, `MCA BLOCK`, and `NEW BLOCK`. The additional labels are the Library and Information Centre?s ?independent spacious block?, `New Library Block`, `Block 5`, `Electrical Engineering Block`, and `MBA/BT/MCA block`. Sources do not establish ten separate buildings or provide a current alias crosswalk. Campus ID 11 is the institution-identity record, but candidate entries do not claim verified infrastructure membership or assign it as a parent. The simulated campus ID 4 records are not used as aliases or parents.

No application building, floor, room, or equipment IDs are assigned. No lab-to-building/floor/room relationships are inferred. Classroom grouping by block label is preserved only because Annexure 29 explicitly places each listed room beneath that label. The Transport Office location is the only explicit room-use/floor/block relation in this set, and its application parent remains unresolved.

## Equipment classification and limitations

Of 34 entries, 30 are physical-equipment/group/setup/facility observations and 4 are software listings. The list is not an asset inventory. No serial numbers, unique application asset IDs, current status, maintenance status, or unreported location/quantity is supplied. Biotechnology desktop codes are quoted from the source and not treated as project asset tags.

## Source conflicts and unresolved information

1. **Classroom count:** Annexure 29 numbers 70 named room rows. Its final blank-room row shows 2261, equal to the sum of desk counts across the 70 named rows, so it is the aggregate total and not another classroom. The earlier 71 count arose from adding the NEW BLOCK rowspan as if it were a named room; it is corrected.
2. **Lab/space count:** 57 named observations are retained when Survey Stores is included. The earlier 56 count was an arithmetic error; the corrected inclusion/exclusion basis is documented above.
3. **Campus area:** Overview/AQAR reports 133 acres; SSR reports 136 acres.
4. **Classrooms and labs:** AICTE Mandatory Disclosure 2022-23 reports 72 classrooms, 9 tutorial rooms and 79 laboratories; AQAR reports 71 ICT classrooms; Annexure 29 has 70 identifiable named room rows. Period and counting definitions differ. The 57 Annexure 30 lab/space observations are a selected schedule, not a complete laboratory total.
5. **Computer totals:** 919, 1006, 1058+ and 1000+ figures differ by report section, scope or year. They are not treated as equipment records.
6. **Library:** Facilities reports 1,700 m?; AQAR 2022?23 reports 1,400.8 m? across two floors. The building identity and scope are unresolved.
7. **Hostels:** official pages/reports differ on unit counts, capacities and location/boundary. No hostel campus parent is assigned.
8. **Building names:** labels and combined block names remain separate; no alias inferred.
9. **Room code/capacity differences:** Annexure 29 desk counts are distinct from Annexure 31 exam seating capacities; code formatting/reuse needs a current Facilities register.
10. **Equipment provenance:** source mentions do not prove current uniquely tagged assets, quantities, condition or spatial parents.

## Records that warrant further investigation

- Request a current Facilities-approved campus boundary/building register and alias crosswalk.
- Confirm the Annexure 29 rowspan/aggregate-total interpretation and corrected 70-room count with Facilities if an authoritative room register is prepared; reconcile Annexure 30 count conventions against the original schedule.
- Obtain approved floor plans and a dated room register with stable room identifiers and capacity definitions.
- Ask departments to confirm current labs, composite row meanings, exact physical locations and source schedules.
- Obtain a tagged equipment/utility register before identifying individual devices.
- Reconcile current library, hostel, area, computer and classroom/laboratory totals with their reporting scopes.

## Validation results

- JSON parsed successfully after serialization.
- Candidate refs are unique and sequential within type.
- Every candidate has a source URL, source locator, evidence description and one of the four allowed statuses.
- No candidate is marked `Verified`.
- Parent relationships contain only source-stated descriptive context; no inferred application IDs or parents are provided.
- Candidate counts in the JSON match the table above; the corrected 70 classroom and 57 lab/space counts and their source-table basis are documented.

## Import readiness

This is a research candidate dataset only. It is not ready for an import dataset: campus membership/building identities, floor hierarchy, most room/lab parents, asset identity and human review/approval remain unresolved. No importer manifest or approval is included.

## Safety boundary

Only `data/candidates/sirmvit_infrastructure_candidates.json` and this review document were created. No MongoDB operation, index change, importer run, or modification to research/BMSCE/application files occurred. No infrastructure was marked `Verified`.
