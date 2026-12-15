"""The Star Tech Dynamics Org Bank's rules and wording (the cog is bot/cogs/bank.py).

The ledger: the owner, moderators and Bankers log every deposit (aUEC, or items given a value
in aUEC and described), every run or sale that pays in (a gold run's crew and lead named), every
purchase and every hand-out. Nothing is ever deleted: a mistake is voided, and shown struck out.
The balance is the aUEC on hand; donated items are counted apart, at the value they were given.

Bank XP, from the ledger (voided entries don't count):
- a deposit: the square root of its aUEC (or value) / 1,000, rounded - 100k is 10, 1M is 32,
  10M is 100 - so turning up counts about as much as being rich;
- a run that paid in: RUN_XP each crew member, LEAD_XP its lead.

Access (roles the bot keeps right):
- unlocked, for good: UNLOCK_VOICE_MINUTES of voice with others in all, or an op attended;
- Bank Access: unlocked and active - ACTIVE_MINUTES of voice or time at an op in the last
  ACTIVE_DAYS - or a Contributor;
- Contributor: a deposit, or a run flown or led, in the last CONTRIBUTOR_DAYS.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta

UNLOCK_VOICE_MINUTES = 5 * 60
ACTIVE_DAYS = 30
ACTIVE_MINUTES = 10
CONTRIBUTOR_DAYS = 60
RUN_XP = 50
LEAD_XP = 100
BOARD_DEPOSITS = 8      # deposits on the text board
BOARD_TOP = 5           # top contributors on it, by Bank XP
BOARD_DEPOSITS_DRAWN = 5  # deposits in the board's picture
CREW_SHOWN = 6          # crew named on a run's line; the rest are counted
LEDGER_LINES = 15       # entries /bank ledger shows

ACCESS_ROLE, CONTRIBUTOR_ROLE, BANKER_ROLE = "Bank Access", "Contributor", "Banker"
DEPOSIT, RUN, SPEND, HANDOUT, ADJUST = "deposit", "run", "spend", "handout", "adjust"
LEADERBOARD_SIZE = 20

# Bank ranks, from lifetime Bank XP (entry 174): permanent, a role each, a shout-out on the way up.
BANK_RANKS = (("Bank Runner", 50), ("Treasury Crew", 250), ("Vault Keeper", 750), ("Quartermaster", 2_000),
              ("Financier", 5_000))
RUN_KINDS = {"gold": "🪙 Gold run", "mining": "⛏️ Mining op", "salvage": "♻️ Salvage op",
             "trading": "📦 Trading run", "bounty": "🎯 Bounty op", "sale": "💱 Sale"}
TIME = "%Y-%m-%d %H:%M:%S"


@dataclass
class Entry:
    id: int
    kind: str
    at: datetime
    amount: int
    member_id: int | None = None
    items: str | None = None
    run_kind: str | None = None
    note: str | None = None
    crew: dict[int, bool] = field(default_factory=dict)   # user_id -> led it
    voided: str | None = None                              # the reason, once voided


def deposit_xp(amount: int) -> int:
    return round(math.sqrt(max(0, amount) / 1000))


def entry_xp(entry: Entry) -> dict[int, int]:
    """The Bank XP one entry gives, by member."""
    if entry.voided:
        return {}
    if entry.kind == DEPOSIT and entry.member_id:
        return {entry.member_id: deposit_xp(entry.amount)}
    if entry.kind == RUN:
        return {uid: LEAD_XP if lead else RUN_XP for uid, lead in entry.crew.items()}
    return {}


def xp_by_member(entries: list[Entry], since: datetime | None = None) -> dict[int, int]:
    totals: dict[int, int] = {}
    for entry in entries:
        if since is None or entry.at >= since:
            for uid, xp in entry_xp(entry).items():
                totals[uid] = totals.get(uid, 0) + xp
    return totals


def balance(entries: list[Entry]) -> tuple[int, int]:
    """(aUEC on hand, value of the items donated)."""
    cash = items = 0
    for entry in entries:
        if entry.voided:
            continue
        if entry.kind == DEPOSIT:
            if entry.items:
                items += entry.amount
            else:
                cash += entry.amount
        elif entry.kind == RUN:
            cash += entry.amount
        elif entry.kind == SPEND:
            cash -= entry.amount
        elif entry.kind == ADJUST:
            cash += entry.amount
    return cash, items


@dataclass
class Giving:
    """What one member has put in: aUEC donated, items donated (as valued), runs flown or led
    that paid in, and what those runs brought in."""
    donated: int = 0
    items: int = 0
    runs: int = 0
    run_total: int = 0


def giving(entries: list[Entry]) -> dict[int, Giving]:
    totals: dict[int, Giving] = {}
    for entry in entries:
        if entry.voided:
            continue
        if entry.kind == DEPOSIT and entry.member_id:
            given = totals.setdefault(entry.member_id, Giving())
            if entry.items:
                given.items += entry.amount
            else:
                given.donated += entry.amount
        elif entry.kind == RUN:
            for uid in entry.crew:
                given = totals.setdefault(uid, Giving())
                given.runs += 1
                given.run_total += entry.amount
    return totals


def last_contribution(entries: list[Entry], user_id: int) -> datetime | None:
    times = [e.at for e in entries if user_id in entry_xp(e)]
    return max(times, default=None)


def contributors(entries: list[Entry], now: datetime) -> set[int]:
    since = now - timedelta(days=CONTRIBUTOR_DAYS)
    return {uid for e in entries if e.at >= since for uid in entry_xp(e)}


def unlocked(voice_minutes: int, ops: int) -> bool:
    return voice_minutes >= UNLOCK_VOICE_MINUTES or ops >= 1


def has_access(is_unlocked: bool, recent_minutes: int, contributor: bool) -> bool:
    return contributor or (is_unlocked and recent_minutes >= ACTIVE_MINUTES)


def bank_rank_index(xp: int) -> int:
    """The highest bank rank `xp` has reached, -1 for none yet."""
    reached = -1
    for index, (_, needed) in enumerate(BANK_RANKS):
        if xp >= needed:
            reached = index
    return reached


def bank_rank(xp: int) -> str | None:
    index = bank_rank_index(xp)
    return BANK_RANKS[index][0] if index >= 0 else None


def rank_line(xp: int) -> str:
    """Your bank rank and the XP to the next one."""
    index = bank_rank_index(xp)
    if index == len(BANK_RANKS) - 1:
        return f"🏅 **{BANK_RANKS[index][0]}** · the top bank rank"
    name, needed = BANK_RANKS[index + 1]
    now = f"**{BANK_RANKS[index][0]}**" if index >= 0 else "No bank rank yet"
    return f"🏅 {now} · {needed - xp:,} XP to {name}"


def bank_rank_up_text(mention: str, rank: str, xp: int) -> str:
    return f"🏦 {mention} is now a **{rank}** of the Star Tech Dynamics Org Bank! ({xp:,} Bank XP)"


def parse_crew(text: str | None) -> list[int]:
    """The members mentioned in a crew list, in order, once each."""
    seen: list[int] = []
    for uid in (int(m) for m in re.findall(r"<@!?(\d+)>", text or "")):
        if uid not in seen:
            seen.append(uid)
    return seen


def aUEC(amount: int) -> str:  # noqa: N802 - the game's unit
    return f"{amount:,} aUEC"


def _clip(text: str, limit: int = 120) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def entry_line(entry: Entry) -> str:
    """One ledger line. Mentions show names; whoever posts it allows no pings."""
    who = f"<@{entry.member_id}>" if entry.member_id else "someone"
    if entry.kind == DEPOSIT and entry.items:
        text = f"📦 Donation from {who}: {_clip(entry.items)} · valued {aUEC(entry.amount)}"
    elif entry.kind == DEPOSIT:
        text = f"💰 Donation from {who} · {aUEC(entry.amount)}"
    elif entry.kind == RUN:
        text = f"{RUN_KINDS.get(entry.run_kind or '', '💱 Pay-in')} · +{aUEC(entry.amount)}"
        lead = [uid for uid, led in entry.crew.items() if led]
        crew = [uid for uid, led in entry.crew.items() if not led]
        if lead:
            text += f" · led by <@{lead[0]}>"
        if crew:
            text += " · crew " + " ".join(f"<@{uid}>" for uid in crew[:CREW_SHOWN])
            if len(crew) > CREW_SHOWN:
                text += f" +{len(crew) - CREW_SHOWN} more"
    elif entry.kind == SPEND:
        text = f"🛒 Spent {aUEC(entry.amount)}: {_clip(entry.note or '')}"
    elif entry.kind == ADJUST:
        sign = "+" if entry.amount >= 0 else "-"
        text = f"⚖️ Balance adjusted {sign}{aUEC(abs(entry.amount))}: {_clip(entry.note or '')}"
    else:
        text = f"🎁 Handed to {who}: {_clip(entry.items or '')}"
        if entry.amount:
            text += f" · worth {aUEC(entry.amount)}"
    if entry.note and entry.kind not in (SPEND, ADJUST):
        text += f" · {_clip(entry.note, 80)}"
    line = f"`#{entry.id}` {text}"
    return f"~~{line}~~ · voided: {_clip(entry.voided, 80)}" if entry.voided else line


def balance_history(entries: list[Entry], now: datetime, days: int = 30) -> list[int]:
    """The aUEC balance at the end of each of the last `days` days and now, oldest first."""
    ends = [now - timedelta(days=days - i) for i in range(days)] + [now]
    return [balance([e for e in entries if e.at <= end])[0] for end in ends]


def latest_deposits(entries: list[Entry], count: int) -> list[Entry]:
    """The latest money in (deposits and runs that paid in), newest first."""
    return [e for e in sorted(entries, key=lambda e: (e.at, e.id), reverse=True)
            if e.kind in (DEPOSIT, RUN) and not e.voided][:count]


def depositor(entry: Entry) -> int | None:
    """Whose deposit it was: the donor, or a run's lead (else its first crew member)."""
    if entry.kind == DEPOSIT:
        return entry.member_id
    return next(iter(entry.crew), None)


