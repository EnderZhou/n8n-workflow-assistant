"""Regression of final-JSON data paths and intentional mutants. Synthetic, offline only."""
import copy
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / 'skill/n8n-workflow-assistant/scripts'
NODE = os.environ.get('N8N_SKILL_NODE') or shutil.which('node')

PARSE = r'''
const raw=String($input.first().json.body.input||'');
const tokens=raw.match(/[0-9]+(?:\.[0-9]+)+/g)||[];
const valid=[],invalid=[];
for(const value of tokens){const p=value.split('.');
 if(p.length===4&&p.every(x=>/^\d+$/.test(x)&&Number(x)<=255)) {if(!valid.includes(value))valid.push(value);}
 else invalid.push({value,reason:'非法IPv4'});
}
const ping=/(^|[^a-z0-9_])ping(?=$|[^a-z0-9_])/i.test(raw);
const route=ping?(invalid.length?'ping_mixed':valid.length===1?'ping':valid.length>1?'ping_multi':'ping_missing'):(valid.length?'asset':'invalid');
return [{json:{route,targets:valid,invalidTargets:invalid,pingIp:route==='ping'?valid[0]:''}}];
'''


def main():
    passed = []
    def node(name, type, parameters=None):
        return {'id': name, 'name': name, 'type': 'n8n-nodes-base.'+type,
                'typeVersion': 2 if type=='code' else 1, 'parameters': parameters or {}, 'position': [0, 0]}
    def edge(name):
        return {'node': name, 'type': 'main', 'index': 0}
    workflow = {'name': 'Synthetic contract fixture', 'active': False, 'nodes': [
        node('Webhook', 'webhook'), node('Parse', 'code', {'mode': 'runOnceForAllItems', 'jsCode': PARSE}),
        node('Reply', 'respondToWebhook', {'respondWith': 'json', 'responseBody': '={{ $json }}'}),
        node('HTTP', 'httpRequest', {'url': 'https://api.example.invalid/query', 'options': {}}),
        node('Error', 'code', {'jsCode': "return [{json:{status:'request_failed',message:'请求失败'}}];"}),
        node('Error Reply', 'respondToWebhook', {'respondWith': 'json', 'responseBody': '={{ $json }}'})],
        'connections': {'Webhook': {'main': [[edge('Parse')]]}, 'Parse': {'main': [[edge('Reply')]]},
                        'HTTP': {'main': [[], [edge('Error')]]}, 'Error': {'main': [[edge('Error Reply')]]}}}
    workflow['nodes'][3]['onError'] = 'continueErrorOutput'
    contract = {'schema_version': 1, 'http': [{'node': 'HTTP', 'error_target': 'Error', 'response_node': 'Error Reply',
                 'url_binding': 'https://api.example.invalid/query'}],
                'bindings': [{'node': 'Reply', 'path': 'parameters.responseBody', 'equals': '={{ $json }}'}],
                'routes': [{'source': 'Parse', 'port': 0, 'required': ['Reply'], 'forbidden': ['HTTP']}],
                'baseline_nodes': [{'node': 'HTTP', 'exemplar': 'HTTP', 'paths': ['parameters.options']}]}
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        tmp = Path(tmp)
        def save(name, data):
            p=tmp/name; p.write_text(json.dumps(data,ensure_ascii=False),encoding='utf-8'); return str(p)
        def run(script, args, code=0):
            p=subprocess.run([NODE,str(SCRIPTS/script),*args],capture_output=True,text=True,encoding='utf-8',timeout=20)
            assert p.returncode==code,(script,code,p.returncode,p.stdout,p.stderr)
            data=json.loads(p.stdout); assert not data.get('tool_error'),data
            return data
        def check(w, c=contract, reason=None):
            result=run('validate_workflow.mjs',[save('flow.json',w),'--contract',save('contract.json',c),'--baseline',save('baseline.json',workflow)],1 if reason else 0)
            if reason:assert reason in {x['code'] for x in result['issues']},result
            return result
        check(workflow); passed.append('normal-static-contract')
        for url in ['', 'https://', 'https://???', 'https://:443', 'https://api.example.invalid:99999', 'https://user:pass@api.example.invalid', 'ftp://api.example.invalid', ' https://api.example.invalid']:
            w=copy.deepcopy(workflow);w['nodes'][3]['parameters']['url']=url
            c=copy.deepcopy(contract);c['http'][0].pop('url_binding')
            check(w,c,'http_url_missing' if url=='' else 'http_url_invalid');passed.append('reject-url-'+str(len(passed)))
        w=copy.deepcopy(workflow);w['nodes'][3]['parameters']['url']='https://localhost:443/query'
        c=copy.deepcopy(contract);c['http'][0]['url_binding']=w['nodes'][3]['parameters']['url'];check(w,c);passed.append('private-host-not-universally-banned')
        for label,reason,change in [
            ('wrong-url-source','http_url_source_mismatch',lambda w:w['nodes'][3]['parameters'].update(url="={{ $json.otherUrl }}")),
            ('remove-http-error-mode','http_error_mode_missing',lambda w:w['nodes'][3].pop('onError')),
            ('remove-error-edge','http_error_target_missing',lambda w:w['connections']['HTTP'].update(main=[[]])),
            ('drop-error-reply','http_error_reply_unreachable',lambda w:w['connections']['Error'].update(main=[[]])),
            ('query-miswired-to-http','forbidden_node_reachable',lambda w:w['connections']['Parse'].update(main=[[edge('HTTP')]])),
            ('reply-fixed-text','binding_contract_mismatch',lambda w:w['nodes'][2]['parameters'].update(responseBody='固定提示')),
            ('baseline-typeversion-drift','baseline_contract_mismatch',lambda w:w['nodes'][3].update(typeVersion=999)),
            ('baseline-http-output-shape','baseline_contract_mismatch',lambda w:w['nodes'][3]['parameters'].update(options={'response':{'response':{'fullResponse':True}}})),
        ]:
            w=copy.deepcopy(workflow);change(w);check(w,reason=reason);passed.append(label)
        c=copy.deepcopy(contract);c['http'][0]['gate']={'node':'Parse','path':'parameters.jsCode','equals':PARSE+'different'}
        check(workflow,c,'http_gate_source_mismatch');passed.append('gate-and-request-source-divergence')
        def case(value,expected=None,contains=None):
            test={'id':value,'seeds':{'Webhook':[{'json':{'body':{'input':value}}}]},
                  'steps':[{'node':'Parse','from':'Webhook'},{'node':'Reply','from':'Parse'}]}
            if expected is not None:test['expected']=expected
            if contains:test['contains_all']=contains
            return test
        samples=[case('查询192.0.2.1',{'route':'asset','targets':['192.0.2.1'],'pingIp':''}),
                 case('192.0.2.1 192.0.2.2 192.0.2.1',{'targets':['192.0.2.1','192.0.2.2']}),
                 case('ping',{'route':'ping_missing'}),case('ping 192.0.2.1',{'route':'ping','pingIp':'192.0.2.1'}),
                 case('ping 192.0.2.1 192.0.2.2',{'route':'ping_multi','pingIp':''}),
                 case('ping 192.0.2.1 10.1.2',{'route':'ping_mixed','pingIp':''},['10.1.2','非法IPv4'])]
        for value in ['mapping','shopping','pinging']:samples.append(case(value+' 192.0.2.1',{'route':'asset','pingIp':''}))
        for value in ['1192.0.2.1','192.0.2.1234','192.0.2.1.7']:samples.append(case(value,{'route':'invalid','targets':[]},[value,'非法IPv4']))
        def behavior(w,cases,reason=None):
            result=run('run_data_contract.mjs',[save('dataflow.json',w),save('cases.json',{'schema_version':1,'cases':cases})],1 if reason else 0)
            if reason:assert reason in {x.get('code') for x in result['cases']},result
            return result
        behavior(workflow,samples);passed += ['bound-'+x['id'] for x in samples]
        w=copy.deepcopy(workflow);w['connections']['Webhook']['main']=[[]];behavior(w,samples[:1],'input_connection_missing');passed.append('missing-actual-input-binding')
        w=copy.deepcopy(workflow);w['nodes'][1]['parameters']['jsCode']=PARSE.replace('/(^|[^a-z0-9_])ping(?=$|[^a-z0-9_])/i','/ping/i');behavior(w,samples[6:9],'expected_mismatch');passed.append('ping-substring-mutant')
        w=copy.deepcopy(workflow);w['nodes'][1]['parameters']['jsCode']=PARSE.replace('value,reason:',"value:value.slice(1),reason:");behavior(w,samples[-3:],'reply_text_incomplete');passed.append('original-value-truncation-mutant')
        w=copy.deepcopy(workflow);w['nodes'][1]['parameters']['jsCode']=PARSE.replace("invalid.length?'ping_mixed':",'');behavior(w,[samples[5]],'expected_mismatch');passed.append('ping-invalid-mixed-mutant')
        w=copy.deepcopy(workflow);w['nodes'][2]['parameters']['responseBody']='={{ $json.route }}';behavior(w,[samples[-1]],'expected_mismatch');passed.append('final-response-loses-original')
        errorcase={'id':'mock-http-failure','seeds':{'HTTP':[{'json':{'error':{'message':'timeout'}}}]},'steps':[{'node':'Error','from':'HTTP','port':1},{'node':'Error Reply','from':'Error'}],'expected':{'status':'request_failed'},'contains_all':['请求失败'],'not_contains':['未查询到资产']}
        behavior(workflow,[errorcase]);passed.append('mock-http-error-final-response')
        w=copy.deepcopy(workflow);w['nodes'][4]['parameters']['jsCode']="return [{json:{status:'request_failed',message:'未查询到资产'}}];";behavior(w,[errorcase],'reply_text_incomplete');passed.append('error-misreported-as-empty-mutant')
        w=copy.deepcopy(workflow);w['nodes'][1]['parameters'].update(mode='runOnceForEachItem',jsCode='return {json:{value:$json.value}};')
        t={'id':'per-item-two-rows','seeds':{'Webhook':[{'json':{'value':0}},{'json':{'value':False}}]},'steps':[{'node':'Parse','from':'Webhook'}],'expected':[{'json':{'value':0}},{'json':{'value':False}}]}
        behavior(w,[t]);passed.append('per-item-mode-keeps-false-zero-and-count')
        w['nodes'][1]['parameters']['jsCode']='return {json:{value:$json.value,extra:1}};'
        behavior(w,[t]);passed.append('expected-object-is-subset')
        w['nodes'][1]['parameters'].update(mode='runOnceForAllItems',jsCode='return [$input.first()];')
        behavior(w,[t],'expected_mismatch');passed.append('array-count-truncation-mutant')
        w['nodes'][1]['parameters']['jsCode']='return Promise.resolve($input.all());'
        behavior(w,[t],'async_code_not_supported');passed.append('async-explicitly-unsupported')
        w['nodes'][1]['parameters']['jsCode']='return $("Missing").all();'
        behavior(w,[t],'named_input_unavailable');passed.append('missing-named-input-not-injected')
        w['nodes'][1]['parameters']['jsCode']='while(true){}'
        behavior(w,[t],'code_execution_timeout');passed.append('bounded-code-timeout')
        w['nodes'][1]['parameters']['jsCode']="throw Error('PRIVATE-VALUE-DO-NOT-PRINT');"
        result=behavior(w,[t],'execution_or_input_error');assert 'PRIVATE-VALUE-DO-NOT-PRINT' not in json.dumps(result);passed.append('execution-error-does-not-leak-values')
        w['nodes'][1]['parameters']['jsCode']='return [];'
        t0=copy.deepcopy(t);t0['expected']=[];behavior(w,[t0]);passed.append('expected-empty-array-is-valid-assertion')
        c=copy.deepcopy(contract);c['baseline_nodes'][0]['paths']=['parameters.missing']
        check(workflow,c,'baseline_path_missing');passed.append('missing-baseline-path-cannot-pass')
        spec=importlib.util.spec_from_file_location('install',SCRIPTS/'verify_install.py');mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
        zpath=tmp/'install.zip';installed=tmp/'installed';installed.mkdir()
        with zipfile.ZipFile(zpath,'w') as z:z.writestr('x.txt','original')
        (installed/'x.txt').write_text('original');assert mod.compare(zpath,installed)['matched'];passed.append('install-matches')
        (installed/'x.txt').write_text('changed');assert len(mod.compare(zpath,installed)['different'])==1;passed.append('install-drift-detected')
        (installed/'x.txt').unlink();assert mod.compare(zpath,installed)['missing']==['x.txt'];passed.append('install-missing-detected')
    print(json.dumps({'passed':len(passed),'tests':passed,'live_calls':False,'scope':'synthetic fixtures and intentional mutants; not target-platform execution'},ensure_ascii=False,indent=2))

if __name__=='__main__':main()
