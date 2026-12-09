export function QtyDeltaBadge({
  current,
  calculated,
  inline = false,
}: {
  current: number;
  calculated: number;
  inline?: boolean;
}) {
  const delta = current - calculated;
  if (delta === 0) {
    if (inline) return null;
    return (
      <span
        aria-hidden="true"
        className="mt-0.5 inline-flex h-3.5 select-none items-center whitespace-nowrap text-[10px] leading-none invisible"
      >
        &nbsp;
      </span>
    );
  }
  const sign = delta > 0 ? "+" : "";
  const colorClass =
    delta > 0
      ? "bg-emerald-50 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300"
      : "bg-amber-50 text-amber-700 dark:bg-amber-950/60 dark:text-amber-300";
  return (
    <span
      className={`${
        inline ? "" : "mt-0.5 "
      }inline-flex h-3.5 items-center whitespace-nowrap rounded px-1.5 text-[10px] font-semibold leading-none ${colorClass}`}
      title={`Recommended: ${calculated} (${sign}${delta})`}
    >
      {sign}
      {delta} (was {calculated})
    </span>
  );
}
