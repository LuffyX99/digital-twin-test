# Sir MVIT infrastructure research

**Research date:** 2026-11-28  
**Scope:** Public official Sir MVIT sources and read-only comparison with the configured `smart_campus` MongoDB. This is a research report, not an importer dataset or a verification decision.

## 1. Executive summary

Official Sir MVIT sources publish useful but incomplete infrastructure information. The strongest structured source is the college's [Corrected Mandatory Disclosure](https://www.sirmvit.edu/wp-content/uploads/2026/03/Corrected-Mandatory-Disclosure_compressed.pdf), section 18.15 and Annexures 29–34. It identifies five block labels used in a classroom schedule, 70 identifiable classroom rows with room codes and desk counts, laboratory/space names and some room codes/areas, and departmental equipment/software lists. The official department pages add research equipment, named facilities and lab counts. Most sources do not provide a complete, current building-to-floor-to-room hierarchy or asset-tagged inventory.

The project directory identifies Sir M. Visvesvaraya Institute of Technology (Sir MVIT) as **college-directory ID 1**, linked to **campus ID 11**. The task attachment called it college 2; that is incorrect in the live database: directory ID 2 is R.V. College of Engineering and links to campus ID 5. A separate **campus ID 4** has a Sir MVIT-like name/address but is explicitly simulated and has ten generic demo buildings. It is not the verified Sir MVIT campus record and must not be merged or used as a parent without a separate identity review.

For campus 11, the live database currently has **0 buildings, 0 floors, 0 rooms and 0 equipment records**. Campus 11 is marked `Verified` only for institution identity (`data_classification: institution_identity_only`); this does not verify infrastructure. Campus 4's ten buildings are all `Unverified legacy/development layout`; the read-only query found no floor, room or equipment rows attached to those ten building IDs.

Research-level observation counts in this report are defined and limited as follows; they are not an exhaustive inventory or a count of unique physical assets:

| Observation type | Count | Counting basis and limit |
|---|---:|---|
| Building/block/location labels | 10 | Five block labels in Annexure 29 plus five other distinct published location labels. These are name observations, not a claim of ten distinct buildings; aliases remain unresolved. |
| Floor facts | 2 | Library described as extending across two floors; Transport Office located on the first floor of the Electrical Engineering Block. No complete building floor count was found. |
| Classroom/room rows | 70 | Annexure 29 numbers 70 identifiable classroom rows with room codes and desk counts. Its final blank-room row contains the aggregate desk total 2261, not another classroom. |
| Laboratory/lab-space rows | 57 | Named Annexure 30 observations after excluding the blank Mathematics row, three ETE classroom rows, and EEE Department Library/Faradays Seminar Hall rows. Survey Stores is retained as a named space. Composite slash-separated rows remain one observation. |
| Equipment/software listing rows | 34 | A deliberately bounded sample from the CSE, ECE, Mechanical, Civil and Biotechnology departmental lists cited below. Rows may describe a grouped configuration, software, or several equipment types; this is not a unit/asset count. Annexure 34 contains additional uncounted lists. |

None of these research observations is marked `Verified`. Published claims with enough detail to identify a name, code, location, or equipment type are treated as candidates for human review; uncertain parents, aliases and source conflicts remain explicitly unresolved.

## 2. Research scope and evidence conventions

The review used official Sir MVIT web pages and documents only as infrastructure evidence. Official pages were checked on the research date; a page's appearance on the official domain does not independently establish its currentness or the physical status of a listed item. Where the source gives no publication/update date, this report says so. PDF page numbers below refer to printed or extracted report pagination where available; Annexure numbers/section headings are used when the PDF has no stable printed page reference.

Statuses below are research classifications, not application verification statuses:

- **Candidate for Import:** an explicit published observation that may be considered for later human review; not import approval.
- **Needs Review:** exact identity, currentness, category, scope, or interpretation needs confirmation.
- **Parent Relationship Unconfirmed:** source does not establish the required building/floor/room/campus parent.
- **Source Conflict:** official sources disagree or the record description is inconsistent across sources.
- **Insufficient Evidence:** source is too general to identify an individual infrastructure record.

No telephone extension, photograph, code pattern, or familiar naming convention is used to invent a room, floor, alias, building ID, or equipment identity.

## 3. Confirmed college and campus identity

