"""Isolated Docker/JMeter experiment driver. Python 3.9+, standard library only."""
import argparse
import collections
import csv
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request
import uuid
import ctypes

ROOT = Path(__file__).resolve().parents[2]
COMPOSE = ROOT / 'dev/docker-compose.benchmark.yml'


def source_manifest():
    files = [ROOT/'pom.xml']
    files += list((ROOT/'src/main').rglob('*.java'))
    files += [p for p in (ROOT/'src/main/resources').rglob('*') if p.is_file()]
    return {str(p.relative_to(ROOT)).replace('\\','/'):hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(files)}


def host_processor():
    if os.name == 'nt':
        return os.environ.get('PROCESSOR_IDENTIFIER')
    cpuinfo = Path('/proc/cpuinfo')
    if cpuinfo.exists():
        for line in cpuinfo.read_text(encoding='utf-8', errors='replace').splitlines():
            if line.lower().startswith('model name'):
                return line.split(':', 1)[1].strip()
    return platform.processor() or platform.machine()


def process_sample(pid):
    if os.name != 'nt':
        try:
            stat = Path('/proc/%d/stat' % pid).read_text(encoding='utf-8')
            fields = stat.rsplit(')', 1)[1].split()
            ticks = int(fields[11]) + int(fields[12])
            hz = os.sysconf('SC_CLK_TCK')
            rss_bytes = None
            for line in Path('/proc/%d/status' % pid).read_text(encoding='utf-8').splitlines():
                if line.startswith('VmRSS:'):
                    rss_bytes = int(line.split()[1]) * 1024
                    break
            return {'available': True, 'cpu_seconds': ticks / hz,
                    'working_set_bytes': rss_bytes, 'at': time.time()}
        except (OSError, ValueError, IndexError):
            return {'available': False}
    from ctypes import wintypes
    class Counters(ctypes.Structure):
        _fields_=[('cb',wintypes.DWORD),('faults',wintypes.DWORD)]+[
            (name,ctypes.c_size_t) for name in ('peakWorking','working','peakPaged','paged',
                                              'peakNonpaged','nonpaged','pagefile','peakPagefile')]
    api=ctypes.windll.kernel32
    api.OpenProcess.restype=wintypes.HANDLE
    api.CloseHandle.argtypes=[wintypes.HANDLE]
    api.GetProcessTimes.argtypes=[wintypes.HANDLE]+[ctypes.POINTER(wintypes.FILETIME)]*4
    handle=api.OpenProcess(0x0410,False,pid)
    if not handle:
        return {'available':False}
    try:
        times=[wintypes.FILETIME() for _ in range(4)]
        ok=api.GetProcessTimes(handle,*[ctypes.byref(t) for t in times])
        counters=Counters(); counters.cb=ctypes.sizeof(counters)
        ctypes.windll.psapi.GetProcessMemoryInfo.argtypes=[wintypes.HANDLE,ctypes.c_void_p,wintypes.DWORD]
        memory_ok=ctypes.windll.psapi.GetProcessMemoryInfo(handle,ctypes.byref(counters),counters.cb)
        ticks=lambda t: (t.dwHighDateTime << 32)+t.dwLowDateTime
        return {'available':bool(ok),'cpu_seconds':(ticks(times[2])+ticks(times[3]))/1e7,
                'working_set_bytes':counters.working if memory_ok else None,'at':time.time()}
    finally:
        api.CloseHandle(handle)


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def percentile(histogram, count, fraction):
    target = max(1, int(count * fraction + 0.999999))
    seen = 0
    for value, occurrences in sorted(histogram.items()):
        seen += occurrences
        if seen >= target:
            return value
    return None


