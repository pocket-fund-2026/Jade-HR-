import assert from "node:assert/strict";
import test from "node:test";

import { cycleBounds, inCycle, todayIst, withSelected } from "./queueFilters.js";

const at = (iso) => new Date(`${iso}T12:00:00+05:30`);

test("today is the date in India, not UTC", () => {
  assert.equal(todayIst(new Date("2026-12-22T19:00:00Z")), "2026-12-23");
});

test("the 22nd is still the old cycle, the 23rd starts the next", () => {
  assert.deepEqual(cycleBounds("open", at("2026-12-22")), { start: "2026-11-23", end: "2026-12-22" });
  assert.deepEqual(cycleBounds("closed", at("2026-12-22")), { start: "2026-10-23", end: "2026-11-22" });
  assert.deepEqual(cycleBounds("open", at("2026-12-23")), { start: "2026-12-23", end: "2027-01-22" });
  assert.deepEqual(cycleBounds("closed", at("2026-12-23")), { start: "2026-11-23", end: "2026-12-22" });
  assert.equal(cycleBounds("all", at("2026-12-23")), null);
});

test("December to January rollover", () => {
  assert.deepEqual(cycleBounds("open", at("2027-01-05")), { start: "2026-12-23", end: "2027-01-22" });
  assert.deepEqual(cycleBounds("closed", at("2027-01-05")), { start: "2026-11-23", end: "2026-12-22" });
  assert.deepEqual(cycleBounds("closed", at("2027-01-23")), { start: "2026-12-23", end: "2027-01-22" });
});

test("a request counts when its dates overlap the cycle", () => {
  const now = at("2026-12-25"); // closed: 23 Nov to 22 Dec
  assert.equal(inCycle("2026-11-20", "2026-11-23", "closed", now), true);
  assert.equal(inCycle("2026-12-22", "2026-12-24", "closed", now), true);
  assert.equal(inCycle("2026-12-22", "2026-12-24", "open", now), true);
  assert.equal(inCycle("2026-11-01", "2027-02-01", "closed", now), true);
  assert.equal(inCycle("2026-11-20", "2026-11-22", "closed", now), false);
  assert.equal(inCycle("2026-12-23", undefined, "closed", now), false);
  assert.equal(inCycle("2020-01-01", "2020-01-01", "all", now), true);
});

test("a chosen value that is not in the rows stays in the list", () => {
  assert.deepEqual(withSelected(["B", "C"], "A"), ["A", "B", "C"]);
  assert.deepEqual(withSelected(["B"], "B"), ["B"]);
  assert.deepEqual(withSelected(["B"], "all"), ["B"]);
});
