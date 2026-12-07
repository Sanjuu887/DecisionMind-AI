import type { HTMLAttributes } from "react";
import { cn } from "../../lib/utils";

export function Card({ className, ...props }: HTMLAttributes<HTMLDivElement>) {
  return (
    <div
      className={cn(
        "rounded-2xl border border-stone-200/90 bg-white shadow-[0_8px_28px_-28px_rgba(27,35,49,0.35)]",
        className,
      )}
      {...props}
    />
  );
}
