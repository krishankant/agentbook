"""Who the customer is: decided by the caller, never by the conversation.

A web app learns it from a login; the CLI from --customer. Whatever the
customer types ("I'm Dana", "my email is ...") changes nothing: the tools only
ever see the identity passed in here.
"""

from __future__ import annotations

from kestrel.shop import Shop


def signed_in(shop: Shop, email: str | None) -> str | None:
    """The signed-in customer's email, normalised; None for an anonymous session."""
    if email is None or not email.strip():
        return None
    email = email.strip().lower()
    if email not in {c["email"].lower() for c in shop.customers}:
        raise ValueError(f"no customer {email!r}")
    return email
