# BMSCE infrastructure research

**Research date:** 2026-11-28  
**Scope:** Publicly available BMSCE institutional material and read-only comparison with MongoDB campus `id: 6` (`smart_campus`). This report verifies only facts explicitly supported by the cited source text. It does not infer building or room relationships from names, floor numbering patterns, photographs, or common practice.

## Executive summary

Official BMSCE sources document named blocks, some floor levels and room codes, facilities, laboratory lists, and several equipment models/capacities. The sources are sufficient to prepare a **candidate, source-linked research dataset for human review**, but not a complete, relationship-resolved import dataset. The sources do not provide a current as-built campus inventory that maps every building, floor, room, and asset into one hierarchy. Some source pages also disagree about hostel location/organization, and official evidence conflicts with some administrator-entered floor records.

The live records inspected were:

| Collection | Records for BMSCE | Current classification/status |
|---|---:|---|
| `buildings` | 20 | 10 `simulated_demo` / `Unverified`; 10 `admin_registered` / `Admin Registered` |
| `floors` | 36 | 36 `admin_registered` / `Admin Registered` |
| `rooms` | 27 | 27 `simulated_demo` / `Unverified` |
| `equipment` | 20 | 20 `simulated_demo` / `Unverified` |

No infrastructure record is classified as officially verified in this snapshot. Campus `id: 6` is `Verified` with `data_classification: institution_identity_only`; that campus identity status is not evidence for its infrastructure.

## Sources reviewed

