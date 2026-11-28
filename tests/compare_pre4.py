"""Run identical benchmarks on an extracted pre4 release and this release.
Usage: python tests/compare_pre4.py PATH_TO_PRE4 [--repetitions 3]
Run without concurrent test workloads; fixed alternating order mitigates drift.
"""
import argparse,json,statistics,subprocess,sys
from pathlib import Path

def main():
    p=argparse.ArgumentParser();p.add_argument('pre4',type=Path);p.add_argument('--repetitions',type=int,default=3);args=p.parse_args()
    if not 1<=args.repetitions<=10:raise ValueError('1..10 repetitions')
    dirs={'pre4':args.pre4.resolve(),'pre5':Path(__file__).resolve().parents[1]};rows=[]
    for w,n in [('primes',4000000),('pi-grid',20000)]:
        for i in range(args.repetitions):
            for version in (('pre4','pre5') if i%2==0 else ('pre5','pre4')):
                output=subprocess.check_output([sys.executable,'-m','cxp','benchmark','--workload',w,'--size',str(n),'--chunks','8','--workers','2'],cwd=dirs[version],timeout=120)
                data=json.loads(output);assert data['verified_equal_chunks'];rows.append({'version':version,'trial':i+1,**data})
    summary={w:{version:{mode:statistics.median(r[mode]['elapsed_s'] for r in rows if r['version']==version and r[mode]['workload']==w) for mode in ('local_sequential','local_parallel','broker_parallel')} for version in dirs} for w in ('primes','pi-grid')}
    print(json.dumps({'scope':'one Linux host; loopback HTTPS; two providers; default unguarded provider mode; no concurrent benchmark runs','repetitions':args.repetitions,'summary_median_seconds':summary,'runs':rows},indent=2))
if __name__=='__main__':main()
