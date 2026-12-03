# BMSCE infrastructure candidate review

**Prepared:** 2026-11-28  
**Evidence basis:** `docs/bmsce_infrastructure_research.md` and only the official BMSCE sources cited there.  
**Purpose:** Human review of source-backed candidate facts. This document and its JSON companion are research artifacts, not an import approval.

## Candidate totals

| Candidate category | Count | How counted |
|---|---:|---|
| Buildings / block-name observations | 20 | Exact block/facility names as stated by a source. Similar names are kept separate until aliases are confirmed. |
| Floor facts | 23 | Source-stated floor/use or floor-extent assertions. A range or hostel configuration remains one fact; it is not expanded into invented floor entities. |
| Published classroom/room codes | 155 | Codes grouped into 17 department rows in `room_code_groups`; no MongoDB room entities are created. |
| Laboratories | 75 | Source-backed subset of named laboratory rows with published area values; the official schedule lists 150 laboratory rows, so this is not exhaustive. |
| Ambiguous staff/location code observations | 10 | S-codes from an ECE staff/contact table; they are not asserted to be room numbers or classrooms. |
| Equipment and utility entries | 61 | Named models/types, source-listed quantities, hostel utilities, or aggregate utility capacities. Entries are not individually tagged assets. |

Status totals count candidate records/groups, not the number of code values within groups:

| Category | Needs Review | Parent Relationship Unconfirmed | Source Conflict | Candidate for Import |
|---|---:|---:|---:|---:|
| Buildings / block-name observations | 3 | 8 | 6 | 3 |
| Floor facts | 4 | 1 | 8 | 10 |
| Room-code groups | 0 | 17 | 0 | 0 |
| Laboratories | 17 | 56 | 1 | 1 |
| Equipment / utility entries | 3 | 42 | 15 | 1 |

The ambiguous staff/location code group has status `Needs Review`; its labels require department confirmation before treating them as room codes.

`Candidate for Import` means only that a source fact is sufficiently explicit to be considered during a later human review. It does not mean the importer can safely resolve parents, that an import is approved, or that any MongoDB record is verified.

### Classification interpretation

- `Candidate for Import`: the cited source explicitly states the candidate fact; parent resolution and human import review may still be required.
- `Parent Relationship Unconfirmed`: the fact is explicit, but the source does not establish its relationship to the required parent building, floor, room, or campus.
- `Source Conflict`: cited official sources disagree, or the source claim conflicts with the read-only existing-record snapshot. Keep each observation distinct until BMSCE resolves it.
- `Needs Review`: naming, wording, currency, completeness, or interpretation is ambiguous. This status is not an assertion that the fact is false.

None of these statuses is an infrastructure `Verified` status. Mention by an official source supports only the claim and scope described by that source.

## Format and importer compatibility

The JSON file is deliberately **research-only**, not an importer input. The project importer expects `record_type`, a stable file-local `ref`, the existing integer `campus_id`, `verification_status`, `source_url`, and for child records resolvable parent references/IDs. Applying those fields here would require inventing or assuming relationships for many source entries. The candidate JSON therefore:

- Stores the source's name or value, source URL, source section/page, evidence description, and one of the four review statuses on each candidate record.
- Uses source-stated parent names only as descriptive evidence; it does not assign MongoDB `campus_id`, `building_id`, `floor_id`, `room_id`, importer refs, or source asset identifiers.
- Does not use `verification_status: Verified`, does not include a review manifest, and does not transform published claims into application verification.
- Does not map MongoDB `Academic Block` to any Platinum Jubilee name and does not map `MCA Block` to `PG Block`.
- Groups the 155 classroom codes by their source department row. A group is not a single room and its array order is not an identifier.
- Includes 75 laboratory records as a clearly identified subset. The rest of the source schedule must be transcribed and reviewed separately if exhaustive coverage is needed.
- Keeps ten ECE S-codes in a separate ambiguous-location section; they are not counted among the 155 published classroom codes.

## Evidence carried in the dataset

Every candidate has a direct `evidence` entry with the exact official URL, source section, document page or webpage section, and a description of what that source states. Hostel candidates also include the separate hostel-list page as `additional_evidence`, because that page creates a location/capacity conflict. The L-306 laboratory observations retain their conflicting rows rather than collapsing them.

Key evidence includes:

