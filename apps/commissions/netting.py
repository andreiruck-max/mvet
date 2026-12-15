"""Derive open lots from existing ledger entries, in date and id order."""
from collections import defaultdict, deque
from decimal import Decimal

ZERO = Decimal('0.00')


def match(events):
    """One payee at a time. Respect actual payment allocations and local reversals.

    Unpaid releases of the same installment, then of the same sale, absorb
    reductions first. Match surviving balances FIFO across sales. A later
    credit covering a paid adjustment is a compensation even on the same sale.
    """
    offsets = []
    credits = {}
    by_part = defaultdict(deque)
    by_plan = defaultdict(deque)

    def apply(credit, debt, record=False):
        amount = min(credit.net, -debt.net)
        if amount > ZERO:
            credit.net -= amount
            debt.net += amount
            if record:
                offsets.append((credit, debt, amount))

    def consume(queue, debt):
        while queue and debt.net < ZERO:
            apply(queue[0], debt)
            if not queue[0].net:
                queue.popleft()

    for event in events:
        event.net = event.released - event.paid
        if event.net > ZERO:
            credits[event.pk] = event
            by_part[event.installment_id].append(event)
        elif event.net < ZERO:
            if event.reversal_of_id in credits:
                apply(credits[event.reversal_of_id], event)
            consume(by_part[event.installment_id], event)
    for event in events:
        queue = by_plan[event.installment.plan_id]
        if event.net > ZERO:
            queue.append(event)
        elif event.net < ZERO:
            consume(queue, event)
    queue = deque(e for e in events if e.net > ZERO)
    for debt in events:
        while queue and debt.net < ZERO:
            apply(queue[0], debt, True)
            if not queue[0].net:
                queue.popleft()
    return offsets
