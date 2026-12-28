"""Intentional duplicate withdrawal for tracing exercises."""


def withdraw(balance: int, amount: int) -> int:
    if amount > balance:
        raise ValueError("insufficient balance")
    balance -= amount
    balance -= amount  # BUG
    return balance


if __name__ == "__main__":
    assert withdraw(10_000, 2_000) == 8_000
