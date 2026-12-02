import { describe, expect, it } from "vitest";
import { recurringUtc } from "./scheduleTime.js";

describe("recurringUtc", () => {
  process.env.TZ = "Asia/Kolkata"; // UTC+5:30
  it("moves the day back when the UTC time falls on the previous day", () => {
    expect(recurringUtc("02:00", "weekly", [0, 1], 1)).toMatchObject({ hour_utc: 20, minute_utc: 30, days_of_week: [6, 0] });
    expect(recurringUtc("02:00", "monthly", [], 5).day_of_month).toBe(4);
  });
  it("keeps the day when both clocks agree on it", () => {
    expect(recurringUtc("12:00", "weekly", [1], 1).days_of_week).toEqual([1]);
  });
  it("refuses a monthly day that would leave 1-28", () => {
    expect(() => recurringUtc("02:00", "monthly", [], 1)).toThrow();
  });
});
