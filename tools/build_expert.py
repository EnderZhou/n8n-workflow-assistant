"""Build a self-contained WorkBuddy expert using the exact independently packaged skill."""
import argparse
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parent.parent


def build(output):
    config = json.loads((ROOT / 'expert/config.json').read_text(encoding='utf-8'))
    version = config['version']
    name = config['name']
    skill = output / f'n8n-workflow-assistant-v{version}_WorkBuddy_import-ready.zip'
    with zipfile.ZipFile(skill) as archive:
        assert archive.testzip() is None
        independent = {n: archive.read(n) for n in archive.namelist()}
    meta = json.loads(independent['assets/skill-version.json'])
    assert meta['version'] == version
    assert meta == json.loads((ROOT / 'skill/n8n-workflow-assistant/assets/skill-version.json').read_text(encoding='utf-8'))
    assert name == config['plugin'] == config['agentName'] == 'n8n-workflow-expert'
    assert config['skills'] == ['./skills/n8n-workflow-assistant']
    assert len(config['tags']) == len(config['quickPrompts']) == 3
    assert config['defaultInitPrompt'] == config['quickPrompts'][0]
    assert all(len(x) <= 15 for x in config['displayName'].values())
    assert 40 <= len(config['displayDescription']['zh']) <= 50
    assert 'tools' not in config
    avatar = (ROOT / 'expert/avatar.png').read_bytes()
    assert avatar.startswith(b'\x89PNG') and struct.unpack('>II', avatar[16:24]) == (512, 512) and len(avatar) <= 500000
    header = '\n'.join(['---', 'name: ' + name, 'description: ' + json.dumps(config['description']),
                         'displayName: ' + json.dumps(config['displayName'], ensure_ascii=False),
                         'profession: ' + json.dumps(config['profession'], ensure_ascii=False),
                         'maxTurns: 100', 'skills: [n8n-workflow-assistant]', '---', ''])
    prefix = 'skills/n8n-workflow-assistant/'
    entries = {prefix + n: data for n, data in independent.items()}
    entries.update({'.codebuddy-plugin/plugin.json': (json.dumps(config, ensure_ascii=False, indent=2)+'\n').encode(),
                    f'agents/{name}.md': (header+'\n'+(ROOT/'expert/agent.md').read_text(encoding='utf-8')).encode(),
                    'avatars/expert.png': avatar, 'README.md': (ROOT/'expert/README.md').read_bytes(),
                    'LICENSE': (ROOT/'LICENSE').read_bytes()})
    target = output / f'n8n-workflow-expert-v{version}_WorkBuddy_expert.zip'
    with zipfile.ZipFile(target, 'w', zipfile.ZIP_DEFLATED) as archive:
        for n, data in sorted(entries.items()):
            info=zipfile.ZipInfo(n,(2020,1,1,0,0,0));info.compress_type=zipfile.ZIP_DEFLATED;info.external_attr=0o100644<<16
            archive.writestr(info,data)
    with zipfile.ZipFile(target) as archive:
        assert archive.testzip() is None
        assert {n[len(prefix):]: archive.read(n) for n in archive.namelist() if n.startswith(prefix)} == independent
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            archive.extractall(tmp)
            p=subprocess.run([sys.executable,'-X','utf8',str(Path(tmp)/prefix/'scripts/smoke_test.py')],capture_output=True,text=True,encoding='utf-8',timeout=90)
            if p.returncode: raise RuntimeError(p.stdout+p.stderr)
    report = {'artifact_role': 'expert-package-validation-report', 'importable_workflow': False,
              'version': version, 'embedded_skill_version': meta['version'], 'build_id': meta['build_id'],
              'file': target.name, 'sha256': hashlib.sha256(target.read_bytes()).hexdigest(),
              'files': len(entries), 'embedded_skill_byte_identical': True, 'zip_crc': 'passed',
              'extracted_smoke': 'passed', 'client_import': 'not_verified', 'marketplace': 'not_submitted'}
    (output/f'n8n-workflow-expert-v{version}_report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    return report


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    print(json.dumps(build(parser.parse_args().output),ensure_ascii=False,indent=2))
