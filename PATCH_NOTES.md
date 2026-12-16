# Patch Notes

What changed for players, newest first. Each entry bumps the minor version by one (2.0 is
the oldest entry below); the next new entry is 2.103.

---

## 2.102 - 2026-12-16 - Member export: names only

**New**
- `/member-export` has a `names_only` option. It gives just each member's username, display name and server nickname, with no IDs, join dates or roles.

---

## 2.101 - 2026-12-16 - Member export

**New**
- For the owner: `/member-export` sends a spreadsheet (CSV) of every member, listing username, display name, server nickname, the name the server shows, join date and roles. Bots are left out unless you ask for them.

---

## 2.100 - 2026-12-15 - Bank ranks

**New**
- Bank XP now earns permanent **bank ranks**, each with its own role: **Bank Runner** (50 Bank XP), **Treasury Crew** (250), **Vault Keeper** (750), **Quartermaster** (2,000) and **Financier** (5,000). Reaching a new one gets a shout-out in the bot channel.
- `/bank me` shows your bank rank and how much Bank XP you need for the next one, and the leaderboard and the bank board show everyone's rank.

---

## 2.99 - 2026-12-14 - Org Bank: adjustments, what you've put in, and a leaderboard

**New**
- `/bank leaderboard` posts the Org Bank's top 20 in the channel for everyone to see, by Bank XP or by most donated. Anyone with Bank Access can post it.
- Bankers can correct the balance with `/bank adjust`: add or take away an amount, or give the balance it should be, always with a reason. It's on the ledger for everyone with access to see, gives nobody Bank XP and isn't counted as a deposit.

**Changed**
- `/bank me` now shows what you've put in: aUEC donated, items donated (at their value), and the runs you've flown that paid into the bank, with what they brought in.

---

## 2.98 - 2026-12-14 - The Org Bank board stays at the bottom

**Changed**
- The Org Bank board now stays at the bottom of the bank channel, where you'll see it. Every time something's logged, the board moves under the new entry. After 7 other messages have piled up under it, it moves back to the bottom once the chat has been quiet for 20 seconds. It's no longer pinned.

---

## 2.97 - 2026-12-14 - The Org Bank board gets a picture

**Changed**
- The pinned Org Bank board is now a picture: the balance in big gold figures with a line of how it's grown over the last 30 days, a podium of profile pictures for the top 3 contributors (gold, silver and bronze) with 4th and 5th beside it, and the latest deposits, each with the depositor's picture. The bankers are listed under it.

---

## 2.96 - 2026-12-14 - The Org Bank

**New**
- The Star Tech Dynamics **Org Bank** has its own channel. A pinned board at the top shows the balance, who the bankers are, the top 5 contributors and the latest deposits, and it updates itself whenever the books change.
- Bankers log every donation (aUEC, or items given an aUEC value, with what they were), every gold run or other op that pays in (with its crew and lead), every purchase and every hand-out. Each one is posted in the bank channel, so everyone with access can see where the money comes from and goes.
- **Bank XP:** donations earn more the bigger they are, but slowly (100k aUEC is 10 XP, 1M is 32, 10M is 100), and flying a run that pays in is 50 XP (100 for the lead), so showing up counts about as much as being rich.
- **Bank Access:** unlocked once you've spent 5 hours in voice with others or flown an op, and kept while you're active in voice or ops in the last 30 days. Go quiet and it pauses (the bot DMs you); hop back in voice and it returns. Donating or flying a paying run makes you a **Contributor** for 60 days, which always includes access.
- `/bank me` shows your Bank XP and where you stand, and `/bank ledger` opens the books for everyone with Bank Access. Every Monday the week's ledger is posted in the bank channel.

---

## 2.95 - 2026-12-08 - Ops ranks need a sign-up

**Changed**
- Time at an op only counts toward Ops ranks if you're on the event's card: Going (with or without a role) or Maybe, then show up. Sitting in the op's channel without answering the event still earns normal voice XP, but no op time. The event's organizer always counts. Time you've already earned stays.
- The recap after each event lists people who weren't on the card last, marked "not on the card, so no op time".

---

## 2.94 - 2026-11-23 - Event XP recaps

**New**
- When an event ends, the bot replies on its card in #events with everyone who was there, the voice XP each of you earned during it and your time at the op. Names only, no pings, and it's cleared away with the card a few hours later.

---

## 2.93 - 2026-11-23 - Ops ranks by time at ops

**Changed**
- Ops ranks now go by how much time you spend at ops, not just how many you show up to: every minute in an op's voice channel (or Ops) while it's running counts. Operator takes 5 hours at ops, Veteran Operator 15, Op Specialist 40 and Wing Commander 100. Time from ops you've already flown counts, so some of you rank up straight away.
- `/rank` shows your time at ops as well as how many you've attended, and the leaderboard's ops board ranks by time at ops.

**New**
- `/ranks` lists every voice rank and Ops rank, what each one takes, and where you are on both.

---

## 2.92 - 2026-11-23 - Every op you fly counts

**Fixed**
- An op whose Discord event is cancelled or deleted after it has started now counts as flown, so everyone who was there gets it toward their Ops rank, and nobody gets a "cancelled" ping for an op they just flew. Interdictions and boarding party's on Nov 15 now counts for the 17 people who were there for 30 minutes or more.

---

## 2.91 - 2026-11-18 - Misspelled ship names

**Fixed**
- A misspelled ship name now finds the ship: "Tiberon" is the Aegis Tiburon, "Cutlas Black" the Cutlass Black, in every command with a ship option. The ship list you pick from offers it too. When a misspelling is as close to several ships (like "Constelation"), the bot still asks rather than guessing.

---

## 2.90 - 2026-11-11 - A tidy events channel

**Changed**
- The next op is always the last card in #📅events, right where the channel opens, with the later ones above it.
- Six hours after an op is over, its card and the bot's reminders for it are cleared away, along with other posts about it. Your sign-ups, attendance and Ops ranks are kept.

---

## 2.89 - 2026-11-11 - Who brought them in

**Changed**
- The owner's server stats now credit every member for everyone their invite links brought in, including links that have a name (like the Reddit and Spectrum links), so the top referrers show the full count.

---

## 2.88 - 2026-11-10 - Ops count wherever you fly

**Changed**
- Ops ranks now count every op on the events calendar, wherever it's held: spend 30 minutes or more in the op's voice channel (or Ops) while it's running and it counts as an op attended, once the op is over. Before, only time in the Ops channels counted. Ops already run since Nov 4 are counted too, and nobody gets the same op counted twice.

