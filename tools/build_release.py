"""Build standard and WorkBuddy archives; no publishing or network side effects."""
import argparse
import hashlib
import json
import posixpath
import re
import shutil
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SKILL = REPO / 'skill/n8n-workflow-assistant'
REQUIRED = ('name', 'version', 'display_name', 'display_name_en', 'description', 'description_zh', 'description_en', 'author')


def metadata(text):
    match = re.match(r'^---\s*\n(.*?)\n---\s*\n', text, re.S)
    if not match:
        raise ValueError('Missing YAML frontmatter')
    values = {}
    for line in match.group(1).splitlines():
        if not line or line.startswith((' ', '#')) or ':' not in line:
            continue
        key, value = line.split(':', 1)
        if key in values:
            raise ValueError('Duplicate metadata field: ' + key)
        value = value.strip()
        if value.startswith('"'):
            value = json.loads(value)
        values[key] = value
    return values


def validate_archive(path, version, workbuddy=False):
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        if len(names) != len(set(names)) or 'SKILL.md' not in names or archive.testzip() is not None:
            raise ValueError('Invalid ZIP entries, root SKILL.md or CRC')
        for name in names:
            if len(name.split('/')) > 2 or '\\' in name or ':' in name or any(p in {'', '.', '..'} for p in name.split('/')):
                raise ValueError('Unsafe or nested archive entry: ' + name)
            if name.endswith(('.md', '.txt', '.json', '.py', '.mjs', '.yaml')):
                text = archive.read(name).decode('utf-8-sig')
                if name.endswith('.md'):
                    for link in re.findall(r'\]\(([^)]+)\)', text):
                        target = link.split('#', 1)[0].strip('<>')
                        if not target or re.match(r'[A-Za-z]+:', target):
                            continue
                        resolved = posixpath.normpath(posixpath.join(posixpath.dirname(name), target))
                        if resolved not in names:
                            raise ValueError('Missing resource: ' + name + ' -> ' + target)
        values = metadata(archive.read('SKILL.md').decode('utf-8'))
        required = REQUIRED if workbuddy else ('name', 'description')
        for key in required:
            if not isinstance(values.get(key), str) or not values[key].strip():
                raise ValueError('Missing metadata: ' + key)
        manifest = json.loads(archive.read('assets/skill-version.json'))
        if values['name'] != manifest['skill_name'] or manifest['version'] != version:
            raise ValueError('Package identity mismatch')
        if workbuddy and values['version'] != version:
            raise ValueError('WorkBuddy version mismatch')
        if any(x in names for x in ('tools/test_release.py', 'tools/build_release.py')):
            raise ValueError('Repository tools must not be represented as runtime package files')
    return {'files': len(names), 'maxPathParts': max(len(n.split('/')) for n in names),
            'sha256': hashlib.sha256(Path(path).read_bytes()).hexdigest().upper(), 'skill_entry': 'SKILL.md'}


def build(output):
    output.mkdir(parents=True, exist_ok=True)
    manifest = json.loads((SKILL / 'assets/skill-version.json').read_text(encoding='utf-8'))
    version = manifest['version']
    text = (SKILL / 'SKILL.md').read_text(encoding='utf-8')
    if f'v{version}' not in text:
        raise ValueError('SKILL.md version differs from manifest')
    values = metadata(text)
    body = text.split('---', 2)[2].lstrip()
    wb = {**values, 'version': version, 'display_name': manifest['display_name'],
          'display_name_en': manifest['display_name_en'], 'author': manifest['author'],
          'description_zh': '生成、修改、调试和验证n8n工作流，支持API、批量、文件、数据存储及AI编排。',
          'description_en': 'Generate, modify, debug and validate n8n workflows for APIs, batches, files, data storage and AI orchestration.'}
    wb_text = '---\n' + '\n'.join(k + ': ' + json.dumps(v, ensure_ascii=False) for k, v in wb.items())
    wb_text += '\nexamples_zh:\n  - "生成一个Webhook工作流并检查返回结构"\n  - "修复导出JSON中的批量丢行和错误分支"\nexamples_en:\n  - "Generate and validate a webhook workflow"\n  - "Debug batching and error paths in an exported workflow"\n---\n\n' + body
    files = sorted(p for p in SKILL.rglob('*') if p.is_file() and '__pycache__' not in p.parts and p.suffix != '.pyc')
    packages = {}
    for mode, suffix in [('standard', ''), ('workbuddy', '_WorkBuddy_import-ready')]:
        package = output / f'n8n-workflow-assistant-v{version}{suffix}.zip'
        with zipfile.ZipFile(package, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
            for path in files:
                name = path.relative_to(SKILL).as_posix()
                if mode == 'workbuddy' and name == 'SKILL.md':
                    archive.writestr(name, wb_text.encode('utf-8'))
                else:
                    archive.write(path, name)
        packages[mode] = {'file': package.name, **validate_archive(package, version, mode == 'workbuddy')}
    for mode, latest in [('standard', 'n8n-workflow-assistant-latest.zip'), ('workbuddy', 'n8n-workflow-assistant-WorkBuddy-latest.zip')]:
        shutil.copy2(output / packages[mode]['file'], output / latest)
    result = {'skill_name': manifest['skill_name'], 'latest_version': version, 'release_date': manifest['release_date'],
              'packages': packages, 'automatic_update': False, 'target_platform_import': 'pending',
              'build_id': manifest.get('build_id'), 'publication_status': manifest.get('publication_status', 'not_checked'),
              'release_url': f'https://github.com/EnderZhou/n8n-workflow-assistant/releases/tag/v{version}'}
    (output / 'latest.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=REPO / 'dist')
    args = parser.parse_args()
    result = build(args.output)
    if args.output.resolve() == (REPO / 'dist').resolve():
        shutil.copy2(args.output / 'latest.json', REPO / 'latest.json')
    print(json.dumps(result, ensure_ascii=False, indent=2))