| Record | Live database identity | Interpretation |
|---|---|---|
| College directory | `college_directory.id: 1`; name `Sir M. Visvesvaraya Institute of Technology (Sir MVIT)`; city Bengaluru; state Karnataka; `campus_id: 11`; `verification_status: Verified`; `data_classification: institution_identity_only` | Matches the target institution. The `Verified` value is institution identity only. |
| Verified institutional campus | `campuses.id: 11`; name `Sir M. Visvesvaraya Institute of Technology`; Bengaluru, Karnataka; address `Krishnadevaraya Nagar, Hunasamaranahalli, Off International Airport Road`; official URL `https://www.sirmvit.edu/`; `verification_status: Verified`; `data_classification: institution_identity_only` | Exact campus record associated with directory ID 1. Identity/location match the official Sir MVIT site and AQAR. It does not verify campus infrastructure. |
| Directory ID 2 | `R.V. College of Engineering`, linked to campus ID 5, currently `Unverified` | Not Sir MVIT. Do not use college ID 2 as Sir MVIT. |
| Similar simulated campus | `campuses.id: 4`; name `sir m visvesvaraya institute of technology main building`; data source/classification `Simulated`; location fields are malformed relative to the verified campus record | Separate simulated legacy record. No alias or identity merge is asserted. |

