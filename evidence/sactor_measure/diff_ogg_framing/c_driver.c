/* C reference for framing.c differential scenarios. Build:
   gcc -O0 -I cinc -I /tmp/sactor-datasets/ogg/ogg/include c_driver.c /tmp/sactor-datasets/ogg/ogg/src/framing.c -o c_driver */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <ogg/ogg.h>

/* page: serial 0, given pageno, one segment of 3 bytes, flags */
static unsigned char H[28], B[3] = {'a', 'b', 'c'};
static void mkpage(ogg_page *og, unsigned pageno, unsigned char flags) {
  memset(H, 0, sizeof H);
  memcpy(H, "OggS", 4); H[4] = 0; H[5] = flags;
  H[6] = 7; /* granulepos 7 */
  H[18] = pageno & 0xff; H[19] = (pageno >> 8) & 0xff; H[20] = (pageno >> 16) & 0xff; H[21] = pageno >> 24;
  H[26] = 1; H[27] = 3;
  og->header = H; og->header_len = 28; og->body = B; og->body_len = 3;
}

int main(void) {
  ogg_stream_state os; ogg_page og; ogg_sync_state oy; ogg_packet op;
  /* S1: init -> clear -> {check, eos, reset, reset_serialno, pagein} */
  ogg_stream_init(&os, 0); ogg_stream_clear(&os);
  printf("S1 check=%d eos=%d reset=%d reset_serialno=%d", ogg_stream_check(&os), ogg_stream_eos(&os),
         ogg_stream_reset(&os), ogg_stream_reset_serialno(&os, 0));
  mkpage(&og, 0, 0x02);
  printf(" pagein=%d", ogg_stream_pagein(&os, &og));
  ogg_stream_clear(&os); memset(&op, 0, sizeof op); op.packet = (unsigned char *)"xyz"; op.bytes = 3;
  printf(" clear->packetin=%d\n", ogg_stream_packetin(&os, &op));
  ogg_stream_clear(&os);

  /* S2a (control): init -> pagein(pageno=5) */
  ogg_stream_init(&os, 0); mkpage(&og, 5, 0);
  int r = ogg_stream_pagein(&os, &og);
  printf("S2a pagein=%d lacing_fill=%ld lacing_packet=%ld body_fill=%ld pageno=%ld", r, os.lacing_fill, os.lacing_packet, os.body_fill, os.pageno);
  printf(" lacing_vals0=0x%x", os.lacing_vals[0]); printf(" packetout=%d\n", ogg_stream_packetout(&os, &op));
  ogg_stream_clear(&os);
  /* S2b: init -> reset -> pagein(pageno=5)  (decoder seek pattern) */
  ogg_stream_init(&os, 0); ogg_stream_reset(&os); mkpage(&og, 5, 0);
  r = ogg_stream_pagein(&os, &og);
  printf("S2b pagein=%d lacing_fill=%ld lacing_packet=%ld body_fill=%ld pageno=%ld", r, os.lacing_fill, os.lacing_packet, os.body_fill, os.pageno);
  printf(" packetout=%d\n", ogg_stream_packetout(&os, &op));
  ogg_stream_clear(&os);

  /* S3: sync init -> buffer(10000) -> wrote(100) -> clear -> buffer(10) -> wrote(5000) */
  ogg_sync_init(&oy); ogg_sync_buffer(&oy, 10000); ogg_sync_wrote(&oy, 100); ogg_sync_clear(&oy);
  char *p = ogg_sync_buffer(&oy, 10);
  printf("S3 buffer_null=%d storage=%d", p == NULL, oy.storage);
  r = ogg_sync_wrote(&oy, 5000);
  printf(" wrote5000=%d fill=%d\n", r, oy.fill);
  ogg_sync_clear(&oy);

  /* S4: packet {abc,3} -> ogg_packet_clear -> packetin */
  memset(&op, 0, sizeof op); op.packet = malloc(3); memcpy(op.packet, "abc", 3); op.bytes = 3;
  ogg_packet_clear(&op);
  ogg_stream_init(&os, 0);
  r = ogg_stream_packetin(&os, &op);
  printf("S4 packetin=%d body_fill=%ld lacing_fill=%ld lacing_vals0=%d\n", r, os.body_fill, os.lacing_fill, os.lacing_vals[0]);
  ogg_stream_clear(&os);

  /* S5: sync_init -> check -> wrote(0) */
  ogg_sync_init(&oy);
  printf("S5 check=%d wrote0=%d storage=%d\n", ogg_sync_check(&oy), ogg_sync_wrote(&oy, 0), oy.storage);
  return 0;
}
