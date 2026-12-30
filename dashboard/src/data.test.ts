import { expect, test } from "vitest";
import { bounded, changed, Frame, layoutCalls } from "./data";
test("call layout centers parents and handles filtered branches", () => {
  const points = layoutCalls([
    { id: "root" },
    { id: "a", parent_id: "root" },
    { id: "b", parent_id: "root" },
    { id: "c", parent_id: "hidden" },
  ]);
  expect(points.get("root")!.y).toBe(
    (points.get("a")!.y + points.get("b")!.y) / 2,
  );
  expect(points.get("b")!.x).toBeGreaterThan(points.get("root")!.x);
  expect(points.get("c")!.x).toBe(0);
  expect(points.get("c")!.y).toBeGreaterThan(points.get("b")!.y);
});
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
