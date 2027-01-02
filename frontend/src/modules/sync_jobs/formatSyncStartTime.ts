/** Format a sync start timestamp in the service's operating timezone. */
export function formatSyncStartTime(value?: string | number | null): string {
  if (value === undefined || value === null || value === "") return "time unavailable";
  const date = new Date(typeof value === "number" ? value * 1000 : value);
  if (Number.isNaN(date.getTime())) return "time unavailable";
  return `${date.toLocaleString(undefined, {
    year: "numeric",
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    timeZone: "Asia/Kolkata",
  })} IST`;
}
