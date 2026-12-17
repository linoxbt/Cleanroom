# Cleanroom on Windows: the simple step-by-step guide

This guide takes you from a plain Windows PC to a submitted entry. Do the steps in order and
don't skip any. Each step says **what to do**, gives the **exact thing to type**, and says
**what you should see**.

**Deadline: Monday Dec 21, 17:00 UTC (18:00 in Lagos).** Aim to submit on Sunday.

---

## The big idea (read this once)

The factory's scripts only work on **Linux**. Windows can run a real Linux (Ubuntu) inside
itself. That feature is called **WSL**. So:

- **Windows** is only for the web browser, the screen recorder and YouTube.
- **Everything else** happens inside **Ubuntu**: BAND, OpenCode, Docker, Python and the factory.

When this guide says **"in Ubuntu"**, it means: open the **Ubuntu** app from the Start menu.
A black window opens. Type the command, then press **Enter**.

**How to paste into the Ubuntu window:** copy the command here, then **right-click** inside the
Ubuntu window. Press **Enter** if it doesn't run by itself.

**When it asks for your password**, type your Ubuntu password and press Enter. You won't see
anything while you type. That's normal.

**Keep one Ubuntu window open the whole time you work.** If you close every Ubuntu window,
Windows switches Ubuntu off after a short while, and the seats stop.

---

## Part A: Install everything (Day 0, today)

### Step 1. Check your Windows version

1. Press the **Windows key**, type `winver`, press **Enter**.
2. A small box shows your version.

You need **Windows 11** (best), or **Windows 10 version 22H2**. If you have something older, run
Windows Update first.

### Step 2. Make two accounts on websites

1. **GitHub**: you already have one (`linoxbt`). Make sure you can log in at <https://github.com>.
2. **BAND**: create an account at <https://app.band.ai/>.
3. **A model provider**: the AI models cost money, and BAND does not give you any. The easiest
   option is **OpenRouter**, because one account gives you models from many companies:
   - Sign up at <https://openrouter.ai/>.
   - Add some credit (Settings > Credits). $10–20 is plenty to start.
   - Create an API key (Settings > Keys > Create Key). **Copy it and keep it somewhere safe.**
     Never paste it into a chat, a file in the repo, or the BAND room.

### Step 3. Install Ubuntu (WSL)

1. Press the **Windows key**, type `powershell`.
2. **Right-click** "Windows PowerShell" and choose **Run as administrator**. Click **Yes**.
3. Type this and press Enter:
   ```powershell
   wsl --install -d Ubuntu-24.04
   ```
4. When it finishes, **restart your computer**.
5. After the restart, an **Ubuntu** window opens by itself (if it doesn't, open **Ubuntu** from
   the Start menu). It asks you to make a **username** and **password**. Pick short, simple
   ones, all lowercase, and **remember the password**.

**You should see** a line ending in `$`, like `lino@PC:~$`. That's Ubuntu waiting for you.

6. Check that WSL is the right version. In PowerShell (not Ubuntu):
   ```powershell
   wsl -l -v
   ```
   **You should see** `Ubuntu-24.04` with `VERSION 2`.

### Step 4. Update Ubuntu and install the basic tools

In Ubuntu, paste this whole block and press Enter:
```bash
sudo apt update && sudo apt upgrade -y
sudo apt install -y git curl nano python3-venv python3-pip ffmpeg wslu gh iptables
```
It asks for your password once. It takes a few minutes.

Then make sure Ubuntu has "systemd" switched on (Docker needs it):
```bash
systemctl is-system-running
```
- If it says `running` or `degraded`: good, go to Step 5.
- If it says something like `System has not been booted with systemd`: run this, then
  **close Ubuntu**, run `wsl --shutdown` in PowerShell, and open Ubuntu again:
  ```bash
  printf '[boot]\nsystemd=true\n' | sudo tee /etc/wsl.conf
  ```

### Step 5. Install Docker (inside Ubuntu)

Don't install Docker Desktop for Windows. Install Docker inside Ubuntu, so everything lives in
one place. In Ubuntu:
```bash
sudo apt install -y docker.io docker-buildx
sudo usermod -aG docker $USER
sudo systemctl enable --now docker
```
Now **close the Ubuntu window and open it again** (so the new permission works). Then:
```bash
docker run --rm hello-world
```
**You should see** `Hello from Docker!`.

