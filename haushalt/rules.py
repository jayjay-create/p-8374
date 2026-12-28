"""Which dates are open, and what a tick or a change does to an entry. Pure."""

from collections.abc import Iterator
from dataclasses import dataclass, replace
from datetime import date, timedelta
from itertools import count

from haushalt.dates import shift
from haushalt.model import (
    Cancellation,
    Contract,
    Draft,
    Entry,
    Invalid,
    Repeat,
)


@dataclass(frozen=True)
class Occurrence:
    key: str  # the due date, or for a contract the date its term ends
    due: date
    missed: bool = False


def deadline(contract: Contract, term: date) -> date:
    n, unit = contract.notice
    return shift(term, (-n, unit))


def terms(contract: Contract) -> Iterator[date]:
    if contract.renewal is None:
        yield contract.contract_end
        return
    for k in count():
        yield shift(contract.contract_end, contract.renewal, k)


def _undecided(contract: Contract, term: date) -> bool:
    return contract.decided_end is None or term > contract.decided_end


def _decide(contract: Contract, term: date) -> None:
    """A ticked term stays closed, whatever is changed afterwards."""
    if _undecided(contract, term):
        contract.decided_end = term


def roll(entry: Entry, until: date) -> None:
    """Keep every undecided deadline that lies before `until` as missed."""
    if not isinstance(entry, Contract) or entry.ended or until <= entry.watch_from:
        return
    for term in terms(entry):
        due = deadline(entry, term)
        if due >= until:
            break
        if due >= entry.watch_from and _undecided(entry, term) and term not in entry.missed:
            entry.missed.append(term)
    entry.watch_from = until


def upcoming_terms(contract: Contract, today: date) -> Iterator[date]:
    return (
        t for t in terms(contract) if _undecided(contract, t) and deadline(contract, t) >= today
    )


def open_occurrences(entry: Entry, today: date) -> list[Occurrence]:
    if isinstance(entry, Repeat):
        return [Occurrence(entry.due.isoformat(), entry.due)]
    if entry.ended:
        return []
    rolled = replace(entry, missed=list(entry.missed))
    roll(rolled, today)
    found = [Occurrence(t.isoformat(), deadline(rolled, t), True) for t in sorted(rolled.missed)]
    term = next(upcoming_terms(rolled, today), None)
    if term is not None:
        found.append(Occurrence(term.isoformat(), deadline(rolled, term)))
    return found


def _rhythm(entry: Repeat, after: date) -> Iterator[date]:
    """The dates of a fixed rhythm that lie after `after`."""
    return (d for k in count() if (d := shift(entry.anchor, entry.every, k)) > after)


def later_dates(entry: Entry, today: date, until: date) -> list[date]:
    """Dates after the open ones that are already certain: fixed rhythm and further terms."""
    dates: list[date] = []
    if isinstance(entry, Repeat):
        if entry.mode != "fixed":
            return dates
        source = _rhythm(entry, max(entry.due, today))
    else:
        if entry.ended:
            return dates
        coming = upcoming_terms(entry, today)
        next(coming, None)
        source = (deadline(entry, t) for t in coming)
    for day in source:
        if day > until:
            break
        dates.append(day)
    return dates


def tick(entry: Entry, key: str, on: date, today: date) -> bool:
    """Tick the occurrence off. False, and nothing changes, where it is not open."""
    if isinstance(entry, Repeat):
        if key != entry.due.isoformat():
            return False
        entry.last_done = on
        if entry.mode == "fixed":
            entry.due = next(_rhythm(entry, max(entry.due, on)))
        else:
            entry.due = shift(on, entry.every)
        return True
    if entry.ended:
        return False
    term = date.fromisoformat(key)
    due = deadline(entry, term)
    roll(entry, min(today, due))
    if term in entry.missed:
        entry.missed.remove(term)
        _decide(entry, term)
        return True
    if not _undecided(entry, term) or due < entry.watch_from:
        return False
    for known in terms(entry):
        if known >= term:
            if known != term:
                return False
            break
    _decide(entry, term)
    return True


def _require_future_deadline(contract: Contract, today: date) -> None:
    if next(upcoming_terms(contract, today), None) is None:
        last = deadline(contract, contract.contract_end)
        raise Invalid(
            "contract_end",
            f"Die Kündigungsfrist ist schon am {last:%d.%m.%Y} abgelaufen.",
        )


def new_entry(draft: Draft, today: date) -> Entry:
    if isinstance(draft, Cancellation):
        contract = Contract(
            draft.title,
            draft.note,
            draft.lead_days,
            draft.contract_end,
            draft.notice,
            draft.renewal,
            today,
        )
        _require_future_deadline(contract, today)
        return contract
    return Repeat(
        draft.kind,
        draft.title,
        draft.note,
        draft.lead_days,
        draft.every,
        draft.mode,
        draft.first_due,
        draft.first_due,
    )


def changed_entry(old: Entry, draft: Draft, today: date, shown_due: date | None = None) -> Entry:
    """`shown_due` is the date the form was filled with; unchanged, it moves nothing."""
    if isinstance(draft, Cancellation) != isinstance(old, Contract):
        raise Invalid("kind", "Die Art lässt sich so nicht ändern.")
    if isinstance(draft, Cancellation):
        assert isinstance(old, Contract)
        return _changed_contract(old, draft, today)
    assert isinstance(old, Repeat)
    new = replace(
        old, kind=draft.kind, title=draft.title, note=draft.note, lead_days=draft.lead_days
    )
    moved = draft.first_due not in (old.due, shown_due)
    if moved:
        new.due = new.anchor = draft.first_due
    if (draft.every, draft.mode) != (old.every, old.mode):
        new.every, new.mode, new.anchor = draft.every, draft.mode, new.due
    return new


def _changed_contract(old: Contract, draft: Cancellation, today: date) -> Contract:
    current = replace(old, missed=list(old.missed))
    roll(current, today)
    new = replace(current, title=draft.title, note=draft.note, lead_days=draft.lead_days)
    terms_changed = (draft.contract_end, draft.renewal) != (old.contract_end, old.renewal)
    if not terms_changed and draft.notice == old.notice:
        return new
    new.contract_end, new.notice, new.renewal = draft.contract_end, draft.notice, draft.renewal
    if draft.contract_end != old.contract_end:  # other terms: nothing is decided about them yet
        new.decided_end = None
    # A missed deadline stays until ticked, unless the correction puts it ahead again.
    new.missed = [t for t in current.missed if deadline(new, t) < today]
    new.watch_from = today
    if not new.missed and new.decided_end is None:
        _require_future_deadline(new, today)
    return new


def ping_day(due: date, lead_days: int, day: date) -> date:
    """The first day from `day` on that notifies: at the lead, weekly, daily from 7 days before."""
    start = due - timedelta(days=lead_days)
    if day <= start:
        return start
    daily = max(start, due - timedelta(days=7))
    if day >= daily:
        return day
    weeks = -(-(day - start).days // 7)
    return min(start + timedelta(weeks=weeks), daily)
