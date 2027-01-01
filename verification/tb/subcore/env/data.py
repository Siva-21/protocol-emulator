"""Test data shared by every protocol: random values with the corners
over-weighted, the directed corners, and the coverage bin of a value."""

import random


def data_value(width):
    """Random data with the corners over-weighted."""
    ones = (1 << width) - 1
    v = random.choice(["zero", "ones", "alt", "rand", "rand", "rand"])
    return {"zero": 0, "ones": ones, "alt": 0x5555 & ones, "rand": random.randint(0, ones)}[v]


def data_corners(width):
    """Directed data: 0, all ones, 0101.., 1010.., then a walking one."""
    ones = (1 << width) - 1
    return [0, ones, 0x5555 & ones, 0xAAAA & ones] + [1 << i for i in range(width)]


def data_bin(v, width):
    ones = (1 << width) - 1
    return "zero" if v == 0 else "ones" if v == ones else "other"
