"use client";

import { Camera, X } from "lucide-react";
import { useTranslations } from "next-intl";
import { useEffect, useRef, useState } from "react";
import { buttonStyles } from "@/components/Chrome";

/** The live picture of the rear (or only) camera. With onShot it has a Capture button; with onFrame it hands over a
 *  frame four times a second (for reading a QR code). The camera is released as soon as this closes. */
export function LiveCamera({ onShot, onFrame, onClose, onDenied }: {
  onShot?: (photo: File) => void;
  onFrame?: (frame: HTMLCanvasElement) => void | Promise<void>;
  onClose: () => void;
  onDenied: () => void;
}) {
  const t = useTranslations("camera");
  const video = useRef<HTMLVideoElement>(null);
  const [ready, setReady] = useState(false);
  const calls = useRef({ onFrame, onDenied });
  useEffect(() => { calls.current = { onFrame, onDenied }; });

  function still(max = Infinity): HTMLCanvasElement | null {
    const v = video.current;
    if (!v?.videoWidth) return null;
    const k = Math.min(1, max / Math.max(v.videoWidth, v.videoHeight));
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(v.videoWidth * k);
    canvas.height = Math.round(v.videoHeight * k);
    canvas.getContext("2d", { willReadFrequently: true })?.drawImage(v, 0, 0, canvas.width, canvas.height);
    return canvas;
  }

  useEffect(() => {
    let stream: MediaStream | undefined;
    let timer: ReturnType<typeof setTimeout>;
    let live = true;
    const tick = async () => {
      const frame = still(800);
      if (frame) await calls.current.onFrame?.(frame);
      if (live) timer = setTimeout(tick, 250);
    };
    (async () => {
      try {
        stream = await navigator.mediaDevices.getUserMedia({
          video: { facingMode: { ideal: "environment" }, width: { ideal: 1920 }, height: { ideal: 1080 } } });
        if (!live || !video.current) { stream.getTracks().forEach((track) => track.stop()); return; }
        video.current.srcObject = stream;
        await video.current.play();
        setReady(true);
        video.current.scrollIntoView({ block: "center" });
        if (calls.current.onFrame) tick();
      } catch {
        if (live) calls.current.onDenied(); // refused, in use by another program, or gone
      }
    })();
    return () => { live = false; clearTimeout(timer); stream?.getTracks().forEach((track) => track.stop()); };
  }, []);

  function capture() {
    still()?.toBlob((blob) => {
      if (blob) onShot?.(new File([blob], `photo-${Date.now()}.jpg`, { type: "image/jpeg" }));
    }, "image/jpeg", 0.92);
  }

  return (
    <div role="group" aria-label={t("live")} className="grid gap-3 rounded-card border border-rule bg-paper-raised p-3">
      <video ref={video} muted playsInline aria-label={t("live")} className="h-[42dvh] w-full rounded-md bg-ink object-contain" />
      <div className="flex flex-wrap gap-3">
        {onShot && (
          <button type="button" disabled={!ready} onClick={capture} className={`${buttonStyles.primary} flex-1`}>
            <Camera aria-hidden size={22} />
            {t("capture")}
          </button>
        )}
        <button type="button" onClick={onClose} className={buttonStyles.secondary}>
          <X aria-hidden size={20} />
          {t("close")}
        </button>
      </div>
    </div>
  );
}
