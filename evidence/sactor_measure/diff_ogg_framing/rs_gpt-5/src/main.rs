#![allow(warnings)]
// GPT-5 idiomatic framing.c (verbatim copy of all struct/global/function files in lib_all.rs)
include!("lib_all.rs");

fn new_os() -> OggStreamState<'static> {
    OggStreamState { body_data: &mut [], lacing_vals: &mut [], granule_vals: &mut [], body_storage: 0, body_fill: 0,
        body_returned: 0, lacing_storage: 0, lacing_fill: 0, lacing_packet: 0, lacing_returned: 0, header: [0; 282],
        header_fill: 0, e_o_s: false, b_o_s: false, serialno: 0, pageno: 0, packetno: 0, granulepos: 0 }
}
fn mkpage(pageno: u32, flags: u8) -> OggPage<'static> {
    let mut h = vec![0u8; 28];
    h[..4].copy_from_slice(b"OggS"); h[5] = flags; h[6] = 7;
    h[18..22].copy_from_slice(&pageno.to_le_bytes()); h[26] = 1; h[27] = 3;
    OggPage { header: Box::leak(h.into_boxed_slice()), body: b"abc" }
}
fn main() {
    // S1
    let mut os = new_os(); ogg_stream_init(&mut os, 0); ogg_stream_clear(&mut os);
    let c = ogg_stream_check(Some(&os)); let e = ogg_stream_eos(Some(&os));
    let r = ogg_stream_reset(&mut os); let rs = ogg_stream_reset_serialno(&mut os, 0);
    let og = mkpage(0, 0x02);
    print!("S1 check={} eos={} reset={} reset_serialno={} pagein={}", c, e, r, rs, ogg_stream_pagein(&mut os, &og));
    ogg_stream_clear(&mut os);
    let op = OggPacket { packet: Box::leak(b"xyz".to_vec().into_boxed_slice()), b_o_s: false, e_o_s: false, granulepos: 0, packetno: 0 };
    println!(" clear->packetin={}", ogg_stream_packetin(&mut os, &op));
    // S2a
    let mut os = new_os(); ogg_stream_init(&mut os, 0); let og = mkpage(5, 0);
    let r = ogg_stream_pagein(&mut os, &og);
    println!("S2a pagein={} lacing_fill={} lacing_packet={} body_fill={} pageno={}", r, os.lacing_fill, os.lacing_packet, os.body_fill, os.pageno);
    // S2b
    let mut os = new_os(); ogg_stream_init(&mut os, 0); ogg_stream_reset(&mut os); let og = mkpage(5, 0);
    let r = ogg_stream_pagein(&mut os, &og);
    println!("S2b pagein={} lacing_fill={} lacing_packet={} body_fill={} pageno={} lacing_vals0={:#x} (packetout not idiomatically translated)", r, os.lacing_fill, os.lacing_packet, os.body_fill, os.pageno, os.lacing_vals[0]);
    // S3
    let mut oy = ogg_sync_init(&mut []);
    ogg_sync_buffer(&mut oy, 10000); ogg_sync_wrote(&mut oy, 100); ogg_sync_clear(Some(&mut oy));
    let isnull = ogg_sync_buffer(&mut oy, 10).is_none();
    print!("S3 buffer_null={} storage={}", isnull as i32, oy.storage);
    let r = ogg_sync_wrote(&mut oy, 5000);
    println!(" wrote5000={} fill={}", r, oy.fill);
    // S4
    let pkt: &'static mut [u8] = Box::leak(b"abc".to_vec().into_boxed_slice());
    let mut op = OggPacket { packet: pkt, b_o_s: false, e_o_s: false, granulepos: 0, packetno: 0 };
    ogg_packet_clear(&mut op);
    let mut os = new_os(); ogg_stream_init(&mut os, 0);
    let r = ogg_stream_packetin(&mut os, &op);
    println!("S4 packetin={} body_fill={} lacing_fill={} lacing_vals0={}", r, os.body_fill, os.lacing_fill, os.lacing_vals[0]);
    // S5
    let mut oy = ogg_sync_init(&mut []);
    let c = ogg_sync_check(&oy); let w = ogg_sync_wrote(&mut oy, 0);
    println!("S5 check={} wrote0={} storage={}", c, w, oy.storage);
}
