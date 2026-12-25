/** True only when /health really came from our API: an ok response whose JSON says status "ok".
 * Render's HTML "waking up" page also answers 200, and must count as still asleep. */
export async function isAwake(res: Response): Promise<boolean> {
  if (!res.ok) return false;
  try {
    const body = await res.json();
    return body?.status === "ok";
  } catch {
    return false;
  }
}
