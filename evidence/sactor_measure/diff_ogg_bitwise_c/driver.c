#include <stdio.h>
#include <string.h>
#include <ogg/ogg.h>
int main(void){
  oggpack_buffer o, r;
  unsigned char z8[8]={0};
  unsigned char d8[8]={0xAA,0x55,0x0F,0xF0,1,2,3,4};
  /* S1: adv overflow -> writecheck */
  oggpack_readinit(&r,z8,8); oggpack_adv(&r,72);
  printf("S1 adv_overflow: endbyte=%ld endbit=%d writecheck=%d\n",r.endbyte,r.endbit,oggpack_writecheck(&r));
  oggpack_readinit(&r,z8,8); oggpack_read(&r,32); oggpack_read(&r,32); long v=oggpack_read(&r,1);
  printf("S1b read_overflow: ret=%ld writecheck=%d\n",v,oggpack_writecheck(&r));
  /* S2: read overflow -> reset -> bits, look */
  oggpack_readinit(&r,d8,8); oggpack_adv(&r,72); oggpack_reset(&r);
  printf("S2 overflow->reset: bits=%ld look8=%ld\n",oggpack_bits(&r),oggpack_look(&r,8));
  d8[0]=0xAA;
  /* S3: writeclear -> writetrunc -> bits/bytes */
  oggpack_writeinit(&o); oggpack_writeclear(&o); oggpack_writetrunc(&o,12);
  printf("S3 writeclear->writetrunc(12): bits=%ld bytes=%ld writecheck=%d\n",oggpack_bits(&o),oggpack_bytes(&o),oggpack_writecheck(&o));
  oggpackB_writeinit(&o); oggpackB_writeclear(&o); oggpackB_writetrunc(&o,12);
  printf("S3B: bits=%ld bytes=%ld\n",oggpackB_bits(&o),oggpackB_bytes(&o));
  /* S4: adv1 x8 -> look(8) */
  oggpack_readinit(&r,d8,8); for(int i=0;i<8;i++)oggpack_adv1(&r);
  printf("S4 adv1x8->look8=0x%lx Blook8=0x%lx\n",oggpack_look(&r,8),oggpackB_look(&r,8));
  oggpack_readinit(&r,d8,8); oggpack_adv(&r,4); for(int i=0;i<4;i++)oggpack_adv1(&r);
  printf("S4b adv4,adv1x4->look8=0x%lx\n",oggpack_look(&r,8));
  /* S5: write 24 bits, writetrunc(12) -> get_buffer/bytes */
  oggpack_writeinit(&o); oggpack_write(&o,0xABCD,16); oggpack_write(&o,0x12,8);
  oggpack_writetrunc(&o,12);
  { unsigned char *b=oggpack_get_buffer(&o); long n=oggpack_bytes(&o);
    printf("S5 writetrunc(12): bytes=%ld buffer=",n); for(int i=0;i<n;i++)printf("%02x ",b[i]); printf("\n"); }
  /* S7: writetrunc(8) then writetrunc(16) */
  oggpack_writetrunc(&o,8); oggpack_writetrunc(&o,16);
  printf("S7 trunc8->trunc16: bits=%ld\n",oggpack_bits(&o));
  oggpack_writeclear(&o);
  /* S6: adv to exact end -> writetrunc(0) */
  { unsigned char d4[4]={1,2,3,4}; oggpack_readinit(&r,d4,4); oggpack_adv(&r,32); oggpack_writetrunc(&r,0);
    printf("S6 adv(32)end->writetrunc(0): bits=%ld\n",oggpack_bits(&r)); }
  /* S8: write->get_buffer->bytes->readinit->read past fill */
  oggpack_writeinit(&o); oggpack_write(&o,0xAB,8);
  { unsigned char *b=oggpack_get_buffer(&o); long n=oggpack_bytes(&o); oggpack_readinit(&r,b,n);
    long a=oggpack_read(&r,8); long c=oggpack_read(&r,8); printf("S8 bytes=%ld read8=0x%lx read8_again=%ld\n",n,a,c); }
  oggpack_writeclear(&o);
  /* S9 intra: readinit 2 bytes read(24) */
  { unsigned char d2[2]={1,2}; oggpack_readinit(&r,d2,2); printf("S9 read24_on_2bytes=%ld\n",oggpack_read(&r,24));
    oggpackB_readinit(&r,d2,2); printf("S9B Bread24_on_2bytes=%ld\n",oggpackB_read(&r,24)); }
  /* S10 intra: writeclear -> look(1) */
  oggpack_writeinit(&o); oggpack_writeclear(&o); printf("S10 writeclear->look1=%ld Blook1=%ld\n",oggpack_look(&o,1),oggpackB_look(&o,1));
  /* S11 intra: overflow -> Blook(0), look(0) */
  oggpack_readinit(&r,z8,8); oggpack_adv(&r,72); printf("S11 overflow->Blook0=%ld look0=%ld\n",oggpackB_look(&r,0),oggpack_look(&r,0));
  /* S12 read-past-end test seq */
  oggpack_readinit(&r,z8,8); int bad=0; for(int i=0;i<64;i++) if(oggpack_read(&r,1)!=0) bad=1;
  printf("S12 readpastend: bad=%d look1=%ld read1=%ld\n",bad,oggpack_look(&r,1),oggpack_read(&r,1));
  return 0;
}
