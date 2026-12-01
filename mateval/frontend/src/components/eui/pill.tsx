/**
 * 胶囊标签与等级徽标。
 * .pill 语义类来自 mev.css（照平台 components/eai/pill.tsx 展开）。
 */
import type { ReactNode } from "react";

import { gradeLabel, gradeTone, type PillTone } from "@/lib/format";

const TONE_CLASS: Record<PillTone, string> = {
  gray: "pill-gray",
  main: "pill-main",
  ok: "pill-ok",
  warn: "pill-warn",
  err: "pill-err",
  info: "pill-info",
};

export function Pill({
  tone = "gray",
  children,
  className,
}: {
  tone?: PillTone;
  children: ReactNode;
  className?: string;
}) {
  return <span className={`pill ${TONE_CLASS[tone]}${className ? ` ${className}` : ""}`}>{children}</span>;
}

/** 等级徽标：A ok / B main / C warn / D err / 受限 gray。 */
export function GradeBadge({ grade, className }: { grade: string | null | undefined; className?: string }) {
  return (
    <Pill tone={gradeTone(grade)} className={className}>
      {gradeLabel(grade)}
    </Pill>
  );
}
