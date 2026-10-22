// Driver for GPT-4o idiomatic bitwise.c. GPT-4o has no readinit/writeinit/write/read,
// so their C post-states are constructed by hand (rinit/winit/after_writes), using the
// convention the Rust consumers assume: buffer = whole storage, ptr = separate Vec holding buffer[endbyte..].
use super::*;
use std::panic::{catch_unwind, AssertUnwindSafe};
fn rinit(d: &[u8]) -> OggpackBuffer { OggpackBuffer{endbyte:0,endbit:0,buffer:Arc::new(Mutex::new(d.to_vec())),ptr:Arc::new(Mutex::new(d.to_vec())),storage:d.len() as i64} }
fn winit() -> OggpackBuffer { rinit(&[0u8;256]) }
fn t<F: FnOnce()->String>(name:&str, f:F){ match catch_unwind(AssertUnwindSafe(f)) { Ok(s)=>println!("{} {}",name,s), Err(_)=>println!("{} PANIC",name) } }
pub fn run(){
  std::panic::set_hook(Box::new(|_|{}));
  let z8=[0u8;8]; let d8=[0xAAu8,0x55,0x0F,0xF0,1,2,3,4];
  t("S1 adv_overflow:", ||{ let mut r=rinit(&z8); oggpack_adv(&mut r,72); format!("endbyte={} endbit={} writecheck={}",r.endbyte,r.endbit,oggpack_writecheck(&r)) });
  t("S3 writeclear->writetrunc(12):", ||{ let mut o=winit(); oggpack_writeclear(&mut o); oggpack_writetrunc(&mut o,12); format!("bits={} bytes={} writecheck={}",oggpack_bits(&o),oggpack_bytes(&o),oggpack_writecheck(&o)) });
  t("S3B:", ||{ let mut o=winit(); oggpackB_writeclear(&mut o); oggpackB_writetrunc(&mut o,12); format!("bits={} bytes={}",oggpackB_bits(&o),oggpackB_bytes(&o)) });
  t("S4 adv1x8->", ||{ let mut r=rinit(&d8); for _ in 0..8 {oggpack_adv1(&mut r);} format!("look8=0x{:x} Blook8=0x{:x}",oggpack_look(&r,8),oggpackB_look(&r,8)) });
  t("S4b adv4,adv1x4->", ||{ let mut r=rinit(&d8); oggpack_adv(&mut r,4); for _ in 0..4 {oggpack_adv1(&mut r);} format!("look8=0x{:x}",oggpack_look(&r,8)) });
  t("S5 writetrunc(12):", ||{ let mut buf=vec![0u8;256]; buf[0]=0xcd; buf[1]=0xab; buf[2]=0x12;
      let mut o=OggpackBuffer{endbyte:3,endbit:0,ptr:Arc::new(Mutex::new(buf[3..].to_vec())),buffer:Arc::new(Mutex::new(buf)),storage:256};
      oggpack_writetrunc(&mut o,12); let n=oggpack_bytes(&o); let b=oggpack_get_buffer(&o); let g=b.lock().unwrap();
      let mut s=format!("bytes={} buffer.len={} buffer=",n,g.len()); for i in 0..(n as usize).min(g.len()) { s+=&format!("{:02x} ",g[i]); } s });
  t("S7 trunc8->trunc16:", ||{ let mut buf=vec![0u8;256]; buf[0]=0xcd; buf[1]=0xab; buf[2]=0x12;
      let mut o=OggpackBuffer{endbyte:3,endbit:0,ptr:Arc::new(Mutex::new(buf[3..].to_vec())),buffer:Arc::new(Mutex::new(buf)),storage:256};
      oggpack_writetrunc(&mut o,12); oggpack_writetrunc(&mut o,8); oggpack_writetrunc(&mut o,16); format!("bits={}",oggpack_bits(&o)) });
  t("S6 adv(32)end->writetrunc(0):", ||{ let mut r=rinit(&[1,2,3,4]); oggpack_adv(&mut r,32); oggpack_writetrunc(&mut r,0); format!("bits={}",oggpack_bits(&r)) });
  t("S10 writeclear->look1:", ||{ let mut o=winit(); oggpack_writeclear(&mut o); format!("look1={}",oggpack_look(&o,1)) });
  t("S10B writeclear->Blook1:", ||{ let mut o=winit(); oggpack_writeclear(&mut o); format!("Blook1={}",oggpackB_look(&o,1)) });
  t("S11 overflow->", ||{ let mut r=rinit(&z8); oggpack_adv(&mut r,72); format!("Blook0={} look0={}",oggpackB_look(&r,0),oggpack_look(&r,0)) });
  t("S12 readpastend(adv1 for read1):", ||{ let mut r=rinit(&z8); for _ in 0..64 {oggpack_adv1(&mut r);} format!("bits={} look1={}",oggpack_bits(&r),oggpack_look(&r,1)) });
}
