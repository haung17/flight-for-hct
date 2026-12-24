"""How the fare cache answered on 2026-12-24, shared by every test that replaces it."""


def dates(ticket):
    return ticket['departure_at'][:10], ticket['return_at'][:10]


def answer(query, tickets):
    """A month returns only the cheapest ticket of each date pair; exact dates return every ticket."""
    rows = [t for t in tickets if t['departure_at'].startswith(query['departure_at'])
            and t['return_at'].startswith(query.get('return_at', '')) and t['destination'] == query.get('destination', t['destination'])]
    if 'return_at' in query:
        return rows
    cheapest = {}
    for row in sorted(rows, key=lambda t: t['price']):
        cheapest.setdefault((row['destination'], *dates(row)), row)
    return list(cheapest.values())
