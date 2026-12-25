/** Which camera a device has, and how a photo button should open it. */

/** Phones and tablets open their own camera for `<input capture>`; computers ignore it and show a file picker. */
export function opensNativeCamera(userAgent: string, touchPoints: number): boolean {
  return /Android|iPhone|iPad|iPod/i.test(userAgent) || (/Macintosh/.test(userAgent) && touchPoints > 1);
}

/** True when the browser lists a video input. No permission is needed for the list itself. */
export async function hasCamera(media: { enumerateDevices?: () => Promise<{ kind: string }[]> } | undefined): Promise<boolean> {
  try {
    return (await media?.enumerateDevices?.())?.some((d) => d.kind === "videoinput") ?? false;
  } catch {
    return false;
  }
}
