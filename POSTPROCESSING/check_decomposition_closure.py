import argparse
import gc
import json
import os
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use('Agg')

"""
Closure of the decomposition of the cumulative extreme exceedance associated with ETCs (Eqs. 6-8 of the paper),
for the reply to reviewer 2 (round 2): numerical example at one grid point, and check over the whole domain.

Notation (paper): T_ETC = number of time steps with an ETC within 1000 km and V above the threshold V_th (99th
percentile); mean V_ETC = mean of V over these time steps; mean EE_V|ETC = mean V_ETC - V_th;
EE_V,cum|ETC = T_ETC * mean EE_V|ETC. For a dataset SIM compared with a reference REF, Eq. 8 is an exact identity:
  Delta EE_V,cum|ETC = T_ETC^REF Delta mean V_ETC - T_ETC^REF Delta V_th + mean EE_V|ETC^SIM Delta T_ETC
  - biases (Figs. 4 and 6, ERA5 grid): REF = ERA5, SIM = CRCM6 simulation;
  - projected changes (Figs. 9 and 10, CRCM6 grid): REF = hist, SIM = fut, with the historical percentile as
    threshold in both periods (threshold term 0).

The fields are those of the figures: the cells of the figure notebooks (PLOT/plot_map_ETCs_diff_w_ERA5.ipynb and
PLOT/plot_map_ETCs_diff_hist_w_future.ipynb) that come before their first figure (imports, loading, plotting
functions) are run as they are, then the cells of the four figures up to their savefig line, with the plotting
function replaced by a stub that keeps its arguments (as in PLOT/plot_map_ETCs_RCM_vs_driving.py).

Domain check: over all the grid points shown in the figures, share of the points where the three terms add up to
the total (machine precision), max |sum of the three terms - total|, and share of the points where a term is not
finite (regridding artefact, issue 1 below).

Outputs (ALL/CLOSURE/, suffix of the notebooks, _noTC with tc_filter = 'phase'):
  - closure_point{tag}.csv / .md  : table at the grid point (default: Montreal), CRCM6-ERA5 vs ERA5 and
                                    CRCM6-MPI-ESM1-2-HR fut vs hist, precipitation and wind;
  - closure_domain{tag}.csv / .md : domain check for every simulation, variable and comparison.

Usage: python check_decomposition_closure.py [--point LAT LON]   (job: JOBS/check_decomposition_closure.sh)

Issues of the chain found while writing this check (round 2, December 2026). None of them changed the patterns or
orders of magnitude of the figures of the paper.
  1. Regridding to the ERA5 grid (POSTPROCESSING/regrid_over_ERA5_grid.ipynb) uses different methods for the
     totals (conservative), the counts (nearest neighbour) and the percentiles (bilinear), so total / count on the
     ERA5 grid is not a regridded mean. Where the nearest count is 0 but the conservative total is positive
     (0.01-0.6 % of the points), the intensity term is infinite and not drawn. With a few points near the edge of
     the CRCM6 domain where a regridded input is missing, this leaves 0.25-1 % of the points shown in Figs. 4 and 6
     without closure (intensity term not drawn; total drawn). Better: regrid totals and counts with the same
     (conservative) method, or compute the decomposition on the native grid and regrid the terms.
  2. The decomposition is copy-pasted in about 27 notebook cells (annual and seasonal maps, supplementary figures,
     IMERG), with computation and plotting in the same cells, which is why this check has to run the notebook cells.
     Better: one function (or script) that computes the total and the three terms and writes them to NetCDF, used
     by every figure.

Author: Dr Victorien De Meyer
Year: 2026
"""

PLOT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'PLOT')
OUT_DIR = '/home/vdemeyer/projects/rrg-gachon/vdemeyer/ALL/CLOSURE'
POINT = (45.5, -73.6)                                                  # Montreal
BIAS_FIGURES = {'pr': 'PR_hist_vs_ERA5', 'ws': 'WS_hist_vs_ERA5'}      # Figs. 4 and 6
CHANGE_FIGURES = {'pr': 'PR_fut_vs_hist', 'ws': 'WS_fut_vs_hist'}      # Figs. 9 and 10
NAME = {'pr': 'pr', 'ws': 'surf_wind'}
PAIRS = {'UBD': 'UBG', 'UBE': 'UBH', 'UBF': 'UBI'}
EXAMPLE_BIAS, EXAMPLE_CHANGE = 'UBB', 'UBE'                            # CRCM6-ERA5, CRCM6-MPI-ESM1-2-HR
LABEL = {'UBB': 'CRCM6-ERA5', 'UBE': 'CRCM6-MPI-ESM1-2-HR'}
UNITS = {'pr': {'h': 'h', 'V': 'mm h-1', 'EE': 'mm'},
         'ws': {'h': 'h', 'V': 'm s-1', 'EE': 'm s-1'}}   # cumulative exceedances as in the figures (sum over hours)


