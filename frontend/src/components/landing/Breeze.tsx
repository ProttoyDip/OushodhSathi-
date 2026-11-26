import { ClothWorld } from "@/components/sathi/world/SathiWorld";
import { BREEZE_CONFIG, BREEZE_DARK_CONFIG, CLOTH_CONFIG, DAWN_CONFIG, DAWN_DARK_CONFIG } from "@/components/sathi/world/entity";

const TONES = {
  neel: [BREEZE_CONFIG, BREEZE_DARK_CONFIG],
  dawn: [DAWN_CONFIG, DAWN_DARK_CONFIG],
  dye: [CLOTH_CONFIG, undefined], // the dark dyed band: one colour in both themes
} as const;

/**
 * A slow moving light behind a whole section. The section needs `relative isolate`: the canvas sits at -z-10,
 * above the section's own background and under its content (and the dyed band's stitched hems).
 */
export function Breeze({ tone = "neel" }: { tone?: keyof typeof TONES }) {
  const [config, dark] = TONES[tone];
  return <ClothWorld config={config} darkConfig={dark} className="-z-10" />;
}

/** The breeze behind a page's head only, fading out before the reading column starts. Parent: `relative isolate`. */
export function HeadBreeze({ tone = "neel" }: { tone?: keyof typeof TONES }) {
  return (
    <div aria-hidden className="pointer-events-none absolute inset-x-0 top-0 -z-10 h-[520px] [mask-image:linear-gradient(to_bottom,black_45%,transparent)]">
      <Breeze tone={tone} />
    </div>
  );
}
