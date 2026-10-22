#!/usr/bin/env python3
"""Enumerate data-flow edges between SACTOR idiomatic functions.

For every translation unit (TU) with a translated_code_idiomatic/functions dir:
  * idiomatic functions (file stem = C name; Rust name parsed from `fn`)
  * direct edges: caller body calls another idiomatic function's Rust name
  * shared-struct edges: P produces struct S (returns S, or takes &mut S / Box<S>),
    Q consumes S (any param mentioning S), P != Q
  * flags:
      cotest  : both C names appear in the same C test file
      testflow: C test has `v = P(...)` (or `P(&v` / `P(v`) before `Q(...v...)`
      conv    : S has a convention-bearing C field (pointer field, or integer field
                whose name looks like a length/size/fill/count/index)
Outputs JSON to edges.json and a summary on stdout.
"""
import json, os, re, sys, glob, collections

CRUST = '/tmp/crust-sactor/datasets/CRUST_bench/CBench'
OGG = '/tmp/sactor-datasets/ogg'

LEN_HINT = re.compile(r'(len|size|fill|storage|count|cap|num|^n$|^n_|_n$|idx|index|offset|pos|top|head|tail|returned|packet|end|ptr)', re.I)


def tus():
    out = []
    for d in sorted(os.listdir(CRUST)):
        r = os.path.join(CRUST, d, 'result')
        f = os.path.join(r, 'translated_code_idiomatic', 'functions')
        if os.path.isdir(f) and os.listdir(f):
            tests = glob.glob(os.path.join(CRUST, d, 'tests', '**', '*.c'), recursive=True)
            tests += glob.glob(os.path.join(CRUST, d, 'test*.c'))
            out.append(dict(name='crust/' + d, model='gpt-4o', res=r, tests=tests))
    for m in ('gpt-4o', 'gpt-5'):
        for f in ('bitwise.c', 'framing.c'):
            r = os.path.join(OGG, 'translation', m, f)
            t = os.path.join(OGG, 'test_' + f)
            out.append(dict(name=f'ogg/{m}/{f}', model=m, res=r, tests=[t]))
    return out


def strip_comments(s):
    s = re.sub(r'//[^\n]*', '', s)
    return re.sub(r'/\*.*?\*/', '', s, flags=re.S)


def parse_fn(path):
    src = strip_comments(open(path, errors='replace').read())
    m = re.search(r'\bfn\s+([A-Za-z_][A-Za-z0-9_]*)\s*(<[^(]*>)?\s*\(', src)
    if not m:
        return None
    name = m.group(1)
    # params: balanced parens
    i = m.end(); depth = 1; j = i
    while j < len(src) and depth:
        if src[j] == '(':
            depth += 1
        elif src[j] == ')':
            depth -= 1
        j += 1
    params = src[i:j - 1]
    k = src.find('{', j)
    ret = src[j:k].strip()
    ret = ret[2:].strip() if ret.startswith('->') else ''
    if 'where' in ret:
        ret = ret.split('where')[0].strip()
    body = src[k:]
    return dict(rust=name, params=params, ret=ret, body=body, src=src)


def struct_info(res):
    """Rust idiomatic struct names + C-level convention fields (from unidiomatic structs)."""
    info = {}
    idir = os.path.join(res, 'translated_code_idiomatic', 'structs')
    udir = os.path.join(res, 'translated_code_unidiomatic', 'structs')
    if not os.path.isdir(idir):
        return info
    for f in sorted(os.listdir(idir)):
        cname = f[:-3]
        src = strip_comments(open(os.path.join(idir, f), errors='replace').read())
        names = re.findall(r'\b(?:struct|enum)\s+([A-Za-z_][A-Za-z0-9_]*)', src)
        conv = []
        up = os.path.join(udir, f)
        if os.path.exists(up):
            usrc = strip_comments(open(up, errors='replace').read())
            for fm in re.finditer(r'pub\s+([A-Za-z_][A-Za-z0-9_]*)\s*:\s*([^,\n]+)', usrc):
                fname, ftype = fm.group(1), fm.group(2)
                if '*' in ftype:
                    conv.append((fname, 'ptr', ftype.strip()))
                elif LEN_HINT.search(fname) and re.search(r'size_t|int|long|u?\d+|c_', ftype):
                    conv.append((fname, 'len/idx', ftype.strip()))
        info[cname] = dict(rust_names=names, conv=conv)
    return info


