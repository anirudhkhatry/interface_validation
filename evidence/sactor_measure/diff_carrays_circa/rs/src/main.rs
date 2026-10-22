#[derive(Clone, Debug)]
pub struct CircBuf {
    pub el: usize,
    pub start: usize,
    pub n: usize,
    pub size: usize,
    pub mask: usize,
    pub b: Vec<u8>,
}
pub fn circa_dealloc(mut l: Box<CircBuf>) {
    l.b.clear();
}
pub fn circa_pop(l: &mut CircBuf) -> Option<&mut [u8]> {
    if l.n == 0 {
        return None;
    }
    let old = l.start;
    l.start = (l.start + 1) & l.mask;
    l.n -= 1;
    let start_index = l.el * old;
    let end_index = start_index + l.el;
    l.b.get_mut(start_index..end_index)
}
pub fn circa_resize(l: &mut CircBuf, new_size: usize) {
    assert!(new_size > l.size && (new_size & (new_size - 1)) == 0);
    l.b.resize(new_size * l.el, 0);
    if l.start + l.n > l.size {
        let nend = l.size - l.start;
        let nbeg = (l.start + l.n) & l.mask;
        if nend < nbeg {
            let (left, right) = l.b.split_at_mut(l.size * l.el);
            right[new_size * l.el - nend * l.el..new_size * l.el]
                .copy_from_slice(&left[l.size * l.el - nend * l.el..]);
        } else {
            let (left, right) = l.b.split_at_mut(l.size * l.el);
            right[..nbeg * l.el].copy_from_slice(&left[..nbeg * l.el]);
        }
    }
    l.size = new_size;
    l.mask = new_size - 1;
}
pub fn circa_shift(l: &mut CircBuf) -> &[u8] {
    assert!(l.n > 0);
    let index = l.el * ((l.start + l.n) & l.mask);
    l.n -= 1;
    &l.b[index..index + l.el]
}
fn main(){
  let sc:u32=std::env::args().nth(1).unwrap().parse().unwrap();
  if sc==1 {
    let mut l=CircBuf{el:4,start:0,n:3,size:4,mask:3,b:(0..16).collect()};
    let a=circa_pop(&mut l).unwrap()[0]; print!("pop->{} ",a);
    let b=circa_shift(&mut l)[0]; print!("shift->{} ",b);
    let c=circa_pop(&mut l).unwrap()[0]; println!("pop->{} n={} start={}",c,l.n,l.start);
  } else {
    let el=if sc==4 {2} else {1}; let start=if sc==3 {3} else {2};
    let mut l=CircBuf{el,start,n:4,size:4,mask:3,b:(10u8..10+4*el as u8).collect()};
    circa_resize(&mut l,8);
    print!("after resize: start={} n={} size={} ; pops:",l.start,l.n,l.size);
    while l.n>0 { let p=circa_pop(&mut l).unwrap()[0]; print!(" {}",p);} println!();
  }
}
