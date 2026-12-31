# Building a commander-specific Synergy Deck

Start a curated deck when the user requests a commander or pairing. Take the training corpus from the latest durable collector checkpoint under `_collection/previews/`. It contains parsed active previews and previously saved lists whose source entries have since disappeared or become unreadable. Record which checkpoint and how many usable lists went into training. The commander’s legal Scryfall Oracle catalog sets the candidate pool.

The production collector fills Commander Watch and stores training inputs. Build Discovery is an archive of previously published packages. Put completed, reviewed decks on Synergy Deck with their game plan, false-positive review, and verification for the exact published list.

## Stages

1. **Freeze the training inputs.** Save the Scryfall Oracle snapshot and the collected deck previews. Capture the number of IDs in the public index, the number of previews actually fetched, unavailable lists, and duplicates. Resolve names to Oracle identities so alternate printings share a row. Keep the dataset hash and the date of the Card Kingdom price feed.
2. **Train the ranker and run a control.** Use non-flavor Oracle text, card types and subtypes, mana costs and color identity, power, and toughness. Train a masked-card ranker on the collected corpus. To measure the effect of a commander's own decklists, rerun with only those lists removed. Hold the catalog, model architecture, seed, optimizer, and evaluation queries fixed. Interpret top-ten recall as recovery of historical inclusions.
3. **Pick the target bracket from the game plan.** Identify a credible finish and the cards it needs. Check the minimum bracket from current card restrictions, then consider how quickly and consistently the line threatens a win. Apply the target before filling the 99. Compare an adjacent bracket when a real package changes the deck’s play. Reuse saved weights across bracket trials when the Oracle catalog and training inputs match. [Wizards’ Commander bracket guidance](https://magic.wizards.com/en/news/announcements/commander-brackets-beta-update-december-14-2026)
4. **Write the construction rules from the commander's actual actions.** Score when effects can happen, what they need, and what they enable. Give an engine both its enablers and its payoffs. Keep enough early ramp, interaction, and worthwhile plays at the relevant mana values. Generate from the legal pool with multiple search starts and try both individual and coordinated replacements.
5. **Review and fix false positives.** Read the Oracle text for every card in the draft alongside the commander and the other 99 cards. Check the exact targets, card types, zones, timing, and mana needed for each credited role. Count the cards that enable conditional payoffs. Walk through the deck's setup and finishing turn so an effect that helps elsewhere earns credit for what it can actually do. Correct recurring scoring errors and test focused swaps for weak slots. Review new picks and repeat the review after the final land choices.
6. **Build the mana base around the finished spell core.** Price each card using the cheapest in-stock legal Card Kingdom printing or combination of printings. Include the commander in the nonland subtotal. Aim for a lands subtotal near the nonland subtotal and use that as the starting allowance. Spend where a land improves early fixing, conditional entry, fetch targets, or an interaction the commander can use. Try several land and ramp counts and compare land-only variants with the spells fixed. Treat price parity as a target so the search can leave headroom when further spending adds little.
7. **Compare opening mana and pressure separately.** Use matching opening simulations for when the commander can be cast. Define a pressure milestone and step through a concrete line with the exact cards, mana, blockers, and timing. Track how often matching draws find the relevant groups and enough land cards. Use EDHPowerLevel to check **72.5%–77.5% playability** and power on the exact finalists, then confirm the bracket against the reviewed play pattern and Wizards’ guidance. Repeat the exact-list check after any substitution.
8. **Publish one verified list on Synergy Deck.** Save the false-positive review and repairs in `false_positive_review` with the final `deck_sha256`. Save the report, shopping choices, and export. Confirm the site downloads the same 100 cards in the same commander configuration and shows the result attached to that hash.

## Doctor and Rose worked example

- **Collection and model.** The source index returned 5,623 previews. After removing three exact duplicates, the ranker trained on 5,620 distinct Doctor + Rose lists in a 180,930-list training set. The matched control excluded those 5,620 lists. Held-out top-ten recall was 46.3% with them and 44.8% without them. Both constructed lists kept Jhoira of the Ghitu, Clockspinning, and Passionate Archaeologist.
- **Rules and list search.** The initial optimizer gave Myojin of Cleansing Fire sweeper credit even when the Doctor cast it from exile. The revised rules credit only a hand-cast Myojin for that effect. They also treat Zethi's kicked recursion as setup-dependent and grade Tidewalker's contribution to Rose as modest. The new search scores repeatable suspend sources together with countdown effects and exile payoffs. All three weak inclusions dropped out while the neural weights stayed fixed.
- **Mana trial and release.** The first revised list used $55.65 in lands. A land-only pass kept the 38 land slots and tested spending about $25 more on faster color access. Steam Vents, Sacred Foundry, and three fast lands replaced slower fixing. The published list priced at $79.62 in lands and $81.82 in nonlands, just over 97% parity. The same land-aware simulation put turn-five Doctor attacks at 68.8%, up from 61.9%. The exact list checked at 76.0% playability and estimated Bracket 3. Its list hash starts with `fdcd310a3d6e`. [Published Doctor and Rose deck](https://cinacho23.github.io/edhrec-affinity/#/synergy-deck?commander=the-tenth-doctor-rose-tyler)

The same Doctor and Rose list now carries a Bracket 4 (High-Power) assessment under Wizards’ December 14 guidance. The Tenth Doctor and Chronomantic Escape can repeatedly prevent attacks against you with seven mana each turn. The updated brackets place that two-card lock in Bracket 4 and above. [Wizards’ December update](https://magic.wizards.com/en/news/announcements/commander-brackets-beta-update-december-14-2026) · [Commander Spellbook combo](https://commanderspellbook.com/combo/722-1618/)

## Pantlaza adaptation

- Score printed Dinosaurs, Dinosaur tokens, high toughness, cheap proactive discover hits, and legal ways to get Dinosaurs onto the battlefield on other players' turns. Pantlaza's own four toughness gives the deck a discover 4 on entry. Each instance can discover once each turn. Blinking Pantlaza makes a new instance with its own trigger. The toughness of a different Dinosaur only matters while that Pantlaza can still discover. [The Lost Caverns of Ixalan release notes](https://magic.wizards.com/en/news/feature/the-lost-caverns-of-ixalan-release-notes)
- Treat a hand-cast-only sweeper as conditional. Discount overlapping ways to create the same entry, and prefer outlets that work with the actual spell core. Prioritize green sources for early ramp. Credit Cavern of Souls and similar lands for casting Dinosaurs, with a separate count for unrestricted sources that can cast ramp and interaction.
- Train both arms from the same frozen target file. The files preserve the difference between the full indexed population and the previews collected for training. Vary the lands and early ramp together, then try land allocations from 90% to 105% of each candidate's nonland subtotal. Select a checked list with a coherent Dinosaur and discover plan and a land subtotal close to the spells.

## Reproduce the stages

Use the project's Python environment with the prototype and validation extras and Playwright Chromium installed. Keep the raw source snapshots and model files outside the frontend. Card Kingdom price snapshots are generated with `edhrec_affinity.synergy_prototype.prices` from the public feed plus Scryfall's eligible paper printings.

GitHub tracks this workflow, the generator and commander-specific rules in `src/edhrec_affinity/synergy_prototype/`, and the reviewed site reports in `frontend/src/generated/`. Run-specific Oracle and price snapshots, trained weights, candidate reports, and shopping exports are stored locally under the ignored `data/prototypes/` directory. The collected previews used to restore the inputs are distributed through the collector’s GitHub Actions artifacts.

For Doctor and Rose, use `python -m edhrec_affinity.synergy_prototype generate --target-previews … --save-ranker …` with the Oracle snapshot, aliases, and background corpus. Then use `python -m edhrec_affinity.synergy_prototype refine --trained-ranker … --oracle-jsonl … --prices … --output-directory … --check`. Recheck any land-only edits with the same module's `check` command. The audited production list is in `frontend/src/generated/synergy-deck.json`.

For Pantlaza, collect previews with the project's existing WebKit collector and shared request pacing. Its collection state contains both the public index and the observed previews. The `train` command merges observations by deck ID before filtering and deduplicating training examples.

```bash
python -m edhrec_affinity.synergy_prototype.pantlaza_pipeline train \
  --oracle-jsonl "$oracle_snapshot" --catalog-updated-at "$oracle_date" \
  --alias-cache data/raw/distinctive-core-card-metadata.json \
  --previews data/processed/build-styles-current/_collection/previews \
  --current-previews "$pantlaza_checkpoint" \
  --historical-previews data/processed/build-styles-current/_collection/previews/pantlaza-sun-favored.json.gz \
  --output-directory "$model_directory"

python -m edhrec_affinity.synergy_prototype.pantlaza_pipeline generate \
  --oracle-jsonl "$oracle_snapshot" --prices "$retail_snapshot" \
  --model-directory "$model_directory" --output-directory "$candidate_directory" --check
```

Both arms export exact checked finalists and their priced printings. Compare the finalists using the same playability and game-plan criteria. The Pantlaza page reads the published report from `frontend/src/generated/synergy-deck-pantlaza.json`. Use the frontend-only deploy workflow pinned to the live site data version, then verify the exported list on the deployed page.

## Pantlaza run record

The November 26 Toronto-time index contained 38,404 public entries. This trial fetched 673 fresh previews and added 295 historical previews with distinct IDs. Eight of the 968 observations did not pass the training qualifications, leaving **960 distinct Pantlaza lists** in the 172,742-list training set. The same typed network had 51,841 parameters in each arm. Held-out top-ten inclusion recall was 46.42% with those lists and 47.67% in the 171,782-list control.

The first spell pass gave sweeper credit to Glyph of Reincarnation, which needs a Wall that blocked, and added snow ramp without suitable lands. The corrected pass requires early land ramp that can actually find targets and checks the timing of activated entries. The mana solver then improved the weakest colors jointly and discounted lands that are lost if a creature or artifact is absent.

| Checked finalist | Lands | Land subtotal | Nonland subtotal | EDHPowerLevel playability | Simulated Pantlaza by turn four |
| --- | ---: | ---: | ---: | ---: | ---: |
| Model with Pantlaza examples, first 39-land finalist | 39 | $133.12 | $134.53 | 74.6% | 62.0% |
| Model with Pantlaza examples, land-only revision | 39 | $140.07 | $134.53 | 75.1% | 63.0% |
| Model with Pantlaza examples, larger mana base | 41 | $131.03 | $131.62 | 77.5% | 63.9% |
| Model without Pantlaza examples | 41 | $122.43 | $118.54 | 73.3% | 58.1% |

The fixed-spell 39-land comparison also tested Cavern of Souls with `build_mana_base` and its `required` argument at 95%, 100%, and 105% of the nonland subtotal. At this price the Cavern variants gave up unrestricted fixing. The published 39-land list had room for three shocklands, utility fixing, and Unclaimed Territory. Its exact list stayed near the center of the playability window and retained two more spell slots than the 41-land variant.

The final deck contains **29 printed Dinosaurs**, including Pantlaza, eight cards classified as early land ramp, and five blink effects. The land-only pass kept its spell list intact. A simplified simulation used 12,000 openings per finalist and modeled land entry conditions, casting colors and early ramp. The bracket estimate for the published list is 2. Its exact hash starts with `25195223ee30`. [Published Pantlaza deck](https://cinacho23.github.io/edhrec-affinity/#/synergy-deck?commander=pantlaza-sun-favored)

Run `python -m edhrec_affinity.synergy_prototype.pantlaza_benchmark --oracle-jsonl "$oracle_snapshot" --catalog-updated-at "$oracle_date" REPORTS...` to compare openings on the same simulator.

## Y’shtola adaptation

Y’shtola needs a noncreature spell with mana value 3 or more on the stack. The optimizer scores the mode actually cast and gives credit to cost reductions and effects that reopen mana for a second cast. Lower-mana interaction and ramp still have jobs in the deck. The end-step draw needs one player to have lost at least four life by the time the step begins. Score life payments, extra damage to that same player, and abilities that turn Y’shtola’s life gain into more life lost. Treat effects that start at the end step, such as Wound Reflection, as finishers. [FINAL FANTASY release notes](https://magic.wizards.com/en/news/feature/final-fantasy-release-notes)

Use the same commands as the Pantlaza run with `python -m edhrec_affinity.synergy_prototype.commander_pipeline --commander yshtola-nights-blessed` in place of the Pantlaza module. Pass the Y’shtola checkpoints to `train`, then check both arms with `generate --check`. Use `python -m edhrec_affinity.synergy_prototype.opening_benchmark` with the same Oracle arguments to compare early access to all three colors and four mana. The published list lives in `frontend/src/generated/synergy-deck-yshtola.json`.

### Y’shtola run record

The November 27 deck gallery indexed 60,703 preview IDs. This run fetched 670 fresh lists and merged 293 additional historical lists, for 963 distinct Y’shtola lists in the 174,630-deck training set. The 173,667-deck control omitted those 963 lists. On the shared held-out queries, top-ten inclusion recall was 46.5% with the Y’shtola lists and 46.0% in the control.

The first pass scored a one-for-one mana filter as ramp. It also credited Shrine and Blood-token payoffs without enough support for them. The revised search checks net mana, separates direct interaction from abilities that place counters, and rewards qualifying instants that can be played without an opposing spell to target. The final version includes Dismember and Snuff Out for life payments, Vito and Sanguine Bond to add life loss, and Queza and Frantic Search for the draw engine.

| Checked finalist | Lands | Land subtotal | Nonland subtotal | EDHPowerLevel playability | Simulated Y’shtola by turn four |
| --- | ---: | ---: | ---: | ---: | ---: |
| Published deck | 39 | $112.94 | $109.58 | 75.9% | 81.4% |
| Fixed-spell mana comparison | 39 | $105.94 | $109.58 | 75.9% | 81.2% |
| Model without Y’shtola lists, same lands as the published deck | 39 | $112.94 | $114.43 | 77.4% | 83.1% |

The selection favors the 22 proactive qualifying off-turn casts in the published deck over the control’s 13. The published mana base had slightly better unrestricted blue and white coverage than the fixed-spell comparison and cost within $3.36 of the nonlands. The benchmark used 12,000 simulated openings per list with land drops and early ramp. The exact published list checked at estimated Bracket 2. Its hash starts with `65da04cf1d1b`. [Published Y’shtola deck](https://cinacho23.github.io/edhrec-affinity/#/synergy-deck?commander=yshtola-nights-blessed)

## Silas Renn and Rograkh adaptation

Rograkh can tap to power another permanent’s ability or be sacrificed to a creature outlet. His first cast costs zero, he has red color for Mox Amber, and his zero power limits outlets that scale with power. Silas needs to deal combat damage to a player. He can then cast the targeted artifact card from your graveyard that turn, paying its costs and following normal timing. Count low-cost castable artifacts, ways to get them into the graveyard, ways for Silas to connect, and payoffs for replaying or accumulating artifacts. [Commander Legends release notes](https://magic.wizards.com/en/news/feature/commander-legends-release-notes-2020-11-06)

Use `python -m edhrec_affinity.synergy_prototype.commander_pipeline --commander rograkh-son-of-rohgahh-silas-renn-seeker-adept` with the collector checkpoint for this exact pair. The control omits their lists and retains decks with either commander in a different pairing. Generate from both rankers with `generate --check`. The opening benchmark draws from 98 cards and measures when the deck can pay for Silas with its opening lands and early ramp. The mana allocator uses the completed nonland subtotal and excludes the three original Grixis duals. The published report lives in `frontend/src/generated/synergy-deck-rog-silas.json`.

### Silas Renn and Rograkh run record

The November 28 gallery indexed 9,305 public decks. All 670 previews in the collected sample produced distinct, eligible deck lists. The matched models trained on 173,554 decks with the pair’s lists and 172,884 decks in the control. Both had 51,841 parameters. Top-ten recall on the shared held-out inclusion queries was 42.7% with the pair’s lists and 44.2% in the control. [EDHREC deck gallery](https://edhrec.com/commanders/rograkh-son-of-rohgahh-silas-renn-seeker-adept/decks)

The first pass checked at 83.5%–90.2% playability and selected many artifacts that did the same job. The revised search limits redundant consumables and rewards effects that trigger on other artifacts, repeatable damage, and finishes that scale with the board. It checks what each sacrifice outlet can get from a zero-power, zero-mana-value creature. The mana allocator also gives utility to artifact lands that contribute to those payoffs.

| Checked finalist | Lands | Land subtotal | Nonland subtotal | EDHPowerLevel playability | Simulated Silas by turn three |
| --- | ---: | ---: | ---: | ---: | ---: |
| Published deck | 35 | $107.64 | $103.60 | 77.2% | 78.3% |
| Same spells with Haunted Ridge replacing Mount Doom | 35 | $101.44 | $103.60 | 77.2% | 78.2% |
| Model without the pair’s lists | 35 | $70.32 | $71.32 | 76.5% | 77.6% |

The published list has 11 consumable replay targets to the control’s eight and adds Aether Spellbomb, Mnemonic Sphere, and Deadly Rollick. Its lands include Great Furnace, Seat of the Synod, and Vault of Whispers, with Mount Doom providing untapped black or red mana. The land-only alternative costs $6.20 less and had essentially the same opening results across 12,000 simulated draws per deck. All three finalists checked at estimated Bracket 2. The published list’s hash starts with `ec46788a0a9e`. [Published Silas Renn and Rograkh deck](https://cinacho23.github.io/edhrec-affinity/#/synergy-deck?commander=rograkh-son-of-rohgahh-silas-renn-seeker-adept)

## Spider-Man, Miles Morales adaptation

The mono-green six-mana commander puts a +1/+1 counter on each other creature when he enters or attacks and gives those creatures trample for the turn. The optimizer rewards early creatures that also produce mana, effects that make multiple bodies, and counter multipliers that strengthen the team. It distinguishes repeatable sources of card advantage from effects that need extra Adventure cards and token makers that rely on unsupported permanent types. [Marvel’s Spider-Man release notes](https://magic.wizards.com/en/news/feature/spider-man-release-notes)

Use the shared pipeline with `--commander spider-man-miles-morales`. The saved October 23 deck index had 204 parsed previews, including 203 distinct training lists. With the deck-preview hold still in effect, both models used the recovered collector corpus. The arms trained on 251,440 and 251,237 lists with identical model settings. Top-ten recall on the same 1,200 held-out card inclusion queries was 46.8% with the Miles lists and 44.3% in the control.

The first model with Miles lists selected numerous individually scaling Hydras and a pair EDHPowerLevel flagged as a late combo. The revised optimizer favored repeatable and multi-creature token production, with roles for wide card draw, protection, and team finishers. The published list includes Kazandu Tuskcaller and Fungus Frolic for bodies, Kami of Whispered Hopes and Kalonian Hydra for counters, and Inspiring Call and Become the Avalanche for protection, cards, or a closing attack.

| Checked finalist | Lands | Land subtotal | Nonland subtotal | EDHPowerLevel playability | Simulated Miles by turn six |
| --- | ---: | ---: | ---: | ---: | ---: |
| Published deck | 37 | $95.62 | $129.51 | 75.9% | 67.0% |
| Same spells with Forest replacing Boseiju | 37 | $25.88 | $129.51 | 75.9% | 66.8% |
| Model without the Miles lists | 36 | $95.37 | $129.53 | 75.5% | 64.5% |

All three finalists checked at estimated Bracket 1. The opening benchmark used 12,000 draws per list and modeled Castle Garenbrig’s creature-only burst. The land-only comparison kept Castle Garenbrig and Karn’s Bastion and gave essentially the same mana results. The published mana base keeps Boseiju for its channel interaction and costs about 74% of the nonland core. The exact list’s hash starts with `2b45b47cbf3d`. [Published Miles Morales deck](https://cinacho23.github.io/edhrec-affinity/#/synergy-deck?commander=spider-man-miles-morales)

## Lathril, Blade of the Elves adaptation

Lathril makes Elf Warriors when her combat damage reaches a player. The optimizer scores cheap Elf mana, effects that help her connect or deal more damage, repeatable Elf token production, and ways to convert the board into mana, cards, or a finish. It gives separate credit to effects that untap Lathril and effects that untap the team. A drain activation needs a ready Lathril and ten other untapped Elves, and fresh tokens can pay the other-Elf part of the cost. [Kaldheim release notes](https://magic.wizards.com/en/news/feature/kaldheim-release-notes-2021-01-22)

Use the shared pipeline with `--commander lathril-blade-of-the-elves`. Train the two arms from the frozen collector checkpoint and historical Lathril previews, then compare the finalists with `generate --check` and `opening_benchmark`. The mana search values unrestricted fixing for support spells, Elf-only casting sources, and lands that can untap Lathril. It sizes the land budget against the priced nonland list for each candidate.

### Lathril run record

The December 14 checkpoint contained 1,874 preview files, including 6,402 parsed Lathril decks from her saved 36,461-ID index. Eight additional historical IDs produced a frozen target of 6,410 previews. One duplicate and one ineligible list left 6,408 distinct Lathril training lists. The two 51,841-parameter models trained on 974,716 and 968,308 decks, with 52.0% and 49.7% top-ten recall on the same 1,200 held-out inclusion queries. [Frozen collector run](https://github.com/Cinacho23/edhrec-affinity/actions/runs/49247165932)

The first pass chose several overlapping team-pump effects and missed some repeatable untaps. The revised optimizer recognizes Elf-wide untaps such as Dionus and multi-sentence abilities such as Tyvar Kell’s +1. It favors ways to connect early, limits duplicate team-pump finishers, and gives Wirewood Lodge credit for untapping Lathril.

| Checked finalist | Lands | Land subtotal | Nonland subtotal | EDHPowerLevel playability | Simulated Lathril by turn four |
| --- | ---: | ---: | ---: | ---: | ---: |
| Original published deck | 35 | $212.27 | $203.22 | 76.5% | 78.8% |
| Same spells with Swamp replacing Shizo | 35 | $193.48 | $203.22 | 76.5% | 79.0% |
| Model without Lathril lists | 34 | $182.53 | $177.12 | 77.1% | 78.1% |

The original list had 47 Elf creatures outside the command zone, ten sources of Elf tokens, and seven repeatable untaps. Its mana base included Shizo for combat access and Wirewood Lodge to untap Lathril. Each opening benchmark used 12,000 draws. Prices use the December 14 Card Kingdom stock snapshot. The original list’s hash starts with `1e4c7dd0cde8`.

### Lathril false-positive review

Seven swaps made the list more directly useful to Lathril. Beast Whisperer replaced the Beast-specific Woodland Liege. Priest of Titania replaced Elvish Clancaller, whose search needs another copy. Taunting Elf, Timberwatch Elf, and Rancor give Lathril different ways to generate more Elves in combat. Wirewood Symbiote can untap a key creature and let you recast an Elf. Heroic Intervention protects the board against destroy effects on opponents’ turns. The review kept 46 Elf creatures outside the command zone.

The revised list has 35 lands at **$212.27** and nonlands at **$227.68** using the same Card Kingdom snapshot. The 12,000-draw benchmark cast Lathril by turn four in **78.9%** of draws. EDHPowerLevel checked the exact list at **7.18 power** and **77.4% playability**. Seedborn Muse is its sole Game Changer, and the combo check found no complete matches. The deck fits **Bracket 3 · Clash**. Its reviewed hash starts with `66c0a6d2e51a`. [Wizards’ bracket update](https://magic.wizards.com/en/news/announcements/commander-brackets-beta-update-december-14-2026) · [Published Lathril deck](https://cinacho23.github.io/edhrec-affinity/#/synergy-deck?commander=lathril-blade-of-the-elves)

### December 19 Lathril rebuild

The latest durable checkpoint had 2,027 preview files, including 36,692 loaded Lathril previews from 36,713 indexed decks. Historical observations contributed 73 more parsed previews. After deduplication and eligibility checks, 36,734 distinct Lathril lists entered the training arm. The 51,841-parameter models used 1,373,565 lists with Lathril and 1,336,831 in the control. On the same 1,200 held-out queries, top-ten inclusion recall was 53.3% and 54.3% respectively. The model trained with Lathril had the higher mean reciprocal rank, 0.2845 versus 0.2776. [Frozen collector run](https://github.com/Cinacho23/edhrec-affinity/actions/runs/50433894534)

The search generated fresh lists across seven land counts for each arm. The per-card review removed Beast-dependent draw, redundant menace, and a search for a second copy of a singleton. It kept Taunting Elf and Ochran Assassin for combat, added repeatable Elf-based value and recovery, and tested color-fixing swaps. The selected list has 48 Elf creatures outside the command zone and both Quest for Renewal and Seedborn Muse to ready the board on opponents’ turns.

| Checked list | Lands | Land subtotal | Nonland subtotal | EDHPowerLevel power | Playability | Lathril by turn four |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Previous published list, repriced | 35 | $216.17 | $234.34 | 7.18 | 77.4% | 80.4% |
| December 19 rebuild | 34 | $194.93 | $231.06 | 7.18 | 76.3% | 76.6% |
| Same rebuilt spells with pricier fixing | 34 | $215.97 | $231.06 | 7.21 | 76.5% | 76.8% |
| Model without Lathril lists, comparable land count | 34 | $184.18 | $181.04 | 6.56 | 77.8% | |

The opening comparison uses 12,000 draws per reviewed list and includes Arbor Elf’s Forest requirement. The selected mana base saves $21.04 against the pricier version of the same spell core, with a 0.2-point difference in simulated turn-four casts. The published list’s hash starts with `f132a219313c`, and its score and bracket were checked after the final changes. [Published Lathril deck](https://cinacho23.github.io/edhrec-affinity/#/synergy-deck?commander=lathril-blade-of-the-elves)

## Sita Varma, Masked Racer adaptation

Sita adds counters to herself as exhaust resolves, then can give the other creatures her resulting power as their base power and toughness for that turn. Score early evasive bodies, repeatable token sources, mana that can pay for a larger X, and ways to increase Sita’s power before that resolution. Copy effects must work with an activated ability from a colored commander creature. Elvish Refueler can reopen an exhaust ability once on each of your turns. A blink can reset Sita’s exhaust by bringing her back as a new permanent. [Aetherdrift release notes](https://magic.wizards.com/en/news/feature/aetherdrift-release-notes)

Use the shared pipeline with `--commander sita-varma-masked-racer` and pass the frozen Sita preview file to `train`. Compare the matched models’ exact lists with `generate --check`. The opening benchmark measures casting Sita with green and blue and, separately, reaching enough mana for X=2 or X=4 with Sita assumed to be on the battlefield.

The first pass rewarded several subtype-specific bonuses as though they applied to Sita’s whole team. The revised search checks who actually receives the effect and favors repeatable board production and mana that scales with the creature count. Its mana candidates include price-matched land bases built from the completed spell core.

### Sita run record

The saved Sita gallery contained 608 indexed IDs and 608 parsed previews. All 608 produced distinct, eligible training lists. The matched 51,841-parameter models trained on 973,745 and 973,137 decks. On the same 1,200 held-out inclusion queries, top-ten recall was 54.4% with the Sita lists and 50.1% in the control. [Frozen collector run](https://github.com/Cinacho23/edhrec-affinity/actions/runs/49247165932)

| Checked finalist | Lands | Land subtotal | Nonland subtotal | EDHPowerLevel playability | Sita by turn two | Mana for X=2 exhaust by turn five |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Original published deck | 36 | $76.93 | $99.59 | 77.0% | 82.9% | 68.3% |
| Same spells with Sodden Verdure and Windswept Heath | 36 | $94.16 | $99.59 | 77.2% | 80.8% | 67.5% |
| Model without Sita lists | 36 | $147.24 | $152.07 | 76.3% | 80.8% | 70.3% |

The original mana base used a Forest and an Island in place of two pricier lands, saving $17.23. Each opening benchmark used 12,000 draws. The exhaust column measures the mana payment assuming Sita is on the battlefield. Card Kingdom prices reflect the December 15 stock snapshot.

### Sita Varma false-positive review

Nine swaps removed effects that needed loyalty abilities, Gates, a full party, or a different combat plan. Slither Blade and Invisible Stalker supply built-in evasion. Enduring Curiosity draws from the whole attacking board, and Tendershoot Dryad and Hornet Queen supply future attackers. Tyvar’s Stand protects Sita and can add to her power before exhaust resolves. Ilysian Caryatid produces colored mana for the activation. La Forge received credit for creating flyers, while Battery Bearer earned its slot as a way to pay the generic part of exhaust.

The revised list has 36 lands at **$76.93** and nonlands at **$114.06** using the same Card Kingdom snapshot. In 12,000 draws, mana for an X=2 exhaust by turn five increased from **68.3%** to **70.1%**. EDHPowerLevel checked the exact list at **5.29 power** and **77.5% playability**. The list has zero Game Changers and the combo check found no complete matches. The deck fits **Bracket 2 · Battlecruiser**. Its reviewed hash starts with `5b8cc86c7263`. [Wizards’ bracket update](https://magic.wizards.com/en/news/announcements/commander-brackets-beta-update-december-14-2026) · [Published Sita deck](https://cinacho23.github.io/edhrec-affinity/#/synergy-deck?commander=sita-varma-masked-racer)

## Hakbal of the Surging Soul adaptation

Build a board of cheap Merfolk and make Merfolk tokens to increase the number of explores on each of your combats. Score ways to protect the current board and put its +1/+1 counters to use. Islandwalk needs a defending player to control an Island. Master of the Pearl Trident can work with Tide Shaper or Aquitect’s Will. Herald of Secret Streams needs actual +1/+1 counters. [The Lost Caverns of Ixalan release notes](https://magic.wizards.com/en/news/feature/the-lost-caverns-of-ixalan-release-notes)

Use the shared pipeline with `--commander hakbal-of-the-surging-soul`. The December 19 checkpoint saved 26,329 of 26,333 indexed previews. Twelve duplicates and two ineligible lists left 26,315 distinct Hakbal training examples. The full model trained on 1,372,441 lists and the control on 1,346,126. Top-ten recall on the same 1,200 held-out queries was 53.17% with Hakbal and 53.25% in the control. [Frozen collector run](https://github.com/Cinacho23/edhrec-affinity/actions/runs/50433894534)

The rules review removed Illusion-specific protection, a Jace-dependent attacker, and unrelated land-creature bonuses. The selected list uses Path of Discovery to explore independently of Hakbal, Herald of Secret Streams for the marked team, and Heroic Intervention for broad protection. The more expensive finalist used Roaming Throne, which can double both of Hakbal’s triggers. The published list spends less and keeps two independent sources of team-wide evasion. It has 44 Merfolk creatures outside the command zone.

| Checked finalist | Lands | Land subtotal | Nonland subtotal | EDHPowerLevel power | Playability | Hakbal by turn four |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Published deck | 35 | $95.22 | $129.78 | 6.16 | 75.5% | 73.5% |
| Same spells with a larger land allocation | 35 | $119.45 | $129.78 | 6.26 | 76.2% | 72.8% |
| Roaming Throne finalist, lower land allocation | 34 | $150.99 | $191.19 | 6.35 | 74.7% | 73.9% |

The control’s comparable finalist scored 5.77 power and 78.4% playability. It included Grandmother Goby, which had no in-stock quote in the Card Kingdom snapshot. The published list was checked at **Bracket 2 · Battlecruiser** and its hash starts with `ffc82059f863`. [Published Hakbal deck](https://cinacho23.github.io/edhrec-affinity/#/synergy-deck?commander=hakbal-of-the-surging-soul)

## Yuna, Grand Summoner adaptation

Build for two distinct events. Grand Summon adds counters to the next creature spell you cast that turn. Multiple activations can apply to the same cast. When another permanent goes from your battlefield to a graveyard, Yuna can convert its counters, including lore, nest, and charge counters, into +1/+1 counters for a creature. Use Sagas and creature sacrifice outlets to control the timing, and give the recipient a way to turn those counters into damage, mana, or cards. [Final Fantasy release notes](https://magic.wizards.com/en/news/feature/final-fantasy-release-notes)

Use the shared pipeline with `--commander yuna-grand-summoner`. The December 19 checkpoint saved all 13,194 indexed previews. Nine duplicates and four ineligible lists left 13,181 distinct Yuna training examples. The full model trained on 1,380,336 lists and the control on 1,367,155. On the same 1,200 held-out queries, top-ten recall was 55.83% with Yuna and 56.58% in the control. [Frozen collector run](https://github.com/Cinacho23/edhrec-affinity/actions/runs/50433894534)

Vigean Graftmage required Yuna to already have a +1/+1 counter to untap her, and EDHPowerLevel found mana loops with both Incubation Druid and Kami of Whispered Hopes in the original draft. The optimizer now distinguishes untaps with target requirements. The reviewed list uses Kiora’s Follower and Kelpie Guide for additional Grand Summon activations. The card review also removed unsupported Squirrel and Food scoring and replaced Phantasmal Sphere with Hangarback Walker, which leaves the Yuna player with the tokens. The final list has 11 Sagas and uses The Ozolith to save counters through creature removal.

| Checked finalist | Lands | Land subtotal | Nonland subtotal | EDHPowerLevel power | Playability | Yuna by turn four |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Published deck | 35 | $152.36 | $196.28 | 6.67 | 76.2% | 73.3% |
| Same spells with a larger land allocation | 35 | $182.54 | $196.28 | 6.84 | 76.6% | 73.8% |
| Ozolith, the Shattered Spire finalist | 35 | $123.37 | $129.28 | 6.50 | 75.9% | 71.8% |
| Control finalist | 36 | $83.88 | $84.87 | 5.17 | 76.4% | |

The selected deck keeps The Ozolith for counter recovery and saves $30.18 on lands compared with the more expensive version of the same spell core. EDHPowerLevel put it in **Bracket 2 · Battlecruiser**. The checked list’s hash starts with `f0e2d6147349`. [Published Yuna deck](https://cinacho23.github.io/edhrec-affinity/#/synergy-deck?commander=yuna-grand-summoner)

## December 19 bracket-guided rebuilds

The rebuilds reused the December 19 typed weights and the same Oracle snapshot. The refreshed Card Kingdom feed has a December 19 timestamp. Use `commander_pipeline generate --target-bracket 2` or `--target-bracket 3` for these three commanders. The bracket gate counts Game Changers across the spell and land slots and excludes Permanent Fast Mana. Use `--exclude-card` for reviewed conflicts with the intended line, such as Vigean Graftmage in the Battlecruiser Yuna plan. Every finalist needs an exact-list check for actual combo, extra-turn, and land-denial interactions. [Wizards’ Commander bracket guidance](https://magic.wizards.com/en/news/announcements/commander-brackets-beta-update-december-14-2026)

Each report contains an opening-mana benchmark, a scripted pressure line, and a draw-access benchmark. The last benchmark counts 12,000 seven-card opens plus one card per turn. A successful sample contains at least four land cards and the specified groups of enablers and payoffs. The scripted line separately works through legal costs, timing, and blockers. Hakbal and Yuna’s turn-six exercises concern one defender and depend on a particular draw and a surviving board.

| Published list | Bracket | Power | Playability | Lands | Land subtotal | Nonland subtotal | Commander by turn four | Pressure pieces seen by turn seven, prior → rebuild |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Lathril | 3 · Clash | 7.19 | 75.2% | 34 | $191.33 | $226.95 | 77.6% | 15.7% → 19.4% |
| Hakbal | 2 · Battlecruiser | 6.42 | 76.5% | 35 | $114.70 | $135.58 | 73.2% | 10.1% → 14.4% |
| Yuna | 2 · Battlecruiser | 6.55 | 76.8% | 35 | $121.77 | $126.81 | 72.4% | 21.1% → 29.1% |

- **Lathril.** Seedborn Muse and Quest for Renewal give two ways to ready the whole Elf board across opponents’ turns. In the tested line, Muse untaps the lands after a turn-four hit with Rancor. Elven Ambush grows eight Elves into sixteen, which supports a drain on that opponent’s turn. The zero-Game-Changer trial still received Bracket 3 from EDHPowerLevel at 7.15 power and 76.1% playability. It found the required pieces by turn seven in 15.0% of simulated draws. The checked release starts with `99278bdf3fae`. [Lathril deck](https://cinacho23.github.io/edhrec-affinity/#/synergy-deck?commander=lathril-blade-of-the-elves)
- **Hakbal.** Branching Evolution and Hadana’s Climb give a marked attacker a second route to damage. Merrow Reejerey supports Merfolk casts and Overwhelming Stampede gives the team trample. A Roaming Throne finalist also fit Bracket 2 at 6.53 power and 76.8% playability. The published list’s card-and-mana comparison found nearly the same draw access to the pressure packages at $102.91 less. The checked release starts with `00ea8d179600`. [Hakbal deck](https://cinacho23.github.io/edhrec-affinity/#/synergy-deck?commander=hakbal-of-the-surging-soul)
- **Yuna.** Satsuki advances Saga chapters and Scholar lets you repeat them. The First Iroan Games creates a recipient, draws on a developed board, and supplies four lore counters when it leaves. In the scripted line, Champion of Lambholt and Disciplined Duelist threaten a turn-six knockout once the two Saga transfers resolve. The trial with The Ozolith scored 6.75 and received a Clash estimate. The published list uses Ozolith, the Shattered Spire to grow creatures and uses Resourceful Defense for counter recovery. The checked release starts with `ff73eee93efb`. [Yuna deck](https://cinacho23.github.io/edhrec-affinity/#/synergy-deck?commander=yuna-grand-summoner)

## Saheeli, Radiant Creator

- **Data and training.** The December 22 checkpoint held all 11,457 indexed Saheeli previews. Thirteen saved historical previews brought the pool to 11,470 before deduplication. The ranker used 11,456 distinct Saheeli lists in a 1,375,712-list training set and inferred over 17,952 legal nonland candidates in her colors before the bracket filter. Across 1,200 shared historical questions, top-ten recall with deck context was 53.0% with Saheeli's lists and 52.6% in the control. The corresponding commander-only recall was 45.8% and 42.8%. [Collector checkpoint](https://github.com/Cinacho23/edhrec-affinity/actions/runs/51124855915)
- **Energy, copies, and finishing.** The construction search gives separate credit for casting artifacts or Artificers, banking energy early, and copying useful entry, attack, or death abilities. The review replaced Hangarback Walker with Servo Schematic because the temporary Walker starts with zero counters. Ichor Wellspring draws on entry and sacrifice, and Myr Battlesphere leaves four Myr behind when its copy expires. Panharmonicon doubles the applicable entry triggers. Vantress Visions can copy Saheeli's reflexive trigger for two mana after the energy is paid. [Aetherdrift release notes](https://magic.wizards.com/en/news/feature/aetherdrift-release-notes)
- **Mana and bracket.** The selected 37 lands cost $84.20 alongside $81.51 in spells, including the commander. The opening model cast Saheeli by turn four in 70.3% of 12,000 draws. The exact export checked at 6.04 power and 74.8% playability in Bracket 2. Swapping Panharmonicon for Displacer Kitten with the same lands added $41.20 and scored 6.09 with 74.8% playability in Bracket 3. The Battlecruiser list uses artifact entries and combat to win across turns. [Wizards’ Commander bracket guidance](https://magic.wizards.com/en/news/announcements/commander-brackets-beta-update-december-14-2026)
- **Pressure and release.** The scripted turn-six Battlesphere attack brings artifact-entry damage to 13 per opponent and adds eight attack-trigger damage to one defender, plus 13 combat damage if the copy goes unblocked. The draw benchmark found an early energy source, a table-wide artifact-entry damage source, a board payoff, and four land cards by turn seven in 7.3% of samples. The checked export starts with `bd28ec083833`. [Saheeli deck](https://cinacho23.github.io/edhrec-affinity/#/synergy-deck?commander=saheeli-radiant-creator)

## December 31 builds for Raffine and Shilgengar

Run `commander_pipeline` with `--commander raffine-scheming-seer` or `--commander shilgengar-sire-of-famine`, using the same frozen Oracle catalog and the December 31 collector artifact for the paired training and control runs. The checkpoint saved all 10,954 indexed Raffine previews and all 10,395 indexed Shilgengar previews. Saved history and deduplication yielded the distinct target counts below. Top-ten recall uses the same 1,200 historical questions in both arms. [Collector checkpoint](https://github.com/Cinacho23/edhrec-affinity/actions/runs/52923152217)

| Commander | Distinct target lists | Full training lists | Legal nonlands before bracket filter | Top-ten recall with commander lists | Matched control |
| --- | ---: | ---: | ---: | ---: | ---: |
| Raffine | 11,105 | 1,408,327 | 18,205 | 61.75% | 58.50% |
| Shilgengar | 10,572 | 1,370,076 | 12,487 | 56.67% | 54.00% |

- **Raffine.** Use Clash for a turn-three attack engine that can discard and revive a threat immediately with Entomb and Reanimate. Give early-attacker credit to cheap bodies that can actually attack and reserve payoff credit for the draw, discard, or combat triggers the list supports. Voidwing Hybrid needed proliferate to return, so Master of Death took its spot. Sidar Jabari's recursion was limited to Knights. Damn and Winds of Abandon clear blockers at their overload costs. The selected build trades an extra one-drop for Teferi’s Ageless Insight, which turns connive into net card draw. Its 36-land base casts Raffine by turn three in 71.0% of the 12,000 opening trials. The 35-land trial without Entomb still checked at Bracket 3 and cast Raffine by turn three in 67.4%. [Raffine Oracle rulings](https://magic.wizards.com/en/news/feature/streets-of-new-capenna-release-notes-2022-04-20)
- **Shilgengar.** Use Battlecruiser for an Angel board that needs both six Blood and three white or black mana for its big return. Count toughness when valuing Angel sacrifices. Prioritize entry effects and life or token payoffs when a finality counter will cause later exile. Youthful Valkyrie replaced Haunted Angel, which gave opponents flyers. Nihil Spellbomb replaced an unsupported third eerie trigger and clears an opposing graveyard before Living Death. Unmarked Grave supplies a nonlegendary target for the return. The 37-land list casts Shilgengar by turn four in 35.9% and by turn five in 67.0% of opening trials. The $16.15 Marsh Flats upgrade left playability unchanged and slightly reduced both cast rates. Entomb with the selected lands reached Clash. [Shilgengar and finality rulings](https://magic.wizards.com/en/news/feature/modern-horizons-3-release-notes)

| Published deck | Bracket | EDHPowerLevel power | Playability | Land subtotal | Nonland subtotal | Reviewed hash prefix |
| --- | --- | ---: | ---: | ---: | ---: | --- |
| [Raffine](https://cinacho23.github.io/edhrec-affinity/#/synergy-deck?commander=raffine-scheming-seer) | 3 · Clash | 7.14 | 75.8% | $146.15 | $162.36 | `47b06250e796` |
| [Shilgengar](https://cinacho23.github.io/edhrec-affinity/#/synergy-deck?commander=shilgengar-sire-of-famine) | 2 · Battlecruiser | 6.66 | 74.6% | $122.89 | $140.03 | `fbcb66cff2fd` |

The exact reports include 12,000-draw pressure checks and walk through a concrete line with the actual costs and targets. Raffine can turn turn-five draw and double-strike triggers into 40 cumulative damage to a single unblocked defender given the scripted draw. Shilgengar's end-step line on turn five can return two Angels and drain each opponent for eight with Marionette Apprentice while keeping three Blood. The draw-access tests measure access to enablers and payoffs, separately from whether a particular line resolves.

## December 31 builds for Admiral Brass and Slimefoot

Run `commander_pipeline` with `--commander admiral-brass-unsinkable` or `--commander slimefoot-the-stowaway`. The December 31 checkpoint saved all 8,132 indexed Admiral Brass previews and all 6,780 indexed Slimefoot previews. Saved history and deduplication yielded 8,218 and 6,859 distinct target lists. The controls retained the same Oracle snapshot, model, seed, and 1,200 held-out questions. [Collector checkpoint](https://github.com/Cinacho23/edhrec-affinity/actions/runs/52923152217)

| Commander | Full training lists | Legal nonlands before bracket filter | Top-ten recall with commander lists | Matched control |
| --- | ---: | ---: | ---: | ---: |
| Admiral Brass | 1,401,487 | 18,180 | 48.17% | 54.17% |
| Slimefoot | 1,371,983 | 12,288 | 49.33% | 52.83% |

- **Admiral Brass.** Keep Pirate creature cards in the graveyard for beginning of combat, including changelings. The 4/4 return triggers entry abilities, while a finality counter redirects a later trip to the graveyard to exile. The review replaced Vehicle-dependent Fearless Swashbuckler and cycling-dependent Escape Protocol with Changeling Outcast and Ghostly Flicker. Buried Alive supplies Port Razer, Angrath’s Marauders, and Coercive Recruiter for a series of combats. Port Razer needs to connect with different defenders. Kindred Discovery rewards the crew’s entries and attacks. The 36-land version has one Game Changer, Entomb, and casts Brass by turn five in 55.5% of opening trials. Its fixed-spell land upgrade costs $17.90 more for 55.7% turn-five access. [The Lost Caverns of Ixalan release notes](https://magic.wizards.com/en/news/feature/the-lost-caverns-of-ixalan-release-notes)
- **Slimefoot.** Count Saproling deaths, measure how many tokens an effect actually makes, and give separate credit to free outlets and paid or tapped ones. Replace Waxing Moon’s one-turn trample with Saproling Symbiosis and replace an unsupported early Vraska removal credit with Abrupt Decay. The Clash version uses Ashnod’s Altar and Pitiless Plunderer to pay for follow-up tokens. It casts Slimefoot by turn three in 83.9% of opening trials. The 36-land Battlecruiser package kept the same lands and substituted slower drain and combat payoffs. It checked at 6.63 power and 76.5% playability. The Clash release has zero Game Changers and retains the stronger conversion of sacrifices into mana. [Dominaria release notes](https://magic.wizards.com/en/news/feature/dominaria-release-notes)

| Published deck | Bracket | EDHPowerLevel power | Playability | Land subtotal | Nonland subtotal | Reviewed hash prefix |
| --- | --- | ---: | ---: | ---: | ---: | --- |
| [Admiral Brass](https://cinacho23.github.io/edhrec-affinity/#/synergy-deck?commander=admiral-brass-unsinkable) | 3 · Clash | 7.04 | 76.8% | $130.00 | $148.23 | `12dfae8cccaa` |
| [Slimefoot](https://cinacho23.github.io/edhrec-affinity/#/synergy-deck?commander=slimefoot-the-stowaway) | 3 · Clash | 6.86 | 76.7% | $130.73 | $153.88 | `dbe25835e6a8` |

The reports record card-by-card Oracle review and pressure checks. The Admiral line reaches 44 cumulative combat damage against one defender when Port Razer connects twice and the other necessary attackers are unblocked. The Slimefoot line uses Utopia Mycon, Mirkwood Bats, and Second Harvest to take 28 life from each opponent across the token sequence. Those are scripted draws with separate benchmarks for finding enablers and payoffs.
