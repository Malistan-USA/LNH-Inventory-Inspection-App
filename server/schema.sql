-- Receiving Inspection App: database tables (SQLite)
-- "IF NOT EXISTS" means running this file again never deletes data.
-- Schema version 7: discrepancy procedures, steps and dispositions (versions 5 and 6 are updated by db.py).

-- Everyone who can sign in. Anyone can create an account (inspector);
-- admins add/remove users and manage the specification library.
CREATE TABLE IF NOT EXISTS users (
    id              INTEGER PRIMARY KEY,
    name            TEXT NOT NULL,
    email           TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash   TEXT,                              -- NULL until the user sets a password
    role            TEXT NOT NULL DEFAULT 'inspector' CHECK (role IN ('inspector', 'admin')),
    active          INTEGER NOT NULL DEFAULT 1,        -- 0 = removed (kept for inspection history)
    failed_logins   INTEGER NOT NULL DEFAULT 0,
    locked_until    TEXT,                              -- too many wrong passwords -> short lock
    created_at      TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);

-- One-time links to set or reset a password (only a hash of the token is stored).
CREATE TABLE IF NOT EXISTS password_resets (
    id          INTEGER PRIMARY KEY,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_hash  TEXT NOT NULL UNIQUE,
    expires_at  TEXT NOT NULL,
    used        INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS vendors (
    id          INTEGER PRIMARY KEY,
    name        TEXT NOT NULL UNIQUE,
    email       TEXT
);

CREATE TABLE IF NOT EXISTS buyers (
    id          INTEGER PRIMARY KEY,
    name        TEXT NOT NULL UNIQUE,
    email       TEXT
);

-- One row per spec REVISION, with exactly the fields of the paper Specification Sheet (form FQS-0024),
-- in the same order as the sheet. 1/0 columns are the sheet's checkboxes (1 = ticked).
-- status: current (used for inspections) / superseded (older revision) / retired (no longer used)
CREATE TABLE IF NOT EXISTS specifications (
    id                      INTEGER PRIMARY KEY,
    item_number             TEXT NOT NULL,        -- LifeNet Health Item No., e.g. 90-0001-01
    revision                TEXT NOT NULL,        -- Rev. No., e.g. 10
    status                  TEXT NOT NULL DEFAULT 'current'
        CHECK (status IN ('current', 'superseded', 'retired')),
    total_pages             TEXT,                 -- total no. of pages excl. Receiving Inspection Log
    user_department         TEXT,
    item_description        TEXT,
    uom                     TEXT,                 -- unit of measure (Receiving Inspection Log), e.g. EA

    -- Material/Chemical composition
    confidential            INTEGER NOT NULL DEFAULT 0,   -- "CONFIDENTIAL PROPERTY OF LNH" box
    composition             TEXT,
    composition_note        TEXT,

    -- Material handling conditions: Storage (@LNH) and Shipping (while in transit)
    storage_temperature TEXT, storage_humidity TEXT, storage_light TEXT,
    storage_duration    TEXT, storage_misc     TEXT,
    shipping_temperature TEXT, shipping_humidity TEXT, shipping_light TEXT,
    shipping_duration    TEXT, shipping_misc     TEXT,
    handling_none           INTEGER NOT NULL DEFAULT 0,   -- "NO Material Handling Conditions Required"

    -- Type of item: JSON list, e.g. ["chemical"] (product_box, product_label_stock, product_pouch,
    -- product_trays, chemical, equipment, other)
    item_types              TEXT NOT NULL DEFAULT '[]',
    item_type_other         TEXT,

    -- Material certification requirements
    cert_required           INTEGER,              -- 1 = Certification/Documentation Required, 0 = NO ..., NULL = neither
    cert_must_include       TEXT,                 -- "If certificate is required, it must include:" (one per line)
    cert_additional_info    TEXT,                 -- "Additional Information Required" (one per line)

    -- Material label & labeling requirements
    label_expiration        INTEGER NOT NULL DEFAULT 0,
    label_sterile           INTEGER NOT NULL DEFAULT 0,
    label_mfr_lot           INTEGER NOT NULL DEFAULT 0,
    label_other             INTEGER NOT NULL DEFAULT 0,   -- "Other information ... list below"
    label_other_text        TEXT,
    label_na                INTEGER NOT NULL DEFAULT 0,
    label_mfr_part          INTEGER NOT NULL DEFAULT 0,
    label_manufacture_date  INTEGER NOT NULL DEFAULT 0,
    label_desc_general      INTEGER NOT NULL DEFAULT 0,

    -- List attachments
    att_drawings INTEGER NOT NULL DEFAULT 0, att_artwork INTEGER NOT NULL DEFAULT 0,
    att_picture  INTEGER NOT NULL DEFAULT 0, att_other   INTEGER NOT NULL DEFAULT 0,
    att_other_text          TEXT,
    att_total_pages         TEXT,
    att_none                INTEGER NOT NULL DEFAULT 0,

    graphics_req            TEXT,                 -- drawing / approved_master / na
    dimensional_req         TEXT,                 -- per_drawing / per_master / na
    aql                     REAL,                 -- Index Value (associated AQLs), e.g. 2.5
    special_packaging       TEXT,
    special_packaging_na    INTEGER NOT NULL DEFAULT 0,

    -- Technical/special inspection requirements
    party1_required INTEGER NOT NULL DEFAULT 0, party1_name TEXT, party1_instructions TEXT,
    party2_required INTEGER NOT NULL DEFAULT 0, party2_name TEXT, party2_instructions TEXT,
    party3_required INTEGER NOT NULL DEFAULT 0, party3_name TEXT, party3_instructions TEXT,
    parties_na              INTEGER NOT NULL DEFAULT 0,

    -- Revision log (page 2): JSON list of {revised_by, effective_date, cco_number, rev, summary}
    revision_log            TEXT NOT NULL DEFAULT '[]',

    pdf_path                TEXT,
    created_at              TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    created_by              INTEGER REFERENCES users(id),
    UNIQUE (item_number, revision)
);

-- Approved manufacturer info (the table at the bottom of the sheet).
CREATE TABLE IF NOT EXISTS spec_approved_parts (
    id              INTEGER PRIMARY KEY,
    spec_id         INTEGER NOT NULL REFERENCES specifications(id) ON DELETE CASCADE,
    manufacturer    TEXT NOT NULL,
    package_size    TEXT,
    mfr_part_number TEXT NOT NULL,
    revision_level  TEXT,
    UNIQUE (spec_id, manufacturer, mfr_part_number)
);

-- Lot-based certificate library: one approved cert per part + lot, reused when the lot returns.
-- part_key / lot_key = the numbers without spaces, dashes or case, so "91-234-AB" finds "91234ab".
CREATE TABLE IF NOT EXISTS certificates (
    id          INTEGER PRIMARY KEY,
    part_number TEXT NOT NULL,
    lot_number  TEXT NOT NULL,
    part_key    TEXT NOT NULL,
    lot_key     TEXT NOT NULL,
    cert_type   TEXT,                              -- CoA / CoC / other
    spec_id     INTEGER REFERENCES specifications(id),
    pdf_path    TEXT,
    raw_text    TEXT,                              -- text read from the PDF (OCR for scans)
    fields      TEXT NOT NULL DEFAULT '{}',        -- what was read: lot, dates, test results ... (JSON)
    source      TEXT,                              -- 'inspection #12' or 'library upload'
    uploaded_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    uploaded_by INTEGER REFERENCES users(id),
    UNIQUE (part_key, lot_key)
);

-- One uploaded packing slip PDF. Found again by PO number, so it is uploaded once per PO.
CREATE TABLE IF NOT EXISTS packing_slips (
    id              INTEGER PRIMARY KEY,
    po_number       TEXT NOT NULL,
    pdf_path        TEXT,
    raw_text        TEXT,                          -- text read from the PDF (OCR for scans)
    has_text        INTEGER NOT NULL DEFAULT 0,    -- some text could be read
    ocr             INTEGER NOT NULL DEFAULT 0,    -- text came from OCR (may contain misreads)
    fields          TEXT NOT NULL DEFAULT '{}',    -- item lines read from the slip (JSON)
    uploaded_at     TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    uploaded_by     INTEGER REFERENCES users(id)
);

-- Results of reading a document (OCR or Claude), by file fingerprint, so a file is read only once.
CREATE TABLE IF NOT EXISTS document_cache (
    key         TEXT PRIMARY KEY,                  -- 'ocr:<sha256>' or 'claude:<kind>:<sha256>'
    value       TEXT NOT NULL,                     -- JSON
    created_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);

-- One inspection of one item: what the inspector saw + the app's results.
CREATE TABLE IF NOT EXISTS receipts (
    id                  INTEGER PRIMARY KEY,
    created_at          TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    updated_at          TEXT,
    user_id             INTEGER REFERENCES users(id),

    -- typed by the inspector from the physical item
    po_number           TEXT NOT NULL,
    part_number         TEXT NOT NULL,
    lot_number          TEXT,
    physical_qty        INTEGER,
    expiration_date     TEXT,                      -- 'YYYY-MM-DD'; NULL = none on the item
    manufacture_date    TEXT,                      -- optional
    sterile             TEXT CHECK (sterile IN ('yes', 'no', 'na')),
    damaged             INTEGER NOT NULL DEFAULT 0,
    leaking             INTEGER,                   -- leaking or wet package (safety first)
    damaged_qty         INTEGER,
    damage_notes        TEXT,
    no_slip             INTEGER,                   -- the shipment came without a packing slip
    handling_ok         INTEGER,                   -- received in the spec's handling conditions
    label_desc_ok       INTEGER,                   -- label description matches the spec
    label_other_ok      INTEGER,                   -- spec's "other label info" is present
    packaging_ok        INTEGER,                   -- arrived as the spec's "special packaging" requires
    slip_qty_ordered    INTEGER,                   -- from the packing slip line
    slip_qty_shipped    INTEGER,
    notes               TEXT,

    -- files
    photo_path          TEXT,
    photo_hash          TEXT,                      -- perceptual hash for photo comparison
    photo_text          TEXT,                      -- text read from the label in the photo
    photo_fields        TEXT NOT NULL DEFAULT '{}',-- part #, lot, dates ... read from the photo (JSON)
    cert_upload_path    TEXT,                      -- cert uploaded with this inspection (new lot)

    -- found automatically by the app (chosen_item_number: the inspector picked a spec when
    -- the part number matched more than one)
    chosen_item_number  TEXT,
    spec_id             INTEGER REFERENCES specifications(id),
    certificate_id      INTEGER REFERENCES certificates(id),
    packing_slip_id     INTEGER REFERENCES packing_slips(id),
    vendor_id           INTEGER REFERENCES vendors(id),
    buyer_id            INTEGER REFERENCES buyers(id),

    -- results
    check_results       TEXT NOT NULL DEFAULT '[]',   -- JSON list of {key, step, name, result, detail}
    ai_review           TEXT,                      -- JSON {answers, concerns, model} or {error}; NULL = AI off
    confirmations       TEXT NOT NULL DEFAULT '{}',   -- JSON {check key: true (accept) / false (reject)}
    status              TEXT NOT NULL DEFAULT 'in_progress'
        CHECK (status IN ('in_progress', 'needs_confirmation', 'passed', 'discrepancy',
                          'hold_capa', 'hold_certificate', 'hold_second_party')),
    discrepancy_type    TEXT,
    capa_number         TEXT,
    second_party_result TEXT CHECK (second_party_result IN ('pass', 'fail')),
    second_party_notes  TEXT,

    -- how a discrepancy ended: accept / accept_changes / return / pending (decided by Purchasing or Quality)
    disposition             TEXT,
    disposition_approved_by TEXT,
    disposition_reference   TEXT,
    disposition_notes       TEXT,
    disposition_at          TEXT,
    disposition_user        INTEGER
);

-- The company's own steps per kind of discrepancy (replaces the generic ones in procedures.py).
CREATE TABLE IF NOT EXISTS procedures (
    key         TEXT PRIMARY KEY,
    title       TEXT NOT NULL,
    example     TEXT,
    steps       TEXT NOT NULL,                     -- JSON list
    reference   TEXT                               -- e.g. the SOP number and revision
);

-- Handling steps ticked on an inspection. The text is stored: the procedure may change later.
CREATE TABLE IF NOT EXISTS receipt_steps (
    receipt_id  INTEGER NOT NULL REFERENCES receipts(id) ON DELETE CASCADE,
    type        TEXT NOT NULL,
    step        TEXT NOT NULL,
    user_id     INTEGER REFERENCES users(id),
    done_at     TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    PRIMARY KEY (receipt_id, type, step)
);

-- Who did what on an inspection (never changed or deleted by the app).
CREATE TABLE IF NOT EXISTS receipt_events (
    id          INTEGER PRIMARY KEY,
    receipt_id  INTEGER NOT NULL REFERENCES receipts(id) ON DELETE CASCADE,
    user_id     INTEGER REFERENCES users(id),
    at          TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    detail      TEXT NOT NULL
);


-- More photos of an inspection (the main label photo is receipts.photo_path).
CREATE TABLE IF NOT EXISTS receipt_photos (
    id          INTEGER PRIMARY KEY,
    receipt_id  INTEGER NOT NULL REFERENCES receipts(id) ON DELETE CASCADE,
    kind        TEXT NOT NULL CHECK (kind IN ('item', 'packaging')),   -- packaging = outer box, inner bag, hazard label
    path        TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_events_receipt  ON receipt_events(receipt_id);
CREATE INDEX IF NOT EXISTS idx_photos_receipt  ON receipt_photos(receipt_id);
CREATE INDEX IF NOT EXISTS idx_spec_item       ON specifications(item_number);
CREATE INDEX IF NOT EXISTS idx_parts_number    ON spec_approved_parts(mfr_part_number);
CREATE INDEX IF NOT EXISTS idx_certs_lot       ON certificates(lot_key);
CREATE INDEX IF NOT EXISTS idx_slips_po        ON packing_slips(po_number);
CREATE INDEX IF NOT EXISTS idx_receipts_date   ON receipts(created_at);
CREATE INDEX IF NOT EXISTS idx_receipts_part   ON receipts(part_number);
CREATE INDEX IF NOT EXISTS idx_receipts_lot    ON receipts(lot_number);
CREATE INDEX IF NOT EXISTS idx_receipts_po     ON receipts(po_number);
CREATE INDEX IF NOT EXISTS idx_receipts_status ON receipts(status);

PRAGMA user_version = 7;
