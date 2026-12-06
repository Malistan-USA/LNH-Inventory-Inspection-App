-- Receiving Inspection App: database tables (SQLite)
-- "IF NOT EXISTS" means running this file again never deletes data.
-- Schema version 4 (email + password accounts): matches the real specification sheet layout + inspection flow.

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

-- One row per spec REVISION, laid out like the paper Specification Sheet.
-- status: current (used for inspections) / superseded (older revision) / retired (no longer used)
CREATE TABLE IF NOT EXISTS specifications (
    id                      INTEGER PRIMARY KEY,
    item_number             TEXT NOT NULL,        -- LNH item no., e.g. 55-0037
    revision                TEXT NOT NULL,        -- Rev. No., e.g. 01
    status                  TEXT NOT NULL DEFAULT 'current'
        CHECK (status IN ('current', 'superseded', 'retired')),
    category                TEXT NOT NULL DEFAULT 'spec_only'
        CHECK (category IN ('non_inspection', 'spec_only', 'spec_cert')),
    item_description        TEXT,
    user_department         TEXT,
    item_type               TEXT,                 -- product_box, product_label, ..., other
    item_type_other         TEXT,                 -- e.g. 'Suture'

    -- Material handling conditions: Storage (@LNH) and Shipping (while in transit)
    storage_temperature TEXT, storage_humidity TEXT, storage_light TEXT,
    storage_duration    TEXT, storage_misc     TEXT,
    shipping_temperature TEXT, shipping_humidity TEXT, shipping_light TEXT,
    shipping_duration    TEXT, shipping_misc     TEXT,

    -- Material certification requirements
    cert_coc                INTEGER NOT NULL DEFAULT 0,
    cert_coa                INTEGER NOT NULL DEFAULT 0,
    cert_other              TEXT,                 -- other cert/doc needed
    cert_required_info      TEXT,                 -- the paragraph from the sheet
    cert_required_phrases   TEXT NOT NULL DEFAULT '[]',  -- JSON list the app searches the cert for
    other_docs_needed       TEXT,

    -- Material label & labeling requirements (1 = must be on the label)
    label_expiration        INTEGER NOT NULL DEFAULT 0,
    label_desc_exact        INTEGER NOT NULL DEFAULT 0,
    label_desc_general      INTEGER NOT NULL DEFAULT 0,
    label_mfr_lot           INTEGER NOT NULL DEFAULT 0,
    label_mfr_part          INTEGER NOT NULL DEFAULT 0,
    label_manufacture_date  INTEGER NOT NULL DEFAULT 0,
    label_sterile           INTEGER NOT NULL DEFAULT 0,
    label_other             TEXT,                 -- e.g. '"Sterile" must be on the label'

    graphics_req            TEXT,                 -- drawing / approved_master / na
    dimensional_req         TEXT,                 -- per_drawing / per_master / na
    aql                     REAL,                 -- e.g. 10.0 (C=0 sampling plan)
    special_packaging       TEXT,

    -- Technical/special inspection: 1st party, 2nd party (QC/R&D), 3rd party (outside lab)
    party1_required INTEGER NOT NULL DEFAULT 0, party1_name TEXT, party1_instructions TEXT,
    party2_required INTEGER NOT NULL DEFAULT 0, party2_name TEXT, party2_instructions TEXT,
    party3_required INTEGER NOT NULL DEFAULT 0, party3_name TEXT, party3_instructions TEXT,

    -- Revision log entry for this revision
    effective_date          TEXT,
    cco_number              TEXT,
    revised_by              TEXT,
    change_summary          TEXT,

    pdf_path                TEXT,
    created_at              TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    created_by              INTEGER REFERENCES users(id),
    UNIQUE (item_number, revision)
);

