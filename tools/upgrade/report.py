"""Summarize a completed controlled run; leave raw evidence untouched."""
import argparse
import collections
import json
import math
from pathlib import Path
import re
import statistics
from benchmark import save


def metrics(path):
    values={}
    if not path.exists():return values
    for line in path.read_text(encoding='utf-8').splitlines():
        match=re.match(r'^(\w+)(?:\{([^}]*)\})?\s+([-+\d.eE]+)',line)
        if not match:continue
        try:value=float(match[3])
        except ValueError:continue
        if not math.isfinite(value):continue
        labels=tuple(sorted(re.findall(r'(\w+)="([^"]*)"',match[2] or '')))
        values[(match[1],labels)]=value
    return values


def case_metrics(case,instances,window,base_port=18081):
    counters=collections.Counter()
    phase='before'
    for port in range(base_port,base_port+instances):
        before=metrics(case/('metrics-measurement-start-%d.prom'%port))
        phase='measurement-start'
        if not before:
            before=metrics(case/('metrics-before-%d.prom'%port));phase='before'
        after=metrics(case/('metrics-after-%d.prom'%port))
        for (name,labels),value in after.items():
            tags=dict(labels)
            delta=max(0,value-before.get((name,labels),0))
            if name=='hmdp_cache_requests_total':
                counters['cache:%s:%s'%(tags.get('layer'),tags.get('result'))]+=delta
            if name in ('jvm_gc_pause_seconds_count','jvm_gc_pause_seconds_sum'):
                counters[name]+=delta
            if name=='hmdp_cache_invalidations_total':
                counters['invalidations:'+tags.get('scope','unknown')]+=delta
    samples=collections.defaultdict(list)
    source=case/'docker-stats.jsonl'
    if source.exists():
        for line in source.read_text(encoding='utf-8').splitlines():
            row=json.loads(line)
            if not window[0]/1000 <= row['sampledAt'] < window[1]/1000:continue
            samples[row['Name']].append(row)
    resources={}
    for name,rows in samples.items():
        cpu=[float(r['CPUPerc'].rstrip('%')) for r in rows]
        resources[name]={'samples':len(rows),'cpu_percent_mean':statistics.mean(cpu),
            'cpu_percent_max':max(cpu),'memory_usage_observed':[r['MemUsage'] for r in rows]}
    hit_rates={}
    for layer in ('scope','jvm','memcache','redis'):
        hits=counters['cache:'+layer+':hit'];misses=counters['cache:'+layer+':miss']
        hit_rates[layer]=hits/(hits+misses) if hits+misses else None
    return {'counters':dict(counters),'hit_rates':hit_rates,'resources':resources,
        'counter_window':'approximately measurement-start scrape to final scrape; not exactly the JTL window',
        'start_phase':phase}


def main():
    parser=argparse.ArgumentParser();parser.add_argument('run',type=Path);args=parser.parse_args()
    root=args.run.resolve()
    completion=json.loads((root/'completed.json').read_text())
    groups=collections.defaultdict(list);cases=[]
    for summary_file in sorted(root.glob('*/summary.json')):
        case=summary_file.parent
        if '.failed-' in case.name:continue
        result=json.loads(summary_file.read_text());config=json.loads((case/'parameters.json').read_text())
        observations=case_metrics(case,config['instances'],(result['window_start_ms'],result['window_end_ms']),config.get('base_port',18081))
        save(case/'observations.json',observations)
        entry={'case':case.name,**config,**result,'observations':observations};cases.append(entry)
        groups[(config['scenario'],config['instances'],config['threads'],config['mode'])].append(entry)
    if len(cases)!=completion['cases']:raise RuntimeError('Completion receipt does not match case summaries')
    overview=[]
    for (scenario,instances,threads,mode),rows in sorted(groups.items()):
        qps=[r['successful_qps'] for r in rows];p99=[r['latency_success_ms']['0.99'] for r in rows]
        overview.append({'scenario':scenario,'instances':instances,'threads':threads,'mode':mode,
            'rounds':len(rows),'successful_qps_median':statistics.median(qps),'qps_min':min(qps),'qps_max':max(qps),
            'successful_p99_median_ms':statistics.median(p99),'p99_min_ms':min(p99),'p99_max_ms':max(p99),
            'errors':sum(r['errors'] for r in rows),'samples':sum(r['samples'] for r in rows),
            'cases':[r['case'] for r in rows]})
    save(root/'overview.json',{'smoke':completion['smoke'],'groups':overview,'cases':cases})
    env_file=root/'environment.json'
    env=json.loads(env_file.read_text(encoding='utf-8')) if env_file.exists() else {}
    warmup_s=env.get('warmup_seconds',60)
    measure_s=env.get('measurement_seconds',180)
    matrix_name=env.get('matrix','full')
    lines=['# Controlled cache experiment results','',
        'Smoke only.' if completion['smoke'] else 'Matrix: %s (%d cases). Warmup %d s, measured %d s per main case; three alternating rounds. Off is a separate diagnostic.'%(matrix_name,len(cases),warmup_s,measure_s),
        '', '|Scenario|Nodes|Threads|Mode|Rounds|Success QPS median [min,max]|P99 ms median [min,max]|Errors|',
        '|---|---:|---:|---|---:|---|---|---:|']
    for row in overview:
        lines.append('|{scenario}|{instances}|{threads}|{mode}|{rounds}|{successful_qps_median:.2f} [{qps_min:.2f},{qps_max:.2f}]|{successful_p99_median_ms} [{p99_min_ms},{p99_max_ms}]|{errors}|'.format(**row))
    lines+=['','Raw cases contain JMX, raw/measurement JTL, dashboard, actual configuration, metrics, Docker stats, JMeter CPU/RSS and Java GC logs.',
        'Counter hit rates and source loads use scrape boundaries and are approximate. Docker CPU 100% represents about one logical CPU; dual nodes have twice the application CPU allowance.',
        'The same host generates load and hosts Docker; these are closed-loop comparisons, not production capacity.', '', '## Evidence']
    lines += ['- [%s](%s/summary.json)'%(entry['case'],entry['case']) for entry in cases]
    (root/'overview.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    print('Summarized %d cases'%len(cases))


if __name__=='__main__':main()
