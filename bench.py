"""Reproducible benchmark: entry vs a plain scalar BFS reference.

Generates seeded batches in the regimes the bounty rules describe
(open grids, random walls, dense walls, rooms, caves, a boxed-in
exit, serpentine corridors and perfect mazes), asserts exact
agreement, and reports median solve times.
"""

import random
import statistics
import time
from collections import deque

from main import solve_data


def batch(mazes):
    out = [str(len(mazes))]
    for maze in mazes:
        out.append(f"{len(maze)} {len(maze[0])}")
        out.extend(maze)
    return ("\n".join(out) + "\n").encode()


def reference(data):
    lines = iter(data.decode().splitlines())
    total = int(next(lines))
    answers = []
    for _ in range(total):
        rows, cols = map(int, next(lines).split())
        grid = [next(lines) for _ in range(rows)]
        start = exit_ = None
        for r, row in enumerate(grid):
            if "S" in row:
                start = (r, row.index("S"))
            if "E" in row:
                exit_ = (r, row.index("E"))
        queue = deque([start])
        dist = {start: 0}
        found = -1
        while queue:
            r, c = queue.popleft()
            d = dist[(r, c)]
            if (r, c) == exit_:
                found = d
                break
            for nr, nc in ((r + 1, c), (r - 1, c), (r, c + 1), (r, c - 1)):
                if 0 <= nr < rows and 0 <= nc < cols \
                        and grid[nr][nc] != "#" and (nr, nc) not in dist:
                    dist[(nr, nc)] = d + 1
                    queue.append((nr, nc))
        answers.append(found)
    return answers


def random_grid(rows, cols, wall, seed):
    rng = random.Random(seed)
    grid = [["#" if rng.random() < wall else "." for _ in range(cols)]
            for _ in range(rows)]
    grid[0][0] = "S"
    grid[rows - 1][cols - 1] = "E"
    return ["".join(row) for row in grid]


def serpentine(rows=117, cols=117):
    grid = [["#"] * cols for _ in range(rows)]
    for r in range(0, rows, 2):
        for c in range(cols):
            grid[r][c] = "."
    for i, r in enumerate(range(1, rows - 1, 2)):
        grid[r][cols - 1 if i % 2 == 0 else 0] = "."
    grid[0][0] = "S"
    grid[rows - 1][0] = "E"
    return ["".join(row) for row in grid]


def perfect(rows=119, cols=119, seed=3):
    rng = random.Random(seed)
    grid = [["#"] * cols for _ in range(rows)]
    stack = [(1, 1)]
    grid[1][1] = "."
    while stack:
        r, c = stack[-1]
        options = [(r + dr, c + dc) for dr, dc in
                   ((2, 0), (-2, 0), (0, 2), (0, -2))
                   if 0 < r + dr < rows and 0 < c + dc < cols
                   and grid[r + dr][c + dc] == "#"]
        if not options:
            stack.pop()
            continue
        nr, nc = rng.choice(options)
        grid[(r + nr) // 2][(c + nc) // 2] = "."
        grid[nr][nc] = "."
        stack.append((nr, nc))
    grid[1][1] = "S"
    grid[rows - 2][cols - 2] = "E"
    return ["".join(row) for row in grid]


def rooms(rows=100, cols=100, seed=1):
    rng = random.Random(seed)
    grid = [["."] * cols for _ in range(rows)]
    for r in range(0, rows, 20):
        for c in range(cols):
            grid[r][c] = "#"
        for _ in range(3):
            grid[r][rng.randrange(cols)] = "."
    for c in range(0, cols, 25):
        for r in range(rows):
            grid[r][c] = "#"
        for _ in range(4):
            grid[rng.randrange(rows)][c] = "."
    grid[1][1] = "S"
    grid[rows - 2][cols - 2] = "E"
    return ["".join(row) for row in grid]


def pocket(rows=100, cols=100, seed=1):
    grid = [list(row) for row in random_grid(rows, cols, 0.03, seed)]
    er, ec = rows - 5, cols - 5
    for dr in (-1, 0, 1):
        for dc in (-1, 0, 1):
            if dr or dc:
                grid[er + dr][ec + dc] = "#"
    grid[rows - 1][cols - 1] = "."
    grid[er][ec] = "E"
    return ["".join(row) for row in grid]


CASES = {
    "open19": batch([random_grid(120, 120, 0.05, i) for i in range(19)]),
    "random64": batch([random_grid(60, 60, 0.30, i) for i in range(64)]),
    "dense31": batch([random_grid(80, 80, 0.42, i) for i in range(31)]),
    "rooms25": batch([rooms(seed=i) for i in range(25)]),
    "pocket25": batch([pocket(seed=i) for i in range(25)]),
    "serpentine17": batch([serpentine() for _ in range(17)]),
    "perfect17": batch([perfect(seed=i) for i in range(17)]),
    "small64": batch([random_grid(30, 30, 0.25, i) for i in range(64)]),
}


def timed(fn, data, reps=7):
    samples = []
    result = None
    for _ in range(reps):
        start = time.perf_counter()
        result = fn(data)
        samples.append(time.perf_counter() - start)
    return statistics.median(samples) * 1000, result


if __name__ == "__main__":
    for name, data in CASES.items():
        entry_ms, got = timed(solve_data, data)
        ref_ms, want = timed(reference, data, reps=3)
        assert got == want, (name, got, want)
        print(f"{name:14s} entry {entry_ms:8.2f}ms  "
              f"reference {ref_ms:8.2f}ms  speedup {ref_ms / entry_ms:6.2f}x")
    print("all regimes agree exactly")
