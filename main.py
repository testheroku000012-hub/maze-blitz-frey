"""64-Maze Blitz: exact fastest Python maze solver.

Regime dispatch per maze, all standard library:
  * checkerboard half-bitboard bidirectional BFS (the workhorse),
  * monotone half-bitboard fast path when the grid is mostly open
    and no long interior wall run blocks the monotone rectangle,
  * corridor-jump junction Dijkstra for serpentine/spiral mazes
    whose corridors are long straight runs.

Checkerboard planes: with an odd row stride S, the string index
i = r*S + c has parity (r+c) parity, so splitting the translated
grid bytes into even/odd positions gives the two colours of the
chessboard, each as one big integer parsed by int(..., 2) in C.
A frontier expansion is then three shifts, three ORs and one AND
on a half-size integer.  Only the start colour's visited set is
tracked (the other colour's frontier is a walk set, which still
detects the exact distance by parity), so the remaining-mask
update happens every second layer.  Both ends expand alternately;
the first frontier intersection is at total depth = distance, and
a boxed-in end dies in a few layers instead of exploring the maze.
"""

import heapq
import os
import re
import sys

_NOT_WALL = re.compile(rb"[^#]")
_TO_BITS = bytes.maketrans(b"#.\nSE", b"01011")
_TO_WALL = bytes.maketrans(b"\n", b"#")
_interior_cache = {}