---

## 2.87 - 2026-11-05 - Join cards

**Changed**
- Staff see a small card when someone joins Star Tech Dynamics: where they came from (which recruiting link, or which member invited them), how old their Discord account is, with a warning for brand-new accounts, and the member count. When someone leaves, one line says how long they stayed and where they'd come from. Names, counts and dates only.

---

## 2.86 - 2026-11-04 - Who left

**Changed**
- Moderators can see which new members have already left Star Tech Dynamics: the new member list counts them, and a new "Who left" filter shows when each one left (or was kicked or banned), how long they stayed and how active they were while here.
- The new member list now explains its colours: what puts someone on red, yellow or green.

---

## 2.85 - 2026-11-04 - Fixes

**Fixed**
- The event roles form no longer renames a role whose name starts with a number when you save it unchanged (a "2 Seat Gunner" role stays "2 Seat Gunner"), and a role written without a count, like "Pilot Mk2", is refused instead of being cut short.
- The 🌱 New Member role now waits until you've accepted the server rules, like the welcome message.
- Discord's own "joined the server" message no longer counts as a new member's first post, so moderators can see who still needs a hello.

---

## 2.84 - 2026-11-04 - Timezones and activities

**Changed**
- Moderators see new members counted by the timezone and activities they picked in Onboarding, to plan ops and newcomer runs at times and in styles that suit them. The owner's server stats count every member by timezone too, show when people join and the best times for a newcomer op, and the owner can save either list as a spreadsheet. New members who didn't finish Onboarding are flagged so someone can help. Counts, dates and Onboarding picks only, never what anyone wrote or said.

---

## 2.83 - 2026-11-04 - New members, a closer look

**Changed**
- Moderators can now see each new member's total voice time and how many days they've been active in their first weeks, so they know who's settling in and who could use a hello. Never what anyone wrote or said.

---

## 2.82 - 2026-11-04 - New members

**Added**
- A **🌱 New Member** role for your first 3 weeks in Star Tech Dynamics, shown in its own group in the member list so everyone can spot new people and say hello. It comes off by itself after 21 days and gives no permissions.
- For moderators: `/new-members` lists who joined lately, whether they've posted or been in voice yet, and who has already reached out, so new members get a hello without five people DMing them at once.

**Changed**
- In the owner's server stats, members who join through an invite another member made now count as a **Member referral**, with the top referrers named, instead of an unknown invite.

---

## 2.81 - 2026-11-04 - Moderation counts

**Added**
- The owner's server stats now count moderation from Discord's audit log: bans, kicks, timeouts, messages removed by moderators or bots, and AutoMod's actions, compared with the month before so a sudden rise stands out. Only the numbers are shown.

---

## 2.80 - 2026-11-04 - Server stats

**Added**
- The bot now keeps a few server-wide numbers for the owner, so Star Tech Dynamics can see what's working: joins and leaves (and which invite link brought each new member), how many members are active each week, when people are on, which channels are busy, and how many come to each event. It keeps counts and which days each member was active, never what anyone writes.
- Event attendance: being in the event's voice channel or Ops for 30 minutes or more while the op runs counts as coming.

---

## 2.79 - 2026-11-04 - Poll pings

**Added**
- A **Polls** button in the Pings panel of the role picker: get pinged when there's a new poll. **Everything** includes it.

---

## 2.78 - 2026-11-03 - Easier op roles

**Changed**
- Organizers: an **Edit roles** button on each op card (and `/event-roles` with just the event) opens a form with one role per line, already filled in with the current roles. Change a line, add one or delete one, then save - no more typing every role in one line.
- Roles can be written however comes naturally: `Miner 6`, `Miner: 6`, `Miner x6` or `6 Miners`. Leave the form empty for no roles (people just press Join).

---

## 2.77 - 2026-10-30 - A big round of fixes

**Changed**
- `/set-scanner-channel` is now for admins (Manage Channels). Anyone can still check for deals with `/scan-now`, and scanner channels already set keep working.
- Welcome-back messages have a "Stop welcome-back messages" button (and "Turn them back on"). They're paused until the bot has 30 days of voice history (late November), so nobody gets one after only a few days away.
- `/intro` lists only the commands everyone can use, and the owner's preview commands no longer show in your command menu.
- `/marketplace-history` charts one currency and unit at a time, labels the chart with it, and says how many price changes in other currencies were left out.
- Rank-up posts show XP (Ops time counts double) instead of calling it voice time.

**Fixed**
- Op cards: a regular who left the server is no longer signed up each week; a reminder Discord refuses is tried again a minute later; the start ping works with a long voice channel name; ops that repeat on some days say "5 days a week", not "Every day".
- Buttons on op cards, role panels and DMs now tell you when something goes wrong, instead of leaving you on "thinking...".
- Two quick clicks on a one-at-a-time role panel (like Colors) no longer leave you with two of its roles.
- Rank and veteran roles keep working if staff rename them, and the bot never hands out a look-alike role with the same name.
- A new member can no longer get the welcome message twice, and anniversary messages only mention the veteran role when it was really given.
- Price and restock alerts no longer go off on another commodity whose name contains yours (a Gold alert on Golden Medmon).
- Marketplace alerts: a listing posted between setting the alert and its first check is announced, not skipped; a minimum quality above the maximum is refused with a reason.
- Stock alerts use your saved default ship, and say why when there's no cargo-fit estimate.
- `/inventory-sell` and `/inventory-post-now`: lowering a minimum with `/inventory-set-minimum` and retrying the custom-price form now works, and a form sent after the screen timed out says so.
- Setting a minimum, cancelling a post, turning the scanner off and reporting a hedge no longer show "did not respond" when the bot is busy.
- Deleting a listing: if UEX took the delete but the bot couldn't check it, you're told that instead of "Couldn't delete", and the job is held for `/inventory-confirm-sale`. `/inventory-cancel-post` no longer offers a post UEX never confirmed.
- `/negotiation-alerts` no longer blames your UEX key when UEX is down or slow; linking your account says exactly where your key is used.
- Routes: commands that find nothing describe your saved settings correctly; route tracking's reroute no longer waits on a slow UEX, says when only the best-paying buyers were checked, and shows "0.4 Gm away", not "0 Gm away"; Track this route copies the whole route even from its second part; old route pages keep their last lines.
- `/ship-parts-finder` and `/ship-loadout` work inside a thread; a long parts list continues below the message instead of becoming a .txt file; Refresh during a slow load no longer leaves dead menus; a short wiki outage no longer blanks part stats for a day.
- `/ship-loadout`: Budget now prefers guns that get through heavy-fighter armor for an empty slot, a long "Keeping stock" list splits over pages, and "Add all" clears parts an earlier profile added in slots the new one keeps stock.
- Configure crafting: no "Pick every quality" for a material with no quality, no "0% better", "Your craft" always kept when the reply is long, and sub-assembly choices named in the menu.
- Blueprint shopping list: a double click saves once; plans name their materials and qualities; one line per material per patch, sorted by name; Add and `/blueprint-list` work in a thread; an old list's buttons point you to the current one.
- `/blueprint-search material:` keeps Configure crafting on blueprints unlocked by default right after a patch.
- `/ingame-item-finder` says prices are "cached up to 24h" rather than at most 24h old.

