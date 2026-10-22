#include <stdio.h>
#include <ogg/ogg.h>
/* overflow producers x NULL-ptr consumers */
static void prod(oggpack_buffer*r,unsigned char*d,int k){
  oggpack_readinit(r,d,8);
  switch(k){case 0:oggpack_adv(r,72);break;case 1:oggpack_read(r,32);oggpack_read(r,32);oggpack_read(r,1);break;
  case 2:oggpackB_read(r,32);oggpackB_read(r,32);oggpackB_read(r,1);break;
  case 3:for(int i=0;i<65;i++)oggpack_read1(r);break;case 4:for(int i=0;i<65;i++)oggpackB_read1(r);break;}
}
int main(){const char*n[]={"adv","read","Bread","read1","Bread1"};
 for(int k=0;k<5;k++){unsigned char d[8]={0xAA,0x55,0x0F,0xF0,1,2,3,4}; oggpack_buffer r;
  prod(&r,d,k); int wc=oggpack_writecheck(&r);
  prod(&r,d,k); oggpack_reset(&r); long rb=oggpack_bits(&r), rl=oggpack_look(&r,8);
  d[0]=0xAA; prod(&r,d,k); oggpack_writetrunc(&r,12); long tb=oggpack_bits(&r);
  prod(&r,d,k); oggpackB_writetrunc(&r,12); long tbB=oggpackB_bits(&r);
  printf("%s: writecheck=%d reset->bits=%ld look8=%ld writetrunc12->bits=%ld Bwritetrunc12->bits=%ld\n",n[k],wc,rb,rl,tb,tbB);}
}
