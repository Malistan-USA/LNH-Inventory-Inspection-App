"""Fill the database with SAMPLE data (fictional names, numbers and documents) for testing and demos.

Run:  python -m server.seed            sample users, contacts, specs + demo inspections
      python -m server.seed --no-demo  everything except the demo inspections

Safe to run more than once: existing rows are skipped; demo inspections are only added
when there are no inspections yet.

Sample sign-in (fictional accounts):
    admin@lnh.example      / Admin1234      (admin)
    inspector@lnh.example  / Inspect1234    (inspector)
"""
import io
import json
import sys
from datetime import date, timedelta

from werkzeug.security import generate_password_hash

from server import DATA_DIR, create_app
from server import demo_docs as docs
from server.db import connect, init_db

DB_PATH = DATA_DIR / "inspection.db"


def base_data():
    db = connect(DB_PATH)
    ins = "INSERT OR IGNORE INTO"

    db.executemany(f"{ins} users (name, email, password_hash, role) VALUES (?, ?, ?, ?)", [
        ("Sample Admin", "admin@lnh.example", generate_password_hash("Admin1234"), "admin"),
        ("Inspector A", "inspector@lnh.example", generate_password_hash("Inspect1234"), "inspector"),
        ("Inspector B", "inspector.b@lnh.example", generate_password_hash("Inspect1234"), "inspector"),
    ])
    db.executemany(f"{ins} vendors (name, email) VALUES (?, ?)", [
        ("Sample Medical Distributor", "orders@distributor.example"),
        ("Sample Lab Supply", "quality@labsupply.example"),
    ])
    db.executemany(f"{ins} buyers (name, email) VALUES (?, ?)", [
        ("Sample Buyer", "buyer@company.example"),
        ("Second Buyer", "buyer2@company.example"),
    ])

    def spec(values, parts):
        values = {**values, "item_types": json.dumps(values.get("item_types", [])),
                  "revision_log": json.dumps(values.get("revision_log", []))}
        cols = ", ".join(values)
        db.execute(f"{ins} specifications ({cols}) VALUES ({', '.join('?' * len(values))})", list(values.values()))
        sid = db.execute("SELECT id FROM specifications WHERE item_number = ? AND revision = ?",
                         (values["item_number"], values["revision"])).fetchone()[0]
        db.executemany(f"""{ins} spec_approved_parts
            (spec_id, manufacturer, package_size, mfr_part_number) VALUES (?, ?, ?, ?)""",
            [(sid, *p) for p in parts])

    log = lambda rev, summary, d="2026-01-15": [dict(revised_by="Sample Admin", effective_date=d,
                                                     cco_number=f"CC-26-0{rev}", rev=rev, summary=summary)]

    # Like the real sheet: sterile item, certificate required, AQL 10.0
    spec(dict(item_number="90-0001-01", revision="01", total_pages="2", user_department="DEPT",
              item_description="Sample sterile item, 10 per box", uom="BX",
              item_types=["other"], item_type_other="Sample item", storage_temperature="15-30 °C",
              cert_required=1,
              cert_must_include="Certificate must be signed and dated by the provider\n"
                                "Lot or Batch Number must be listed in the Certificate",
              cert_additional_info="Sterility: Pass",
              label_expiration=1, label_mfr_lot=1, label_mfr_part=1, label_desc_general=1, label_sterile=1,
              label_other=1, label_other_text='"Sterile" must be on the label', att_none=1,
              graphics_req="na", dimensional_req="na", aql=10.0,
              special_packaging="Packaged to prevent damage during shipment", parties_na=1,
              revision_log=log("01", "Sample spec sheet")),
         [("Sample Manufacturer A", "10/box", "SMP100"), ("Sample Manufacturer B", "10/box", "XB-2000")])

    # No certificate, no label requirements (e.g. gloves): only the receiving check matters
    spec(dict(item_number="90-0002-01", revision="00", item_description="Sample gloves, 100 per box",
              item_types=["other"], item_type_other="Gloves", handling_none=1, cert_required=0, label_na=1,
              att_none=1, graphics_req="na", dimensional_req="na", special_packaging_na=1, parties_na=1,
              revision_log=log("00", "New spec")),
         [("Sample Manufacturer A", "100/box", "GEN-55")])

    spec(dict(item_number="90-0003-01", revision="02", item_description="Sample reagent, refrigerated, 1 L",
              item_types=["chemical"], storage_temperature="2-8 °C", shipping_temperature="Cold pack, 2-8 °C",
              cert_required=0, label_expiration=1, label_mfr_lot=1, label_desc_general=1, att_none=1,
              graphics_req="na", dimensional_req="na", special_packaging_na=1,
              party2_required=1, party2_name="QC Lab", party2_instructions="Sample test per QC method",
              revision_log=log("02", "Added 2nd party testing", "2026-03-01")),
         [("Sample Manufacturer C", "1 L", "QC-77")])

    db.commit()
    db.close()


