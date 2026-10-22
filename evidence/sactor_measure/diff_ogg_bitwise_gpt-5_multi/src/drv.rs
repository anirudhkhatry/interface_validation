// Driver for GPT-5 idiomatic bitwise.c. GPT-5 has no oggpack_write; S8 emulates write(0xAB,8)
// by poking buffer[0] and setting endbyte=1 (the C post-state).
use super::*;
use std::panic::{catch_unwind, AssertUnwindSafe};
fn t<F: FnOnce()->String>(name:&str, f:F){ match catch_unwind(AssertUnwindSafe(f)) { Ok(s)=>println!("{} {}",name,s), Err(_)=>println!("{} PANIC",name) } }
fn empty() -> OggPackBuffer<'static> { OggPackBuffer{endbyte:0,endbit:0,buffer:&mut [],ptr:0,storage:0} }
pub fn run(){
  std::panic::set_hook(Box::new(|_|{})); overflow();
  t("S1 adv_overflow:", ||{ let mut z8=[0u8;8]; let mut r=oggpack_readinit(&mut z8); oggpack_adv(&mut r,72); format!("endbyte={} endbit={} ptr={} writecheck={}",r.endbyte,r.endbit,r.ptr,oggpack_writecheck(&r)) });
  t("S1b read_overflow:", ||{ let mut z8=[0u8;8]; let mut r=oggpack_readinit(&mut z8); oggpack_read(&mut r,32); oggpack_read(&mut r,32); let v=oggpack_read(&mut r,1); format!("ret={} writecheck={}",v,oggpack_writecheck(&r)) });
  t("S2 overflow->reset:", ||{ let mut d8=[0xAAu8,0x55,0x0F,0xF0,1,2,3,4]; let mut r=oggpack_readinit(&mut d8); oggpack_adv(&mut r,72); oggpack_reset(&mut r); format!("bits={} look8={}",oggpack_bits(&r),oggpack_look(&r,8)) });
  t("S3 writeclear->writetrunc(12):", ||{ let mut o=empty(); oggpack_writeinit(&mut o); oggpack_writeclear(&mut o); oggpack_writetrunc(&mut o,12); format!("bits={} bytes={} writecheck={}",oggpack_bits(&o),oggpack_bytes(&o),oggpack_writecheck(&o)) });
  t("S3B:", ||{ let mut o=empty(); oggpackB_writeinit(&mut o); oggpackB_writeclear(&mut o); oggpackB_writetrunc(&mut o,12); format!("bits={} bytes={}",oggpackB_bits(&o),oggpackB_bytes(&o)) });
  t("S4 adv1x8->", ||{ let mut d8=[0xAAu8,0x55,0x0F,0xF0,1,2,3,4]; let mut r=oggpack_readinit(&mut d8); for _ in 0..8 {oggpack_adv1(&mut r);} format!("look8=0x{:x} Blook8=0x{:x}",oggpack_look(&r,8),oggpackB_look(&r,8)) });
  t("S6 adv(32)end->writetrunc(0):", ||{ let mut d4=[1u8,2,3,4]; let mut r=oggpack_readinit(&mut d4); oggpack_adv(&mut r,32); oggpack_writetrunc(&mut r,0); format!("bits={}",oggpack_bits(&r)) });
  t("S8 unsliced:", ||{ let mut o=empty(); oggpack_writeinit(&mut o); o.buffer[0]=0xAB; o.endbyte=1; o.ptr=1;
      let n=oggpack_bytes(&o); let b=oggpack_get_buffer(&mut o); let bl=b.len(); let mut r=oggpack_readinit(b);
      let a=oggpack_read(&mut r,8); let c=oggpack_read(&mut r,8); format!("bytes={} get_buffer.len={} read8=0x{:x} read8_again={}",n,bl,a,c) });
  t("S8 sliced[..bytes]:", ||{ let mut o=empty(); oggpack_writeinit(&mut o); o.buffer[0]=0xAB; o.endbyte=1; o.ptr=1;
      let n=oggpack_bytes(&o); let b=oggpack_get_buffer(&mut o); let mut r=oggpack_readinit(&mut b[..n]);
      let a=oggpack_read(&mut r,8); let c=oggpack_read(&mut r,8); format!("read8=0x{:x} read8_again={}",a,c) });
  t("S9 read24_on_2bytes:", ||{ let mut d2=[1u8,2]; let mut r=oggpack_readinit(&mut d2); format!("{}",oggpack_read(&mut r,24)) });
  t("S9B Bread24_on_2bytes:", ||{ let mut d2=[1u8,2]; let mut r=oggpackB_readinit(&mut d2); format!("{}",oggpackB_read(&mut r,24)) });
  t("S10 writeclear->look1:", ||{ let mut o=empty(); oggpack_writeinit(&mut o); oggpack_writeclear(&mut o); format!("{}",oggpack_look(&o,1)) });
  t("S10B writeclear->Blook1:", ||{ let mut o=empty(); oggpack_writeinit(&mut o); oggpack_writeclear(&mut o); format!("{}",oggpackB_look(&o,1)) });
  t("S11 overflow->", ||{ let mut z8=[0u8;8]; let mut r=oggpack_readinit(&mut z8); oggpack_adv(&mut r,72); format!("Blook0={} look0={}",oggpackB_look(&r,0),oggpack_look(&r,0)) });
  t("S12 readpastend:", ||{ let mut z8=[0u8;8]; let mut r=oggpack_readinit(&mut z8); let mut bad=0; for _ in 0..64 { if oggpack_read(&mut r,1)!=0 {bad=1;} } format!("bad={} look1={} read1={}",bad,oggpack_look(&r,1),oggpack_read(&mut r,1)) });
}

fn prod(d:&mut [u8], k:usize) -> OggPackBuffer<'_> { let mut r=oggpack_readinit(d);
  match k {0=>{oggpack_adv(&mut r,72);},1=>{oggpack_read(&mut r,32);oggpack_read(&mut r,32);oggpack_read(&mut r,1);},
   2=>{oggpackB_read(&mut r,32);oggpackB_read(&mut r,32);oggpackB_read(&mut r,1);},
   3=>{for _ in 0..65 {oggpack_read1(&mut r);}},_=>{for _ in 0..65 {oggpackB_read1(&mut r);}}} r }
pub fn overflow(){ let n=["adv","read","Bread","read1","Bread1"];
  for k in 0..5 { let d0=[0xAAu8,0x55,0x0F,0xF0,1,2,3,4];
   let mut d=d0; let r=prod(&mut d,k); let wc=oggpack_writecheck(&r);
   let mut d=d0; let mut r=prod(&mut d,k); oggpack_reset(&mut r); let rb=oggpack_bits(&r); let rl=oggpack_look(&r,8);
   let mut d=d0; let mut r=prod(&mut d,k); oggpack_writetrunc(&mut r,12); let tb=oggpack_bits(&r);
   let mut d=d0; let mut r=prod(&mut d,k); oggpackB_writetrunc(&mut r,12); let tbb=oggpackB_bits(&r);
   println!("{}: writecheck={} reset->bits={} look8={} writetrunc12->bits={} Bwritetrunc12->bits={}",n[k],wc,rb,rl,tb,tbb); } }
