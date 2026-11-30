/* Excerpt of c/lzma_packet.{h,c}, c/lzma_state.{h,c}, c/packet_slab.c. Function bodies are
 * verbatim. Type definitions: LZMAPacket, LZMAProperties and struct PacketSlab_struct verbatim;
 * LZMAState is PROJECTED onto the fields the sliced functions touch: `const uint8_t* data`,
 * `size_t data_size` and `LZMAProbabilityModel probs` (2-D arrays such as
 * `Prob low_coder[16][8]`, out of the modelled subset) are removed; the sliced functions never
 * read them. `dists[4]` stays an array field. Only //@ requires annotations are added. */
#include <stdint.h>
#include <stdbool.h>
#include <stddef.h>

#define INVALID 0
#define LITERAL 1
#define MATCH 2
#define SHORT_REP 3
#define LONG_REP 4

typedef struct {
	uint8_t type;
	uint32_t dist;
	uint16_t len;
} LZMAPacket;

typedef struct {
	uint8_t lc;
	uint8_t lp;
	uint8_t pb;
} LZMAProperties;

typedef struct {
	LZMAProperties properties;

	uint8_t ctx_state;

	uint32_t dists[4];
	size_t position;
} LZMAState;

struct PacketSlab_struct {
	size_t data_size;
	LZMAPacket* packets;
};
typedef struct PacketSlab_struct PacketSlab;

/* ---- lzma_packet.c ---- */
bool lzma_packet_cmp(const LZMAPacket* a, const LZMAPacket* b)
{
	return a->type == b->type && a->len == b->len && a->dist == b->dist;
}

LZMAPacket literal_packet()
{
	LZMAPacket packet = {
		.type = LITERAL,
		.dist = 0,
		.len = 1
	};
	return packet;
}

LZMAPacket match_packet(unsigned dist, unsigned len)
{
	LZMAPacket packet = {
		.type = MATCH,
		.dist = dist,
		.len = len
	};
	return packet;
}

LZMAPacket short_rep_packet()
{
	LZMAPacket packet = {
		.type = SHORT_REP,
		.dist = 0,
		.len = 1
	};
	return packet;
}

LZMAPacket long_rep_packet(unsigned dist_index, unsigned len)
{
	LZMAPacket packet = {
		.type = LONG_REP,
		.dist = dist_index,
		.len = len
	};
	return packet;
}

/* ---- lzma_state.c ---- */
void lzma_state_update_ctx_state(LZMAState* lzma_state, unsigned packet_type)
{
	uint8_t ctx_state = lzma_state->ctx_state;
	switch (packet_type) {
		case LITERAL:
			if (ctx_state < 4) {
				ctx_state = 0;
			} else if (ctx_state < 10) {
				ctx_state -= 3;
			} else {
				ctx_state -= 6;
			}
			break;
		case MATCH:
			ctx_state = ctx_state < 7 ? 7 : 10;
			break;
		case SHORT_REP:
			ctx_state = ctx_state < 7 ? 9 : 11;
			break;
		case LONG_REP:
			ctx_state = ctx_state < 7 ? 8 : 11;
			break;
		case INVALID:
		default:
			assert(false);
			break;
	}
	lzma_state->ctx_state = ctx_state;
}

void lzma_state_push_distance(LZMAState* lzma_state, uint32_t dist)
{
	lzma_state->dists[3] = lzma_state->dists[2];
	lzma_state->dists[2] = lzma_state->dists[1];
	lzma_state->dists[1] = lzma_state->dists[0];
	lzma_state->dists[0] = dist;
}

void lzma_state_promote_distance_at(LZMAState* lzma_state, unsigned dist_index)
{
	assert(dist_index < 4);
	uint32_t dist = lzma_state->dists[dist_index];
	if (dist_index > 2) {
		lzma_state->dists[3] = lzma_state->dists[2];
	}
	if (dist_index > 1) {
		lzma_state->dists[2] = lzma_state->dists[1];
	}
	if (dist_index > 0) {
		lzma_state->dists[1] = lzma_state->dists[0];
	}
	lzma_state->dists[0] = dist;
}

/* ---- packet_slab.c ---- */
size_t packet_slab_memory_usage(size_t data_size)
{
	return sizeof(LZMAPacket) * data_size + sizeof(PacketSlab);
}

/* packet_slab_size, packet_slab_count: excluded (Rust PacketSlab { packets: Vec<LZMAPacket> }
 * needs a VecView over a region of structs, which the DSL does not have; see NOTES). */
