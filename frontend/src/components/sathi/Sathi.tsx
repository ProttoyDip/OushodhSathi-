"use client";

import { BookOpen, Check, Hand, Loader2, Mic, Phone, Send, ShieldQuestion, Volume2, X } from "lucide-react";
import Link from "next/link";
import { useParams, usePathname } from "next/navigation";
import { useLocale, useTranslations } from "next-intl";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError } from "@/lib/api";
import { cx } from "@/lib/format";
import type { SathiReply, StepCode } from "@/lib/types";
import { SathiMark } from "./SathiMark";
import { gazeFor } from "@/lib/sathiGaze";
import { SathiWorld } from "./world/SathiWorld";
import type { World } from "./world/engine";
import type { EntityState } from "./world/entity";
import { usePauseMotion } from "@/lib/motionPref";
import { useSpeechInput, useVoice } from "./speech";
import { startWavRecording, type Recording } from "@/lib/wavRecorder";

const VOICE_NOTICE = "oushodh:voice-notice-seen";
const FAB_POS = "oushodh:sathi-pos";
const GREET_FIRST_MS = 1800;
const GREET_EVERY_MS = 120_000; // again every 2 minutes while Sathi is not being used
const GREET_SHOW_MS = 6_000; // short: on a wide screen it can sit over a card's button
// the launcher: 56px on phones, 72px on a computer screen (lg), where 56 read as small
const fabPx = () => (window.innerWidth >= 1024 ? 72 : 56);

type Pos = { x: number; y: number };
const clampPos = (p: Pos): Pos => ({
  x: Math.min(Math.max(8, p.x), window.innerWidth - fabPx() - 8),
  y: Math.min(Math.max(8, p.y), window.innerHeight - fabPx() - 8),
});