def notebook_code(name):
    """Code cells of a figure notebook, without the IPython magics and shell lines."""
    with open(f'{PLOT_DIR}/{name}') as f:
        cells = json.load(f)['cells']
    return ['\n'.join(l for l in ''.join(c['source']).splitlines() if not l.lstrip().startswith(('%', '!')))
            for c in cells if c['cell_type'] == 'code']


def setup_notebook(name):
    """Runs the cells of a figure notebook that come before its first figure; returns its namespace and cells."""
    cells = notebook_code(name)
    ns = {}
    for code in cells[:next(i for i, c in enumerate(cells) if 'savefig' in c)]:
        exec(code, ns)
    return ns, cells


def figure_call(ns, cells, stem, plot_function):
    """Runs the cell that saves ALL/PLOT/<stem><tc_tag>.png up to its savefig line, with the plotting function
    replaced by a stub, and returns the arguments of the plotting call."""
    target = f'/{stem}{{tc_tag}}.png'
    lines = next(c for c in cells if any(l.startswith('plt.savefig') and target in l for l in c.splitlines())).splitlines()
    code = '\n'.join(lines[:next(i for i, l in enumerate(lines) if l.startswith('plt.savefig') and target in l)])
    calls, real = [], ns[plot_function]
    ns[plot_function] = lambda *args, **kwargs: calls.append((args, kwargs))
    try:
        exec(code, ns)
    finally:
        ns[plot_function] = real
    (args, kwargs), = calls
    return args, kwargs


def arr(da):
    return np.asarray(da, dtype=float)


def load_bias():
    """Inputs and plotted terms of Figs. 4 and 6 (ERA5 grid). Per variable and simulation: (count, total,
    percentile) of REF (ERA5) and SIM, the plotted total and terms, and the coordinates."""
    ns, cells = setup_notebook('plot_map_ETCs_diff_w_ERA5.ipynb')
    out = {'tag': ns['tc_tag']}
    for var, stem in BIAS_FIGURES.items():
        print(f'Bias {var}', flush=True)
        args, kwargs = figure_call(ns, cells, stem, 'plot_map_four_per_four')
        total, t1, t2, t3 = args[0]
        q = dict(quantile=0.99, variable=var)
        get = lambda s: (arr(ns['data']['count_ext_EETCs_total'][s].sel(**q)),
                         arr(ns['data']['total_ext_EETCs_total'][s].sel(**q)),
                         arr(ns['per_regridded'][s, var].sel(quantile=0.99)[NAME[var]]))
        ref = get('ERA5')
        grid = ns['data']['total_ext_EETCs_total']['ERA5'].sel(**q)
        lat2d, lon2d = np.meshgrid(grid['latitude'].values, ((grid['longitude'].values + 180) % 360) - 180, indexing='ij')
        out[var] = {s: {'ref': ref, 'sim': get(s), 'total': arr(total[s]), 'terms': [arr(t1[s]), arr(t2[s]), arr(t3[s])],
                        'lat': lat2d, 'lon': lon2d} for s in kwargs['sims']}
    return out


