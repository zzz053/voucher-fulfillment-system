"""Finite-inventory JMeter classification and test-only after-commit timing."""
import argparse
import collections
import csv
import json
import os
from pathlib import Path
import shutil
import subprocess
import time
import urllib.request
import uuid
from benchmark import ROOT, save, source_manifest, percentile
from faults import FaultExperiment, SKU, verify_build


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--project',required=True)
    parser.add_argument('--output',required=True,type=Path)
    parser.add_argument('--mq',action='store_true')
    parser.add_argument('--users',type=int,default=200)
    parser.add_argument('--port',type=int,default=18083)
    parser.add_argument('--classpath',default=None,help='Optional override classpath inside /workspace for baseline comparisons')
    parser.add_argument('--build-receipt',type=Path,default=None,help='Optional override build receipt path when benchmarking an archived baseline')
    default_java=r'C:\Program Files\Eclipse Adoptium\jdk-17.0.16.8-hotspot\bin\java.exe' if os.name=='nt' else (shutil.which('java') or 'java')
    parser.add_argument('--java',default=default_java)
    parser.add_argument('--jmeter',type=Path,default=Path(os.environ.get('JMETER_HOME','D:/tools/apache-jmeter-5.6.3')))
    args=parser.parse_args()
    if not 1 <= args.users <= 200:raise ValueError('users must be between 1 and 200')
    output=args.output.resolve();output.mkdir(parents=True,exist_ok=False)
    if args.build_receipt:
        receipt=json.loads(args.build_receipt.read_text(encoding='utf-8'))
        save(output/'build-receipt.json',receipt)
        save(output/'source-manifest.json',receipt.get('sources',source_manifest()))
    else:
        save(output/'build-receipt.json',verify_build())
        save(output/'source-manifest.json',source_manifest())
    experiment=FaultExperiment(args.project,output,port=args.port,classpath=args.classpath)
    experiment.env['HMDP_FAULT_TRACE']='true'
    (output/'java1').mkdir()
    experiment.compose('up','-d','java');experiment.ready()
    case=experiment.reset('mq' if args.mq else 'direct',args.mq)
    experiment.sql('UPDATE tb_seckill_voucher SET stock=100 WHERE voucher_id=%d;'
                   'UPDATE tb_seckill_activity SET total_stock=100 WHERE voucher_id=%d;'%(SKU,SKU))
    experiment.redis('SET','seckill:stock:'+str(SKU),100)
    prefix='load-'+uuid.uuid4().hex
    commands=[]
    for i in range(args.users):
        commands.append('HSET login:token:%s-%d id %d nickName isolated-load'%(prefix,i,981000+i))
    experiment.compose('exec','-T','redis','redis-cli',query='\n'.join(commands)+'\n')
    # Prefix is only passed to the child process; it is not saved in the JMX or evidence logs.
    shutil.copy2(ROOT/'tools/upgrade/seckill-claim.jmx',case/'plan.jmx')
    admissions=case/'admissions.jsonl'
    command=[args.java,'-Dfile.encoding=UTF-8','-Xms256m','-Xmx768m','-jar',str(args.jmeter/'bin/ApacheJMeter.jar'),
        '-n','-t',str(case/'plan.jmx'),'-l',str(case/'results.jtl'),'-j',str(case/'jmeter.log'),
        '-Jduration=30','-Jthreads=32','-Jusers='+str(args.users),'-Jport='+str(args.port),'-JtokenPrefix='+prefix,'-Jadmissions='+str(admissions),
        '-Jsample_variables=outcome,orderId,userIndex']
    clock_before=time.time()*1000
    clock=experiment.redis('TIME')
    clock_after=time.time()*1000
    clock_offset=int(clock[0])*1000+int(clock[1])/1000-(clock_before+clock_after)/2
    save(case/'clock.json',{'host_before_ms':clock_before,'host_after_ms':clock_after,
        'redis_seconds_microseconds':clock,'linux_minus_host_estimate_ms':clock_offset,
        'uncertainty_ms':(clock_after-clock_before)/2})
    def metrics(phase):
        req=urllib.request.Request('http://127.0.0.1:%d/actuator/prometheus'%args.port,headers={
              'Authorization':'Bearer '+experiment.env['HMDP_FAULT_TOKEN']})
        with urllib.request.urlopen(req,timeout=5) as response:
            (case/('metrics-'+phase+'.prom')).write_bytes(response.read())
    metrics('before')
    with (case/'console.log').open('w',encoding='utf-8') as console:
        process=subprocess.Popen(command,stdout=console,stderr=subprocess.STDOUT,
                                  creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        try:
            process.wait(timeout=90)
        finally:
            if process.poll() is None:
                process.terminate()
                try:process.wait(timeout=10)
                except subprocess.TimeoutExpired:process.kill();process.wait(timeout=10)
    if process.returncode:raise RuntimeError('JMeter failed: '+str(process.returncode))
    metrics('after')
    for logfile in (case/'console.log',case/'jmeter.log'):
        if logfile.exists():
            logfile.write_bytes(logfile.read_bytes().replace(prefix.encode('ascii'),b'<redacted>'))
    outcomes=collections.Counter();hist=collections.Counter();total=0;first_requests={}
    with (case/'results.jtl').open(encoding='utf-8-sig') as stream:
        for row in csv.DictReader(stream):
            outcomes[row['outcome']]+=1;total+=1
            if row['outcome']=='newly_accepted':hist[int(row['elapsed'])]+=1
            if row.get('orderId'):
                first_requests[row['orderId']]=min(first_requests.get(row['orderId'],2**63),int(row['timeStamp']))
    expected=min(100,args.users)
    commits=case/'java1/commits.jsonl'
    def committed():
        if not commits.exists():return False
        try:
            rows=[json.loads(line) for line in commits.read_text(encoding='utf-8').splitlines()]
        except ValueError:return False
        return len({row['order_id'] for row in rows} & first_requests.keys())==expected
    experiment.wait(committed,120)
    finished={}
    for line in commits.read_text(encoding='utf-8').splitlines():
        row=json.loads(line);order=row['order_id']
        if order not in first_requests:continue
        if order in finished and finished[order]['after_commit_ms']<=row['after_commit_ms']:continue
        row['admission_start_ms']=first_requests[order]
        row['admission_to_commit_ms']=row['after_commit_ms']-clock_offset-first_requests[order]
        finished[order]=row
    observations=list(finished.values())
    (case/'fulfillment.jsonl').write_text(''.join(json.dumps(row)+'\n' for row in observations),encoding='utf-8')
    latencies=collections.Counter(round(row['admission_to_commit_ms']) for row in observations)
    facts=experiment.facts(int(next(iter(finished)))) if finished else {}
    assert len(finished)==expected and facts['formal_orders']==expected
    assert facts['database_remaining']==100-expected and facts['redis_remaining']==100-expected
    assert int(experiment.sql("SELECT COUNT(*) FROM tb_business_outbox WHERE kind='ORDER_CREATED';"))==expected
    for category in ('newly_accepted','duplicate','sold_out','throttled','business_rejected','exception'):
        outcomes.setdefault(category,0)
    save(case/'summary.json',{'passed':True,'threads':32,'duration_seconds':30,'initial_stock':100,
        'users':args.users,'seed':42,'mq':args.mq,'outcomes':dict(outcomes),'samples':total,
        'new_admissions_per_second':outcomes['newly_accepted']/30,
        'admission_latency_ms':{str(p):percentile(hist,outcomes['newly_accepted'],p) for p in (.5,.95,.99)},
        'fulfillment_commit_latency_ms':{str(p):percentile(latencies,len(finished),p) for p in (.5,.95,.99)},
        'clock_uncertainty_ms':(clock_after-clock_before)/2,
        'final_facts':facts,'limitations':['finite inventory scenario, not a maximum capacity test',
          'newly_accepted labels the first client-observed unique ID; verify admission counts against server metrics',
          'completion is afterCommit callback; clocks corrected using a Redis TIME midpoint estimate',
          'test-only append logging adds overhead to subsequent work; no concurrent HTTP state polling'],
        'rate_limits':{'per_user_per_second':10,'global_per_second':1000,'state_query_per_user_per_second':30}})
    (case/'application.log').write_text(experiment.compose('logs','--no-color','java'),encoding='utf-8')
    experiment.compose('stop','java')
    save(output/'completed.json',{'completed':True,'mq':args.mq,'unique_orders':len(finished)})
    print('PASS finite campaign; %d orders reconciled; distinct outcomes retained'%expected,flush=True)


if __name__=='__main__':main()
