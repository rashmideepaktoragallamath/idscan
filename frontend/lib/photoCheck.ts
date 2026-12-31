export type PhotoIssueCode = "blurry" | "dark" | "glare" | "cutoff" | "lowres";

export interface PhotoIssue {
  code: PhotoIssueCode;
  message: string;
}

export interface PhotoCheckResult {
  issues: PhotoIssue[];
  blurScore: number;
  brightness: number;
  width: number;
  height: number;
}

export interface QuickFrameHint {
  tone: "ok" | "warn";
  text: string;
}

function toGrayscale(imageData: ImageData): { gray: Float32Array; mean: number; median: number; brightFrac: number } {
  const { data, width, height } = imageData;
  const n = width * height;
  const gray = new Float32Array(n);
  const hist = new Uint32Array(256);
  let sum = 0;
  let bright = 0;

  for (let i = 0; i < n; i++) {
    const p = i * 4;
    const lum = 0.299 * data[p] + 0.587 * data[p + 1] + 0.114 * data[p + 2];
    gray[i] = lum;
    sum += lum;
    const bin = Math.min(255, Math.max(0, Math.round(lum)));
    hist[bin]++;
    if (bin >= 250) bright++;
  }

  let acc = 0;
  let median = 0;
  const half = n / 2;
  for (let b = 0; b < 256; b++) {
    acc += hist[b];
    if (acc >= half) {
      median = b;
      break;
    }
  }

  return {
    gray,
    mean: n ? sum / n : 0,
    median,
    brightFrac: n ? bright / n : 0,
  };
}

function laplacianVariance(gray: Float32Array, width: number, height: number): number {
  if (width < 3 || height < 3) return 0;
  let sum = 0;
  let sumSq = 0;
  let count = 0;

  for (let y = 1; y < height - 1; y++) {
    const row = y * width;
    for (let x = 1; x < width - 1; x++) {
      const i = row + x;
      const lap =
        gray[i - width] +
        gray[i + width] +
        gray[i - 1] +
        gray[i + 1] -
        4 * gray[i];
      sum += lap;
      sumSq += lap * lap;
      count++;
    }
  }
  if (!count) return 0;
  const mean = sum / count;
  return sumSq / count - mean * mean;
}

/** Detect text/ink/card contrast spikes touching the outermost frame border (card likely cut off). */
function looksCutOff(gray: Float32Array, width: number, height: number, median: number): boolean {
  // Skip plain white digital screenshots/PDF renders.
  if (median >= 242 || width < 80 || height < 80) return false;
  const strip = Math.max(2, Math.round(Math.min(width, height) * 0.015));

  const checkEdge = (samples: number[], grads: number[]): boolean => {
    if (samples.length < 16) return false;
    let sum = 0;
    for (const v of samples) sum += v;
    const mean = sum / samples.length;
    let vSum = 0;
    for (const v of samples) vSum += (v - mean) * (v - mean);
    const std = Math.sqrt(vSum / samples.length);
    let strong = 0;
    for (const g of grads) {
      if (g > 32) strong++;
    }
    const edgeFrac = strong / grads.length;
    return std > 38 && edgeFrac > 0.14;
  };

  const sampleRow = (y: number) => {
    const s: number[] = [];
    const g: number[] = [];
    const row = y * width;
    for (let x = 1; x < width; x++) {
      s.push(gray[row + x]);
      g.push(Math.abs(gray[row + x] - gray[row + x - 1]));
    }
    return checkEdge(s, g);
  };

  const sampleCol = (x: number) => {
    const s: number[] = [];
    const g: number[] = [];
    for (let y = 1; y < height; y++) {
      s.push(gray[y * width + x]);
      g.push(Math.abs(gray[y * width + x] - gray[(y - 1) * width + x]));
    }
    return checkEdge(s, g);
  };

  return (
    sampleRow(strip) ||
    sampleRow(height - 1 - strip) ||
    sampleCol(strip) ||
    sampleCol(width - 1 - strip)
  );
}