def mentions(text, names):
    return [n for n in names if re.search(r'\b' + re.escape(n) + r'\b', text)]


def analyse(tu):
    res = tu['res']
    fdir = os.path.join(res, 'translated_code_idiomatic', 'functions')
    fns = {}
    for f in sorted(os.listdir(fdir)):
        p = parse_fn(os.path.join(fdir, f))
        if p:
            p['file'] = os.path.join(fdir, f)
            fns[f[:-3]] = p
    sinfo = struct_info(res)
    rname2c = {}
    for c, si in sinfo.items():
        for n in si['rust_names']:
            rname2c[n] = c
    rnames = list(rname2c)
    tests = {t: strip_comments(open(t, errors='replace').read()) for t in tu['tests'] if os.path.exists(t)}

    edges = []
    # direct-call edges
    for c, p in fns.items():
        for c2, q in fns.items():
            if c2 == c:
                continue
            if re.search(r'(?<![A-Za-z0-9_])' + re.escape(q['rust']) + r'\s*\(', p['body']):
                edges.append(dict(kind='direct', caller=c, callee=c2))
    # shared-struct edges
    prod, cons = collections.defaultdict(set), collections.defaultdict(set)
    for c, p in fns.items():
        for s in mentions(p['ret'], rnames):
            prod[c].add(rname2c[s])
        for param in split_params(p['params']):
            ss = mentions(param, rnames)
            for s in ss:
                cons[c].add(rname2c[s])
                if re.search(r'&\s*(\'[a-z_]+\s+)?mut\b|Box\s*<|\bmut\s+\w+\s*:', param):
                    prod[c].add(rname2c[s])
    for P, ps in prod.items():
        for Q, qs in cons.items():
            if P == Q:
                continue
            for s in ps & qs:
                cot = any(re.search(r'\b' + re.escape(P) + r'\s*\(', t) and re.search(r'\b' + re.escape(Q) + r'\s*\(', t) for t in tests.values())
                edges.append(dict(kind='struct', producer=P, consumer=Q, struct=s,
                                  conv=[x[0] + ':' + x[1] for x in sinfo[s]['conv']], cotest=cot))
    # C-test value-flow edges (return value / handle passed from P to Q)
    for t, src in tests.items():
        for c, p in fns.items():
            for m in re.finditer(r'([A-Za-z_][A-Za-z0-9_\.\->\[\]]*)\s*=\s*(?:\([^()]*\)\s*)?' + re.escape(c) + r'\s*\(', src):
                var = m.group(1).split('->')[0].split('.')[0].split('[')[0]
                rest = src[m.end():]
                for c2 in fns:
                    if c2 == c:
                        continue
                    for m2 in re.finditer(r'\b' + re.escape(c2) + r'\s*\(([^;]*)', rest):
                        if re.search(r'\b' + re.escape(var) + r'\b', m2.group(1)):
                            edges.append(dict(kind='testflow', producer=c, consumer=c2, var=var, test=os.path.basename(t)))
                            break
    # dedupe testflow
    seen = set(); out = []
    for e in edges:
        k = json.dumps(e, sort_keys=True) if e['kind'] != 'testflow' else ('tf', e['producer'], e['consumer'])
        if k in seen:
            continue
        seen.add(k); out.append(e)
    return dict(tu=tu['name'], model=tu['model'], n_fns=len(fns), fns={c: dict(rust=p['rust'], file=p['file'], sig='(' + ' '.join(p['params'].split()) + ') -> ' + p['ret']) for c, p in fns.items()},
                structs={c: dict(rust=s['rust_names'], conv=s['conv']) for c, s in sinfo.items()}, edges=out, ntests=len(tests))


def split_params(ps):
    out, depth, cur = [], 0, ''
    for ch in ps:
        if ch in '<([':
            depth += 1
        elif ch in '>)]':
            depth -= 1
        if ch == ',' and depth == 0:
            out.append(cur); cur = ''
        else:
            cur += ch
    if cur.strip():
        out.append(cur)
    return out


