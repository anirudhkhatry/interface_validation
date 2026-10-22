import re
R4='/tmp/sactor-datasets/ogg/translation/gpt-4o/bitwise.c/translated_code_idiomatic/functions/'
R5='/tmp/sactor-datasets/ogg/translation/gpt-5/bitwise.c/translated_code_idiomatic/functions/'
rows=[]
def add(tu,kind,p,q,f,cf,pe,qe,cls,ck,ev): rows.append([tu,kind,p,q,f,cf,pe,qe,cls,ck,ev])
def parse(m):
    t=open(f'edges_ogg_{m}_bitwise.c.txt').read(); sec=None; out=[]
    for l in t.splitlines():
        if l.startswith('## '): sec=l; continue
        if 'direct' in (sec or '') and '->' in l: a,b=l.split('->'); out.append(('direct',a.strip(),b.strip(),'-'))
        elif 'testflow' in (sec or '') and '->' in l:
            m2=re.match(r'(\S+) -> (\S+) var=(\S+)',l); out.append(('testflow',m2[1],m2[2],'var='+m2[3]))
        elif 'field' in (sec or '') and '->' in l:
            m2=re.match(r'(\S+) -> (\S+)\s+(\S+)',l); out.append(('field',m2[1],m2[2],m2[3]))
    return out
OVF={'oggpack_adv','oggpack_read','oggpackB_read','oggpack_read1','oggpackB_read1'}
TU4='ogg/gpt-4o/bitwise.c'; TU5='ogg/gpt-5/bitwise.c'
for k,p,q,f in parse('gpt-4o'):
    if k=='direct': add(TU4,k,p,q,'-','B wrapper delegates','delegation '+R4+p+'.rs:2','-','consistent','none','wrapper'); continue
    if k=='testflow': add(TU4,k,p,q,f,'scalar byte count','i64 '+R4+p+'.rs:2',R4+q+'.rs:2','not-applicable','none','scalar compare in test'); continue
    fld=f.split('.')[1]
    if fld=='buffer':
        if 'writetrunc' in p: add(TU4,k,p,q,f,'C writetrunc keeps buffer intact, masks buffer[bytes]','buffer.split_off(bytes) truncates buffer to `bytes` elems, tail moved into ptr Vec '+R4+p+'.rs:7','Arc clone of buffer '+R4+'oggpack_get_buffer.rs:2','mismatch-confirmed','length/count','S5: C bytes=2 buffer=cd 0b; Rust bytes=2 buffer.len=1 (partial byte missing)')
        else: add(TU4,k,p,q,f,'buffer=NULL after writeclear','Vec cleared (empty=NULL) '+R4+p+'.rs:3','returns same Arc '+R4+'oggpack_get_buffer.rs:2','consistent','null/sentinel','verified in code')
        continue
    note='values identical to C (verified in code)'; cls='consistent'
    if p=='oggpack_writeclear' and q=='oggpack_look': note='intra-function divergence in oggpack_look (usize storage-4 underflow) S10: C -1, Rust PANIC'
    if p=='oggpack_adv1': note+='; adv1 skips endbyte++ when endbyte>=storage (intra-function)'
    add(TU4,k,p,q,f,f'{fld} scalar (overflow sentinel endbyte=storage,endbit=1)', R4+p+'.rs', R4+q+'.rs', cls,'index/offset' if fld!='storage' else 'length/count',note)
# added ptr triples for gpt-4o (regex missed Arc<Mutex> ptr writes)
A='field(added)'
for q,ev in [('oggpack_look','S4: C 0x55, Rust 0xaa; S4b C 0x55 Rust 0xaa'),('oggpackB_look','S4: C 0x55, Rust 0xaa')]:
    add(TU4,A,'oggpack_adv1',q,'oggpack_buffer.ptr','ptr advances 1 byte when endbit wraps','ptr Vec NOT drained on byte wrap; writes ptr[endbyte]=0 (absolute index) '+R4+'oggpack_adv1.rs:7-10','ptr[0] = current byte (tail-relative) '+R4+q+'.rs','mismatch-confirmed','index/offset',ev)