def analyze(source, output, warmup, measured_seconds):
    """Preserve raw samples, and export a separately delimited measurement window."""
    total = successes = 0
    all_times = collections.Counter()
    success_times = collections.Counter()
    failures = collections.Counter()
    last_timestamp = 0
    with source.open(encoding='utf-8-sig', newline='') as stream:
        reader = csv.DictReader(stream)
        first = next(reader, None)
        if first is None:
            raise RuntimeError('JMeter produced no samples')
        begin = int(first['timeStamp']) + warmup * 1000
        end = begin + measured_seconds * 1000
        with (output / 'measurement.jtl').open('w', encoding='utf-8', newline='') as filtered:
            writer = csv.DictWriter(filtered, fieldnames=reader.fieldnames)
            writer.writeheader()
            for row in __import__('itertools').chain([first], reader):
                last_timestamp=max(last_timestamp,int(row['timeStamp']))
                if not begin <= int(row['timeStamp']) < end:
                    continue
                writer.writerow(row)
                total += 1
                elapsed = int(row['elapsed'])
                all_times[elapsed] += 1
                if row['success'].lower() == 'true':
                    successes += 1
                    success_times[elapsed] += 1
                else:
                    failures[row['responseCode'] + ':' + row.get('responseMessage', '')] += 1
    result = {'measurement_seconds': measured_seconds, 'window_start_ms': begin,
              'window_end_ms': end, 'samples': total, 'successes': successes,
              'errors': total - successes, 'error_rate': (total-successes)/total if total else None,
              'successful_qps': successes / measured_seconds, 'failure_categories': dict(failures),
              'latency_all_ms': {str(p): percentile(all_times, total, p) for p in (.5,.95,.99)},
              'latency_success_ms': {str(p): percentile(success_times, successes, p) if successes else None
                                     for p in (.5,.95,.99)}}
    if total == 0:
        raise RuntimeError('Measurement window has no samples')
    if last_timestamp < end-1000:
        raise RuntimeError('JMeter stopped before completing the requested measurement window')
    save(output / 'summary.json', result)
    return result


