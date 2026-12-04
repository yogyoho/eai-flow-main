import { afterEach, describe, expect, it } from "@rstest/core";
import { cleanup, render, screen } from "@testing-library/react";

import { CaseStudySection } from "@/components/landing/sections/case-study-section";

afterEach(cleanup);

describe("CaseStudySection", () => {
  // EAI-CUSTOM: upstream asserts semantic <img loading=lazy> discipline for the
  // case-study covers; EAI renders those covers as decorative CSS
  // background-image cards (not content images), so this asserts the EAI
  // reality instead: all case-study cards render with non-empty titles.
  it("renders all case-study cards with titles", () => {
    render(<CaseStudySection />);

    const headings = screen.getAllByRole("heading");
    expect(headings.length).toBeGreaterThanOrEqual(6);
    for (const heading of headings) {
      expect(heading.textContent?.trim().length).toBeGreaterThan(0);
    }
  });

  it("sets canonical anchor id, numbered index, links to /showcase threads, and supports zh-CN copy", () => {
    const { container, rerender } = render(<CaseStudySection locale="en-US" />);

    const section = container.querySelector("section#case-studies");
    expect(section).not.toBeNull();
    expect(screen.getAllByText("01").length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText("Inspect replay")).toHaveLength(6);

    const links = screen.getAllByRole("link");
    expect(links).toHaveLength(6);
    for (const link of links) {
      expect(link.getAttribute("href")).toMatch(/^\/showcase\/[0-9a-f-]+$/);
    }

    rerender(<CaseStudySection locale="zh-CN" />);
    expect(screen.getByRole("heading", { level: 2 }).textContent).toBe(
      "实战案例",
    );
    expect(screen.getAllByText("查看回放")).toHaveLength(6);
  });
});
