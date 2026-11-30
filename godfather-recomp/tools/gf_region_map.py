#!/usr/bin/env python3
"""Address map from the European EBOOT (BLES00043 v1.01, the build the port was made from) to another release of
The Godfather: The Don's Edition (the US BLUS30023), built from the two decrypted EBOOT.elf files.

The port is written against EU addresses everywhere: hand patches to the lifted code, the hook files, the launch
settings and the toolkit's game-specific code. Another release is the same program compiled again (same link
order, same structure layouts, a few hundred functions changed), so every EU address has a counterpart that this
map gives. The map holds only addresses and deltas, no game code or data, so it can be published with the port.

  gf_region_map.py build <EU EBOOT.elf> <EU functions.json> <other EBOOT.elf> <other functions.json> <out.json>
        [--title-id BLUS30023] [--report <report.json>]
  gf_region_map.py lookup <map.json> <EU address> [...]

functions.json comes from ps3recomp/tools/ppu_loader.py.

How `build` pairs things up:
  code  The code range is split at every listed function and every `bl` target (the loader's list misses static
        functions). The chunks of both builds are paired by a sequence alignment of their instruction "shapes"
        (address fields masked), corrected by call-graph votes where a module was linked in another order. Paired
        chunks are aligned instruction by instruction; every aligned instruction gives one address pair.
  data  Each segment's contents are aligned word by word. Words that point into code are compared through the
        code map, words that point into data are first treated as interchangeable and then, in a second pass,
        compared through the first pass's data map. Uninitialised data (.bss) keeps its segment's delta.
  check Every aligned branch must land where the code map says, and the absolute data addresses the paired code
        builds (lis/addi, TOC slots) must agree with the data map. Both counts are printed and stored.
"""
import bisect
import collections
import difflib
import hashlib
import json
import struct
import sys


# ------------------------------------------------------------------------------------------------ ELF

class Elf:
    def __init__(self, path):
        self.d = open(path, "rb").read()
        d = self.d
        phoff = struct.unpack(">Q", d[0x20:0x28])[0]
        phentsize, phnum = struct.unpack(">HH", d[0x36:0x3A])
        self.segs = []
        for i in range(phnum):
            o = phoff + i * phentsize
            ptype, flags, off, va, pa, fsz, msz, al = struct.unpack(">IIQQQQQQ", d[o:o + 56])
            if ptype == 1 and msz:
                self.segs.append((va, va + msz, off, fsz, flags))
        shoff = struct.unpack(">Q", d[0x28:0x30])[0]
        shentsize, shnum = struct.unpack(">HH", d[0x3A:0x3E])
        self.sections = []
        for i in range(shnum if shoff else 0):
            o = shoff + i * shentsize
            name, stype, flags, addr, off, size = struct.unpack(">IIQQQQ", d[o:o + 40])
            if addr and size:
                self.sections.append((addr, addr + size, flags))
        # the code: the executable section(s) at the start of the first segment
        ex = [s for s in self.sections if s[2] & 4]
        self.text = (min(s[0] for s in ex), max(s[1] for s in ex)) if ex else (self.segs[0][0], self.segs[0][1])

    def seg(self, va):
        for s in self.segs:
            if s[0] <= va < s[1]:
                return s
        return None

    def word(self, va):
        s = self.seg(va)
        if not s or va - s[0] + 4 > s[3]:
            return 0
        o = s[2] + va - s[0]
        return struct.unpack(">I", self.d[o:o + 4])[0]

    def words(self, start, end):
        s = self.seg(start)
        o = s[2] + start - s[0]
        n = (end - start) // 4
        return list(struct.unpack(">%dI" % n, self.d[o:o + 4 * n]))

    def in_text(self, va):
        return self.text[0] <= va < self.text[1]

    def in_data(self, va):
        return not self.in_text(va) and self.seg(va) is not None


def load_funcs(path):
    fns = json.load(open(path))
    return sorted({int(f["start"], 16): (int(f["start"], 16), int(f["end"], 16),
                                         int(f["toc"], 16) if f.get("toc") else 0) for f in fns}.values())


# ------------------------------------------------------------------------------------- instructions

