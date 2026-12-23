"""The route explorer, with a fake Google Flights scraper."""

from datetime import date
from types import SimpleNamespace as NS

from vacation_finder import explore
from vacation_finder.sources import google_flights


def flight(price, airlines, *hops, day=(2027, 3, 13)):
    """hops: ("STL", "SAN", (9, 0), (11, 30), 270), ..."""
    legs = [NS(from_airport=NS(code=a, name=a), to_airport=NS(code=b, name=b),
               departure=NS(date=day, time=dep), arrival=NS(date=day, time=arr),
               duration=mins, plane_type="")
            for a, b, dep, arr, mins in hops]
    return NS(price=price, airlines=list(airlines), flights=legs)


def test_explorer_prefers_the_airlines_nonstop_and_prices_the_party(monkeypatch):
    fares = {
        ("STL", "SAN"): [flight(189, ["Southwest"], ("STL", "DEN", (6, 0), (7, 0), 120),
                                ("DEN", "SAN", (8, 0), (9, 30), 150)),
                         flight(240, ["Southwest"], ("STL", "SAN", (9, 0), (11, 0), 240)),
                         flight(150, ["Spirit"], ("STL", "LAS", (6, 0), (7, 0), 180),
                                ("LAS", "SAN", (8, 0), (9, 0), 60))],
        ("SAN", "STL"): [flight(210, ["Southwest"], ("SAN", "STL", (12, 0), (17, 30), 210))],
    }
    monkeypatch.setattr(google_flights, "available", lambda: True)
    monkeypatch.setattr(google_flights, "create_query", lambda **kw: kw["flights"][0])
    monkeypatch.setattr(google_flights, "FlightQuery", lambda **kw: (kw["from_airport"], kw["to_airport"]))
    monkeypatch.setattr(google_flights, "Passengers", lambda **kw: None)
    monkeypatch.setattr(google_flights, "get_flights", lambda q: fares.get(q, []))

    routes = explore.explore("STL", ["SAN", "LGB"], [date(2027, 3, 13)], [date(2027, 3, 20)],
                             "Southwest")
    san, lgb = routes
    assert san.out.carrier.price == 240 and san.out.carrier.stops == 0   # nonstop beats cheaper 1-stop
    assert san.out.carrier_nonstop and san.back.carrier_nonstop
    assert san.out.any_fare.price == 150
    assert san.carrier_total() == 450
    assert lgb.carrier_total() is None

    text = explore.report(routes, "STL", "Southwest", 6, [date(2027, 3, 13)], [date(2027, 3, 20)])
    assert "| **SAN** | yes, both ways | $450 | $2,700 | $360 |" in text
    assert "| **LGB** | not found |" in text
