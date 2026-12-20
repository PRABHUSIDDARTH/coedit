import { AxisBottom, AxisLeft } from "@visx/axis";
import { Group } from "@visx/group";
import { scaleBand, scaleLinear } from "@visx/scale";
import { Area, Bar, LinePath, Pie } from "@visx/shape";
import { CHART_COLORS, chartLabel, type ChartSpec } from "@/lib/chart";

export interface ChartColors { text: string; muted: string; grid: string }
export interface ChartViewProps { spec: ChartSpec; width: number; height: number; colors: ChartColors }

const fit = (n: number) => Math.max(40, Math.round(Number.isFinite(n) ? n : 40));
const color = (i: number) => CHART_COLORS[i % CHART_COLORS.length];
const compact = new Intl.NumberFormat("en", { notation: "compact", maximumFractionDigits: 1 });
const clip = (s: string, n: number) => (s.length > n ? `${s.slice(0, n - 1)}…` : s);

/** A chart as SVG at an exact pixel size: no animation, no tooltip, no measuring, so it looks the same in the editor, a thumbnail, Present and a server render. */
export function ChartView({ spec, width, height, colors }: ChartViewProps) {
  const w = fit(width), h = fit(height);
  const { categories, series } = spec.data;
  const label = chartLabel(spec);
  const fs = Math.max(10, Math.min(16, h / 22));
  const slices = series[0] ? series[0].values.map((v) => (v !== null && v > 0 ? v : 0)) : [];
  const empty = categories.length === 0 || series.length === 0 || (spec.kind === "pie" && slices.every((v) => v === 0));
  const frame = (children: React.ReactNode) => (
    <svg width={w} height={h} viewBox={`0 0 ${w} ${h}`} role="img" aria-label={label} style={{ display: "block", overflow: "hidden" }}>
      {spec.title && <text x={w / 2} y={fs + 6} textAnchor="middle" fill={colors.text} fontSize={Math.max(12, Math.min(22, h / 14))} fontWeight={600}>{clip(spec.title, 100)}</text>}
      {children}
    </svg>
  );
  if (empty) return frame(<text x={w / 2} y={h / 2} textAnchor="middle" fill={colors.muted} fontSize={Math.max(12, Math.min(20, h / 12))}>No data</text>);

  const legendItems = spec.kind === "pie" ? categories : series.map((s) => s.name);
  const legendH = spec.legend ? fs + 12 : 0;
  const top = spec.title ? fs * 2.4 + 6 : 10;
  const legend = spec.legend && (
    <g transform={`translate(8, ${h - legendH + 4})`} fontSize={fs} fill={colors.text}>
      {(() => {
        let x = 0; const out: React.ReactNode[] = [];
        legendItems.forEach((name, i) => {
          const text = clip(name, 16); const wItem = fs + 6 + text.length * fs * 0.6 + 14;
          if (x + wItem > w - 8) return;
          out.push(<g key={i} transform={`translate(${x}, 0)`}><rect width={fs} height={fs} rx={2} fill={color(i)} /><text x={fs + 5} y={fs - 2} fill={colors.text}>{text}</text></g>);
          x += wItem;
        });
        return out;
      })()}
    </g>
  );

  if (spec.kind === "pie") {
    const pie = categories.map((name, i) => ({ name, value: slices[i] ?? 0 })).filter((d) => d.value > 0);
    const cx = w / 2, cy = top + (h - top - legendH) / 2, r = Math.max(10, Math.min(w - 24, h - top - legendH - 8) / 2);
    return frame(<>
      <Group left={cx} top={cy}>
        <Pie data={pie} pieValue={(d) => d.value} outerRadius={r} padAngle={0.01} pieSort={null}>
          {(p) => p.arcs.map((arc, i) => <path key={arc.data.name + i} data-chart-shape="slice" d={p.path(arc) ?? ""} fill={color(categories.indexOf(arc.data.name))} />)}
        </Pie>
      </Group>
      {legend}
    </>);
  }

  // Cartesian kinds: stacks (if asked), then the value domain.
  const n = categories.length;
  const base: number[] = Array(n).fill(0); // running positive stack
  const neg: number[] = Array(n).fill(0);
  const cells = series.map((s) => s.values.map((v, i) => {
    const val = v ?? 0;
    if (!spec.stacked || spec.kind === "line") return { v, y0: 0, y1: val };
    if (val >= 0) { const y0 = base[i]; base[i] += val; return { v, y0, y1: base[i] }; }
    const y0 = neg[i]; neg[i] += val; return { v, y0, y1: neg[i] };
  }));
  const all = cells.flat().flatMap((c) => [c.y0, c.y1]);
  const lo = Math.min(0, ...all), hi = Math.max(0, ...all);
  const left = 8 + fs * 3.6, bottom = 24 + legendH, right = 12;
  const iw = Math.max(10, w - left - right), ih = Math.max(10, h - top - bottom);
  const y = scaleLinear<number>({ domain: [lo, hi === lo ? lo + 1 : hi], range: [ih, 0], nice: true });
  const x = scaleBand<string>({ domain: categories.map((_, i) => String(i)), range: [0, iw], padding: 0.2 });
  const widest = Math.min(12, Math.max(1, ...categories.map((c) => c.length))) * fs * 0.6 + 8; // px a label needs, with a gap
  const step = Math.max(1, Math.ceil(n / Math.max(1, Math.floor(iw / widest))));
  const xAt = (i: number) => (x(String(i)) ?? 0) + x.bandwidth() / 2;
  const grouped = spec.kind === "bar" && !spec.stacked;
  const slot = grouped ? x.bandwidth() / series.length : x.bandwidth();

  return frame(<>
    <Group left={left} top={top}>
      {y.ticks(5).map((t) => <line key={t} x1={0} x2={iw} y1={y(t)} y2={y(t)} stroke={colors.grid} strokeDasharray="3 3" />)}
      {spec.kind === "bar" && cells.map((col, j) => col.map((c, i) => {
        if (c.v === null) return null;
        const yy = Math.min(y(c.y0), y(c.y1)), hh = Math.abs(y(c.y0) - y(c.y1));
        return <Bar key={`${j}-${i}`} data-chart-shape="bar" x={(x(String(i)) ?? 0) + (grouped ? j * slot : 0)} y={yy} width={Math.max(1, slot)} height={hh} fill={color(j)} />;
      }))}
      {spec.kind === "line" && cells.map((col, j) => (
        <LinePath key={j} data-chart-shape="line" data={col.map((c, i) => ({ i, v: c.v }))} defined={(d) => d.v !== null} x={(d) => xAt(d.i)} y={(d) => y(d.v ?? 0)} stroke={color(j)} strokeWidth={2} fill="none" />
      ))}
      {spec.kind === "area" && cells.map((col, j) => (
        <Area key={j} data-chart-shape="area" data={col.map((c, i) => ({ i, ...c }))} defined={(d) => d.v !== null} x={(d) => xAt(d.i)} y0={(d) => y(d.y0)} y1={(d) => y(d.y1)} fill={color(j)} fillOpacity={0.6} stroke={color(j)} strokeWidth={2} />
      )).reverse()}
      <AxisLeft scale={y} numTicks={5} stroke={colors.muted} tickStroke={colors.muted} tickFormat={(v) => compact.format(Number(v))} tickLabelProps={() => ({ fill: colors.text, fontSize: fs, textAnchor: "end", dx: -2, dy: 3 })} />
      <AxisBottom top={ih} scale={x} stroke={colors.muted} tickStroke={colors.muted} tickValues={categories.map((_, i) => String(i)).filter((_, i) => i % step === 0)}
        tickFormat={(k) => clip(categories[Number(k)] ?? "", 12)} tickLabelProps={() => ({ fill: colors.text, fontSize: fs, textAnchor: "middle", dy: 2 })} />
    </Group>
    {legend}
  </>);
}