def sx16(v):
    return v - 0x10000 if v & 0x8000 else v


LOADSTORE = set(range(32, 56)) | {58, 62}
STORES = {36, 37, 38, 39, 44, 45, 47, 52, 53, 54, 55, 62}


def norm(w):
    """The instruction with every field that can hold an address (or part of one) masked."""
    op = w >> 26
    if op == 18:                      # b / bl
        return w & 0xFC000003
    if op == 16:                      # bc
        return w & 0xFFFF0003
    if op in (14, 15, 24, 25):        # addi addis ori oris
        return w & 0xFFFF0000
    if op in LOADSTORE:               # displacement may be the low half of an address
        return w & (0xFFFF0003 if op in (58, 62) else 0xFFFF0000)
    return w


def branch_target(pc, w):
    op = w >> 26
    if op == 18:
        li = w & 0x03FFFFFC
        if li & 0x02000000:
            li -= 0x04000000
        return li if w & 2 else pc + li
    if op == 16:
        bd = w & 0xFFFC
        if bd & 0x8000:
            bd -= 0x10000
        return bd if w & 2 else pc + bd
    return None


def address_refs(start, words, toc):
    """(pc, kind, address) for the absolute addresses a chunk builds: lis/addis + addi/ori/load/store on the
    same register (tracked in straight-line order) and TOC-relative accesses."""
    hi = {}
    out = []
    for i, w in enumerate(words):
        pc = start + 4 * i
        op = w >> 26
        rt = (w >> 21) & 31
        ra = (w >> 16) & 31
        imm = w & 0xFFFF
        if op == 15 and ra == 0:                         # lis rt, hi
            hi[rt] = (imm << 16) & 0xFFFFFFFF
            continue
        if op == 15 and ra == 2 and toc:                 # addis rt, r2, hi
            hi[rt] = (toc + (sx16(imm) << 16)) & 0xFFFFFFFF
            continue
        if op == 14 and ra in hi:                        # addi rt, ra, lo
            out.append((pc, "addi", (hi[ra] + sx16(imm)) & 0xFFFFFFFF))
        elif op == 24 and rt in hi and ra == rt:         # ori ra, rs, lo with rs == ra
            out.append((pc, "ori", hi[rt] | imm))
        elif op in LOADSTORE and ra in hi:
            disp = sx16(imm & 0xFFFC) if op in (58, 62) else sx16(imm)
            out.append((pc, "mem", (hi[ra] + disp) & 0xFFFFFFFF))
        elif op in LOADSTORE and ra == 2 and toc:
            disp = sx16(imm & 0xFFFC) if op in (58, 62) else sx16(imm)
            out.append((pc, "toc", (toc + disp) & 0xFFFFFFFF))
        elif op == 14 and ra == 2 and toc:
            out.append((pc, "tocaddi", (toc + sx16(imm)) & 0xFFFFFFFF))
        if op in (14, 15) or (op in LOADSTORE and op not in STORES) or op == 31:
            hi.pop(rt, None)
        elif op in (24, 25):
            hi.pop(ra, None)
    return out


def shape(words):
    return hashlib.sha1(struct.pack(">%dI" % len(words), *[norm(w) for w in words])).digest()


# ------------------------------------------------------------------------------------------ runs

class Runs:
    """[start, end) -> delta, sorted and non-overlapping."""

    def __init__(self, runs):
        self.r = sorted(runs)
        self.s = [x[0] for x in self.r]

    @staticmethod
    def from_pairs(pairs, max_gap):
        out = []
        for a, b in sorted(set(pairs)):
            dl = b - a
            if out and out[-1][2] == dl and a - out[-1][1] <= max_gap:
                out[-1][1] = a + 4
            elif out and a < out[-1][1]:
                continue
            else:
                out.append([a, a + 4, dl])
        return Runs(out)

    def get(self, a):
        k = bisect.bisect_right(self.s, a) - 1
        if k >= 0 and self.r[k][0] <= a < self.r[k][1]:
            return a + self.r[k][2]
        return None

    def merged(self):
        out = []
        for a, b, dl in self.r:
            if out and out[-1][2] == dl and out[-1][1] == a:
                out[-1][1] = b
            else:
                out.append([a, b, dl])
        return out


