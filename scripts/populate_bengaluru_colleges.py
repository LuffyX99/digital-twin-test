"""Populate MongoDB college_directory and campuses with verified Bengaluru college details.

Preserves the project's existing schema, verification rules, and data isolation:
- Updates both `college_directory` and `campuses` using `college_key`.
- Sets `verification_status: "Verified"` only when both a Wikidata entity ID (`Q[0-9]+`)
  and an HTTPS `official_source_url` are present.
- Leaves existing buildings, floors, rooms, sensors, and demo sandbox records untouched.
"""

from datetime import datetime, timezone

import database
from services.bengaluru_colleges import ensure_bengaluru_college_directory

VERIFIED_COLLEGE_DETAILS = {
    "Sir M. Visvesvaraya Institute of Technology (Sir MVIT)": {
        "college_entity_id": "Q7528280",
        "official_source_url": "https://www.sirmvit.edu/",
        "website": "https://www.sirmvit.edu/",
        "latitude": 13.151117,
        "longitude": 77.608108,
        "location_source_url": "https://www.wikidata.org/wiki/Q7528280",
        "address": "Krishnadevaraya Nagar, Hunasamaranahalli, Off International Airport Road, Bengaluru, Karnataka 562157",
    },
    "R.V. College of Engineering": {
        "college_entity_id": "Q7273419",
        "official_source_url": "https://rvce.edu.in/",
        "website": "https://rvce.edu.in/",
        "latitude": 12.923219,
        "longitude": 77.500659,
        "location_source_url": "https://www.openstreetmap.org/way/55685638",
        "address": "Mysore Road, Pattanagere, RV Vidyaniketan Post, Bengaluru, Karnataka 560059",
    },
    "B.M.S. College of Engineering": {
        "college_entity_id": "Q4833841",
        "official_source_url": "https://www.bmsce.ac.in/",
        "website": "https://www.bmsce.ac.in/",
        "latitude": 12.941559,
        "longitude": 77.565989,
        "location_source_url": "https://www.openstreetmap.org/way/172845845",
        "address": "Bull Temple Road, Basavanagudi, Bengaluru, Karnataka 560019",
    },
    "Ramaiah Institute of Technology": {
        "college_entity_id": "Q6713103",
        "official_source_url": "https://www.msrit.edu/",
        "website": "https://www.msrit.edu/",
        "latitude": 13.029972,
        "longitude": 77.564972,
        "location_source_url": "https://www.wikidata.org/wiki/Q6713103",
        "address": "MSR Nagar, MSRIT Post, Mathikere, Bengaluru, Karnataka 560054",
    },
    "PES University": {
        "college_entity_id": "Q17082766",
        "official_source_url": "https://pes.edu/",
        "website": "https://pes.edu/",
        "latitude": 12.934236,
        "longitude": 77.534324,
        "location_source_url": "https://www.openstreetmap.org/relation/9553197",
        "address": "100 Feet Ring Road, Banashankari Stage III, Dwaraka Nagar, Bengaluru, Karnataka 560085",
    },
    "Bangalore Institute of Technology": {
        "college_entity_id": "Q4855053",
        "official_source_url": "https://bit-bangalore.edu.in/",
        "website": "https://bit-bangalore.edu.in/",
        "latitude": 12.955126,
        "longitude": 77.574198,
        "location_source_url": "https://www.openstreetmap.org/node/1323652934",
        "address": "Krishna Rajendra Road, V.V. Puram, Bengaluru, Karnataka 560004",
    },
    "Dayananda Sagar College of Engineering": {
        "college_entity_id": "Q5243051",
        "official_source_url": "https://www.dsce.edu.in/",
        "website": "https://www.dsce.edu.in/",
        "latitude": 12.908444,
        "longitude": 77.56625,
        "location_source_url": "https://www.wikidata.org/wiki/Q5243051",
        "address": "Shavige Malleshwara Hills, 1st Stage, Kumaraswamy Layout, Bengaluru, Karnataka 560111",
    },
    "Nitte Meenakshi Institute of Technology": {
        "college_entity_id": "Q15719138",
        "official_source_url": "https://www.nmit.ac.in/",
        "website": "https://www.nmit.ac.in/",
        "latitude": 13.128878,
        "longitude": 77.58725,
        "location_source_url": "https://www.openstreetmap.org/way/487587789",
        "address": "P.B. No. 6429, Yelahanka, Govindapura, Bengaluru, Karnataka 560064",
    },
    "Cambridge Institute of Technology": {
        "college_entity_id": None,
        "official_source_url": "https://engg.cambridge.edu.in/",
        "website": "https://engg.cambridge.edu.in/",
        "latitude": 13.011833,
        "longitude": 77.705338,
        "location_source_url": "https://www.openstreetmap.org/way/346544887",
        "address": "Jai Bhuvaneshwari Layout Road, SR Layout, Chikkabasavanapura, Krishnarajapuram, Bengaluru, Karnataka 560036",
    },
    "MVJ College of Engineering": {
        "college_entity_id": "Q6719155",
        "official_source_url": "https://mvjce.edu.in/",
        "website": "https://mvjce.edu.in/",
        "latitude": 12.984887,
        "longitude": 77.76228,
        "location_source_url": "https://www.openstreetmap.org/way/181469517",
        "address": "Near ITPB, Channasandra, Kadugodi, Bengaluru, Karnataka 560067",
    },
    "New Horizon College of Engineering": {
        "college_entity_id": "Q7008837",
        "official_source_url": "https://newhorizoncollegeofengineering.in/",
        "website": "https://newhorizoncollegeofengineering.in/",
        "latitude": 12.934311,
        "longitude": 77.692512,
        "location_source_url": "https://www.openstreetmap.org/way/672512845",
        "address": "Ring Road, Bellandur Post, Near Marathahalli, Bengaluru, Karnataka 560103",
    },
    "CMR Institute of Technology": {
        "college_entity_id": "Q5012995",
        "official_source_url": "https://www.cmrit.ac.in/",
        "website": "https://www.cmrit.ac.in/",
        "latitude": 12.966654,
        "longitude": 77.711623,
        "location_source_url": "https://www.openstreetmap.org/way/122691466",
        "address": "132, AECS Layout, ITPL Main Road, Kundalahalli, Bengaluru, Karnataka 560037",
    },
    "Dr. Ambedkar Institute of Technology": {
        "college_entity_id": "Q5303957",
        "official_source_url": "https://www.drait.edu.in/",
        "website": "https://www.drait.edu.in/",
        "latitude": 12.964598,
        "longitude": 77.506586,
        "location_source_url": "https://www.openstreetmap.org/way/113384298",
        "address": "Outer Ring Road, Near Jnana Bharathi Campus, Mallathahalli, Bengaluru, Karnataka 560056",
    },
    "IIIT Bangalore": {
        "college_entity_id": "Q1666651",
        "official_source_url": "https://www.iiitb.ac.in/",
        "website": "https://www.iiitb.ac.in/",
        "latitude": 12.844302,
        "longitude": 77.663292,
        "location_source_url": "https://www.openstreetmap.org/way/231559501",
        "address": "26/C, Opposite Infosys Gate, Electronics City Phase 1, Hosur Road, Bengaluru, Karnataka 560100",
    },
    "Christ University": {
        "college_entity_id": "Q5108941",
        "official_source_url": "https://christuniversity.in/",
        "website": "https://christuniversity.in/",
        "latitude": 12.93378,
        "longitude": 77.60516,
        "location_source_url": "https://www.openstreetmap.org/way/38774082",
        "address": "Dharmaram College Post, Hosur Road, Bengaluru, Karnataka 560029",
    },
    "Jain University": {
        "college_entity_id": "Q6124019",
        "official_source_url": "https://www.jainuniversity.ac.in/",
        "website": "https://www.jainuniversity.ac.in/",
        "latitude": 12.918183,
        "longitude": 77.591853,
        "location_source_url": "https://www.openstreetmap.org/way/1560963288",
        "address": "44/4, District Fund Road, Jayanagar 9th Block, Bengaluru, Karnataka 560069",
    },
    "Bangalore University": {
        "college_entity_id": "Q3519221",
        "official_source_url": "https://bangaloreuniversity.ac.in/",
        "website": "https://bangaloreuniversity.ac.in/",
        "latitude": 12.943934,
        "longitude": 77.509184,
        "location_source_url": "https://www.openstreetmap.org/relation/14073160",
        "address": "Jnana Bharathi Campus, Mysore Road, Bengaluru, Karnataka 560056",
    },
    "St. Joseph's University": {
        "college_entity_id": "Q7589124",
        "official_source_url": "https://www.sju.edu.in/",
        "website": "https://www.sju.edu.in/",
        "latitude": 12.962869,
        "longitude": 77.596795,
        "location_source_url": "https://www.openstreetmap.org/relation/17924744",
        "address": "36, Lalbagh Road, Shanthinagar, Bengaluru, Karnataka 560027",
    },
    "Mount Carmel College": {
        "college_entity_id": "Q6920020",
        "official_source_url": "https://mountcarmeluniversity.edu.in/",
        "website": "https://mountcarmeluniversity.edu.in/",
        "latitude": 12.993286,
        "longitude": 77.587841,
        "location_source_url": "https://www.openstreetmap.org/relation/17279306",
        "address": "58, Palace Road, Abshot Layout, Vasanth Nagar, Bengaluru, Karnataka 560052",
    },
    "NMKRV College for Women": {
        "college_entity_id": "Q48726314",
        "official_source_url": "https://nmkrv.edu.in/",
        "website": "https://nmkrv.edu.in/",
        "latitude": 12.932209,
        "longitude": 77.579484,
        "location_source_url": "https://www.wikidata.org/wiki/Q48726314",
        "address": "45/1, 22nd Cross, Jayanagar 3rd Block, Bengaluru, Karnataka 560011",
    },
    "Vijaya College": {
        "college_entity_id": "Q84999223",
        "official_source_url": "https://www.vijayacollegejnr.org/",
        "website": "https://www.vijayacollegejnr.org/",
        "latitude": 12.928024,
        "longitude": 77.586938,
        "location_source_url": "https://www.openstreetmap.org/way/55675143",
        "address": "30th Cross Road, Jayanagar 4th Block, Bengaluru, Karnataka 560011",
    },
    "National College": {
        "college_entity_id": "Q6971584",
        "official_source_url": "https://ncjayanagar.com/",
        "website": "https://ncjayanagar.com/",
        "latitude": 12.924733,
        "longitude": 77.578867,
        "location_source_url": "https://www.openstreetmap.org/way/40629484",
        "address": "33rd Cross Road, Jayanagar 7th Block, Bengaluru, Karnataka 560070",
    },
    "MES College": {
        "college_entity_id": "Q83513107",
        "official_source_url": "https://www.mesacs.in/",
        "website": "https://www.mesacs.in/",
        "latitude": 13.005405,
        "longitude": 77.56351,
        "location_source_url": "https://www.openstreetmap.org/way/114786251",
        "address": "Vidyasagara Prof. MPL Sastry Road, 15th Cross, Malleswaram, Bengaluru, Karnataka 560003",
    },
    "Seshadripuram College": {
        "college_entity_id": None,
        "official_source_url": "https://www.spmcollege.ac.in/",
        "website": "https://www.spmcollege.ac.in/",
        "latitude": 13.099833,
        "longitude": 77.587973,
        "location_source_url": "https://www.openstreetmap.org/way/82432618",
        "address": "27, Nagappa Street, Seshadripuram, Bengaluru, Karnataka 560020",
    },
}

