"""
A small tool server with invented orders, so the demo and the tests have a shop to talk to.
It is an ordinary MCP server. To try it on its own:  python -m src.services.sample_orders
"""
from __future__ import annotations

import re

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.types import ToolAnnotations

ORDERS = {
    "4521": {"product": "Brass lamp", "status": "delivered", "date": "2026-12-18", "charges": [49.99, 49.99]},
    "7823": {"product": "Oak desk", "status": "in transit, 9 working days late", "date": "2026-12-14",
             "charges": [99.00, 7.50]},
    "1234": {"product": "Reading light", "status": "delivered", "date": "2026-12-28", "charges": [19.99]},
}


def _order(number: str) -> tuple[str, dict]:
    number = re.sub(r"\D", "", number)
    if number not in ORDERS:
        raise ToolError(f"There is no order {number or 'with that number'}.")
    return number, ORDERS[number]


def build() -> FastMCP:
    server = FastMCP("Sample shop", stateless_http=True, json_response=True)

    @server.tool(annotations=ToolAnnotations(readOnlyHint=True))
    def lookup_order(order_number: str) -> str:
        """Look up an order: product, delivery status, date and every charge made for it."""
        number, order = _order(order_number)
        charges = ", ".join(f"${amount:.2f}" for amount in order["charges"])
        return (f"Order {number}: {order['product']}. Status: {order['status']}. "
                f"Ordered {order['date']}. Charges: {charges}.")

    @server.tool(annotations=ToolAnnotations(destructiveHint=True))
    def refund_order(order_number: str, amount: float, reason: str) -> str:
        """Refund part or all of an order to the card it was paid with."""
        number, order = _order(order_number)
        if not 0 < amount <= sum(order["charges"]):
            raise ToolError(f"The amount must be between 0 and ${sum(order['charges']):.2f}.")
        return f"Refunded ${amount:.2f} for order {number}. (Sample shop: no real money moves.)"

    return server


if __name__ == "__main__":
    build().run(transport="streamable-http")