---

## 2.76 - 2026-10-30 - Op cards you can count on

**Fixed**
- Op cards in #📅events keep their @Org Events mention; it used to disappear a few minutes after the card was posted.
- An op card Discord fails to post is posted again a few minutes later, instead of never.
- Pushing back an op that's running late keeps everyone signed up and tells them the new time, instead of starting an empty card.
- An op deleted or cancelled while the bot was restarting now closes its card and tells the people on it, instead of reminding them an hour before.
- Starting an op early keeps its card running.
- The reminder before an op now says how long is really left ("starts in 25 minutes"), and moving an op's time inside the last hour no longer pings you twice.
- A big op with more than 100 people signed up now pings everyone when it starts, moves or is cancelled.
- Picking New Pilot again no longer pings the Mentors again.
- The Activities menu clears after each pick, so adding an activity no longer removes ones you already had.

---

## 2.75 - 2026-10-30 - Name colors

**New**
- Pick the color your name shows in text channels from the new Colors panel in #🙋‍♂️pick-your-roles: ten colors, one at a time. Pick yours again to go back to no color.

---

## 2.74 - 2026-10-30 - Finding your ship

**Fixed**
- Typing the ship you're bringing on an op card now finds it however you write it: "aurora mr", "hercules c2", "drake cutlass" or "hornet mk2". When a name fits several ships, pick yours from a list.

---

## 2.73 - 2026-10-30 - Sign up for ops

**New**
- Every op now gets a card in #📅events: when it starts in your own time, where, and who's coming. Pick a role (or just Join), say Maybe, or Leave - all from the card.
- A full role puts you on its wait list, and you get a DM if a spot opens.
- Say which ship you're bringing, and sign up for a weekly op every week with one button.
- You get a ping an hour before an op you've signed up for, and another when an organizer starts it.

---

## 2.72 - 2026-10-30 - A better first hello

**Changed**
- New members' welcome message now shows where to say hi, where upcoming ops are posted, where to pick your roles and where the rules are, before the bot commands.

---

## 2.71 - 2026-10-30 - Streams and videos

**New**
- A new ping on the Pings panel, Streams & Videos: get pinged when someone from Star Tech Dynamics goes live or posts a new video.
- Say hello in #👋welcome: our mentors now hear about every first post there, so someone will say hi back.

---

## 2.70 - 2026-10-30 - Every ping at once

**New**
- The Pings panel has an Everything button: one press and you're pinged for all announcements. Press it again to turn them all off.

---

## 2.69 - 2026-10-30 - Pick your own roles

**New**
- Pick your roles: the role panels let you choose your activities, your timezone, your experience and which announcements ping you - just press a button or pick from the list. Press again to take one off.

---

## 2.68 - 2026-10-29 - Veteran roles and welcome backs

**New**
- Veteran roles: each server anniversary now gives you a role for your years with Star Tech Dynamics - 1-Year Veteran, 2-Year Veteran and so on. Members already past an anniversary have theirs now.
- Anniversary messages now name your new veteran role, and the DM points you to the server's next event, at your own local time.
- Welcome back: come back to chat or voice after a month or more away and the bot sends you a quick welcome back, with the next event.

---

## 2.67 - 2026-10-26 - Voice ranks

**New**
- Voice ranks: time in voice with others earns ranks, from Cadet (1 hour) to Admiral (1,000 hours), with a role and an announcement in the bot channel at each promotion. Time in the Ops channels counts double, up to 5 hours a day count, and it never needs a microphone or reads any audio.
- Ops ranks: attending ops (3 or more people in the Ops channels for 30 minutes or more) earns Operator, Veteran Operator, Op Specialist and Wing Commander.
- `/rank` - Your rank or another member's: progress to the next one, time in voice, this week, and ops attended.
- `/rank-leaderboard` - The most time in voice this week, this season or all time, or the most ops attended.

---

## 2.66 - 2026-10-17 - Sellability ratings that didn't really crash

**Fixed**
- `/liquidity-rank`, `/liquidity-trends` and the daily digest - Some items (Ouratite, Gold, Aslarite and others) dropped to 0/100 overnight even though they were still selling: UEX stopped reporting how many people were selling them. Those items now keep their last real rating until UEX reports it again, and the false drops are gone from their history.

---

## 2.65 - 2026-10-14 - Fire rate in loadouts

**Changed**
- `/ship-loadout` - Each gun now shows its fire rate (rpm) beside DPS, alpha and projectile speed, compared with your stock gun's, as `/ship-parts-finder` already did.

---

## 2.64 - 2026-10-14 - A welcome for new members

**New**
- When you join Star Tech Dynamics, the bot now sends you a short welcome with a few commands to get you started and the channel to use them in.

---

## 2.63 - 2026-10-14 - Server anniversaries

**New**
- On the day you joined Star Tech Dynamics, at the time you joined, the bot now sends you a short anniversary message and marks it in the bot channel. Don't want them? Press "Stop anniversary messages" under the message.

---

## 2.62 - 2026-10-07 - Ship part crafting stats

**Fixed**
- `/blueprint-search` - Configure crafting now shows what material quality does for most ship parts (shields, coolers, power plants, quantum drives and more). Before, every stat said "the exact effect isn't published" and "Your craft" stayed empty. The FR-86 at qualities 947/1000/1000 now reads Integrity 18% better, Max. Shield Strength 21% better.
- `/blueprint-search` - Once you've picked every quality, "Your craft" no longer asks you to pick every quality. A stat the wiki gives no figure for (like a power plant's power pips) now says so.

---

## 2.61 - 2026-10-07 - What does this ore craft?

