"""Route explorer: which airports a carrier flies to from home, and for how much.

`python -m vacation_finder explore --to SAN,LGB,PHX --out 2027-03-12,2027-03-13
--back 2027-03-19,2027-03-20 --airline Southwest` searches one-way fares for one
adult, each way, on each date, with the free Google Flights scraper (no SerpApi
searches). For every airport it reports the cheapest fare on the chosen airline
(nonstop if there is one), the cheapest nonstop on any airline, and the
cheapest fare overall, then a round-trip price for the whole party.

Google Flights shows prices for one adult; children pay adult fares on U.S.
domestic flights, so the party price is the fare times the seats. Bag fees
are not included (Southwest's change in 2025 means bags are no longer free on
most fares).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date

from .flight_details import from_fast_flights, total_minutes
from .sources import google_flights

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Fare:
    price: float
    airlines: tuple[str, ...]
    stops: int
    path: str
    depart: str          # "HH:MM"
    arrive: str
    minutes: int | None
    day: date

    def label(self) -> str:
        how = "nonstop" if self.stops == 0 else f"{self.stops} stop" + ("s" if self.stops > 1 else "")
        hours = f"{self.minutes // 60}h{self.minutes % 60:02d}" if self.minutes else "?"
        return (f"${self.price:,.0f} {'/'.join(self.airlines)} {self.path} ({how}, {hours}) "
                f"{self.day:%a %b} {self.day.day} {self.depart}–{self.arrive}")


@dataclass
class Leg:
    """The best fares found one way, across the dates searched."""
    any_fare: Fare | None = None
    nonstop: Fare | None = None
    carrier: Fare | None = None           # the chosen airline, fewest stops then cheapest
    carrier_nonstop: bool = False
    searched: int = 0
    failed: int = 0
    notes: list[str] = field(default_factory=list)

    def add(self, fare: Fare, airline: str) -> None:
        if self.any_fare is None or fare.price < self.any_fare.price:
            self.any_fare = fare
        if fare.stops == 0 and (self.nonstop is None or fare.price < self.nonstop.price):
            self.nonstop = fare
        if airline and any(airline.lower() in a.lower() for a in fare.airlines):
            if fare.stops == 0:
                self.carrier_nonstop = True
            key = (fare.stops, fare.price)
            if self.carrier is None or key < (self.carrier.stops, self.carrier.price):
                self.carrier = fare


def _fare(item: object, day: date) -> Fare | None:
    price = google_flights._price_of(item)
    segments = from_fast_flights(item)
    if not price or not segments:
        return None
    first, last = segments[0], segments[-1]
    path = "→".join([first["from"]] + [s["to"] for s in segments])
    return Fare(
        price=float(price),
        airlines=tuple(getattr(item, "airlines", ()) or ()),
        stops=len(segments) - 1,
        path=path,
        depart=(first.get("depart") or "")[11:16],
        arrive=(last.get("arrive") or "")[11:16],
        minutes=total_minutes(segments),
        day=day,
    )


def search_leg(origin: str, dest: str, days: list[date], airline: str, currency: str = "USD") -> Leg:
    leg = Leg()
    for day in days:
        leg.searched += 1
        try:
            query = google_flights.create_query(
                flights=[google_flights.FlightQuery(
                    date=day.isoformat(), from_airport=origin, to_airport=dest)],
                trip="one-way", seat="economy",
                passengers=google_flights.Passengers(adults=1), currency=currency,
            )
            results = google_flights.get_flights(query) or []
        except Exception as exc:  # noqa: BLE001 - scraping fails in many shapes
            leg.failed += 1
            log.info("%s→%s %s: no results (%s)", origin, dest, day, exc)
            continue
        for item in results:
            fare = _fare(item, day)
            if fare is not None:
                leg.add(fare, airline)
    return leg


@dataclass
class Route:
    dest: str
    out: Leg
    back: Leg

    def carrier_total(self) -> float | None:
        if self.out.carrier and self.back.carrier:
            return self.out.carrier.price + self.back.carrier.price
        return None

    def any_total(self) -> float | None:
        if self.out.any_fare and self.back.any_fare:
            return self.out.any_fare.price + self.back.any_fare.price
        return None


def explore(
    origin: str, dests: list[str], out_days: list[date], back_days: list[date],
    airline: str = "",
) -> list[Route]:
    if not google_flights.available():
        raise RuntimeError(f"fast-flights is not installed: {google_flights.import_error()}")
    routes = []
    for dest in dests:
        log.info("exploring %s→%s", origin, dest)
        routes.append(Route(
            dest,
            search_leg(origin, dest, out_days, airline),
            search_leg(dest, origin, back_days, airline),
        ))
    return routes


def _money(value: float | None, seats: int = 1) -> str:
    return "—" if value is None else f"${value * seats:,.0f}"


def report(routes: list[Route], origin: str, airline: str, seats: int,
           out_days: list[date], back_days: list[date]) -> str:
    """A markdown report: a summary table, then each route's fares."""
    def days(ds: list[date]) -> str:
        return ", ".join(f"{d:%a %b} {d.day}" for d in ds)

    name = airline or "any airline"
    lines = [
        f"# Routes from {origin} on {name}",
        "",
        f"One-way fares for one adult: out {days(out_days)}; back {days(back_days)}. "
        f"Party of {seats} = fare × {seats} (children pay adult fares on U.S. flights). "
        "Bags not included. Free Google Flights search; no SerpApi searches used.",
        "",
        f"| To | {name} nonstop? | {name} round trip (1) | {name} for {seats} | "
        f"Cheapest any airline (1) | Nonstop on anyone |",
        "|---|---|---:|---:|---:|---|",
    ]
    def sort_key(r: Route) -> tuple:
        both = r.out.carrier_nonstop and r.back.carrier_nonstop
        total = r.carrier_total()
        return (not both, total is None, total or 0)

    for r in sorted(routes, key=sort_key):
        if r.out.carrier_nonstop and r.back.carrier_nonstop:
            ns = "yes, both ways"
        elif r.out.carrier_nonstop or r.back.carrier_nonstop:
            ns = "one way only"
        elif r.carrier_total() is not None:
            ns = "no (connects)"
        else:
            ns = "not found"
        anyone = []
        if r.out.nonstop:
            anyone.append("/".join(r.out.nonstop.airlines))
        if r.back.nonstop and "/".join(r.back.nonstop.airlines) not in anyone:
            anyone.append("/".join(r.back.nonstop.airlines))
        failed = r.out.failed + r.back.failed
        flag = f" ({failed} search(es) failed)" if failed else ""
        lines.append(
            f"| **{r.dest}**{flag} | {ns} | {_money(r.carrier_total())} | "
            f"{_money(r.carrier_total(), seats)} | {_money(r.any_total())} | "
            f"{', '.join(anyone) or '—'} |"
        )
    lines += ["", "## Details", ""]
    for r in routes:
        lines.append(f"**{origin} ⇄ {r.dest}**")
        for label, leg in (("Out", r.out), ("Back", r.back)):
            best = leg.carrier.label() if leg.carrier else f"no {name} fare found"
            lines.append(f"- {label}, {name}: {best}")
            if leg.any_fare and leg.any_fare != leg.carrier:
                lines.append(f"- {label}, cheapest: {leg.any_fare.label()}")
        lines.append("")
    return "\n".join(lines)