def load_change():
    """Same as load_bias for Figs. 9 and 10 (CRCM6 grid): REF = hist, SIM = fut, historical percentile for both,
    threshold term 0."""
    ns, cells = setup_notebook('plot_map_ETCs_diff_hist_w_future.ipynb')
    out = {'tag': ns['tc_tag']}
    p = ns['percentile']['UBD', 'pr']
    lat, lon = p['lat'].values, ((p['lon'].values + 180) % 360) - 180      # 2D coordinates of the CRCM6 grid
    for var, stem in CHANGE_FIGURES.items():
        print(f'Change {var}', flush=True)
        args, kwargs = figure_call(ns, cells, stem, 'plot_map_three_per_three')
        total, t1, t3 = args[0]
        q = dict(quantile=0.99, variable=var)
        out[var] = {}
        for h, f in PAIRS.items():
            perc = arr(ns['percentile'][h, var].sel(quantile=0.99)[NAME[var]])
            assert lat.shape == perc.shape, (lat.shape, perc.shape)
            get = lambda s: (arr(ns['data']['count_ext_EETCs_total'][s].sel(**q)),
                             arr(ns['data']['total_ext_EETCs_total'][s].sel(**q)), perc)
            out[var][h] = {'ref': get(h), 'sim': get(f), 'total': arr(total[h]),
                           'terms': [arr(t1[h]), np.zeros_like(perc), arr(t3[h])], 'lat': lat, 'lon': lon}
    return out


def point_table(d, k, R, S):
    """Quantities of Eq. 8 at the grid point of flat index k, recomputed from the inputs (REF named R, SIM named
    S), and the largest difference with the plotted total and terms at this point."""
    (T_r, tot_r, th_r), (T_s, tot_s, th_s) = [[a.flat[k] for a in d[x]] for x in ('ref', 'sim')]
    mean_r, mean_s = tot_r / T_r, tot_s / T_s
    ee_s = mean_s - th_s
    cum_r, cum_s = tot_r - th_r * T_r, tot_s - th_s * T_s
    terms = [T_r * (mean_s - mean_r), -T_r * (th_s - th_r), ee_s * (T_s - T_r)]
    check = max(abs(d['total'].flat[k] - (cum_s - cum_r)), *[abs(f.flat[k] - t) for f, t in zip(d['terms'], terms)])
    return [(f'T_ETC^{S}', 'h', T_s), (f'T_ETC^{R}', 'h', T_r),
            (f'mean V_ETC^{S}', 'V', mean_s), (f'mean V_ETC^{R}', 'V', mean_r),
            (f'V_th^{S}', 'V', th_s), (f'V_th^{R}', 'V', th_r),
            (f'mean EE_V|ETC^{S} = mean V_ETC^{S} - V_th^{S}', 'V', ee_s),
            (f'EE_cum|ETC^{S} = T_ETC^{S} x mean EE_V|ETC^{S}', 'EE', cum_s),
            (f'EE_cum|ETC^{R}', 'EE', cum_r),
            (f'Total: Delta EE_cum|ETC = EE_cum|ETC^{S} - EE_cum|ETC^{R}', 'EE', cum_s - cum_r),
            (f'Term 1 (intensity): T_ETC^{R} x Delta mean V_ETC', 'EE', terms[0]),
            (f'Term 2 (threshold): - T_ETC^{R} x Delta V_th', 'EE', terms[1]),
            (f'Term 3 (occurrence): mean EE_V|ETC^{S} x Delta T_ETC', 'EE', terms[2]),
            ('Sum of the three terms', 'EE', sum(terms)),
            ('Residual: sum - total', 'EE', sum(terms) - (cum_s - cum_r)),
            ('Check: max |figure value - table value| at this point', 'EE', check)]


def nearest(d, lat, lon):
    """Flat index of the grid point nearest to (lat, lon)."""
    return int(np.argmin((d['lat'] - lat) ** 2 + ((d['lon'] - lon) * np.cos(np.deg2rad(lat))) ** 2))


def fmt(x):
    a = abs(x)
    if a == 0:
        return '0'
    if a < 1e-3:
        return f'{x:.1e}'
    return f'{x:.0f}' if a >= 1000 else f'{x:.1f}' if a >= 100 else f'{x:.2f}' if a >= 1 else f'{x:.3f}'