**New**
- `/blueprint-search material:` - Pick an ore or mineral to see every blueprint it's used in that you can actually get (from a contract, or unlocked by default). A button per category (armor, guns, ship parts), armor grouped into sets, and pages for the long lists. Pick a blueprint to open its usual reply, with where to get it, Configure crafting and Mine.

---

## 2.60 - 2026-10-07 - An easier-to-read loadout

**Changed**
- `/ship-loadout` - Laid out in sections: the total cost and power pips up top, then each upgrade with what it changes (`546 → 684` DPS) and its shop right under it, then the slots that keep their stock part, each reason said once. A big ship fits on one page more often (the Polaris did take two).
- `/ship-loadout` - Guns now show their projectile speed beside DPS and alpha, compared with the stock gun's (`1,480 → 1,184` m/s). It's shown to help you judge, not used to pick.

**Fixed**
- `/ship-loadout` - The header said ties go to the cheaper part. Ties actually go to the tougher part first, then the cheaper one; it now says so.

---

## 2.59 - 2026-10-04 - Clearer crafting choices

**Changed**
- `/blueprint-search` - Configure crafting now shows each material with what its quality does. Before you pick, you see the range ("11% worse at 363 → 40% better at 1000") and the best the craft can reach; after, each material's effect and your craft's totals. Each quality menu says what that quality does and keeps showing your pick.

---

## 2.58 - 2026-10-04 - Tracked routes keep their details

**Fixed**
- `/multi-stop-route` - Track this route copies the whole route into its tracking thread again. Since 2.57 the thread only had the leg-by-leg buttons.

---

## 2.57 - 2026-10-04 - Easier-to-read multi-stop routes

**Changed**
- `/multi-stop-route` - Each route now reads top to bottom: profit and ROI first, then one section per leg with its cargo, its own profit, and its own warnings right under it, instead of one long list at the bottom. A station's container limit or missing loading dock is said once, by name. Refuel and repair stops are no longer listed, and the small print is down to what you can act on.

---

## 2.56 - 2026-10-03 - Where the contracts are

**Changed**
- `/blueprint-search` - When every contract is in one star system, it now stands out under the blueprint's name ("Every contract is in Nyx") instead of hiding in the small print. Otherwise each contract giver shows its system beside its name when all its contracts are in one.

---

## 2.55 - 2026-10-03 - Easier-to-read lookups

**Changed**
- `/blueprint-search` - A cleaner layout: headings, divider lines, and each contract's name in bold with its details in small print below. What every contract shares - the reward pool, the star system, a giver's rank - is said once instead of on every line.
- `/blueprint-search` - The crafting details moved behind the **Configure crafting** button, which now sits beside a short Crafting line. The blueprint ID and the long game build number are gone.
- `/ingame-item-finder` - A cleaner layout with the answer first: the nearest shop and the cheapest. When every shop in a star system charges the same, the price is said once and the shops share a line.

---

## 2.54 - 2026-10-03 - Guns that hurt heavy fighters

**Changed**
- `/ship-loadout` - A recommended gun now has to get through heavy-fighter armor. Since 4.7, rounds below a ship's armor threshold do nothing to it, and the S3 Mantis's 32-damage rounds bounce off every heavy fighter. S3 wing guns on ships like the Avenger Titan and Gladius now get the M5A Cannon instead of the Mantis, and the Gladius's stock nose Mantis gets replaced too. The line says when stock can't get through.
- `/ship-loadout` - Budget only buys a gun that beats your stock one by the same rules and loses no DPS. It no longer suggests a cheap gun whose rounds bounce off, like the YellowJacket over a Deadbolt I, and it can now suggest a gun with the same DPS that hits harder, like the AD4B on the Avenger Titan's nose.

---

## 2.53 - 2026-10-03 - Sharper loadout picks

**Fixed**
- `/ship-loadout` - A gun slot no longer says "stock is already the best pick" when a sold gun beats the stock one by the alpha rule (within 5% DPS, more alpha).
- `/ship-loadout` - When parts tie on their main stat, like the 7SA Concord, 6SA Arbiter and 5SA Rhada shields (all 3,000 shield HP), the better grade wins - faster shield regen, tougher component - instead of whichever shop was nearer or cheaper. Budget still picks the cheapest.
- `/ship-loadout` - Budget no longer suggests buying a shop copy of the part you already have.
- `/ship-parts-finder` - Without a location, parts no longer say "distance unknown".

---

## 2.52 - 2026-10-03 - Alerts that arrive

**Fixed**
- `/alert-add`, `/stock-alert-add` and `/marketplace-alert-add` - An alert set to DM you now reaches you even with your DMs closed: it's posted in the channel you set it in, pinging only you. Before, it was lost, and a price alert was used up without ever arriving.
- `/marketplace-alert-add` - A new alert no longer announces the listings that were already up as "new" - only listings posted after you set it.
- `/test-dm` - No longer mentions an option that no longer exists.

---

## 2.51 - 2026-10-03 - Deleted means gone

**Fixed**
- Personal inventory relisting, `/inventory-cancel-post` and `/marketplace-delete-listing` - After deleting a listing, the bot checks UEX actually removed it before relisting, releasing your stock or saying it's deleted. If UEX still shows it, the bot says so, keeps tracking it so a sale still counts, and pauses relisting it until you sort it out.

---

## 2.50 - 2026-10-03 - No surprise pings

**Fixed**
- Alerts posted in a channel - Only ping you, the alert's owner. A Marketplace listing whose title or seller name contained @everyone, a role or someone else's name could have pinged them too.
- The bot never pings @everyone, @here or a role, whatever text ends up in its messages.

---

## 2.49 - 2026-10-02 - Deletes that delete

**Fixed**
- Personal inventory relisting, `/inventory-cancel-post` and deleting a Marketplace listing - The bot now sends deletes to UEX as real (production) deletes, the likely reason they didn't work. Before, UEX said the delete worked but the listing stayed up, so a 48h relist couldn't post the lower-priced copy and told you the item had no listing when the old one was still live. 2.51 makes the bot check it.

---

## 2.48 - 2026-10-02 - Your missile racks stay

**Changed**
- `/ship-loadout` - Keeps your ship's own missile racks instead of swapping them for racks with fewer, bigger missiles, like the Cutlass Black's 4x S2 racks becoming 1x S4. More missiles or bigger ones is your call. A rack slot that comes empty still gets a recommendation.

---

## 2.47 - 2026-10-02 - Idle loadouts with a location

**Fixed**
- `/ship-loadout` - A loadout made with a location now greys out its buttons once it's been left idle, the same as one made without a location, and says how to get it back. Before, its buttons kept looking live but no longer answered. Done still removes it either way.

