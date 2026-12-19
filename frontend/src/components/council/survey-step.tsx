"use client";

import { clampN, SEAT_N_CHOICES, STAGE_SEAT_NOTE, SURVEY_LABEL, SURVEY_N_CHOICES } from "@/lib/survey";

export interface SurveyDraft {
  on: boolean;
  n: number;
  seed: string;
  /** "" = the local model server; otherwise the id of one of your seats (your own API key). */
  respondentSeat: string;
  capUsd: string;
}

export interface RespondentOption { id: string; label: string }

const field = "h-9 w-full rounded-lg border border-input bg-background px-2 text-sm font-normal";

/** The optional "Founder survey" step of the council form. */
export function SurveyStep({ value, maxN, maxNSeat, localAvailable, seatOptions, estimate, problem, disabled, onChange }: {
  value: SurveyDraft; maxN: number; maxNSeat: number; localAvailable: boolean; seatOptions: RespondentOption[];
  /** The server's estimate for the chosen seat, as text. */
  estimate: string | null; problem: string | null; disabled: boolean; onChange: (v: SurveyDraft) => void;
}) {
  const set = (patch: Partial<SurveyDraft>) => onChange({ ...value, ...patch });
  const seat = value.respondentSeat !== "";
  const limit = seat ? maxNSeat : maxN;
  const choices = (seat ? SEAT_N_CHOICES : SURVEY_N_CHOICES).filter((n) => n <= limit);
  return (
    <fieldset className="space-y-2 rounded-xl border border-border bg-panel p-3">
      <legend className="px-1 text-sm font-medium text-ink">Founder survey (optional)</legend>
      <label className="flex items-start gap-2 text-sm text-ink">
        <input type="checkbox" checked={value.on} onChange={(e) => set({ on: e.target.checked })} disabled={disabled} className="mt-1" />
        <span>Test the idea on simulated people first. The council weighs what they say, revises the plan, writes API and data contracts, then works from the revised plan.</span>
      </label>
      {value.on && (
        <>
          <label className="block space-y-1.5 text-sm font-medium text-ink">Who plays the respondents
            <select value={value.respondentSeat} onChange={(e) => { const next = e.target.value; set({ respondentSeat: next, n: clampN(value.n, next ? maxNSeat : maxN) }); }} disabled={disabled} className={field}>
              {localAvailable && <option value="">The local model server (free, one at a time)</option>}
              {seatOptions.map((o) => <option key={o.id} value={o.id}>{o.label}: my own API key, batched</option>)}
            </select>
          </label>
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="space-y-1.5 text-sm font-medium text-ink">Respondents (N, up to {limit.toLocaleString()})
              <input type="number" list="survey-n-choices" min={1} max={limit} value={value.n} onChange={(e) => set({ n: Number(e.target.value) })} onBlur={() => set({ n: clampN(value.n, limit) })} disabled={disabled} className={field} />
              <datalist id="survey-n-choices">{choices.map((n) => <option key={n} value={n} />)}</datalist>
            </label>
            <label className="space-y-1.5 text-sm font-medium text-ink">Seed (optional)
              <input inputMode="numeric" value={value.seed} onChange={(e) => set({ seed: e.target.value })} placeholder="picked for you" disabled={disabled} className={field} />
            </label>
            {seat && (
              <label className="space-y-1.5 text-sm font-medium text-ink">Survey spend cap (USD)
                <input type="number" min={0.01} max={10} step={0.01} value={value.capUsd} onChange={(e) => set({ capUsd: e.target.value })} disabled={disabled} className={field} />
              </label>
            )}
          </div>
          <p className="text-xs font-semibold text-warning">{SURVEY_LABEL}</p>
          {seat ? (
            <>
              <p className="text-xs text-ink-3">The plan and 20 people go in each call, so 3,000 people take about 150 calls on your key, not 3,000. The survey has its own spend cap and stops, resumable, before it would pass it. The later council steps are capped separately above.</p>
              {estimate && <p className="text-xs text-ink-2" role="status">Estimate: {estimate}</p>}
              {problem && <p className="text-xs text-warning" role="status">{problem}</p>}
            </>
          ) : (
            <p className="text-xs text-ink-3">Respondents are answered by the local model server, one at a time: expect a few seconds each. The extra council steps need a higher token cap than a normal run.</p>
          )}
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