| Ref. | Exact official source URL | Relevant section/page and evidence scope |
|---|---|---|
| S1 | [NAAC Cycle III Self Study Report](https://bmsce.ac.in/assets/files/NACC/NACC_Cycle_3/Self%20Study%20Report-NAAC%20Cycle-III.pdf) | “Infrastructure and Learning Resources,” PDF p. 7; report text dated 11-07-2024. Campus-wide facility counts and categories; not a building-by-building inventory. |
| S2 | [Mandatory Disclosure Latest](https://bmsce.ac.in/assets/files/MandatoryDisclosure/Mandatory%20Disclosure%20Latest.pdf) | “Information of infrastructure and other resources available,” PDF pp. 9–18. Lists classrooms by department and room number, laboratories and areas, selected lab locations, and computer-center details. The displayed version does not make a clear revision date evident in the retrieved document. |
| S3 | [About BMSET Hostels](https://www.bmsce.ac.in/home/About-BMSET-Hostels) | “THE BMSETH HOSTELS,” Unit I–IV, Main Hostel Phase I, Dining Block and Multi-Purpose Hall sections. Describes block names, floor configurations, some room/capacity figures, amenities and equipment. |
| S4 | [List of Hostels](https://bmsce.ac.in/home/List-of-Hostels) | “Girls/Boys Hostel Details for First Year 2026-27” and “Hostel Unit” table. Lists first-year accommodations and units; includes a note that the listed hostels are outside campus. |
| S5 | [AQAR 2019–20](https://bmsce.ac.in/assets/files/aqar/aqar_2019-20.pdf) | Report text about the 14 Oct 2019 inauguration of the B.S. Narayan Platinum Jubilee Block and its spaces. |
| S6 | [Board of Governors report 73](https://bmsce.ac.in/assets/files/BOG/BOG-73.pdf) | PDF p. 83, drinking-water outlets, RO system locations, quantities, capacities and references; associated photographs/captions identify additional locations. |
| S7 | [Innovative Labs](https://bmsce.ac.in/home/Innovative-Labs) | Propel Labs II–III sections. Documents named labs and selected equipment models/types; no asset tags or exact building/room relationship. |
| S8 | [BMSCE Library Contact](https://bmsce.ac.in/home/Library-Contact) | Contact address identifies B.S. Narayan Memorial Knowledge Resource Centre in Platinum Jubilee Academic Block, 1st floor. |
| S9 | [Electronics and Communication Engineering Contact](https://bmsce.ac.in/home/Electronics-and-Communication-Engineering-Contact-Us) | Address says 3rd floor, Platinum Jubilee Block; staff table contains labels such as S-301 through S-311. |
| S10 | [Computer Science and Engineering Contact](https://bmsce.ac.in/home/Computer-Science-and-Engineering-Contact-Us) | Address says IV Floor, New Building Block; staff/contact table names labs and offices, but extension numbers are not room numbers. |
| S11 | [Mathematics Department Contact](https://bmsce.ac.in/home/Mathematics-Department-Contact-Us) | Address says II Floor, New Academic Block. |
| S12 | [Electrical and Electronics Engineering Contact](https://bmsce.ac.in/home/Electrical-and-Electronics-Engineering-Contact-Us) | Address says PG Block, Ground Floor; table names Electrical, Measurement, Computer and Power Electronics labs. Numbers in that table are telephone extensions. |
| S13 | [Electronics and Instrumentation Engineering Contact](https://bmsce.ac.in/home/Electronics-and-Instrumentation-Engineering-Contact-Us) | Address says PG Block, 2nd floor; table names instrumentation, computer and embedded-system labs. Numbers in that table are extensions. |
| S14 | [Medical Electronics Engineering Contact](https://bmsce.ac.in/home/Medical-Electronics-Engineering-Contact-Us) | Address says 4th floor, PG Block; contact table names departmental labs and a conference room, with extension numbers. |
| S15 | [Counselling Center](https://bmsce.ac.in/home/Counselling-Center) | Places the counseling center in PG Block, 4th floor. |
| S16 | [CIIE Contact](https://bmsce.ac.in/home/CIIIE-Contact) | Places CIIE in PG Block, 5th floor. |
| S17 | [e-Governance Contact](https://bmsce.ac.in/home/e-Governance-Contact-Us) | Places the e-Governance office in PG Block, IV floor. |
| S18 | [BMSCE home page](https://bmsce.ac.in/) | Admissions address names the ground floor, Platinum Jubilee Block. |
| S19 | [Admission process flow, 2025–26](https://bmsce.ac.in/assets/img/Slider/Admission_document_and_process_flow.pdf) | PDF p. 2: CCP Lab / verification center, 4th floor, PG Block. |
| S20 | [Biotechnology Research](https://bmsce.ac.in/home/Bio-Technology-Research) | R&D lab description names analytical and biological instruments. It is a departmental facility page, not an asset-tagged inventory. |

## Findings supported by official evidence

### Building and floor information

| Officially documented name/location | What the source confirms | Limitations |
|---|---|---|
| B.S. Narayan Platinum Jubilee Block / Platinum Jubilee Academic Block | S5 identifies the B.S. Narayan Platinum Jubilee Block, says it was inaugurated 14 Oct 2019, and describes departments, classrooms, Language Laboratory, a floor dedicated to the central library, two seminar halls, meeting rooms and two parking basements. S8 identifies the library in the Platinum Jubilee Academic Block, 1st floor. S9 locates ECE at 3rd floor, Platinum Jubilee Block. S18 locates Admissions at ground floor, Platinum Jubilee Block. | The sources do not state a complete total floor count. CSE’s “New Building Block” in S10 is not assumed to be this same named block. |
| PG Block | S6 identifies a centralized RO system serving Ground Floor through 7th Floor. S2 identifies a Functional Nanomaterials Lab on sixth floor, PG Block. S12–S17 and S19 identify departments/offices/labs on ground, 2nd, 4th, 5th and 6th floors. | These pages establish that named PG Block levels are used, but do not provide a single current, authoritative total-floor/as-built plan. |
| New Building Block | S10 places CSE at IV Floor, New Building Block. | No total floor count, room plan, or proof that this is another name for the Platinum Jubilee Academic Block was found. |
| New Academic Block | S11 places Mathematics on II Floor, New Academic Block. | No total floor count or link to another named block was found. |
| Workshop Block | S6 lists water outlets at Workshop Block Ground Floor and 4th Floor (Architecture); its accompanying figure caption identifies a Workshop Block 2nd Floor outlet. | These establish documented points on those levels, not a complete floor count or current room plan. |
| Hostel Unit I — Main Hostel | S3 describes a ground floor plus two floors and a small basement. | Source does not give a current architectural floor plan or room-number map. |
| Girls Hostel Block Unit II | S3 describes Ground plus five floors, with a basement. | Exact room-by-room and current-use schedule is unavailable. |
| Hostel Unit III — Boys Hostel | S3 describes basement, ground and five upper floors; it also says each upper floor has three wings and 24 rooms per floor. | Current room numbers and floor plan unavailable. |
| Hostel Unit IV — Girls Hostel | S3 describes basement, ground and three upper floors. | The wording about room distribution is ambiguous; do not infer exact per-floor room counts from it. |
| Main Hostel Phase I — Girls Hostel | S3 describes basement, ground and three upper floors. | S4 uses “Main Hostel Phase I Girls Hostel” with 36 rooms/72 seats, while S3 says 76 occupants; the room/capacity figures conflict and require confirmation. |
| Main Hostel Dining Block | S3 confirms basement stores and first-floor board/office/chambers, plus separate boys’ and girls’ dining halls and centralized kitchens. | The dining hall/kitchens’ floor levels and total floor count are not stated. |
| Multi-Purpose Hall | S3 identifies it as part of the hostel complex and gives dimensions 100 ft × 43 ft, approximate capacity 200, stage, green room, furniture and audio systems. | No floor level or building-plan relationship is stated. |

S1 reports 11 acres 30 guntas, 98,545.07 m² built-up area, and campus facilities including classrooms, labs, data center, centers of excellence, incubation and Propel labs, language lab, auditorium/seminar halls, examination center, e-studio, placement center, library, cafeteria, sports/cultural and other facilities. It reports 116 classrooms, 138 laboratories, 3,150 networked computers, and a library with 45,200 sq ft and 680-user seating capacity. These are institutional totals/categories, not an itemized building or room inventory; values may also reflect the report’s assessment period.

### Classrooms and room numbers

S2’s “Number of Class Rooms” table (PDF pp. 9–13) explicitly lists department and room-number entries. Examples include MCA `CA1`–`CA3`; ECE `C301`–`C307` and `T-301`–`T-303 (PG CR)`; CSE `CSE-UG-CR 401`–`408` and `CSE-PG-CR 1`–`2`; Chemical Engineering `CR 3001`, `CR 3002`, `CR 3004`; ISE `UG-CR 501`–`508`; EEE `EEECR-6008`, `EEECR-6006`, `EEECR-5005`; Telecommunication `CR-604`–`607`; and MBA `CR-1`–`CR-5`. The table also contains Civil, Medical Electronics, Mechanical, Aerospace, Biotechnology and Basic Science room labels. Those entries are source-backed names, but S2 does not associate most with a specific building or floor.

S2’s separate “List of Laboratories” (PDF pp. 14–17) contains laboratory names and areas. It includes Civil Material Testing, Survey, Geology, Fluid Mechanics, CAD, Computational, Geo Technical, Highway Engineering and GIS laboratories; Mechanical machine shop, Heat & Mass Transfer, Metrology, CAD/CAM and other labs; and other engineering departments’ labs. It also identifies room-coded examples such as ECE `L-301`–`L-309`, ISE `UG-ISE LAB 501`–`504`, and a PG Block sixth-floor Functional Nanomaterials Lab. The room-code schedule should not be interpreted as a complete spatial hierarchy: building/floor parents are absent for most entries.

S1 provides a separate high-level total of 116 classrooms. This figure is not a reconciliation of the room-number rows in S2; treat the two documents as separate reported material pending a current registrar/facilities schedule.

### Laboratories and facilities

Officially documented facility/lab names include:

- Propel Labs: Robotics & Embedded Systems, 3D Printing, Aerospace, Automotive / SAE Bullz Racing, BSNCSIS, and Structural Integrity Studies (S1, S2, S7).
- S2’s laboratory inventory contains named Civil, Mechanical, Electrical, ECE, Industrial Engineering & Management, CSE, ISE, Electronics & Instrumentation, Medical Electronics, Chemical, Biotechnology, Aerospace, AI/ML, Data Science, Cyber, IoT, MCA, MBA, Physics, Chemistry and Propel labs. S2 gives areas for its listed entries, but not their full building/floor relationships.
- S1 confirms campus-wide Library, Data Centre, Examination Centre, e-Studio, placement, cafeteria, sports/cultural, hostel and other facilities. S5 documents two seminar halls in the Platinum Jubilee Block. S3 documents dining halls, kitchens and Multi-Purpose Hall within the hostel complex.
- S7 describes the 3D Printing Lab and lists five printer models as currently featured: Creality Ender3 V3 SE, Makerbot Replicator Z18, Adventure FlashForge 3, Wol3D I Maker and X-Smart. S7’s Aerospace Lab facility list includes a 3-axis laser cutting/engraving machine, CNC milling machine, Fat Shark Attitude SD goggles with MIG v5 head tracking, Grupuner MZ-24 transmitter, Turnigy HD Wi-Fi camera, Dremel 4000, thrust-measuring stand, two Sky Surfer trainer planes, Apple workstation, Bosch GLM 80 rangefinder, compressor, water chiller and oxygen cylinder. These are source-documented equipment types/models, not unique tagged assets or proof of current operational state.
- S20 describes a Biotechnology R&D lab and names HPLC (Shimadzu), FPLC (Bio-Rad), fluorescence spectrophotometer (Perkin Elmer), ultrasonicator (Sonics), lyophilizer (ScanVac), IEF (Bio-Rad), spectrophotometer (Thermo Scientific), gel documentation system (Bio-Rad), PCR systems (Eppendorf and Applied Biosystems), CO₂ incubator (Eppendorf), −85 °C deep freezer (New Brunswick), and Nikon inverted fluorescence microscope. No tag/serial numbers, room number or update date are given there.
- S6 documents RO drinking-water equipment by location and quantity/capacity, including three 25 LPH outlets at Workshop Block Ground Floor; one 40 LPH outlet at Workshop Block 4th Floor (Architecture); one 25 LPH outlet at Science Block 1st Floor; one 40 LPH outlet each at Sports Complex Ground Floor and Old Library Block; a 250 LPH centralized system for PG Block Ground Floor through 7th Floor; and a 250 LPH system serving Lab Block, Telecom Block and Classroom Block. The report provides some suppliers/references and figures. These are reported service locations/capacities, not individually asset-tagged units at every named block.
- S1 reports campus power supply of 1,850 kVA, DG sets totaling 2,015 kVA, and UPS totaling 725 kVA. This is aggregate capacity, not a count, model/serial register or room assignment. S3 separately describes hostel utilities such as lifts, solar-water-heating capacity, fire-fighting services and RO systems in specified hostel units.

## Comparison with the existing MongoDB records

The inspection used `MONGODB_DB` if set, otherwise `database.py`’s `smart_campus` default, and direct read-only PyMongo `find`/count operations. No application startup, importer, write operation, or index operation was run.

### Buildings

| ID | Existing record | Classification/status | Evidence comparison |
|---:|---|---|---|
| 51 | Main Building | `simulated_demo` / `Unverified` | No official source match for this exact building name. |
| 52 | Innovation Labs | `simulated_demo` / `Unverified` | Official innovation/Propel labs exist, but no source identifies a building named “Innovation Labs.” |
| 53 | Central Library | `simulated_demo` / `Unverified` | Library is confirmed; “Central Library” as a standalone building name is not established. S8 instead locates the Knowledge Resource Centre in Platinum Jubilee Academic Block. |
| 54 | Auditorium | `simulated_demo` / `Unverified` | Auditorium/seminar facilities are documented, including halls in Platinum Jubilee Block; a standalone building named “Auditorium” is not confirmed. |
| 55 | Canteen | `simulated_demo` / `Unverified` | S1 confirms cafeteria as a facility; exact building name/location is not confirmed. |
| 56 | North Parking | `simulated_demo` / `Unverified` | Parking exists in documented basements, but no “North Parking” building is supported. |
| 57 | Sports Ground | `simulated_demo` / `Unverified` | Sports facilities/complex are documented; this exact building identity is not. |
| 58 | Admin Block | `simulated_demo` / `Unverified` | No source match for this exact building name. |
| 59 | Student Hostel | `simulated_demo` / `Unverified` | Hostels are documented, but this generic name does not identify a distinct hostel building. |
| 60 | Smart Energy Center | `simulated_demo` / `Unverified` | Solar/power infrastructure is documented, but no “Smart Energy Center” building is identified. |
| 106 | Main Hostel – Unit I | `admin_registered` / `Admin Registered` | S3 and S4 support the corresponding Main Hostel Unit-I identity. Floor detail conflicts: DB has Ground, First, Second and Third; S3 says a small basement, Ground and two floors (no Third Floor). |
| 107 | Academic Block | `admin_registered` / `Admin Registered` | S5/S8 document the specifically named B.S. Narayan Platinum Jubilee Academic Block. This generic DB name is a possible but unconfirmed match; no automatic alias is asserted. Its six DB floor records (Ground–Fifth) are not a complete source-backed plan. |
| 108 | Administrative Block | `admin_registered` / `Admin Registered` | No source reviewed identifies this exact building. |
| 109 | MCA Block | `admin_registered` / `Admin Registered` | No source reviewed identifies an MCA Block by this exact name. Do not equate it with PG Block. |
| 110 | Workshop Block | `admin_registered` / `Admin Registered` | Exact block name and GF, second-floor and fourth-floor service locations appear in S6. DB contains only Ground and First floor rows; the official source shows documented levels absent from this DB subset. |
| 111 | Girls Hostel – Unit II | `admin_registered` / `Admin Registered` | S3/S4 support the corresponding Unit-II identity. DB has Ground–Fourth; S3 says Ground plus five floors and a basement, so the DB set is incomplete and omits the documented basement/fifth floor. |
| 112 | Boys Hostel – Unit III | `admin_registered` / `Admin Registered` | S3/S4 support the corresponding Unit-III identity. DB has Ground–Fourth; S3 says basement, Ground plus five floors, so DB omits the basement/fifth floor. |
| 113 | Girls Hostel – Unit IV | `admin_registered` / `Admin Registered` | S3/S4 support the corresponding Unit-IV identity. DB has Ground–Fourth; S3 says basement, Ground plus three upper floors, making DB’s Fourth Floor unsupported and omitting the basement. |
| 114 | Main Hostel Dining Block | `admin_registered` / `Admin Registered` | S3 supports this named block and first-floor offices/chambers, and separately mentions basement stores. DB Ground/First rows do not establish the dining-room floor or total levels. |
| 115 | Multipurpose Hall | `admin_registered` / `Admin Registered` | S3 supports a Multi-Purpose Hall in the hostel complex. DB Ground/First floor rows are not supported by a stated hall level or total-floor description. |

Every building document inspected had no `source_url` or `official_source_url`. The Admin Registered classification is an administrative entry, not independent official verification. The ten demo building documents carry `data_source: Unverified legacy/development layout`.

### Floors

All 36 floor records are `admin_registered` / `Admin Registered`, have no official source URL, and are attached to the ten administrator-entered buildings (IDs 106–115). Counts and labels in MongoDB:

| Parent building | DB floor labels | Official comparison |
|---|---|---|
| 106 Main Hostel – Unit I (4) | Ground, First, Second, Third | S3 describes basement + Ground + two upper floors. DB Third is inconsistent; basement is missing. |
| 107 Academic Block (6) | Ground through Fifth | Possible generic match to the PJA Block is unconfirmed; no source gives this exact complete sequence. |
| 108 Administrative Block (2) | Ground, First | No exact-building floor source found. |
| 109 MCA Block (3) | Basement, First, Second | No exact-building floor source found. Not linked to PG Block. |
| 110 Workshop Block (2) | Ground, First | S6 documents Ground, Second and Fourth locations; DB First has no match in the reviewed source, while documented Second/Fourth are absent. |
| 111 Girls Hostel – Unit II (5) | Ground through Fourth | S3 says basement + Ground through Fifth; DB is incomplete. |
| 112 Boys Hostel – Unit III (5) | Ground through Fourth | S3 says basement + Ground through Fifth; DB is incomplete. |
| 113 Girls Hostel – Unit IV (5) | Ground through Fourth | S3 says basement + Ground through Third; DB Fourth is inconsistent and basement is missing. |
| 114 Main Hostel Dining Block (2) | Ground, First | S3 specifically supports first-floor offices/chambers and basement stores, but does not give total floors or confirm the database’s Ground-floor entity. |
| 115 Multipurpose Hall (2) | Ground, First | No floor levels are specified in S3. |

The DB floor labels/number values are not equivalent to official architectural floors by themselves; the source comparisons above are evidence gaps/conflicts only and do not change records.

### Rooms and equipment

- The 27 existing room records are IDs 136–162, all `simulated_demo` / `Unverified`, with `data_source: Unverified legacy/development layout`. Their labels are `MAI-01`–`03`, `INN-01`–`03`, `CEN-01`–`03`, `AUD-01`–`03`, `CAN-01`–`02`, `NOR-01`–`02`, `SPO-01`–`02`, `ADM-01`–`03`, `STU-01`–`03`, and `SMA-01`–`03`. They are attached to demo building IDs 51–60, have no `floor_id`, `room_number`, campus field or source URL. No exact label match to S2’s official department room schedule was found.
- The 20 existing equipment records are IDs 101–120, all `simulated_demo` / `Unverified`, with `data_source: Unverified legacy/development equipment`. Each demo building ID 51–60 has generic `Climate system` / `Air Conditioner` and `Power backup` / `Generator` entries. They have no official source URL or individual device ID, and the inspected source material does not validate these specific records or their building assignments.
- Officially documented equipment categories/types include the lab items in S7 and S20, hostel utilities in S3, RO systems in S6 and campus-level power capacities in S1. None of these documents supplies asset tags/serials or maps the records to these 20 generic MongoDB equipment documents. Do not treat similar equipment categories as confirmation of an existing asset.
- No existing room or equipment records are classed `admin_registered` or source-verified in this BMSCE snapshot. Official room codes/lab names in S2 are new research evidence and do not match the current simulated room labels.

## Conflicts and unresolved points

1. **Hostel location:** S3 describes hostels in/adjacent to the BMSCE campus and a southern hostel complex. S4’s first-year 2026–27 section says all listed first-year hostels are outside campus, while its unit table includes the same Unit I–IV names. Confirm boundary/location and which accommodation units are represented by campus infrastructure before assigning `campus_id: 6` to individual hostel assets.
2. **Hostel room/capacity details:** S3 gives Main Hostel Phase I capacity of 76; S4 gives 36 rooms/72 seats. This is a source conflict, not resolvable by inference.
3. **Hostel floors vs DB:** IDs 106, 111, 112 and 113 have the level omissions/extras described above. Confirm current as-built levels with Facilities before relying on or replacing any entries.
4. **Workshop floors:** official record S6 documents Ground, Second and Fourth floor locations, whereas the DB has Ground and First only. This likely means the DB floor set is partial, but the official material does not establish a complete count.
5. **Building alias ambiguity:** generic “Academic Block” may refer to the B.S. Narayan Platinum Jubilee Academic Block, but the DB does not provide that exact identity or evidence. “MCA Block” must not be silently mapped to “PG Block.”
6. **Currentness and entity-level location:** official room/lab schedules have many identifiers but mostly lack building/floor parents; the report source dates/revisions vary. Obtain a current Facilities-approved room register, floor plans, stable asset IDs, and building aliases before linking or importing.

## Data still needed from BMSCE Facilities / departments

- Authoritative, current building register with official names/aliases, campus-boundary inclusion, building IDs/locations and complete floor counts/plans.
- Current mapping of each room/classroom/lab identifier to exactly one building and floor; clarify duplicate or combined lab names and the revision date of the mandatory disclosure schedule.
- Confirmation of whether the listed hostels fall within the campus twin’s defined campus boundary, reconciliation of the two hostel pages, and current capacities/floor plans.
- Asset inventory with unique device/equipment tags, type, make/model, room/building, status and last-verified date. Published model lists and aggregated utility capacities are not asset registers.
- Confirmation of which current demo and administrator-registered records, if any, correspond to real entities. The report does not recommend deleting or changing any existing record.

## Import-readiness recommendation

**Not ready for an approved infrastructure import.** Evidence is sufficient to build a human-reviewed candidate dataset for individual facilities, published room codes, selected floors, hostel facilities and named equipment models. It is not sufficient to resolve a complete hierarchy or safely map all findings to the existing records. Before an import review manifest is prepared, a reviewer should select only specific source-backed facts, resolve building/floor parents, record source dates and independent review notes, and obtain Facilities confirmation for conflicts and unique asset identities. Do not promote the existing 20 buildings, 36 floors, 27 rooms or 20 equipment records on the basis of this report.

## Inspection boundary

MongoDB inspection was read-only. No infrastructure importer, app startup, index command, MongoDB write, or project UI/API/schema change was performed. This document is the only project file created for this task. No verification status was changed.