/** Drag the launcher anywhere; a press that moves less than 6px is still a tap. The spot is remembered. */
function useDraggable() {
  const [pos, setPos] = useState<Pos | null>(null);
  const drag = useRef<{ dx: number; dy: number; sx: number; sy: number; moved: boolean } | null>(null);
  const justDragged = useRef(false);
  useEffect(() => {
    try {
      const saved = localStorage.getItem(FAB_POS);
      if (saved) setPos(clampPos(JSON.parse(saved) as Pos));
    } catch {}
    const onResize = () => setPos((p) => (p ? clampPos(p) : p));
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);
  const handlers = {
    onPointerDown(e: React.PointerEvent<HTMLButtonElement>) {
      const r = e.currentTarget.getBoundingClientRect();
      drag.current = { dx: e.clientX - r.left, dy: e.clientY - r.top, sx: e.clientX, sy: e.clientY, moved: false };
      e.currentTarget.setPointerCapture(e.pointerId);
    },
    onPointerMove(e: React.PointerEvent<HTMLButtonElement>) {
      const d = drag.current;
      if (!d) return;
      if (!d.moved && Math.hypot(e.clientX - d.sx, e.clientY - d.sy) < 6) return;
      d.moved = true;
      setPos(clampPos({ x: e.clientX - d.dx, y: e.clientY - d.dy }));
    },
    onPointerUp() {
      const d = drag.current;
      drag.current = null;
      if (!d?.moved) return;
      justDragged.current = true; // the click that follows a drag must not open the chat
      setPos((p) => {
        try { if (p) localStorage.setItem(FAB_POS, JSON.stringify(p)); } catch {}
        return p;
      });
    },
  };
  const consumeDrag = () => {
    const was = justDragged.current;
    justDragged.current = false;
    return was;
  };
  return { pos, handlers, consumeDrag };
}

type Message = { id: number; role: "user"; text: string } | { id: number; role: "sathi"; reply: SathiReply } | { id: number; role: "error" };

// quick replies follow where the family is in the flow
const CHIPS: Record<string, StepCode[]> = {
  scan: ["NO_SCAN"],
  confirm: ["ITEMS_TO_CONFIRM", "LOW_CONFIDENCE", "READY_TO_SEND"],
  review: ["SENT_FOR_REVIEW"],
  results: ["RESULTS_READY", "PASSPORT_NOT_SAVED", "REFILL_DUE", "ALL_GOOD", "PHARMACIST_REPLIED", "EMERGENCY_ACTIVE"],
};
const chipSet = (code?: StepCode) => Object.entries(CHIPS).find(([, codes]) => code && codes.includes(code))?.[0] ?? "scan";

/** Sathi: a floating button that opens the helper. Only on a household's pages. */
export function Sathi() {
  const { id } = useParams<{ id?: string }>();
  const pathname = usePathname();
  // a family helper: not on the clinicians' and the team's screens, where it would cover their controls
  if (/^\/(review|admin)(\/|$)/.test(pathname)) return null;
  // On every page: inside a household it knows the family's step; elsewhere (landing, docs) it answers
  // from the app guide only, and anything needing a household leads to /start.
  const pid = id && Number.isFinite(Number(id)) ? Number(id) : null;
  return <SathiHelper pid={pid} />;
}

function SathiHelper({ pid }: { pid: number | null }) {
  const t = useTranslations("sathi");
  const locale = useLocale();
  const pathname = usePathname();
  const [open, setOpen] = useState(false);
  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [code, setCode] = useState<StepCode>();
  const fabRef = useRef<HTMLButtonElement>(null);
  // pads the page bottom (globals.css body[data-sathi]) so the button never covers the last card
  useEffect(() => {
    document.body.dataset.sathi = "";
    return () => { delete document.body.dataset.sathi; };
  }, []);
  const fab = useDraggable();
  // where Sathi's eyes look comes from what the chat is doing (lib/sathiGaze.ts)
  const [typing, setTyping] = useState(false);
  const [fabAttentive, setFabAttentive] = useState(false);
  const [blinks, setBlinks] = useState(0);
  // Sathi's world inside the open chat (Prompt 18): the engine lives outside React state
  const world = useRef<World | null>(null);
  const bandRef = useRef<HTMLDivElement>(null);
  const scrollRef = useRef<HTMLDivElement>(null);
  const { paused: motionPaused } = usePauseMotion();
  const [keyboard, setKeyboard] = useState(false);
  // a short hello next to the button: soon after arriving, then every 2 minutes while the chat stays
  // closed; each shows for 6 s. Opening the chat stops it; closing it starts the 2-minute wait again.
  const [fabSize, setFabSize] = useState(56);
  useEffect(() => {
    const sync = () => setFabSize(fabPx());
    sync();
    window.addEventListener("resize", sync);
    return () => window.removeEventListener("resize", sync);
  }, []);
  const [greet, setGreet] = useState(false);
  const greetedOnce = useRef(false);
  useEffect(() => {
    if (open) { setGreet(false); return; }
    const timers: number[] = [];
    const cycle = (wait: number) => {
      timers.push(window.setTimeout(() => {
        setGreet(true);
        greetedOnce.current = true;
        timers.push(window.setTimeout(() => setGreet(false), GREET_SHOW_MS));
        cycle(GREET_EVERY_MS);
      }, wait));
    };
    cycle(greetedOnce.current ? GREET_EVERY_MS : GREET_FIRST_MS);
    return () => timers.forEach(clearTimeout);
  }, [open]);
  // the greeting never sits over what the user is reading: scrolling puts it away
  useEffect(() => {
    if (!greet) return;
    const hide = () => setGreet(false);
    window.addEventListener("scroll", hide, { passive: true, once: true });
    return () => window.removeEventListener("scroll", hide);
  }, [greet]);
  const dialogRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const endRef = useRef<HTMLDivElement>(null);
  const nextId = useRef(1);
  const addText = useCallback((text: string) => setInput((v) => (v ? `${v} ${text}` : text)), []);
  const speech = useSpeechInput(locale === "bn" ? "bn-BD" : "en-US", addText);
  // server speech to text (Whisper large-v3 via NVIDIA): hold to talk; the text lands in the box to read and edit
  const [serverVoice, setServerVoice] = useState(false);
  const [recording, setRecording] = useState(false);
  const [transcribing, setTranscribing] = useState(false);
  const [voiceNote, setVoiceNote] = useState<"voiceFallback" | "micBlocked" | null>(null);
  const [showNotice, setShowNotice] = useState(false);
  const rec = useRef<Recording | null>(null);
  const [banglish, setBanglish] = useState(false);
  useEffect(() => { api.health().then((h) => { setServerVoice(!!h.voice); setBanglish(!!h.features?.banglish); }).catch(() => {}); }, []);
  useEffect(() => () => rec.current?.cancel(), []);

  const startTalk = useCallback(async () => {
    if (rec.current || transcribing) return;
    let seen = false;
    try { seen = localStorage.getItem(VOICE_NOTICE) === "1"; } catch {}
    if (!seen) { setShowNotice(true); return; }
    setVoiceNote(null);
    try {
      rec.current = await startWavRecording(() => { void stopTalk(); }, (r) => world.current?.setLevel(r));
      setRecording(true);
    } catch {
      setVoiceNote("micBlocked");
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- stopTalk is stable for this purpose
  }, [transcribing]);

  const stopTalk = useCallback(async () => {
    const r = rec.current;
    if (!r) return;
    rec.current = null;
    setRecording(false);
    setTranscribing(true);
    try {
      const { text } = await api.transcribe(pid, await r.stop(), locale);
      if (text) addText(text);
      inputRef.current?.focus();
    } catch (e) {
      // not configured or not working: the phone's own recognition takes over from the next press
      if (e instanceof ApiError && (e.status === 503 || e.status === 415)) setServerVoice(false);
      setVoiceNote("voiceFallback");
    } finally {
      setTranscribing(false);
    }
  }, [pid, locale, addText]);

  // the sheet is about the screen you are on; close it when you move
  useEffect(() => { setOpen(false); }, [pathname]);

  useEffect(() => {
    if (!open) return;
    if (pid !== null) api.nextStep(pid, locale).then((s) => setCode(s.code)).catch(() => {});
    inputRef.current?.focus();
    const fab = fabRef.current;
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      document.body.style.overflow = prevOverflow;
      fab?.focus(); // focus returns to the button that opened the sheet
    };
  }, [open, pid, locale]);

  // braces matter: newer browsers return a Promise from scrollIntoView, and an effect may only return a cleanup
  useEffect(() => { endRef.current?.scrollIntoView({ block: "end", behavior: "smooth" }); }, [messages, busy]);

  const send = useCallback(async (question: string) => {
    const q = question.trim();
    if (!q || busy) return;
    setInput("");
    setMessages((m) => [...m, { id: nextId.current++, role: "user", text: q }]);
    world.current?.impulse("send");
    setBusy(true);
    try {
      const reply = await api.askSathi(pid, q, locale);
      setMessages((m) => [...m, { id: nextId.current++, role: "sathi", reply }]);
      setBlinks((b) => b + 1);
      world.current?.impulse("reply");
    } catch {
      setMessages((m) => [...m, { id: nextId.current++, role: "error" }]);
    } finally {
      setBusy(false);
    }
  }, [busy, pid, locale]);

  // keep Tab inside the sheet; Escape closes it
  function onKeyDown(e: React.KeyboardEvent) {
    if (e.key === "Escape") { e.preventDefault(); setOpen(false); return; }
    if (e.key !== "Tab" || !dialogRef.current) return;
    const items = dialogRef.current.querySelectorAll<HTMLElement>("a[href], button:not([disabled]), textarea, input, [tabindex='0']");
    if (!items.length) return;
    const first = items[0], last = items[items.length - 1];
    if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
  }

  const chips = t.raw(`chips.${chipSet(code)}`) as string[];

  // Sathi's body follows what the chat is doing; emergency is absolute (nothing moves)
  const lastReply = [...messages].reverse().find((m) => m.role !== "user");
  const entity: EntityState =
    (lastReply?.role === "sathi" && lastReply.reply.kind === "emergency") || code === "EMERGENCY_ACTIVE" ? "emergency"
    : motionPaused ? "still"
    : recording ? "listening"
    : busy || transcribing ? "thinking"
    : lastReply?.role === "error" ? "error"
    : lastReply?.role === "sathi" && lastReply.reply.kind === "medical_redirect" ? "medical"
    : typing ? "typing" : "idle";
  useEffect(() => { world.current?.setState(entity); }, [entity]);
  useEffect(() => { world.current?.setAttractor(entity === "typing" ? { x: 0, y: -0.9 } : null); }, [entity]);
  // the loop runs only while the chat is open, the tab is visible and motion is allowed
  useEffect(() => {
    const sync = () => world.current?.setRunning(open && document.visibilityState === "visible" && !motionPaused);
    sync();
    document.addEventListener("visibilitychange", sync);
    return () => document.removeEventListener("visibilitychange", sync);
  }, [open, motionPaused]);
  // the presence band: 180/220 px, receding to 72 px as the conversation scrolls, 64 px with the keyboard open
  const layoutBand = useCallback(() => {
    const band = bandRef.current, dialog = dialogRef.current;
    if (!band || !dialog) return;
    const base = window.innerWidth >= 640 ? 220 : 180;
    const h = keyboard ? 64 : Math.max(112, base - (scrollRef.current?.scrollTop ?? 0));
    band.style.height = `${h}px`;
    const b = band.getBoundingClientRect(), d = dialog.getBoundingClientRect();
    world.current?.setBand({ x: b.left - d.left, y: b.top - d.top, w: b.width, h: b.height });
  }, [keyboard]);
  useEffect(() => {
    if (!open) return;
    layoutBand();
    const vv = window.visualViewport;
    const onVV = () => setKeyboard(!!vv && vv.height < window.innerHeight * 0.75);
    vv?.addEventListener("resize", onVV);
    window.addEventListener("resize", layoutBand);
    const onWord = () => world.current?.impulse("word");
    window.addEventListener("sathi:word", onWord);
    return () => { vv?.removeEventListener("resize", onVV); window.removeEventListener("resize", layoutBand); window.removeEventListener("sathi:word", onWord); };
  }, [open, layoutBand]);

  return (
    <>
      {/* stays mounted while the sheet is open, so focus can return to it on close */}
      <button
        ref={fabRef}
        type="button"
        onClick={() => { if (!fab.consumeDrag()) setOpen(true); }}
        {...fab.handlers}
        onMouseEnter={() => { setFabAttentive(true); setBlinks((b) => b + 1); }}
        onMouseLeave={() => setFabAttentive(false)}
        onFocus={() => { setFabAttentive(true); setBlinks((b) => b + 1); }}
        onBlur={() => setFabAttentive(false)}
        aria-haspopup="dialog"
        aria-expanded={open}
        className={cx("no-print press fixed z-30 h-14 w-14 cursor-grab lg:h-[72px] lg:w-[72px] touch-none items-center justify-center rounded-full shadow-soft ring-4 ring-paper active:cursor-grabbing", !fab.pos && "right-4", open ? "hidden" : "flex")}
        style={fab.pos ? { left: fab.pos.x, top: fab.pos.y } : { bottom: "calc(var(--sathi-offset, 20px) + env(safe-area-inset-bottom))" }}
      >
        <SathiMark size={fabSize} gaze={fabAttentive ? gazeFor("attentive") : null} blinkKey={blinks} />
        {greet && <Hand aria-hidden size={22} className="sathi-wave absolute -left-3 -top-2 rounded-full bg-paper-raised p-0.5 text-neel shadow-soft" />}
        <span className="sr-only">{t("open")}</span>
      </button>

      {greet && !open && (
        <div role="status" className="no-print fixed z-30 flex w-[272px] items-start gap-1 rounded-card border border-rule-strong bg-paper-raised py-1 pl-1 shadow-lift"
          style={fab.pos
            ? { left: Math.max(8, Math.min(fab.pos.x + fabSize - 272, window.innerWidth - 280)), ...(fab.pos.y > 180 ? { bottom: window.innerHeight - fab.pos.y + 12 } : { top: fab.pos.y + fabSize + 12 }) }
            : { right: 16, bottom: `calc(var(--sathi-offset, 20px) + env(safe-area-inset-bottom) + ${fabSize + 16}px)` }}>
          {/* three short lines, one after another: a big hello, the question, the offer */}
          <button type="button" onClick={() => setOpen(true)} className="flex min-h-11 flex-1 flex-col items-start gap-0.5 rounded-card px-3 py-2.5 text-left font-display hover:bg-paper-sunk">
            <span className="greet-line text-[28px] font-semibold leading-none text-neel" style={{ animationDelay: "0ms" }}>{t("greet1")}</span>
            <span className="greet-line mt-1 text-[19px] font-semibold leading-snug text-ink" style={{ animationDelay: "550ms" }}>{t("greet2")}</span>
            <span className="greet-line text-[17px] leading-snug text-ink-soft" style={{ animationDelay: "1100ms" }}>{t("greet3")}</span>
          </button>
          <button type="button" onClick={() => setGreet(false)} aria-label={t("greetDismiss")} className="inline-flex h-11 w-11 shrink-0 items-center justify-center rounded-full text-ink-soft hover:text-ink">
            <X aria-hidden size={18} />
          </button>
        </div>
      )}

      {open && (
        <div className="no-print fixed inset-0 z-40 flex items-end justify-end sm:p-4" onKeyDown={onKeyDown}>
          <button type="button" aria-hidden tabIndex={-1} className="absolute inset-0 cursor-default bg-ink/40" onClick={() => setOpen(false)} />
          <div
            ref={dialogRef}
            role="dialog"
            aria-modal="true"
            aria-labelledby="sathi-title"
            className="relative flex h-dvh w-full flex-col overflow-hidden bg-paper text-[18px] sm:h-[min(680px,calc(100dvh-2rem))] sm:w-[440px] sm:rounded-card sm:border sm:border-rule sm:shadow-soft"
            onPointerMove={(e) => { const d = dialogRef.current?.getBoundingClientRect(); if (d) world.current?.pointer(e.clientX - d.left, e.clientY - d.top); }}
            onPointerLeave={() => world.current?.pointerOut()}
            // phones: a swipe becomes a scroll and cancels the pointer, so the finger steers the body through touch
            onTouchMove={(e) => { const t = e.touches[0], d = dialogRef.current?.getBoundingClientRect(); if (t && d) world.current?.pointer(t.clientX - d.left, t.clientY - d.top); }}
            onTouchEnd={() => world.current?.pointerOut()}
            style={{ animation: "assemble 220ms var(--ease-out-quint) both" }}
          >
            <SathiWorld onWorld={(w) => { world.current = w; if (w) { w.setState(entity); layoutBand(); w.setRunning(!motionPaused); } }} />
            <header className="relative z-10 flex shrink-0 items-center gap-3 border-b border-rule bg-paper-raised px-4 py-3">
              <div className="min-w-0 flex-1">
                <h2 id="sathi-title" className="font-bn-display text-[22px] leading-tight text-ink">{t("name")}</h2>
                <p className="text-[14px] text-ink-soft">{t("role")}</p>
              </div>
              <button type="button" onClick={() => setOpen(false)} aria-label={t("close")} className="press inline-flex h-12 w-12 items-center justify-center rounded-full border border-rule text-ink-soft hover:text-ink">
                <X aria-hidden size={22} />
              </button>
            </header>

            <div ref={bandRef} aria-hidden className="relative z-10 shrink-0 transition-[height] duration-200" style={{ height: 180 }} />
            <div ref={scrollRef} onScroll={() => { layoutBand(); world.current?.impulse("key"); }} className="relative z-10 min-h-0 flex-1 overflow-y-auto px-4 py-4" aria-live="polite">
              <div className="rounded-card border border-rule bg-paper-raised p-4">
                <p className="text-ink">{t("greeting")}</p>
              </div>
              <div className="mt-3 flex flex-wrap gap-2" role="group" aria-label={t("suggestions")}>
                {chips.map((c) => (
                  <button key={c} type="button" disabled={busy} onClick={() => send(c)} className="press min-h-12 rounded-chip border border-neel/50 bg-neel-tint px-4 py-2 text-left text-base font-medium text-ink hover:border-neel disabled:text-ink-faint">
                    {c}
                  </button>
                ))}
              </div>

              <ol className="mt-5 grid gap-3">
                {messages.map((m) => (
                  <li key={m.id}>
                    {m.role === "user" ? (
                      <p className="ml-auto w-fit max-w-[85%] rounded-card bg-neel px-4 py-2.5 text-on-neel">{m.text}</p>
                    ) : m.role === "error" ? (
                      <p role="alert" className="w-fit max-w-[90%] rounded-card border border-rule bg-paper-raised px-4 py-3 text-ink-soft">{t("error")}</p>
                    ) : (
                      <ReplyCard reply={m.reply} pid={pid} />
                    )}
                  </li>
                ))}
                {busy && (
                  <li className="flex w-fit items-center gap-2 rounded-chip border border-rule bg-paper-raised px-3 py-1.5 text-base text-ink-soft">
                    <Loader2 aria-hidden size={18} className="animate-spin motion-reduce:animate-none" /> {t("thinking")}
                  </li>
                )}
              </ol>
              <div ref={endRef} />
            </div>

            <form
              className="relative z-10 shrink-0 border-t border-rule bg-paper-raised px-3 pt-3 pb-[max(12px,env(safe-area-inset-bottom))]"
              onSubmit={(e) => { e.preventDefault(); send(input); }}
            >
              {speech.note && <p className="mb-2 px-1 text-[15px] text-ink-soft" role="status">{t(speech.note)}</p>}
              {voiceNote && <p className="mb-2 px-1 text-[15px] text-ink-soft" role="status">{t(voiceNote)}</p>}
              {showNotice && (
                <div role="dialog" aria-label={t("voiceNoticeTitle")} className="mb-2 rounded-card border border-neel bg-neel-tint p-3 text-[16px] text-ink">
                  <p>{t("voiceNotice")}</p>
                  <button type="button" className="press mt-2 inline-flex min-h-11 items-center gap-1.5 rounded-card bg-neel px-4 font-semibold text-on-neel"
                    onClick={() => { try { localStorage.setItem(VOICE_NOTICE, "1"); } catch {} setShowNotice(false); }}>
                    <Check aria-hidden size={18} /> {t("voiceNoticeOk")}
                  </button>
                </div>
              )}
              <div className="flex items-end gap-2">
                <label htmlFor="sathi-input" className="sr-only">{t("inputLabel")}</label>
                <textarea
                  id="sathi-input"
                  ref={inputRef}
                  rows={1}
                  value={input}
                  maxLength={500}
                  onChange={(e) => { setInput(e.target.value); world.current?.impulse("key"); }}
                  onFocus={() => setTyping(true)}
                  onBlur={() => setTyping(false)}
                  onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(input); } }}
                  placeholder={t(banglish ? "placeholderBanglish" : "placeholder")}
                  className="block max-h-32 min-h-12 flex-1 resize-none rounded-card border border-rule-strong bg-paper px-3 py-2.5 text-[18px] text-ink"
                />
                {serverVoice ? (
                  <button
                    type="button"
                    onPointerDown={(e) => { e.preventDefault(); void startTalk(); }}
                    onPointerUp={() => void stopTalk()}
                    onPointerLeave={() => void stopTalk()}
                    onPointerCancel={() => void stopTalk()}
                    onKeyDown={(e) => { if ((e.key === " " || e.key === "Enter") && !e.repeat) { e.preventDefault(); void startTalk(); } }}
                    onKeyUp={(e) => { if (e.key === " " || e.key === "Enter") void stopTalk(); }}
                    aria-pressed={recording}
                    aria-label={recording ? t("micRelease") : t("micHold")}
                    disabled={transcribing}
                    className={cx(
                      "press inline-flex h-12 w-12 shrink-0 touch-none select-none items-center justify-center rounded-full border",
                      recording ? "border-red bg-red-tint text-red motion-safe:animate-pulse" : "border-rule-strong text-ink-soft hover:text-ink",
                    )}
                  >
                    {transcribing ? <Loader2 aria-hidden size={22} className="animate-spin motion-reduce:animate-none" /> : <Mic aria-hidden size={22} />}
                  </button>
                ) : (
                  <button
                    type="button"
                    onClick={speech.toggle}
                    aria-pressed={speech.listening}
                    aria-label={speech.listening ? t("micStop") : t("mic")}
                    className={cx(
                      "press inline-flex h-12 w-12 shrink-0 items-center justify-center rounded-full border",
                      speech.listening ? "border-red bg-red-tint text-red motion-safe:animate-pulse" : "border-rule-strong text-ink-soft hover:text-ink",
                    )}
                  >
                    <Mic aria-hidden size={22} />
                  </button>
                )}
                <button type="submit" disabled={!input.trim() || busy} aria-label={t("send")} className="press inline-flex h-12 w-12 shrink-0 items-center justify-center rounded-full bg-neel text-on-neel disabled:opacity-50">
                  <Send aria-hidden size={20} />
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </>
  );
}

