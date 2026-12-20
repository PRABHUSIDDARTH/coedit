"use client";
import dynamic from "next/dynamic";
import type { ChartViewProps } from "./chart-view";

/** The same chart, loaded on first use so editors that show none do not pay for the library. */
export const LazyChartView = dynamic<ChartViewProps>(() => import("./chart-view").then((m) => m.ChartView), {
  ssr: false,
  loading: () => <div aria-busy="true" style={{ width: "100%", height: "100%" }} />,
});