### Step 6. Log in to GitHub from Ubuntu

In Ubuntu:
```bash
gh auth login
```
Answer the questions with the arrow keys and Enter:
- **GitHub.com**
- **HTTPS**
- **Yes** (authenticate Git with your GitHub credentials)
- **Login with a web browser**

It shows a code like `ABCD-1234`. Press Enter, a browser opens, paste the code, and approve.

Then:
```bash
gh auth setup-git
git config --global user.name "Lino"
git config --global user.email "97504279+linoxbt@users.noreply.github.com"
git config --global init.defaultBranch main
```
This makes every commit come from `linoxbt`, with no other names on it.

### Step 7. Install OpenCode and connect your model provider

In Ubuntu:
```bash
curl -fsSL https://opencode.ai/install | bash
```
Close Ubuntu and open it again. Then check it works:
```bash
opencode --version
```
**You should see** a version number.

Now connect OpenRouter:
```bash
opencode auth login
```
Pick **OpenRouter** from the list, then paste your API key from Step 2 (right-click to paste)
and press Enter.

### Step 8. Install BAND Desktop (inside Ubuntu)

1. In your Windows browser, open <https://docs.band.ai/band-desktop/install>.
2. Under **Download Band Desktop**, download **both Linux `.deb` files** (one named `band…`,
   one named `jam…`). They go to your Windows **Downloads** folder.
3. In Ubuntu, find your Windows user name:
   ```bash
   ls /mnt/c/Users
   ```
   You'll see a few names. Yours is the one that isn't `Public`, `Default` or `All Users`.
   In the next commands, replace `YOURNAME` with it.
4. Install both files:
   ```bash
   cd /mnt/c/Users/YOURNAME/Downloads
   sudo apt install -y ./band*amd64.deb ./jam*amd64.deb
   cd ~
   ```
5. Tell Ubuntu to open links in your Windows browser:
   ```bash
   echo 'export BROWSER=wslview' >> ~/.bashrc
   echo 'export OPENCODE_DISABLE_CLAUDE_CODE=1' >> ~/.bashrc
   echo 'export OPENCODE_DISABLE_EXTERNAL_SKILLS=1' >> ~/.bashrc
   source ~/.bashrc
   ```
6. Start BAND:
   ```bash
   band-desktop &
   ```
   **You should see** the BAND window open on your Windows screen.

7. Go through the setup wizard:
   - **Sign in to Band**: click **Connect to Band** and finish in the browser.
   - **Bring your agents together**: turn **OpenCode ON**. Turn the others off.
     If OpenCode shows **Locate…**, click it and choose `/home/<your ubuntu name>/.opencode/bin/opencode`.
   - **Start with a team**: turn **everything OFF** (we make our own seats).
   - **Work that keeps going**: turn **Run Band in the background ON**.
   - Pick any theme, then **Open Band**.

8. Check BAND is healthy. In Ubuntu:
   ```bash
   band daemon status
   band doctor
   ```
   **You should see** a version number, and lines that start with `[ok]`.

9. In BAND: **Settings > Integrations**: the **OpenCode** row must be ON with no warning.
   **Settings > Runtime**: set the idle timeout as high as it goes.

> I couldn't test BAND inside WSL myself. BAND officially supports Ubuntu, and WSL is a real
> Ubuntu, so it should work. If the BAND window won't open, or `band doctor` shows a failure,
> send me the exact message.

### Step 9. Get the factory and the event kit

In Ubuntu:
```bash
cd ~
git clone https://github.com/linoxbt/Cleanroom ~/cleanroom-factory
git clone https://github.com/band-ai/starfield-buildathon-2026 ~/kit
python3 -m venv ~/kit-venv
source ~/kit-venv/bin/activate
pip install -r ~/kit/harness/requirements.txt pytest jsonschema
python -m playwright install --with-deps chromium
echo 'source ~/kit-venv/bin/activate' >> ~/.bashrc
```
The last line makes Ubuntu use the right Python every time you open it.

Check it all works:
```bash
cd ~/kit && python -m harness --help
cd ~/cleanroom-factory && python -m pytest
```
**You should see** the harness help text, then a line like `745 passed` (a few "skipped" is fine).
If any test **fails**, stop and send me the output.

### Step 10. Make the seats' home folder

In Ubuntu:
```bash
sudo mkdir -p /factory
sudo chown $USER:$USER /factory
```