class Experiment:
    def __init__(self, project, output, base_port=18081):
        if not re.fullmatch(r'hmdp-bench-[a-z0-9-]+', project):
            raise ValueError('Project must have the isolated hmdp-bench- prefix')
        self.project, self.output, self.base_port = project, output, base_port
        self.docker = shutil.which('docker') or str(Path(os.environ.get('LOCALAPPDATA', '')) /
            'Programs/DockerDesktop/resources/bin/docker.exe')
        self.env = os.environ.copy()
        self.env['HMDP_BENCH_MONITOR_TOKEN'] = uuid.uuid4().hex
        self.env['HMDP_BENCH_OUTPUT'] = str(output.resolve()).replace('\\', '/')
        self.env['HMDP_CACHE_MODE'] = 'local-redis'
        self.env['HMDP_BENCH_PORT1'] = str(base_port)
        self.env['HMDP_BENCH_PORT2'] = str(base_port + 1)
        self.auth = 'benchmark-' + uuid.uuid4().hex

    def compose(self, *args, input_text=None, check=True):
        command = [self.docker, 'compose', '-p', self.project, '-f', str(COMPOSE),
                   '--profile', 'dual', *args]
        result = subprocess.run(command, input=input_text, text=True, encoding='utf-8',
                                errors='replace', capture_output=True, env=self.env,timeout=300)
        with (self.output / 'actions.log').open('a', encoding='utf-8') as log:
            log.write(time.strftime('%Y-%m-%dT%H:%M:%S') + ' ' + ' '.join(args).replace(self.auth,'<redacted>') + '\n')
            log.write((result.stdout + result.stderr).replace(self.auth,'<redacted>')
                      .replace(self.env['HMDP_BENCH_MONITOR_TOKEN'],'<redacted>'))
        if check and result.returncode:
            raise RuntimeError('Compose failed: ' + ' '.join(args) + '\n' + result.stderr[-2000:])
        return result.stdout

    def sql(self, query):
        return self.compose('exec', '-T', '-e', 'MYSQL_PWD=benchmark_only', 'mysql',
                            'mysql', '-uroot', '-N', 'hmdp_benchmark', input_text=query)

    def request(self, port, path, body=None, monitor=False):
        headers = {}
        if monitor:
            headers['Authorization'] = 'Bearer ' + self.env['HMDP_BENCH_MONITOR_TOKEN']
        elif body is not None:
            headers = {'authorization': self.auth, 'Content-Type': 'application/json'}
        request = urllib.request.Request('http://127.0.0.1:%d%s' % (port, path),
                   data=None if body is None else json.dumps(body).encode(), headers=headers,
                   method='GET' if body is None else 'PUT')
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.read().decode()

    def wait(self, port):
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            try:
                if json.loads(self.request(port, '/shop/970001'))['success']:
                    return
            except (OSError, ValueError, KeyError):
                pass
            time.sleep(2)
        raise RuntimeError('Application did not become ready on port %d' % port)

    def seed(self):
        if self.sql('SELECT DATABASE();').strip() != 'hmdp_benchmark':
            raise RuntimeError('Refusing non-benchmark database')
        rows = ["(%d,'benchmark-shop-%d',1,'','benchmark','benchmark',121.5,31.2,50,0,0,45)" %
                (970001+i, i) for i in range(1000)]
        self.sql('INSERT INTO tb_shop(id,name,type_id,images,area,address,x,y,avg_price,sold,comments,score) '
                 + 'VALUES ' + ','.join(rows) + ' ON DUPLICATE KEY UPDATE name=VALUES(name);')
        self.compose('exec', '-T', 'redis', 'redis-cli', 'HSET', 'login:token:' + self.auth,
                     'id', '980001', 'nickName', 'benchmark')

    def metrics(self, case, port, phase):
        try:
            text = self.request(port, '/actuator/prometheus', monitor=True)
            (case / ('metrics-%s-%d.prom' % (phase, port))).write_text(text, encoding='utf-8')
            with (case/'metric-times.jsonl').open('a',encoding='utf-8') as times:
                times.write(json.dumps({'phase':phase,'port':port,'captured_at':time.time()})+'\n')
        except OSError as error:
            (case / 'observation-errors.log').open('a').write(str(error) + '\n')
            raise RuntimeError('Required metrics could not be collected') from error

    def finish_report(self, java, jmeter, case):
        required=['summary.json','results.jtl','measurement.jtl','plan.jmx','parameters.json']
        receipt=case/'case-completed.json'
        if receipt.exists():
            for name,digest in json.loads(receipt.read_text())['sha256'].items():
                file=case/name
                if not file.exists() or hashlib.sha256(file.read_bytes()).hexdigest()!=digest:
                    raise RuntimeError('Completed evidence changed: '+str(file))
            return
        if not all((case/name).exists() for name in required):
            raise RuntimeError('Case evidence is incomplete: '+case.name)
        report=case/'report'
        if not (report/'index.html').exists():
            if report.exists():
                if report.resolve().parent!=case.resolve():raise RuntimeError('Unexpected report path')
                report.rename(case/('report.failed-'+str(int(time.time()))))
            subprocess.run([java,'-Dfile.encoding=UTF-8','-Xmx768m','-jar',str(jmeter/'bin/ApacheJMeter.jar'),
                '-g',str(case/'measurement.jtl'),'-o',str(report)],
                stdout=subprocess.DEVNULL,stderr=subprocess.STDOUT,check=True,timeout=180)
        required.append('report/index.html')
        save(receipt,{'completed':True,'sha256':{name:hashlib.sha256((case/name).read_bytes()).hexdigest()
                                              for name in required}})

    def run_case(self, java, jmeter, mode, threads, repeat, instances, scenario, warmup, duration):
        name = '%s-%s-n%d-c%d-r%d' % (mode, scenario, instances, threads, repeat)
        case = self.output / name
        if (case/'summary.json').exists():
            self.finish_report(java,jmeter,case)
            print('VERIFIED PREVIOUS CASE '+name,flush=True)
            return
        if case.exists():
            if case.resolve().parent!=self.output.resolve():raise RuntimeError('Unexpected case path')
            case.rename(self.output/(name+'.failed-'+str(int(time.time()))))
        case.mkdir()
        for node in ('java1', 'java2'):
            (case / node).mkdir()
        self.env['HMDP_CACHE_MODE'] = mode
        self.env['HMDP_BENCH_OUTPUT'] = str(case.resolve()).replace('\\', '/')
        self.compose('stop', 'java', 'java2', check=False)
        self.compose('restart', 'memcached')
        self.compose('exec', '-T', 'redis', 'redis-cli', 'FLUSHDB')
        self.seed()
        services = ['java'] + (['java2'] if instances == 2 else [])
        print('START ' + name, flush=True)
        self.compose('up', '-d', '--no-deps', '--force-recreate', *services)
        for port in range(self.base_port, self.base_port+instances):
            self.wait(port)
            self.metrics(case, port, 'before')
        configuration=json.loads(self.compose('config','--format','json'))
        for service in configuration['services'].values():
            for key in service.get('environment',{}):
                if any(word in key.upper() for word in ('PASSWORD','TOKEN','SECRET')):
                    service['environment'][key]='<redacted>'
        save(case/'compose-config.json',configuration)
        shutil.copy2(ROOT/'tools/upgrade/shop-read.jmx', case/'plan.jmx')
        command = [java, '-Dfile.encoding=UTF-8', '-Xms256m', '-Xmx768m', '-jar', str(jmeter/'bin/ApacheJMeter.jar'),
                   '-n', '-t', str(case/'plan.jmx'), '-l', str(case/'results.jtl'),
                   '-j', str(case/'jmeter.log'), '-Jthreads='+str(threads),
                   '-Jduration='+str(warmup+duration+2), '-Jinstances='+str(instances),
                   '-JbasePort='+str(self.base_port),
                   '-Jscenario='+scenario, '-Jjmeter.save.saveservice.output_format=csv',
                   '-Jjmeter.save.saveservice.timestamp_format=ms',
                   '-Jjmeter.save.saveservice.response_data.on_error=false']
        save(case/'parameters.json', {'mode':mode,'threads':threads,'repeat':repeat,
            'instances':instances,'scenario':scenario,'warmup':warmup,'measurement_seconds':duration,
            'base_port':self.base_port,
            'key_count':1 if scenario == 'hot' else 1000,'seed':42,
            'distribution':'single hot key' if scenario == 'hot' else '80% across 10 hot keys, 20% across 990 keys'})
        stop = threading.Event()
        update_count = [0, 0]
        def updates():
            while not stop.wait(.5):
                i = update_count[0]
                try:
                    body = json.loads(self.request(self.base_port, '/shop',
                                      {'id':970001+i%10,'name':'benchmark-update-%d'%i}))
                    if not body.get('success'):
                        update_count[1] += 1
                except (OSError, ValueError):
                    update_count[1] += 1
                update_count[0] += 1
        updater = threading.Thread(target=updates, daemon=True) if scenario == 'update' else None
        with (case/'console.log').open('w', encoding='utf-8') as log:
            process = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT,
                         creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            measurement_metrics=False
            deadline=time.monotonic()+warmup+duration+120
            try:
                if updater:updater.start()
                while process.poll() is None:
                    if time.monotonic()>deadline:raise TimeoutError('JMeter exceeded the case deadline')
                    samples=case/'results.jtl'
                    if not measurement_metrics and samples.exists():
                        try:
                            with samples.open(encoding='utf-8-sig') as first_samples:
                                first_sample=next(csv.DictReader(first_samples),None)
                            stamp=int(first_sample['timeStamp']) if first_sample and first_sample.get('success') is not None else None
                        except (OSError,ValueError,TypeError,KeyError):
                            stamp=None
                        if stamp and time.time()*1000 >= stamp+warmup*1000:
                            for port in range(self.base_port,self.base_port+instances):
                                self.metrics(case,port,'measurement-start')
                            measurement_metrics=True
                    with (case/'load-generator.jsonl').open('a',encoding='utf-8') as sample:
                        sample.write(json.dumps(process_sample(process.pid))+'\n')
                    stats = subprocess.run([self.docker,'stats','--no-stream','--format','{{json .}}'],
                               capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=20,check=True)
                    with (case/'docker-stats.jsonl').open('a',encoding='utf-8') as sample:
                        for line in stats.stdout.splitlines():
                            try:
                                row=json.loads(line)
                                if row.get('Name','').startswith(self.project+'-'):
                                    row['sampledAt']=time.time(); sample.write(json.dumps(row)+'\n')
                            except ValueError:
                                pass
                    time.sleep(8)
            finally:
                if process.poll() is None:
                    process.terminate()
                    try:process.wait(timeout=10)
                    except subprocess.TimeoutExpired:process.kill();process.wait(timeout=10)
                stop.set()
                if updater and updater.ident is not None:updater.join(10)
        if process.returncode:
            raise RuntimeError('JMeter failed with exit %s: %s; inspect console.log and jmeter.log'
                               % (process.returncode,name))
        for port in range(self.base_port,self.base_port+instances):
            self.metrics(case,port,'after')
        (case/'application.log').write_text(self.compose('logs','--no-color',*services),encoding='utf-8')
        summary=analyze(case/'results.jtl',case,warmup,duration)
        summary['update_attempts'],summary['update_errors']=update_count
        save(case/'summary.json',summary)
        self.finish_report(java,jmeter,case)
        print('DONE '+name+' '+json.dumps(summary,ensure_ascii=False),flush=True)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--project',required=True)
    parser.add_argument('--output',required=True,type=Path)
    parser.add_argument('--smoke',action='store_true')
    parser.add_argument('--matrix',choices=['full','core'],default='full',
        help='full=all 55 cases; core=off diagnostic plus 3 alternating rounds of mixed(c32/c64), update(c32), dual(c32)')
    parser.add_argument('--warmup',type=int,default=60)
    parser.add_argument('--duration',type=int,default=180)
    parser.add_argument('--base-port',type=int,default=18081)
    parser.add_argument('--resume',action='store_true',help='Resume the identical source and JVM; keep completed cases and preserve failed attempts')
    default_java=r'C:\Program Files\Eclipse Adoptium\jdk-17.0.16.8-hotspot\bin\java.exe' if os.name=='nt' else (shutil.which('java') or 'java')
    parser.add_argument('--java',default=default_java)
    parser.add_argument('--jmeter',type=Path,default=Path(os.environ.get('JMETER_HOME','D:/tools/apache-jmeter-5.6.3')))
    args=parser.parse_args()
    args.output=args.output.resolve()
    args.output.mkdir(parents=True,exist_ok=args.resume)
    java=args.java
    if not (args.jmeter/'bin/ApacheJMeter.jar').exists():
        raise RuntimeError('Set JMETER_HOME or pass --jmeter')
    jar=ROOT/'target/hm-dianping-0.0.1-SNAPSHOT.jar'
    if not jar.exists():
        raise RuntimeError('Build the application JAR before benchmarking')
    experiment=Experiment(args.project,args.output,base_port=args.base_port)
    experiment.compose('config','--quiet')
    info=subprocess.run([experiment.docker,'info','--format','{{json .}}'],capture_output=True,text=True,check=True,timeout=30)
    docker_info=json.loads(info.stdout)
    images=[]
    for tag in ('mysql:8.0','redis:7-alpine','memcached:1.6-alpine','maven:3.9-eclipse-temurin-8'):
        details=subprocess.run([experiment.docker,'image','inspect',tag,'--format',
            '{{json .Id}} {{json .RepoDigests}}'],capture_output=True,text=True,check=True,timeout=30).stdout.strip()
        images.append({'tag':tag,'identity':details})
    manifest=source_manifest()
    identity={'source':manifest,'smoke':args.smoke,'matrix':args.matrix,
        'warmup':args.warmup,'duration':args.duration,'base_port':args.base_port,
        'project':args.project,'images':images,'docker_server':docker_info['ServerVersion'],
        'docker_cpus':docker_info['NCPU'],'docker_memory':docker_info['MemTotal'],
        'host_processor':host_processor(),
        'application_jar_sha256':hashlib.sha256(jar.read_bytes()).hexdigest(),
        'jmeter_sha256':hashlib.sha256((args.jmeter/'bin/ApacheJMeter.jar').read_bytes()).hexdigest(),
        'jmeter_java':subprocess.run([java,'-version'],capture_output=True,text=True,check=True).stderr,
        'tooling':{str(path.relative_to(ROOT)).replace('\\','/'):hashlib.sha256(path.read_bytes()).hexdigest()
            for path in [COMPOSE,ROOT/'tools/upgrade/benchmark.py',ROOT/'tools/upgrade/shop-read.jmx']}}
    if args.resume and (not (args.output/'run-identity.json').exists() or
        json.loads((args.output/'run-identity.json').read_text())!=identity):
        raise RuntimeError('Resume requires identical source, tooling, JVM, JMeter, project, images and resources')
    save(args.output/'run-identity.json',identity)
    previous=args.output/'source-manifest.json'
    if args.resume and (not previous.exists() or json.loads(previous.read_text())!=manifest):
        raise RuntimeError('Resume requires the identical source manifest')
    recorded=ROOT/'target/upgrade-build.json'
    if not recorded.exists() or json.loads(recorded.read_text(encoding='utf-8'))['sources'] != manifest:
        raise RuntimeError('Build fingerprint missing or stale; run tools/upgrade/build.ps1')
    if json.loads(recorded.read_text(encoding='utf-8'))['jar_sha256'] != hashlib.sha256(jar.read_bytes()).hexdigest():
        raise RuntimeError('Executable JAR differs from its build receipt')
    if not (args.output/'build-receipt.json').exists():shutil.copy2(recorded,args.output/'build-receipt.json')
    save(args.output/'source-manifest.json',manifest)
    environment={'project':args.project,'smoke':args.smoke,'matrix':args.matrix,
         'warmup_seconds':args.warmup,'measurement_seconds':args.duration,'base_port':args.base_port,
         'application_jar_sha256':hashlib.sha256(jar.read_bytes()).hexdigest(),
         'docker_server':docker_info['ServerVersion'],'docker_cpus':docker_info['NCPU'],
         'docker_memory':docker_info['MemTotal'],'host_processor':host_processor(),
         'application_heap':'256m..512m','application_cpus_per_instance':2,
         'jmeter_heap':'256m..768m','jmeter_version':'5.6.3','route':'direct Java, no Nginx',
         'java_version':subprocess.run([java,'-version'],capture_output=True,text=True).stderr,
         'limitations':['same host load generator and services compete for resources',
                        'redis baseline uses the same fencing implementation, not a pristine course release']}
    if not (args.output/'environment.json').exists():save(args.output/'environment.json',environment)
    experiment.compose('up','-d','mysql','redis','memcached')
    save(args.output/'images.json',images)
    deadline=time.monotonic()+180
    while True:
        try:
            experiment.seed(); break
        except RuntimeError:
            if time.monotonic()>deadline: raise
            time.sleep(2)
    modes=['redis','local-redis','full']
    cases=[]
    if args.smoke:
        cases=[(mode,8,1,1,'mixed',3,10) for mode in modes]
    elif args.matrix=='core':
        cases.append(('off',8,1,1,'mixed',10,30))
        for repeat in range(1,4):
            order=modes[repeat-1:]+modes[:repeat-1]
            for threads in (32,64):
                cases.extend((mode,threads,repeat,1,'mixed',args.warmup,args.duration) for mode in order)
            for scenario,instances in (('update',1),('mixed',2)):
                cases.extend((mode,32,repeat,instances,scenario,args.warmup,args.duration) for mode in order)
    else:
        cases.append(('off',8,1,1,'mixed',10,30))
        for repeat in range(1,4):
            order=modes[repeat-1:]+modes[:repeat-1]
            for threads in (8,32,64):
                cases.extend((mode,threads,repeat,1,'mixed',args.warmup,args.duration) for mode in order)
            for scenario,instances in (('hot',1),('update',1),('mixed',2)):
                cases.extend((mode,32,repeat,instances,scenario,args.warmup,args.duration) for mode in order)
    try:
        for case in cases:
            experiment.run_case(java,args.jmeter,*case)
    except BaseException as error:
        save(args.output/('failed-'+str(int(time.time()))+'.json'),{'completed':False,
            'error_type':type(error).__name__,'message':str(error)})
        experiment.compose('stop','java','java2',check=False)
        raise
    experiment.compose('stop','java','java2')
    save(args.output/'completed.json',{'completed':True,'cases':len(cases),'smoke':args.smoke})


if __name__=='__main__':
    main()
