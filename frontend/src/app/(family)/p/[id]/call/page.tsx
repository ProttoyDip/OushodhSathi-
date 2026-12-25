"use client";

import { Play, Settings } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useTranslations } from "next-intl";
import { useState } from "react";
import { CallSimulator } from "@/components/calls/CallSimulator";
import { WhatsAppSimulator } from "@/components/calls/WhatsAppSimulator";
import { buttonStyles, FamilyHeader, familyWidth } from "@/components/Chrome";
import { ErrorState, Skeleton } from "@/components/States";
import { api } from "@/lib/api";
import { reveal } from "@/lib/reveal";
import { useApi } from "@/lib/useApi";

/** Try the daily check-in call in the browser (the simulator: no phone number, nothing dials). */
export default function CallPage() {
  const { id } = useParams<{ id: string }>();
  const pid = Number(id);
  const t = useTranslations("calls");
  const settings = useApi(() => api.callSettings(pid), [pid]);
  const tc = useTranslations("common");
  const health = useApi(() => api.health(), []);
  const [playing, setPlaying] = useState(false);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  // the demo site only: one press turns the simulated call on for the invented household and rings it
  const canPlay = health.data?.demo_mode === true && settings.data?.provider === "simulator" && settings.data.approved_slots.length > 0;

  async function play() {
    setBusy(true);
    setFailed(false);
    try {
      const s = await api.saveCallSettings(pid, { local_time: "20:00", consent: true, consent_by: "demo", channel: "call" });
      setPlaying(true);
      settings.setData(s);
    } catch {
      setFailed(true);
    } finally {
      setBusy(false);
    }
  }
  const wa = settings.data?.channel === "whatsapp";

  return (
    <>
      <FamilyHeader back={`/p/${pid}`} />
      <main className={`mx-auto w-full px-4 pb-16 pt-4 lg:pt-8 ${familyWidth}`}>
        <h1 {...reveal(0)} className="font-bn-display text-[32px] leading-[1.2] lg:text-[40px]">{t(wa ? "titleWhatsapp" : "title")}</h1>
        <p className="mt-2 max-w-[60ch] text-ink-soft">{t(wa ? "introWhatsapp" : "intro")}</p>
        <div className="mt-6">
          {settings.error ? (
            <ErrorState error={settings.error} onRetry={settings.reload} />
          ) : !settings.data ? (
            <Skeleton />
          ) : !settings.data.active ? (
            <div className="grid max-w-[480px] gap-4 rounded-card border border-rule bg-paper-raised p-5">
              <p className="text-ink">{t("off")}</p>
              {canPlay && (
                <>
                  <button type="button" disabled={busy} onClick={play} className={buttonStyles.primary}>
                    <Play aria-hidden size={22} /> {t("play")}
                  </button>
                  <p className="text-base text-ink-soft">{t("playHint")}</p>
                  {failed && <p role="alert" className="text-red">{tc("errorGeneric")}</p>}
                </>
              )}
              <Link href={`/p/${pid}/settings#calls`} className={canPlay ? buttonStyles.secondary : buttonStyles.primary}>
                <Settings aria-hidden size={20} /> {t("turnOn")}
              </Link>
            </div>
          ) : settings.data.approved_slots.length === 0 ? (
            <p className="rounded-card border border-rule bg-paper p-4 text-ink-soft">{t("noTimes")}</p>
          ) : (
            settings.data.channel === "whatsapp" ? <WhatsAppSimulator pid={pid} /> : <CallSimulator pid={pid} autoRing={playing} />
          )}
        </div>
      </main>
    </>
  );
}