# Academic details are kept separate so the location/verification block above stays
# focused on source-backed identity and coordinates. Values are taken from the
# institution's official website or its Wikidata entity (inception P571 / affiliation P1416).
ACADEMIC_DETAILS = {
    "Sir M. Visvesvaraya Institute of Technology (Sir MVIT)": {
        "university": "Visvesvaraya Technological University (VTU), Belagavi",
        "established_year": 1986,
    },
    "R.V. College of Engineering": {
        "university": "Visvesvaraya Technological University (VTU), Belagavi",
        "established_year": 1963,
    },
    "B.M.S. College of Engineering": {
        "university": "Visvesvaraya Technological University (VTU), Belagavi",
        "established_year": 1946,
    },
    "Ramaiah Institute of Technology": {
        "university": "Visvesvaraya Technological University (VTU), Belagavi",
        "established_year": 1962,
    },
    "PES University": {
        "university": "PES University (deemed-to-be university)",
        "established_year": 1988,
    },
    "Bangalore Institute of Technology": {
        "university": "Visvesvaraya Technological University (VTU), Belagavi",
        "established_year": 1979,
    },
    "Dayananda Sagar College of Engineering": {
        "university": "Visvesvaraya Technological University (VTU), Belagavi",
        "established_year": 1979,
    },
    "Nitte Meenakshi Institute of Technology": {
        "university": "Visvesvaraya Technological University (VTU), Belagavi",
        "established_year": 2001,
    },
    "Cambridge Institute of Technology": {
        "university": "Visvesvaraya Technological University (VTU), Belagavi",
        "established_year": 2001,
    },
    "MVJ College of Engineering": {
        "university": "Visvesvaraya Technological University (VTU), Belagavi",
        "established_year": 1982,
    },
    "New Horizon College of Engineering": {
        "university": "Visvesvaraya Technological University (VTU), Belagavi",
        "established_year": 2001,
    },
    "CMR Institute of Technology": {
        "university": "Visvesvaraya Technological University (VTU), Belagavi",
        "established_year": 2000,
    },
    "Dr. Ambedkar Institute of Technology": {
        "university": "Visvesvaraya Technological University (VTU), Belagavi",
        "established_year": 1980,
    },
    "IIIT Bangalore": {
        "university": "International Institute of Information Technology Bangalore (deemed-to-be university)",
        "established_year": 1999,
    },
    "Christ University": {
        "university": "Christ University (deemed-to-be university)",
        "established_year": 1969,
    },
    "Jain University": {
        "university": "JAIN (Deemed-to-be University)",
        "established_year": 1990,
    },
    "Bangalore University": {
        "university": "Bangalore University (state university)",
        "established_year": 1964,
    },
    "St. Joseph's University": {
        "university": "St. Joseph's University (deemed-to-be university)",
        "established_year": 1882,
    },
    "Mount Carmel College": {
        "university": "Mount Carmel University (deemed-to-be university)",
        "established_year": 1948,
    },
    "NMKRV College for Women": {
        "university": "Dr. Manmohan Singh Bengaluru City University",
        "established_year": 1973,
    },
    "Vijaya College": {
        "university": "Dr. Manmohan Singh Bengaluru City University",
        "established_year": 1989,
    },
    "National College": {
        "university": "Dr. Manmohan Singh Bengaluru City University",
        "established_year": 1965,
    },
    "MES College": {
        "university": "Dr. Manmohan Singh Bengaluru City University",
        "established_year": 1956,
    },
    "Seshadripuram College": {
        "university": "Dr. Manmohan Singh Bengaluru City University",
        "established_year": 1973,
    },
}