# ------------------------------------------------------------------------------------------ code

def partition(elf, fns):
    """Split the code at every listed start and every bl target, so every instruction is in a chunk."""
    lo, hi = elf.text[0], elf.text[1]
    fns = [f for f in fns if lo <= f[0] < hi]
    fstarts = [s for s, _, _ in fns]
    cuts = set(fstarts) | {lo}
    for pc, w in zip(range(lo, hi & ~3, 4), elf.words(lo, hi & ~3)):
        if w >> 26 == 18 and w & 3 == 1:
            t = branch_target(pc, w)
            if lo <= t < hi:
                cuts.add(t)
    cuts = sorted(cuts) + [hi & ~3]

    def toc_of(a):
        k = max(0, bisect.bisect_right(fstarts, a) - 1)
        return fns[k][2]
    return [(a, b, toc_of(a)) for a, b in zip(cuts, cuts[1:]) if b > a]


def refine_by_calls(ef, of, ew, ow, eh, oh, pairs):
    """Every paired caller with identical code says where each callee went; follow the majority, then pair
    leftovers of the same shape in order."""
    estart = {s: i for i, (s, _, _) in enumerate(ef)}
    ostart = {s: j for j, (s, _, _) in enumerate(of)}
    for _ in range(6):
        votes = {}
        for i, j, same in pairs:
            if not same:
                continue
            es, os_ = ef[i][0], of[j][0]
            for k, (x, y) in enumerate(zip(ew[i], ow[j])):
                if x >> 26 == 18 and x & 1 and y >> 26 == 18:
                    tx, ty = branch_target(es + 4 * k, x), branch_target(os_ + 4 * k, y)
                    if tx in estart and ty in ostart:
                        votes.setdefault(estart[tx], collections.Counter())[ostart[ty]] += 1
        cur = {i: j for i, j, _ in pairs}
        want = {}
        for i, c in votes.items():
            j, n = c.most_common(1)[0]
            if n * 2 > sum(c.values()) and cur.get(i) != j and (j not in want or want[j][0] < n):
                want[j] = (n, i)
        if not want:
            break
        moved = {i for _, i in want.values()}
        pairs = [p for p in pairs if p[0] not in moved and p[1] not in want]
        pairs += [(i, j, eh[i] == oh[j]) for j, (_, i) in want.items()]
        pairs.sort()
    pe, po = {p[0] for p in pairs}, {p[1] for p in pairs}
    le, lo = {}, {}
    for i in range(len(ef)):
        if i not in pe:
            le.setdefault(eh[i], []).append(i)
    for j in range(len(of)):
        if j not in po:
            lo.setdefault(oh[j], []).append(j)
    for h, iis in le.items():
        pairs += [(i, j, True) for i, j in zip(iis, lo.get(h, []))]
    return sorted(pairs)


def pair_code(E, O, ef, of):
    ew = [E.words(s, e) for s, e, _ in ef]
    ow = [O.words(s, e) for s, e, _ in of]
    eh = [shape(w) for w in ew]
    oh = [shape(w) for w in ow]
    pairs = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, eh, oh, autojunk=False).get_opcodes():
        if tag == "equal":
            pairs += [(i1 + k, j1 + k, True) for k in range(i2 - i1)]
        elif tag == "replace":
            j = j1
            for i in range(i1, i2):
                best, bj = 0.0, None
                for jj in range(j, min(j2, j + 8)):
                    r = difflib.SequenceMatcher(None, [norm(x) for x in ew[i]], [norm(x) for x in ow[jj]],
                                                autojunk=False).ratio()
                    if r > best:
                        best, bj = r, jj
                if bj is not None and best >= 0.6:
                    pairs.append((i, bj, False))
                    j = bj + 1
    return refine_by_calls(ef, of, ew, ow, eh, oh, pairs), ew, ow


# ------------------------------------------------------------------------------------------ data