-- Approved manufacturer info: one spec can list the same item from several manufacturers.
-- match_prefix = 1 means the part # on the item/cert may have extra characters after it
-- (e.g. VCP214 + 2-digit production code = VCP21407).
CREATE TABLE IF NOT EXISTS spec_approved_parts (
    id              INTEGER PRIMARY KEY,
    spec_id         INTEGER NOT NULL REFERENCES specifications(id) ON DELETE CASCADE,
    manufacturer    TEXT NOT NULL,
    mfr_part_number TEXT NOT NULL,
    package_size    TEXT,
    revision_level  TEXT,
    match_prefix    INTEGER NOT NULL DEFAULT 0,
    UNIQUE (spec_id, manufacturer, mfr_part_number)
);

-- Lot-based certificate library: one approved cert per part + lot, reused when the lot returns.
-- A cert is added here when it passes the certificate check (or an inspector/admin uploads it directly).
CREATE TABLE IF NOT EXISTS certificates (
    id          INTEGER PRIMARY KEY,
    part_number TEXT NOT NULL,
    lot_number  TEXT NOT NULL,
    cert_type   TEXT,                              -- CoA / CoC / other
    spec_id     INTEGER REFERENCES specifications(id),
    pdf_path    TEXT,
    raw_text    TEXT,                              -- text read from the PDF
    source      TEXT,                              -- 'inspection #12' or 'library upload'
    uploaded_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    uploaded_by INTEGER REFERENCES users(id),
    UNIQUE (part_number, lot_number)
);

-- One uploaded packing slip PDF. Found again by PO number, so it is uploaded once per PO.
CREATE TABLE IF NOT EXISTS packing_slips (
    id              INTEGER PRIMARY KEY,
    po_number       TEXT NOT NULL,
    pdf_path        TEXT,
    raw_text        TEXT,                          -- text read from the PDF ('' for scans)
    has_text        INTEGER NOT NULL DEFAULT 0,
    uploaded_at     TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    uploaded_by     INTEGER REFERENCES users(id)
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
    handling_ok         INTEGER,                   -- received in the spec's handling conditions
    label_desc_ok       INTEGER,                   -- label description matches the spec
    label_other_ok      INTEGER,                   -- spec's "other label info" is present
    slip_qty_ordered    INTEGER,                   -- from the packing slip line
    slip_qty_shipped    INTEGER,
    notes               TEXT,

    -- files
    photo_path          TEXT,
    photo_hash          TEXT,                      -- perceptual hash for photo comparison
    cert_upload_path    TEXT,                      -- cert uploaded with this inspection (new lot)

    -- found automatically by the app
    spec_id             INTEGER REFERENCES specifications(id),
    certificate_id      INTEGER REFERENCES certificates(id),
    packing_slip_id     INTEGER REFERENCES packing_slips(id),
    vendor_id           INTEGER REFERENCES vendors(id),
    buyer_id            INTEGER REFERENCES buyers(id),

    -- results
    check_results       TEXT NOT NULL DEFAULT '[]',   -- JSON list of {key, step, name, result, detail}
    confirmations       TEXT NOT NULL DEFAULT '{}',   -- JSON {check key: true (accept) / false (reject)}
    status              TEXT NOT NULL DEFAULT 'in_progress'
        CHECK (status IN ('in_progress', 'needs_confirmation', 'passed', 'discrepancy',
                          'hold_capa', 'hold_certificate', 'hold_second_party')),
    discrepancy_type    TEXT,
    capa_number         TEXT,
    second_party_result TEXT CHECK (second_party_result IN ('pass', 'fail')),
    second_party_notes  TEXT
);

CREATE INDEX IF NOT EXISTS idx_spec_item       ON specifications(item_number);
CREATE INDEX IF NOT EXISTS idx_parts_number    ON spec_approved_parts(mfr_part_number);
CREATE INDEX IF NOT EXISTS idx_slips_po        ON packing_slips(po_number);
CREATE INDEX IF NOT EXISTS idx_receipts_date   ON receipts(created_at);
CREATE INDEX IF NOT EXISTS idx_receipts_part   ON receipts(part_number);
CREATE INDEX IF NOT EXISTS idx_receipts_lot    ON receipts(lot_number);
CREATE INDEX IF NOT EXISTS idx_receipts_po     ON receipts(po_number);
CREATE INDEX IF NOT EXISTS idx_receipts_status ON receipts(status);

PRAGMA user_version = 4;
