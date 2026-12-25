"""What the saved checks say about a route: when it was checked, how that ended, and what it cost then."""
import datetime as dt
import math

from destination_search import fare_identity, price_kind, route_slot, slot_of, visited_routes


def trip_of(identity, saved):
    """City and dates. One search covers every airport of a city, so another airport is not another trip."""
    return (slot_of(identity, saved), *identity.split('|')[2:])


def checked_within(visit, day, days):
    return visit.get('day', '') > (dt.date.fromisoformat(day)-dt.timedelta(days=days)).isoformat()


def last_day_by_route(visits):
    """Day each route was last checked, whatever the reason and the result."""
    return {slot_of(k, v): v.get('day', '') for k, v in sorted(visits.items(), key=lambda item: item[1].get('day', ''))}


def without_departed(visits, day):
    """Trips that have left cannot be checked again. The last check of a route stays: the rotation asks how long ago it was."""
    last = last_day_by_route(visits)
    return {k: v for k, v in visits.items() if k.split('|')[2] >= day or v.get('day', '') == last[slot_of(k, v)]}


class CheckHistory:
    def __init__(self, visits, settings, day):
        self.settings, self.day = settings, day
        self.checked_today = visited_routes(visits, day)
        self.jumps_today = sum(v.get('day') == day and v.get('tier') == 'jump' for v in visits.values())
        # A check that got no answer gives the route no rest.
        self.recent_visits = {k: v for k, v in visits.items() if v.get('answered') and checked_within(v, day, settings.get('jump_recheck_days', 7))}
        self.last_check_by_trip = {trip_of(k, v): v for k, v in sorted(visits.items(), key=lambda item: item[1]['at'])}
        self.last_day_by_route = last_day_by_route(visits)

    def is_worth_another_jump(self, fare):
        """Never twice a day. Later: clearly cheaper than its kind of airline was at every recent check, or none of those checks saw that kind."""
        if route_slot(fare) in self.checked_today:
            return False
        kind = price_kind(fare)
        seen = [visit[kind] for identity, visit in self.recent_visits.items() if slot_of(identity, visit) == route_slot(fare) and kind in visit]
        return fare['price'] <= min(seen, default=math.inf)-self.settings.get('jump_min_drop_twd', 300)

    def is_resting(self, route):
        return any(slot == route and self.is_too_early(visit) for (slot, *_), visit in self.last_check_by_trip.items())

    def is_too_early(self, visit):
        # Files saved before results were recorded have no 'passed'; at worst such a city is checked once too often.
        days = self.settings.get('core_recheck_days', 7) if visit.get('passed') else self.settings.get('core_retry_days', 2)
        return checked_within(visit, self.day, days)

    def last_check(self, fare):
        """Day of the last check of this route, else '', which sorts before every day."""
        return self.last_day_by_route.get(route_slot(fare), '')

    def last_failure(self, fare):
        """Day of the last check of this trip if that failed, else '', which sorts before every day."""
        visit = self.last_check_by_trip.get((route_slot(fare), fare['depart'], fare['return']), {})
        return '' if visit.get('passed') else visit.get('day', '')

    def lowest_prices(self, fare, offers):
        """What the route costs now, with any airline and with one that includes a bag, to tell a later drop from the same price."""
        prices = {'low': [f['price'] for f in offers], 'bag_low': [f['price'] for f in offers if price_kind(f) == 'bag_low']}
        # Saving this visit replaces the last one of the same trip, whose lower price must not be forgotten.
        replaced = self.recent_visits.get(fare_identity(fare), {})
        return {kind: min([*found, replaced.get(kind, math.inf)]) for kind, found in prices.items() if found or kind in replaced}
