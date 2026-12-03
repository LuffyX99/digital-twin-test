# BMSCE infrastructure import review checklist

**Status:** Pending human review. Nothing in this checklist or the draft data is an approval to import. All 11 proposed rows retain `verification_status: "Unverified"`.

The import draft contains **3 building rows and 8 floor rows**, all with matching pending manifest entries. It contains no room or equipment rows. The source-derived `ref` values are file-local source-name/location phrases, not MongoDB IDs, asset IDs, or campus-assigned identifiers; confirm or replace them only with a real source-backed reference.

## Review each proposed building

| Draft building | Evidence | Human decision required |
|---|---|---|
| `PG Block` | [EEE contact page](https://bmsce.ac.in/home/Electrical-and-Electronics-Engineering-Contact-Us); [Management Studies contact page](https://bmsce.ac.in/home/Management-Studies-and-Research-Centre-Contact-Us), Department address | Confirm this is a current distinct building on campus 6, confirm proposed `Academic` category, and keep it distinct from existing `MCA Block`. |
| `New Building Block` | [CSE contact page](https://bmsce.ac.in/home/Computer-Science-and-Engineering-Contact-Us), CSE address | Confirm current distinct building identity and category. The address does not locate the scheduled CSE classroom codes or labs. |
| `New Academic Block` | [Mathematics contact page](https://bmsce.ac.in/home/Mathematics-Department-Contact-Us), Department address | Confirm current distinct building identity, category, and relationship to other block names. |

For each building, confirm the precise name, currentness of the source, campus-boundary membership, whether it already exists under another name in MongoDB, and whether the proposed category is appropriate. The live database contains generic `Academic Block` and `MCA Block`; neither is automatically mapped to a candidate name.

## Review each proposed floor

| Floor draft | Evidence | Human decision required |
|---|---|---|
| `PG Block,Ground Floor` — floor number 0 | [EEE contact page](https://bmsce.ac.in/home/Electrical-and-Electronics-Engineering-Contact-Us); [Civil contact page](https://bmsce.ac.in/home/Civil-Engineering-Contact-Us) | Confirm the current floor relationship and that importer floor number 0 is the accepted Ground Floor convention. |
| `II Floor, PG Block` — floor number 2 | [Management Studies contact page](https://bmsce.ac.in/home/Management-Studies-and-Research-Centre-Contact-Us); [Electronics & Instrumentation contact page](https://bmsce.ac.in/home/Electronics-and-Instrumentation-Engineering-Contact-Us) | Confirm the parent and Roman numeral to integer mapping. |
| `PG Block, IV Floor` — floor number 4 | [e-Governance contact page](https://bmsce.ac.in/home/e-Governance-Contact-Us); [Medical Electronics contact page](https://bmsce.ac.in/home/Medical-Electronics-Engineering-Contact-Us) | Confirm the parent and Roman numeral to integer mapping. |
| `PG Block 5th Floor, BMSCE` — floor number 5 | [CIIE contact page](https://bmsce.ac.in/home/CIIIE-Contact), Contact Information | Confirm currentness and parent. |
| `PG Block Sixth Floor` — floor number 6 | [Mandatory Disclosure Latest](https://bmsce.ac.in/assets/files/MandatoryDisclosure/Mandatory%20Disclosure%20Latest.pdf), PDF p. 17, Chemistry row 145 | Confirm the disclosure's revision and current floor parent. The named lab is not staged as a room because no room number is given. |
| `PG Block 7th Floor` — floor number 7 | [Board of Governors report 73](https://bmsce.ac.in/assets/files/BOG/BOG-73.pdf), PDF p. 83 | Confirm source currency and whether a floor entity should be represented from this utility-location evidence. Do not create a separate RO asset from the shared/aggregate system. |
| `IV Floor, New Building Block` — floor number 4 | [CSE contact page](https://bmsce.ac.in/home/Computer-Science-and-Engineering-Contact-Us), CSE address | Confirm currentness, parent, and Roman numeral to integer mapping. |
| `II Floor, New Academic Block` — floor number 2 | [Mathematics contact page](https://bmsce.ac.in/home/Mathematics-Department-Contact-Us), Department address | Confirm currentness, parent, and Roman numeral to integer mapping. |

## Keep unresolved names and conflicts separate

- Do not assume `B.S. Narayan Platinum Jubilee Block`, `Platinum Jubilee Academic Block`, `Platinum Jubilee Block`, and MongoDB's generic `Academic Block` identify one building. The cited [AQAR 2019–20](https://bmsce.ac.in/assets/files/aqar/aqar_2019-20.pdf) (PDF p. 5, repeated p. 53) documents the B.S. Narayan name; the library and ECE pages document other labels. Confirm aliases or distinct identities with BMSCE before adding any of these rows.
- Do not equate `MCA Block` and `PG Block`.
- Keep hostel campus-boundary, unit-name, capacity, and floor conflicts unresolved. Do not stage hostel records until Facilities confirms the campus membership and exact units.
- Keep the Workshop Block floor discrepancy unresolved. Do not stage its conflicting floor records.
- Do not assign building/floor parents to grouped classroom codes unless BMSCE supplies the mapping. Do not turn staff extensions/S-codes into room numbers.
- Do not stage laboratory rooms without source-supported room numbers and complete parents. The L-306 entries and institution-wide lab counts remain conflicting.
- Do not stage equipment based only on model lists, aggregate utility capacities, or shared RO systems. A specific asset identity and complete room parent are still needed.

The withheld source observations remain in the original research and candidate files. Current withheld counts are 17 other building-name observations, 15 other floor facts, 155 published classroom codes in 17 groups, 75 laboratory observations, 61 equipment/utility observations, and 10 ambiguous ECE codes. These counts represent source observations/groups, not unique physical assets.

## Complete the manifest only after review

For every row approved for a future dry-run, a real independent human reviewer must:

1. Confirm the exact record fields and source URL, source section/page, and currentness.
2. Confirm the proposed category, campus boundary, exact entity identity, and each parent relationship.
3. Confirm the file-local `ref` values. Do not substitute an application/database ID without checking the live parent record.
4. Only then set that row's manifest `review_status` to `approved` and supply the real reviewer's identity, `reviewer_independent: true`, actual timezone-qualified `reviewed_at`, permitted `verification_method`, and substantive `review_note`.
5. Independently decide whether the record has enough evidence to use an input `verification_status: "Verified"`. Campus identity verification alone is insufficient.

The current manifest deliberately has 11 matching `pending` entries and omits reviewer identity, independence attestation, timestamp, verification method, and approval note. The importer will reject these records until the human review is complete. Do not run a dry-run on the present pending files; an empty manifest or an unverified input is not a successful substantive dry-run.
