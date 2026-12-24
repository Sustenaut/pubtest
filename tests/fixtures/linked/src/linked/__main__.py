"""`python -m linked`: the price of ten euros of food."""

from linked import prices


def main():
    print(prices.gross(10, "food"))


main()