def _corridor(rows, cols, data, pos, end, si, ei):
    """Junction Dijkstra with straight-run jumps.

    Nodes are cells whose degree is not two (plus S and E); an edge
    walk follows a corridor, jumping a whole straight run at once
    when the run is long, stopping at the first branch cell found
    by a C regex scan of the neighbouring rows/columns.
    """
    stride = cols + 1
    grid = (b"#" * stride + data[pos:end] + b"#" * stride).translate(_TO_WALL)
    start = si + stride
    target = ei + stride
    dist = {start: 0}
    heap = [(0, start)]
    search = _NOT_WALL.search
    while heap:
        d, u = heapq.heappop(heap)
        if d != dist.get(u):
            continue
        if u == target:
            return d
        for step0 in (1, -1, stride, -stride):
            cur = u + step0
            if grid[cur] == 35:
                continue
            step = step0
            length = 1
            while cur != target and cur != start:
                if step == 1 or step == -1:
                    p1 = cur - stride
                    p2 = cur + stride
                else:
                    p1 = cur - 1
                    p2 = cur + 1
                a_open = grid[p1] != 35
                b_open = grid[p2] != 35
                s_open = grid[cur + step] != 35
                if a_open + b_open + s_open != 1:
                    break
                if s_open:
                    if step == 1:
                        e = grid.find(35, cur)
                        run = e - cur
                        if run > 8:
                            off = run
                            m = search(grid[cur - stride:e - stride], 1)
                            if m and m.start() < off:
                                off = m.start()
                            m = search(grid[cur + stride:e + stride], 1)
                            if m and m.start() < off:
                                off = m.start()
                            if cur < target < e and target // stride == cur // stride:
                                off = min(off, target - cur)
                            if cur < start < e and start // stride == cur // stride:
                                off = min(off, start - cur)
                            jump = min(off, run - 1)
                            if jump > 0:
                                cur += jump
                                length += jump
                                continue
                    elif step == -1:
                        e = grid.rfind(35, 0, cur)
                        run = cur - e
                        if run > 8:
                            off = run
                            for base in (e + 1 - stride, e + 1 + stride):
                                seg = grid[base:base + run - 1]
                                for ch in (46, 83, 69):
                                    k = seg.rfind(ch)
                                    if k >= 0 and run - 1 - k < off:
                                        off = run - 1 - k
                            if e < target < cur and target // stride == cur // stride:
                                off = min(off, cur - target)
                            if e < start < cur and start // stride == cur // stride:
                                off = min(off, cur - start)
                            jump = min(off, run - 1)
                            if jump > 0:
                                cur -= jump
                                length += jump
                                continue
                    elif step == stride:
                        run = grid[cur::stride].find(35)
                        if run > 8:
                            off = run
                            m = search(grid[cur - 1::stride], 1, run)
                            if m and m.start() < off:
                                off = m.start()
                            m = search(grid[cur + 1::stride], 1, run)
                            if m and m.start() < off:
                                off = m.start()
                            if target > cur and (target - cur) % stride == 0:
                                off = min(off, (target - cur) // stride)
                            if start > cur and (start - cur) % stride == 0:
                                off = min(off, (start - cur) // stride)
                            jump = min(off, run - 1)
                            if jump > 0:
                                cur += jump * stride
                                length += jump
                                continue
                    else:
                        run = grid[cur::-stride].find(35)
                        if run > 8:
                            off = run
                            m = search(grid[cur - 1::-stride], 1, run)
                            if m and m.start() < off:
                                off = m.start()
                            m = search(grid[cur + 1::-stride], 1, run)
                            if m and m.start() < off:
                                off = m.start()
                            if target < cur and (cur - target) % stride == 0:
                                off = min(off, (cur - target) // stride)
                            if start < cur and (cur - start) % stride == 0:
                                off = min(off, (cur - start) // stride)
                            jump = min(off, run - 1)
                            if jump > 0:
                                cur -= jump * stride
                                length += jump
                                continue
                    cur += step
                    length += 1
                elif a_open:
                    step = p1 - cur
                    cur = p1
                    length += 1
                else:
                    step = p2 - cur
                    cur = p2
                    length += 1
            nd = d + length
            if nd < dist.get(cur, 1 << 60):
                dist[cur] = nd
                heapq.heappush(heap, (nd, cur))
    return -1


def _half_bidir(o0, o1, fa, fb, pb, h, big_h):
    """Bidirectional checkerboard BFS, unrolled in cycles of four.

    Side A starts on plane 0; pb is side B's start plane.  In each
    cycle A and B each expand twice: first onto the other colour
    masked by its open mask, then back masked by the remaining
    start-colour mask, which is then updated.
    """
    ra = o0 ^ fa
    rb = (o0 if pb == 0 else o1) ^ fb
    d = 0
    if pb == 0:
        while True:
            fa = (fa | (fa << 1) | (fa >> h) | (fa << big_h)) & o1
            d += 1
            if not fa:
                return -1
            fb = (fb | (fb << 1) | (fb >> h) | (fb << big_h)) & o1
            d += 1
            if fa & fb:
                return d
            if not fb:
                return -1
            fa = ((fa >> 1) | fa | (fa >> big_h) | (fa << h)) & ra
            ra ^= fa
            d += 1
            if not fa:
                return -1
            fb = ((fb >> 1) | fb | (fb >> big_h) | (fb << h)) & rb
            rb ^= fb
            d += 1
            if fa & fb:
                return d
            if not fb:
                return -1
    while True:
        fa = (fa | (fa << 1) | (fa >> h) | (fa << big_h)) & o1
        d += 1
        if fa & fb:
            return d
        if not fa:
            return -1
        fb = ((fb >> 1) | fb | (fb >> big_h) | (fb << h)) & o0
        d += 1
        if not fb:
            return -1
        fa = ((fa >> 1) | fa | (fa >> big_h) | (fa << h)) & ra
        ra ^= fa
        d += 1
        if fa & fb:
            return d
        if not fa:
            return -1
        fb = (fb | (fb << 1) | (fb >> h) | (fb << big_h)) & rb
        rb ^= fb
        d += 1
        if not fb:
            return -1


def _half_mono(o0, o1, fa, fb, pb, h, big_h, dr, dc):
    """Bidirectional monotone search; distance or -2 if none exists.

    Only the two moves that shrink the Manhattan distance are used,
    so each expansion is one shift, one OR and one AND.  A meeting
    of the frontiers proves the Manhattan distance is attainable.
    dr/dc are the signs of (exit-start) and are both nonzero here.
    """
    ra = o0 ^ fa
    rb = (o0 if pb == 0 else o1) ^ fb

    def shifts(plane, vr, vc):
        # Bit shifts for the vertical/horizontal monotone moves.
        if plane == 0:
            return (-h if vr > 0 else big_h, 0 if vc > 0 else 1)
        return (-big_h if vr > 0 else h, -1 if vc > 0 else 0)

    a0 = shifts(0, dr, dc)
    a1 = shifts(1, dr, dc)
    b0 = shifts(0, -dr, -dc)
    b1 = shifts(1, -dr, -dc)
    pla = 0
    plb = pb
    da = db = d = 0
    while True:
        s1, s2 = a0 if pla == 0 else a1
        nf = ((fa << s1) if s1 > 0 else (fa >> -s1) if s1 < 0 else fa) | \
             ((fa << s2) if s2 > 0 else (fa >> -s2) if s2 < 0 else fa)
        pla ^= 1
        da += 1
        d += 1
        nf &= (o1 if pla else o0) if da & 1 else ra
        if not da & 1:
            ra ^= nf
        fa = nf
        if pla == plb and fa & fb:
            return d
        if not fa:
            return -2
        s1, s2 = b0 if plb == 0 else b1
        nf = ((fb << s1) if s1 > 0 else (fb >> -s1) if s1 < 0 else fb) | \
             ((fb << s2) if s2 > 0 else (fb >> -s2) if s2 < 0 else fb)
        plb ^= 1
        db += 1
        d += 1
        nf &= (o1 if plb else o0) if db & 1 else rb
        if not db & 1:
            rb ^= nf
        fb = nf
        if pla == plb and fa & fb:
            return d
        if not fb:
            return -2


def _interior_masks(rows, stride):
    key = (rows, stride)
    cached = _interior_cache.get(key)
    if cached is None:
        if rows > 8:
            pat = b"0" * (4 * stride) + b"1" * ((rows - 8) * stride) \
                + b"0" * (4 * stride)
        else:
            pat = b"0" * (rows * stride)
        p0 = pat[::2]
        p1 = pat[1::2]
        if len(p0) > len(p1):
            p1 = p1 + b"0"
        cached = (int(p0, 2), int(p1, 2))
        _interior_cache[key] = cached
    return cached


def _long_h_runs(w0, w1):
    """Starts of horizontal runs of at least eight set cells."""
    a0 = w0 & w1 & (w0 << 1) & (w1 << 1) & (w0 << 2) & (w1 << 2) \
        & (w0 << 3) & (w1 << 3)
    a1 = w1 & (w0 << 1) & (w1 << 1) & (w0 << 2) & (w1 << 2) \
        & (w0 << 3) & (w1 << 3) & (w0 << 4)
    return a0.bit_count() + a1.bit_count()


def _long_v_runs(w0, w1, h, big_h, stride):
    """Starts of vertical runs of at least eight set cells."""
    s = stride
    a0 = w0 & (w1 << h) & (w0 << s) & (w1 << (s + h)) & (w0 << (2 * s)) \
        & (w1 << (2 * s + h)) & (w0 << (3 * s)) & (w1 << (3 * s + h))
    a1 = w1 & (w0 << big_h) & (w1 << s) & (w0 << (s + big_h)) \
        & (w1 << (2 * s)) & (w0 << (2 * s + big_h)) & (w1 << (3 * s)) \
        & (w0 << (3 * s + big_h))
    return a0.bit_count() + a1.bit_count()


def solve_data(data):
    nl = data.find(10)
    total = int(data[:nl])
    pos = nl + 1
    answers = []
    for _ in range(total):
        nl = data.find(10, pos)
        hdr = data[pos:nl].split()
        rows = int(hdr[0])
        cols = int(hdr[1])
        pos = nl + 1
        end = pos + rows * (cols + 1)
        si = data.find(83, pos, end) - pos
        ei = data.find(69, pos, end) - pos
        sr, sc = divmod(si, cols + 1)
        er, ec = divmod(ei, cols + 1)
        # Odd stride makes string-index parity the chessboard colour.
        if cols % 2 == 0:
            stride = cols + 1
            grid = data[pos:end].translate(_TO_BITS)
        else:
            stride = cols + 2
            grid = b"00".join(data[pos:end].split(b"\n")[:-1]) \
                .translate(_TO_BITS) + b"00"
        p0 = grid[::2]
        p1 = grid[1::2]
        if len(p0) > len(p1):
            p1 = p1 + b"0"
        length = len(p0)
        o0 = int(p0, 2)
        o1 = int(p1, 2)
        ia = sr * stride + sc
        ib = er * stride + ec
        pa = ia & 1
        pb = (ib & 1) ^ pa
        h = (stride - 1) // 2
        big_h = (stride + 1) // 2
        cells = rows * cols
        open_count = o0.bit_count() + o1.bit_count()
        result = None
        mono_try = False
        dr = dc = 0
        if open_count * 5 >= cells * 4:
            # Mostly open: try the monotone path unless a long
            # interior wall run (room walls) blocks it.
            dr = (er > sr) - (er < sr)
            dc = (ec > sc) - (ec < sc)
            if dr and dc:
                i0, i1 = _interior_masks(rows, stride)
                if _long_h_runs(i0 & ~o0, i1 & ~o1) <= open_count // 250 + 4:
                    mono_try = True
        elif open_count * 100 < cells * 56:
            # Sparse tree-like maze: corridor jumps win only when
            # corridors are long straight runs (serpentine/spiral),
            # not for short-segment perfect mazes.
            adj = (o0 & o1).bit_count() + (o0 & (o1 << 1)).bit_count() \
                + (o0 & (o1 << h)).bit_count() \
                + (o0 & (o1 >> big_h)).bit_count()
            if adj * 100 < open_count * 108 and \
                    _long_h_runs(o0, o1) \
                    + _long_v_runs(o0, o1, h, big_h, stride) \
                    > open_count // 8:
                result = _corridor(rows, cols, data, pos, end, si, ei)
        if result is None:
            if pa:
                o0, o1 = o1, o0
            fa = 1 << (length - 1 - ia // 2)
            fb = 1 << (length - 1 - ib // 2)
            if mono_try:
                found = _half_mono(o0, o1, fa, fb, pb, h, big_h, dr, dc)
                result = found if found >= 0 else \
                    _half_bidir(o0, o1, fa, fb, pb, h, big_h)
            else:
                result = _half_bidir(o0, o1, fa, fb, pb, h, big_h)
        answers.append(result)
        pos = end
    return answers


def main():
    argv = sys.argv
    if len(argv) > 2:
        with open(argv[1], "rb") as fh:
            data = fh.read()
        out_path = argv[2]
    else:
        try:
            names = [n for n in os.listdir("/input") if n.endswith(".in")]
        except OSError:
            names = []
        if names:
            name = names[0]
            with open("/input/" + name, "rb") as fh:
                data = fh.read()
            out_path = "/output/" + name[:-3] + ".out"
        else:
            data = sys.stdin.buffer.read()
            out_path = None
    text = "\n".join(map(str, solve_data(data))) + "\n"
    if out_path is None:
        os.write(1, text.encode())
    else:
        fd = os.open(out_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)
        os.write(fd, text.encode())
        os.close(fd)
    os._exit(0)


if __name__ == "__main__":
    main()