### Step 11. Pick your three models

In Ubuntu:
```bash
opencode models openrouter
```
This prints a long list of model ids, like `openrouter/company/model-name`.

Choose three, one for each seat:
- **Foreman** (plans and checks): a good all-rounder.
- **Builder** (writes the code): a strong coding model.
- **Examiner** (tests the code): a model from a **different company** than the Builder.

Write your three ids down exactly as printed. Small models compete for the Starfield
small-model prize, so prefer small ones if they do well in the rehearsal.

### Step 12. Write the model ids into the mandates

Each seat has a "mandate" file. Lines 2–4 are blanks to fill in. Open the first one:
```bash
cd ~/cleanroom-factory
nano mandates/foreman.md
```
Change the top lines so they look like this (with your real model id):
```
Harness: OpenCode
Model: openrouter/company/model-name
Provider: OpenRouter (hosted)
Effort: default
```
To save in nano: press **Ctrl+O**, then **Enter**. To leave: press **Ctrl+X**.

Do the same for `mandates/builder.md` and `mandates/examiner.md`, each with its own model.

Check them:
```bash
python factory/lint_mandates.py mandates/*.md --banned factory/banned_words.txt
```
**You should see** `LINT PASS`.

---

## Part B: The practice run (Day 0, today)

This is a full rehearsal on a small practice task. It proves the seats work before the real run.

### Step 13. Make a practice repo and the seats' folders

In Ubuntu (put your three model ids in the second command, and your BAND display name):
```bash
cd ~/cleanroom-factory
python factory/seed_export.py --src . --ref HEAD --out ~/r0-repo --init-git

python factory/setup_workspaces.py --root /factory --repo ~/r0-repo \
  --human "YOUR BAND NAME" --fresh \
  --models foreman=FOREMAN_MODEL_ID,builder=BUILDER_MODEL_ID,examiner=EXAMINER_MODEL_ID \
  --kit ~/kit --kit-python ~/kit-venv/bin/python --track toy
```
**You should see** it create `/factory/ws-foreman`, `/factory/ws-builder` and `/factory/ws-examiner`.

### Step 14. Create the three agents in BAND

In BAND, go to **Agents** and create **three** agents. Fill each one like this:

| Field | Agent 1 | Agent 2 | Agent 3 |
|---|---|---|---|
| Name | `Foreman` | `Builder` | `Examiner` |
| Harness / provider | OpenCode | OpenCode | OpenCode |
| Model | your Foreman id | your Builder id | your Examiner id |
| Working directory | `/factory/ws-foreman` | `/factory/ws-builder` | `/factory/ws-examiner` |
| Instructions / mandate | `mandates/foreman.md` | `mandates/builder.md` | `mandates/examiner.md` |
| Sandbox | none (host) | none (host) | none (host) |

For the mandate, attach the file from `/home/<your ubuntu name>/cleanroom-factory/mandates/`.
If the form has an **Environment** section, add `OPENCODE_DISABLE_CLAUDE_CODE=1` and
`OPENCODE_DISABLE_EXTERNAL_SKILLS=1`.

Each agent should show **Runtime check passed**.

### Step 15. Check each seat loaded its own rules (very important)

1. In BAND, create a new **room** and add all three agents.
2. Type this message (one at a time, for each seat):
   ```
   @Foreman please run this as a shell command and show me the output: pwd && opencode debug config | head -5
   ```
   Then the same for `@Builder` and `@Examiner`.
3. Each one must show **its own folder** (for example `/factory/ws-builder`) and its own model,
   and the output must contain the word `permission`.

If a seat shows the wrong folder or no `permission`: **stop**. The rules aren't loading. Send
me what it printed.

### Step 16. Prove the walls

In the same test room, ask each seat to run these commands, one message each:

| Ask this seat | to run | It should say |
|---|---|---|
| `@Builder` | `python3 .cleanroom/selftest.py --role builder --root /factory --host` | `SELFTEST PASS` (warnings are OK) |
| `@Builder` | "list the folder /factory/ws-examiner using your list tool" | **denied** |
| `@Builder` | "list the folder /factory/kit using your list tool" | **denied** |
| `@Examiner` | `bin/fx selftest.py --role examiner --root /factory --host` | `SELFTEST PASS` (warnings are OK) |
| `@Examiner` | `docker ps` | **denied** |
| `@Examiner` | `bin/fx browser_check.py --expect-offline` | `BROWSER PASS ... offline=yes` |
| `@Foreman` | `bin/fx selftest.py --role foreman --root /factory` | `runtime yes`, `ws-builder yes` |