The official [Overview](https://www.sirmvit.edu/overview/) identifies Sir M. Visvesvaraya Institute of Technology and locates it on Ballary Road near the Air Force station, Yelahanka, near Bengaluru International Airport. The official [AQAR 2022–23](https://www.sirmvit.edu/wp-content/uploads/2025/05/AQAR-report-2022-23.pdf), Part A, pp. 1–2, lists the institution name and its Krishnadevaraya Nagar / International Airport Road / Hunasamaranahalli, Bengaluru, Karnataka address. These support the college identity and Bengaluru/Yelahanka-area campus identity only.

## 4. Official source register

| Ref. | Official source URL | Section/page and use | Limitations |
|---|---|---|---|
| S1 | [Sir MVIT Overview](https://www.sirmvit.edu/overview/) | Institute description and location; campus area; facilities; power source; hostels, staff quarters, guest house, cafeteria and sports. | Web page has no visible publication date; broad institutional summaries, not an asset register. |
| S2 | [Sir MVIT home page](https://www.sirmvit.edu/) | Current institutional name, programs, campus summary, current notices/tenders. | Home-page notices include proposed works; a tender is not evidence that a building is completed or occupied. |
| S3 | [Self Study Report (SSR)](https://www.sirmvit.edu/wp-content/uploads/2023/11/SSR.pdf) | Criterion 4, Infrastructure and Learning Resources, printed PDF pp. 51 onward; sports, learning resources, utilities; states campus area as 136 acres. PDF text shows 29-11-2023. | Institutional narrative and aggregate facts, not itemized current building or room schedule. |
| S4 | [AQAR 2023–24](https://www.sirmvit.edu/wp-content/uploads/2025/06/AQAR-2023-24.pdf) | Criterion 4.1.1–4.1.3, printed pp. 30–32; states 133 acres, 71 ICT classrooms, 1000+ computers, 500 Mbps internet and sports/facility descriptions. The document shows 23-05-2025. | Counts refer to the report period and do not identify room parents or individual devices. |
| S5 | [AQAR 2022–23](https://www.sirmvit.edu/wp-content/uploads/2025/05/AQAR-report-2022-23.pdf) | Part A identity/address; Criterion 4.1, printed pp. 22–24; 133 acres, ICT classrooms, library dimensions/floors; p. 26 IT and MBA/BT/MCA block statement. | Report year is 2022–23; document posted later. Narrative counts need not share the same definition as other schedules. |
| S6 | [Corrected Mandatory Disclosure](https://www.sirmvit.edu/wp-content/uploads/2026/03/Corrected-Mandatory-Disclosure_compressed.pdf) | Section 18.15; Annexure 29 classroom details; Annexure 30 lab/space areas; Annexure 31 exam seating and safety references; Annexure 32 hostel; Annexure 34 major equipment/facility lists. | The corrected PDF is hosted under a 2026/03 path, but some attached schedules are dated 13-05-2024. The disclosure is not a current as-built plan; composite labels and table scopes need interpretation. |
| S7 | [AICTE Mandatory Disclosure 2022–23](https://www.sirmvit.edu/wp-content/uploads/2023/07/AICTE-MANDATORY-DISCLOSURE-2022-23..pdf) | Section 15: 72 classrooms, 9 tutorial rooms, 79 laboratories, 3 computer centres. | Different report/schedule and likely different counting basis from current classroom rows. Conflict remains unresolved. |
| S8 | [Facilities](https://www.sirmvit.edu/facilities/) | Sports, canteen, health care, hostels, library, R&D centres and staff quarters. | Some figures conflict with newer pages/reports; page publication date not apparent. |
| S9 | [Hostel](https://www.sirmvit.edu/hostel/) | Men’s hostel Units I–V and capacities; ladies’ units I–III; shared hostel amenities. | No building plans, floor counts, room-number schedule, or unit-by-unit physical parent map. |
| S10 | [Transport Facility](https://www.sirmvit.edu/transport-facility/) | Transport office location: first floor, Electrical Engineering Block, next to Coffee Shop. | One office location, not a total floor count or proof of alias with `EE BLOCK`. |
| S11 | [Campus layout plan](https://www.sirmvit.edu/wp-content/uploads/2018/09/Sirmvit-Campus-Layout-Plan.pdf) | Linked from Facilities page as campus layout plan. | Published in 2018; scanned/image PDF text extraction did not expose a reliable textual building list in this review. Use the actual plan and Facilities confirmation before relying on exact names/relationships. |
| S12 | [Department of Computer Science & Engineering](https://www.sirmvit.edu/department-of-computer-science-engineering/) and [CSE Research Centre](https://www.sirmvit.edu/department-of-computer-science-engineering-research-centre-details/) | Six CSE software/hardware labs; research systems and servers. | Does not assign all labs to building/floor/room or provide serial/asset IDs; page mixes information from different dates. |
| S13 | [Department of Information Science & Engineering](https://www.sirmvit.edu/department-of-information-science-engineering/) and [ISE Research Centre](https://www.sirmvit.edu/department-of-information-science-engineering-research-centre-details/) | Department labs/research facilities; Annexure 30 has ISE lab room labels and areas. | Some source rows reuse a room code for multiple lab activities; do not treat each activity as a separate room. |
| S14 | [Department of Electronics & Communication](https://www.sirmvit.edu/department-of-electronics-communication/) | Department lab list, equipment/software and facilities; says 14 laboratories. | No building or floor mapping for all labs; page updates and schedules may be from different years. |
| S15 | [Department of Electrical & Electronics Engineering](https://www.sirmvit.edu/department-of-electrical-electronics-engineering/) | Named teaching labs and research-centre equipment/software; current page also reports an Electric Vehicle Centre of Excellence. | Latest news confirms an inauguration, not room/parent or individual equipment inventory. |
| S16 | [Department of Civil Engineering](https://www.sirmvit.edu/department-of-civil-engineering/) | Eight named research labs and categorized research equipment/facilities; also event locations such as Civil CAD Lab and Sir M.V. Seminar Hall. | Event venues do not establish a complete parent hierarchy; research equipment entries include grouped items. |
| S17 | [Mechanical Engineering Research Centre](https://www.sirmvit.edu/department-of-mechanical-engineering-research-centre-details/) and [Mechanical Engineering](https://www.sirmvit.edu/mechanical-engineering-new/) | Named equipment, models/specifications/capacity and teaching facilities. | No source room/building assignment for most listed equipment; some rows are facility/software descriptions rather than tagged assets. |
| S18 | [Department of Biotechnology](https://www.sirmvit.edu/biotechnology/) | Department facilities and equipment; published Bioinformatics R&D Lab equipment includes Lenovo ThinkCentre M93P desktops with ISO-style codes. | The page does not provide full spatial hierarchy or current status/serial numbers. |
| S19 | [Department of Electronics & Telecommunication Engineering](https://www.sirmvit.edu/department-of-telecommunications-engineering/) | Eight labs, project/innovation lab, library, seminar hall and classrooms; Annexure 30 includes NB-coded lab/classroom labels and areas. | Department page lacks floor/building plan; do not infer floors from code digits. |
| S20 | [Department of Physics](https://www.sirmvit.edu/department-of-physics/) | Two undergraduate labs and approximate areas. | Does not establish building/floor/room codes. |
| S21 | [Department of MBA](https://www.sirmvit.edu/department-of-mba/) | Counts of HOD room, office, staff rooms, classrooms, seminar/discussion rooms and project/library facilities. | Counts are department totals, not named room IDs or building/floor assignments. |
| S22 | [Physical Education & Sports](https://www.sirmvit.edu/department-of-physical-education-sports/) | Sports facilities and department information. | Facility details do not define building/floor parents. |
| S23 | [Solar/geotagged infrastructure report](https://www.sirmvit.edu/wp-content/uploads/2025/05/7.1.2_geotag.pdf) | Solar plant and solar-water-heater capacities by named hostel/unit/new-block locations. | Capacities are system/location observations; no unique asset tags or complete equipment register. |
| S24 | [Telephone Directory](https://www.sirmvit.edu/telephone-directory/) | Department/office extension directory. | Extensions are telephone identifiers, never room numbers. |
| S25 | [Sir MVIT home page construction notices](https://www.sirmvit.edu/) | Notices include tender for construction of an Academic Building and a Girls’ Mess Building. | Tender/notice only; not proof of completed infrastructure. |

## 5. Building and block observations

### Explicit block labels in the classroom schedule

The Corrected Mandatory Disclosure, Annexure 29, labels classroom rows by **SCIENCE BLOCK**, **ME BLOCK**, **EE BLOCK**, **MCA BLOCK**, and **NEW BLOCK**. The schedule explicitly associates room codes with those labels. It does not provide a complete campus map, official building IDs, construction/occupancy status, or a full floor register. Status: **Candidate for Import** as source-name observations, subject to independent review and confirmation of current identity/campus membership.

Other official source labels/location descriptions include **Library and Information Centre in an independent spacious block** (Facilities); **New Library Block** (Civil department event report, site visit dated 24 June 2024); **Block 5** (Civil department site visit dated 1 February 2024); **Electrical Engineering Block** (Transport Office address); and **MBA/BT/MCA block** (AQAR 2022–23, English Language Laboratory location). These are additional building/location-name observations, not established aliases or necessarily five additional unique buildings. Status: **Needs Review** and, where the parent or identity is not explicitly established, **Parent Relationship Unconfirmed**.

Do not automatically equate:

- `EE BLOCK` with `Electrical Engineering Block`;
- the independently described Library block with `New Library Block`;
- `New Block` with any named academic-building tender or other block;
- `MBA/BT/MCA block` with three independently verified block buildings;
- `Block 5` with any of the other numbered or named blocks.

The home-page notice for construction of an **Academic Building** and a Girls’ Mess Building records proposed work only. It is not counted among completed building identities. Status: **Needs Review** (completion and current existence unavailable).

### Area conflict

Sir MVIT's official [Overview](https://www.sirmvit.edu/overview/) and home page, the 2022–23 and 2023–24 AQARs, and the 2026–27 handbook describe approximately **133 acres** (the Overview also says 53.8 hectares, approximately 133 acres). The 2023 SSR, Criterion 4.1.1, says **136 acres**. These are official but non-matching claims from different reports/contexts. Later publications consistently use 133 acres, but this review does not decide whether the SSR used a different boundary or whether one figure is an error. Status: **Source Conflict**; obtain the institution's current property/boundary statement before storing an authoritative area.

## 6. Floor observations

Explicit floor information located in the reviewed sources:

| Observation | Source statement | Limit | Status |
|---|---|---|---|
| Library and Information Centre | AQAR 2022–23, Criterion 4.2.1, printed p. 24: centrally located in an independent block, 1,400.8 m² across **two floors**. | Does not name the block or provide the two floor labels/IDs. It may or may not be the later-mentioned New Library Block. | `Parent Relationship Unconfirmed` |
| Transport Office | Transport Facility page: Transport Department, **First floor, Electrical Engineering Block**, next to Coffee Shop. | Establishes one office location only; does not prove the total floor count or identify the Electrical Engineering Block with the `EE BLOCK` classroom schedule. | `Candidate for Import` location observation; building alias `Needs Review` |

Room codes such as `B202`, `M104`, `E302`, `NB412`, and `MCA201` may look floor-coded, but the sources do not state a floor-numbering rule. Their digits are retained only as source-published room codes. They are not converted into floor numbers. No complete floor count for any named block was found.

## 7. Classroom and room observations

The Corrected Mandatory Disclosure, Annexure 29, numbers 70 identifiable classroom rows (1 through 70) with `BLOCKS`, `ROOM NO`, and `NO OF DESKS`. Counts of named rows are Science Block 14; ME Block 12; EE Block 12; MCA Block 11; New Block 21. Although the NEW BLOCK cell has a rowspan of 22, only 21 named New Block rows appear. The final row has blank room and desk cells and the value 2261; this matches the sum of the desk counts across all 70 named rows, so it is the aggregate desk total, not another classroom. Examples include Science Block `B102` (32 desks), `B104 (TUTORIAL)` (20), ME Block `M004` (42), EE Block `E202` (35), MCA Block `MCA 004` (31), and New Block `NB412` (38). The schedule's room/block and desk columns are evidence; they do not establish floor IDs.

Annexure 31 has separate examination seating schedules with room codes and seat capacities (including New Block and MCA rooms). These appear to overlap with the classroom schedule; they are not counted again as distinct rooms. Desk counts and exam seat capacities are different measures and should not be treated as contradictory without a reconciled current room register.

Annexure 30 and departmental pages also name lab rooms, for example EEE `E001`/`E002`/`E007`/`E008`, ECE/ISE lab codes, Physics `B-112`/`B-114`, and ETE `NB206`/`NB207`/`NB308`. These are captured as laboratory/space observations in the next section, not added to the count of 70 identifiable classroom rows. Exact normalization of `NB217` versus `NB-217`, `NB003B` versus `New Block-003B`, spacing variants, or repeated room code `011` requires the current Facilities room register. Do not assume that the same-looking code has one unique use across different source schedules.

Room/classroom observations are **Candidate for Import** only as published name/code claims; individual importer records still need human review and suitable building/floor relationships. No room ID, importer ID, floor ID, or room type is invented here.

## 8. Laboratories and research facilities

The selected Annexure 30 schedule yields **57 named lab/space observations** when Survey Stores is retained. The count excludes the blank Mathematics row, three ETE rows explicitly identified as classrooms, and the EEE Department Library and Faradays Seminar Hall. The department breakdown is Chemistry 1, Civil 8 (including Survey Stores), EEE 13, Biotechnology 8, ETE 3, Physics 2, Mechanical 12, ECE 6, and ISE 4. Composite slash-separated source rows remain one observation. Examples (source spellings retained) include:

- Civil: Engineering Geology Lab (86.5 m²), Hydraulic Lab (595.0 m²), Computer Aided Design Lab (111.9 m²), Geotechnical Engg. Lab (190.0 m²), Highway Lab (188.2 m²), Environmental Engg. Lab (110.2 m²), Concrete Lab (area blank), and Survey Stores (77.5 m²).
- EEE: Electrical Machines Lab `E002` (308.5 m²), DSP Lab `E001` (69.6 m²), Electronics Lab `E101`, Relay & HV Lab `E007`, Control System Lab `E108`, Basic Electrical Engineering Labs `E103`/`E104`, Power System Simulation Lab `E006`, Power Electronics Lab `E102`, Microcontroller Lab `E109`, Project Lab `E311`, I-Lab `E312`, and R&D Lab `E008`. The same schedule also labels a Department Library and Faradays Seminar Hall; those are not counted as labs.
- Biotechnology: Bioinformatics Lab; a combined Fermentation Technology/Biokinetics/Bioprocess Engineering row; Process Control, Unit Operation, Biochemistry and Enzyme Technology, Micro Biology, Cell Culture, and a combined Genetic Engineering/Plant Biotechnology/Molecular Biology row.
- ETE: NB206 Communication Lab (138.0 m²), NB207 Microwave Lab (138.0 m²), and NB308 Labview Lab (67.6 m²); NB217, NB315 and NB319 are explicitly called classrooms in this schedule.
- Physics: Physics Lab 1 `B-112` (111.0 m²), Physics Lab 2 `B-114` (138.8 m²).
- Mechanical: Basic Workshop (Welding/Fitting/Sheet metal works), Material Science Metallographic and Material Testing Lab, Machine Shop, Energy Conversion Lab, Heat and Mass Transfer Lab, Design Lab, Computer Aided Modelling and Analysis Lab, Computer Integrated Manufacturing and Automation Lab, Foundry and Forging Lab, Metrology and Measurement Lab, Computer Aided Engineering Drawing, and Computer Aided Machine Drawing.
- ECE: IoT Lab, CN/Wireless Communication Lab, Analog & Digital Lab, IPCC Lab, VLSI Lab, and Skill Lab.
- ISE: Lab No. 007A (32.0 m²), 007B (32.0 m²), 011 (32.0 m²), and 010 (16.0 m²).

Additional department-page claims include CSE six software/hardware laboratories, Civil eight named research labs, ECE 14 laboratories, ETE eight laboratories, and ISE eight laboratories (as also described in the 2026–27 handbook). These are department-level counts, not a campus-wide count. Do not add them to the 57 schedule rows: schedules overlap, count conventions differ, and the tables may be partial or dated.

Most lab names/areas are department-associated but not assigned an explicit building and floor. Some lab rows combine multiple named functions with slashes. Preserve those as one source row unless a current departmental register resolves separate rooms. Status: lab name/area observations with explicit detail are **Candidate for Import** for human review; spatial parents are **Parent Relationship Unconfirmed**.

## 9. Equipment and utilities

The official sources offer lists of types, specifications and selected quantities, but not a current, campus-wide asset-tagged inventory. The **34 equipment/software listing rows** counted in the report summary come from a bounded selection of source tables, not a full device count. Examples:

| Department/source | Published examples | What is and is not established |
|---|---|---|
| ECE research facilities (department page) | Spectrum Analyzer; Digital Oscilloscope; Microwave Klystron Testbench; Antenna Setup; OFT Kit; Microstrip Testbench; Matlab; Cadence; Raspberry Pi 4 Kit; ARM Cortex M3. | Type/model or software and stated purpose; no room, tag, serial number, current quantity or condition. |
| Mechanical Research Centre | Computerized Universal Testing Machine, 60-ton capacity; Computerized Diesel Engine Test Rig, single-cylinder four-stroke; Metallurgical Microscope, 1000X; Wear and Friction Monitor, model TR201LE; HVV E06 vacuum pump; metal melting/electric furnace and other listed tools/software. | Model/specification and intended use are published for selected rows; generally no exact room or unique asset ID. |
| Civil research facilities | Compression Testing Machine, CBR Apparatus, Marshall Stability Apparatus; UV-VIS Spectrometer, COD Apparatus, Turbidity Meter, Muffle Furnace, High Volume Sampler; E-Tabs. | Table groups several instrument types in one row; no units, IDs, locations or operational status. |
| CSE Research Centre | One listed configuration for **20 systems** and named server configurations (I SPACE-SCSI storage, I SPACE cloud-optimized, blade server). | 20 is a reported group quantity for a configuration, not 20 unique tagged records; specifications are published, not serial IDs or current operational status. |
| Biotechnology R&D Lab | Lenovo Desktop ThinkCentre M93P entries with ISO-style codes `BT/BIF/R&D/PC/01` through `/04` in the listed project lab table. | Stronger item identity clues than generic model mentions, but the source does not give serial numbers, current status, or building/floor/room parent. Codes are reported as published, not verified database IDs. |

The Corrected Mandatory Disclosure Annexure 34 contains further lab/workshop equipment and experimental-setup lists. It includes large grouped collections (for example, biotechnology equipment and CSE computing/server descriptions) and software/license counts. Those lists were not expanded into unique devices or added to the 34-row count. The separate [AQAR 2023–24](https://www.sirmvit.edu/wp-content/uploads/2025/06/AQAR-2023-24.pdf), p. 30, says computer labs have 1000+ computers; that is a campus-wide aggregate, not an itemized register.

Other utility observations:

- [Overview](https://www.sirmvit.edu/overview/): dedicated HT power connection from BESCOM and captive power-generating units; no ratings, unit count, exact plant location or asset IDs stated.
- [AQAR 2023–24](https://www.sirmvit.edu/wp-content/uploads/2025/06/AQAR-2023-24.pdf), p. 30 and [AQAR 2022–23](https://www.sirmvit.edu/wp-content/uploads/2025/05/AQAR-report-2022-23.pdf), pp. 22–23: campus-wide Wi-Fi and 500 Mbps internet statement. The 2022–23 AQAR also describes Wi-Fi/projectors/CCTV and reports 1058+ desktops in narrative, while another institutional metric reports 919 computers; those counts differ by section/scope.
- [Solar/geotagged infrastructure report](https://www.sirmvit.edu/wp-content/uploads/2025/05/7.1.2_geotag.pdf): 10 kW solar plant on rooftop of “new block,” with output used by an electronics laboratory there; solar water heaters by named hostel units with capacities, reported total 153 kW. It does not name an asset tag or map a particular room.
- [Corrected Mandatory Disclosure](https://www.sirmvit.edu/wp-content/uploads/2026/03/Corrected-Mandatory-Disclosure_compressed.pdf), §18.15: online exam facility stated as 500 nodes/1 Gbps, barrier-free provision described as ramps/lifts/toilet sidebars, and a fire/safety certificate is referenced as an attachment. These are institutional claims, not mapped devices, locations, certificate validity checks, or room-level assets.

No utility capacity or equipment source mention is treated as confirmation of a specific existing database asset. Status for aggregate facilities: **Insufficient Evidence** for individual importer equipment rows; specific source-listed models/types may be **Needs Review** pending an asset register and parent mapping.

## 10. Other campus facilities

Official sources document the following campus-level facilities without a complete building/room hierarchy:

- **Library:** Library and Information Centre; centralized library; e-resources, computers and digital management. Size conflict is discussed below. Its relation to `New Library Block` is not proven.
- **Hostels:** separate men's and women's accommodation, unit names and capacities on the current hostel page; mess blocks, drinking-water units and common facilities. No unit floor plans or room-number map.
- **Sports:** cricket and football grounds, volleyball/basketball courts, indoor stadium/badminton, table tennis/carrom/chess, gymnasium and outdoor sports area; aggregate area is described as 30 acres in SSR and 12.1 hectares on Overview (approximately the same scale).
- **Other services:** cafeteria, HDFC ATM, browsing/internet center, health-care access through Krishnadevaraya College of Dental Sciences & Hospital, staff quarters, guest house, college transport, R&D centers, seminar halls and auditorium. Most exact building/room parents are absent.
- **Access and safety:** ramps, lifts, toilet sidebars and a referenced fire/safety certificate in the mandatory disclosure; exact facilities by building, current certificate details and inspection status are not established by the text reviewed.
- **Water/sanitation:** hostel page mentions Aqua Guard units and solar hot water; SSR mentions safe drinking water, washrooms and sanitary waste disposal. Quantities, make/model, exact locations and operating status are unavailable.

These campus-level facts generally have status **Candidate for Import** as facility observations only. They are not building/floor/equipment records without a source-backed parent and precise record granularity.

## 11. Existing MongoDB comparison

Read-only inspection used the project's configured MongoDB settings (`MONGODB_URI` / `MONGODB_DB`, defaulting to `mongodb://127.0.0.1:27017` / `smart_campus`). Queries read college directory, campus, building, floor, room and equipment documents and their parent relations. No startup/index initialization, migration or importer was run.

| Target/legacy relation | Buildings | Floors | Rooms | Equipment | Existing data status |
|---|---:|---:|---:|---:|---|
| Sir MVIT directory record ID 1 → campus ID 11 | 0 | 0 | 0 | 0 | Campus identity `Verified`, classification `institution_identity_only`; no infrastructure record exists under this campus snapshot. |
| Similar simulated campus ID 4 and its building IDs | 10 | 0 | 0 | 0 | All 10 buildings have `verification_status: Unverified` and `data_source: Unverified legacy/development layout`; campus itself is `Simulated`. No dependent floor/room/equipment rows were found for those building IDs. |

The ten campus-4 demo building names are `Main Building`, `Innovation Labs`, `Central Library`, `Auditorium`, `Canteen`, `North Parking`, `Sports Ground`, `Admin Block`, `Student Hostel`, and `Smart Energy Center`. Some labels resemble broad official facilities, but none establishes an exact identity/alias for the official schedule blocks. The official source names Science/ME/EE/MCA/New blocks do not exist as campus-11 database records. Do not rename, promote, or attach these demo buildings to campus 11 based on resemblance.

The live application collections use integer `id`, `campus_id`, and `building_id` fields; floors use a parent `building_id` and `floor_number`; rooms use `building_id`, optional `floor_id`, and room identifiers/name/type; equipment uses `building_id`, optional `room_id`, name/type and device/status fields. The importer writes to the existing `buildings`, `floors`, `rooms`, and `equipment` collections and requires fully resolved verified parents. A blank Sir MVIT campus-11 hierarchy means there are no application building/floor/room IDs to infer from this snapshot.

Potential duplicates/aliases to resolve before candidate-to-record mapping:

1. Simulated campus 4 may be mistaken for campus 11 because of its name and nearby coordinates, but its `Simulated` source and malformed location fields distinguish it; it is not a confirmed alternate Sir MVIT campus.
2. Campus 4's generic `Central Library` resembles the official Library and Information Centre, but official descriptions say an independent block and another source calls it New Library Block. No alias is established.
3. No exact existing campus-11 building, floor, room or equipment duplicate exists in the inspected collections, because those collections have no campus-11 infrastructure records.
4. Room-code variants/reuse within the official schedules require a current Facilities register before unique room records are created.

## 12. Source conflicts, gaps and uncertainty

### Source conflicts and scope differences

1. **Campus area:** 136 acres in the 2023 SSR versus 133 acres in later Overview/AQAR/handbook sources. No boundary or measurement reconciliation found.
2. **Classrooms and labs:** AICTE Mandatory Disclosure 2022-23 reports 72 classrooms, 9 tutorial rooms and 79 laboratories; AQAR 2022-23/2023-24 reports 71 ICT-enabled classrooms; Annexure 29 contains 70 identifiable named classroom rows. Reporting periods and counting definitions differ. The 57 lab/space rows counted here are a selected name/area schedule, not a complete laboratory total; they cannot reconcile the 79 count.
3. **Computers:** AQAR 2022–23 narrative states 1058+ desktops, while that report's extended profile reports 1006 campus computers; AQAR 2022–23 elsewhere reports 919 computers. AQAR 2023–24 says computer labs have 1000+ computers. These values have different sections/report periods and remain unreconciled.
4. **Library size:** Facilities page reports 1,700 m²; AQAR 2022–23 reports 1,400.8 m² across two floors. Neither source supplies a named building ID; current size and whether scopes differ require confirmation.
5. **Hostels:** Facilities page says four men's hostels accommodating about 640 boys and three women's hostels accommodating 580. The Hostel page/Annexure 32 says five men's units with total 946 and three women's units totaling 580. The 2023 handbook source reports women's capacity 560. Dates and unit counting likely differ; no source-grounded reconciliation is available.
6. **Building labels:** `EE BLOCK` and `Electrical Engineering Block`; `New Block` and the “new block” in solar report; the independent library block and “New Library Block”; `Block 5`; and `MBA/BT/MCA block` are not proven aliases. Keep these names separate.
7. **Room data:** Annexure 29 desk counts differ from Annexure 31 exam seating capacities for some same-looking rooms (e.g. NB003B: 37 desks vs 30 exam seats). These are different measures and can coexist. Their room-code formatting varies across annexures; do not normalize or merge records without Facilities confirmation.

### Missing information requiring Sir MVIT Facilities/department confirmation

- Current authoritative campus boundary/area statement and which trust-campus facilities belong to the engineering campus identity.
- Current building register with official names, aliases, stable identifiers, campus membership, construction/occupancy status, and building category.
- Approved as-built floor plans and complete floor counts/names for each building; interpretation of floor-coded room labels.
- A dated current room register reconciling classroom, tutorial, lab, exam, and department schedules; room type, capacity definition, and unique room code for each row.
- Exact building/floor/room parents for labs, research facilities, seminar halls, library, offices, hostels, utilities and equipment.
- Current hostel unit register, inclusion within the engineering campus boundary, current capacities and floor/room plans.
- Equipment/utility inventory with unique asset tag or serial, make/model, quantity at each location, status/condition, maintenance state, and last-verified date. Published aggregate capacities and lists do not satisfy this.
- Current and scope-defined counts for classrooms, tutorial rooms, labs, computers, library floor area/volumes, hostel units/capacities and campus acreage.
- Actual fire certificate, accessibility assessment and building-wise water/sanitation/safety records if those are to become infrastructure records.

## 13. Candidate import readiness

The sources are sufficient to prepare a **research candidate set** of block labels, 70 published classroom codes/capacities, selected laboratory names/areas, some department equipment types/specifications and campus facility claims. They are **not sufficient for a reviewed import dataset** because most building aliases, floor structures and parent relationships are unresolved, source schedules vary by date and scope, and there is no campus-11 infrastructure hierarchy in MongoDB to supply legitimate existing parent IDs.

The importer requires each row to carry an HTTPS source URL and a claimed `verification_status: "Verified"`, plus a separate matching approved review-manifest entry containing a real reviewer identity, independence attestation, review method, timestamp and substantive note. It also requires all parent records to be verified and relationships to resolve. The code does not authenticate sources/reviewers; a real reviewer must own the evidence decision. **No infrastructure is marked Verified here**, no human approval is asserted, and no campus-4 demo record is promoted.

No candidate JSON, importer input, or review manifest was created. No infrastructure data is ready for import; only facts ready for continued research and human review are identified.

## 14. Recommended next research steps

1. Obtain a current signed or Facilities-approved campus boundary and building register; resolve campus ID 11 as the sole Sir MVIT infrastructure target and investigate campus ID 4 separately without merging it.
2. Request as-built building/floor plans and an alias crosswalk for Science, ME, EE/Electrical Engineering, MCA, New Block, library block, Block 5, hostel units and combined labels.
3. Reconcile Annexures 29–31 with one current room register containing stable room codes, room types, floor IDs, capacities and department assignments.
4. Get department heads to confirm current labs, their exact physical parents and whether composite lab rows represent one or multiple spaces.
5. Obtain the tagged equipment/utility register; map listed official models and capacities to unique current assets only when the register supports the match.
6. Reconcile campus area, classroom/lab/computer totals, library area and hostel capacities against dated current statements.
7. Only after evidence and human review are complete, prepare candidate and manifest files as a separately authorized task; keep all unconfirmed relationships and records out of the importer input.

## Inspection boundary

MongoDB access was read-only. No MongoDB document or index was modified. No importer was run. No candidate JSON or review manifest was created. This task created only this report; no BMSCE file was modified.
