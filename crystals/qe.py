"""Runs the inputs with Quantum ESPRESSO (PBE, GBRV 1.5, spin-polarised) and extracts the four outputs.
  python qe.py hosts WORKERS     natural size of each host (zero pressure) -> out/sizes.json
  python qe.py list WORKERS      all entries of materials.build(sizes) -> out/results.jsonl (can be restarted)
  python qe.py test ...          a few entries, timed"""
import json, os, re, shutil, subprocess, sys, time
from concurrent.futures import ThreadPoolExecutor
import numpy as np, materials
D = os.path.dirname(os.path.abspath(__file__)); PP = os.environ.get('PP', D + '/pp'); OUT = D + '/out'; W = os.environ.get('QW', '/tmp/qw'); os.makedirs(OUT, exist_ok=True); os.makedirs(W, exist_ok=True)
MAG = {'Cr', 'Mn', 'Fe', 'Co', 'Ni'}
F = {f.split('_')[0].capitalize(): f for f in sorted(os.listdir(PP), reverse=True) if 'plus4' not in f and f.lower().endswith('.upf')}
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
NP = int(os.environ.get('NP', 1))
def pw(x, tag, np_=NP):
    """lowest-energy result of one or two magnetic starts"""
    t0 = time.time(); best = None
    for j, start in enumerate((.7, .15) if any(e in MAG for e, _ in x['atoms']) else (.2,)):
        for beta, mix in ((.5, 'plain'), (.25, 'plain'), (.15, 'local-TF')):
            g = f'{tag}_{j}'; os.makedirs(f'{W}/{g}', exist_ok=True); open(f'{W}/{g}/i', 'w').write(inp(x, g, start, beta, mix))
            cmd = (['mpirun', '-np', str(np_), '--bind-to', 'none'] if np_ > 1 else []) + ['pw.x'] + (['-nk', str(np_)] if np_ > 1 else []) + ['-in', 'i']
            try: o = subprocess.run(cmd, cwd=f'{W}/{g}', env=ENV, capture_output=True, text=True, timeout=5400, stdin=subprocess.DEVNULL).stdout
            except subprocess.TimeoutExpired: o = ''
            try: r = parse(o)
            except Exception as e: r = None; print(tag, 'parse', repr(e), flush=True)
            if r is None: open(f'{OUT}/fail_{g}.txt', 'w').write(o[-6000:])
            shutil.rmtree(f'{W}/{g}', ignore_errors=True)
            if r: break
        if r and (best is None or r['energy'] < best['energy'] - 1e-5): best = dict(r, start=start, beta=beta)
    return dict(best or {}, ok=best is not None, seconds=round(time.time() - t0, 1))
def size(h):
    s, o, _, _, a = h; P = {}; k = '-'.join([s] + o)
    for it in range(4):
        for q in ((.97, 1., 1.03) if not P else (1.,)):
            b = round(a*q, 4)
            if b not in P: r = pw(dict(lattice=materials.S[s][0], atoms=materials.atoms(s, o), a=b), f'{k}_{b}'); P[b] = r.get('pressure_GPa')
        A = sorted((abs(p), b, p) for b, p in P.items() if p is not None)[:3]
        c = np.polyfit([p for _, b, p in A], [b for _, b, p in A], min(2, len(A) - 1)); n = float(np.polyval(c, 0)); done = abs(n - a) < .002 and it; a = min(max(n, a*.95), a*1.05)
        if done or A[0][0] < .15 and it: break
    print(k, round(a, 4), P, flush=True); return k, round(a, 4)
if __name__ == '__main__':
    mode, n = sys.argv[1], int(sys.argv[2])
    if mode == 'hosts':
        with ThreadPoolExecutor(n) as ex: R = dict(ex.map(size, materials.hosts()))
        json.dump(R, open(OUT + '/sizes.json', 'w'), indent=1)
    if mode == 'list':
        L = materials.build(json.load(open(OUT + '/sizes.json'))); f = OUT + '/results.jsonl'; have = {json.loads(l)['id'] for l in open(f)} if os.path.exists(f) else set(); todo = [x for x in L if x['id'] not in have]
        todo.sort(key=lambda x: -len(x['atoms'])*(2 if any(e in MAG for e, _ in x['atoms']) else 1)); print(len(todo), 'to do', flush=True); g = open(f, 'a')
        def one(x): r = dict(x, **pw(x, str(x['id']))); g.write(json.dumps(r) + '\n'); g.flush(); return r
        with ThreadPoolExecutor(n) as ex:
            for i, r in enumerate(ex.map(one, todo)):
                if i % 25 == 0: print(time.strftime('%T'), i, r['id'], r['ok'], r['seconds'], flush=True)
    if mode == 'test':
        H = list(materials.hosts())
        for i in map(int, sys.argv[3:]):
            s, o, _, _, a = H[i]; x = dict(lattice=materials.S[s][0], atoms=materials.atoms(s, o), a=a); print(s, o, a, pw(x, f't{i}', n), flush=True)
