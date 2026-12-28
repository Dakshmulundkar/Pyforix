import { expect, test } from "vitest";
import { bounded, changed, Frame } from "./data";
test("selections stay in range", () => {
  expect(bounded(8, 5)).toBe(5);
  expect(bounded(-3, 20)).toBe(1);
});
test("missing differs from null", () => {
  const frame: Frame = {
    function: "fn",
    line: 1,
    source_id: 1,
    quality: "complete",
    locals: {},
  };
  expect(
    changed(frame, { ...frame, locals: { v: { type: "null" } } }, "v"),
  ).toBe(true);
});
