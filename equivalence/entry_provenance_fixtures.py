import random


def embedding_byte_limit_inputs():
    texts = [[], [97] * 33, [0x6F22, 0x5B57] * 4, [0xD83D, 0xDE00, 97] * 4,
             [97, 0xD800, 98, 0xDC00, 99], [0xD800, 0xDC00, 0xD800, 0xDC00],
             [0xDC00, 0xD800, 0, 10, 13, 0xFEFF]]
    generator = random.Random(271828)
    alphabet = [0, 10, 32, 65, 97, 0x00E9, 0x6F22, 0xD800, 0xDC00, 0xD83D, 0xDE00]
    texts.extend([[generator.choice(alphabet) for _ in range(size)] for size in (1, 2, 7, 16, 63)])
    return [{"id": f"text-{index}-cap-{cap}", "units": units, "limit": cap}
            for index, units in enumerate(texts) for cap in (-1, 0, 1, 2, 3, 4, 5, 16, 31.5)]
