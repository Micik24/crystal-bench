"""python plan.py : before any computation, draws the secret part of the pool and writes the job files to private/v1
  seed.txt         256 random bits, made once, never in the code
  strains.json     per compound: 3 strains drawn from the seed, uniform in +-5 % with at least 1.5 % between them; first guess of a_eq (no secret)
  old_points.json  usable QE points of the first pool, by compound"""
import json, math, os, random, secrets, collections
import numpy as np, materials
D = os.path.dirname(os.path.abspath(__file__)); P = D + '/../../private/v1'; os.makedirs(P, exist_ok=True)
if not os.path.exists(P + '/seed.txt'): open(P + '/seed.txt', 'w').write(secrets.token_hex(32) + '\n')
seed = open(P + '/seed.txt').read().strip(); C = materials.compounds(); old = collections.defaultdict(list)
for l in open(D + '/../out/results.jsonl'):
    x = json.loads(l); k = materials.canon(x['lattice'], x['atoms']); assert k in C, x['id']
    if x['a'] not in {p['a'] for p in old[k]} and x['ok']: old[k].append({q: x[q] for q in ('a', 'pressure_GPa', 'band_gap_eV', 'magnetic_moment', 'band_width_eV', 'energy', 'abs_mag', 'start', 'beta', 'ok', 'seconds', 'id')})
import qe
R = dict(H=.31, Li=1.28, Be=.96, B=.84, C=.76, N=.71, O=.66, F=.57, Na=1.66, Mg=1.41, Al=1.21, Si=1.11, P=1.07, S=1.05, Cl=1.02, K=2.03, Ca=1.76, Sc=1.7, Ti=1.6, V=1.53, Cr=1.39, Mn=1.5, Fe=1.42, Co=1.38, Ni=1.24, Cu=1.32, Zn=1.22, Ga=1.22, Ge=1.2, As=1.19, Se=1.2, Br=1.2, Rb=2.2, Sr=1.95, Y=1.9, Zr=1.75, Nb=1.64, Mo=1.54, Tc=1.47, Ru=1.46, Rh=1.42, Pd=1.39, Ag=1.45, Cd=1.44, In=1.42, Sn=1.39, Sb=1.39, Te=1.38, I=1.39, Cs=2.44, Ba=2.15, La=2.07, Hf=1.75, Ta=1.7, W=1.62, Re=1.51, Os=1.44, Ir=1.41, Pt=1.36, Au=1.36, Hg=1.32, Tl=1.45, Pb=1.46, Bi=1.48)
def rad(c):
    """a at which the closest pair touches with covalent radii (Cordero)"""
    import itertools; L = np.array([[0, .5, .5], [.5, 0, .5], [.5, .5, 0]]) if c['lattice'] == 'fcc' else np.eye(3); G = np.array(list(itertools.product((-1, 0, 1), repeat=3)))@L
    return max((R[e] + R[f])/min(r for r in np.linalg.norm(np.array(q) - p + G, axis=1) if r > .01) for e, p in c['atoms'] for f, q in c['atoms'] if e != f)
eq = {k: qe.zero([(p['a'], p['pressure_GPa'], p['energy']) for p in v]) for k, v in old.items()}; eq = {k: v[0] for k, v in eq.items() if v}
ref = {}                                                                  # original of each host: own size if known, else the table
for c in C.values():
    for h, v in c['labels']:
        if v == 'original': ref[h] = (eq.get(c['key'], c['host_guess']), rad(c))
plan = {}
for k, c in C.items():
    r = random.Random(seed + ':strains:' + k); s = [0, 0, 0]
    while min(abs(a - b) for a, b in ((s[0], s[1]), (s[0], s[2]), (s[1], s[2]))) < 1.5: s = [round(r.uniform(-5, 5), 2) for _ in range(3)]
    a0, r0 = ref[c['host']]; same = c['lattice'] == C[next(q for q in C if (c['host'], 'original') in map(tuple, C[q]['labels']))]['lattice']; g = eq.get(k) or a0*rad(c)/r0*(1 if same else .97); plan[k] = dict(strains=s, guess=round(g, 3), bulk=round(min(max(2.2e4/g**3.5*len(c['atoms'])**.5, 25), 250)))
json.dump(plan, open(P + '/strains.json', 'w'), indent=0); json.dump(old, open(P + '/old_points.json', 'w'))
n = sum(a[2] for k in eq for a in qe.entries(eq[k], plan[k]['strains'], {p['a'] for p in old[k]})); Cq = [k for k in old if k in eq]
print(len(plan), 'compounds planned;', len(old), 'have old points,', len(eq), 'of them an own zero-pressure size already;', n, 'of', 3*len(eq), 'entries of those can be reused')
