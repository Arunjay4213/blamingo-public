"""The inputs a translation is compared on, for made-up signatures. Nothing here is a result."""

import unittest

from blamingo_auditor.inputs import ListOf, Scalar, TupleOf, constants_of, generate

CHARGE = '''\
def charge(n: int, a: int, label: str) -> int:
    """Charges 99 at most."""
    if n == a or label == "free":
        return 0
    return min(n - a, 40) if n > -3 else True
'''


class InputsTest(unittest.TestCase):
    def test_int_inputs_hold_every_boundary_value_and_every_pair_made_equal_and_one_apart(self):
        inputs = generate([Scalar.Int, Scalar.Int], [40, -3], count=300, seed=1)
        self.assertTrue(all(isinstance(arguments, tuple) and len(arguments) == 2 for arguments in inputs))
        self.assertEqual(len(inputs), len(set(inputs)), "no input twice")
        for position in (0, 1):
            seen = {arguments[position] for arguments in inputs}
            for value in (0, 1, -1, 40, 39, 41, -3, -4, -2):
                self.assertIn(value, seen, f"parameter {position} never takes {value}")
            self.assertTrue(any(value > 2**64 for value in seen), "no very large positive value")
            self.assertTrue(any(value < -(2**64) for value in seen), "no very large negative value")
        gaps = {n - a for n, a in inputs}
        self.assertTrue({0, 1, -1} <= gaps, "the two parameters are never equal or one apart in both directions")

        # The pilot's planted mismatch sat at n == a: random inputs alone almost never reach it.
        few = generate([Scalar.Int, Scalar.Int], [], count=20, seed=2)
        self.assertTrue(any(n == a for n, a in few))

    def test_bool_str_list_and_tuple_inputs_hold_their_boundary_values(self):
        inputs = generate([Scalar.Bool, Scalar.Str, ListOf(Scalar.Int), TupleOf((Scalar.Int, Scalar.Str))], ["free"], 200, 3)
        flags, texts, lists, pairs = (set() for _ in range(4))
        for flag, text, items, pair in inputs:
            self.assertIs(type(flag), bool)
            self.assertIs(type(text), str)
            self.assertIs(type(items), list)
            self.assertTrue(type(pair) is tuple and len(pair) == 2)
            flags.add(flag)
            texts.add(text)
            lists.add(tuple(items))
            pairs.add(pair)
        self.assertEqual(flags, {True, False})
        self.assertIn("", texts)
        self.assertIn("free", texts)
        self.assertTrue(any(len(text) == 1 for text in texts))
        self.assertTrue(any(" " in text for text in texts))
        self.assertTrue(any(not text.isascii() for text in texts))
        self.assertIn((), lists)
        self.assertTrue(any(len(items) == 1 for items in lists))
        self.assertTrue(any(len(items) > len(set(items)) for items in lists), "no list with repeated elements")
        self.assertTrue(any(text == "" for _, text in pairs))

    def test_the_constants_come_from_the_code_and_the_same_seed_gives_the_same_inputs(self):
        self.assertEqual(constants_of(CHARGE), ("free", 0, 40, -3))
        signature = [Scalar.Int, Scalar.Int, Scalar.Str]
        first = generate(signature, constants_of(CHARGE), 2000, seed=5)
        self.assertEqual(first, generate(signature, constants_of(CHARGE), 2000, seed=5))
        self.assertEqual(len(first), 2000)
        self.assertNotEqual(first, generate(signature, constants_of(CHARGE), 2000, seed=6))


if __name__ == "__main__":
    unittest.main()