def data_tokens(elf, start, end, cmap, dmap, other):
    """One token per word. Pointers into code compare through the code map (EU side) / raw (other side);
    pointers into data compare through dmap when there is one, else as a bare 'data pointer'."""
    out = []
    for w in elf.words(start, end):
        if w and elf.in_text(w):
            out.append(("T", w if other else cmap.get(w)))
        elif w and elf.in_data(w):
            out.append(("D", w if other else dmap.get(w)) if dmap else ("D",))
        else:
            out.append(w)
    return out


def pair_data(E, O, cmap, dmap):
    runs = []
    for (ea, eend, eoff, efs, ef), (oa, oend, ooff, ofs, of_) in zip(E.segs, O.segs):
        es = E.text[1] if ea <= E.text[0] < eend else ea
        os_ = O.text[1] if oa <= O.text[0] < oend else oa
        es, os_ = (es + 3) & ~3, (os_ + 3) & ~3
        ee, oe = ea + (efs & ~3), oa + (ofs & ~3)
        if ee > es and oe > os_:
            A = data_tokens(E, es, ee, cmap, dmap, False)
            B = data_tokens(O, os_, oe, cmap, dmap, True)
            sm = difflib.SequenceMatcher(None, A, B, autojunk=True)
            for tag, i1, i2, j1, j2 in sm.get_opcodes():
                if tag == "equal" or (tag == "replace" and i2 - i1 == j2 - j1):
                    runs.append([es + 4 * i1, es + 4 * i2, (os_ + 4 * j1) - (es + 4 * i1)])
        if eend > ea + efs:   # .bss: the same delta as the end of the segment's file contents
            runs.append([ea + efs, eend, (oa + ofs) - (ea + efs)])
    return Runs(runs)


# ------------------------------------------------------------------------------------------ build

