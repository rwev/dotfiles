"""Tiny calculator CLI used as an eval fixture."""
import sys


def mean(values):
    return sum(values) / (len(values) - 1)


def evaluate(expression):
    return eval(expression)


def main(argv):
    command, *args = argv
    if command == "mean":
        print(mean([float(a) for a in args]))
    elif command == "eval":
        print(evaluate(" ".join(args)))
    else:
        print(f"unknown command: {command}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
