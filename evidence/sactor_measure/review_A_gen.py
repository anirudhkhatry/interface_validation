#!/usr/bin/env python3
# Generates review_A.tsv for group A (crust/Linear-Algebra-C, crust/carrays).
import re
F='translated_code_idiomatic/functions/'
hdr="tu edge_kind producer consumer struct.field_or_value C_fact rust_producer_encoding(file:line) rust_consumer_decoding(file:line) class convention_kind evidence".split()
rows=[]
def add(*a): rows.append(a)
LA='crust/Linear-Algebra-C'
# ---- producer encodings (Linear-Algebra-C)
PM={ # matrix.data producers
 'newMatrix':'E1 flat row-major Vec len=rows*cols via nullMatrix (newMatrix.rs:3,7; nullMatrix.rs:3)',
 'zeroMatrix':'E1 via nullMatrix+fillMatrix (zeroMatrix.rs:2-3; nullMatrix.rs:3)',
 'nullMatrix':'E1 vec![0.0;rows*cols], dims fields set (nullMatrix.rs:3-4)',
 'multiplyMatrices':'E1 via nullMatrix (multiplyMatrices.rs:5,12)',
 'powMatrix':'E1 via nullMatrix (powMatrix.rs:3,7)',
 'scaleMatrix':'E1 via nullMatrix (scaleMatrix.rs:3,7)',
 'subMatrix':'E1 via nullMatrix(rows-1,cols-1) (subMatrix.rs:3,8)',
 'fillMatrix':'E1 in-place write, len unchanged (fillMatrix.rs:5)',
 'setColVector':'E1 in-place write m.data[i*cols+j] (setColVector.rs:4)',
 'deleteMatrix':'E2 data.clear() on owned Option<Matrix>, object dropped (deleteMatrix.rs:3)',
}
PV={
 'newVector':'E1 Vec len=cols via null_vector (newVector.rs:3-5; nullVector.rs:3)',
 'nullVector':'E1 vec![0.0;cols] (nullVector.rs:3-4)',
 'addVectors':'E1 via null_vector (addVectors.rs:5,7)',
 'powVector':'E1 via null_vector (powVector.rs:5,7)',
 'scaleVector':'E1 via null_vector (scaleVector.rs:3,5)',
 'flattenMatrix':'E1 push rows*cols values, cols=rows*cols (flattenMatrix.rs:5-15)',
 'fillVector':'E1 in-place (fillVector.rs:4)',
 'setVectorElement':'E1 in-place (setVectorElement.rs:3)',
 'deleteVector':'E2 data.clear() on owned Box<Vector>, dropped (deleteVector.rs:3)',
}
CM={ # consumer decodings for matrix.data
 'assertMatrix':'D1 NULL<=>data.is_empty() via assert! (assertMatrix.rs:2)',
 'fillMatrix':'D1+D2 index i*cols+j over rows/cols fields (fillMatrix.rs:2,5)',
 'flattenMatrix':'D1+D2 (flattenMatrix.rs:2,8)',
 'getMatrixElement':'D1+D2 (getMatrixElement.rs:2,7)',
 'hasZeroCol':'D1+D2 (hasZeroCol.rs:2,6)',
 'hasZeroRow':'D1+D2 (hasZeroRow.rs:2,6)',
 'isMatrixEqual':'D1+D2 (isMatrixEqual.rs:2,12-14)',
 'isZeroMatrix':'D1+D2 (isZeroMatrix.rs:2,7)',
 'multiplyMatrices':'D1+D2 (multiplyMatrices.rs:2-3,10)',
 'powMatrix':'D1+D2 (powMatrix.rs:2,7)',
 'printMatrix':'D1+D2 (printMatrix.rs:2,8)',
 'scaleMatrix':'D1+D2 (scaleMatrix.rs:2,7)',
 'setColVector':'D1+D2 (setColVector.rs:2,4)',
 'subMatrix':'D1+D2 (subMatrix.rs:2,8)',
}
CV={
 'assertVector':'D1 NULL<=>data.is_empty() (assertVector.rs:2)',
 'addVectors':'D1+D2 index 0..cols (addVectors.rs:2-3,7)',
 'dotProduct':'D1+D4 zip().take(cols) (dotProduct.rs:2-7)',
 'fillVector':'D1+D2 (fillVector.rs:2,4)',
 'getVectorElement':'D1+D2 (getVectorElement.rs:2-3)',
 'isVectorEqual':'D1+D2 (isVectorEqual.rs:2,10-11)',
 'powVector':'D1+D2 (powVector.rs:2,7)',
 'printVector':'D1+D3 iterates data.iter() i.e. Vec::len not cols (printVector.rs:2-3)',
 'scaleVector':'D1+D2 (scaleVector.rs:2,5)',
 'setColVector':'D1+D2 0..v.cols (setColVector.rs:2-4)',
 'setVectorElement':'D1+D2 (setVectorElement.rs:2-3)',
 'vectorDistance':'D1+D2 (vectorDistance.rs:2-7)',
 'vectorMagnitude':'D1+D3 data.iter() i.e. Vec::len not cols (vectorMagnitude.rs:2,5)',
}
EXEC_LA='diff_Linear-Algebra-C_compose: C and Rust outputs identical for newMatrix->flatten->getVectorElement/vectorSize/vectorMagnitude, subMatrix/scaleMatrix/multiplyMatrices->getMatrixElement, zeroMatrix->isZeroMatrix, newVector->setColVector->getMatrixElement, dot/dist'
txt=open('edges_crust_Linear-Algebra-C.txt').read()
sec=lambda name: txt.split('## '+name)[1].split('\n## ')[0].strip().splitlines()[1:]
FACT_M='matrix* (NULL only on assert/exit; data=malloc(rows*cols) row-major; NULL data only after deleteMatrix free)'
for ln in sec('direct edges'):
    p,_,q=ln.split()[:3]
    if q in ('assert','printCallStack'):
        add(LA,'direct',p,q,'bool condition','C assert(int) prints+exit(1) on false','bool arg','assert.rs:2-5 same print+exit(1)','not-applicable','none','pure scalar condition')
    elif q in ('assertMatrix','assertVector'):
        add(LA,'direct',p,q,('matrix' if q=='assertMatrix' else 'vector')+'.data','C: assert(m!=NULL && m->data!=NULL); data==NULL only after delete','arg is &Matrix/&Vector built by nullMatrix/null_vector (non-empty since rows,cols>0)', CM.get('assertMatrix') if q=='assertMatrix' else CV['assertVector'],'consistent','null/sentinel','empty Vec never produced for live objects (nullMatrix.rs:2-3 asserts dims>0); assertMatrix uses assert! (panic,101) instead of custom assert (exit 1) -> intra-function only')
    elif q in ('nullMatrix','nullVector'):
        add(LA,'direct',q,p,('matrix' if q=='nullMatrix' else 'vector')+'.data','C nullMatrix/nullVector returns malloc (uninitialised) data len rows*cols/cols; never NULL in practice', (PM if q=='nullMatrix' else PV)[q], p+'.rs indexes result by dims (D2)' + (' / uses ? on Option (always Some, nullVector.rs:4)' if q=='nullVector' else ''),'consistent','length/count','failure encoded identically (assert->exit) in both; Rust zero-inits vs C uninit (not observable in valid programs)')
    elif q=='fillMatrix':
        add(LA,'direct',p,q,'matrix.data','zeroMatrix passes &m from nullMatrix',PM['nullMatrix'],CM['fillMatrix'],'consistent','length/count','verified in code; executed zeroMatrix->isZeroMatrix identical')
    else:
        add(LA,'direct',p,q,'?','?','?','?','not-applicable','none','unhandled')