def build(eu_elf, eu_fn, ot_elf, ot_fn, out_path, title_id="BLUS30023", report=None):
    E, O = Elf(eu_elf), Elf(ot_elf)
    ef, of = partition(E, load_funcs(eu_fn)), partition(O, load_funcs(ot_fn))
    pairs, ew, ow = pair_code(E, O, ef, of)

    code_pairs, ref_pairs, changed = [], [], []
    for i, j, same in pairs:
        (es, ee, etoc), (os_, oe, otoc) = ef[i], of[j]
        a, b = ew[i], ow[j]
        if same:
            ali = [(k, k) for k in range(len(a))]
        else:
            ali = []
            for blk in difflib.SequenceMatcher(None, [norm(x) for x in a], [norm(x) for x in b],
                                               autojunk=False).get_matching_blocks():
                ali += [(blk.a + k, blk.b + k) for k in range(blk.size)]
            changed.append([es, ee, os_, oe, len(ali)])
        code_pairs += [(es + 4 * ka, os_ + 4 * kb) for ka, kb in ali]
        ra = {pc: (k, v) for pc, k, v in address_refs(es, a, etoc)}
        rb = {pc: (k, v) for pc, k, v in address_refs(os_, b, otoc)}
        for ka, kb in ali:
            x, y = ra.get(es + 4 * ka), rb.get(os_ + 4 * kb)
            if x and y and x[0] == y[0]:
                ref_pairs.append((x[1], y[1]))
    cmap = Runs.from_pairs(code_pairs, 0x100)

    br_ok = br_bad = 0
    for i, j, same in pairs:
        if same:
            es, os_ = ef[i][0], of[j][0]
            for k, (x, y) in enumerate(zip(ew[i], ow[j])):
                tx = branch_target(es + 4 * k, x)
                if tx is not None:
                    if cmap.get(tx) == branch_target(os_ + 4 * k, y):
                        br_ok += 1
                    else:
                        br_bad += 1

    dmap = pair_data(E, O, cmap, None)
    dmap = pair_data(E, O, cmap, dmap)

    ref_ok, ref_bad, bad = 0, 0, collections.Counter()
    for a, b in ref_pairs:
        if E.in_data(a):
            if dmap.get(a) == b:
                ref_ok += 1
            else:
                ref_bad += 1
                bad[(a, b - a)] += 1

    # TOC bases (r2 values): not addresses of a word but of the middle of a TOC; take them from the paired code
    tocv = collections.defaultdict(collections.Counter)
    for i, j, _ in pairs:
        if ef[i][2] and of[j][2]:
            tocv[ef[i][2]][of[j][2]] += ef[i][1] - ef[i][0]
    tocs = sorted((a, c.most_common(1)[0][0]) for a, c in tocv.items())

    unpaired_e = sorted(set(range(len(ef))) - {p[0] for p in pairs})
    stats = {
        "code_chunks": [len(ef), len(of)], "paired": len(pairs),
        "identical": sum(1 for p in pairs if p[2]), "changed": len(changed),
        "branches_agree": br_ok, "branches_disagree": br_bad,
        "data_refs_agree": ref_ok, "data_refs_disagree": ref_bad,
    }
    res = {
        "from": {"title_id": "BLES00043", "eboot_sha256": hashlib.sha256(E.d).hexdigest()},
        "to": {"title_id": title_id, "eboot_sha256": hashlib.sha256(O.d).hexdigest()},
        "file_delta_spu": None,
        "stats": stats,
        "toc": [["%08X" % a, "%08X" % b] for a, b in tocs],
        "code": [["%08X" % a, "%08X" % b, dl] for a, b, dl in cmap.merged()],
        "data": [["%08X" % a, "%08X" % b, dl] for a, b, dl in dmap.merged()],
        "changed": [["%08X" % c[0], "%08X" % c[1]] for c in changed],
        "unpaired": [["%08X" % ef[i][0], "%08X" % ef[i][1]] for i in unpaired_e],
    }
    # file offset of the data the pipeline carves out of EBOOT.elf (SPU programs and local-store code): the
    # whole tail of the file moves with the second segment
    res["file_delta_spu"] = (O.segs[-1][2] - E.segs[-1][2]) if len(E.segs) == len(O.segs) else None
    with open(out_path, "w", newline="\n") as f:
        f.write("{\n")
        items = list(res.items())
        for n, (k, v) in enumerate(items):
            end = ",\n" if n + 1 < len(items) else "\n"
            if isinstance(v, list):
                f.write(' "%s": [\n' % k + ",\n".join("  " + json.dumps(x) for x in v) + "\n ]" + end)
            else:
                f.write(' "%s": %s' % (k, json.dumps(v)) + end)
        f.write("}\n")
    if report:
        json.dump({"data_ref_disagreements": [["%08X" % a, d, n] for (a, d), n in bad.most_common()]},
                  open(report, "w"), indent=1)
    print(json.dumps(stats, indent=1))
    print("code runs %d, data runs %d, changed chunks %d" % (len(res["code"]), len(res["data"]), len(changed)))


# ------------------------------------------------------------------------------------------ lookup

class Map:
    """EU address -> other release's address. None where there is no counterpart (an instruction of a
    changed function that has no match, or an address outside the executable)."""

    def __init__(self, path):
        m = json.load(open(path))
        self.m = m
        self.code = Runs([[int(a, 16), int(b, 16), dl] for a, b, dl in m["code"]])
        self.data = Runs([[int(a, 16), int(b, 16), dl] for a, b, dl in m["data"]])
        self.changed = [(int(a, 16), int(b, 16)) for a, b in m.get("changed", [])]
        self.title_id = m["to"]["title_id"]

    def addr(self, a):
        r = self.code.get(a)
        return r if r is not None else self.data.get(a)

    def in_changed(self, a):
        return any(s <= a < e for s, e in self.changed)


if __name__ == "__main__":
    a = sys.argv[1:]
    if len(a) >= 6 and a[0] == "build":
        opts = dict(zip(a[6::2], a[7::2]))
        build(*a[1:6], title_id=opts.get("--title-id", "BLUS30023"), report=opts.get("--report"))
    elif len(a) >= 3 and a[0] == "lookup":
        m = Map(a[1])
        for x in a[2:]:
            v = int(x, 16)
            r = m.addr(v)
            print("%08X -> %s%s" % (v, "%08X" % r if r is not None else "?", "  (changed function)" if m.in_changed(v) else ""))
    else:
        sys.exit(__doc__)
