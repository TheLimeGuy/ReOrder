/**
 * Parses a date string in `DD/MM/YYYY` or `YYYY-MM-DD` format into a local `Date`.
 * Returns `null` for empty, missing, or invalid/out-of-range dates.
 */
export function parseDate(dateStr: string): Date | null {
  if (!dateStr) return null;
  const trimmed = dateStr.trim();
  if (!trimmed) return null;

  let year: number;
  let month: number;
  let day: number;

  const dmy = /^(\d{1,2})\/(\d{1,2})\/(\d{4})$/.exec(trimmed);
  if (dmy) {
    day = Number(dmy[1]);
    month = Number(dmy[2]);
    year = Number(dmy[3]);
  } else {
    const ymd = /^(\d{4})-(\d{1,2})-(\d{1,2})$/.exec(trimmed);
    if (!ymd) return null;
    year = Number(ymd[1]);
    month = Number(ymd[2]);
    day = Number(ymd[3]);
  }

  const parsed = new Date(year, month - 1, day);
  if (
    parsed.getFullYear() !== year ||
    parsed.getMonth() !== month - 1 ||
    parsed.getDate() !== day
  ) {
    return null;
  }

  return parsed;
}