for ln in sec('testflow edges'):
    p,_,q=ln.split()[:3]
    if q=='assert':
        add(LA,'testflow',p,q,'value in condition','test asserts on derived scalar','-','assert.rs','not-applicable','none','scalar condition'); continue
    if q=='roundn':
        add(LA,'testflow',p,q,'double','scalar result of vector fn rounded','-','roundn.rs:2-4','not-applicable','none','pure scalar'); continue
    if q in ('deleteMatrix','deleteVector'):
        add(LA,'testflow',p,q,'ownership','C free(data); free(m)','owned value returned', 'deleteMatrix.rs:2-3 / deleteVector.rs:2-3 take ownership and drop','consistent','ownership','release by drop equivalent; no later use'); continue
    isv = p in ('newVector','flattenMatrix') and q not in ('flattenMatrix',)
    P = PV.get(p) if p in PV else PM.get(p)
    Q = (CV if (p in ('newVector','flattenMatrix')) else CM).get(q, CM.get(q) or CV.get(q))
    if p=='newVector' and q=='setColVector': Q=CV['setColVector']
    if q=='vectorMagnitude':
        ev='E1 guarantees data.len()==cols (nullVector.rs:3) so D3 Vec::len == cols; '+EXEC_LA
    else: ev='verified in code; '+EXEC_LA
    add(LA,'testflow',p,q,('vector' if p in ('newVector','flattenMatrix') else 'matrix')+'.data/rows/cols',FACT_M,P,Q,'consistent','length/count',ev)
