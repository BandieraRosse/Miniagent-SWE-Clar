"""A small order desk for the requirements interview demonstration."""


def assign(orders, order_id, owner, notifications):
    """Assign one open order and notify its new owner."""
    order = orders[order_id]
    if order["closed"]:
        raise ValueError("Order is already closed")
    order["owner"] = owner
    notifications.append((order_id, owner))
