"""Computes the v1.0 pool with Quantum ESPRESSO 7.6. Same physics as the first pool (PBE, GBRV 1.5, ecutwfc 50, ecutrho 400, nspin 2, mv smearing 0.01 Ry);
inp() and parse() are unchanged copies of ../qe.py (tests.py compares them). For every compound:
  1. size search: brackets zero pressure with QE runs (reusing the first pool's points), then fits a_eq inside the bracket. Never extrapolates.
  2. the three secret strains of the compound (strains.json, drawn beforehand by plan.py) are applied to ITS OWN a_eq. A strain is moved by at most
     0.5 % onto a point that is already computed; everything else is run.
  python qe.py run SLOTS      everything, can be restarted (runs.jsonl = all QE runs, eq.jsonl = sizes and chosen entries, both append-only)
  python qe.py check N SLOTS  recomputes N entries of the first pool to prove that this machine gives the same numbers
Environment: PP pseudopotentials, OUT data folder (strains.json, old_points.json in it), QW scratch."""
import heapq, json, os, re, shutil, subprocess, sys, threading, time
import numpy as np, materials
D = os.path.dirname(os.path.abspath(__file__)); PP = os.environ.get('PP', D + '/pp'); OUT = os.environ.get('OUT', D + '/../../private/v1'); W = os.environ.get('QW', '/tmp/qw'); TIMEOUT = 1800
MAG = {'Cr', 'Mn', 'Fe', 'Co', 'Ni'}
F = {f.split('_')[0].capitalize(): f for f in sorted(os.listdir(PP), reverse=True) if 'plus4' not in f and f.lower().endswith('.upf')} if os.path.isdir(PP) else {}
Z = {e: float(re.search(r'([\d.]+)\s+Z valence|z_valence="\s*([\d.E+]+)', open(f'{PP}/{f}', errors='replace').read()).group(1) or 0) for e, f in F.items()}
ENV = dict(os.environ, OMP_NUM_THREADS='1', OMPI_ALLOW_RUN_AS_ROOT='1', OMPI_ALLOW_RUN_AS_ROOT_CONFIRM='1')
def inp(x, tag, start, beta, mixing):
    sp = list(dict.fromkeys(e for e, _ in x['atoms'])); n = sum(Z[e] for e, _ in x['atoms'])
    mag = '\n'.join(f'starting_magnetization({i+1})={start if e in MAG else min(start, .2)}' for i, e in enumerate(sp))
    return f"""&control
calculation='scf', prefix='x', outdir='{W}/{tag}', pseudo_dir='{PP}', tstress=.true., verbosity='high', disk_io='none'
/
&system
ibrav={2 if x['lattice'] == 'fcc' else 1}, A={x['a']}, nat={len(x['atoms'])}, ntyp={len(sp)}, ecutwfc=50, ecutrho=400, occupations='smearing', smearing='mv', degauss=0.01
nspin=2, nbnd={int(n/2*1.15) + 6}
{mag}
/
&electrons
conv_thr=1d-8, mixing_beta={beta}, mixing_mode='{mixing}', electron_maxstep=120
/
ATOMIC_SPECIES
""" + '\n'.join(f'{e} 1.0 {F[e]}' for e in sp) + '\nATOMIC_POSITIONS alat\n' + '\n'.join(f'{e} {p[0]} {p[1]} {p[2]}' for e, p in x['atoms']) + '\nK_POINTS automatic\n' + ('10 10 10' if x['lattice'] == 'fcc' else '8 8 8') + ' 0 0 0\n'
def parse(o):
    if 'JOB DONE' not in o or 'convergence has been achieved' not in o: return None
    t = o.split('End of self-consistent')[-1]; ef = float(re.findall(r'the Fermi energy is\s+([-\d.]+)', t)[-1]); E = []
    for s in t.split('SPIN DOWN'):
        b = re.findall(r'bands \(ev\):\s*\n\n(.*?)\n\s*\n', s, re.S); E.append(np.array([[float(v) for v in re.findall(r'-?\d+\.\d{4}', q)] for q in b]))
    assert len(E) == 2 and E[0].shape == E[1].shape, [e.shape for e in E]
    R = sorted((e[:, i].min(), e[:, i].max()) for e in E for i in range(e.shape[1]))        # energy range of every band
    N = float(re.findall(r'number of electrons\s+=\s+([\d.]+)', o)[-1]); M = float(re.findall(r'total magnetization\s+=\s+([-\d.]+)', t)[-1]); gap = 0.
    if abs(M - round(M)) < .05 and (round(N) + round(M)) % 2 == 0:                            # whole number of filled bands per spin: insulator if they end below the empty ones
        u = [(round(N) + round(M))//2, (round(N) - round(M))//2]; vb = max(e[:, n-1].max() for e, n in zip(E, u)); cb = min(e[:, n].min() for e, n in zip(E, u)); gap = cb - vb if cb - vb > .01 else 0.
    top = vb if gap else ef; bot = top
    for lo, hi in sorted(R, key=lambda r: -r[1]):                                              # block of filled states that touches the top
        if lo >= top and gap: continue
        if lo < top and min(hi, top) >= bot - .5: bot = min(bot, lo)
    return dict(pressure_GPa=round(float(re.findall(r'P=\s*([-\d.]+)', t)[-1])/10, 2), band_gap_eV=round(float(gap), 2), magnetic_moment=round(abs(float(re.findall(r'total magnetization\s+=\s+([-\d.]+)', t)[-1])), 2), band_width_eV=round(float(top - bot), 2),
                energy=float(re.findall(r'^!\s+total energy\s+=\s+([-\d.]+)', o, re.M)[-1]), abs_mag=float(re.findall(r'absolute magnetization\s+=\s+([-\d.]+)', t)[-1]))
KEYS = ('pressure_GPa', 'band_gap_eV', 'magnetic_moment', 'band_width_eV')
class Slots:
    """CPU slots, handed out by priority, spread evenly over the NUMA nodes. Waiting threads sleep until it is their turn (no polling)."""
    def __init__(s, n):
        s.free = n; s.l = threading.Lock(); s.q = []; s.i = 0; d = '/sys/devices/system/node'; s.cpus = [open(f'{d}/{x}/cpulist').read().strip() for x in sorted(os.listdir(d)) if re.fullmatch(r'node\d+', x)] if os.path.isdir(d) else []; s.load = [0]*max(1, len(s.cpus))
    def go(s):
        while s.q and s.free >= s.q[0][2]: _, _, n, e, box = heapq.heappop(s.q); s.free -= n; k = s.load.index(min(s.load)); s.load[k] += n; box.append(k); e.set()
    def get(s, n, pri):
        e = threading.Event(); box = []
        with s.l: s.i += 1; heapq.heappush(s.q, (-pri, s.i, n, e, box)); s.go()
        e.wait(); return box[0]
    def put(s, n, k):
        with s.l: s.free += n; s.load[k] -= n; s.go()
lock = threading.Lock(); SL = None; RUNS = {}; HELPER = bool(os.environ.get('HELPER'))       # second machine: takes the cheapest entries first and leaves the size searches to the first one
def log(f, r):
    with lock, open(f'{OUT}/{f}', 'a') as g: g.write(json.dumps(r) + '\n')
def pw(x, tag, np_=1, cpus=None):
    """lowest-energy result of one or two magnetic starts; at most 30 minutes per pw.x job, a job that times out is not retried with other mixing"""
    t0 = time.time(); best = None; tries = []
    for j, start in enumerate((.7, .15) if any(e in MAG for e, _ in x['atoms']) else (.2,)):
        r = None
        for beta, mix in ((.5, 'plain'), (.25, 'plain'), (.15, 'local-TF')):
            g = f'{tag}_{j}'; os.makedirs(f'{W}/{g}', exist_ok=True); open(f'{W}/{g}/i', 'w').write(inp(x, g, start, beta, mix)); t1 = time.time(); late = False
            cmd = ['timeout', '-s', 'KILL', str(TIMEOUT)] + (['taskset', '-c', cpus] if cpus else []) + (['mpirun', '-np', str(np_), '--bind-to', 'none'] if np_ > 1 else []) + ['pw.x'] + (['-nk', str(np_)] if np_ > 1 else []) + ['-in', 'i']
            with open(f'{W}/{g}/o', 'w') as fo: p = subprocess.Popen(cmd, cwd=f'{W}/{g}', env=ENV, stdout=fo, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True)
            p.wait(); late = time.time() - t1 >= TIMEOUT
            if late: subprocess.run(['pkill', '-KILL', '-s', str(p.pid)])            # ranks that mpirun left behind
            o = open(f'{W}/{g}/o', errors='replace').read()
            try: r = None if late else parse(o)
            except Exception as e: r = None; print(tag, 'parse', repr(e), flush=True)
            tries.append([start, beta, 'timeout' if late else 'ok' if r else 'not converged', round(time.time() - t1)])
            if r is None: os.makedirs(f'{OUT}/failed', exist_ok=True); open(f'{OUT}/failed/{g}_{beta}.txt', 'w').write(o[-4000:])
            shutil.rmtree(f'{W}/{g}', ignore_errors=True)
            if r or late: break
        if r and (best is None or r['energy'] < best['energy'] - 1e-5): best = dict(r, start=start, beta=beta)
    return dict(best or {}, ok=best is not None, seconds=round(time.time() - t0, 1), tries=tries)
def tag(c, a): return re.sub(r'\W+', '-', f"{c['lattice']}-{c['key'][4:]}-{a}")
def run(c, a, pri, why):
    """one QE run, remembered across restarts"""
    a = round(a, 3); k = (c['key'], a)
    if k in RUNS: return RUNS[k]
    n = {2: 1, 3: 2, 5: 4}[len(c['atoms'])]; node = SL.get(n, pri)
    try: r = dict(key=c['key'], a=a, why=why, np=n, **pw(dict(lattice=c['lattice'], atoms=c['atoms'], a=a), tag(c, a), n, SL.cpus[node] if SL.cpus else None))
    finally: SL.put(n, node)
    RUNS[k] = r; log('runs.jsonl', r); return r
def zero(P):
    """P = [(a, pressure, energy)] -> (a_eq, bracket width, points near it) or None without a stable zero (pressure falling through 0). Of several, the one of lowest energy."""
    P = sorted(P); B = [(min(P[i][2], P[i+1][2]), i) for i in range(len(P) - 1) if P[i][1] >= 0 > P[i+1][1]]
    if not B: return None
    i = min(B)[1]; lo, hi = P[i], P[i+1]; lin = lo[0] + (hi[0] - lo[0])*lo[1]/(lo[1] - hi[1]); N = sorted((p for p in P if abs(p[0]/lin - 1) < .07), key=lambda p: abs(p[0] - lin))[:4]; a = lin
    if len(N) >= 3:                                                       # smooth fit through the nearest points, only accepted inside the bracket
        x = [p[0]/lin - 1 for p in N]; y = [p[1] for p in N]; z = [r.real for r in np.roots(np.polyfit(x, y, 2)) if abs(r.imag) < 1e-9 and lo[0] <= lin*(1 + r.real) <= hi[0]]
        if z: a = lin*(1 + min(z, key=abs))
    return float(a), hi[0]/lo[0] - 1, len(N)
def size(c, old, pri):
    """-> (a_eq or None, how, points)"""
    P = {p['a']: p for p in old}; g = c['guess']; bad = 0
    for it in range(12):
        Q = sorted((a, p['pressure_GPa'], p['energy']) for a, p in P.items() if p['ok']); z = zero(Q) if Q else None
        if z and z[1] < .05 and z[2] >= 3: return z[0], 'old points' if it == 0 else f'{it} new runs', len(Q)
        if z:                                                             # bracket known but wide or thin: run inside it, and beyond the zero if one end already sits on it
            a = z[0]; near = min(Q, key=lambda q: abs(q[0] - a))
            if abs(near[0]/a - 1) < .006: a *= 1 + (.015 if near[1] >= 0 else -.015)
        elif not Q: a = g*(1 + (0, .012, -.012, .03)[bad]) if bad < 4 else None
        else:
            up = min(q[1] for q in Q) >= 0; E = sorted(Q, reverse=up); a1, p1, _ = E[0]
            if not up and max(q[1] for q in Q) >= 0: up = False            # only an unstable zero: keep shrinking
            s = 0.
            if len(E) > 1 and (p1 - E[1][1])*(a1 - E[1][0]) < 0: s = abs(p1)*abs(a1 - E[1][0])/abs(p1 - E[1][1])/a1*(1.35 if up else .9)   # secant, corrected for the curvature of P(a)
            elif len(E) == 1: s = abs(p1)/(3*c['bulk'])*(1.2 if up else .9)
            s = min(max(s + .012, .02), .07); a = a1*(1 + s if up else 1 - s)
        if a is None or bad >= 4: return None, 'QE does not converge', len(Q)
        if not .6*g < a < 1.6*g: return None, 'no zero pressure between 0.6 and 1.6 of the first guess', len(Q)
        a = round(a, 3)
        while a in P: a = round(a + .004*a, 3)
        P[a] = run(c, a, pri, 'size'); bad += not P[a]['ok']
    return None, 'no stable bracket after 12 runs', len(P)
def entries(a0, strains, known):
    """-> [(planned strain, a, reused?)]. A planned strain moves by at most 0.5 % to a computed point, if it stays within +-5 % and at least 1.5 % from the other two"""
    s = list(strains); R = []; K = {a: 100*(a/a0 - 1) for a in known}
    for i in range(len(s)):
        ok = [(abs(t - s[i]), a, t) for a, t in K.items() if abs(t - s[i]) <= .5 and abs(t) <= 5 and all(abs(t - u) >= 1.5 for j, u in enumerate(s) if j != i)]
        p = s[i]; a = round(a0*(1 + p/100), 3)
        if ok: _, a, s[i] = min(ok)
        R.append([p, a, bool(ok)])
    return R
def compound(c, strains, old, eq):
    n = len(c['atoms']); cost = n*n*(2 if any(e in MAG for e, _ in c['atoms']) else 1)
    if HELPER: cost = -cost
    if c['key'] in eq: e = eq[c['key']]
    elif HELPER: return
    else:
        a0, how, m = size(c, old, 1000 + cost); known = {p['a'] for p in old if p['ok']} | {a for (k, a), r in list(RUNS.items()) if k == c['key'] and r['ok']}
        e = dict(key=c['key'], a_eq=a0 and round(a0, 4), how=how, points=m, entries=entries(a0, strains, known) if a0 else []); log('eq.jsonl', e)
    have = {p['a'] for p in old}; T = [threading.Thread(target=run, args=(c, a, cost, 'entry')) for _, a, _ in e['entries'] if a not in have]; [t.start() for t in T]; [t.join() for t in T]
def jl(f): return [json.loads(l) for l in open(f'{OUT}/{f}')] if os.path.exists(f'{OUT}/{f}') else []
if __name__ == '__main__':
    os.makedirs(W, exist_ok=True); mode = sys.argv[1]; plan = json.load(open(OUT + '/strains.json')); C = materials.compounds(); old = json.load(open(OUT + '/old_points.json')); SL = Slots(int(sys.argv[-1])); t0 = time.time()
    for k, p in plan.items(): C[k].update(guess=p['guess'], bulk=p['bulk'])
    if mode == 'check':
        L = [(k, p) for k in sorted(old) for p in old[k] if p['ok']]; L = L[::max(1, len(L)//int(sys.argv[2]))]
        def one(k, p): r = run(C[k], p['a'], 1, 'check'); log('check.jsonl', dict(key=k, a=p['a'], old={q: p[q] for q in KEYS + ('energy',)}, new={q: r.get(q) for q in KEYS + ('energy',)}, seconds=[p['seconds'], r['seconds']]))
        T = [threading.Thread(target=one, args=x) for x in L]; [t.start() for t in T]; [t.join() for t in T]; print('checked', len(L), round(time.time() - t0), 's')
    if mode == 'run':
        RUNS.update({(r['key'], r['a']): r for r in jl('runs.jsonl') if r['why'] != 'check' and not (not r['ok'] and any(t[2] == 'timeout' for t in r['tries']))}); eq = {e['key']: e for e in jl('eq.jsonl')}; only = json.load(open(os.environ['ONLY'])) if 'ONLY' in os.environ else list(C)      # ONLY: file with the keys to work on
        T = [threading.Thread(target=compound, args=(C[k], plan[k]['strains'], old.get(k, []), eq)) for k in only]; [t.start() for t in T]
        while any(t.is_alive() for t in T): time.sleep(30); print(time.strftime('%T'), 'compounds done', sum(not t.is_alive() for t in T), 'of', len(T), '| QE runs', len(RUNS), '| waiting', len(SL.q), '| free slots', SL.free, flush=True)
        print('ALL DONE', round((time.time() - t0)/60, 1), 'min', flush=True)
