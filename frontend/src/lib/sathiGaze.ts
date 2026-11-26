/** What Sathi is doing, from the chat's own state (Sathi.tsx). */
export type SathiState = "idle" | "attentive" | "typing" | "thinking" | "listening" | "error";

/** Where the eyes look, in screen directions (-1..1; +y is down). null = follow the pointer, glance when idle. */
export type Gaze = { x: number; y: number } | null;

export function gazeFor(state: SathiState): Gaze {
  switch (state) {
    case "attentive": return { x: 0, y: 0 };        // looking at the person
    case "typing": return { x: 0, y: 0.75 };        // down at the text box
    case "thinking": return { x: 0.5, y: -0.55 };   // up and to the side
    case "listening": return { x: 0.6, y: 0.6 };    // toward the mic button (bottom right)
    case "error": return { x: 0, y: 0.35 };         // slightly down: calm, not a sad face
    default: return null;
  }
}

/** The chat's flags, in priority order, to one state. */
export function sathiState(s: { recording: boolean; busy: boolean; transcribing: boolean; error: boolean; typing: boolean; attentive: boolean }): SathiState {
  if (s.recording) return "listening";
  if (s.busy || s.transcribing) return "thinking";
  if (s.error) return "error";
  if (s.typing) return "typing";
  if (s.attentive) return "attentive";
  return "idle";
}
