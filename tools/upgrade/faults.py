"""Process-crash and Broker-outage acceptance in an exclusively owned hmdp_fault database."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import time
import urllib.request
import uuid
from benchmark import ROOT, save, source_manifest

SKU=940001
USER=980001
INITIAL=10


def verify_build():
    build=ROOT/'target/upgrade-build.json'
    if not build.exists():
        raise RuntimeError('Run tools/upgrade/build.ps1 first')
    receipt=json.loads(build.read_text())
    tests={str(p.relative_to(ROOT)).replace('\\','/'):hashlib.sha256(p.read_bytes()).hexdigest()
           for p in sorted((ROOT/'src/test').rglob('*')) if p.is_file()}
    if receipt['sources']!=source_manifest() or receipt.get('test_sources')!=tests:
        raise RuntimeError('Fault test source fingerprint is stale; rebuild first')
    return receipt


class FaultExperiment:
    def __init__(self, project, output, port=18083, classpath=None):
        if not re.fullmatch(r'hmdp-fault-[a-z0-9-]+',project):
            raise ValueError('Only explicitly isolated hmdp-fault-* projects are allowed')
        self.project,self.output,self.port=project,output,port
        self.docker=shutil.which('docker') or str(Path(os.environ.get('LOCALAPPDATA',''))/
                   'Programs/DockerDesktop/resources/bin/docker.exe')
        self.token='fault-'+uuid.uuid4().hex
        self.env=os.environ.copy()
        self.env.update(HMDP_FAULT_OUTPUT=str(output.resolve()).replace('\\','/'),
                        HMDP_FAULT_PORT=str(port),
                        HMDP_FAULT_TOKEN=uuid.uuid4().hex,HMDP_FAULT_POINT='',HMDP_FAULT_MQ='false',
                        HMDP_CACHE_MODE='local-redis',HMDP_LOG_LEVEL='info',HMDP_FAULT_TRACE='false',
                        HMDP_PAYMENT_MOCK_ENABLED='false',HMDP_EXPERIENCE_ENABLED='true')
        if classpath:
            self.env['HMDP_FAULT_CP']=classpath

    def compose(self,*args,query=None,check=True):
        result=subprocess.run([self.docker,'compose','-p',self.project,'-f',
            str(ROOT/'dev/docker-compose.fault.yml'),*args],input=query,capture_output=True,
            text=True,encoding='utf-8',errors='replace',env=self.env)
        with (self.output/'actions.log').open('a',encoding='utf-8') as log:
            text=' '.join(args)+'\n'+result.stdout+result.stderr
            log.write(text.replace(self.token,'<redacted>').replace(
                self.env['HMDP_FAULT_TOKEN'],'<redacted>'))
        if check and result.returncode:
            raise RuntimeError('Compose failed: '+' '.join(args)+'\n'+result.stderr[-1500:])
        return result.stdout.strip()

    def sql(self,query):
        return self.compose('exec','-T','-e','MYSQL_PWD=fault_only','mysql','mysql',
                            '-uroot','-N','hmdp_fault',query=query)

    def redis(self,*args):
        text=self.compose('exec','-T','redis','redis-cli','--json',*map(str,args))
        return json.loads(text) if text else None

    def api(self,path,method='GET'):
        req=urllib.request.Request('http://127.0.0.1:%d%s'%(self.port,path),
            data=None if method=='GET' else b'',method=method,
            headers={'authorization':self.token})
        with urllib.request.urlopen(req,timeout=8) as response:
            return json.load(response)

    def wait(self,predicate,seconds=180):
        until=time.monotonic()+seconds
        while time.monotonic()<until:
            try:
                value=predicate()
                if value:
                    return value
            except (OSError,ValueError,RuntimeError,KeyError):
                pass
            time.sleep(1)
        raise RuntimeError('Timed out waiting for isolated acceptance condition')

    def ready(self):
        return self.wait(lambda:self.api('/shop/1').get('success'))

    def reset(self,name,mq=False,point=''):
        case=self.output/name
        case.mkdir()
        (case/'java1').mkdir()
        self.compose('stop','java',check=False)
        self.env.update(HMDP_FAULT_OUTPUT=str(case.resolve()).replace('\\','/'),
                        HMDP_FAULT_MQ=str(mq).lower(),HMDP_FAULT_POINT=point)
        if self.sql('SELECT DATABASE();')!='hmdp_fault':
            raise RuntimeError('Refusing a database other than hmdp_fault')
        self.sql('DROP TRIGGER IF EXISTS reject_upgrade_order;'
            'DELETE FROM tb_message_inbox;DELETE FROM tb_business_outbox;'
            'DELETE FROM tb_voucher_order WHERE voucher_id=%d;'
            'DELETE FROM tb_seckill_reservation WHERE voucher_id=%d;'
            'DELETE FROM tb_seckill_activity WHERE voucher_id=%d;'
            'DELETE FROM tb_seckill_voucher WHERE voucher_id=%d;'
            'DELETE FROM tb_voucher WHERE id=%d;'
            "INSERT INTO tb_voucher(id,shop_id,title,rules,pay_value,actual_value,type,status) "
            "VALUES(%d,1,'fault-acceptance','isolated',0,100,1,1);"
            "INSERT INTO tb_seckill_voucher(voucher_id,stock,begin_time,end_time) "
            "VALUES(%d,%d,TIMESTAMPADD(HOUR,-1,NOW()),TIMESTAMPADD(DAY,1,NOW()));"
            'INSERT INTO tb_seckill_activity(voucher_id,total_stock,has_published) VALUES(%d,%d,1);'
            % (SKU,SKU,SKU,SKU,SKU,SKU,SKU,INITIAL,SKU,INITIAL))
        self.redis('FLUSHDB')
        self.redis('SET','seckill:stock:'+str(SKU),INITIAL)
        self.redis('HSET','seckill:activity:'+str(SKU),'state','ACTIVE','claimMode','FREE',
                   'begin',int(time.time()*1000)-60000,'end',int(time.time()*1000)+3600000)
        self.redis('HSET','login:token:'+self.token,'id',USER,'nickName','fault-acceptance')
        self.compose('up','-d','--no-deps','--force-recreate','java')
        self.ready()
        configuration=json.loads(self.compose('config','--format','json'))
        for service in configuration['services'].values():
            for key in service.get('environment',{}):
                if any(word in key.upper() for word in ('PASSWORD','TOKEN','SECRET')):
                    service['environment'][key]='<redacted>'
        save(case/'compose-config.json',configuration)
        save(case/'parameters.json',{'mq':mq,'point':point,'initial_stock':INITIAL,
            'claim_idle_ms':250,'lease_seconds':10,'max_deliveries':3})
        return case

    def admit(self):
        response=self.api('/voucher-order/seckill/'+str(SKU),'POST')
        if not response.get('success'):
            raise RuntimeError('Admission rejected: '+str(response))
        return int(response['data'])

    def succeeded(self,order):
        result=self.api('/voucher-order/requests/'+str(order))
        return result.get('success') and result['data'].get('state')=='SUCCESS'

    def facts(self,order):
        row=self.sql('SELECT '
            '(SELECT stock FROM tb_seckill_voucher WHERE voucher_id=%d),'
            '(SELECT COUNT(*) FROM tb_voucher_order WHERE voucher_id=%d),'
            "(SELECT COUNT(*) FROM tb_business_outbox WHERE kind='ORDER_CREATED' AND aggregate_id=%d),"
            "(SELECT state FROM tb_seckill_reservation WHERE order_id=%d);"%(SKU,SKU,order,order))
        remaining,orders,created,state=row.split('\t')
        pending=self.redis('XPENDING','stream.orders','g1')
        groups=self.redis('XINFO','GROUPS','stream.orders')
        normalized=[row if isinstance(row,dict) else dict(zip(row[::2],row[1::2])) for row in groups]
        group=next(row for row in normalized if row.get('name')=='g1')
        return {'database_remaining':int(remaining),'formal_orders':int(orders),
                'creation_events':int(created),'reservation_state':state,
                'redis_remaining':int(self.redis('GET','seckill:stock:'+str(SKU))),
                'pending':pending[0],'group_lag':group.get('lag'),
                'order_id':str(order),'sampled_at':time.time(),
                'fulfillment_task':self.sql("SELECT id,state,attempts,COALESCE(lease_owner,''),"
                    "COALESCE(CAST(lease_until AS CHAR),'') FROM tb_business_outbox "
                    "WHERE kind='SECKILL_FULFILL' AND aggregate_id=%d;"%order)}

    def crash_case(self,name,point,mq=False):
        case=self.reset(name,mq,point)
        began=time.monotonic()
        order=self.admit()
        marker=case/'java1'/('%s.json'%point)
        self.wait(lambda:marker.exists(),60)
        save(case/'before-crash.json',self.facts(order))
        (case/'before-crash.log').write_text(self.compose('logs','--no-color','java'),encoding='utf-8')
        self.compose('kill','-s','SIGKILL','java')
        killed_at=time.time()
        container=self.compose('ps','-aq','java')
        killed=subprocess.run([self.docker,'inspect',container,'--format','{{.State.ExitCode}}'],
                               capture_output=True,text=True,check=True).stdout.strip()
        if killed!='137':
            raise RuntimeError('Expected actual SIGKILL exit 137, observed '+killed)
        self.env['HMDP_FAULT_POINT']=''
        self.compose('up','-d','--no-deps','--force-recreate','java')
        self.ready()
        self.wait(lambda:self.succeeded(order))
        self.wait(lambda:self.facts(order)['pending']==0 and self.facts(order)['group_lag']==0)
        facts=self.facts(order)
        assert facts['formal_orders']==1 and facts['database_remaining']==INITIAL-1
        assert facts['redis_remaining']==INITIAL-1 and facts['creation_events']==1
        facts.update(exit_code=137,elapsed_seconds=time.monotonic()-began,passed=True,
                     killed_at=killed_at,recovered_at=time.time(),
                     recovery_seconds=time.time()-killed_at,
                     probe=json.loads(marker.read_text(encoding='utf-8')))
        (case/'after-recovery.log').write_text(self.compose('logs','--no-color','java'),encoding='utf-8')
        save(case/'result.json',facts)
        print('PASS '+name,flush=True)

    def broker_case(self):
        case=self.reset('broker-outage',True)
        self.compose('stop','rocketmq')
        order=self.admit()
        self.wait(lambda:int(self.sql('SELECT COALESCE(MAX(attempts),0) FROM tb_business_outbox '
            "WHERE kind='SECKILL_FULFILL' AND aggregate_id=%d;"%order))>0)
        save(case/'during-outage.json',self.facts(order))
        self.compose('up','-d','rocketmq')
        restart_requested=time.time()
        self.wait(lambda:self.succeeded(order),240)
        facts=self.facts(order)
        assert facts['formal_orders']==1 and facts['database_remaining']==INITIAL-1
        facts['passed']=True
        facts['broker_restart_requested_at']=restart_requested
        facts['recovery_seconds']=time.time()-restart_requested
        save(case/'result.json',facts)
        (case/'application.log').write_text(self.compose('logs','--no-color','java'),encoding='utf-8')
        print('PASS broker-outage',flush=True)

    def duplicate_case(self):
        case=self.reset('duplicate-delivery')
        order=self.admit()
        self.wait(lambda:self.succeeded(order))
        for _ in range(3):
            self.redis('XADD','stream.orders','*','id',order,'userId',USER,'voucherId',SKU,'claimMode','FREE')
        time.sleep(3)
        self.wait(lambda:self.facts(order)['pending']==0 and self.facts(order)['group_lag']==0)
        facts=self.facts(order)
        assert facts['formal_orders']==1 and facts['creation_events']==1
        assert facts['database_remaining']==INITIAL-1 and facts['redis_remaining']==INITIAL-1
        facts['passed']=True
        save(case/'result.json',facts)
        print('PASS duplicate-delivery',flush=True)

    def compensation_case(self):
        case=self.reset('review-and-exact-compensation')
        self.sql("CREATE TRIGGER reject_upgrade_order BEFORE INSERT ON tb_voucher_order "
                 "FOR EACH ROW SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='isolated insert fault';")
        order=self.admit()
        self.wait(lambda:self.api('/voucher-order/requests/'+str(order)).get('data',{}).get('state')=='REVIEW')
        review=self.facts(order)
        review['qualification_present']=self.redis('SISMEMBER','seckill:order:'+str(SKU),USER)
        review['qualification_order']=str(self.redis('HGET','seckill:requests:'+str(SKU),USER))
        save(case/'review.json',review)
        assert review['formal_orders']==0 and review['database_remaining']==INITIAL
        assert review['redis_remaining']==INITIAL-1 and review['reservation_state']=='REVIEW'
        assert review['qualification_present']==1 and review['qualification_order']==str(order)
        self.sql('DROP TRIGGER reject_upgrade_order;')
        for _ in range(2):
            assert self.api('/ops/seckill/requests/%d/fail'%order,'POST')['success']
        failed=self.facts(order)
        assert failed['formal_orders']==0 and failed['redis_remaining']==INITIAL
        assert failed['database_remaining']==INITIAL and failed['reservation_state']=='FAILED'
        second=self.admit()
        assert second!=order
        self.wait(lambda:self.succeeded(second))
        assert self.api('/ops/seckill/requests/%d/fail'%order,'POST')['success']
        facts=self.facts(second)
        assert facts['redis_remaining']==INITIAL-1 and facts['database_remaining']==INITIAL-1
        assert facts['formal_orders']==1
        save(case/'result.json',{'passed':True,'failed_request':failed,'new_request':facts})
        (case/'application.log').write_text(self.compose('logs','--no-color','java'),encoding='utf-8')
        print('PASS review-and-exact-compensation',flush=True)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--project',required=True)
    parser.add_argument('--output',required=True,type=Path)
    parser.add_argument('--port',type=int,default=18083)
    parser.add_argument('--only',nargs='+',choices=['duplicate-delivery','review-and-exact-compensation'],help='Repeat focused acceptances without overwriting the full run')
    args=parser.parse_args()
    args.output=args.output.resolve(); args.output.mkdir(parents=True,exist_ok=False)
    receipt=verify_build()
    save(args.output/'build-receipt.json',receipt)
    save(args.output/'source-manifest.json',source_manifest())
    experiment=FaultExperiment(args.project,args.output,port=args.port)
    (args.output/'java1').mkdir()
    experiment.compose('up','-d','java')
    experiment.ready()
    if args.only:
        if 'duplicate-delivery' in args.only:experiment.duplicate_case()
        if 'review-and-exact-compensation' in args.only:experiment.compensation_case()
        experiment.compose('stop','java')
        save(args.output/'completed.json',{'completed':True,'cases':len(args.only),'actual_process_kills':0})
        return
    experiment.crash_case('pending-takeover','stream-read')
    experiment.crash_case('committed-before-ack','order-committed')
    experiment.crash_case('outbox-lease-takeover','outbox-claimed',True)
    experiment.broker_case()
    experiment.duplicate_case()
    experiment.compensation_case()
    experiment.compose('stop','java')
    save(args.output/'completed.json',{'completed':True,'cases':6,'actual_process_kills':3})


if __name__=='__main__':
    main()
