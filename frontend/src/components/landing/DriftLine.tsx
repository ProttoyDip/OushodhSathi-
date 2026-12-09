"use client";

import { motion, useTransform } from "motion/react";
import type { ReactNode } from "react";
import { usePointerDepth } from "@/lib/usePointerDepth";

/** A headline line that drifts a few pixels opposite the cursor, for depth. Still everywhere the gate is closed. */
export function DriftLine({ dx, dy, children }: { dx: number; dy: number; children: ReactNode }) {
  const { x, y } = usePointerDepth();
  const tx = useTransform(x, (v) => -v * dx);
  const ty = useTransform(y, (v) => -v * dy);
  return <motion.span className="inline-block" style={{ x: tx, y: ty }}>{children}</motion.span>;
}
