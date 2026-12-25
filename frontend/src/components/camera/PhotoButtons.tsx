"use client";

import { Camera, Images } from "lucide-react";
import { useTranslations } from "next-intl";
import { useEffect, useRef, useState } from "react";
import { buttonStyles } from "@/components/Chrome";
import { hasCamera, opensNativeCamera } from "@/lib/camera";
import { cx } from "@/lib/format";
import { LiveCamera } from "./LiveCamera";

/** "Take a photo" and "From gallery or files", on every page that takes a photo. A phone opens its own camera; a
 *  computer shows a live picture. Without a camera only the gallery button is offered. */
export function PhotoButtons({ onPhotos, multiple = false, disabled = false }: {
  onPhotos: (photos: File[]) => void; multiple?: boolean; disabled?: boolean;
}) {
  const t = useTranslations("camera");
  const [camera, setCamera] = useState(true);
  const [live, setLive] = useState(false);
  const [denied, setDenied] = useState(false);
  const cameraRef = useRef<HTMLInputElement>(null);
  const galleryRef = useRef<HTMLInputElement>(null);
  useEffect(() => { hasCamera(navigator.mediaDevices).then(setCamera); }, []);

  function picked(e: React.ChangeEvent<HTMLInputElement>) {
    const files = Array.from(e.target.files ?? []);
    e.target.value = ""; // the same photo can be chosen again
    if (files.length) onPhotos(files);
  }

  function takePhoto() {
    setDenied(false);
    if (opensNativeCamera(navigator.userAgent, navigator.maxTouchPoints)) cameraRef.current?.click();
    else setLive(true);
  }

  const button = cx(buttonStyles.secondary, "min-h-[88px] flex-col gap-1.5 py-2.5");
  return (
    <div className="grid gap-3">
      {live && !disabled ? (
        <LiveCamera onShot={(photo) => { setLive(false); onPhotos([photo]); }} onClose={() => setLive(false)}
          onDenied={() => { setLive(false); setDenied(true); }} />
      ) : (
        <div className={cx("grid gap-3", camera && "grid-cols-2")}>
          {camera && (
            <button type="button" disabled={disabled} onClick={takePhoto} className={button}>
              <Camera aria-hidden size={26} />
              {t("take")}
            </button>
          )}
          <button type="button" disabled={disabled} onClick={() => galleryRef.current?.click()} className={button}>
            <Images aria-hidden size={26} />
            {t("gallery")}
          </button>
        </div>
      )}
      {(!camera || denied) && <p role="status" className="text-base text-ink-soft">{t(camera ? "denied" : "none")}</p>}
      <input ref={cameraRef} type="file" accept="image/*" capture="environment" className="sr-only" tabIndex={-1} aria-hidden onChange={picked} />
      <input ref={galleryRef} type="file" accept="image/*" multiple={multiple} className="sr-only" tabIndex={-1} aria-hidden onChange={picked} />
    </div>
  );
}
