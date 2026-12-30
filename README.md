# C9 Draft Scout

Pre-match draft and macro scouting for League of Legends coaches, built for the
**Cloud9 x JetBrains: Sky's The Limit Hackathon 2026**, Category 2 (LoL):
*Macro Scouting & Draft Management System*.

**The problem.** In Fearless Draft every pick removes a champion from both teams for the rest of
the series. Coaches get days to prepare for an opponent and seconds to decide each pick, and the
usual tools are VOD review and spreadsheets. C9 Draft Scout turns the official GRID data into
answers for both moments.

**Two modes, following a coach's week:**

- **Pre-match prep**: pick next week's opponent and see how they draft, which objectives they
  play for, where their jungler starts and ganks, when their support roams and how the meta has
  moved. Then download it all as a one-page pre-match report.
- **Draft room**: during the draft, enter each ban and pick as it happens. At every turn the app
  predicts the opponent's next pick or ban, tells you what to lock now and what can wait, applies
  support rules from a support main, warns what their picks mean for the early game (roam timing,
  jungle route), and between games shows what each player has left under Fearless Draft.

The screens follow one rule: each turn of the draft gets one clear answer in a sentence, and the
tables behind it are one click away.

Everything is computed from the official GRID esports data (LCK, LEC, LCS, LTA, 2025-2026:
745 series, 1,735 games). The pick, ban and jungle-start predictions are tested on games played after
the data they learned from, and in replay mode every number on screen comes from earlier games only.

| The draft board (replay of Cloud9 vs FlyQuest, LCS playoffs 2026, game 4) | What the app predicted at R3, and what happened |
| --- | --- |
| ![Draft board](docs/screenshots/draft-board.jpg) | ![Replay hit](docs/screenshots/draft-replay-hit.jpg) |

## Try it in 60 seconds

