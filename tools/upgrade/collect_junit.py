"""Export test identities and outcomes without environment properties, tokens or SQL logs."""
import argparse
import hashlib
import json
from pathlib import Path
import xml.etree.ElementTree as ET
from benchmark import save, source_manifest

parser=argparse.ArgumentParser()
parser.add_argument('--reports',type=Path,required=True)
parser.add_argument('--output',type=Path,required=True)
parser.add_argument('--since-epoch',type=float,help='Only reports produced by this invocation, excluding stale reports')
args=parser.parse_args()
args.output.mkdir(parents=True,exist_ok=False)
suites=[]
for file in sorted(args.reports.glob('TEST-*.xml')):
    if args.since_epoch is not None and file.stat().st_mtime < args.since_epoch:
        continue
    original=ET.parse(file).getroot()
    clean=ET.Element('testsuite',{k:v for k,v in original.attrib.items()
                                if k in ('name','tests','failures','errors','skipped','time')})
    for testcase in original.findall('testcase'):
        node=ET.SubElement(clean,'testcase',testcase.attrib)
        for result in testcase:
            if result.tag in ('failure','error','skipped'):
                ET.SubElement(node,result.tag,{'type':result.get('type','')})
    ET.ElementTree(clean).write(args.output/file.name,encoding='utf-8',xml_declaration=True)
    suites.append({**clean.attrib,'raw_sha256':hashlib.sha256(file.read_bytes()).hexdigest()})
if not suites:raise RuntimeError('No JUnit reports found')
totals={key:sum(int(s.get(key,0)) for s in suites) for key in ('tests','failures','errors','skipped')}
save(args.output/'summary.json',{'totals':totals,'suites':suites,
     'sanitization':'Only test identities, timings and outcome types retained; full logs stay outside the repository'})
save(args.output/'source-manifest.json',source_manifest())
print(json.dumps(totals))
