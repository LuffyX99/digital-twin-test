"""CLI for the separate source-backed infrastructure importer."""

import argparse
import sys
from pathlib import Path

from services.infrastructure_importer import (
    InfrastructureImporter, load_records, load_review_manifest, write_report,
)


def import_indexes_ready(database_api):
    requirements = (
        ("buildings", "registered_building_name_unique", [("campus_id", 1), ("name_key", 1)]),
        ("floors", "building_id_1_floor_number_1", [("building_id", 1), ("floor_number", 1)]),
        ("rooms", "registered_room_name_unique", [("building_id", 1), ("name_key", 1)]),
        ("rooms", "infrastructure_import_room_number_key_unique", [("building_id", 1), ("room_number_key", 1)]),
        ("equipment", "infrastructure_import_identity_unique", [("import_key", 1)]),
    )
    for collection_name, index_name, key in requirements:
        index = getattr(database_api.db, collection_name).index_information().get(index_name)
        if not index or index.get("key") != key or index.get("unique") is not True:
            return False
        if index_name == "infrastructure_import_room_number_key_unique" and (
            index.get("partialFilterExpression", {}).get("room_number_key") != {"$type": "string"}
        ):
            return False
        if index_name == "infrastructure_import_identity_unique" and (
            index.get("partialFilterExpression", {}).get("import_key") != {"$type": "string"}
        ):
            return False
    return True


def main(argv=None):
    parser = argparse.ArgumentParser(description="Validate or import source-reviewed campus infrastructure.")
    parser.add_argument("--input", required=True, help="JSON or CSV input file.")
    parser.add_argument("--review-manifest", required=True, help="Separately curated JSON source-review manifest.")
    parser.add_argument("--college-id", type=int, help="Restrict this run to one existing MongoDB campus ID.")
    parser.add_argument("--format", choices=("json", "csv"), help="Override format inferred from the file extension.")
    parser.add_argument("--dry-run", action="store_true", help="Validate and report without writing (the default).")
    parser.add_argument("--apply", action="store_true", help="Insert validated records; existing records are never updated or deleted.")
    parser.add_argument("--report", help="Optional path for a JSON import report.")
    args = parser.parse_args(argv)
    if args.dry_run and args.apply:
        parser.error("--dry-run and --apply cannot be used together.")
    if args.apply:
        # This prohibition precedes input loading, database-module import, index
        # inspection, client construction, and every database API call.
        report = {
            "dry_run": False,
            "college_id": args.college_id,
            "apply_state": "blocked_security_authorization_unavailable",
            "summary": {"inserted": 0, "skipped": 0, "updated": 0, "failed": 1},
            "records": [{
                "row": None,
                "status": "failed",
                "message": "Import activation is disabled in Step 24 quarantine-only mode; no database operation was performed.",
            }],
        }
        rendered = write_report(report)
        print(rendered)
        if args.report:
            try:
                Path(args.report).write_text(rendered + "\n", encoding="utf-8")
            except OSError as error:
                print(f"Could not save report file: {error}", file=sys.stderr)
        return 1

    try:
        records = load_records(args.input, args.format)
        reviews = load_review_manifest(args.review_manifest)
        import database
        index_ready = import_indexes_ready(database)
        report = InfrastructureImporter(database).run(
            records,
            dry_run=not args.apply,
            college_id=args.college_id,
            review_manifest=reviews,
        )
    except (OSError, ValueError) as error:
        parser.error(str(error))
    report["import_concurrency_indexes_ready"] = index_ready
    if not index_ready:
        report["concurrency_warning"] = (
            "One or more required unique indexes are absent or have a different definition. Dry-run is still read-only; "
            "do not use --apply until the approved migration procedure has provisioned them."
        )
    rendered = write_report(report)
    print(rendered)
    if args.report:
        try:
            Path(args.report).write_text(rendered + "\n", encoding="utf-8")
        except OSError as error:
            print(f"Could not save report file: {error}", file=sys.stderr)
    return 1 if report["summary"]["failed"] else 0


if __name__ == "__main__":
    sys.exit(main())
