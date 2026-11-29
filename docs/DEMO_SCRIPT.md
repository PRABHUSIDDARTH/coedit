# Demo script: 4 minutes

For the demo on 2026-11-30. **Early preview**: say so at the start and show the limits at the end. The older 90-second script is in [DEMO_SCRIPT_90S.md](DEMO_SCRIPT_90S.md); its setup (migration 0009, cloud keys) is out of date.

## Before recording

**1. Start the app** (already running at the time of writing). Always with the override file (step 3):

```bash
cd /home/psTech/psTech/coedit
git branch --show-current        # docllm-feature (or the branch you demo from)
docker compose -f docker-compose.yml -f ~/coedit-backups/web-loopback.override.yml up -d --wait   # add --build after code changes
docker compose ps                # db, api, sync, web: healthy; every port starts with 127.0.0.1
```

**2. Start the model server**, if `curl -s http://127.0.0.1:8009/health` does not answer. Check both addresses first; Docker can change them after `docker compose down`:

```bash
docker network inspect coedit_default -f '{{(index .IPAM.Config 0).Subnet}}'   # 172.19.0.0/16 today
docker network inspect bridge -f '{{(index .IPAM.Config 0).Gateway}}'          # 172.17.0.1 today
```

In its own terminal, with those two values (it needs about 8 GB of GPU memory):

```bash
~/doclm-env/bin/python scripts/doclm/serve_doclm.py \
    --model-path ~/doclm-models/Phi-4-mini-instruct --adapter ~/doclm-runs/v2-lora/adapter \
    --host 127.0.0.1 --host 172.17.0.1 --allow-client 172.19.0.0/16
```

A server started in the background today writes to `~/coedit-backups/doclm-server.log`; stop it with `kill $(cat ~/coedit-backups/doclm-server.pid)`.

**3. Keep other people on your network out** (needed while local seats are allowed). The override file in step 1 publishes the web app on `127.0.0.1` only. Applied and checked from this PC on 2026-11-29: `127.0.0.1:5173` and `localhost:5173` answered, and both of this PC's LAN addresses refused the connection (not tried from a second device). **A plain `docker compose up` that includes `web` publishes the port on every interface again.** With the override you cannot demo from a second device. Its contents are in [RUNNING_THE_SURVEY.md](RUNNING_THE_SURVEY.md), step 6.

**4. Two windows, two users.** `http://localhost:5173` and `http://127.0.0.1:5173` keep separate sign-ins. Register or sign in as a different user in each, add the second as **editor** of the first's workspace, and open the same new doc in both. Sign in before recording.

**5. Record the survey yourself, before the video** (N=50). In the first window: **AI Council**.

1. Brief: full sentences ending in a full stop, one per line. Invented example text only.
2. Tick **Founder survey**; set **N to 50** (the box opens at 200). Note the seed.
3. **Add seat** twice. For each: Provider **Other (base URL)…**, Base URL `http://host.docker.internal:8009/v1`, model `phi4-mini-base`, no key, price in `0`, price out `0`, seat token cap `100000`. Leave **Call timeout** empty.
4. **Writes the final:** `seat-1`. Token cap `100000`, spend cap `1.00`. Leave "separate seat" on **None**.
5. **Run the Council.** Cost is $0.

Allow **2 to 10 minutes**. The 50 respondents should take about a minute; the later stages have taken from one minute to eight. If the run says **Partial: failed at …**, the button under the survey reads **Resume from …** and repeats only what is missing; there is no promise it succeeds. This form has **not** been clicked through in a browser by the assistant (the smoke test started its run through the API), so rehearse it.

**After the demo:** set `COUNCIL_ALLOW_LOCAL_PROVIDERS=0` in `.env`, run `docker compose -f docker-compose.yml -f ~/coedit-backups/web-loopback.override.yml up -d --force-recreate --no-deps api`, and stop the model server.

## The flow

| Time | Show | Say |
|---|---|---|
| 0:00–0:20 | The two windows side by side | "Coedit, an early preview. It runs on this PC: live documents, a small local model that suggests fixes, and a simulated survey." |
| 0:20–1:40 | **Fix mistakes, two windows** (below) | "The model only suggests. I decide, and the other person sees it as it happens." |
| 1:40–2:35 | The recorded run: **Survey results**, with the label on screen | "**Simulated respondents: hypotheses to test, not market evidence.** A small local model plays made-up people. Their budgets and pain levels were assigned by the program, so those differences are not findings." |
| 2:35–3:10 | **Plan changes**: applied patches beside rejected ones with reasons | "The model proposes changes; code checks them. It rejects ones that break sentences, change nothing, repeat the plan or cite findings that may not be cited. **Passing means well formed, not a good idea.**" |
| 3:10–3:35 | **Contracts**: openapi.yaml and a schema file | "The model returns data; code writes the files and checks that every reference resolves, all or nothing. It does not check that the design is right." |
| 3:35–4:00 | The limits (below) | Say them plainly. |

### Fix mistakes, step by step

1. In window A, type: `Members can recieve a key from the office. Each of the spare chairs are stacked by the door.` Window B shows it as you type.
2. In A, press **Fix mistakes** and **wait without typing in either window** (about 1–2 s). Typing during the check drops the results on purpose.
3. Point at the two suggestions. "are" is matched as a word, not inside "spare".
4. In B, type `Note: ` at the start. Then in A press **Accept all**. Both windows show both fixes and B's note.
5. Optional: press **Check again** and type in B at once, to show "The document changed while it was being checked". The check is quick, so rehearse the timing or leave it out.

These two sentences gave these two suggestions in a smoke test on 2026-11-29. **Read each suggestion before accepting.** Do not improvise with "The apiary needs a extra hive": in testing the model's suggestion deleted the word "extra".

### Honest limits to say

- Early preview. Suggestions can be wrong; some change correct text (11.1% of clean documents in one test set).
- A wrong suggestion can still apply cleanly: in the 20-sentence regression run, accepting one (`fix-10`) would have **deleted a word**. The demo sentences are not that one. [Results](FIX_FIXTURE_RESULTS.md).
- On eval2, close to its training data, docLM v2 scored 0.758 against 0.107 for the untuned base. On a small, not human-reviewed held-out set it did **not** beat the base overall (0.591 against 0.597).
- Only the first 4,000 characters of a document are checked.
- The survey is simulated. It is not evidence about any market.
- On local models the later survey stages can be slow or come out incomplete.

### If something goes wrong

- **No "Fix mistakes" button:** `DOCLM_URL` did not reach the API, or the window's user cannot edit.
- **"docLM unavailable":** start the model server (step 2), then **Try again**.
- **Contracts missing on the recorded run:** show the run as it is and say it is partial, with the reason in the run report. Do not present another run as this one. A finished N=10 test run from 2026-11-29 is stored in the **SMOKE TEST (safe to delete)** workspace; it is not your recording.

### Do not claim

Available now or production ready; that the survey measures demand; that suggestions are always right; that "contracts passed" means the design is correct; that two local seats are a multi-model debate (they are one model).
