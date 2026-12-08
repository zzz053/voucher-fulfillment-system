"""Bind executable artifact to the current uncommitted source tree after a successful build."""
import hashlib
import json
from pathlib import Path
import zipfile
from benchmark import ROOT, source_manifest

jar=ROOT/'target/hm-dianping-0.0.1-SNAPSHOT.jar'
with zipfile.ZipFile(jar) as archive:
    manifest=archive.read('META-INF/MANIFEST.MF').decode()
    if 'org.springframework.boot.loader.JarLauncher' not in manifest:
        raise RuntimeError('Application artifact is not a repackaged executable Spring Boot JAR')
    if any(name.startswith('BOOT-INF/classes/com/hmdp/fault/') for name in archive.namelist()):
        raise RuntimeError('Test-only fault implementation leaked into the executable JAR')
(ROOT/'target/upgrade-build.json').write_text(json.dumps({
    'sources':source_manifest(),'jar_sha256':hashlib.sha256(jar.read_bytes()).hexdigest(),
    'test_sources':{str(p.relative_to(ROOT)).replace('\\','/'):hashlib.sha256(p.read_bytes()).hexdigest()
                    for p in sorted((ROOT/'src/test').rglob('*')) if p.is_file()}
},ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
print('Executable JAR fingerprint recorded; test-only fault implementation excluded.')
