"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { quickFrameCheck, type QuickFrameHint } from "@/lib/photoCheck";

const CARD_RATIO = 1.586; // ID-1 card: 85.6 x 54 mm

export default function CameraCapture({
  label = "Line up the card inside the frame",
  onCapture,
  onClose,
}: {
  label?: string;
  onCapture: (file: File) => void;
  onClose: () => void;
}) {
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const frameRef = useRef<HTMLDivElement | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [ready, setReady] = useState(false);
  const [busy, setBusy] = useState(false);
  const [hint, setHint] = useState<QuickFrameHint | null>(null);

  const stopStream = useCallback(() => {
    if (streamRef.current) {
      for (const track of streamRef.current.getTracks()) track.stop();
      streamRef.current = null;
    }
  }, []);

  useEffect(() => {
    let active = true;

    async function start() {
      if (!navigator.mediaDevices?.getUserMedia) {
        setError(
          "Camera access is not available here. Make sure you are on https:// or localhost, or choose a photo instead.",
        );
        return;
      }
      try {
        const stream = await navigator.mediaDevices.getUserMedia({
          video: {
            facingMode: { ideal: "environment" },
            width: { ideal: 1920 },
            height: { ideal: 1080 },
          },
          audio: false,
        });
        if (!active) {
          for (const t of stream.getTracks()) t.stop();
          return;
        }
        streamRef.current = stream;
        if (videoRef.current) {
          videoRef.current.srcObject = stream;
          await videoRef.current.play();
          setReady(true);
        }
      } catch {
        setError(
          "Could not open the camera. Check camera permission in your browser settings, or choose a photo instead.",
        );
      }
    }

    start();
    return () => {
      active = false;
      stopStream();
    };
  }, [stopStream]);

  // Lightweight live check inside the viewfinder so users know if it's blurry/dark before tapping.
  useEffect(() => {
    if (!ready) return;
    const id = window.setInterval(() => {
      if (videoRef.current) setHint(quickFrameCheck(videoRef.current));
    }, 600);
    return () => window.clearInterval(id);
  }, [ready]);

  function close() {
    stopStream();
    onClose();
  }

  function capture() {
    const video = videoRef.current;
    const frame = frameRef.current;
    if (!video || !video.videoWidth || !video.videoHeight || busy) return;
    setBusy(true);

    const vw = video.videoWidth;
    const vh = video.videoHeight;

    // Map the visible card outline box back onto the video frame, handling object-fit: cover.
    let sx = 0;
    let sy = 0;
    let sw = vw;
    let sh = vh;
    if (frame) {
      const vRect = video.getBoundingClientRect();
      const fRect = frame.getBoundingClientRect();
      const scale = Math.max(vRect.width / vw, vRect.height / vh);
      const dispW = vw * scale;
      const dispH = vh * scale;
      const offX = (vRect.width - dispW) / 2;
      const offY = (vRect.height - dispH) / 2;

      sx = (fRect.left - vRect.left - offX) / scale;
      sy = (fRect.top - vRect.top - offY) / scale;
      sw = fRect.width / scale;
      sh = fRect.height / scale;

      // Expand ~4% around the outline so characters near the card border are never clipped.
      const padX = sw * 0.04;
      const padY = sh * 0.04;
      sx = Math.max(0, sx - padX);
      sy = Math.max(0, sy - padY);
      sw = Math.min(vw - sx, sw + padX * 2);
      sh = Math.min(vh - sy, sh + padY * 2);
    } else {
      sw = Math.min(vw * 0.9, vh * 0.75 * CARD_RATIO);
      sh = sw / CARD_RATIO;
      sx = (vw - sw) / 2;
      sy = (vh - sh) / 2;
    }

    const canvas = document.createElement("canvas");
    canvas.width = Math.max(1, Math.round(sw));
    canvas.height = Math.max(1, Math.round(sh));
    const ctx = canvas.getContext("2d");
    if (!ctx) {
      setBusy(false);
      return;
    }
    ctx.drawImage(video, sx, sy, sw, sh, 0, 0, canvas.width, canvas.height);

    canvas.toBlob(
      (blob) => {
        stopStream();
        if (!blob) {
          setBusy(false);
          setError("Could not capture the photo. Please try again.");
          return;
        }
        const file = new File([blob], `card-${Date.now()}.jpg`, { type: "image/jpeg" });
        onCapture(file);
      },
      "image/jpeg",
      0.92,
    );
  }

  return (
    <div className="cam" role="dialog" aria-modal="true" aria-label={label}>
      <div className="cam__stage">
        {/* eslint-disable-next-line jsx-a11y/media-has-caption */}
        <video ref={videoRef} className="cam__video" playsInline muted autoPlay />

        {!error && (
          <div className="cam__overlay" aria-hidden="true">
            <div ref={frameRef} className="cam__frame">
              <span className="finder__corner finder__corner--tl" />
              <span className="finder__corner finder__corner--tr" />
              <span className="finder__corner finder__corner--bl" />
              <span className="finder__corner finder__corner--br" />
            </div>
          </div>
        )}

        <header className="cam__top">
          <p className="cam__label">{label}</p>
        </header>

        {error ? (
          <div className="cam__error" role="alert">
            <p>{error}</p>
            <button type="button" className="button button--primary" onClick={close}>
              Close camera
            </button>
          </div>
        ) : (
          <footer className="cam__bottom">
            {hint && (
              <p className={`cam__hint cam__hint--${hint.tone}`} aria-live="polite">
                {hint.text}
              </p>
            )}
            <div className="cam__controls">
              <button type="button" className="button" onClick={close}>
                Cancel
              </button>
              <button
                type="button"
                className="cam__shutter"
                disabled={!ready || busy}
                onClick={capture}
                aria-label="Take photo"
              >
                <span className="cam__shutter-inner" />
              </button>
              <span className="cam__spacer" aria-hidden="true" />
            </div>
          </footer>
        )}
      </div>
    </div>
  );
}
