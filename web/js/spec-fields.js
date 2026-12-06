// Labels for the specification sheet, shared by the form and the detail view.
// Same sections and wording as the paper Specification Sheet.

export const CATEGORIES = {
  non_inspection: "Non-inspection item",
  spec_only: "Inspected: spec sheet only",
  spec_cert: "Inspected: spec sheet + certificate",
};

export const ITEM_TYPES = {
  product_box: "Product Box", product_label: "Product Label", product_pouch: "Product Pouch",
  product_trays: "Product Trays", chemical: "Chemical", equipment: "Equipment", other: "Other",
};

export const HANDLING_ROWS = [
  ["temperature", "Temperature"], ["humidity", "Humidity"], ["light", "Light sensitivity"],
  ["duration", "Duration (pre-discard)"], ["misc", "Miscellaneous"],
];

export const LABEL_ITEMS = [
  ["label_expiration", "Expiration Date"],
  ["label_desc_exact", "Item Description (EXACTLY as above)"],
  ["label_mfr_lot", "Manufacturer's Lot No."],
  ["label_mfr_part", "Manufacturer's Part No."],
  ["label_manufacture_date", "Date of Manufacture"],
  ["label_desc_general", "Item Description (GENERAL)"],
  ["label_sterile", "\"Sterile\" on the label"],
];

export const GRAPHICS = { drawing: "Drawing", approved_master: "Approved Master (e.g. Box)", na: "N/A" };
export const DIMENSIONAL = { per_drawing: "Precisely per Drawing", per_master: "Per Approved Master (e.g. Box)", na: "N/A" };

export const PARTIES = [
  [1, "1st Party", "appearance criteria"],
  [2, "2nd Party", "QC / R&D"],
  [3, "3rd Party", "outside lab testing"],
];

export const STATUS_BADGE = {
  current: '<span class="badge ok">Current</span>',
  superseded: '<span class="badge muted">Superseded</span>',
  retired: '<span class="badge warn">Retired</span>',
};