---

## 2.46 - 2026-10-02 - Browse parts from anywhere

**Changed**
- `/ship-parts-finder` - Location is optional now. Give it and each shop shows how far it is from you; leave it out and the parts are listed the same way, just without distances.

---

## 2.45 - 2026-10-02 - Every ship's parts

**Fixed**
- `/ship-parts-finder` and `/ship-loadout` - Work for the 12 ships the Star Citizen Wiki lists twice under one name, like the Cutlass Black, Carrack, Polaris, Hammerhead and Idris-P, instead of saying their parts aren't available. They use the standard ship, not a special edition.

---

## 2.44 - 2026-10-01 - Done with a loadout

**Added**
- `/ship-loadout` - A Done button removes the loadout message once you're finished with it, even after its other buttons have greyed out from sitting idle or a bot restart. Anything you added to your shopping list stays there.

---

## 2.43 - 2026-10-01 - Turret guns in ship loadouts

**Fixed**
- `/ship-loadout` - Recommends guns for turrets it used to leave out: manned turrets, and remote turrets whose gimbals the game locks. The Idris-M now lists all 22 of its turret guns, and the Perseus, Constellation Andromeda and Redeemer gain their manned-turret guns.

**Changed**
- `/ship-loadout` - Between two guns within 5% DPS of each other, the one with more alpha damage wins, not only on an exact tie.

---

## 2.42 - 2026-10-01 - Better weapon picks in ship loadouts

**Changed**
- `/ship-loadout` - Never recommends a scattergun, and replaces one a ship comes with. When two guns do the same DPS, the one with more alpha damage wins, and every gun line shows both, like "1,266 DPS / 84.4 alpha".
- `/ship-loadout` - Always keeps a ship's stock point-defense turrets (PDCs): they shoot down incoming missiles and never run out of ammo.

---

## 2.41 - 2026-10-01 - Recommended ship loadouts

**Added**
- `/ship-loadout` - Pick a ship and get a recommended part for every slot: Balanced, Stealth, Tank or Budget, with buttons to switch. Each line shows the part, how it compares with the stock one, its price and shop, or says to keep the stock part when nothing sold beats it. Guns stay in the ship's own gimbals. Stealth picks the lowest EM signature. Shows the total cost and the loadout's total power pips. "Add all to shopping list" adds every purchase to your private ship parts list. Add a location and ties go to the nearest shop.
- `/ship-parts-finder` - A "Recommend a loadout" button opens the same loadout for the ship and location you're browsing.

**Changed**
- `/ship-parts-finder` - Ships the Star Citizen Wiki lists twice under one name, like the Cutlass Black, Carrack and Polaris, now say so instead of reporting no slots. Their parts aren't available yet.

---

## 2.40 - 2026-10-01 - Suspicious prices flagged

**Added**
- `/best-route`, `/mixed-routes`, `/multi-stop-route` and `/intelligence-brief` - A route warns when its buy or sell price is 4x or more off the typical price (the median of 3 or more other terminals) for that commodity. It could be a real deal or a UEX data error, so check before you fly. This would have caught UEX once listing Fresh Food at 2,614 instead of about 21,614.

---

## 2.39 - 2026-10-01 - Misspelled ores understood

**Fixed**
- `/where-to-mine` and `/refinery-advisor` - A misspelled ore sent without picking a suggestion, like "Quantanium", finds the right one instead of failing. A typo that could be two different ores still asks you to pick.

---

## 2.38 - 2026-10-01 - Pick listings by name

**Changed**
- `/marketplace-listing` - Pick one of your listings, favorites or deals from a list by name, instead of typing its id. Typing an id still works.
- `/marketplace-delete-listing` - Pick one of your own listings from a list by name.
- `/marketplace-search`, `/my-favorites` and `/my-negotiations` - A "Show details for…" menu under the results shows any listing in full, privately.

---

## 2.37 - 2026-10-01 - Prices for the commodity you named

**Fixed**
- `/price` - Shows only the commodity you named. Gold, Diamond and Carbon showed another commodity's higher price: Gold's top sell was Golden Medmon's 71,000, against Gold's own ~31,000.
- `/best-route` - Tin and Jaclium get their own routes, not Astatine's or Jaclium (Ore)'s.
- `/refinery-advisor` - Gold (Ore)'s sell price is Gold's own, not Golden Medmon's.
- Price and stock alerts - A Gold alert no longer goes off on Golden Medmon's price or stock.
- `/trending`, `/top-routes` and `/commodity-history` - Each commodity uses only its own prices.

**Changed**
- `/price`, `/best-route` and `/commodity-history` - A name that matches several commodities, like "Gol", asks which one you mean.
- `/price` - Says so in a line of text when no terminal buys or sells the commodity, instead of an empty card.

---

## 2.36 - 2026-10-01 - Refinery prices for every ore

**Fixed**
- `/refinery-advisor` - Shows a sell price for Taranite, Lindinium, Savrilium, Torite and Aslarite, which had none.
- `/refinery-advisor` - A negative yield bonus reads "-3%", not "+-3%".

---

## 2.35 - 2026-10-01 - Inventory listings tracked again

**Fixed**
- `/inventory-sell` - Listings you've posted are checked, repriced and reported on again. Since September 30 the
  bot stopped at the first listing that had gone live on UEX, so none of it happened.
- `/marketplace-listing`, `/marketplace-delete-listing`, `/inventory-cancel-post`, `/my-favorites`, `/my-negotiations`
  - No longer fail on a listing that's live on UEX.

---

## 2.34 - 2026-09-30 - Risky hedges are labelled

**Fixed**
- `/best-route`, `/top-routes` - A "Hedge:" line now shows the ⚠️ cargo risk of what it suggests, e.g. "⚠️ Cargo
  risk: restricted in some jurisdictions". Since 2.33 a hedge can be any cargo, illegal goods included, and it had no
  label.
- Route tracking threads - The "this could fill it" suggestion after a short purchase, and the other cargo in a backup
  route, carry the same label.

---

## 2.33 - 2026-09-30 - Risk tolerance removed

**Removed**
- `/set-trading-preferences` `risk-tolerance` - Gone. Almost nobody used it, and Low and Medium left out the same
  goods, the illegal ones. Route suggestions no longer leave out any cargo for being risky.
  - Routes still label risky cargo with ⚠️, e.g. "⚠️ Cargo risk: restricted in some jurisdictions", so you can see
    what you'd be hauling before you pick a route.
  - A risk tolerance you saved before is simply no longer used. Your other saved preferences are unchanged.