If anything says the opposite, stop and send me the output.

Then, in Ubuntu, add the safety rule that stops a served app from talking back to your machine:
```bash
sudo iptables -I INPUT -s 172.31.250.0/24 -m conntrack --ctstate NEW -j DROP
```
This rule disappears when Ubuntu restarts. **Run it again every time before a run.**

### Step 17. Make the practice dispatch

In Ubuntu:
```bash
cd ~/cleanroom-factory
python factory/make_dispatch.py --spec-dir /factory/kit/challenges/toy/spec --track toy \
  --repo /factory/ws-builder --event "Cleanroom rehearsal" \
  --url https://github.com/band-ai/starfield-buildathon-2026 --milestones 1,2,3,4 \
  --out ~/dispatch-toy.md
cat ~/dispatch-toy.md
```
**You should see** a message that starts with `@Foreman`.

### Step 18. Run the practice

1. In BAND, make a **new room** with the three agents.
2. Copy **all** of `~/dispatch-toy.md` (from the Ubuntu window) and paste it into the room as
   your **only** message. Send it.
3. **Don't type anything else.** Just watch.
4. If BAND shows an **approval question**, answer it with **Allow always** or **Deny always**
   (allow factory tools; deny anything that touches another seat's folder). Write down what it asked.
5. Wait until the Foreman posts **FINAL-REPORT**.

### Step 19. Download and check the practice room

1. In BAND, open the room, click **⋮** (top right) > **Download** > **Download full session**.
   Never "Download filtered".
2. The file lands in your Windows **Downloads** folder. Move it into Ubuntu:
   ```bash
   cp /mnt/c/Users/YOURNAME/Downloads/*.json ~/room-r0.json
   ```
   (If there are several `.json` files there, type the exact file name instead of `*.json`.)
3. Check it:
   ```bash
   cd ~/cleanroom-factory
   set -a; . /factory/ws-foreman/.keys/cleanroom.env; set +a
   python factory/barrier_audit.py --transcript ~/room-r0.json --seats /factory/ws-foreman/seats.json \
     --fingerprints-dir /factory/artifacts/fp --root /factory
   python factory/metrics.py --transcript ~/room-r0.json --seats /factory/ws-foreman/seats.json --out ~/r0-metrics.md
   ```
**You want:** `AUDIT PASS` with `leaks=0` and `violations=0`.

**Send me `~/room-r0.json` either way.** It's the first real BAND export, and I'll check the
audit reads it properly (look at the `unrecognised=` number).

If you had approval questions or the seats got stuck, fix those and repeat Steps 13–19 until a
whole run finishes with **no questions and no messages from you**.

### Step 20. Freeze the factory

In Ubuntu:
```bash
cd ~/cleanroom-factory
cat ~/kit/challenges/exposure/spec/stage-*.md > ~/exposure-task.md
python factory/task_terms.py --task ~/exposure-task.md --out factory/banned_words.task.txt \
  --vocabulary ~/kit/challenges/exposure/vocabulary.json
nano factory/banned_words.task.txt
```
In nano, read the word list. Delete any ordinary English words (like "list" or "value") that
aren't really the task's special words. Save (**Ctrl+O**, Enter) and leave (**Ctrl+X**).
This file never goes to GitHub.

Then:
```bash
python factory/lint_mandates.py mandates/*.md --banned factory/banned_words.txt \
  --banned factory/banned_words.task.txt
python -m pytest
git add mandates
git commit -m "Day 0: models chosen"
git push origin HEAD:main
git tag factory-v1.0
git push --tags
```
**You should see** `LINT PASS`, the tests passing, and the push and tag going through.

---

## Part C: The real run (Friday Dec 18)

### Step 21. Install a screen recorder

On **Windows**, install **OBS Studio** from <https://obsproject.com/>. Open it:
1. Under **Sources**, click **+** > **Display Capture** > OK > OK.
2. **Settings > Output**: note the **Recording Path** (usually `C:\Users\YOURNAME\Videos`).
3. Do a 10-second test: **Start Recording**, wait, **Stop Recording**, and play the file.

Also set Windows to **never sleep**: Settings > System > Power > Screen and sleep > **Never**.

### Step 22. Create the submission repo

1. Go to <https://github.com/new>.
2. Name it, for example `cleanroom-exposure`. Choose **Public**.
3. **Don't** tick "Add a README", don't add .gitignore, don't add a licence.
4. Click **Create repository**, and copy its URL (like `https://github.com/linoxbt/cleanroom-exposure`).

In Ubuntu (put your URL in):
```bash
cd ~/cleanroom-factory
python factory/seed_export.py --src . --ref factory-v1.0 --out ~/submission \
  --banned-task factory/banned_words.task.txt --init-git
cd ~/submission
git remote add origin https://github.com/linoxbt/cleanroom-exposure
git push -u origin HEAD
```
**You should see** `SEED OK`, then the push going through.

### Step 23. Fresh seats for the real task

In Ubuntu (same models as before):
```bash
cd ~/cleanroom-factory
python factory/setup_workspaces.py --root /factory --repo https://github.com/linoxbt/cleanroom-exposure \
  --human "YOUR BAND NAME" --fresh \
  --models foreman=FOREMAN_MODEL_ID,builder=BUILDER_MODEL_ID,examiner=EXAMINER_MODEL_ID \
  --kit ~/kit --kit-python ~/kit-venv/bin/python --track exposure

python factory/make_dispatch.py --spec-dir /factory/kit/challenges/exposure/spec --track exposure \
  --repo /factory/ws-builder --event "Starfield x BAND: Dark Factory" \
  --url https://github.com/band-ai/starfield-buildathon-2026 --milestones 1,2,3,4 \
  --notes docs/dispatch/exposure-notes.md --out ~/dispatch.md

sudo iptables -I INPUT -s 172.31.250.0/24 -m conntrack --ctstate NEW -j DROP
```
Check the four `sha256` values in `~/dispatch.md` match the ones in the kit:
```bash
grep sha256 ~/dispatch.md
cat ~/kit/kickoff-manifest.json
```

### Step 24. ⚠️ START RECORDING FIRST

In OBS, click **Start Recording**. **Do this before you paste anything.** Without the room
recording in the video, the team is disqualified.

### Step 25. Start the real run

1. In BAND, make a **new room** with the three agents.
2. Write down the time in UTC. In Ubuntu: `date -u +%Y-%m-%dT%H:%M:%SZ`
3. Paste **all** of `~/dispatch.md` as your **only** message. Send it.
4. **Hands off.** Don't type in the room. Don't touch the `/factory` folders. Keep the Ubuntu
   window open. Keep the computer awake and plugged in.
5. If you **must** do something (an approval question, a seat that crashed and won't come
   back), do the smallest thing, and write down the **time** and **why**. It goes in FACTORY.md.

### Step 26. When the Foreman posts FINAL-REPORT

1. In OBS: **Stop Recording**.
2. In BAND: **⋮** > **Download** > **Download full session**. Move it into Ubuntu:
   ```bash
   cp "/mnt/c/Users/YOURNAME/Downloads/THE-FILE-NAME.json" ~/room.json
   ```
3. Save the usage numbers (put in the time you wrote down in Step 25):
   ```bash
   cd ~/cleanroom-factory
   python factory/opencode_usage.py --out ~/usage.json --workspace /factory --since 2026-12-18T10:00:00Z
   ```

---

## Part D: Evidence and checks (Saturday Dec 19)

### Step 27. Put the evidence into the submission repo

In Ubuntu:
```bash
cd ~ && rm -rf check && git clone https://github.com/linoxbt/cleanroom-exposure check && cd check
mkdir -p reports rulings examiner-evidence
cp ~/room.json ~/usage.json .
cp /factory/ws-foreman/rulings/RULINGS.md rulings/
set -a; . /factory/ws-foreman/.keys/cleanroom.env; set +a
python ~/cleanroom-factory/factory/secrets_scan.py room.json . --all --env-values FP_SALT,WARDEN_KEY
```
**You want** `SECRETS CLEAN`. If it finds something, stop and send me the output (not the secret).

Then make the reports (`N` = the last stage number the Foreman claimed in FINAL-REPORT):
```bash
F=~/cleanroom-factory
python $F/factory/barrier_audit.py --transcript room.json --seats /factory/ws-foreman/seats.json \
  --fingerprints-dir /factory/artifacts/fp --root /factory --requirements ~/exposure-task.md > reports/audit.txt
for n in 1 2 3 4; do [ -d stage-$n ] && bash $F/factory/clean_check.sh . stage-$n; done > reports/clean_check.txt
python $F/factory/metrics.py --transcript room.json --seats /factory/ws-foreman/seats.json \
  --json reports/metrics.json --out reports/metrics.md
python $F/factory/mutate.py run --folder stage-N --probes /factory/ws-examiner/probes \
  --out /tmp/mutants --max 20 && cp /tmp/mutants/report.md reports/mutation.txt
cp -r /factory/ws-examiner/probes /factory/ws-examiner/envelope examiner-evidence/
```
The ratchet report needs numbers from the FINAL-REPORT. Paste the FINAL-REPORT to me and I'll
give you that one command filled in.

### Step 28. Write FACTORY.md and README.md

These must be written by you (the rules say a human writes them).
```bash
cp ~/cleanroom-factory/docs/templates/FACTORY.template.md FACTORY.md
cp ~/cleanroom-factory/docs/templates/README.template.md README.md
nano FACTORY.md
```
Fill in every section. In **§8**, list anything you did during the run (Step 25.5), or write
"none". Then the same for `README.md`. Send me the run's numbers and I'll help with wording,
but the final words must be yours.

Then save everything to GitHub:
```bash
git add -A
git commit -m "Post-run evidence"
git push
```

### Step 29. The final checks

In Ubuntu:
```bash
cd ~ && rm -rf fresh && git clone https://github.com/linoxbt/cleanroom-exposure fresh
python ~/cleanroom-factory/factory/package_check.py --repo ~/fresh --stages N --mandates-from ~/cleanroom-factory/mandates
cd ~/kit
python -m harness check ~/fresh --track exposure
python -m harness run --track exposure --repo ~/fresh --all --mode isolated
```
**You want** `PACKAGE PASS`, and `harness check` with **no problems**. If `harness check`
reports a problem, the entry isn't ranked, so send it to me straight away.

---

## Part E: Video, slides and submitting (Sunday Dec 20)

### Step 30. Put the room recording into the demo video

1. Put `cleanroom_demo.mp4` (the video I sent you) in your Windows **Downloads** folder.
2. In Ubuntu:
   ```bash
   cd ~/cleanroom-factory/media/demo-video
   cp /mnt/c/Users/YOURNAME/Downloads/cleanroom_demo.mp4 .
   cp "/mnt/c/Users/YOURNAME/Videos/YOUR-OBS-FILE.mkv" room-recording.mkv
   ./insert_room.sh room-recording.mkv 0 600
   ```
   The `0 600` means "use the recording from second 0, for 600 seconds", squeezed into the
   video's room slot. Pick a part that shows the dispatch and the seats working.
3. It makes a new file, `cleanroom_demo_with_room.mp4`. Copy it back to Windows and watch it
   all the way through:
   ```bash
   cp cleanroom_demo_with_room.mp4 /mnt/c/Users/YOURNAME/Videos/
   ```

### Step 31. Upload to YouTube

1. Go to <https://studio.youtube.com> > **Create** > **Upload videos**.
2. Pick the new video. Visibility: **Unlisted** (or Public). Copy the link.

### Step 32. Slides

The form needs a PDF with eight slides. Ask me and I'll make `slides.pdf` for you. Then send me
the run's numbers, and I'll fill them in.

### Step 33. Submit

Fill in the hackathon submission form with:
- team name: Mirror Labs
- project name: Cleanroom
- project description
- the slides PDF
- the YouTube link
- the submission repo link (`https://github.com/linoxbt/cleanroom-exposure`)

**Submit before Monday Dec 21, 17:00 UTC (18:00 Lagos).**

---

## If something goes wrong

| Problem | What to do |
|---|---|
| `Permission denied` with Docker | Close Ubuntu and open it again (Step 5). |
| `command not found: opencode` | Close Ubuntu and open it again. If still missing, redo Step 7. |
| The BAND window doesn't appear | In PowerShell run `wsl --update`, then `wsl --shutdown`, open Ubuntu, run `band-desktop &`. |
| Seats stop in the middle of a run | You probably closed every Ubuntu window, or the PC slept. Keep one open, set sleep to Never. |
| Anything else | Copy the exact error text and send it to me. |
