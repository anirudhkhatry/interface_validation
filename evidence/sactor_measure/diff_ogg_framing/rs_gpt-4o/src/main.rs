#![allow(warnings)]
// GPT-4o idiomatic framing.c (verbatim copy of all struct/global/function files in lib_all.rs)
include!("lib_all.rs");
fn new_os() -> OggStreamState<'static> {
    OggStreamState { body_data: &mut [], body_storage: 0, body_fill: 0, body_returned: 0, lacing_vals: &mut [], granule_vals: &mut [],
        lacing_storage: 0, lacing_fill: 0, lacing_packet: 0, lacing_returned: 0, header: [0; 282], header_fill: 0,
        e_o_s: 0, b_o_s: 0, serialno: 0, pageno: 0, packetno: 0, granulepos: 0 }
}
fn main() {
    // S1 (pagein not idiomatically translated by GPT-4o)
    let mut os = new_os(); ogg_stream_init(Some(&mut os), 0); ogg_stream_clear(Some(&mut os));
    let c = ogg_stream_check(Some(&mut os)); let e = ogg_stream_eos(Some(&mut os));
    let r = ogg_stream_reset(&mut os); let rs = ogg_stream_reset_serialno(&mut os, 0);
    println!("S1 check={} eos={} reset={} reset_serialno={} pagein=n/a", c, e, r, rs);
    // reset -> pageno sentinel
    let mut os = new_os(); ogg_stream_init(Some(&mut os), 0); ogg_stream_reset(&mut os);
    println!("S2 after reset pageno={} (pagein n/a)", os.pageno);
    // S5: sync_init on a state whose data slice is non-empty vs empty (harness NULL)
    let buf: &'static mut [u8] = Box::leak(vec![9u8; 16].into_boxed_slice());
    let mut oy = OggSyncState { data: buf, storage: 16, fill: 4, returned: 0, unsynced: 0, headerbytes: 0, bodybytes: 0 };
    ogg_sync_init(&mut oy);
    println!("S5 (nonempty data) check={} wrote0={} storage={} fill={}", ogg_sync_check(&oy), ogg_sync_wrote(&mut oy, 0), oy.storage, oy.fill);
    let mut oy = OggSyncState { data: &mut [], storage: 0, fill: 0, returned: 0, unsynced: 0, headerbytes: 0, bodybytes: 0 };
    ogg_sync_init(&mut oy);
    println!("S5 (empty data)    check={} wrote0={} storage={}", ogg_sync_check(&oy), ogg_sync_wrote(&mut oy, 0), oy.storage);
    // packet_clear
    let mut op = OggPacket { packet: b"abc", bytes: 3, b_o_s: 0, e_o_s: 0, granulepos: 0, packetno: 0 };
    ogg_packet_clear(&mut op);
    println!("S4 after packet_clear len={} bytes={} (packetin n/a)", op.packet.len(), op.bytes);
}
