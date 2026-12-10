// The Strata mark and wordmark, drawn inline so they stay crisp at any size.
export function Mark({ size = 32, tile = true, tileColor = "#0E1116" }: { size?: number; tile?: boolean; tileColor?: string }) {
  return (
    <svg width={size} height={size} viewBox="0 0 120 120" aria-hidden="true" focusable="false">
      {tile && <rect width="120" height="120" rx="30" fill={tileColor} />}
      <path d="M20 22 V54 A40 40 0 0 0 100 54 V22" fill="none" stroke="#2BEA9A" strokeWidth="13" strokeLinecap="round" />
      <path d="M38 22 V54 A22 22 0 0 0 82 54 V22" fill="none" stroke="#FFFFFF" strokeWidth="13" strokeLinecap="round" />
      <rect x="49.5" y="15.5" width="21" height="49" rx="10.5" fill="#2BEA9A" />
    </svg>
  );
}

export function Wordmark() {
  return (
    <span className="wordmark" aria-label="Syncline">
      syncl<span className="i">ı<span className="dot" /></span>ne
    </span>
  );
}
