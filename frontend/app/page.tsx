"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import CameraCapture from "@/components/CameraCapture";
import Dropzone from "@/components/Dropzone";
import ResultPanel from "@/components/ResultPanel";
import Viewfinder from "@/components/Viewfinder";
import { MAX_MB, ScanFailure, scanFile, type ScanResult } from "@/lib/api";
import { checkPhoto, type PhotoIssue } from "@/lib/photoCheck";

type Side = {
  file: File;
  url: string | null;
  issues: PhotoIssue[];
  checking: boolean;
};

type State =
  | { kind: "idle" }
  | { kind: "review"; front: Side; back: Side | null }
  | { kind: "reading"; front: Side; back: Side | null }
  | { kind: "done"; front: Side; back: Side | null; result: ScanResult }
  | { kind: "error"; front: Side; back: Side | null; message: string; code: string };

const SUPPORTED = [
  { name: "Aadhaar card", detail: "Upload front & back together for name + address, or scan the QR." },
  { name: "PAN card", detail: "Photo or PDF." },
  { name: "Driving licence", detail: "Photo or PDF. Layouts differ by state." },
];

export default function Home() {
  const [state, setState] = useState<State>({ kind: "idle" });
  const [problem, setProblem] = useState<string | null>(null);
  const [slow, setSlow] = useState(false);
  const [password, setPassword] = useState("");
  const [cameraFor, setCameraFor] = useState<"front" | "back" | null>(null);
  const backInputRef = useRef<HTMLInputElement | null>(null);
  const run = useRef(0); // ignores answers that arrive after the user moved on

  const forget = (url: string | null | undefined) => {
    if (url) URL.revokeObjectURL(url);
  };

  const validateFile = (file: File): { ok: boolean; isImage: boolean; isPdf: boolean } => {
    const isImage = file.type.startsWith("image/");
    const isPdf = file.type === "application/pdf" || file.name.toLowerCase().endsWith(".pdf");
    if (!isImage && !isPdf) {
      setProblem("That file type is not supported. Choose a JPG, PNG or PDF.");
      return { ok: false, isImage, isPdf };
    }
    if (file.size > MAX_MB * 1024 * 1024) {
      setProblem(`That file is larger than ${MAX_MB} MB. Choose a smaller photo or PDF.`);
      return { ok: false, isImage, isPdf };
    }
    return { ok: true, isImage, isPdf };
  };

  const read = useCallback(async (front: Side, back: Side | null, pw?: string) => {
    const id = ++run.current;
    setState({ kind: "reading", front, back });
    setProblem(null);
    try {
      const result = await scanFile(front.file, pw, back?.file);
      if (id === run.current) setState({ kind: "done", front, back, result });
    } catch (e) {
      if (id !== run.current) return;
      const f = e instanceof ScanFailure ? e : new ScanFailure("Something went wrong. Try again.");
      setState({ kind: "error", front, back, message: f.message, code: f.code });
    }
  }, []);

  const runSideCheck = useCallback((slot: "front" | "back", file: File, checkId: number) => {
    checkPhoto(file).then((res) => {
      if (checkId !== run.current) return;
      setState((prev) => {
        if (prev.kind !== "review") return prev;
        if (slot === "front" && prev.front.file === file) {
          return { ...prev, front: { ...prev.front, issues: res.issues, checking: false } };
        }
        if (slot === "back" && prev.back?.file === file) {
          return { ...prev, back: { ...prev.back, issues: res.issues, checking: false } };
        }
        return prev;
      });
    });
  }, []);

  const pickFront = useCallback(
    (file: File) => {
      const v = validateFile(file);
      if (!v.ok) return;
      setProblem(null);
      setPassword("");
      const url = v.isImage ? URL.createObjectURL(file) : null;
      const front: Side = { file, url, issues: [], checking: v.isImage };

      setState((prev) => {
        if (prev.kind !== "idle") {
          forget(prev.front.url);
          forget(prev.back?.url);
        }
        return prev;
      });

      // PDFs skip the browser photo check and scan right away.
      if (v.isPdf) {
        read(front, null);
        return;
      }

      const checkId = ++run.current;
      setState({ kind: "review", front, back: null });
      runSideCheck("front", file, checkId);
    },
    [read, runSideCheck],
  );

  const pickBack = useCallback(
    (file: File) => {
      const v = validateFile(file);
      if (!v.ok) return;
      setProblem(null);
      const url = v.isImage ? URL.createObjectURL(file) : null;
      const back: Side = { file, url, issues: [], checking: v.isImage };
      const checkId = ++run.current;

      setState((prev) => {
        if (prev.kind === "idle") return prev;
        forget(prev.back?.url);
        return { kind: "review", front: prev.front, back };
      });
      if (v.isImage) runSideCheck("back", file, checkId);
    },
    [runSideCheck],
  );

  function removeBack() {
    setState((prev) => {
      if (prev.kind !== "review" || !prev.back) return prev;
      forget(prev.back.url);
      return { ...prev, back: null };
    });
  }

  function enterAddBack() {
    setState((prev) => {
      if (prev.kind !== "done") return prev;
      return { kind: "review", front: prev.front, back: prev.back };
    });
    setProblem(null);
  }

  function reset() {
    run.current++;
    setState((prev) => {
      if (prev.kind !== "idle") {
        forget(prev.front.url);
        forget(prev.back?.url);
      }
      return { kind: "idle" };
    });
    setProblem(null);
    setPassword("");
    setCameraFor(null);
  }

  // Paste a screenshot straight onto the page.
  useEffect(() => {
    function onPaste(e: ClipboardEvent) {
      if (cameraFor) return;
      const file = Array.from(e.clipboardData?.files ?? [])[0];
      if (!file) return;
      if (state.kind === "review" && !state.back) pickBack(file);
      else pickFront(file);
    }
    window.addEventListener("paste", onPaste);
    return () => window.removeEventListener("paste", onPaste);
  }, [cameraFor, pickBack, pickFront, state]);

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
  const allIssues =
    state.kind === "review"
      ? [
          ...state.front.issues.map((i) => ({ side: state.back ? "Front" : "", ...i })),
          ...(state.back?.issues ?? []).map((i) => ({ side: "Back", ...i })),
        ]
      : [];
  const checkingAny = state.kind === "review" && (state.front.checking || Boolean(state.back?.checking));

  return (
    <>
      <header className="top">
        <a className="brand" href="/">
          IDScan
        </a>
      </header>

      <input
        ref={backInputRef}
        className="drop__input"
        type="file"
        accept="image/*,application/pdf"
        tabIndex={-1}
        aria-hidden="true"
        onChange={(e) => {
          const file = e.target.files?.[0];
          if (file) pickBack(file);
          e.target.value = "";
        }}
      />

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
                <li>Photos are checked for blur and lighting right on your device before upload.</li>
                <li>Files are read in memory and never saved.</li>
                <li>Aadhaar numbers are shown as XXXX XXXX 1234.</li>
                <li>PAN and licence numbers stay hidden until you press Show.</li>
                <li>This is a demo. Please use sample cards, not real ID documents.</li>
              </ul>
            </section>

            <div className="upload">
              <Dropzone onFile={pickFront} onOpenCamera={() => setCameraFor("front")} />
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
                  {state.front.url ? (
                    // eslint-disable-next-line @next/next/no-img-element
                    <img src={state.front.url} alt="Front side of the document" className="preview__img" />
                  ) : (
                    <div className="preview__pdf">
                      <span className="preview__pdfmark">PDF</span>
                    </div>
                  )}
                </div>
              </Viewfinder>
              <p className="filename" title={state.front.file.name}>
                {state.back ? "Front: " : ""}
                {state.front.file.name}
              </p>

              {state.back && (
                <div className="back-preview">
                  <Viewfinder scanning={state.kind === "reading"}>
                    <div className="preview">
                      {state.back.url ? (
                        // eslint-disable-next-line @next/next/no-img-element
                        <img src={state.back.url} alt="Back side of the document" className="preview__img" />
                      ) : (
                        <div className="preview__pdf">
                          <span className="preview__pdfmark">PDF</span>
                        </div>
                      )}
                    </div>
                  </Viewfinder>
                  <div className="back-preview__bar">
                    <p className="filename" title={state.back.file.name}>
                      Back: {state.back.file.name}
                    </p>
                    {state.kind === "review" && (
                      <button type="button" className="link" onClick={removeBack}>
                        Remove
                      </button>
                    )}
                  </div>
                </div>
              )}
            </div>

            <div className="outcome">
              {state.kind === "review" && (
                <section className="panel" aria-live="polite">
                  <h2 className="panel__title">
                    {state.back ? "Ready to read both sides" : "Check your photo"}
                  </h2>
                  <p className="panel__text">
                    {checkingAny
                      ? "Checking sharpness, brightness and edges on your device..."
                      : allIssues.length > 0
                        ? "We noticed a few things that could hurt accuracy. Retaking usually gives a much cleaner result."
                        : "The photo looks clear. You can scan now, or add the back side (great for Aadhaar address)."}
                  </p>

                  {!checkingAny && allIssues.length > 0 && (
                    <div className="notice" role="status">
                      <p className="notice__title">Photo check warnings</p>
                      <ul>
                        {allIssues.map((issue, idx) => (
                          <li key={`${issue.side}-${issue.code}-${idx}`}>
                            {issue.side ? `${issue.side}: ` : ""}
                            {issue.message}
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}

                  {!checkingAny && allIssues.length === 0 && (
                    <ul className="checks" aria-label="Photo check">
                      <li className="check check--ok">
                        <span className="check__mark" aria-hidden="true">
                          ✓
                        </span>
                        <span>Sharpness, lighting and edges look good.</span>
                      </li>
                    </ul>
                  )}

                  {problem && (
                    <p className="problem" role="alert">
                      {problem}
                    </p>
                  )}

                  <div className="side-box">
                    <p className="side-box__title">
                      {state.back ? "Replace back side" : "Add back side (optional)"}
                    </p>
                    <p className="side-box__hint">
                      For Aadhaar cards, adding the back gives you the address, PIN code and QR code in one result.
                    </p>
                    <div className="side-box__actions">
                      <button
                        type="button"
                        className="button"
                        onClick={() => backInputRef.current?.click()}
                      >
                        {state.back ? "Choose another back photo" : "Choose back photo"}
                      </button>
                      <button
                        type="button"
                        className="button"
                        onClick={() => setCameraFor("back")}
                      >
                        {state.back ? "Retake back" : "Capture back"}
                      </button>
                    </div>
                  </div>

                  <div className="actions">
                    <button
                      type="button"
                      className="button button--primary"
                      disabled={checkingAny}
                      onClick={() => read(state.front, state.back)}
                    >
                      {allIssues.length > 0
                        ? "Scan anyway"
                        : state.back
                          ? "Scan both sides"
                          : "Scan card"}
                    </button>
                    <button type="button" className="button" onClick={() => setCameraFor("front")}>
                      Retake front
                    </button>
                    <button type="button" className="button" onClick={reset}>
                      Start over
                    </button>
                  </div>
                </section>
              )}

              {state.kind === "reading" && (
                <section className="panel" aria-live="polite">
                  <h2 className="panel__title">
                    {state.back ? "Reading front and back" : "Reading the document"}
                  </h2>
                  <p className="panel__text">Finding the QR code and the printed text.</p>
                  {slow && (
                    <p className="panel__text">
                      This is taking longer than usual. The first scan after the server starts can take up to
                      30 seconds.
                    </p>
                  )}
                </section>
              )}

              {state.kind === "done" && (
                <ResultPanel result={state.result} onReset={reset} onAddBack={enterAddBack} />
              )}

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
                        if (password) read(state.front, state.back, password);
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
                      <p className="panel__hint">
                        For an e-Aadhaar PDF this is usually the first 4 letters of the name in capitals plus the birth year.
                      </p>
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
                        onClick={() => read(state.front, state.back)}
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

      {cameraFor && (
        <CameraCapture
          label={cameraFor === "back" ? "Line up the back of the card" : "Line up the front of the card"}
          onCapture={(file) => {
            const target = cameraFor;
            setCameraFor(null);
            if (target === "back") pickBack(file);
            else pickFront(file);
          }}
          onClose={() => setCameraFor(null)}
        />
      )}
    </>
  );
}
