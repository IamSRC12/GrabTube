import { describe, expect, it } from "vitest";
import { parseTime } from "../src/lib/time";

describe("parseTime", () => {
  it("parses plain seconds", () => {
    expect(parseTime("90")).toBe(90);
    expect(parseTime("  7 ")).toBe(7);
  });
  it("parses m:ss and h:mm:ss", () => {
    expect(parseTime("1:30")).toBe(90);
    expect(parseTime("01:02:03")).toBe(3723);
  });
  it("rejects empty and garbage", () => {
    expect(parseTime("")).toBeNull();
    expect(parseTime("abc")).toBeNull();
    expect(parseTime("-5")).toBeNull();
    expect(parseTime("1:2:3:4")).toBeNull();
    expect(parseTime("1:xx")).toBeNull();
  });
});
