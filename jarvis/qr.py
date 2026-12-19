"""QR code en pur Python (mode octets, correction M, versions 1 à 10), rendu en SVG.

Sert à la page de repli de l'envoi au téléphone : JB scanne le code avec l'appareil photo et télécharge le
fichier. Pas de dépendance (ni qrcode ni segno ne sont installés). Algorithme : norme ISO/IEC 18004, d'après
l'implémentation de référence de Nayuki (qrcodegen)."""
from __future__ import annotations

# correction M : (octets de correction par bloc, nombre de blocs) pour les versions 1 à 10
_ECC_M = {1: (10, 1), 2: (16, 1), 3: (26, 1), 4: (18, 2), 5: (24, 2), 6: (16, 4), 7: (18, 4), 8: (22, 4),
          9: (22, 5), 10: (26, 5)}
_FORMAT_M = 0                       # bits de format du niveau M


def _raw_modules(ver: int) -> int:
    n = (16 * ver + 128) * ver + 64
    if ver >= 2:
        align = ver // 7 + 2
        n -= (25 * align - 10) * align - 55
        if ver >= 7:
            n -= 36
    return n


def _data_codewords(ver: int) -> int:
    ecc, blocks = _ECC_M[ver]
    return _raw_modules(ver) // 8 - ecc * blocks


def _gf_mul(x: int, y: int) -> int:
    z = 0
    for i in reversed(range(8)):
        z = (z << 1) ^ ((z >> 7) * 0x11D)
        z ^= ((y >> i) & 1) * x
    return z


def _rs_divisor(degree: int) -> list[int]:
    result = [0] * (degree - 1) + [1]
    root = 1
    for _ in range(degree):
        for j in range(degree):
            result[j] = _gf_mul(result[j], root)
            if j + 1 < degree:
                result[j] ^= result[j + 1]
        root = _gf_mul(root, 0x02)
    return result


def _rs_remainder(data: list[int], divisor: list[int]) -> list[int]:
    result = [0] * len(divisor)
    for b in data:
        factor = b ^ result.pop(0)
        result.append(0)
        for i, coef in enumerate(divisor):
            result[i] ^= _gf_mul(coef, factor)
    return result


def _codewords(text: str) -> tuple[int, list[int]]:
    data = text.encode("utf-8")
    for ver in range(1, 11):
        count_bits = 8 if ver < 10 else 16
        capacity = _data_codewords(ver) * 8
        if 4 + count_bits + 8 * len(data) <= capacity:
            break
    else:
        raise ValueError("texte trop long pour le QR code (213 octets au plus)")
    bits: list[int] = []

    def put(value: int, n: int) -> None:
        bits.extend((value >> i) & 1 for i in reversed(range(n)))

    put(0b0100, 4)
    put(len(data), count_bits)
    for b in data:
        put(b, 8)
    put(0, min(4, capacity - len(bits)))
    put(0, (-len(bits)) % 8)
    pad = 0xEC
    while len(bits) < capacity:
        put(pad, 8)
        pad ^= 0xEC ^ 0x11
    words = [int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits), 8)]
    # blocs, correction d'erreurs, entrelacement
    ecc_len, nblocks = _ECC_M[ver]
    raw = _raw_modules(ver) // 8
    nshort = nblocks - raw % nblocks
    short_len = raw // nblocks
    div = _rs_divisor(ecc_len)
    blocks, k = [], 0
    for i in range(nblocks):
        dat = words[k:k + short_len - ecc_len + (0 if i < nshort else 1)]
        k += len(dat)
        ecc = _rs_remainder(dat, div)
        if i < nshort:
            dat = dat + [0]
        blocks.append(dat + ecc)
    out = []
    for i in range(len(blocks[0])):
        for j, blk in enumerate(blocks):
            if i != short_len - ecc_len or j >= nshort:
                out.append(blk[i])
    return ver, out


