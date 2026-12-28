import { Check, Files, Mail, Newspaper, Radio, SlidersHorizontal } from "lucide-react";

export const stages = [
  {label:"Scan", icon:Radio},
  {label:"Sources", icon:Files},
  {label:"Generate", icon:SlidersHorizontal},
  {label:"Article", icon:Newspaper},
  {label:"Pitch", icon:Mail},
];

export function Stepper({active, available, complete, go}: {
  active:number; available:boolean[]; complete:boolean[]; go:(index:number)=>void;
}) {
  return (
    <nav aria-label="Story workflow" className="lg:sticky lg:top-28">
      <h1 className="mb-5 text-2xl font-semibold tracking-[-.045em] lg:mb-8">News Studio</h1>
      <ol className="grid grid-cols-5 gap-1 lg:grid-cols-1 lg:gap-2">
        {stages.map(({label,icon:Icon}, i) => (
          <li key={label}>
            <button onClick={() => go(i)} disabled={!available[i]} aria-current={i===active ? "step" : undefined}
              className="flex w-full flex-col items-center gap-2 rounded-xl border border-transparent py-3 text-[11px] font-medium text-muted transition enabled:hover:bg-raised disabled:cursor-default disabled:opacity-55 aria-[current=step]:border-brand-500/25 aria-[current=step]:bg-brand-500/10 aria-[current=step]:text-accent sm:text-sm lg:flex-row lg:gap-3 lg:px-4 lg:py-4">
              <Icon size={18} aria-hidden />{label}
              {complete[i] && <Check size={16} className="ml-auto hidden text-emerald-500 lg:block" aria-label="Complete" />}
            </button>
          </li>
        ))}
      </ol>
    </nav>
  );
}
