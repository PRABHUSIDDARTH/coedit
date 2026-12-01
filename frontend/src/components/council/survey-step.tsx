"use client";

import { clampN, STAGE_SEAT_NOTE, SURVEY_LABEL, SURVEY_N_CHOICES } from "@/lib/survey";

export interface SurveyDraft {
  on: boolean;
  n: number;
  seed: string;
}

const field = "h-9 w-full rounded-lg border border-input bg-background px-2 text-sm font-normal";

/** The optional "Founder survey" step of the council form. */
export function SurveyStep({ value, maxN, disabled, onChange }: { value: SurveyDraft; maxN: number; disabled: boolean; onChange: (v: SurveyDraft) => void }) {
  const set = (patch: Partial<SurveyDraft>) => onChange({ ...value, ...patch });
  return (
    <fieldset className="space-y-2 rounded-xl border border-border bg-panel p-3">
      <legend className="px-1 text-sm font-medium text-ink">Founder survey (optional)</legend>
      <label className="flex items-start gap-2 text-sm text-ink">
        <input type="checkbox" checked={value.on} onChange={(e) => set({ on: e.target.checked })} disabled={disabled} className="mt-1" />
        <span>Ask simulated respondents first. The council revises the plan from what they say, writes API and data contracts, then works from the revised plan.</span>
      </label>
      {value.on && (
        <>
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="space-y-1.5 text-sm font-medium text-ink">Respondents (N, up to {maxN.toLocaleString()})
              <input type="number" list="survey-n-choices" min={1} max={maxN} value={value.n} onChange={(e) => set({ n: Number(e.target.value) })} onBlur={() => set({ n: clampN(value.n, maxN) })} disabled={disabled} className={field} />
              <datalist id="survey-n-choices">{SURVEY_N_CHOICES.filter((n) => n <= maxN).map((n) => <option key={n} value={n} />)}</datalist>
            </label>
            <label className="space-y-1.5 text-sm font-medium text-ink">Seed (optional)
              <input inputMode="numeric" value={value.seed} onChange={(e) => set({ seed: e.target.value })} placeholder="picked for you" disabled={disabled} className={field} />
            </label>
          </div>
          <p className="text-xs font-semibold text-warning">{SURVEY_LABEL}</p>
          <p className="text-xs text-ink-3">Respondents are answered by the local model server, one at a time: expect a few seconds each. The extra council steps need a higher token cap than a normal run.</p>
        </>
      )}
    </fieldset>
  );
}

/** Optional: one of your own seats for the three survey stages only. */
export function StageSeatPicker({ value, seatIds, disabled, onChange }: { value: string; seatIds: string[]; disabled: boolean; onChange: (seatId: string) => void }) {
  if (seatIds.length === 0) return null;
  return (
    <div className="space-y-1.5 rounded-xl border border-border bg-panel p-3">
      <label className="block space-y-1.5 text-sm font-medium text-ink">Founder survey: separate seat (optional)
        <select value={value} onChange={(e) => onChange(e.target.value)} disabled={disabled} className={field}>
          <option value="">None: the seat that writes the final does these stages</option>
          {seatIds.map((id) => <option key={id} value={id}>{id}</option>)}
        </select>
      </label>
      <p className="text-xs text-ink-3">{STAGE_SEAT_NOTE}</p>
    </div>
  );
}