class _Grille:
    def __init__(self, ver: int):
        self.ver, self.size = ver, ver * 4 + 17
        self.m = [[False] * self.size for _ in range(self.size)]
        self.f = [[False] * self.size for _ in range(self.size)]

    def fixe(self, x: int, y: int, dark: bool) -> None:
        self.m[y][x], self.f[y][x] = dark, True

    def motifs(self) -> None:
        s = self.size
        for i in range(s):
            self.fixe(6, i, i % 2 == 0)
            self.fixe(i, 6, i % 2 == 0)
        for cx, cy in ((3, 3), (s - 4, 3), (3, s - 4)):
            for dy in range(-4, 5):
                for dx in range(-4, 5):
                    x, y = cx + dx, cy + dy
                    if 0 <= x < s and 0 <= y < s:
                        self.fixe(x, y, max(abs(dx), abs(dy)) not in (2, 4))
        pos = self.alignements()
        n = len(pos)
        for i in range(n):
            for j in range(n):
                if (i == 0 and j == 0) or (i == 0 and j == n - 1) or (i == n - 1 and j == 0):
                    continue
                for dy in range(-2, 3):
                    for dx in range(-2, 3):
                        self.fixe(pos[i] + dx, pos[j] + dy, max(abs(dx), abs(dy)) != 1)
        self.format(0)
        self.version()

    def alignements(self) -> list[int]:
        if self.ver == 1:
            return []
        n = self.ver // 7 + 2
        step = (self.ver * 8 + n * 3 + 5) // (n * 4 - 4) * 2
        return list(reversed([self.size - 7 - i * step for i in range(n - 1)] + [6]))

    def format(self, mask: int) -> None:
        data = _FORMAT_M << 3 | mask
        rem = data
        for _ in range(10):
            rem = (rem << 1) ^ ((rem >> 9) * 0x537)
        bits = (data << 10 | rem) ^ 0x5412
        bit = lambda i: (bits >> i) & 1 != 0      # noqa: E731
        s = self.size
        for i in range(6):
            self.fixe(8, i, bit(i))
        self.fixe(8, 7, bit(6))
        self.fixe(8, 8, bit(7))
        self.fixe(7, 8, bit(8))
        for i in range(9, 15):
            self.fixe(14 - i, 8, bit(i))
        for i in range(8):
            self.fixe(s - 1 - i, 8, bit(i))
        for i in range(8, 15):
            self.fixe(8, s - 15 + i, bit(i))
        self.fixe(8, s - 8, True)

    def version(self) -> None:
        if self.ver < 7:
            return
        rem = self.ver
        for _ in range(12):
            rem = (rem << 1) ^ ((rem >> 11) * 0x1F25)
        bits = self.ver << 12 | rem
        for i in range(18):
            b = (bits >> i) & 1 != 0
            a, c = self.size - 11 + i % 3, i // 3
            self.fixe(a, c, b)
            self.fixe(c, a, b)

    def donnees(self, words: list[int]) -> None:
        s, i, right = self.size, 0, self.size - 1
        while right >= 1:
            if right == 6:
                right = 5
            for vert in range(s):
                for j in range(2):
                    x = right - j
                    up = ((right + 1) & 2) == 0
                    y = s - 1 - vert if up else vert
                    if not self.f[y][x] and i < len(words) * 8:
                        self.m[y][x] = (words[i >> 3] >> (7 - (i & 7))) & 1 != 0
                        i += 1
            right -= 2

    def masque(self, mask: int) -> None:
        conds = [lambda x, y: (x + y) % 2 == 0, lambda x, y: y % 2 == 0, lambda x, y: x % 3 == 0,
                 lambda x, y: (x + y) % 3 == 0, lambda x, y: (x // 3 + y // 2) % 2 == 0,
                 lambda x, y: x * y % 2 + x * y % 3 == 0, lambda x, y: (x * y % 2 + x * y % 3) % 2 == 0,
                 lambda x, y: ((x + y) % 2 + x * y % 3) % 2 == 0]
        c = conds[mask]
        for y in range(self.size):
            for x in range(self.size):
                if not self.f[y][x] and c(x, y):
                    self.m[y][x] = not self.m[y][x]

    def penalite(self) -> int:
        """Pénalité simplifiée (suites de même couleur, carrés 2×2, équilibre) : choisit un masque lisible."""
        s, m, p = self.size, self.m, 0
        for lignes in (m, [list(col) for col in zip(*m)]):
            for row in lignes:
                run, prev = 0, None
                for v in row:
                    if v == prev:
                        run += 1
                        if run == 5:
                            p += 3
                        elif run > 5:
                            p += 1
                    else:
                        run, prev = 1, v
        for y in range(s - 1):
            for x in range(s - 1):
                if m[y][x] == m[y][x + 1] == m[y + 1][x] == m[y + 1][x + 1]:
                    p += 3
        dark = sum(v for row in m for v in row)
        p += abs(dark * 20 - s * s * 10) // (s * s) * 10
        return p


def matrice(text: str) -> list[list[bool]]:
    """La matrice du QR code (True = module noir), sans la marge."""
    ver, words = _codewords(text)
    best, best_p = None, None
    for mask in range(8):
        g = _Grille(ver)
        g.motifs()
        g.donnees(words)
        g.masque(mask)
        g.format(mask)
        p = g.penalite()
        if best_p is None or p < best_p:
            best, best_p = g, p
    return best.m


def svg(text: str, module: int = 6, marge: int = 4, couleur: str = "#000", fond: str = "#fff") -> str:
    m = matrice(text)
    n = len(m) + 2 * marge
    path = "".join(f"M{x + marge},{y + marge}h1v1h-1z" for y, row in enumerate(m) for x, v in enumerate(row) if v)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {n} {n}" width="{n * module}" height="{n * module}" '
            f'shape-rendering="crispEdges"><rect width="{n}" height="{n}" fill="{fond}"/>'
            f'<path d="{path}" fill="{couleur}"/></svg>')
