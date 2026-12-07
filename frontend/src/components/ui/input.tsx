import type { InputHTMLAttributes } from "react";
import { cn } from "../../lib/utils";

export function Input({ className, ...props }: InputHTMLAttributes<HTMLInputElement>) {
  return (
    <input
      className={cn(
        "h-11 w-full rounded-xl border border-stone-300 bg-white px-3.5 text-sm text-slate-900 outline-none placeholder:text-stone-400 focus:border-violet-500 focus:ring-4 focus:ring-violet-500/10",
        className,
      )}
      {...props}
    />
  );
}