add(TU4,A,'oggpack_adv1','oggpack_adv','oggpack_buffer.ptr','ptr position','not drained '+R4+'oggpack_adv1.rs:7-10','drain(..bits/8) relative to stale tail '+R4+'oggpack_adv.rs:14','mismatch-suspected','index/offset','inference: same root as S4')
for p in ['oggpack_adv','oggpack_writetrunc']:
    add(TU4,A,p,'oggpack_adv1','oggpack_buffer.ptr','ptr = buffer+endbyte','tail Vec (ptr[0]=byte endbyte) '+R4+p+'.rs','indexes ptr[endbyte] as absolute '+R4+'oggpack_adv1.rs:9-10','mismatch-suspected','index/offset','inference: zeroes wrong byte of tail; also C adv1 never writes')
add(TU4,A,'oggpack_adv','oggpack_writecheck','oggpack_buffer.ptr','overflow sets ptr=NULL; writecheck -1 iff !ptr||!storage','ptr.clear() '+R4+'oggpack_adv.rs:7','checks storage==0 only '+R4+'oggpack_writecheck.rs:2','mismatch-confirmed','null/sentinel','S1: C -1, Rust 0')
add(TU4,A,'oggpack_adv','oggpack_writetrunc','oggpack_buffer.ptr','ptr non-NULL after adv to exact end','ptr drained to empty Vec (indistinguishable from NULL) '+R4+'oggpack_adv.rs:14-16','!ptr.is_empty() as NULL test '+R4+'oggpack_writetrunc.rs:5','mismatch-confirmed','null/sentinel','S6 adv(32) on 4B then writetrunc(0): C bits=0, Rust bits=32')
add(TU4,A,'oggpack_adv(overflow)','oggpack_writetrunc','oggpack_buffer.ptr','ptr NULL -> no-op','ptr.clear() '+R4+'oggpack_adv.rs:7','!is_empty '+R4+'oggpack_writetrunc.rs:5','consistent','null/sentinel','verified in code')
add(TU4,A,'oggpack_writetrunc','oggpack_writetrunc','oggpack_buffer.buffer/ptr','second trunc to larger bits within storage is legal','buffer truncated by split_off, ptr may be empty '+R4+'oggpack_writetrunc.rs:7','split_off on short buffer / empty ptr as NULL '+R4+'oggpack_writetrunc.rs:5-7','mismatch-confirmed','length/count','S7 trunc12,trunc8,trunc16: C bits=16, Rust bits=8')
add(TU4,A,'oggpack_writetrunc','oggpack_look','oggpack_buffer.ptr','ptr=buffer+bytes','ptr=tail from bytes '+R4+'oggpack_writetrunc.rs:7','ptr[0] '+R4+'oggpack_look.rs:17','consistent','index/offset','verified in code')
add(TU4,A,'oggpack_adv','oggpack_look','oggpack_buffer.ptr','ptr+=bits/8','drain(..bits/8) '+R4+'oggpack_adv.rs:14','ptr[0] '+R4+'oggpack_look.rs:17','consistent','index/offset','verified in code')
add(TU4,A,'oggpack_adv(overflow)','oggpack_look','oggpack_buffer.endbyte/endbit','sentinel endbyte=storage,endbit=1 -> look -1','same values '+R4+'oggpack_adv.rs:8-9','storage check '+R4+'oggpack_look.rs:10-11','consistent','null/sentinel','S11: both -1')
for q in ['oggpack_writetrunc','oggpack_writecheck']:
    add(TU4,A,'oggpack_writeclear',q,'oggpack_buffer.ptr/storage','ptr NULL, storage 0','ptr.clear(), storage=0 '+R4+'oggpack_writeclear.rs:7-8',R4+q+'.rs','consistent','null/sentinel','S3: both bits=0 bytes=0 writecheck=-1')
