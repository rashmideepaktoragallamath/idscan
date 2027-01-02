import type { DocType, ScanResult } from "./api";

export interface FieldDef {
  key: string;
  label: string;
  /** Hidden behind a Show button until the user asks. */
  sensitive?: boolean;
  /** Left out of the list when empty (it does not apply to every way a document is read). */
  optional?: boolean;
  /** Shown in the figure typeface so digits line up. */
  figures?: boolean;
}

type KnownDoc = Exclude<DocType, "unknown">;

export const DOCS: Record<KnownDoc, { title: string; fields: FieldDef[] }> = {
  aadhaar: {
    title: "Aadhaar",
    fields: [
      { key: "name", label: "Name" },
      { key: "dob", label: "Date of birth", figures: true },
      { key: "gender", label: "Gender" },
      { key: "aadhaar_number", label: "Aadhaar number", figures: true },
      { key: "vid", label: "Virtual ID", figures: true, optional: true },
      { key: "address", label: "Address", optional: true },
      { key: "pincode", label: "PIN code", figures: true, optional: true },
    ],
  },
  pan: {
    title: "PAN card",
    fields: [
      { key: "pan_number", label: "PAN", sensitive: true, figures: true },
      { key: "name", label: "Name" },
      { key: "father_name", label: "Father's name" },
      { key: "dob", label: "Date of birth", figures: true },
      { key: "holder_type", label: "Holder type" },
    ],
  },
  driving_licence: {
    title: "Driving licence",
    fields: [
      { key: "licence_number", label: "Licence number", sensitive: true, figures: true },
      { key: "name", label: "Name" },
      { key: "relative_name", label: "Son, daughter or wife of" },
      { key: "dob", label: "Date of birth", figures: true },
      { key: "blood_group", label: "Blood group" },
      { key: "address", label: "Address" },
      { key: "pincode", label: "PIN code", figures: true },
      { key: "issue_date", label: "Issued on", figures: true },
      { key: "valid_till_non_transport", label: "Valid till (non-transport)", figures: true },
      { key: "valid_till_transport", label: "Valid till (transport)", figures: true },
      { key: "vehicle_classes", label: "Vehicle classes" },
    ],
  },
};

export function maskValue(v: string): string {
  if (v.length <= 4) return "••••";
  return "•".repeat(v.length - 4) + v.slice(-4);
}

export type Tone = "ok" | "bad" | "info";
export interface CheckLine {
  tone: Tone;
  text: string;
}

/** Turn the backend's technical checks into plain sentences. */
export function describeChecks(result: ScanResult): CheckLine[] {
  const c = result.checks ?? {};
  const out: CheckLine[] = [];

  switch (c.aadhaar_checksum) {
    case "valid":
      out.push({ tone: "ok", text: "The Aadhaar number passes its checksum." });
      break;
    case "invalid":
      out.push({ tone: "bad", text: "The Aadhaar number fails its checksum. A digit may be misread, or the number is not real." });
      break;
    case "not_available":
      out.push({ tone: "info", text: "Checksum not run. The QR code holds only the last 4 digits." });
      break;
    case "partial":
      out.push({ tone: "bad", text: "The Aadhaar number appears partially covered or cut off." });
      break;
    case "not_found":
      out.push({ tone: "bad", text: "No 12-digit Aadhaar number was found." });
      break;
  }

  switch (c.pan_format) {
    case "valid":
      out.push({ tone: "ok", text: "The PAN has the correct format (5 letters, 4 digits, 1 letter)." });
      break;
    case "invalid":
      out.push({ tone: "bad", text: "The PAN format is not valid. A character may be misread." });
      break;
    case "partial":
      out.push({ tone: "bad", text: "The PAN appears partially covered or cut off." });
      break;
    case "not_found":
      out.push({ tone: "bad", text: "No PAN was found." });
      break;
  }
  if (c.surname_initial === "match") out.push({ tone: "ok", text: "The 5th PAN letter matches the name." });
  if (c.surname_initial === "mismatch") out.push({ tone: "bad", text: "The 5th PAN letter does not match the name." });
  if (c.holder_type_match === "match") out.push({ tone: "ok", text: "The 4th PAN letter matches the holder name style." });
  if (c.holder_type_match === "mismatch") out.push({ tone: "bad", text: "The 4th PAN letter does not seem to match the holder name." });

  switch (c.licence_number_format) {
    case "valid":
      out.push({ tone: "ok", text: "The licence number has a valid state code and format." });
      break;
    case "invalid":
      out.push({ tone: "bad", text: "The state code in the licence number is not recognised." });
      break;
    case "partial":
      out.push({ tone: "bad", text: "The licence number appears partially covered or cut off." });
      break;
    case "not_found":
      out.push({ tone: "bad", text: "No licence number was found." });
      break;
  }
  if (c.issue_year_in_number === "implausible")
    out.push({ tone: "bad", text: "The year inside the licence number looks wrong." });
  if (c.dob_plausible === "implausible")
    out.push({ tone: "bad", text: "The date of birth looks implausible." });
  if (c.issue_after_birth === false)
    out.push({ tone: "bad", text: "The licence issue date is before the date of birth." });
  if (c.underage_at_issue === true)
    out.push({ tone: "bad", text: "Age at licence issue looks under 18. Please check both dates." });
  if (c.expiry_after_issue === false)
    out.push({ tone: "bad", text: "The licence validity date is before the issue date." });
  if (c.expired === true) out.push({ tone: "bad", text: "The licence validity date has passed." });
  if (c.expired === false) out.push({ tone: "ok", text: "The licence is within its validity date." });

  return out;
}
