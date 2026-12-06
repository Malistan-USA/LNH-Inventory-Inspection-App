"""Fill the database with SAMPLE data (fictional names and numbers) for testing.

Run:  python -m server.seed
Safe to run more than once: existing rows are skipped.

Sample sign-in:  'Admin' with PIN 1234,  or 'Inspector A' / 'Inspector B' (no PIN)
"""
import json

from werkzeug.security import generate_password_hash

from server import DATA_DIR
from server.db import connect, init_db

DB_PATH = DATA_DIR / "inspection.db"


def seed():
    DATA_DIR.mkdir(exist_ok=True)
    init_db(DB_PATH)
    db = connect(DB_PATH)
    ins = "INSERT OR IGNORE INTO"

    db.execute(f"{ins} users (name, role, pin_hash) VALUES (?, 'admin', ?)",
               ("Admin", generate_password_hash("1234")))
    db.executemany(f"{ins} users (name, role) VALUES (?, 'inspector')",
                   [("Inspector A",), ("Inspector B",)])
    db.executemany(f"{ins} vendors (name, email) VALUES (?, ?)", [
        ("Sample Distributor", "orders@distributor.example"),
        ("Sample Vendor Two", "quality@vendor-two.example"),
    ])
    db.executemany(f"{ins} buyers (name, email) VALUES (?, ?)", [
        ("Sample Buyer", "buyer@company.example"),
    ])

    # A spec like the real sheet: sterile item, CoA required, prefix part match, AQL 10.0
    db.execute(f"""{ins} specifications
        (item_number, revision, category, item_description, user_department,
         item_type, item_type_other,
         cert_coa, cert_required_info, cert_required_phrases,
         label_expiration, label_mfr_lot, label_mfr_part, label_desc_general, label_sterile,
         label_other, graphics_req, dimensional_req, aql, special_packaging,
         effective_date, cco_number, revised_by, change_summary)
        VALUES ('90-0001', '01', 'spec_cert', 'Sample sterile item, 10 per box', 'DEPT',
                'other', 'Sample item',
                1, 'Part number and lot number, and: Tests=Pass. Conclusion: Accepted.', ?,
                1, 1, 1, 1, 1,
                '"Sterile" must be on the label', 'na', 'na', 10.0,
                'Packaged to prevent damage during shipment',
                '2026-01-15', 'CCO-0001', 'Sample Admin', 'New spec sheet')""",
               (json.dumps(["Tests=Pass", "Accepted"]),))
    spec_id = db.execute("SELECT id FROM specifications WHERE item_number='90-0001'").fetchone()[0]
    db.executemany(f"""{ins} spec_approved_parts
        (spec_id, manufacturer, mfr_part_number, package_size, match_prefix) VALUES (?, ?, ?, ?, ?)""",
        [(spec_id, "Sample Manufacturer A", "SMP100", "10/box", 1),
         (spec_id, "Sample Manufacturer B", "XB-2000", "10/box", 0)])

    # A non-inspection item
    db.execute(f"""{ins} specifications (item_number, revision, category, item_description)
                   VALUES ('90-0002', '00', 'non_inspection', 'Sample non-inspection item')""")
    spec2 = db.execute("SELECT id FROM specifications WHERE item_number='90-0002'").fetchone()[0]
    db.execute(f"""{ins} spec_approved_parts (spec_id, manufacturer, mfr_part_number)
                   VALUES (?, 'Sample Manufacturer A', 'GEN-55')""", (spec2,))

    db.commit()
    db.close()
    print(f"Sample data loaded into {DB_PATH}")
    print("Sign in as 'Admin' (PIN 1234) or 'Inspector A'.")


if __name__ == "__main__":
    seed()
