// Converts a recurring schedule picked in local time to the UTC fields the API takes. East or west of
// UTC the same moment can fall on the previous or next day, so the chosen days move with the time.
export function recurringUtc(time, frequency, days, dayOfMonth, now = new Date()) {
  const [h, m] = time.split(":").map(Number);
  const d = new Date(now);
  d.setHours(h, m, 0, 0);
  const diff = d.getUTCDay() - d.getDay();
  const shift = Math.abs(diff) > 1 ? -Math.sign(diff) : diff; // Saturday <-> Sunday wraps around
  const fields = { hour_utc: d.getUTCHours(), minute_utc: d.getUTCMinutes() };
  if (frequency === "weekly") fields.days_of_week = days.map(day => (day + shift + 7) % 7);
  if (frequency === "monthly") {
    fields.day_of_month = dayOfMonth + shift;
    if (fields.day_of_month < 1 || fields.day_of_month > 28) {
      throw new Error("in your timezone that day and time fall outside days 1-28 in UTC; pick another time or day");
    }
  }
  return fields;
}
