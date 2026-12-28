"""A change to the divisor explains the observed zero."""


def calculate_total(price, quantity):
    total = price * quantity
    quantity = quantity - 3
    average = total / quantity
    return average


calculate_total(500, 3)