Open the live demo at **https://c9-draft-scout.streamlit.app/**, or run `streamlit run app.py`
(see [Run it](#run-it)). The very first start loads the GRID data and builds the tables, which
takes about 2 minutes; after that the app opens in seconds. The demo goes to sleep when nobody
has used it for a while, so it may need that first start again.

1. Choose **FlyQuest** in the opponent menu at the top of the page.
2. Click **Draft room**, then **Replay a past draft**, and pick *2026-05-23 vs Cloud9 Kia*,
   game **4**.
3. Press **Next turn** to go from step 6 to 20. At each step the app shows its advice for that
   turn, then what Cloud9 or FlyQuest really did and where the model had ranked it. In this game
   7 of the 10 picks were in the model's top 5 when they were made; over the whole test set it is
   about half.
4. Go back to **Pre-match prep** and click **Download the report** for the printable scouting
   sheet.

```mermaid
flowchart LR
  G[GRID event feeds<br/>745 series] --> D[build_drafts.py<br/>picks, bans, inferred roles]
  G --> L[build_laneswaps.py<br/>lane setups]
  G --> M[build_macro.py<br/>objectives, jungle routes,<br/>roams, lane gold]
  R[Riot Data Dragon] --> C[build_champions.py]
  D --> P[build_predictor.py<br/>tuned and backtested]
  D & L & M & C & P --> A[app.py<br/>Pre-match prep + Draft room]
  A --> H[report.py<br/>one-page HTML report]
```

## Draft room

- **Draft board** in pro order (6 bans, B1 R1 R2 B2 B3 R3, 4 bans, R4 B4 B5 R5), entered one
  slot at a time (choose the champion, then **Lock in**; **Undo** and **Start over** fix
  mistakes); champions locked by Fearless Draft in earlier games are left out everywhere. Draft order
  and map side are set separately: under Riot's First Selection rule (2026) a team chooses either
  the side or the draft order, and 245 of the 1,735 games (68% of 2026 LCS games) have red side
  picking first.
- **Replay a past draft.** Pick one of the opponent's real games and step through the draft with
  **Next turn** and **Back**: at every turn the app shows what it would have said, then what really happened and where
  the model had ranked it. The model, the support rules, the alerts and the comfort pools are all
  rebuilt from the games played before that game only.
- **First Selection advice** (before the draft): under Riot's 2026 rule the team with the choice
  takes the side or the draft order. The app shows which choice has won more since January 2026,
  per league with its uncertainty, and both teams' results by side and by order.
- **Their turn**: their most likely picks (with the player who would play each) or bans. Ban
  predictions include each team's own ban habits.
![Lock now and the support rules](docs/screenshots/draft-advice.jpg)

- **Your pick: lock now or wait.** The top suggestion is shown large with the reason, other
  options as names, and the full table under *See every option*. For every good fit for your
  open roles the app works out the chance the opponent picks or bans it before your next pick
  (from the pick model and recent ban rates). *Lock now* = good fits at risk; *Can wait* = good
  fits that will still be there. Each line says why (risk, the player's recent games, flex pick).
- **Support rules** (the author is a support/mid main; the data can't see these, so they are
  written as rules). Lock the support early when:
  1. supports have little impact in the current meta, measured as supports getting well under
     their usual share of bans in the last 30 days (now 10% vs 18% usually);
  2. one of the three strongest supports right now is still open (the app shows the chance it is gone if
     support is left to the last pick);
  3. the planned support is off-meta or role-limited (not a designed support, e.g. Elise or
     Pantheon) and your support player has played it, so the comp can be built around it.
  The "chance it is gone" figures come from the tested pick and ban models; the rules themselves
  are a player's judgement, not something the data proves.
- **What their picks mean**: when they lock a support, the champion's typical first-roam time and
  their support's own; when they lock a jungler, the start side and first gank the route model leans to.
- **Your ban**: what they are most likely to pick next.
- **Off-meta pocket picks** (reference): champions your players win with that the league rarely
  picks or bans right now.
- **Between games**: each player's comfort picks left (both teams) and ban targets.

## Pre-match prep

![Pre-match prep overview](docs/screenshots/overview.jpg)

**Overview.** The opponent's name, record and the habits that stand out most against the league,
each written as one sentence (draft, ban targets, objectives, jungler, support, lane swaps), then
their jungler's first clear on each side. Every table and chart behind it is under
*All the numbers*.

**One-click pre-match report** (button at the top of Pre-match prep, and the *Report* tab)
- A single HTML page for the selected opponent, ready to open in any browser or print to
  PDF: auto-written key takeaways, role timing, ban targets, champion pools, objective
  priority, the jungler's route (with maps), the support's roaming profile and recent games.

**Team scouting**
- *When do they lock each role?* How often the team takes each role in phase 1 (its 1st-3rd
  pick) against the league, average pick number and pick-slot distribution, with the biggest
  deviation written out as one sentence.
- *Early lane setup.* Lane swap rate (overall, blue, red) and ranged-top rate vs the league.
- *Champion pools.* Every champion each player has played: games, win rate, last played.

**Macro**
- *Objective priority.* For first blood, first scuttle, first dragon, first void grub, Rift
  Herald, first tower, Atakhan and first baron: how often the team gets it, how often teams on
  the same sides get it, median time, and win rate when they do. Plus which objective they
  open with (dragon or grubs) and grubs and dragons per game.
- *Support roams.* For the team's support: roams per game, median first roam, roams before
  8:00, kills and deaths while roaming, each with the league value and a percentile, and a
  minute-by-minute chart of when they roam.

**Jungle**

![Jungle route map](docs/screenshots/jungle-map.jpg)

- *Route profile and prediction.* For the opponent's jungler on blue or red side (and, once
  picked, on their champion): predicted start side, most common first camp, full-clear rate,
  first gank time and lane, and a map of their first clear (1:30 to 3:15, a point every 3 s, each route cut at a recall or
  death) in the last 20 games.

**Fearless history**
- *How Fearless drains comfort picks* by game number, and a game-by-game *series replay*.

**Meta by patch**
- Lane swap and ranged-top rates on every patch, and champion priority on one patch
  (presence, picks, bans, win rate, change since the previous patch).
- *Does counter-picking win the lane?* Lane gold at 14:00 and win-rate edge for the counter-picker, per role.

## What the data says (examples)

- **On average, counter-picking doesn't win the lane in pro play.** Picking your laner after the
  enemy's is worth between -34 and +24 gold at 14:00 in every role (one standard error 11-19 gold)
  and 0-2 points of win rate, with the blue-side advantage removed. This is an average: pros
  blind-pick safe champions, and a counter pick can still matter in a specific matchup. So the
  Draft room ranks contested picks first and does not hold a role back only to counter it.
- **Running a pro out of comfort picks doesn't make them lose.** Picks from a player's five
  most-played champions (counted from earlier games only) win 51.9%; other picks win 50.9%.
  Fearless drains comfort, but pros stay just as effective, so ban advice targets what they will
  pick next rather than their deepest comfort.
- **In the LCS, the side has paid off more than the pick order.** Since First Selection started in
  2026, blue side has won 58.1% of 210 LCS games while the first-pick team won 46.9% (one standard
  error about 3.4 points). In the LEC (240 games) the two are close: blue 51.7%, first pick 53.8%.
  Teams choose, and stronger teams may choose differently, so this is a record, not a rule.
- **Engage supports roam first, enchanters stay.** Median first roam: Elise 4:50, Blitzcrank 5:20,
  Leona and Rell 5:36; Lulu 7:49, Nami 8:16, Seraphine 9:20 (all supports 6:03).
- **Side decides the first objective.** Red side takes the first dragon in 63% of games;
  blue side takes the first void grub in 63% and the Rift Herald in 64%.
- **Lane swaps disappeared after patch 15.6.** 41% of teams swapped on patch 15.1, 31% on
  15.3 and about 0% from 15.6 onward, matching Riot's anti-lane-swap changes (25.05 and 25.06).
- **Early roams don't win games by themselves; good roams do.** Teams whose support first
  roamed before 6:00 won 50% of games, later roamers also 50%. But when the support's kills
  minus deaths while roaming (3:00-14:00) were +2 or better the team won 66%; at -1 or worse, 31%.
- **Pro junglers full clear.** 80% of junglers are on the other half of the map by 3:15,
  and their start side is hard to read from history (see the route backtest below).
- **Fearless drains comfort picks.** The share of picks that are one of the player's five
  most-played champions falls from 66% in game 1 to 57%, 49%, 38% and 29% in game 5.
  No champion was ever picked twice in a series.
- **Supports are not always last pick.** Teams lock their support in phase 1 in 36% of games.

## How accurate are the predictions?

Both predictions are tested by replaying the games in date order and predicting each one
only from games played before it.

- **Next pick** (5,197 picks, Sep 2025 to Oct 2026, weights chosen on the 5,173 picks before):
  the real pick is the top guess 15% of the time, in the top 5 50% and in the top 10 70%.
  A model with only the role-at-this-pick-number history and the league's recent picks gets
  48% in the top 5, so player comfort adds a little: pro drafts follow the meta.
- **Bans** (5,199 bans, same test period): the real ban is the top guess 15% of the time and in the
  top 5 51% (without each team's ban habits: 13% and 48%).
- **Jungle start side** (2,411 games): right 63.5% of the time vs 62.2% for always guessing
  the side's usual start (log loss 0.647 vs 0.668). The app shows the lean and says so.

## How it works

Five scripts turn the raw GRID event feeds into small tables; the Streamlit app reads them.

1. **`build_drafts.py`** reads the final series state of every event file and writes one row
   per pick or ban (`drafts.csv`): draft order, pick slot (B1...R5), phase, team, side,
   result, patch, champion and player.

   GRID does not always list a team's players in role order: for 44% of picks the listed
   order was wrong. Roles are therefore inferred: each champion's and each player's usual
   role are estimated from the data, and every team-game gets the assignment of its five
   players to the five roles that fits both best (all 120 permutations are scored). Three
   rounds bring every team above 89% agreement with each champion's usual role.

2. **`build_laneswaps.py`** reads player positions between 1:30 and 4:00. On Summoner's Rift
   `y - x` says which side lane a player is in, so a team is labelled *swap* when its bot
   laner and support are seen in the top-lane zone more than in the bot-lane zone.

3. **`build_champions.py`** downloads each champion's attack range and class from Riot's
   Data Dragon (`champions.csv`).

4. **`build_macro.py`** reads every series once more. GRID includes all ten players'
   positions in each event's state (one snapshot every 3-4 seconds) and logs every kill,
   tower and epic monster, so it writes:
   - `objectives.csv`: every kill (first 15 min), tower, dragon, grub, herald, Atakhan,
     baron and scuttle crab with game time and team;
   - `jungle.csv` and `jungle_paths.csv`: the jungler's start camp (nearest camp at 1:30-1:52),
     map half at 3:15 (full clear or not), first gank, and position every 3 s to 4:00.
     A *gank* is 6+ seconds next to an enemy laner inside that lane (not while clearing a camp
     beside it), or a kill in a lane that the jungler killed, assisted or died in;
   - `roams.csv`: for each support, every stretch between 3:00 and 14:00 where they left the
     bot side of the map (not to base) and reached at least the mid lane, with kills and
     deaths during roams. Lane-swap games are left out in the app;
   - `lane_gold.csv`: every player's net worth at 10:00 and 14:00, used to measure what a
     counter-pick is worth in each lane.

   Map geometry (lane corridors, camps, pits) lives in `rift.py`; the lane widths were set
   from where laners actually stand at 3-8 minutes.

5. **`build_predictor.py`** tunes and tests the next-pick model in `predict.py` and saves the
   result (`pick_backtest.json`). For the picking team's next pick:
   `P(champion) = sum over open roles of P(role at this pick number) x meta(champion, role) x
   (1 + comfort x player's recent games)`, where meta is the league's picks in that role in
   the last 30 days plus overall picks and bans, older games count less (half-life 120 days)
   and banned, picked or Fearless-locked champions are left out.

`macro.py` (objectives, jungle route prediction and its backtest, roams, counter-pick value),
`draft.py` (draft order, lock-now/can-wait advice, support rules, pocket picks), `report.py` (the
one-page HTML report and its SVG maps), `ui.py` (the app's stylesheet and display blocks) and
`app.py` (the Streamlit app) do the rest.

## Run it

Requires Python 3.10+ (3.14 reads the `.zst` files with its standard library; older
versions install `zstandard` from `requirements.txt`).

```bash
pip install -r requirements.txt
streamlit run app.py
```

The GRID data is licensed for the hackathon only, so it is not in this repository. On the first
start the app loads the League of Legends part of the official
[GRID starter repository](https://github.com/cloud9esports/stl-hackathon-2026-grid-starter)
(`lol/` and `meta/`, about 360 MB) and builds its tables, which takes about 2 minutes
(`setup_data.py`; run `python setup_data.py` to do the same in a terminal). Later starts skip this.

Already have the starter data, or want the tables somewhere else? Set the folders first:

```bash
export C9_GRID=/path/to/stl-hackathon-2026-grid-starter-main   # default ~/c9-data/stl-hackathon-2026-grid-starter-main
export C9_DATA=/path/to/processed                              # default ~/c9-data/processed
```

The build steps one by one, for rebuilding a single table:

```bash
python build_drafts.py       # ~10 s  -> ~/c9-data/processed/drafts.csv
python build_laneswaps.py    # ~1 min -> laneswaps.csv
python build_champions.py    # needs internet -> champions.csv
python build_macro.py        # ~2 min -> objectives, jungle, jungle_paths, roams, lane_gold (.csv)
python build_predictor.py    # ~15 s  -> pick_backtest.json
# or all five in order:  python build_all.py
```

In PyCharm the same steps are saved as run configurations (`Build all`, `Build 1 - drafts` ...
`Build 5 - pick predictor`, `Streamlit app`), so the whole pipeline runs from the toolbar.

## Built with

- **PyCharm** for development, data exploration and the run configurations in `.idea/`.
  The first scratch scripts that mapped the GRID format are kept as they were in
  `scripts/explore/` (they need Python 3.14 and look at one sample series).
- Python, pandas, Streamlit, Altair
- Official GRID esports data provided for the hackathon; Riot Data Dragon for champion stats

## Limitations

- Positions are snapshots every 3-4 seconds, so a very short gank or roam can be missed and
  the first-gank time is an estimate. About a third of jungler-games show no gank before 10:00.
- Role inference can still misplace a rare flex pick; the predictor guesses the roles of
  picks entered in the app from each champion's usual role.
- Lane setup looks only at 1:30-4:00, so swaps that start later are not counted.
- Percentages for teams, players or patches with few games are rough; the app shows sample sizes.
- The app uses champion names only; no Riot artwork or assets are included.

## License

MIT, see [LICENSE](LICENSE). No GRID data files, raw or processed, are part of this
repository; the screenshots and the numbers quoted above come from running the app on them.

C9 Draft Scout isn't endorsed by Riot Games and doesn't reflect the views or opinions of
Riot Games or anyone officially involved in producing or managing Riot Games properties.
Riot Games, and all associated properties are trademarks or registered trademarks of
Riot Games, Inc.
