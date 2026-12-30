"""Offline release regression. No workflow execution or service calls."""
import copy
import argparse
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILL = ROOT / 'skill/n8n-workflow-assistant'
NODE = os.environ.get('N8N_SKILL_NODE') or shutil.which('node')
SPEC = importlib.util.spec_from_file_location('build_release', ROOT / 'tools/build_release.py')
builder = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(builder)
passed = []


def run(arguments, expected=0):
    result = subprocess.run(arguments, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=45)
    assert result.returncode == expected, (arguments, result.returncode, result.stdout, result.stderr)
    return result.stdout


def main(parser_root=None):
    assert NODE, 'Node >=18 required for release checks'
    manifest = json.loads((SKILL / 'assets/skill-version.json').read_text(encoding='utf-8'))
    assert manifest['version'] == '1.2.2' and manifest['external_skill_dependencies'] == []
    passed.append('version-and-independent-skill')
    for file in SKILL.rglob('*'):
        if not file.is_file() or '__pycache__' in file.parts or file.suffix == '.pyc':
            continue
        if file == SKILL / 'assets/skill-avatar.png':
            data = file.read_bytes()
            assert data.startswith(bytes.fromhex('89504e470d0a1a0a')) and len(data) <= 500000
            assert data[16:24] == bytes.fromhex('0000020000000200')
            continue
        if file == SKILL / 'assets/multisheet-example.xlsx':
            with zipfile.ZipFile(file) as workbook:
                assert workbook.testzip() is None
                from xml.etree import ElementTree as ET
                def xml(part):
                    return ET.fromstring(workbook.read('xl/' + part + '.xml'))
                assert [x.get('name') for x in xml('workbook').findall('.//{*}sheet')] == ['明细', '副本', '空表']
                strings = [''.join(x.itertext()) for x in xml('sharedStrings')]
                seen, hidden = [], []
                for index, count in enumerate([4, 2, 0], 1):
                    sheet = xml(f'worksheets/sheet{index}')
                    assert not sheet.findall('.//{*}f')
                    rows = sheet.findall('.//{*}row')
                    assert len(rows) == count
                    if not rows:
                        continue
                    def values(row):
                        return [strings[int(c.find('{*}v').text)] for c in row.findall('{*}c')]
                    fields = values(rows[0])
                    assert fields == ['设备名称', '序列号', 'MAC']
                    for row in rows[1:]:
                        item = dict(zip(fields, values(row)))
                        assert item['序列号'].startswith('02:FA:CE:00:11:')
                        assert item['MAC'].startswith('02:FA:CE:00:22:')
                        (hidden if row.get('hidden') == '1' else seen).append(item['MAC'])
                assert [v[-2:] for v in seen] == ['01', '02', '02'] and len(set(seen)) == 2
                assert hidden == ['02:FA:CE:00:22:03']
                assert not any('externalLinks' in k for k in workbook.namelist())
                parts = [name for name in workbook.namelist() if not name.endswith('/')]
                assert all(name.endswith(('.xml', '.rels')) for name in parts)
                assert len([name for name in parts if name.startswith('xl/worksheets/')]) == 3
                text = '\n'.join(workbook.read(name).decode('utf-8-sig') for name in parts)
        else:
            text = file.read_text(encoding='utf-8-sig')
        assert not re.search(r'leapmotor\.com|requested_ttype|LP-Windows|工号38174|\b(?:sk-|ghp_|gho_)[A-Za-z0-9_-]{20,}|[CD]:[/\\]', text, re.I), file.name
        if file.suffix == '.py':
            compile(text, str(file), 'exec')
        if file.suffix == '.json':
            json.loads(text)
    passed.append('public-content-and-source-syntax')
    contract_result = json.loads(run([sys.executable, str(ROOT / 'tools/test_contracts.py')]))
    assert contract_result['passed'] >= 42 and contract_result['live_calls'] is False
    passed.extend('contract:' + name for name in contract_result['tests'])
    graph_result = json.loads(run([sys.executable, str(ROOT / 'tools/test_local_r2.py')]))
    assert graph_result['passed'] >= 56 and graph_result['live_calls'] is False
    passed.extend('local-r2:' + name for name in graph_result['tests'])
    r3_result = json.loads(run([sys.executable, str(ROOT / 'tools/test_local_r3.py')]))
    assert r3_result['passed'] >= 17 and r3_result['live_calls'] is False
    passed.extend('local-r3:' + name for name in r3_result['tests'])
    r4_result = json.loads(run([sys.executable, str(ROOT / 'tools/test_local_r4.py')]))
    assert r4_result['passed'] >= 9 and r4_result['live_calls'] is False
    passed.extend('local-r4:' + name for name in r4_result['tests'])
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        tmp = Path(tmp)
        examples = {}
        for pattern in ['manual', 'webhook']:
            target = tmp / (pattern + '.json')
            run([sys.executable, str(SKILL / 'scripts/create_workflow.py'), str(target), '--pattern', pattern])
            w = json.loads(target.read_text(encoding='utf-8'))
            assert w['active'] is False and w['pinData'] == {}
            examples[pattern] = w
            assert len({n['id'] for n in w['nodes']}) == len(w['nodes'])
            passed.append('generate-safe-' + pattern)
        # Prevent silent overwrite of a user's work.
        run([sys.executable, str(SKILL / 'scripts/create_workflow.py'), str(tmp / 'manual.json')], expected=2)
        passed.append('refuse-overwrite')
        run([sys.executable, str(SKILL / 'scripts/create_workflow.py'), str(tmp / 'invalid.json'), '--webhook-path', '../escape'], expected=2)
        passed.append('reject-invalid-webhook-path')
        def validate(w, code=None, strict=False):
            p = tmp / 'case.json'
            p.write_text(json.dumps(w, ensure_ascii=False), encoding='utf-8')
            args = [NODE, str(SKILL / 'scripts/validate_workflow.mjs'), str(p)] + (['--strict'] if strict else [])
            result = json.loads(run(args, expected=1 if code else 0))
            if code:
                assert code in {i['code'] for i in result['issues']}, result
            assert result.get('live_executed', False) is False
            return result
        manual = examples['manual']
        assert validate(manual, strict=True)['status'] == 'passed'
        passed.append('valid-manual')
        webhook = examples['webhook']
        report = validate(webhook)
        assert report['expression_status'] in ['not_checked', 'parsed']
        passed.append('honest-expression-validation-status')
        # Force a parser-absent root, independent of development machine installs.
        p = tmp / 'expression.json'; p.write_text(json.dumps(webhook), encoding='utf-8')
        report = json.loads(run([NODE, str(SKILL / 'scripts/validate_workflow.mjs'), str(p), '--parser-root', str(tmp / 'missing-parser'), '--require-expression-parser'], expected=1))
        assert report['expression_status'] == 'not_checked' and report['expressions_parsed'] == 0
        passed.append('require-real-parser-fails-when-unavailable')
        if parser_root:
            for label, expression, expected in [('valid', '={{ $json }}', 0), ('invalid', '={{ 1 + }}', 1)]:
                real_case = copy.deepcopy(webhook)
                real_case['nodes'][-1]['parameters']['responseBody'] = expression
                p.write_text(json.dumps(real_case), encoding='utf-8')
                result = json.loads(run([NODE,str(SKILL/'scripts/validate_workflow.mjs'),str(p),
                                         '--parser-root',str(parser_root),'--require-expression-parser'], expected=expected))
                assert result['parser_version']
                assert result['expression_status'] == ('parsed' if expected == 0 else 'failed')
                passed.append('actual-expression-parser-'+label)
        cases = []
        w = copy.deepcopy(manual); w['nodes'][1]['name'] = w['nodes'][0]['name']; cases.append(('duplicate-node','duplicate_node_name',w))
        w = copy.deepcopy(manual); w['nodes'][1]['id'] = w['nodes'][0]['id']; cases.append(('duplicate-id','duplicate_node_id',w))
        w = copy.deepcopy(manual); w['connections']['Manual']['main'][0][0]['node'] = 'Missing'; cases.append(('missing-target','missing_connection_target',w))
        w = copy.deepcopy(manual); w['connections']['NoSource'] = {'main': []}; cases.append(('missing-source','missing_connection_source',w))
        w = copy.deepcopy(manual); w['connections']['Manual']['main'] = {}; cases.append(('invalid-ports','invalid_output_ports',w))
        w = copy.deepcopy(manual); w['nodes'][1]['parameters']['jsCode'] = 'return {'; cases.append(('bad-code','invalid_code_javascript',w))
        w = copy.deepcopy(manual); w['nodes'][1]['executeOnce'] = True; cases.append(('execute-once-truncation','execute_once_truncates_batch',w))
        w = copy.deepcopy(manual); w['nodes'][1]['onError'] = 'continueErrorOutput'; cases.append(('unwired-error','unwired_error_output',w))
        w = copy.deepcopy(manual); w['nodes'][1]['parameters']['value'] = "={{ $('Absent').first().json.id }}"; cases.append(('missing-reference','missing_named_reference',w))
        w = copy.deepcopy(manual); w['nodes'][1]['parameters']['password'] = 'synthetic-password'; cases.append(('secret-field','possible_secret_field',w))
        w = copy.deepcopy(manual); w['nodes'][1]['parameters']['headerParameters'] = {'parameters':[{'name':'api-token','value':'synthetic-secret-never-print'}]}; cases.append(('secret-header','literal_sensitive_header',w))
        w = copy.deepcopy(manual); w['nodes'][1]['parameters']['jsCode'] = "const token='sk-" + 'A'*24 + "'; return [];"; cases.append(('inline-secret','possible_inline_secret',w))
        w = copy.deepcopy(webhook); w['nodes'] = w['nodes'][:-1]; w['connections']['Build Response'] = {'main':[]}; cases.append(('missing-responder','missing_webhook_responder',w))
        w = copy.deepcopy(manual); w['connections']['Manual']['main'][0][0]['index'] = -1; cases.append(('invalid-input-index','invalid_target_index',w))
        for label, code, w in cases:
            result = validate(w, code)
            assert 'synthetic-secret-never-print' not in json.dumps(result)
            passed.append(label)
        p = tmp / 'malformed.json'; p.write_text('{broken', encoding='utf-8')
        assert 'invalid_json_or_file' in run([NODE,str(SKILL/'scripts/validate_workflow.mjs'),str(p)],expected=1)
        passed.append('invalid-json')
        w = copy.deepcopy(manual); w['nodes'][1]['parameters']['jsCode'] = "throw Error('THIS_CODE_MUST_NOT_EXECUTE');"
        assert validate(w)['status'] == 'passed'
        passed.append('code-is-compiled-not-executed')
        # The diff must identify changed fields without echoing their values.
        before = tmp / 'before.json'; after = tmp / 'after.json'
        before.write_text(json.dumps(manual),encoding='utf-8')
        w=copy.deepcopy(manual);w['nodes'][1]['parameters']['private'] = 'PRIVATE-VALUE-DO-NOT-PRINT'
        after.write_text(json.dumps(w),encoding='utf-8')
        text=run([sys.executable,str(SKILL/'scripts/compare_workflows.py'),str(before),str(after)])
        assert 'PRIVATE-VALUE-DO-NOT-PRINT' not in text and len(json.loads(text)['changedNodes'])==1
        passed.append('diff-redacts-values')
        result = builder.build(tmp / 'dist')
        expert_spec=importlib.util.spec_from_file_location('build_expert', ROOT/'tools/build_expert.py')
        expert_builder=importlib.util.module_from_spec(expert_spec);expert_spec.loader.exec_module(expert_builder)
        expert_report=expert_builder.build(tmp/'dist')
        assert expert_report['version']==manifest['version'] and expert_report['embedded_skill_byte_identical']
        passed.append('expert-version-embedded-bytes-and-extracted-smoke')
        for mode in ['standard','workbuddy']:
            pkg=tmp/'dist'/result['packages'][mode]['file']
            builder.validate_archive(pkg,manifest['version'],mode=='workbuddy')
            extracted=tmp/mode
            with zipfile.ZipFile(pkg) as z:z.extractall(extracted)
            run([sys.executable,str(extracted/'scripts/smoke_test.py')])
            passed.append('actual-extracted-package-'+mode)
        wb=tmp/'dist'/result['packages']['workbuddy']['file']
        with zipfile.ZipFile(wb) as z: original={n:z.read(n) for n in z.namelist()}
        for key in builder.REQUIRED:
            text=original['SKILL.md'].decode('utf-8');head,body=text.split('---',2)[1:]
            for replace in [None,key+': ""']:
                lines=[replace if line.startswith(key+':') else line for line in head.splitlines()]
                modified='---\n'+'\n'.join(line for line in lines if line is not None)+'\n---\n'+body
                broken=tmp/'broken.zip'
                with zipfile.ZipFile(broken,'w') as z:
                    for n,data in original.items():z.writestr(n,modified if n=='SKILL.md' else data)
                try:builder.validate_archive(broken,manifest['version'],True)
                except ValueError:pass
                else:raise AssertionError('Missing/blank metadata accepted: '+key)
                passed.append('metadata-'+key+('-missing' if replace is None else '-empty'))
        for mode in ['missing-resource','deep-path']:
            broken=tmp/'broken-resource.zip'
            with zipfile.ZipFile(broken,'w') as z:
                for n,data in original.items():
                    if mode=='missing-resource' and n=='references/batch-state-files.md':continue
                    z.writestr(n,data)
                if mode=='deep-path':z.writestr('assets/nested/bad.json','{}')
            try:builder.validate_archive(broken,manifest['version'],True)
            except ValueError:pass
            else:raise AssertionError(mode+' accepted')
            passed.append('reject-'+mode)
    print(json.dumps({'passed':len(passed),'tests':passed,'live_calls':False},ensure_ascii=False,indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--parser-root', type=Path, help='Optional trusted runtime containing @n8n/tournament')
    main(parser.parse_args().parser_root)