function ReplyCard({ reply, pid }: { reply: SathiReply; pid: number | null }) {
  const t = useTranslations("sathi");
  if (reply.kind === "emergency") {
    const call = reply.actions.find((a) => a.tel);
    return (
      <div role="alert" className="rounded-card border-2 border-red bg-red-tint p-4">
        <p className="font-semibold text-red">{reply.text}</p>
        {call && (
          <a href={`tel:${call.tel}`} className="press mt-3 inline-flex min-h-14 w-full items-center justify-center gap-2.5 rounded-card bg-red px-6 text-lg font-semibold text-paper">
            <Phone aria-hidden size={22} /> {call.label}
          </a>
        )}
      </div>
    );
  }
  if (reply.kind === "medical_redirect") {
    return <MedicalRedirect reply={reply} pid={pid} />;
  }
  const action = reply.actions.find((a) => a.route);
  return (
    <div className="max-w-[92%] rounded-card border border-rule bg-paper-raised p-4">
      {reply.kind === "answer" && (
        <p className="mb-1.5 flex items-center gap-1.5 text-[14px] font-medium text-ink-soft">
          <BookOpen aria-hidden size={15} /> {t("fromGuide")}
        </p>
      )}
      <p className="text-ink">{reply.text}</p>
      <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1">
        {action?.route && (
          <Link href={action.route} className="inline-flex min-h-11 items-center font-semibold text-neel underline underline-offset-4">
            {action.label}
          </Link>
        )}
        <ListenButton text={reply.text} />
      </div>
    </div>
  );
}