def deposit_what(entry: Entry) -> str:
    """A deposit in a few words, for the board's picture: no emoji, no mentions."""
    if entry.kind == DEPOSIT:
        return entry.items or "donation"
    kind = RUN_KINDS.get(entry.run_kind or "", "💱 Pay-in").split(" ", 1)[1].lower()
    return f"{kind} ({len(entry.crew)} crew)" if entry.crew else kind


def top_contributors(entries: list[Entry], count: int = BOARD_TOP) -> list[tuple[int, int]]:
    return sorted(xp_by_member(entries).items(), key=lambda kv: (-kv[1], kv[0]))[:count]


def board_caption(bankers: list[int]) -> str:
    """The text under the board's picture."""
    lines = []
    if bankers:
        lines.append(f"**Banker{'' if len(bankers) == 1 else 's'}:** " + ", ".join(f"<@{uid}>" for uid in bankers))
    lines.append("-# `/bank me` shows your Bank XP and access · `/bank ledger` the full books")
    return "\n".join(lines)


def board_text(entries: list[Entry], bankers: list[int]) -> str:
    """The board as text: the balance, who the bankers are, the top contributors and the latest
    money in. It changes only when one of those does, so it's edited only then."""
    cash, items = balance(entries)
    lines = ["## 🏦 Star Tech Dynamics Org Bank", f"**Balance: {aUEC(cash)}**"]
    if items:
        lines.append(f"Donated items on hand, as valued: {aUEC(items)}")
    if bankers:
        lines.append(f"Banker{'' if len(bankers) == 1 else 's'}: " + ", ".join(f"<@{uid}>" for uid in bankers))
    top = sorted(xp_by_member(entries).items(), key=lambda kv: (-kv[1], kv[0]))[:BOARD_TOP]
    medals = ["🥇", "🥈", "🥉"]
    lines += ["", "**Top contributors**"]
    lines += [f"{medals[i] if i < len(medals) else '▫️'} <@{uid}> · {xp:,} Bank XP" for i, (uid, xp) in enumerate(top)] \
        or ["Nobody yet: be the first."]
    recent = [e for e in sorted(entries, key=lambda e: (e.at, e.id), reverse=True)
              if e.kind in (DEPOSIT, RUN) and not e.voided][:BOARD_DEPOSITS]
    lines += ["", "**Latest deposits**"]
    lines += [f"{entry_line(e)} · <t:{int(e.at.timestamp())}:d>" for e in recent] or ["None yet."]
    lines.append("-# `/bank me` shows your Bank XP and access · `/bank ledger` the full books")
    return "\n".join(lines)


