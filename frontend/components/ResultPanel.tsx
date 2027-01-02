"use client";

import { useState } from "react";
import type { ScanResult } from "@/lib/api";
import { DOCS, describeChecks, maskValue } from "@/lib/documents";

export default function ResultPanel({
  result,
  onReset,
  onAddBack,
}: {
  result: ScanResult;
  onReset: () => void;
  onAddBack?: () => void;
}) {
  const [revealed, setRevealed] = useState<Record<string, boolean>>({});
  const [copied, setCopied] = useState(false);

  const doc = result.document_type === "unknown" ? null : DOCS[result.document_type];

  if (!doc) {
    return (
      <section className="panel" aria-live="polite">
        <h2 className="panel__title">This document was not recognised</h2>
        <p className="panel__text">
          The scanner reads Aadhaar cards, PAN cards and driving licences. For the best result, use a
          sharp photo of the whole card, held flat and without glare, or the original PDF.
        </p>
        <div className="actions">
          <button type="button" className="button button--primary" onClick={onReset}>
            Try another file
          </button>
        </div>
      </section>
    );
  }

  const shown = (key: string, value: string, sensitive?: boolean) =>
    sensitive && !revealed[key] ? maskValue(value) : value;

  async function copyAll() {
    const data: Record<string, string> = {};
    for (const f of doc!.fields) {
      const v = result.fields[f.key];
      if (v) data[f.label] = shown(f.key, v, f.sensitive);
    }
    try {
      await navigator.clipboard.writeText(JSON.stringify({ document: doc!.title, ...data }, null, 2));
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {
      /* clipboard blocked: nothing to do */
    }
  }

  // Problems are already listed in the notice above, so this list shows only what passed or was skipped.
  const checks = describeChecks(result).filter((c) => c.tone !== "bad");
  const seconds = result.processing_ms ? (result.processing_ms / 1000).toFixed(1) : null;
  const conf = result.field_confidence ?? {};
  const meta = result.meta;
  const adjustments: string[] = [];
  if (meta?.sides === 2) adjustments.push("Front + back");
  if (meta?.card_cropped) adjustments.push("Auto-cropped");
  if (meta?.rotated_deg) adjustments.push(`Rotated ${meta.rotated_deg}°`);
  if (meta?.deskew_deg) adjustments.push(`Straightened ${Math.abs(meta.deskew_deg).toFixed(1)}°`);
  if (meta?.enhanced_retry) adjustments.push("Enhanced contrast");
  if (meta?.upscaled) adjustments.push("Upscaled");
  if (meta?.roi_reread) adjustments.push("Hi-res re-read");
  const canAddBack =
    Boolean(onAddBack) &&
    result.document_type === "aadhaar" &&
    !result.fields.address &&
    meta?.sides !== 2;

  return (
    <section className="panel" aria-live="polite">
      <header className="panel__head">
        <h2 className="panel__title">{doc.title}</h2>
        <p className="panel__meta">
          <span>{result.source === "qr" ? "Read from the QR code" : "Read from the printed text"}</span>
          {seconds && <span>Took {seconds} s</span>}
        </p>
        {adjustments.length > 0 && (
          <ul className="panel__tags" aria-label="Image adjustments">
            {adjustments.map((tag) => (
              <li key={tag} className="tag">
                {tag}
              </li>
            ))}
          </ul>
        )}
      </header>

      {result.warnings.length > 0 && (
        <div className="notice" role="status">
          <p className="notice__title">Check these before using the result</p>
          <ul>
            {result.warnings.map((w) => (
              <li key={w}>{w}</li>
            ))}
          </ul>
        </div>
      )}

      <dl className="fields">
        {doc.fields.map((f) => {
          const value = result.fields[f.key];
          if (!value && f.optional) return null;
          const score = typeof conf[f.key] === "number" ? conf[f.key] : null;
          const confTone = score === null ? null : score < 0.65 ? "bad" : score < 0.85 ? "warn" : null;
          return (
            <div className="field" key={f.key}>
              <dt>{f.label}</dt>
              <dd className={value ? (f.figures ? "field__value field__value--figures" : "field__value") : "field__value field__value--empty"}>
                {value ? shown(f.key, value, f.sensitive) : "Not found"}
                {value && f.sensitive && (
                  <button
                    type="button"
                    className="link"
                    aria-pressed={!!revealed[f.key]}
                    onClick={() => setRevealed((r) => ({ ...r, [f.key]: !r[f.key] }))}
                  >
                    {revealed[f.key] ? "Hide" : "Show"}
                  </button>
                )}
                {value && confTone && (
                  <span
                    className={`badge badge--${confTone}`}
                    title={`OCR confidence ${Math.round((score ?? 0) * 100)}%`}
                  >
                    {confTone === "bad" ? "Low confidence" : "Check"}
                  </span>
                )}
              </dd>
            </div>
          );
        })}
      </dl>

      {checks.length > 0 && (
        <ul className="checks" aria-label="Checks">
          {checks.map((c) => (
            <li key={c.text} className={`check check--${c.tone}`}>
              <span className="check__mark" aria-hidden="true">
                {c.tone === "ok" ? "✓" : c.tone === "bad" ? "!" : "i"}
              </span>
              <span>{c.text}</span>
            </li>
          ))}
        </ul>
      )}

      <p className="panel__note">
        This shows what is printed on the document. It does not prove the document is genuine. Compare the
        values with the card before relying on them.
      </p>

      <div className="actions">
        <button type="button" className="button button--primary" onClick={copyAll}>
          {copied ? "Copied" : "Copy as JSON"}
        </button>
        {canAddBack && (
          <button type="button" className="button" onClick={onAddBack}>
            Add back side for address
          </button>
        )}
        <button type="button" className="button" onClick={onReset}>
          Scan another file
        </button>
      </div>
    </section>
  );
}