def main():
    database.init_db()
    ensure_bengaluru_college_directory()
    now = datetime.now(timezone.utc).isoformat()
    updated_count = 0
    verified_count = 0

    for name, details in VERIFIED_COLLEGE_DETAILS.items():
        key = database.make_college_key(name, "Bengaluru", "Karnataka")
        record = database.find_one("college_directory", {"college_key": key})
        if not record:
            print(f"SKIP (not in directory): {name}")
            continue
        campus_id = record["campus_id"]
        entity_id = details.get("college_entity_id")
        official_url = details.get("official_source_url")
        is_verified = bool(entity_id and official_url and official_url.startswith("https://"))

        updates = {
            "address": details["address"],
            "website": details["website"],
            "official_source_url": official_url,
            "latitude": details["latitude"],
            "longitude": details["longitude"],
            "location_source_url": details["location_source_url"],
            "updated_at": now,
        }
        academic = ACADEMIC_DETAILS.get(name)
        if academic:
            updates.update(academic)
        if is_verified:
            updates.update({
                "college_entity_id": entity_id,
                "wikidata_entity_id": entity_id,
                "verification_status": "Verified",
                "source": "Official College Website",
                "data_source": "Official College Website & Wikidata/OSM",
                "data_classification": "verified_external",
            })
            verified_count += 1
        else:
            updates.update({
                "verification_status": "Unverified",
                "source": "OpenStreetMap & Official College Website",
                "data_source": "OpenStreetMap & Official College Website (no standalone Wikidata ID)",
                "data_classification": "unverified_directory",
            })

        database.update_one("college_directory", {"campus_id": campus_id}, {"$set": updates})
        database.update_one("campuses", {"id": campus_id}, {"$set": updates})
        updated_count += 1

    print(f"Updated {updated_count} colleges ({verified_count} Verified, {updated_count - verified_count} Unverified with full coordinates & website).")


if __name__ == "__main__":
    main()
