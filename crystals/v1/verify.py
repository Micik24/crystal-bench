"""python verify.py : physics and fairness checks of the finished pool -> out/pool_stats.json (numbers only, no compounds or ids)"""
import collections, itertools, json, os
import numpy as np, materials, make_tasks as mt
D = os.path.dirname(os.path.abspath(__file__)); K = mt.K
C, eq, old, R, E = mt.load(); fin = {(x['key'], x['a']): x for x in mt.jl('results.jsonl')}; E = [dict(x, **{k: fin[x['key'], x['a']].get(k) for k in ('id', 'dropped', 'rivals', 'rival_entries')}) for x in E]; ok = [x for x in E if x['ok']]; pool = [x for x in E if x['id']]; S = {}
def show(k, v): S[k] = v; print(k + ':', json.dumps(v))
pct = lambda v, q=(10, 50, 90): [round(float(x), 2) for x in np.percentile(v, q)]
new = [r for (k, a), r in R.items()]
show('compounds planned / with own equilibrium / in the pool', [len(C), sum(bool(e['a_eq']) for e in eq.values()), len({x['key'] for x in pool})])
show('why some have no equilibrium', dict(collections.Counter(e['how'] for e in eq.values() if not e['a_eq'])))
show('entries planned / converged / twins removed / final', [len(E), len(ok), sum(x['dropped'] == 'twin of another entry' for x in E), len(pool)])
show('entries per compound', dict(sorted(collections.Counter(collections.Counter(x['key'] for x in pool).values()).items())))
show('source of the entries', dict(collections.Counter(x['source'] for x in pool)))
show('QE runs on this machine / converged / timeouts', [len(new), sum(r['ok'] for r in new), sum(t[2] == 'timeout' for r in new for t in r.get('tries', []))]); show('core-hours (process time, two threads per core)', round(sum(r['seconds']*r.get('np', 1) for r in new)/3600, 1))
show('versions in the pool', dict(collections.Counter(x['version'] for x in pool))); show('structures in the pool', dict(collections.Counter(x['structure'] for x in pool)))
# 1. energy and pressure: E(a2) - E(a1) against the integral of -P dV, over neighbouring sizes of every compound (all computed points)
pts, J = mt.jumps(C, old, R); d = np.array([abs(j[3] - j[4]) for j in J]); bad = [j for j, q in zip(J, d) if q > max(1.5, .05*abs(j[4]))]; far = [j for j, q in zip(J, d) if q > 3]
show('energy-pressure check: neighbouring pairs / within 0.5 GPa / within 1.5 GPa or 5 % / off by more than 3 GPa', [len(d), int((d <= .5).sum()), len(d) - len(bad), len(far)]); show('energy-pressure difference in GPa: median / 90th / 99th percentile', [round(float(np.percentile(d, q)), 3) for q in (50, 90, 99)])
show('pairs off by more than 3 GPa: compounds / with a change of the moment > 0.05', [len({j[0] for j in far}), sum(j[5] > .05 for j in far)]); hit = {(j[0], s) for j in far for s in j[1:3]}; show('pool entries next to such a jump (never used as an answer)', sum((x['key'], x['a']) in hit for x in pool))
json.dump(bad, open(mt.P + '/energy_pressure_outliers.json', 'w'), indent=0)
# 2. a_eq: refit with all points, compare with the value used for the entries
import qe
w = [abs(z[0]/eq[k]['a_eq'] - 1)*100 for k, v in pts.items() if eq[k]['a_eq'] for z in [qe.zero([(a, p['pressure_GPa'], p['energy']) for a, p in v.items()])] if z]; show('a_eq refitted with all points, change in %: median / 99th percentile / max', [round(float(np.percentile(w, q)), 3) for q in (50, 99, 100)])
# 3. pressure and centring by version, against the first pool
def centre(L, a0): g = collections.defaultdict(list); [g[x['key']].append(x['a']) for x in L]; return {k: 100*(np.mean(v)/a0[k] - 1) for k, v in g.items() if a0.get(k)}
a0 = {k: e['a_eq'] for k, e in eq.items()}; F = []
for l in open(D + '/../out/results.jsonl'):
    x = json.loads(l); x['key'] = materials.canon(x['lattice'], x['atoms']); x['host5'] = (x['host'], x['version'])
    if x['ok']: F.append(x)
def table(L, group):
    T = {}
    for v in dict.fromkeys(x['version'] for x in sorted(L, key=lambda x: materials.VERSIONS.index(x['version']))):
        M = [x for x in L if x['version'] == v]; c = centre(M, a0); T[v] = dict(entries=len(M), pressure_10_50_90=pct([x['pressure_GPa'] for x in M]), max_abs_pressure=round(max(abs(x['pressure_GPa']) for x in M), 1), centre_offset_percent_10_50_90=pct(list(c.values())))
    return T
show('v1 by version', table(pool, 'key')); show('first pool by version', table(F, 'host5'))
show('largest pressure, v1 / first pool', [max(abs(x['pressure_GPa']) for x in pool), max(abs(x['pressure_GPa']) for x in F)]); show('median |pressure|, v1 / first pool', [round(float(np.median([abs(x['pressure_GPa']) for x in L])), 1) for L in (pool, F)])
def auc(a, b): a, b = np.array(a), np.array(b); return round(float(((a[:, None] > b[None]).mean() + .5*(a[:, None] == b[None]).mean())), 3)
for nm, L in (('v1', pool), ('first pool', F)):
    c = centre(L, a0); ver = {x['key']: x['version'] for x in L}; o = [abs(c[k]) for k in c if ver[k] == 'original']; m = [abs(c[k]) for k in c if ver[k] != 'original']; p0 = [abs(x['pressure_GPa']) for x in L if x['version'] == 'original']; p1 = [abs(x['pressure_GPa']) for x in L if x['version'] != 'original']
    show(f'{nm}: can one tell modified from original crystals (0.5 = no) by |centre offset| / by |pressure|', [auc(m, o), auc(p1, p0)])
# 4. look-alikes and diversity
n = np.array([x['rivals'] for x in pool]); show('rival compounds per entry: none / 1-2 / 3-5 / 6-10 / >10', [int(((n >= a) & (n <= b)).sum()) for a, b in ((0, 0), (1, 2), (3, 5), (6, 10), (11, 999))]); show('rival compounds per entry 10/50/90 percentile', pct(n))
show('rival compounds per modified entry: share with >=3', round(float(np.mean([x['rivals'] >= 3 for x in pool if x['version'] != 'original'])), 2))
show('metals / magnetic, share', [round(float(np.mean([x['band_gap_eV'] == 0 for x in pool])), 2), round(float(np.mean([x['magnetic_moment'] > .1 for x in pool])), 2)]); show('strain within +-5 % / smallest spacing inside a compound (%)', [bool(max(abs(x['strain']) for x in pool) <= 5.02), round(min(abs(a['strain'] - b['strain']) for _, g in itertools.groupby(sorted(pool, key=lambda x: x['key']), key=lambda x: x['key']) for a, b in itertools.combinations(list(g), 2)), 2)])
chk = mt.jl('check.jsonl'); show('first-pool entries recomputed on the new machine / largest output difference / largest energy difference (Ry)', [len(chk), round(max(abs(c['old'][k] - c['new'][k]) for c in chk for k in K), 3), max(round(abs(c['old']['energy'] - c['new']['energy']), 8) for c in chk)])
os.makedirs(D + '/out', exist_ok=True); json.dump(S, open(D + '/out/pool_stats.json', 'w', newline='\n'), indent=1)
