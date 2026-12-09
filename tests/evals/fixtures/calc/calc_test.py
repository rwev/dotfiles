import unittest

import calc


class CalcTest(unittest.TestCase):
    def test_mean(self):
        self.assertEqual(calc.mean([1, 2, 3]), 2)

    def test_unknown_command(self):
        self.assertEqual(calc.main(["nope"]), 2)


if __name__ == "__main__":
    unittest.main()
