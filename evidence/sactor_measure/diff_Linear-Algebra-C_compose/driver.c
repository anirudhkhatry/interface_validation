#include "linear-algebra.h"
int main(){
  double d[]={1,2,3,4,5,6,7,8,9};
  matrix* m=newMatrix(d,3,3);
  vector* f=flattenMatrix(m);                       /* newMatrix->flattenMatrix->getVectorElement */
  printf("flat[4]=%g size=%d mag=%.6f\n",getVectorElement(f,4),vectorSize(f),vectorMagnitude(f));
  matrix* s=subMatrix(m,1,1);                        /* subMatrix->getMatrixElement */
  printf("sub[1][0]=%g\n",getMatrixElement(s,1,0));
  matrix* sc=scaleMatrix(m,2.0);
  printf("scaled[2][1]=%g eq=%d\n",getMatrixElement(sc,2,1),isMatrixEqual(m,sc));
  matrix* p=multiplyMatrices(m,m);
  printf("prod[0][1]=%g\n",getMatrixElement(p,0,1));
  matrix* z=zeroMatrix(2,2);
  printf("zero=%d\n",isZeroMatrix(z));
  vector* v=newVector(d,3); setColVector(m,0,v); setVectorElement(v,0,9);
  printf("m[2][0]=%g dot=%g dist=%.6f\n",getMatrixElement(m,2,0),dotProduct(v,v), vectorDistance(v,v));
  double e[]={0,1,0,1,1,1}; matrix* nz=newMatrix(e,3,2);
  printf("hasZeroCol(3x2 [0,1;0,1;1,1])=%d hasZeroRow=%d\n",hasZeroCol(nz),hasZeroRow(nz));
  return 0;
}
