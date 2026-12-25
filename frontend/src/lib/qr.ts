/** Reads a QR code in the browser: the built-in reader where there is one (Android, some desktops), jsQR elsewhere
 *  (desktop Edge on Windows, Firefox, Safari). Nothing is uploaded. */
type Detector = { detect: (image: HTMLCanvasElement) => Promise<{ rawValue: string }[]> };
type DetectorClass = { new (o: { formats: string[] }): Detector; getSupportedFormats: () => Promise<string[]> };

let builtIn: Promise<Detector | null> | undefined;

async function detector(): Promise<Detector | null> {
  const BD = (globalThis as { BarcodeDetector?: DetectorClass }).BarcodeDetector;
  try {
    return BD && (await BD.getSupportedFormats()).includes("qr_code") ? new BD({ formats: ["qr_code"] }) : null;
  } catch {
    return null;
  }
}

export async function readQr(canvas: HTMLCanvasElement): Promise<string | null> {
  const found = await (await (builtIn ??= detector()))?.detect(canvas).catch(() => []);
  if (found?.[0]?.rawValue) return found[0].rawValue;
  const image = canvas.getContext("2d")?.getImageData(0, 0, canvas.width, canvas.height);
  if (!image) return null;
  const { default: jsQR } = await import("jsqr");
  return jsQR(image.data, image.width, image.height)?.data || null;
}

/** The sizes to try a photo at: a small code needs detail, a large blurry one reads better shrunk. */
export function photoSizes(width: number, height: number): number[] {
  const longest = Math.max(width, height);
  return [...new Set([1600, 800, 400].map((max) => Math.min(1, max / longest)))];
}

export async function readQrFromPhoto(photo: File): Promise<string | null> {
  const bitmap = await createImageBitmap(photo);
  try {
    for (const k of photoSizes(bitmap.width, bitmap.height)) {
      const canvas = document.createElement("canvas");
      canvas.width = Math.round(bitmap.width * k);
      canvas.height = Math.round(bitmap.height * k);
      canvas.getContext("2d", { willReadFrequently: true })?.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
      const text = await readQr(canvas);
      if (text) return text;
    }
    return null;
  } finally {
    bitmap.close();
  }
}

/** The demo code we made (docs/congress/qr-square-demo.png) carries this mark, so its result is labelled as a demo. */
export const isDemoCode = (text: string): boolean => text.endsWith("#oushodhsathi-demo");
