// Small shared pieces of UI: status badges, result icons, dates.
import { esc } from "./api.js";

export const STATUS = {
  passed: ["Passed", "ok"],
  discrepancy: ["Discrepancy", "bad"],
  hold_capa: ["On hold: CAPA", "bad"],
  hold_certificate: ["Waiting for certificate", "warn"],
  hold_second_party: ["On hold: 2nd party", "info"],
  needs_confirmation: ["Needs confirmation", "warn"],
  in_progress: ["In progress", "muted"],
};

// How Purchasing / Quality decided a discrepancy
export const DISPOSITION = {
  accept: ["Accepted", "ok"],
  accept_changes: ["Accepted with changes", "ok"],
  return: ["Returned to vendor", "muted"],
  pending: ["Pending investigation", "warn"],
};

export function statusBadge(status, disposition) {
  const [label, cls] = STATUS[status] || [status, "muted"];
  const d = DISPOSITION[disposition];
  return `<span class="badge ${cls}">${esc(label)}</span>${d && status !== "passed" ? ` <span class="badge ${d[1]}">${d[0]}</span>` : ""}`;
}

export const RESULT = {
  pass: ["✔", "Pass", "ok"],
  na: ["–", "N/A", "muted"],
  confirm: ["?", "Needs confirmation", "warn"],
  hold: ["…", "Waiting", "info"],
  fail: ["✘", "Fail", "bad"],
};

export function resultIcon(result) {
  const [icon, label, cls] = RESULT[result] || ["?", result, "muted"];
  return `<span class="result ${cls}" title="${label}">${icon}</span>`;
}

export function when(ts) {
  if (!ts) return "";
  const today = new Date().toISOString().slice(0, 10);
  return ts.slice(0, 10) === today ? `Today ${ts.slice(11, 16)}` : ts.slice(0, 16);
}

export function emptyRow(cols, text) {
  return `<tr><td colspan="${cols}" class="muted center">${esc(text)}</td></tr>`;
}

// Query string after the hash, e.g. #/history?q=4500 -> {q: "4500"}
export function hashParams() {
  return Object.fromEntries(new URLSearchParams(location.hash.split("?")[1] || ""));
}
