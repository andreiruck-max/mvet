"""Compare the two Git histories without changing refs, data or the working tree."""
import argparse
import json
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parent.parent


def git(*args):
    return subprocess.check_output(['git', *args], cwd=ROOT, text=True).rstrip('\n')


def files(ref):
    entries = git('ls-tree', '-r', ref).splitlines()
    return {path: meta.split()[2] for meta, path in (entry.split('\t', 1) for entry in entries)}


def audited_main(doc):
    # Earlier matrices used a colon. Reject ambiguous or abbreviated references.
    refs = re.findall(r'^Main auditada(?: em \d{2}/\d{2}/\d{4} —|:) `([0-9a-f]{40})`$', doc, re.M)
    return refs[0] if len(refs) == 1 else None


def audit(main, develop):
    main, develop = (git('rev-parse', '--verify', ref + '^{commit}') for ref in (main, develop))
    common = git('merge-base', main, develop)
    source, target, ancestor = map(files, (main, develop, common))
    changed = {}
    for path in sorted(source.keys() | target.keys() | ancestor.keys()):
        a, b, c = (tree.get(path) for tree in (ancestor, source, target))
        if a == b == c:
            continue
        changed[path] = ('identical' if b == c else 'main_only_change' if a == c else
                         'develop_only_change' if a == b else 'both_changed')
    def commits(base, head):
        return git('log', '--reverse', '--format=%H %s', base + '..' + head).splitlines()
    return dict(main=main, develop=develop, common=common, main_commits=commits(develop, main),
                develop_commits=commits(main, develop), files=changed,
                main_only_migrations=sorted(p for p in source.keys()-target.keys() if '/migrations/' in p and p.endswith('.py')))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--main', default='origin/main')
    parser.add_argument('--develop', default='HEAD')
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    result = audit(args.main, args.develop)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    if args.check:
        doc = git('show', result['develop'] + ':docs/MVET_3_0_PARIDADE_FUNCIONAL.md')
        if audited_main(doc) != result['main']:
            parser.exit(1, 'Referência da main ausente, ambígua ou desatualizada. Revisar a matriz de paridade.\n')
