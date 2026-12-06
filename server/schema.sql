-- Receiving Inspection App: database tables (SQLite)
-- "IF NOT EXISTS" means running this file again never deletes data.

CREATE TABLE IF NOT EXISTS users (
    id          INTEGER PRIMARY KEY,
    name        TEXT NOT NULL UNIQUE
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

-- One row per spec VERSION. Old versions stay as history (is_current = 0).
CREATE TABLE IF NOT EXISTS specifications (
    id                      INTEGER PRIMARY KEY,
    lnh_number              TEXT NOT NULL,
    version                 TEXT NOT NULL,
    is_current              INTEGER NOT NULL DEFAULT 1,
    category                TEXT NOT NULL
        CHECK (category IN ('non_inspection', 'spec_only', 'spec_cert')),
    storage_requirement     TEXT,              -- e.g. '2-8 °C'; NULL = N/A
    label_expiration        INTEGER NOT NULL DEFAULT 0,   -- 1 = required on label
    label_lot               INTEGER NOT NULL DEFAULT 0,
    label_sterile           INTEGER NOT NULL DEFAULT 0,
    label_description       INTEGER NOT NULL DEFAULT 0,
    cert_type               TEXT,              -- e.g. 'CoA', 'CoC'; NULL = no cert
    cert_required_wording   TEXT,              -- text the cert must contain
    second_party_required   INTEGER NOT NULL DEFAULT 0,
    pdf_path                TEXT,
    created_at              TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    UNIQUE (lnh_number, version)
);

-- Approved part numbers under a spec. One spec can list the same item from two vendors.
CREATE TABLE IF NOT EXISTS spec_part_numbers (
    id          INTEGER PRIMARY KEY,
    spec_id     INTEGER NOT NULL REFERENCES specifications(id) ON DELETE CASCADE,
    part_number TEXT NOT NULL,
    vendor_id   INTEGER REFERENCES vendors(id),
    UNIQUE (spec_id, part_number, vendor_id)
);

-- Lot-based certificate library: one approved cert per part + lot, reused when the lot returns.
CREATE TABLE IF NOT EXISTS certificates (
    id          INTEGER PRIMARY KEY,
    part_number TEXT NOT NULL,
    lot_number  TEXT NOT NULL,
    vendor_id   INTEGER REFERENCES vendors(id),
    spec_id     INTEGER REFERENCES specifications(id),   -- spec version it was checked against
    pdf_path    TEXT,
    approved_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    UNIQUE (part_number, lot_number)
);

-- One inspection of one line item.
CREATE TABLE IF NOT EXISTS receipts (
    id                  INTEGER PRIMARY KEY,
    created_at          TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    user_id             INTEGER REFERENCES users(id),
    po_number           TEXT NOT NULL,
    part_number         TEXT NOT NULL,
    lot_number          TEXT,
    slip_qty            INTEGER,
    received_qty        INTEGER,
    expiration_date     TEXT,                  -- 'YYYY-MM-DD'; NULL = no expiration
    lnh_number          TEXT,
    spec_id             INTEGER REFERENCES specifications(id),
    vendor_id           INTEGER REFERENCES vendors(id),
    buyer_id            INTEGER REFERENCES buyers(id),
    packing_slip_path   TEXT,
    photo_paths         TEXT NOT NULL DEFAULT '[]',   -- JSON list of file paths
    certificate_id      INTEGER REFERENCES certificates(id),
    check_results       TEXT NOT NULL DEFAULT '[]',   -- JSON list of {check, result, detail}
    status              TEXT NOT NULL DEFAULT 'in_progress'
        CHECK (status IN ('in_progress', 'passed', 'discrepancy',
                          'hold_capa', 'hold_second_party')),
    discrepancy_type    TEXT,                  -- damaged / expired / over-ship / short-ship / miss-ship
    capa_number         TEXT,
    second_party_result TEXT,
    notes               TEXT
);

CREATE INDEX IF NOT EXISTS idx_receipts_part   ON receipts(part_number);
CREATE INDEX IF NOT EXISTS idx_receipts_lot    ON receipts(lot_number);
CREATE INDEX IF NOT EXISTS idx_receipts_po     ON receipts(po_number);
CREATE INDEX IF NOT EXISTS idx_receipts_status ON receipts(status);
CREATE INDEX IF NOT EXISTS idx_spn_part        ON spec_part_numbers(part_number);
