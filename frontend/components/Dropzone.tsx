"use client";

import { useId, useState, type DragEvent } from "react";
import Viewfinder from "./Viewfinder";
import { MAX_MB } from "@/lib/api";

export default function Dropzone({
  onFile,
  onOpenCamera,
}: {
  onFile: (file: File) => void;
  onOpenCamera?: () => void;
}) {
  const inputId = useId();
  const [over, setOver] = useState(false);

  function onDrop(e: DragEvent<HTMLLabelElement>) {
    e.preventDefault();
    setOver(false);
    const file = e.dataTransfer.files?.[0];
    if (file) onFile(file);
  }

  return (
    <div>
      <Viewfinder active={over}>
        <label
          htmlFor={inputId}
          className="drop"
          onDragOver={(e) => {
            e.preventDefault();
            setOver(true);
          }}
          onDragLeave={() => setOver(false)}
          onDrop={onDrop}
        >
          <input
            id={inputId}
            className="drop__input"
            type="file"
            accept="image/*,application/pdf"
            onChange={(e) => {
              const file = e.target.files?.[0];
              if (file) onFile(file);
              e.target.value = "";
            }}
          />
          <span className="drop__title">Drop a file here</span>
          <span className="drop__sub">or choose one from your device</span>
          <span className="button button--primary drop__cta">Choose file</span>
          <span className="drop__hint">
            JPG, PNG or PDF, up to {MAX_MB} MB. You can also paste a screenshot.
          </span>
        </label>
      </Viewfinder>
      {onOpenCamera && (
        <div className="drop__camera">
          <button type="button" className="button" onClick={onOpenCamera}>
            Use camera with card guide
          </button>
        </div>
      )}
    </div>
  );
}