---

## 2.32 - 2026-09-30 - Fix a trade, price every stack

**Added**
- `/trade-log` - A menu under your list removes a wrong entry. To correct one, remove it and log it again.
- `/inventory-sell` - "Enter a custom price..." works for any number of stacks, with a price for each (five per form).
  A button lets you set the next five or change a price without starting over.

**Changed**
- `/trade-log-add` - The commodity and terminal options autocomplete.

---

## 2.31 - 2026-09-30 - One place for your ship

**Removed**
- `/set-default-ship`, `/clear-default-ship` - Your default ship is now set with `/set-trading-preferences ship:`,
  alongside your other saved defaults. Choose "No default ship" in its list to clear it. Your saved ship is unchanged.

**Changed**
- Every "set a default ship" hint now points to `/set-trading-preferences`.

---

## 2.30 - 2026-09-30 - Clearer wording

**Changed**
- `/price` - The footer only explains the markers actually shown on that reply, and says prices update every 30 min.
- `/liquidity-rank`, `/liquidity-trends`, the daily digest - Call the score the Sellability Rating, as everywhere else.
- `/set-digest-channel`, `/digest-disable` - Hidden from members without the Manage Server permission, who couldn't
  use them anyway.

**Fixed**
- `/best-route` - When UEX has no route data for a commodity, the profit percentage is now labelled ROI (profit per
  aUEC spent), which is what it always was.
- Route lists - Distances are written "Gm" everywhere.
- Daily digest - No more "just now ago".
- `/ship-parts-finder` - A failed ship lookup explains what happened instead of showing an error code.

---

## 2.29 - 2026-09-30 - Fewer route commands

**Changed**
- `/top-routes` - Now has `origin` and `destination` options. Set `origin` for routes starting where you are (what
  `/routes-from` did), both for routes between two terminals (what `/route-on-the-way` did), or just `destination`
  for routes ending somewhere.
- `/multi-stop-route` - Now has an `origin` option to start the chain where you are (what `/route-from-multi` did).

**Removed**
- `/routes-from`, `/route-on-the-way` and `/route-from-multi` - Folded into the two commands above, with the same
  results.

---

## 2.28 - 2026-09-30 - Nearby means nearby

**Changed**
- Route tracking threads - After a sell-side shortfall, the suggested buyer is now really nearby: in the same star
  system and within 25 Gm, and the thread says how far it is. If nothing that close buys it, the thread says so.
- `/ship-parts-finder` - Your shopping list now shows each part's cheapest shop and price right now, every time it's
  drawn, plus what it cost when you locked it in if that changed. "Refresh list" updates the prices.
- `/refinery-advisor` - Says how often its data updates (yield bonuses every 24h, sell prices every 30 min) instead of
  calling it live, and says when UEX didn't answer instead of showing no data.

---

## 2.27 - 2026-09-30 - Saved preferences, said plainly

**Changed**
- `/intelligence-brief` - Its route suggestions now use your saved `/set-trading-preferences` defaults (budget,
  space-only, capital-ship access, auto-load-only, system and risk tolerance), like every other route command. Its
  own budget and space-only options still win when you set them.
- Every route command - The footer lists the filters shaping the results, and marks the ones that came from your
  saved preferences "(saved)". `/mixed-routes`, `/multi-stop-route` and `/route-from-multi` used to leave out a
  saved auto-load, system or risk filter.
- `/set-trading-preferences`, `/my-trading-preferences` - Now say which commands each default really applies to.
  Several named the wrong ones.

**Fixed**
- `/my-trading-preferences` - No longer says your default ship may have been renamed when UEX's ship list just
  didn't load.

---

## 2.26 - 2026-09-30 - Route results in one message

**Changed**
- `/top-routes`, `/routes-from`, `/route-on-the-way`, `/best-route`, `/mixed-routes`, `/multi-stop-route`,
  `/route-from-multi` - Results now arrive as one message showing a route at a time, instead of a message per
  route. Use ◀ ▶ to page through them (only whoever ran the command can), and **Track this route** to track the
  one showing (anyone can). Every route can now be tracked, not just the first five.

---

## 2.25 - 2026-09-30 - Pick from a list; linking checks your key

**Changed**
- `/inventory-set-minimum`, `/inventory-remove`, `/inventory-post-now` - Pick the stack from a list of your own
  stacks instead of looking up its number in `/inventory` first.
- `/inventory-confirm-sale`, `/inventory-cancel-post`, `/inventory-resolve-floor` - Pick the listing from a list,
  showing only the ones that command can act on.
- `/link-uex-account`, `/uex-account-status` - Now say that a linked account appears on the server's `/leaderboard`,
  and how to come off it.

**Fixed**
- `/link-uex-account` - Checks your key with UEX before saving it. A wrong key is no longer "linked" only to fail
  later, and the confirmation names the UEX account it belongs to.

---

## 2.24 - 2026-09-30 - Choose where alerts arrive

**Changed**
- `/alert-add`, `/stock-alert-add`, `/marketplace-alert-add` - All three now have the same `delivery` option: **DM me**
  (the default) or **Post in this channel and ping me**. Price alerts used to only post in the channel, and
  Marketplace alerts only DM. Alerts you already have keep arriving where they did.
- `/stock-alert-add` - The `scope` option is now `delivery`, and new restock alerts are DMs unless you pick the channel.
- `/alert-list`, and each alert's confirmation - Now say how often each type fires (a price alert once, restock and
  Marketplace alerts every time) and where each of your alerts arrives.

---

## 2.23 - 2026-09-30 - Risk tolerance now works

**Fixed**
- `/set-trading-preferences` `risk-tolerance` - It now does what it says. It used to be saved but ignored.
  - **Low** leaves illegal, explosive, volatile and buggy goods out of route suggestions.
  - **Medium** leaves out illegal and buggy goods.
  - **High** (the default) leaves out nothing.

  It applies to `/top-routes`, `/routes-from`, `/route-on-the-way`, `/mixed-routes`, `/multi-stop-route`,
  `/route-from-multi`, `/diminishing-returns`, and every "Hedge:" suggestion. If it leaves nothing, the reply says so.
- `/best-route` - Still shows the commodity you ask for, but says when it's outside your risk tolerance.

---

## 2.22 - 2026-09-29 - Expired buttons look expired

**Changed**
- Buttons and menus - Once they stop working, they now grey out instead of looking usable. Before, clicking one
  just showed "This interaction failed". Run the command again for fresh ones.
