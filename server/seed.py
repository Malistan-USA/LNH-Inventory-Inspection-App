"""Fill the database with SAMPLE data (fictional names and numbers) for testing.

Run:  python -m server.seed
Safe to run more than once: existing rows are skipped.
"""
from server import DATA_DIR
from server.db import connect, init_db

DB_PATH = DATA_DIR / "inspection.db"


def seed():
    DATA_DIR.mkdir(exist_ok=True)
    init_db(DB_PATH)
    db = connect(DB_PATH)
    ins = "INSERT OR IGNORE INTO"

    db.executemany(f"{ins} users (name) VALUES (?)", [("Inspector A",), ("Inspector B",)])
    db.executemany(f"{ins} vendors (name, email) VALUES (?, ?)", [
        ("Sample Vendor One", "orders@vendor-one.example"),
        ("Sample Vendor Two", "quality@vendor-two.example"),
    ])
    db.executemany(f"{ins} buyers (name, email) VALUES (?, ?)", [
        ("Sample Buyer", "buyer@company.example"),
    ])

    # One spec that covers the same item from two vendors (spec + certificate category)
    db.execute(f"""{ins} specifications
        (lnh_number, version, category, storage_requirement,
         label_expiration, label_lot, label_sterile, label_description,
         cert_type, cert_required_wording, second_party_required)
        VALUES ('LNH-0457', 'Rev C', 'spec_cert', '2-8 °C', 1, 1, 1, 1,
                'CoA', 'Meets USP requirements', 0)""")
    # One non-inspection spec
    db.execute(f"""{ins} specifications (lnh_number, version, category)
        VALUES ('LNH-0100', 'Rev A', 'non_inspection')""")

    spec_id = db.execute(
        "SELECT id FROM specifications WHERE lnh_number='LNH-0457' AND version='Rev C'"
    ).fetchone()[0]
    v1, v2 = [r[0] for r in db.execute("SELECT id FROM vendors ORDER BY id LIMIT 2")]
    db.executemany(f"{ins} spec_part_numbers (spec_id, part_number, vendor_id) VALUES (?, ?, ?)",
                   [(spec_id, "ABC-100", v1), (spec_id, "XYZ-200", v2)])

    db.commit()
    db.close()
    print(f"Sample data loaded into {DB_PATH}")


if __name__ == "__main__":
    seed()