function MedicalRedirect({ reply, pid }: { reply: SathiReply; pid: number | null }) {
  const t = useTranslations("sathi");
  const action = reply.actions[0];
  const [draft, setDraft] = useState(action?.question_draft ?? "");
  const [state, setState] = useState<"idle" | "sending" | "sent" | "failed">("idle");
  if (pid === null) {
    // no household yet: a pharmacist can only answer once the family has started its list
    return (
      <div className="max-w-[92%] rounded-card border border-amber-line bg-amber-tint p-4">
        <p className="flex items-start gap-2 text-ink">
          <ShieldQuestion aria-hidden size={20} className="mt-1 shrink-0 text-amber" />
          <span>{reply.text}</span>
        </p>
        <ListenButton text={reply.text} />
        <p className="mt-3 text-[15px] text-ink-soft">{t("startToAsk")}</p>
        <Link href="/start" className="press mt-2 inline-flex min-h-12 items-center justify-center gap-2 rounded-card bg-neel px-5 font-semibold text-on-neel">
          {t("startList")}
        </Link>
      </div>
    );
  }
  return (
    <div className="max-w-[92%] rounded-card border border-amber-line bg-amber-tint p-4">
      <p className="flex items-start gap-2 text-ink">
        <ShieldQuestion aria-hidden size={20} className="mt-1 shrink-0 text-amber" />
        <span>{reply.text}</span>
      </p>
      <ListenButton text={reply.text} />
      {state === "sent" ? (
        <p className="mt-3 flex items-start gap-2 font-medium text-ink" role="status">
          <Check aria-hidden size={20} className="mt-1 shrink-0 text-green" />
          <span>{t("sent")} <Link href={`/p/${pid}/questions`} className="text-neel underline underline-offset-4">{t("seeQuestions")}</Link></span>
        </p>
      ) : (
        <form
          className="mt-3 grid gap-2"
          onSubmit={async (e) => {
            e.preventDefault();
            if (draft.trim().length < 2) return;
            setState("sending");
            try {
              await api.askPharmacist(pid, draft.trim());
              setState("sent");
            } catch {
              setState("failed");
            }
          }}
        >
          <label className="text-[15px] text-ink-soft">
            {t("draftLabel")}
            <textarea value={draft} onChange={(e) => setDraft(e.target.value)} rows={2} maxLength={1000} className="mt-1 block w-full resize-y rounded-md border border-rule-strong bg-paper px-3 py-2 text-[17px] text-ink" />
          </label>
          {state === "failed" && <p role="alert" className="text-[15px] text-red">{t("error")}</p>}
          <button type="submit" disabled={state === "sending" || draft.trim().length < 2} className="press inline-flex min-h-12 items-center justify-center gap-2 rounded-card bg-neel px-5 font-semibold text-on-neel disabled:opacity-60">
            <Send aria-hidden size={18} /> {action?.label ?? t("askPharmacist")}
          </button>
        </form>
      )}
    </div>
  );
}

/** "Listen": reads the answer aloud with a Bangla voice; hidden when the phone has none. */
export function ListenButton({ text, className }: { text: string; className?: string }) {
  const t = useTranslations("sathi");
  const locale = useLocale();
  const voice = useVoice(locale === "bn" ? "bn" : "en");
  const [speaking, setSpeaking] = useState(false);
  if (!voice) return null;
  return (
    <button
      type="button"
      onClick={() => {
        const synth = window.speechSynthesis;
        if (speaking) { synth.cancel(); setSpeaking(false); return; }
        const u = new SpeechSynthesisUtterance(text);
        u.voice = voice;
        u.lang = voice.lang;
        u.rate = 0.9;
        u.onend = u.onerror = () => setSpeaking(false);
        u.onboundary = () => window.dispatchEvent(new Event("sathi:word"));
        synth.cancel();
        synth.speak(u);
        setSpeaking(true);
      }}
      aria-pressed={speaking}
      className={cx("inline-flex min-h-11 items-center gap-1.5 font-medium text-ink-soft hover:text-ink", className)}
    >
      <Volume2 aria-hidden size={18} /> {speaking ? t("stopListening") : t("listen")}
    </button>
  );
}