def ledger_text(entries: list[Entry]) -> str:
    cash, items = balance(entries)
    head = f"**Org Bank** · balance {aUEC(cash)}" + (f" · items valued {aUEC(items)}" if items else "")
    latest = sorted(entries, key=lambda e: (e.at, e.id), reverse=True)[:LEDGER_LINES]
    body = [f"{entry_line(e)} · <t:{int(e.at.timestamp())}:d>" for e in latest] or ["Nothing on the ledger yet."]
    more = len(entries) - len(latest)
    return "\n".join([head, ""] + body + ([f"-# …and {more} older entries."] if more > 0 else []))


def weekly_text(entries: list[Entry], now: datetime) -> str:
    """The Monday post: the balance, the week in and out, and the week's top Bank XP."""
    since = now - timedelta(days=7)
    week = [e for e in entries if e.at >= since and not e.voided]
    came_in = sum(e.amount for e in week if e.kind == RUN or (e.kind == DEPOSIT and not e.items))
    items_in = sum(e.amount for e in week if e.kind == DEPOSIT and e.items)
    went_out = sum(e.amount for e in week if e.kind == SPEND)
    adjusted = sum(e.amount for e in week if e.kind == ADJUST)
    handouts = sum(1 for e in week if e.kind == HANDOUT)
    cash, items = balance(entries)
    lines = ["📒 **Org Bank: the week**",
             f"In: {aUEC(came_in)}" + (f" plus items valued {aUEC(items_in)}" if items_in else ""),
             f"Out: {aUEC(went_out)} · {handouts} hand-out{'' if handouts == 1 else 's'}"
             + (f" · adjusted {'+' if adjusted > 0 else '-'}{aUEC(abs(adjusted))}" if adjusted else ""),
             f"Balance: **{aUEC(cash)}**" + (f" · items valued {aUEC(items)}" if items else "")]
    top = sorted(xp_by_member(week).items(), key=lambda kv: (-kv[1], kv[0]))[:5]
    if top:
        lines.append("Top Bank XP this week: " + ", ".join(f"<@{uid}> {xp}" for uid, xp in top))
    return "\n".join(lines)


