export const API_URL = (process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000").replace(/\/$/, "");
export const MAX_MB = Number(process.env.NEXT_PUBLIC_MAX_MB ?? 10);

export type DocType = "aadhaar" | "pan" | "driving_licence" | "unknown";

export interface ScanMeta {
  sides?: number;
  card_cropped?: boolean;
  rotated_deg?: number;
  deskew_deg?: number;
  enhanced_retry?: boolean;
  upscaled?: boolean;
  roi_reread?: boolean;
  quality_warnings?: string[];
}

export interface ScanResult {
  document_type: DocType;
  supported: boolean;
  source: "qr" | "ocr";
  fields: Record<string, string>;
  checks: Record<string, string | boolean>;
  warnings: string[];
  field_confidence?: Record<string, number>;
  meta?: ScanMeta;
  processing_ms?: number;
}

/** A problem we can explain to the user. `code` lets the page react (e.g. ask for a password). */
export class ScanFailure extends Error {
  code: string;
  constructor(message: string, code = "error") {
    super(message);
    this.code = code;
  }
}

export async function scanFile(file: File, password?: string, backFile?: File): Promise<ScanResult> {
  const body = new FormData();
  body.append("file", file);
  if (backFile) body.append("back_file", backFile);
  if (password) body.append("password", password);

  let res: Response;
  try {
    res = await fetch(`${API_URL}/api/scan`, { method: "POST", body });
  } catch {
    throw new ScanFailure(
      `The scanning server at ${API_URL} did not respond. Check that it is running, then try again.`,
      "network",
    );
  }

  if (!res.ok) {
    let message = "Something went wrong while reading the document. Try again.";
    let code = "server";
    try {
      const data = await res.json();
      const detail = data?.detail;
      if (typeof detail === "string") message = detail;
      else if (detail?.message) {
        message = detail.message;
        code = detail.code ?? code;
      }
    } catch {
      /* keep the default message */
    }
    if (res.status === 413) code = "too_large";
    throw new ScanFailure(message, code);
  }
  return (await res.json()) as ScanResult;
}



