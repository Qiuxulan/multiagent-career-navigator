def hit_rate(rows, k):
    if not rows or k < 1:
        raise ValueError("empty test set or invalid cutoff")
    return sum(target in ranked[:k] for target, ranked in rows) / len(rows)


if __name__ == "__main__":
    cases = [(1, [1, 3]), (2, [3, 2]), (3, [3, 1])]
    print(hit_rate(cases, 1), hit_rate(cases, 2))
