"use client";

import { Check } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useTranslations } from "next-intl";
import { useEffect, useState } from "react";
import { AccountPage, Card, Field, field, Note, Tick, useMe } from "@/components/account/AccountUi";
import { buttonStyles } from "@/components/Chrome";
import { api, ApiError } from "@/lib/api";
import { cx } from "@/lib/format";

const CONDITIONS = ["hypertension", "type 2 diabetes"] as const;

/** Name the family, add the first patient (the /start fields), accept the privacy notice. The creator is owner. */
export default function NewFamilyPage() {
  const t = useTranslations("account");
  const ts = useTranslations("start");
  const tc = useTranslations("common");
  const tp = useTranslations("passport.conditions");
  const router = useRouter();
  const me = useMe();
  const [family, setFamily] = useState("");
  const [nameBn, setNameBn] = useState("");
  const [nameEn, setNameEn] = useState("");
  const [age, setAge] = useState("");
  const [district, setDistrict] = useState("");
  const [conditions, setConditions] = useState<string[]>([]);
  const [consent, setConsent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  useEffect(() => {
    if (me === null) router.replace("/login?next=/family/new");
  }, [me, router]);

  const name = nameEn.trim() || nameBn.trim();
  const ageNum = Number(age);
  const ageOk = Number.isInteger(ageNum) && ageNum >= 18 && ageNum <= 120;
  const ready = !!family.trim() && !!name && ageOk && consent;

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!ready) return;
    setBusy(true);
    setError(undefined);
    try {
      const r = await api.account.createFamily({
        name: family.trim(), consent: true,
        patient: { name, name_bn: nameBn.trim() || null, age: ageNum, district: district.trim() || null, conditions },
      });
      router.push(`/p/${r.patient.id}`);
    } catch (err) {
      setBusy(false);
      setError(err instanceof ApiError && err.status === 429 ? tc("errorTooMany") : tc("errorGeneric"));
    }
  }

  if (!me) return null;
  return (
    <AccountPage title={t("newFamilyTitle")} intro={t("newFamilyIntro")}>
      <Card as="form" onSubmit={submit}>
        <Field label={t("familyName")} required maxLength={80} placeholder={t("familyNamePlaceholder")}
          value={family} onChange={(e) => setFamily(e.target.value)} />
        <h2 className="border-t border-rule pt-4 text-lg font-semibold text-ink">{t("patientSection")}</h2>
        <Field label={ts("nameBn")} lang="bn" maxLength={80} placeholder={ts("nameBnPlaceholder")} autoComplete="off"
          value={nameBn} onChange={(e) => setNameBn(e.target.value)} />
        <Field label={ts("nameEn")} lang="en" maxLength={80} placeholder={ts("nameEnPlaceholder")} autoComplete="off"
          value={nameEn} onChange={(e) => setNameEn(e.target.value)} />
        <p className="-mt-2 text-[15px] text-ink-faint">{ts("nameHint")}</p>
        <div className="grid gap-4 sm:grid-cols-[minmax(0,140px)_minmax(0,1fr)]">
          <label className="text-base text-ink-soft">
            {ts("age")}
            <input required type="number" inputMode="numeric" min={18} max={120} value={age}
              onChange={(e) => setAge(e.target.value)} className={cx(field, "tabular")}
              aria-invalid={age !== "" && !ageOk} aria-describedby={age !== "" && !ageOk ? "age-range" : undefined} />
            {age !== "" && !ageOk && <span id="age-range" role="alert" className="mt-1 block text-[15px] text-red">{ts("ageRange")}</span>}
          </label>
          <Field label={ts("district")} maxLength={60} placeholder={ts("districtPlaceholder")} autoComplete="address-level2"
            value={district} onChange={(e) => setDistrict(e.target.value)} />
        </div>
        <div role="group" aria-labelledby="conditions-label">
          <p id="conditions-label" className="text-base text-ink-soft">{ts("conditions")}</p>
          <div className="mt-1.5 flex flex-wrap gap-2">
            {CONDITIONS.map((c) => {
              const on = conditions.includes(c);
              return (
                <button key={c} type="button" aria-pressed={on}
                  onClick={() => setConditions((cs) => on ? cs.filter((x) => x !== c) : [...cs, c])}
                  className={cx("press inline-flex min-h-12 items-center gap-2 rounded-chip border px-4 text-base font-medium",
                    on ? "border-neel bg-neel-tint text-neel" : "border-rule-strong text-ink-soft")}>
                  {on && <Check aria-hidden size={17} />} {tp(c)}
                </button>
              );
            })}
          </div>
        </div>
        <div className="border-t border-rule pt-4">
          <Tick checked={consent} onChange={setConsent} required>
            {ts.rich("consent", {
              privacy: (c) => <Link href="/privacy" target="_blank" className="font-semibold text-neel underline underline-offset-4">{c}</Link>,
              terms: (c) => <Link href="/terms" target="_blank" className="font-semibold text-neel underline underline-offset-4">{c}</Link>,
            })}
          </Tick>
        </div>
        {error && <Note tone="error">{error}</Note>}
        <button type="submit" disabled={!ready || busy} className={buttonStyles.primary}>{t("createFamily")}</button>
      </Card>
    </AccountPage>
  );
}
