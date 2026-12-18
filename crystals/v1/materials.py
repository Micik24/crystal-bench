"""v1.0 crystal pool: every (lattice, atoms) compound appears exactly once.
82 hosts: the 50 of the first pool plus 32 cheap new ones (CsCl type, fluorite/antifluorite, more rocksalt and zincblende).
Versions: original | same-column swap | neighbour swap (one electron more or fewer) | rearranged (same atoms, other sites)
          and for the first 50 hosts also the double changes: same-column swap + rearranged | neighbour swap + rearranged.
Duplicates are found with a canonical form that knows lattice translations, origin shifts and all 48 cubic symmetries.
  python materials.py      prints the pool statistics and fails if two compounds are equivalent"""
import collections, itertools
O, Q, H, Q3 = (0, 0, 0), (.25,)*3, (.5,)*3, (.75,)*3; X = [(.5, .5, 0), (.5, 0, .5), (0, .5, .5)]
# structure: (lattice, sites of the listed elements), the same after rearranging
S = {'rocksalt':    (('fcc', [O, H]), ('fcc', [O, Q])),
     'zincblende':  (('fcc', [O, Q]), ('fcc', [O, H])),
     'halfheusler': (('fcc', [O, Q, H]), ('fcc', [Q, O, H])),
     'perovskite':  (('sc', [O, H] + X), ('sc', [H, O] + X)),
     'cscl':        (('sc', [O, H]), ('fcc', [O, H])),              # 8 neighbours -> 6 neighbours
     'fluorite':    (('fcc', [O, Q, Q3]), ('fcc', [O, Q, H]))}      # second X atom moves to the other hole
# host | same-column swap | neighbour swap | first guess of a in angstrom (only the start of the size search)
OLD = {'rocksalt': '''Mg O|Ca O|Al O|4.25
Ca O|Sr O|Sc O|4.84
Sr O|Sr S|Y O|5.20
Ca S|Ca Se|K S|5.72
Sr Se|Ba Se|Sr Br|6.30
Ba Te|Sr Te|La Te|7.07
Li F|Na F|Li O|4.06
Na Cl|K Cl|Na S|5.69
K Br|K I|Ca Br|6.72
Mg S|Mg Se|Mg P|5.23
Ti N|Zr N|V N|4.25
Nb C|Ta C|Mo C|4.49
V N|Nb N|Cr N|4.12
Zr N|Hf N|Zr O|4.60
Hf C|Ti C|Hf N|4.65
Ta C|V C|W C|4.48
Sc N|Y N|Sc C|4.52
Cr N|Mo N|Mn N|4.19
Mn O|Mn S|Fe O|4.45
Ni O|Pd O|Cu O|4.19''', 'zincblende': '''Ga As|In As|Ge As|5.75
Al P|Ga P|Al S|5.50
In P|In Sb|Cd P|5.96
Zn Se|Zn Te|Ga Se|5.74
Cd Te|Hg Te|Cd Sb|6.62
B N|B P|C N|3.62
Si C|Ge C|Si N|4.38
Ga N|Al N|Zn N|4.55
Cu Cl|Cu Br|Cu S|5.43
Be S|Be Se|Be P|4.88''', 'halfheusler': '''Ti Ni Sn|Zr Ni Sn|Ti Ni Sb|5.95
Zr Co Sb|Hf Co Sb|Zr Ni Sb|6.09
Ti Co Sb|Ti Rh Sb|Ti Fe Sb|5.88
Nb Fe Sb|Ta Fe Sb|Nb Co Sb|5.96
V Fe Sb|V Ru Sb|Cr Fe Sb|5.79
Hf Ni Sn|Hf Pd Sn|Hf Co Sn|6.11
Li Mg P|Li Mg As|Li Al P|6.02
Li Zn As|Li Zn P|Li Ga As|5.98
Sc Pt Sb|Y Pt Sb|Sc Au Sb|6.37
Mn Pt Sb|Mn Ni Sb|Mn Au Sb|6.22''', 'perovskite': '''Sr Ti O|Ba Ti O|Sr V O|3.94
K Ta O|K Nb O|K W O|4.03
Ba Zr O|Ba Hf O|Ba Nb O|4.24
La Al O|La Ga O|La Si O|3.81
K Mg F|Rb Mg F|K Al F|4.06
Cs Pb I|Cs Pb Br|Cs Bi I|6.39
Sr Ru O|Ca Ru O|Sr Rh O|3.98
La Mn O|La Tc O|La Fe O|3.88
Ba Sn O|Ba Ge O|Ba Sb O|4.19
Na Nb O|Na Ta O|Na Mo O|3.98'''}
NEW = {'cscl': '''Cs Cl|Cs Br|Ba Cl|4.20
Cs I|Rb I|Cs Te|4.67
Tl Br|Tl Cl|Pb Br|4.10
Ni Al|Pd Al|Cu Al|2.90
Fe Al|Ru Al|Mn Al|2.88
Co Ti|Co Zr|Co V|2.99
Fe Ti|Ru Ti|Fe V|2.95
Ag Mg|Au Mg|Cd Mg|3.33
Cu Zn|Ag Zn|Cu Ga|2.97
Be Co|Be Rh|Be Ni|2.61
Mn Rh|Mn Ir|Fe Rh|3.04
La Ag|La Cu|La Cd|3.81
Hf Os|Zr Os|Hf Re|3.24''', 'fluorite': '''Ca F|Sr F|Sc F|5.50
Zr O|Hf O|Nb O|5.12
Pb F|Sn F|Bi F|6.00
C Be|Si Be|N Be|4.33
O Li|S Li|F Li|4.63
S Na|Se Na|Cl Na|6.56
Si Mg|Ge Mg|P Mg|6.36
Co Si|Rh Si|Ni Si|5.37
Au Al|Au Ga|Pt Al|6.06
Ti H|Zr H|V H|4.42''', 'rocksalt': '''Ag Cl|Ag Br|Cd Cl|5.61
Pb S|Pb Se|Bi S|6.00
Sn Te|Ge Te|Sb Te|6.40
Cd O|Zn O|In O|4.78
La N|La P|La C|5.31''', 'zincblende': '''Ag I|Cu I|Cd I|6.60
Zn S|Zn O|Ga S|5.45
Al Sb|Ga Sb|Al Te|6.23
B As|B Sb|Be As|4.82'''}
VERSIONS = ('original', 'same-column swap', 'neighbour swap', 'rearranged', 'same-column swap + rearranged', 'neighbour swap + rearranged')
MODIFIED = VERSIONS[1:]
OPS = [(p, s) for p in itertools.permutations(range(3)) for s in itertools.product((1, -1), repeat=3)]
FCC = [(0, 0, 0), (0, 2, 2), (2, 0, 2), (2, 2, 0)]                  # lattice translations in units of a/4
def canon(lattice, atoms):
    """same text for two crystals exactly when a lattice translation, origin shift, rotation or mirror maps one onto the other"""
    A = [(e, tuple(round(4*c) for c in p)) for e, p in atoms]; T = FCC if lattice == 'fcc' else FCC[:1]; best = None
    assert all(abs(4*c - round(4*c)) < 1e-9 for _, p in atoms for c in p)
    for _, o in A:
        for perm, s in OPS:
            k = sorted((e, min(tuple((s[i]*(p[perm[i]] - o[perm[i]]) + t[i]) % 4 for i in range(3)) for t in T)) for e, p in A)
            if best is None or k < best: best = k
    return lattice + ' ' + ' '.join(f"{e}{''.join(map(str, p))}" for e, p in best)