- `/blueprint-search` - The Configure crafting menu now closes after 10 idle minutes instead of 15.

---

## 2.21 - 2026-09-29 - No more endless "thinking…"

**Fixed**
- Every command, button and form - If something goes wrong on the bot's side, you now get a message saying so,
  instead of the bot "thinking…" forever or a button that seems to do nothing.
- `/ship-parts-finder` - If a category's parts fail to load, the browser stays up and asks you to pick it again,
  instead of showing the previous parts or replacing the browser with an error.
- `/ship-parts-finder`, `/blueprint-list` - Using them twice in quick succession no longer creates two private
  threads.

---

## 2.20 - 2026-09-29 - Listing ids and tidier lists

**Changed**
- `/marketplace-search`, `/my-favorites`, `/my-negotiations` - Each listing now shows its listing id, the number
  `/marketplace-listing` and `/marketplace-delete-listing` ask for. (`/my-favorites` used to show a different number
  that no command accepted.)
- `/uex-trades` - Trade dates now show as real dates in your own time zone, not raw numbers.
- `/trade-log` - `limit` now goes from 1 to 50.

**Fixed**
- `/my-favorites`, `/my-negotiations`, `/trade-log`, `/uex-trades` - A long list no longer makes the command fail;
  it shows as many entries as fit and says how many more there are.
- `/uex-trades` - No longer tells you your linked key may be invalid when UEX is just having a temporary problem.

---

## 2.19 - 2026-09-29 - Alerts that can actually fire

**Changed**
- `/alert-add`, `/stock-alert-add` - The commodity has to be a real tradeable one now. A typo used to create an alert
  that could never go off; now it's refused with suggestions ("Did you mean **Laranite**?").
- `/stock-alert-add` - When several terminals restock at once, including when a new alert finds stock straight away,
  you get one message listing them cheapest first, instead of a separate ping for every terminal.

---

## 2.18 - 2026-09-29 - Ship Parts Finder doesn't hang on a slow wiki

**Fixed**
- `/ship-parts-finder` - When the Star Citizen Wiki is slow or down, picking a category could leave the browser
  loading forever. The list now appears within about 45 seconds either way; any parts the wiki didn't answer for are
  listed without their stats, with a note saying so, and fill in if you try again a few minutes later.

---

## 2.17 - 2026-09-29 - Route lists survive a UEX hiccup

**Fixed**
- `/trending`, `/top-routes`, `/routes-from`, `/route-on-the-way` - These are refreshed every 45 minutes. If UEX
  failed partway through a refresh, the lists used to be quietly replaced with an incomplete version. Now a refresh
  that misses more than a tenth of commodities keeps the previous, complete lists instead. When a partial list is
  shown, the footer says so ("partial refresh: 3 of 159 commodities couldn't be fetched"), and a "nothing found"
  reply says some routes may be missing.

---

## 2.16 - 2026-09-29 - Ship Parts Finder: pick up where you left off

**New**
- `/ship-parts-finder` - The browser now has a **↻ Refresh** button. If you step away and the dropdowns stop
  responding, tap it to bring the browser back on the same ship and category, without running the command again.
  After 30 minutes idle the browser now greys out and says so, instead of looking usable. Your locked-in parts were
  never affected.

---

## 2.15 - 2026-09-29 - Charts and suggestions stay quick

**Fixed**
- `/liquidity-trends`, `/marketplace-history`, `/commodity-history`, `/diminishing-returns` - Drawing a chart
  no longer pauses every other command while it renders.
- Ship, commodity, ore and Marketplace category suggestions (`/set-default-ship`, `/price`, `/where-to-mine`,
  `/refinery-advisor`, `/marketplace-post` and others) no longer go blank for a while when UEX is slow.
  If UEX doesn't answer in time you get no suggestions right away, and they're ready a moment later.

---

## 2.14 - 2026-09-29 - Route commands say why nothing came back

**Changed**
- `/best-route`, `/top-routes`, `/routes-from`, `/route-on-the-way`, `/mixed-routes`, `/multi-stop-route`,
  `/route-from-multi`, `/diminishing-returns` - When nothing is found because of a filter from your saved
  `/set-trading-preferences` (auto-load-only, a star system, space-only or capital-ship access), the message now
  names that setting and how to override it, instead of just "nothing found right now".
- The same route commands no longer tell you to "set a default ship" when you already have one. They now say
  when your saved ship no longer matches one of UEX's ships, or when UEX's ship list didn't load.
- `/mixed-routes` - Its "nothing fits" message now says auto-load is checked at both ends of the route, not
  just the origin, matching what it actually checks.

---

## 2.13 - 2026-09-28 - Scanner off switch, quality and currency fixes

**New**
- `/scanner-status` - Now has a **Turn off** button, the first way to stop Raw Materials Deal Scanner alerts.
  `/set-scanner-channel` turns it back on.

**Fixed**
- `/marketplace-search`, `/marketplace-alert-add` - Quality filters now use the same 0-1000 scale as in-game
  quality, and reject numbers outside it. They used to say 0-100, which made a filter like "at least 80" match
  almost everything.
- `/alert-list` - A Marketplace alert with no maximum quality now shows "0-1000", not "0-100".
- `/marketplace-movers` - Prices show each item's own currency (UEC, WIF or MGS) instead of always "UEC".
- Price, restock and Marketplace alerts, deal scanner posts and negotiation DMs are no longer lost when Discord
  has a brief hiccup. They're retried on the next check. A negotiation message too long for a Discord DM now
  arrives trimmed, with a pointer to read the rest on UEX.

---

## 2.12 - 2026-09-25 - Ship Parts Finder (ready for testing)

**New**
- `/ship-parts-finder` - Pick a ship and your location to browse every component slot on it: weapons, gun mounts,
  missile racks, power plants, coolers, shield generators, quantum drives and radar. Guns inside turrets get their
  own slots. Each slot lists only parts that really fit it and that a shop currently sells, ranked by the stat that
  matters most (quantum speed, power generation, DPS and so on), with the cheapest shop selling it, how far that
  shop is from you, and the part's key stats. Long lists page with Previous/Next. Lock parts into a private shopping list in your own thread, and remove
  them one at a time when you've bought them. Still being tested, so report anything that looks wrong.

---

## 2.11 - 2026-09-25 - Where to Buy a Ship