def demo_inspections():
    app = create_app()
    c = app.test_client()
    db = connect(DB_PATH)
    if db.execute("SELECT COUNT(*) FROM receipts").fetchone()[0]:
        print("Inspections already exist - demo inspections skipped.")
        return
    vendor = db.execute("SELECT id FROM vendors ORDER BY id LIMIT 1").fetchone()[0]
    buyer = db.execute("SELECT id FROM buyers ORDER BY id LIMIT 1").fetchone()[0]
    db.close()
    c.post("/api/auth/login", json={"email": "inspector@lnh.example", "password": "Inspect1234"})

    today = date.today()
    in_months = lambda m: (today + timedelta(days=30 * m)).isoformat()

    def inspect(data, slip=None, photo=None, cert=None):
        files = {}
        if slip:
            files["packing_slip"] = (io.BytesIO(slip), "packing-slip.pdf")
        if photo:
            files["photo"] = (io.BytesIO(photo), "photo.jpg")
        if cert:
            files["certificate"] = (io.BytesIO(cert), "certificate.pdf")
        data = {"vendor_id": vendor, "buyer_id": buyer, **data}
        r = c.post("/api/receipts", data={"data": json.dumps(data), **files}, content_type="multipart/form-data")
        body = r.get_json()
        print(f"  #{body.get('id', '?'):<3} {data['part_number']:<10} -> {body.get('status', body)}")
        return body

    good_cert = lambda part, lot: docs.certificate(part, lot, [("Sterility", "Pass", "Pass")])
    sterile_item = dict(sterile="yes", handling_ok=True, label_desc_ok=True, label_other_ok=True,
                        packaging_ok=True)

    # 1. New lot, everything correct -> Passed (certificate is checked and stored)
    inspect(dict(po_number="4500000101", part_number="SMP100", lot_number="L1001", physical_qty=10,
                 expiration_date=in_months(18), slip_qty_ordered=10, slip_qty_shipped=10, **sterile_item),
            slip=docs.packing_slip("4500000101", [(10, "7700101", "SMP100", 10, "BX", 10,
                                                   "SAMPLE STERILE ITEM 10/BX", "90-0001-01")]),
            photo=docs.photo("box", 1), cert=good_cert("SMP100", "L1001"))

    # 2. Same lot again -> certificate reused, photo matches -> Passed; slip shows a backorder
    inspect(dict(po_number="4500000102", part_number="SMP100", lot_number="L1001", physical_qty=10,
                 expiration_date=in_months(18), slip_qty_ordered=12, slip_qty_shipped=10, **sterile_item),
            slip=docs.packing_slip("4500000102", [(10, "7700101", "SMP100", 12, "BX", 10,
                                                   "SAMPLE STERILE ITEM 10/BX", "90-0001-01")]),
            photo=docs.photo("box", 2))

    # 3. Short-ship -> Discrepancy (report + email draft)
    inspect(dict(po_number="4500000103", part_number="XB-2000", lot_number="B2002", physical_qty=8,
                 expiration_date=in_months(12), slip_qty_ordered=10, slip_qty_shipped=10, **sterile_item),
            slip=docs.packing_slip("4500000103", [(20, "7700202", "XB-2000", 10, "BX", 10,
                                                   "SAMPLE STERILE ITEM B 10/BX", "90-0001-01")]),
            photo=docs.photo("box", 3), cert=good_cert("XB-2000", "B2002"))

    # 4. Part # with a production code (SMP100 + 12), certificate shows a failed test -> CAPA hold
    r = inspect(dict(po_number="4500000104", part_number="SMP10012", lot_number="L1003", physical_qty=5,
                     expiration_date=in_months(20), slip_qty_ordered=5, slip_qty_shipped=5, **sterile_item),
                slip=docs.packing_slip("4500000104", [(10, "7700101", "SMP10012", 5, "BX", 5,
                                                       "SAMPLE STERILE ITEM 10/BX", "90-0001-01")]),
                photo=docs.photo("box", 4), cert=docs.certificate("SMP10012", "L1003", [("Sterility", "Pass", "Fail")]))
    if r.get("id"):
        c.post(f"/api/receipts/{r['id']}/capa", json={"capa_number": "CAPA-2026-014"})

    # 5. Refrigerated reagent that needs 2nd-party testing -> On hold: second party
    inspect(dict(po_number="4500000105", part_number="QC-77", lot_number="R5501", physical_qty=4,
                 expiration_date=in_months(9), slip_qty_ordered=4, slip_qty_shipped=4,
                 handling_ok=True, label_desc_ok=True),
            slip=docs.packing_slip("4500000105", [(10, "8800707", "QC-77", 4, "EA", 4,
                                                   "SAMPLE REAGENT 1L", "90-0003-01")], vendor="SAMPLE LAB SUPPLY"),
            photo=docs.photo("bottle", 5))

    # 6. Short-dated and the photo looks different -> Needs confirmation
    inspect(dict(po_number="4500000106", part_number="SMP100", lot_number="L1001", physical_qty=10,
                 expiration_date=in_months(1), slip_qty_ordered=10, slip_qty_shipped=10, **sterile_item),
            slip=docs.packing_slip("4500000106", [(10, "7700101", "SMP100", 10, "BX", 10,
                                                   "SAMPLE STERILE ITEM 10/BX", "90-0001-01")]),
            photo=docs.photo("pouch", 6))

    # 8. New lot arrived without its certificate -> On hold: waiting for certificate
    #    (ask the vendor with the email draft, then upload the PDF on the inspection page)
    inspect(dict(po_number="4500000108", part_number="XB-2000", lot_number="B2010", physical_qty=10,
                 expiration_date=in_months(16), slip_qty_ordered=10, slip_qty_shipped=10, **sterile_item),
            slip=docs.packing_slip("4500000108", [(10, "7700202", "XB-2000", 10, "BX", 10,
                                                   "SAMPLE STERILE ITEM B 10/BX", "90-0001-01")]),
            photo=docs.photo("box", 8))

    # 7. Item without certificate or label requirements -> Passed after the receiving check
    inspect(dict(po_number="4500000107", part_number="GEN-55", physical_qty=20,
                 slip_qty_ordered=20, slip_qty_shipped=20),
            slip=docs.packing_slip("4500000107", [(10, "5500055", "GEN-55", 20, "BX", 20,
                                                   "SAMPLE GLOVES 100/BX", "90-0002-01")]),
            photo=docs.photo("bottle", 7))


def seed(demo=True):
    DATA_DIR.mkdir(exist_ok=True)
    init_db(DB_PATH)
    base_data()
    print(f"Sample data loaded into {DB_PATH}")
    if demo:
        print("Demo inspections:")
        demo_inspections()
    print("Sign in as admin@lnh.example / Admin1234  or  inspector@lnh.example / Inspect1234")


if __name__ == "__main__":
    seed(demo="--no-demo" not in sys.argv)
