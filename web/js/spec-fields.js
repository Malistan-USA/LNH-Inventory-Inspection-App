// Labels for the Specification Sheet (form FQS-0024), shared by the form and the detail view.
// Same sections, same order and same wording as the paper sheet - nothing extra.

export const ITEM_TYPES = [
  ["product_box", "Product Box"], ["product_label_stock", "Product Label Stock"],
  ["product_pouch", "Product Pouch"], ["product_trays", "Product Trays"],
  ["chemical", "Chemical"], ["equipment", "Equipment"], ["other", "Other (mention below)"],
];

export const HANDLING_ROWS = [
  ["temperature", "Temperature"], ["humidity", "Humidity"], ["light", "Light sensitivity"],
  ["duration", "Duration (pre-discard)"], ["misc", "Miscellaneous"],
];

// Material Label & Labeling Requirements, in the sheet's two columns
export const LABEL_LEFT = [
  ["label_expiration", "Expiration Date"],
  ["label_sterile", "Sterile Material"],
  ["label_mfr_lot", "Manufacturer's Lot No."],
];
export const LABEL_RIGHT = [
  ["label_mfr_part", "Manufacturer's Part No."],
  ["label_manufacture_date", "Date of Manufacture"],
  ["label_desc_general", "Item Description (GENERAL)"],
];
export const LABEL_ITEMS = [...LABEL_LEFT, ...LABEL_RIGHT];

export const ATTACHMENTS = [
  ["att_drawings", "Drawings"], ["att_artwork", "Art-work"], ["att_picture", "Picture"],
];

export const GRAPHICS = [["drawing", "Drawing"], ["approved_master", "Approved Master"], ["na", "N/A"]];
export const DIMENSIONAL = [["per_drawing", "Precisely per Drawing"], ["per_master", "Per Approved Master"], ["na", "N/A"]];

export const PARTIES = [[1, "1st Party"], [2, "2nd Party"], [3, "3rd Party"]];

export const STATUS_BADGE = {
  current: '<span class="badge ok">Current</span>',
  superseded: '<span class="badge muted">Superseded</span>',
  retired: '<span class="badge warn">Retired</span>',
};