def status_text(name: str, *, xp: int, voice_minutes: int, ops: int, recent_minutes: int,
                last: datetime | None, now: datetime, given: Giving | None = None) -> str:
    """/bank me: Bank XP, what you've put in, and where you stand for Bank Access and Contributor."""
    is_unlocked = unlocked(voice_minutes, ops)
    contributor = last is not None and last >= now - timedelta(days=CONTRIBUTOR_DAYS)
    access = has_access(is_unlocked, recent_minutes, contributor)
    given = given or Giving()
    lines = [f"🏦 **{name}** · {xp:,} Bank XP", rank_line(xp)]
    donated = f"💰 Donated: {aUEC(given.donated)}"
    if given.items:
        donated += f" + items valued {aUEC(given.items)} ({aUEC(given.donated + given.items)} in all)"
    lines.append(donated)
    if given.runs:
        lines.append(f"🪙 Runs flown: {given.runs}, bringing in {aUEC(given.run_total)}")
    if contributor:
        lines.append(f"⭐ Contributor until <t:{int((last + timedelta(days=CONTRIBUTOR_DAYS)).timestamp())}:D>")
    else:
        lines.append(f"▫️ Not a Contributor: donate, or fly a run that pays in, to be one for {CONTRIBUTOR_DAYS} days.")
    if access:
        lines.append("✅ You have Bank Access.")
    elif not is_unlocked:
        left = UNLOCK_VOICE_MINUTES - voice_minutes
        lines.append(f"🔒 Bank Access unlocks after {UNLOCK_VOICE_MINUTES // 60}h in voice with others "
                     f"({left // 60}h {left % 60}m to go) or one op.")
    else:
        lines.append(f"⏸️ Bank Access is paused: spend about {ACTIVE_MINUTES} minutes in voice with others "
                     "and it comes back within half an hour.")
    return "\n".join(lines)


def leaderboard_text(entries: list[Entry], by: str = "xp", size: int = LEADERBOARD_SIZE) -> str:
    """/bank leaderboard: the top `size` by Bank XP (or `by` "given": aUEC and items donated)."""
    xp, given = xp_by_member(entries), giving(entries)
    people = set(xp) | {uid for uid, g in given.items() if g.donated or g.items}

    def donated(uid: int) -> int:
        g = given.get(uid, Giving())
        return g.donated + g.items

    rank = (lambda uid: (-donated(uid), -xp.get(uid, 0), uid)) if by == "given" else (
        lambda uid: (-xp.get(uid, 0), -donated(uid), uid))
    order = [uid for uid in sorted(people, key=rank) if (donated(uid) if by == "given" else xp.get(uid, 0))][:size]
    title = "most donated" if by == "given" else "Bank XP"
    lines = [f"## 🏆 Org Bank leaderboard · top {size} by {title}"]
    medals = ["🥇", "🥈", "🥉"]
    for place, uid in enumerate(order, start=1):
        g = given.get(uid, Giving())
        mark = medals[place - 1] if place <= 3 else f"`{place:>2}`"
        rank = bank_rank(xp.get(uid, 0))
        parts = ([f"**{rank}**"] if rank else []) + [f"{xp.get(uid, 0):,} XP"]
        if donated(uid):
            parts.append(f"{aUEC(donated(uid))} donated")
        if g.runs:
            parts.append(f"{g.runs} run{'' if g.runs == 1 else 's'}")
        lines.append(f"{mark} <@{uid}> · " + " · ".join(parts))
    if not order:
        lines.append("Nobody yet: donate or fly a run that pays in to be the first.")
    lines.append("-# `/bank me` shows your own Bank XP and what you've put in")
    return "\n".join(lines)


PAUSED_DM = (f"⏸️ Your Star Tech Dynamics **Org Bank** access has paused: no voice or ops in {ACTIVE_DAYS} "
             f"days. Hop in voice with others for about {ACTIVE_MINUTES} minutes and it comes right back.")
