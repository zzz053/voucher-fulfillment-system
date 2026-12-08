"""Observe repeated invalidation cost for one isolated write, without adding a dedup system."""
import argparse
import json
from pathlib import Path
import re
import urllib.request
from benchmark import save, source_manifest
from faults import FaultExperiment, verify_build


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--project',required=True)
    parser.add_argument('--output',required=True,type=Path)
    parser.add_argument('--port',type=int,default=18083)
    args=parser.parse_args()
    output=args.output.resolve();output.mkdir(parents=True,exist_ok=False)
    save(output/'build-receipt.json',verify_build())
    save(output/'source-manifest.json',source_manifest())
    experiment=FaultExperiment(args.project,output,port=args.port)
    (output/'java1').mkdir();experiment.compose('up','-d','java');experiment.ready()
    case=experiment.reset('single-write-repeated-invalidation')
    def metrics(phase):
        req=urllib.request.Request('http://127.0.0.1:%d/actuator/prometheus'%args.port,headers={
            'Authorization':'Bearer '+experiment.env['HMDP_FAULT_TOKEN']})
        with urllib.request.urlopen(req,timeout=5) as response:text=response.read().decode()
        (case/('metrics-'+phase+'.prom')).write_text(text,encoding='utf-8')
        return text
    def count(text,name,**labels):
        total=0
        for line in text.splitlines():
            if not line.startswith(name+'{'):continue
            actual=dict(re.findall(r'(\w+)="([^"]*)"',line))
            if all(actual.get(key)==value for key,value in labels.items()):
                total+=float(line.rsplit(' ',1)[1])
        return total
    experiment.api('/shop/1');peer=experiment.api('/shop/2')['data']
    before=metrics('before')
    initial=int(experiment.redis('GET','cache:shop:1:version') or 0)
    request=urllib.request.Request('http://127.0.0.1:%d/shop'%args.port,method='PUT',
        data=json.dumps({'id':1,'name':'isolated-cache-invalidation'}).encode(),
        headers={'authorization':experiment.token,'Content-Type':'application/json'})
    with urllib.request.urlopen(request,timeout=5) as response:assert json.load(response)['success']
    experiment.wait(lambda:int(experiment.redis('GET','cache:shop:1:version') or 0)>=initial+2,30)
    # Query the unaffected bucket before its five-second local TTL can expire.
    assert experiment.api('/shop/2')['data']['name']==peer['name']
    after=metrics('after')
    versions=int(experiment.redis('GET','cache:shop:1:version'))-initial
    hit_delta=count(after,'hmdp_cache_requests_total',layer='jvm',result='hit')-count(
        before,'hmdp_cache_requests_total',layer='jvm',result='hit')
    assert hit_delta==1
    save(case/'result.json',{'passed':True,'controlled_database_writes':1,
        'redis_version_increments':versions,'repeated_redis_invalidations':versions-1,
        'bucket_advances':count(after,'hmdp_cache_invalidations_total',scope='bucket')-count(
            before,'hmdp_cache_invalidations_total',scope='bucket'),
        'unaffected_key_jvm_hits':hit_delta,
        'configuration':{'cdc':False,'mq':False,'cache_mode':'local-redis'},
        'interpretation':'Fast after-commit invalidation and durable local Outbox projection both execute. '
         'The listener also advances the local bucket. This controlled count is not a production-wide duplicate rate.'})
    (case/'application.log').write_text(experiment.compose('logs','--no-color','java'),encoding='utf-8')
    experiment.compose('stop','java');save(output/'completed.json',{'completed':True,'cases':1})
    print('PASS repeated invalidation observed; different-bucket key retained local hit',flush=True)


if __name__=='__main__':main()