def sites(s, e, rearranged):
    lat, pos = S[s][rearranged]; e = list(e) + [e[-1]]*(len(pos) - len(e)); return lat, [(x, p) for x, p in zip(e, pos)]
def hosts():
    for gen, T in (('old', OLD), ('new', NEW)):
        for s, t in T.items():
            for l in t.splitlines(): o, a, b, x = l.split('|'); yield gen, s, o.split(), a.split(), b.split(), float(x)
def compounds():
    """canonical key -> compound; one that is reached from several hosts keeps all its (host, version) labels and counts as original if any label does"""
    C = {}
    for gen, s, o, a, b, x in hosts():
        for v, e, q in zip(VERSIONS, (o, a, b, o, a, b), (0, 0, 0, 1, 1, 1)):
            if gen == 'new' and '+' in v: continue
            lat, at = sites(s, e, q); k = canon(lat, at)
            c = C.setdefault(k, dict(key=k, lattice=lat, atoms=at, structure=s, labels=[], host_guess=x)); c['labels'].append((s + ' ' + ' '.join(o), v))
    for c in C.values(): c['labels'].sort(key=lambda l: VERSIONS.index(l[1])); c['host'], c['version'] = c['labels'][0]; c['atoms'] = sorted(c['atoms'], key=lambda t: t[1])
    return C
def name(c): return ' '.join(dict.fromkeys(e for e, _ in c['atoms']))
if __name__ == '__main__':
    C = compounds(); n = collections.Counter(c['version'] for c in C.values()); lab = sum(len(c['labels']) for c in C.values())
    print(len(list(hosts())), 'hosts,', lab, 'host x version combinations,', len(C), 'distinct compounds'); print(dict(n)); print(dict(collections.Counter(c['structure'] for c in C.values())))
    print('merged (one compound, several labels):', [(name(c), c['lattice'], [l for l in c['labels']]) for c in C.values() if len(c['labels']) > 1])
    els = sorted({e for c in C.values() for e, _ in c['atoms']}); print(len(els), 'elements:', *els)
    # independent check: equal composition and equal sorted interatomic distance lists by element pair would mean an equivalent crystal
    import numpy as np
    G = np.array(list(itertools.product(range(-2, 3), repeat=3))); f = collections.defaultdict(list)
    for c in C.values():
        L = np.array([[0, .5, .5], [.5, 0, .5], [.5, .5, 0]]) if c['lattice'] == 'fcc' else np.eye(3); D = []
        for e, p in c['atoms']:
            for e2, p2 in c['atoms']: D += [(e, e2, r) for r in np.linalg.norm(np.array(p2) - p + G@L, axis=1).round(3) if .01 < r < 1.3]
        f[str(sorted(D))].append(c['key'])
    dup = [v for v in f.values() if len(v) > 1]; print('equivalent pairs left (distance test):', dup); assert not dup