- [Mandatory Disclosure Latest](https://bmsce.ac.in/assets/files/MandatoryDisclosure/Mandatory%20Disclosure%20Latest.pdf), PDF pp. 9–18: department classroom codes; lab names/areas; selected locations and computer counts.
- [About BMSET Hostels](https://www.bmsce.ac.in/home/About-BMSET-Hostels): hostel units, floor configurations, facilities and equipment.
- [List of Hostels](https://bmsce.ac.in/home/List-of-Hostels): 2026–27 first-year hostel location note and unit capacities.
- [AQAR 2019–20](https://bmsce.ac.in/assets/files/aqar/aqar_2019-20.pdf): B.S. Narayan Platinum Jubilee Block and spaces.
- [Board of Governors report 73](https://bmsce.ac.in/assets/files/BOG/BOG-73.pdf), PDF p. 83: RO locations, quantities and capacities.
- [Innovative Labs](https://bmsce.ac.in/home/Innovative-Labs) and [Biotechnology Research](https://bmsce.ac.in/home/Bio-Technology-Research): listed lab equipment models and types.
- [NAAC Cycle III Self Study Report](https://bmsce.ac.in/assets/files/NACC/NACC_Cycle_3/Self%20Study%20Report-NAAC%20Cycle-III.pdf), PDF p. 7, and [AQAR 2023–24](https://bmsce.ac.in/assets/files/aqar/AQAR%202023-24.pdf), PDF p. 37: aggregate facility counts and campus utility capacities.

The NAAC Self Study Report itself gives different aggregate laboratory totals: its Executive Summary (PDF p. 7) says 138, while Criterion 4.1.1 (PDF p. 66) says 137; both sections state 116 classrooms. The Mandatory Disclosure schedule contains 150 laboratory rows (PDF pp. 9–18). These figures may reflect different periods or counting conventions; the reviewed sources do not reconcile them, and they must not be treated as interchangeable. This source-level conflict is also recorded in the candidate JSON.

## Unresolved relationships and conflicts

1. **Platinum Jubilee name variants:** official material uses `B.S. Narayan Platinum Jubilee Block`, `Platinum Jubilee Academic Block`, and `Platinum Jubilee Block`. The report does not establish whether each is an alias for one building. The dataset keeps them as separate source-name observations. No observation is mapped to MongoDB building ID 107 (`Academic Block`).
2. **MCA Block vs PG Block:** these are kept distinct. The research report found no evidence that MongoDB's `MCA Block` is the official `PG Block`.
3. **Hostel campus boundary:** About BMSET Hostels describes hostels in/adjacent to the BMSCE campus and a southern hostel complex; the first-year hostel list says its listed first-year hostels are outside campus. Confirm boundary and exact units before linking any hostel candidate to campus `id: 6`.
4. **Hostel floor configurations vs registered floor rows:** Unit I source describes a small basement, Ground plus two floors; MongoDB instead has Ground through Third. Unit II and Unit III sources include a basement and fifth upper floor; the corresponding MongoDB entries stop at Fourth. Unit IV source says basement, Ground plus three upper floors; MongoDB includes a Fourth Floor and lacks a basement. These remain `Source Conflict` candidates; no stored rows were changed.
5. **Hostel naming, capacities, and locations:** About BMSET Hostels calls Unit-II `Girls Hostel Block Unit-II`; List of Hostels calls it `International Hostel Unit-II` and lists 125 twin rooms / 250 seats. The sources do not establish that the labels refer to the same unit. Unit IV is stated as 117 students in About BMSET Hostels but 41 triple rooms / 123 seats in List of Hostels. Main Hostel Phase I is 76 occupants in About BMSET Hostels, versus 36 rooms / 72 seats in List of Hostels. The first-year list says its listed hostels are outside campus while About BMSET Hostels describes a southern hostel complex in/adjacent to campus. Confirm unit identity, current capacities, and campus boundary with BMSCE; keep all these questions unresolved.
6. **Workshop Block levels:** the official report lists Ground, 2nd and 4th floor service locations (Architecture at 4th); MongoDB's Workshop Block record has Ground and First floor entries. The official material does not give a complete floor count.
7. **Room-code parents:** the 155 classroom codes are department-associated in the published schedule, but most lack building/floor parents. Department contact-page addresses do not establish that every room code belongs to the named department block.
8. **Laboratory parents, totals, and duplicate labels:** most lab rows have names and areas but no building/floor location. Some rows combine multiple facility names. Institution-wide totals also conflict: the NAAC SSR Executive Summary (PDF p. 7) lists 138 laboratories, while Criterion 4.1.1 (PDF p. 66) lists 137; the Mandatory Disclosure lists 150 schedule rows (PDF pp. 9–18). Period and counting convention are not established. L-306 appears with two inconsistent official schedule rows: `Digital Communication Lab (L-306)`, 11 sq m, and `Communication Lab (L-306)`, 110 sq m in the computer-center table. All source observations remain separate pending BMSCE clarification.
9. **Equipment parent/asset identity:** lab pages sometimes identify the lab containing equipment, but they do not give a unique asset tag, serial number, room, exact block/floor, quantity, condition, or current verification date. Shared RO systems must not be split into one unit per named block; the source lists one system serving multiple blocks. Hostel utilities are included only as source-described equipment types/capacities and remain subject to the hostel location conflict.
10. **Existing MongoDB records:** according to the research report's read-only snapshot, the 20 buildings comprise 10 simulated demo and 10 admin-registered records; all 36 floors are admin-registered; all 27 rooms and 20 equipment records are simulated demo. These candidates do not promote or relabel any of them. Existing relationships are not used as inferred evidence for candidate parents.

## Review needed before any future import preparation

- Facilities confirmation of building names/aliases, campus-boundary membership, and complete floor plans.
- Department confirmation of current room/classroom and laboratory lists, with building/floor mapping and schedule revision date.
- Hostel administration reconciliation of location, unit names, capacities, and floor plans.
- A tagged equipment register with exact building/room parents, quantity, current condition/status, and date verified.
- Independent review of each selected source claim and a manifest meeting `docs/infrastructure-import.md` before considering an importer-compatible file.

## Safety boundary

No MongoDB reads or writes were performed as part of creating this candidate set; the existing-record summary is carried forward from the research report. No importer or application startup was run. No indexes, existing records, UI, API, or application schema were changed. No candidate has been marked `Verified`.