if __name__ == "__main__" and len(sys.argv) == 1:
    allr = [analyse(t) for t in tus()]
    json.dump(allr, open('/tmp/sactor_measure/edges.json', 'w'), indent=1)
    tot = collections.Counter()
    for r in allr:
        k = collections.Counter(e['kind'] for e in r['edges'])
        sc = [e for e in r['edges'] if e['kind'] == 'struct']
        conv_cot = sum(1 for e in sc if e['conv'] and e['cotest'])
        tot['tu'] += 1; tot['fns'] += r['n_fns']
        for kk, v in k.items():
            tot[kk] += v
        tot['struct_conv_cotest'] += conv_cot
        print(f"{r['tu']:45s} fns={r['n_fns']:3d} tests={r['ntests']} direct={k['direct']:3d} struct={k['struct']:3d} (conv&cotest={conv_cot:3d}) testflow={k['testflow']:3d}")
    print(dict(tot))


# ---------------- field-level refinement ----------------
WRITE_OPS = r'(\s*(=(?!=)|\+=|-=|\*=|/=|\|=|&=|<<=|>>=)|\s*\.\s*(push|push_str|clear|resize|truncate|extend|extend_from_slice|insert|remove|pop|drain|copy_from_slice|fill|swap|reserve|append|retain|sort|take|replace|as_mut|get_mut|iter_mut|lock)\b|\s*\[[^\]]*\]\s*(=(?!=)|\+=|-=|\|=|&=))'


def rust_fields(src):
    m = re.search(r'struct\s+\w+\s*(<[^{]*>)?\s*\{(.*?)\n\}', src, re.S)
    if not m:
        return []
    return [(a, b.strip()) for a, b in re.findall(r'pub\s+(\w+)\s*:\s*([^\n]+?),?\s*$', m.group(2), re.M)]


def field_edges(tu, r):
    res = tu['res']
    idir = os.path.join(res, 'translated_code_idiomatic', 'structs')
    udir = os.path.join(res, 'translated_code_unidiomatic', 'structs')
    out = []
    if not os.path.isdir(idir):
        return out
    fns = {c: parse_fn(v['file']) for c, v in r['fns'].items()}
    for f in sorted(os.listdir(idir)):
        cname = f[:-3]
        isrc = strip_comments(open(os.path.join(idir, f)).read())
        ifields = rust_fields(isrc)
        conv = {c[0].lower().replace('_', ''): c for c in r['structs'][cname]['conv']}
        rnames = r['structs'][cname]['rust']
        users = [c for c, p in fns.items() if mentions(p['params'] + ' ' + p['ret'] + ' ' + p['body'], rnames)]
        for fld, ty in ifields:
            ck = conv.get(fld.lower().replace('_', ''))
            if not ck:
                continue
            writers, readers = [], []
            for c in users:
                b = fns[c]['body']
                if re.search(r'\.\s*' + fld + r'\b' + WRITE_OPS, b) or re.search(r'(?<![\.\w])' + fld + r'\s*:(?!:)', b):
                    writers.append(c)
                if re.search(r'\.\s*' + fld + r'\b(?!' + WRITE_OPS + ')', b) or re.search(r'\.\s*' + fld + r'\s*(\[|\.(len|is_empty|get|iter|as_ptr|as_slice|first|last))', b):
                    readers.append(c)
            for P in writers:
                for Q in readers:
                    if P != Q:
                        out.append(dict(kind='field', struct=cname, field=fld, rust_type=ty, c_field=ck[0], c_kind=ck[1], c_type=ck[2], producer=P, consumer=Q))
    return out


def main2():
    allr = json.load(open('/tmp/sactor_measure/edges.json'))
    T = {t['name']: t for t in tus()}
    tot = collections.Counter()
    for r in allr:
        fe = field_edges(T[r['tu']], r)
        r['field_edges'] = fe
        pairs = {(e['producer'], e['consumer']) for e in fe}
        tot['field_edges'] += len(fe); tot['field_pairs'] += len(pairs)
        if fe:
            print(f"{r['tu']:40s} field-edges={len(fe):3d} distinct P->Q pairs={len(pairs):3d} fields={sorted({e['struct']+'.'+e['field'] for e in fe})}")
    json.dump(allr, open('/tmp/sactor_measure/edges.json', 'w'), indent=1)
    print(dict(tot))


if __name__ == '__main__' and len(sys.argv) > 1 and sys.argv[1] == 'fields':
    main2()
