"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Dropzone from "@/components/Dropzone";
import ResultPanel from "@/components/ResultPanel";
import Viewfinder from "@/components/Viewfinder";
import { MAX_MB, ScanFailure, scanFile, type ScanResult } from "@/lib/api";

type State =
  | { kind: "idle" }
  | { kind: "reading"; file: File; url: string | null }
  | { kind: "done"; file: File; url: string | null; result: ScanResult }
  | { kind: "error"; file: File; url: string | null; message: string; code: string };

const SUPPORTED = [
  { name: "Aadhaar card", detail: "Photo or PDF. The QR code is read first." },
  { name: "PAN card", detail: "Photo or PDF." },
  { name: "Driving licence", detail: "Photo or PDF. Layouts differ by state." },
];

export default function Home() {
  const [state, setState] = useState<State>({ kind: "idle" });
  const [problem, setProblem] = useState<string | null>(null);
  const [slow, setSlow] = useState(false);
  const [password, setPassword] = useState("");
  const run = useRef(0); // ignores answers that arrive after the user moved on

  const forget = (url: string | null) => url && URL.revokeObjectURL(url);

  const read = useCallback(async (file: File, url: string | null, pw?: string) => {
    const id = ++run.current;
    setState({ kind: "reading", file, url });
    setProblem(null);
    try {
      const result = await scanFile(file, pw);
      if (id === run.current) setState({ kind: "done", file, url, result });
    } catch (e) {
      if (id !== run.current) return;
      const f = e instanceof ScanFailure ? e : new ScanFailure("Something went wrong. Try again.");
      setState({ kind: "error", file, url, message: f.message, code: f.code });
    }
  }, []);

  const pick = useCallback(
    (file: File) => {
      const isImage = file.type.startsWith("image/");
      const isPdf = file.type === "application/pdf" || file.name.toLowerCase().endsWith(".pdf");
      if (!isImage && !isPdf) {
        setProblem("That file type is not supported. Choose a JPG, PNG or PDF.");
        return;
      }
      if (file.size > MAX_MB * 1024 * 1024) {
        setProblem(`That file is larger than ${MAX_MB} MB. Choose a smaller photo or PDF.`);
        return;
      }
      setState((prev) => {
        if (prev.kind !== "idle") forget(prev.url);
        return prev;
      });
      setPassword("");
      read(file, isImage ? URL.createObjectURL(file) : null);
    },
    [read],
  );

  function reset() {
    run.current++;
    setState((prev) => {
      if (prev.kind !== "idle") forget(prev.url);
      return { kind: "idle" };
    });
    setProblem(null);
    setPassword("");
  }

  // Paste a screenshot straight onto the page.
  useEffect(() => {
    function onPaste(e: ClipboardEvent) {
      const file = Array.from(e.clipboardData?.files ?? [])[0];
      if (file) pick(file);
    }
    window.addEventListener("paste", onPaste);
    return () => window.removeEventListener("paste", onPaste);
  }, [pick]);

  // The first scan after the server starts is slow; say so instead of leaving the user guessing.
  useEffect(() => {
    if (state.kind !== "reading") {
      setSlow(false);
      return;
    }
    const t = setTimeout(() => setSlow(true), 6000);
    return () => clearTimeout(t);
  }, [state.kind]);

  const working = state.kind !== "idle";

  return (
    <>
      <header className="top">
        <a className="brand" href="/">
          IDScan
        </a>
      </header>

      <main className={`stage${working ? " stage--working" : ""}`}>
        {!working && (
          <>
            <section className="intro">
              <h1>Read an ID card</h1>
              <p className="lead">
                Upload a photo or PDF of an ID. The details on it come back as a list you can check and copy.
              </p>
              <ul className="supported" aria-label="Supported documents">
                {SUPPORTED.map((d) => (
                  <li key={d.name}>
                    <strong>{d.name}</strong>
                    <span>{d.detail}</span>
                  </li>
                ))}
              </ul>
              <ul className="promises" aria-label="Privacy">
                <li>Files are read in memory and never saved.</li>
                <li>Aadhaar numbers are shown as XXXX XXXX 1234.</li>
                <li>PAN and licence numbers stay hidden until you press Show.</li>
                <li>This is a demo. Please use sample cards, not real ID documents.</li>
              </ul>
            </section>

            <div className="upload">
              <Dropzone onFile={pick} />
              {problem && (
                <p className="problem" role="alert">
                  {problem}
                </p>
              )}
            </div>
          </>
        )}

        {working && (
          <>
            <div className="upload">
              <Viewfinder scanning={state.kind === "reading"}>
                <div className="preview">
                  {state.url ? (
                    // eslint-disable-next-line @next/next/no-img-element
                    <img src={state.url} alt="The document you uploaded" className="preview__img" />
                  ) : (
                    <div className="preview__pdf">
                      <span className="preview__pdfmark">PDF</span>
                    </div>
                  )}
                </div>
              </Viewfinder>
              <p className="filename" title={state.file.name}>
                {state.file.name}
              </p>
            </div>

            <div className="outcome">
              {state.kind === "reading" && (
                <section className="panel" aria-live="polite">
                  <h2 className="panel__title">Reading the document</h2>
                  <p className="panel__text">Finding the QR code and the printed text.</p>
                  {slow && (
                    <p className="panel__text">
                      This is taking longer than usual. The first scan after the server starts can take up to
                      30 seconds.
                    </p>
                  )}
                </section>
              )}

              {state.kind === "done" && <ResultPanel result={state.result} onReset={reset} />}

              {state.kind === "error" && (
                <section className="panel panel--error" role="alert">
                  <h2 className="panel__title">
                    {state.code === "password_required" || state.code === "password_wrong"
                      ? "This PDF needs a password"
                      : "The document could not be read"}
                  </h2>
                  <p className="panel__text">{state.message}</p>

                  {(state.code === "password_required" || state.code === "password_wrong") && (
                    <form
                      className="pw"
                      onSubmit={(e) => {
                        e.preventDefault();
                        if (password) read(state.file, state.url, password);
                      }}
                    >
                      <label htmlFor="pw">PDF password</label>
                      <input
                        id="pw"
                        type="password"
                        autoComplete="off"
                        value={password}
                        onChange={(e) => setPassword(e.target.value)}
                      />
                      <p className="panel__hint">For an e-Aadhaar PDF this is usually the first 4 letters of the name in capitals plus the birth year.</p>
                      <button type="submit" className="button button--primary" disabled={!password}>
                        Unlock and read
                      </button>
                    </form>
                  )}

                  <div className="actions">
                    {state.code !== "password_required" && state.code !== "password_wrong" && (
                      <button
                        type="button"
                        className="button button--primary"
                        onClick={() => read(state.file, state.url)}
                      >
                        Try again
                      </button>
                    )}
                    <button type="button" className="button" onClick={reset}>
                      Choose another file
                    </button>
                  </div>
                </section>
              )}
            </div>
          </>
        )}
      </main>
    </>
  );
}
