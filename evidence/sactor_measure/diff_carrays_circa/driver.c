#include <stdio.h>
#include <stdint.h>
#include "circ_array.h"
static void setb(CircBuf*l,const unsigned char*v){memcpy(l->b,v,l->size*l->el);}
static void dump(const char*t,CircBuf*l){printf("%s start=%zu n=%zu size=%zu b=",t,l->start,l->n,l->size);for(size_t i=0;i<l->size*l->el;i++)printf("%d,",((unsigned char*)l->b)[i]);printf("\n");}
int main(int argc,char**argv){
  int sc=atoi(argv[1]);
  if(sc==1){ /* pop -> shift -> pop, el=4, size=4, no wrap */
    CircBuf l={.el=4}; l.size=4;l.mask=3;l.start=0;l.n=3;l.b=malloc(16);
    unsigned char v[16];for(int i=0;i<16;i++)v[i]=i;setb(&l,v);
    unsigned char*p=circa_pop(&l);printf("pop->%d ",p[0]);
    p=circa_shift(&l);printf("shift->%d ",p[0]);
    p=circa_pop(&l);printf("pop->%d n=%zu start=%zu\n",p[0],l.n,l.start);
  } else { /* wrapped buffer, resize -> pop x n */
    size_t el=sc==2?1:(sc==3?1:2), start=sc==3?3:2;
    CircBuf l={.el=el}; l.size=4;l.mask=3;l.start=start;l.n=4;l.b=malloc(4*el);
    unsigned char v[8];for(int i=0;i<8;i++)v[i]=10+i;setb(&l,v);
    circa_resize(&l,8);
    printf("after resize: start=%zu n=%zu size=%zu ; pops:",l.start,l.n,l.size);
    while(l.n){unsigned char*p=circa_pop(&l);printf(" %d",p[0]);} printf("\n");
  }
  return 0;
}
