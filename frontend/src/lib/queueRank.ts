/** Queue order, lowest first: red before amber. With "who to call first" (ML_TRIAGE) the server's household order stands
 *  inside each colour; without it, the role's own kinds of finding lead. */
export function queueRank(f: { severity: string; code: string; triage?: unknown }, leads: readonly string[]): number {
  const colour = f.severity === "red" ? 0 : 100;
  if (f.triage) return colour;
  const lead = leads.indexOf(f.code);
  return colour + (lead === -1 ? 50 : lead);
}