function loadBitmap(file: File): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(file);
    const img = new Image();
    img.onload = () => {
      URL.revokeObjectURL(url);
      resolve(img);
    };
    img.onerror = () => {
      URL.revokeObjectURL(url);
      reject(new Error("Could not read image"));
    };
    img.src = url;
  });
}

/** Run instant, 100% local quality checks in the browser before uploading a card photo. */
export async function checkPhoto(file: File): Promise<PhotoCheckResult> {
  if (!file.type.startsWith("image/")) {
    return { issues: [], blurScore: 999, brightness: 128, width: 0, height: 0 };
  }

  let img: HTMLImageElement;
  try {
    img = await loadBitmap(file);
  } catch {
    return { issues: [], blurScore: 999, brightness: 128, width: 0, height: 0 };
  }

  const width = img.naturalWidth;
  const height = img.naturalHeight;
  const maxSide = 480;
  const scale = Math.min(1, maxSide / Math.max(width, height, 1));
  const cw = Math.max(1, Math.round(width * scale));
  const ch = Math.max(1, Math.round(height * scale));

  const canvas = document.createElement("canvas");
  canvas.width = cw;
  canvas.height = ch;
  const ctx = canvas.getContext("2d", { willReadFrequently: true });
  if (!ctx) {
    return { issues: [], blurScore: 999, brightness: 128, width, height };
  }
  ctx.drawImage(img, 0, 0, cw, ch);
  const { gray, mean, median, brightFrac } = toGrayscale(ctx.getImageData(0, 0, cw, ch));
  const blurScore = laplacianVariance(gray, cw, ch);

  const issues: PhotoIssue[] = [];
  if (Math.max(width, height) < 480) {
    issues.push({
      code: "lowres",
      message: "Photo is too small. Move closer or retake with the camera.",
    });
  }
  if (mean < 65) {
    issues.push({
      code: "dark",
      message: "Too dark. Move to brighter light and retake.",
    });
  }
  if (blurScore < 45) {
    issues.push({
      code: "blurry",
      message: "Too blurry. Hold the phone steady and tap to focus.",
    });
  }
  if (median < 225 && brightFrac > 0.16) {
    issues.push({
      code: "glare",
      message: "Bright glare spotted. Tilt the card slightly or turn off flash.",
    });
  }
  if (looksCutOff(gray, cw, ch, median)) {
    issues.push({
      code: "cutoff",
      message: "Card may be cut off at an edge. Step back slightly and retake.",
    });
  }

  return { issues, blurScore, brightness: mean, width, height };
}

/** Tiny, fast check used inside the live camera viewfinder every ~600 ms. */
export function quickFrameCheck(video: HTMLVideoElement): QuickFrameHint | null {
  if (!video.videoWidth || !video.videoHeight) return null;
  const w = 160;
  const h = Math.max(1, Math.round((video.videoHeight / video.videoWidth) * w));
  const canvas = document.createElement("canvas");
  canvas.width = w;
  canvas.height = h;
  const ctx = canvas.getContext("2d", { willReadFrequently: true });
  if (!ctx) return null;
  ctx.drawImage(video, 0, 0, w, h);

  // Sample the central card region only.
  const cw = Math.round(w * 0.78);
  const ch = Math.round(Math.min(h * 0.85, cw / 1.586));
  const x0 = Math.round((w - cw) / 2);
  const y0 = Math.round((h - ch) / 2);
  const { gray, mean } = toGrayscale(ctx.getImageData(x0, y0, cw, ch));
  const blur = laplacianVariance(gray, cw, ch);

  if (mean < 65) return { tone: "warn", text: "Too dark — move to brighter light" };
  if (blur < 40) return { tone: "warn", text: "Hold steady — too blurry" };
  return { tone: "ok", text: "Ready — tap Capture" };
}
