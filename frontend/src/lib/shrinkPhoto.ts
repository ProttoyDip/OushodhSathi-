/**
 * Photos are made smaller in the browser before they are sent: the longest side at most 2000 px, re-encoded as
 * JPEG at quality 0.85. A strip or prescription stays easy to read, the upload stays well under 4 MB whatever
 * limit the site's /api proxy has, and re-encoding drops the camera's metadata (location, device). If the
 * browser cannot decode the file, the original is sent and the server's own size limit applies.
 */
export const MAX_SIDE = 2000;
export const QUALITY = 0.85;

/** Pure: the size to draw at, keeping the aspect ratio; never enlarges. */
export function fitWithin(w: number, h: number, max = MAX_SIDE): { w: number; h: number } {
  const k = Math.min(1, max / Math.max(w, h));
  return { w: Math.max(1, Math.round(w * k)), h: Math.max(1, Math.round(h * k)) };
}

export async function shrinkPhoto(file: File): Promise<File> {
  if (typeof createImageBitmap !== "function" || !file.type.startsWith("image/")) return file;
  try {
    const bmp = await createImageBitmap(file, { imageOrientation: "from-image" });
    const { w, h } = fitWithin(bmp.width, bmp.height);
    const canvas = document.createElement("canvas");
    canvas.width = w;
    canvas.height = h;
    const ctx = canvas.getContext("2d");
    if (!ctx) return file;
    ctx.drawImage(bmp, 0, 0, w, h);
    bmp.close();
    const blob = await new Promise<Blob | null>((res) => canvas.toBlob(res, "image/jpeg", QUALITY));
    if (!blob) return file;
    const name = file.name.replace(/\.[^.]+$/, "") + ".jpg";
    return new File([blob], name, { type: "image/jpeg", lastModified: file.lastModified });
  } catch {
    return file;
  }
}
