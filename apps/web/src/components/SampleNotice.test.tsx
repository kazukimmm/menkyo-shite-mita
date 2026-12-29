import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import demo from "../../../../data/fixtures/demo/home-station_SAMPLE.json";
import type { RehearsalResponse } from "../api/client";
import { DataNotes } from "./DataNotes";
import { SampleNotice } from "./SampleNotice";

afterEach(cleanup);

describe("SampleNotice", () => {
  it("デモ用の結果（サンプル）では「サンプルデータで表示中」、くわしい欄に偽物の部品を出す", () => {
    const response = demo.response as unknown as RehearsalResponse;
    render(<SampleNotice assumptions={response.assumptions} />);
    expect(screen.getByRole("status").textContent).toContain("サンプルデータで表示中");
    render(<DataNotes assumptions={response.assumptions} />);
    expect(screen.getByText(/偽物の部品/).textContent).toContain("routing=fake");
  });

  it("本物だけの結果では何も出さない", () => {
    const response = demo.response as unknown as RehearsalResponse;
    const real = { ...response.assumptions, notice: null, uses_sample_data: false, fake_components: [] };
    const { container } = render(<SampleNotice assumptions={real} />);
    expect(container.textContent).toBe("");
  });
});
