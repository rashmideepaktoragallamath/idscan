"use client";

import { useState } from "react";
import type { ScanResult } from "@/lib/api";
import { DOCS, describeChecks, maskValue } from "@/lib/documents";

export default function ResultPanel({ result, onReset }: { result: ScanResult; onReset: () => void }) {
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

  return (
    <section className="panel" aria-live="polite">
      <header className="panel__head">
        <h2 className="panel__title">{doc.title}</h2>
        <p className="panel__meta">
          <span>{result.source === "qr" ? "Read from the QR code" : "Read from the printed text"}</span>
          {seconds && <span>Took {seconds} s</span>}
        </p>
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
        <button type="button" className="button" onClick={onReset}>
          Scan another file
        </button>
      </div>
    </section>
  );
}