# ---------- gpt-5
for k,p,q,f in parse('gpt-5'):
    if k=='direct': add(TU5,k,p,q,'-','B wrapper delegates','delegation '+R5+p+'.rs:2','-','consistent','none','wrapper'); continue
    if k=='testflow':
        if p=='oggpack_get_buffer': add(TU5,k,p,q,f,'C readinit(buf,bytes) with bytes=oggpack_bytes (fill)','returns whole allocation slice, len=storage(256) '+R5+'oggpack_get_buffer.rs:2','storage=buf.len(); bytes param dropped '+R5+q+'.rs:2','mismatch-suspected','length/count','S8: C read past fill -> -1; Rust readinit(get_buffer) -> 0; slicing [..bytes] restores -1 (client-dependent)')
        elif q.endswith('readinit'): add(TU5,k,p,q,f,'fill length passed to readinit','usize','param removed; must be expressed by slicing','not-applicable','length/count','see get_buffer->readinit')
        elif p=='oggpack_read': add(TU5,k,p,q,f,'-','-','-','not-applicable','none','spurious (d is compared, not passed)')
        else: add(TU5,k,p,q,f,'scalar','usize','i32/usize','not-applicable','none','scalar arithmetic')
        continue
    fld=f.split('.')[1]; cls='consistent'; ck='index/offset'; ev='verified in code'
    pe=R5+p+'.rs'; qe=R5+q+'.rs'
    if fld in ('ptr','buffer') and q in ('oggpack_writetrunc','oggpackB_writetrunc') and (p in OVF or p=='oggpack_writeclear'):
        cls='mismatch-confirmed'; ck='null/sentinel'
        if p=='oggpack_writeclear': ev='S3: C bits=0 bytes=0; Rust bits=12 bytes=2'; pe+=':2-5 buffer=&mut [], ptr=0'
        else: ev='overflow test: C bits=65 (no-op); Rust bits=12'; pe+=' ptr=storage sentinel'
        qe+=' no NULL check; unconditionally sets ptr/endbyte/endbit'
    elif fld in ('ptr','buffer'):
        if p=='oggpack_writeclear': ck='null/sentinel'
        if q in ('oggpack_read','oggpackB_read') and p in ('oggpack_readinit',): ev='intra-function divergence S9 (short buffer read24 panics)'
        if q=='oggpack_look' and p=='oggpack_writeclear': ev='intra-function divergence S10 (look on empty buffer panics)'
    else:
        ck='length/count' if fld=='storage' else 'index/offset'
        if q=='oggpackB_look' and p in OVF: ev='values same as C; intra-function: B_look(0) ignores sentinel (S11 C -1, Rust 0)'
        if q in ('oggpack_read','oggpackB_read') and p=='oggpack_readinit': ev='intra-function divergence S9'
    add(TU5,k,p,q,f,f'{fld}',pe,qe,cls,ck,ev)
for p in sorted(OVF):
    for q,ev,qe in [('oggpack_writecheck','C -1, Rust 0','tests storage==0||buffer.is_empty(), ignores ptr '+R5+'oggpack_writecheck.rs:2'),
                    ('oggpack_reset','C no-op (bits=65, look8=-1); Rust resets (bits=0, look8=0)','tests buffer.is_empty() '+R5+'oggpack_reset.rs:2')]:
        add(TU5,A,p,q,'oggpack_buffer.ptr','overflow sets ptr=NULL; consumer tests !ptr','ptr=storage sentinel '+R5+p+'.rs',qe,'mismatch-confirmed','null/sentinel','overflow test: '+ev)
for q in ['oggpack_writecheck','oggpack_reset']:
    add(TU5,A,'oggpack_writeclear',q,'oggpack_buffer.buffer','NULL after clear','buffer=&mut [] '+R5+'oggpack_writeclear.rs:2',R5+q+'.rs:2','consistent','null/sentinel','S3 writecheck -1 both')
hdr='tu edge_kind producer consumer struct.field_or_value C_fact rust_producer_encoding(file:line) rust_consumer_decoding(file:line) class convention_kind evidence'.split()
with open('review_C.tsv','w') as fo:
    fo.write('\t'.join(hdr)+'\n')
    for r in rows: fo.write('\t'.join(r)+'\n')
from collections import Counter
c=Counter((r[0],r[1].split('(')[0],r[8]) for r in rows)
for k in sorted(c): print(k,c[k])
