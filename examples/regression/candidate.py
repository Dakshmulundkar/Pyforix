def total(amount: int) -> float:
    rate = 0.28
    return amount * (1 + rate)


assert total(100) == 118