**New**
- `/where-to-buy-ship` - Find every in-game shop that sells a ship for aUEC, and every terminal that rents it,
  cheapest first. Rentals are grouped by star system and show the 1-day rate. Each line also says how long ago
  its price was last reported. The ship list only suggests ships you can actually buy or rent in-game. Listed
  under Ship & Cargo in `/intro`.

---

## 2.10 - 2026-09-23 - In-game Item Finder

**New**
- `/ingame-item-finder` - Find every shop currently selling a weapon, armor, ammo, or other in-game item,
  closest to a location you pick first. Each result shows where it is and its price. Shows up to 15 shops;
  the footer says how many more exist if there are extras.

---

## 2.9 - 2026-09-22 - /my-ship folded into /my-trading-preferences

**Changed**
- `/my-trading-preferences` - Now shows your saved ship's live cargo capacity (SCU), or a note if it no longer
  matches UEX's current ship list (renamed or removed), the same detail `/my-ship` used to show.

**Removed**
- `/my-ship` - Use `/my-trading-preferences` instead, which now shows the same ship detail alongside your other
  saved defaults.

---

## 2.8 - 2026-09-22 - Reroute suggestions when a sale falls short

**Changed**
- Route tracking threads - After you report a sell-side shortfall (the destination bought less than quoted), the
  thread now suggests a different terminal that still buys the unsold remainder, if one exists nearby. If none does,
  it says so instead of staying quiet. The existing buy-side hedge (suggesting a commodity to fill leftover cargo
  space) now also says so explicitly when nothing trades between your two terminals, instead of silently doing
  nothing.

---

## 2.7 - 2026-09-21 - Stock warnings and hedges on route lists

**Changed**
- `/top-routes`, `/routes-from`, `/route-on-the-way` - A route that would use **all** the stock or demand currently on
  record now shows the same warning `/best-route` does, and, if your ship has room left over (and your budget covers it),
  a `Hedge:` line suggesting another commodity for the same trip. A hedge only appears when a second commodity actually
  trades between those same two terminals, which is uncommon, so expect the warning far more often than the hedge line.
  Routes limited by your ship or budget are unchanged.

_Ref: b5ec596_

---

## 2.6 - 2026-09-21 - Pin mixed loads to a terminal, and 4-hop chains

**New**
- `/mixed-routes` `origin` and `destination` options - Show only the best mixed loads that start at a terminal you choose,
  end at one, or both, for example "the best load from where I'm standing." Terminal names autocomplete the same way
  `/route-from-multi`'s location does.
- `/multi-stop-route` and `/route-from-multi` `max-legs` option - Choose 4 hops instead of the default 3. It can find more
  profit when your budget allows, but takes about twice as long. Leaving it unset changes nothing.

**Changed**
- `/mixed-routes` - Its description now explains that it hedges against one item's stock or demand running short.

_Ref: d036daf_

---

## 2.5 - 2026-09-21 - Hedge reports in route tracking

**Changed**
- Route tracking threads - After you report a buy-side shortfall, the thread suggests one hedge commodity for the same trip.
  Press **Report** and enter how much you actually bought (and, optionally, the price). At the destination it asks whether
  you sold it. Your reports feed the bot's market data the same way tracked legs do.

_Ref: 2386e9a_

---

## 2.4 - 2026-09-21 - Stock warnings and hedges on /best-route

**Changed**
- `/best-route` - When a route would use **all** the stock or demand currently on record, it now warns you (if the real
  amount is lower when you arrive, your hold is left half empty) and, if your ship has room left over, adds a `Hedge:` line
  suggesting another commodity for the same trip. Nothing changes when your ship or budget is what limits the haul.

_Ref: 72941af_

---

## 2.3 - 2026-09-21 - Short route lists explain themselves

**Changed**
- `/top-routes`, `/routes-from`, `/route-on-the-way` - When fewer routes qualify than the list normally shows (for example
  with **auto-load-only** or a star-system filter on), the footer now says how many qualify, such as "only 3 routes currently
  qualify (this list shows up to 10)", instead of quietly showing a short list.

_Ref: 5f5b3ea_

---

## 2.2 - 2026-09-21 - Routes ranked by what you can earn

**Changed**
- `/top-routes`, `/routes-from`, `/route-on-the-way` - Routes are now ranked by the profit **you can actually earn** with your
  saved ship and/or budget, not by UEX's headline figure (which assumes unlimited cargo and cash). For example, a route
  listed at 54.5M profit needed 58M to run and would net only about 314k for a 1,440 SCU ship with a 2M aUEC budget, while
  a Corundum route listed at only 1.4M would net about 1.3M. Nothing changes until you have saved a ship or a budget.

_Ref: cb98740_

---

## 2.1 - 2026-09-21 - Refinery advisor

**Changed**
- `/refinery-advisor` - Refineries in the ore's own mining system now come first, and **every** refinery in that system is
  shown (up to 12) instead of a flat top 5. Before, the best yield could be in a system where you can't mine the ore at all
  (Quantainium's top yield is a Nyx refinery, but it is only mined in Stanton). Refineries outside the mining system are
  still listed, marked with a warning sign, and the footer explains why. When you enter several ores, refineries are judged
  against the star systems where **every** ore is mined, not where any one of them is. If no system mines all of them, it
  falls back to any of them and says so. An ore whose mining systems aren't known is left out of that judgement and named
  in the note.

_Ref: c34f469_

---

## 2.0 - 2026-09-21 - Blueprints

**New**
- `/blueprint-search` - Type a blueprint name (partial names and small typos are fine) and see which contracts award it, who
  gives them, and the drop chance where the Star Citizen Wiki has one. It also shows what it takes to craft the blueprint;
  the `craft_quantity` option (1-10,000) scales the material amounts. Buttons: **Configure crafting** (choose the required
  materials and their quality, with Previous/Next buttons if a recipe has more options than fit on one screen), **Add to
  shopping list**, and **Mine <ore>** (opens where-to-mine for that ore). If two different blueprints share a name, the bot asks which one you mean and shows each with its ID. Very long results are cut
  with "Showing X of Y contract groups" instead of failing, and blueprint data that doesn't line up (a partial download or a
  mix of game versions) is refused rather than shown. The data comes from the Star Citizen Wiki and is refreshed every 12
  hours.
- `/blueprint-list` - Opens your own private thread with one combined shopping list of the materials for every blueprint you
  have added. It has **Refresh list** and **Clear list** buttons that only you can use. Needs a server where the bot is
  allowed to create private threads. If the bot can't update your thread, it tells you instead of going quiet.

**Changed**
- `/intro` - The guide has a new Blueprints section listing the two commands above.

_Ref: 3c392a0_
