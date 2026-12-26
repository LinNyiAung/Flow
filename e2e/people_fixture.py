"""Settings an e2e suite gives a person it registered."""
import pgcompat


def start_in_usd(user_id: str) -> None:
    """Make US dollars the person's default currency. A new account starts in kyat (currency_list.SIGNUP_CURRENCY): a
    suite whose figures are in dollars, or that needs someone whose currency is not the family's, calls this right after
    registering them."""
    if not pgcompat.get_db().sql("UPDATE users SET default_currency = 'usd' WHERE id = %s RETURNING id", user_id):
        raise ValueError(f"no such person: {user_id}")