def main():
    parser = argparse.ArgumentParser(description='Closure of the decomposition of Delta EE_cum|ETC (Eqs. 6-8)')
    parser.add_argument('--point', nargs=2, type=float, default=POINT, metavar=('LAT', 'LON'))
    args = parser.parse_args()
    os.makedirs(OUT_DIR, exist_ok=True)

    b = load_bias()
    gc.collect()
    c = load_change()
    tag = b['tag']
    gc.collect()

    # Domain check
    dom = []
    for comparison, data in [('vs ERA5 (Figs. 4, 6)', b), ('fut vs hist (Figs. 9, 10)', c)]:
        for var in ['pr', 'ws']:
            for sim, d in data[var].items():
                shown = np.isfinite(d['total'])
                finite = shown & np.all([np.isfinite(t) for t in d['terms']], axis=0)
                with np.errstate(invalid='ignore'):
                    res = sum(d['terms']) - d['total']
                    scale = np.abs(d['total']) + sum(np.abs(t) for t in d['terms'])
                exact = finite & (np.abs(res) <= 1e-6 * np.maximum(scale, 1.))
                dom.append({'comparison': comparison, 'variable': var.upper(), 'simulation': sim,
                            'n_points_shown': int(shown.sum()), 'share_exact': exact.sum() / shown.sum(),
                            'max_abs_total': float(np.abs(d['total'][shown]).max()),
                            'max_abs_residual': float(np.abs(res[finite]).max()),
                            'share_term_not_finite': (shown & ~finite).sum() / shown.sum(), 'unit': UNITS[var]['EE']})
    dom = pd.DataFrame(dom)
    dom.to_csv(f'{OUT_DIR}/closure_domain{tag}.csv', index=False)
    md = ['# Closure of Eq. 8 over the domain', '',
          'Over all the grid points shown in the figures: share of the points where the sum of the three terms equals '
          'the total (machine precision), max |sum of the three terms - total| where the terms are finite, and share '
          'of the points where a term is not finite (ERA5 grid only: regridding artefacts and missing inputs near the '
          'edge of the CRCM6 domain, intensity term not drawn; see the docstring of the script).', '',
          '| Comparison | Variable | Simulation | Points shown | Exact closure | max abs total | max abs residual '
          '| Term not finite |', '|---|---|---|---|---|---|---|---|']
    md += [f'| {r.comparison} | {r.variable} | {r.simulation} | {r.n_points_shown} | {100 * r.share_exact:.2f} % | '
           f'{fmt(r.max_abs_total)} {r.unit} | {r.max_abs_residual:.1e} {r.unit} | {100 * r.share_term_not_finite:.2f} % |'
           for _, r in dom.iterrows()]
    with open(f'{OUT_DIR}/closure_domain{tag}.md', 'w') as fh:
        fh.write('\n'.join(md) + '\n')
    print('\n'.join(md), flush=True)

    # Point
    rows, md = [], [f'# Numerical example of Eq. 8 at one grid point (near {args.point[0]}N, {abs(args.point[1])}W)', '']
    examples = [(f'{LABEL[EXAMPLE_BIAS]} vs ERA5, 1980-2014, ERA5 grid (Figs. 4 and 6)', b, EXAMPLE_BIAS, 'ERA5', 'SIM'),
                (f'{LABEL[EXAMPLE_CHANGE]}, 2063-2097 vs 1980-2014, CRCM6 grid (Figs. 9 and 10); V_th = historical '
                 '99th percentile in both periods', c, EXAMPLE_CHANGE, 'hist', 'fut')]
    for title, data, sim, R, S in examples:
        k = nearest(data['pr'][sim], *args.point)
        lat, lon = data['pr'][sim]['lat'].flat[k], data['pr'][sim]['lon'].flat[k]
        tables = {var: point_table(data[var][sim], k, R, S) for var in ['pr', 'ws']}
        md += [f'## {title}', '', f'Grid point {lat:.2f}N, {abs(lon):.2f}W. T_ETC in hours over the 35 years.', '',
               '| Quantity | PR | WS |', '|---|---|---|']
        for (q, u, v_pr), (_, _, v_ws) in zip(tables['pr'], tables['ws']):
            md.append(f'| {q} | {fmt(v_pr)} {UNITS["pr"][u]} | {fmt(v_ws)} {UNITS["ws"][u]} |')
            rows += [{'comparison': title, 'variable': var.upper(), 'lat': float(lat), 'lon': float(lon), 'quantity': q,
                      'value': float(v), 'unit': UNITS[var][u]} for var, v in [('pr', v_pr), ('ws', v_ws)]]
        md.append('')
    pd.DataFrame(rows).to_csv(f'{OUT_DIR}/closure_point{tag}.csv', index=False)
    with open(f'{OUT_DIR}/closure_point{tag}.md', 'w') as fh:
        fh.write('\n'.join(md) + '\n')
    print('\n'.join(md), flush=True)
    print(f'Saved {OUT_DIR}/closure_domain{tag}.csv/.md and {OUT_DIR}/closure_point{tag}.csv/.md')


if __name__ == '__main__':
    main()
