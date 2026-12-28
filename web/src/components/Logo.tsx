export function Logo({ className = "" }: { className?: string }) {
  return (
    <span className={`inline-flex items-center gap-2.5 align-middle text-[1.55rem] font-[680] leading-none tracking-[-.055em] ${className}`}>
      <svg width="36" height="36" viewBox="0 0 40 40" fill="none" aria-hidden>
        <g transform="rotate(34 20 20)" stroke="currentColor" strokeWidth="2.6">
          <circle cx="20" cy="20" r="17" />
          <ellipse cx="20" cy="20" rx="9.2" ry="17" />
          <path d="M20 3v34"/>
        </g>
      </svg>
      Meridian
    </span>
  );
}