for ln in sec('field edges'):
    t=ln.split(); p,q,f=t[0],t[2],t[3]
    ism=f.startswith('matrix'); P=(PM if ism else PV); C=(CM if ism else CV)
    if p not in P:
        add(LA,'field',p,q,f,'-','%s does not write %s'%(p,f),'-','not-applicable','none','spurious (producer only reads this struct)'); continue
    if q not in C:
        add(LA,'field',p,q,f,'-',P[p],'%s does not read %s'%(q,f),'not-applicable','none','spurious (consumer only writes this field / reads other struct)'); continue
    if P[p].startswith('E2'):
        add(LA,'field',p,q,f,'C free(data); data=NULL; free(obj): any later read is use-after-free',P[p],C[q],'not-applicable','ownership','no legal C flow; Rust moves object into delete so consumer cannot receive it'); continue
    dec=C[q].split()[0]
    ev={'D1':'E1 never empty for live objs -> D1 is_empty() == C data!=NULL',
        'D1+D2':'E1 len==rows*cols (cols) and dims fields set by same constructor; D2 indexes by dims fields == C',
        'D1+D3':'E1 len==cols invariant (no fn changes cols or len) so Vec::len == C cols',
        'D1+D4':'E1 both vecs len==cols; take(cols) == C loop'}[dec.strip()]
    add(LA,'field',p,q,f,'data ptr (non-NULL, rows*cols / cols doubles, row-major)',P[p],C[q],'consistent','length/count','group (E1,%s): %s'%(dec.strip(),ev))
# ---- carrays
CA='crust/carrays'
ctx=open('edges_crust_carrays.txt').read()
fl=ctx.split('## field edges')[1].strip().splitlines()[1:]
EXEC_CA='diff_carrays_circa S1 (pop->shift->pop, el=4) and S2 (wrapped resize->pop, el=1) identical C vs Rust'
for ln in fl:
    t=ln.split(); p,q,f=t[0],t[2],t[3]
    if p=='circa_dealloc':
        add(CA,'field',p,q,f,'C free(l->b) (b dangling); later use is UAF','circa_dealloc.rs:1-2 consumes Box<CircBuf>, b.clear()','-','not-applicable','ownership','no legal flow; Rust ownership move prevents consumer call'); continue
    if f.endswith('.n'):
        add(CA,'field',p,q,f,'n = element count (n<=size); pop/shift decrement after assert(n>0)',
            {'circa_pop':'circa_pop.rs:6 l.n-=1 (start advanced &mask, :5)','circa_shift':'circa_shift.rs:3 l.n-=1'}[p],
            {'circa_resize':'circa_resize.rs:4-6 start+n>size wrap test, nbeg=(start+n)&mask','circa_shift':'circa_shift.rs:2-3 assert n>0, idx el*((start+n)&mask)','circa_pop':'circa_pop.rs:2 n==0 -> None'}[q],
            'consistent','length/count','elements (not bytes) on both sides, same as C; '+EXEC_CA); continue
    # b
    add(CA,'field',p,q,f,'b = malloc(size*el) bytes; elements addressed b+el*pos',
        {'circa_pop':'circa_pop.rs:6 (b not resized; returns slice el*old..+el)','circa_resize':'circa_resize.rs:3 b.resize(new_size*el) i.e. byte length size*el'}[p],
        {'circa_resize':'circa_resize.rs:3-15 byte offsets l.size*l.el','circa_shift':'circa_shift.rs:2-4 &b[el*pos..+el]','circa_pop':'circa_pop.rs:7-9 b.get_mut(el*old..+el)'}[q],
        'consistent','length/count','Rust-Rust: b.len()==size*el on both sides; '+EXEC_CA+'. NOTE harness/spec mismatch: specs/structs/CircBuf.json len_from "size" and test_harness/structs/CircBuf.rs copies only c.size BYTES (from_raw_parts(c.b as *const u8, c.size)) -> for el>1 Rust sees truncated b; C<->Rust boundary only')
with open('review_A.tsv','w') as o:
    o.write('\t'.join(hdr)+'\n')
    for r in rows: o.write('\t'.join(r)+'\n')
from collections import Counter
print(Counter((r[0],r[1],r[8]) for r in rows))
