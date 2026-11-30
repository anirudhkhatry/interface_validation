/* Verbatim excerpts of c/card.h and c/card.c: the card enums and representation
 * (struct card_impl: one byte, 3 suit bits and 5 rank bits), write_card, the getters,
 * create_card and the two hand sorters. Only //@ requires are added.
 * Excluded: see NOTES.md. */
#include <stdint.h>
#include <stdlib.h>

enum card_suit_rank
  {
    SPADE_ACE, SPADE_2, SPADE_3, SPADE_4, SPADE_5, SPADE_6, SPADE_7, SPADE_8,
    SPADE_9, SPADE_10, SPADE_J, SPADE_Q, SPADE_K,

    HEART_ACE, HEART_2, HEART_3, HEART_4, HEART_5, HEART_6, HEART_7, HEART_8,
    HEART_9, HEART_10, HEART_J, HEART_Q, HEART_K,

    DIAMOND_ACE, DIAMOND_2, DIAMOND_3, DIAMOND_4, DIAMOND_5, DIAMOND_6,
    DIAMOND_7, DIAMOND_8, DIAMOND_9, DIAMOND_10, DIAMOND_J, DIAMOND_Q, DIAMOND_K,

    CLUB_ACE, CLUB_2, CLUB_3, CLUB_4, CLUB_5, CLUB_6, CLUB_7, CLUB_8, CLUB_9,
    CLUB_10, CLUB_J, CLUB_Q, CLUB_K,

    CARD_COUNT,

    INVALID_CARD,
  };

/**
 * The rank of a card. It is guaranteed that the place of the existing enum
 * values will never change.
 */
enum card_rank
  {
    ACE, R2, R3, R4, R5, R6, R7, R8, R9, R10, J, Q, K,

    RANK_COUNT,

    INVALID_RANK,
  };

/**
 * The suit of a card. It is guaranteed that the place of the existing enum
 * values will never change.
 */
enum card_suit
  {
    SPADE, HEART, DIAMOND, CLUB,

    SUIT_COUNT,

    INVALID_SUIT,
  };

/** A card having a particular suit and rank. */
typedef struct card_impl card;

enum card_rank
get_card_rank (const card *c);

enum card_suit
get_card_suit (const card *c);

struct card_impl
{
  uint8_t card; /**<
		 * The first 3 bits are for suit while the last 5 bits are for
		 * rank.
		 */
/* The value of the following defines will never change. */
#define INVALID_CARD_BITS (0U)

#define SUIT_BITS (0x7U << 5)
#define SPADE_BITS (1U << 5)
#define HEART_BITS (2U << 5)
#define DIAMOND_BITS (3U << 5)
#define CLUB_BITS (4U << 5)

#define RANK_BITS (0x1FU)
#define ACE_BITS (1U)
#define R2_BITS (2U)
#define R3_BITS (3U)
#define R4_BITS (4U)
#define R5_BITS (5U)
#define R6_BITS (6U)
#define R7_BITS (7U)
#define R8_BITS (8U)
#define R9_BITS (9U)
#define R10_BITS (10U)
#define J_BITS (11U)
#define Q_BITS (12U)
#define K_BITS (13U)
};


static void
write_card (enum card_suit_rank csr, card *c)
{
  c->card = INVALID_CARD_BITS;

  if (csr >= SPADE_ACE && csr <= SPADE_K)
    {
      c->card |= SPADE_BITS;
    }
  else if (csr >= HEART_ACE && csr <= HEART_K)
    {
      c->card |= HEART_BITS;
    }
  else if (csr >= DIAMOND_ACE && csr <= DIAMOND_K)
    {
      c->card |= DIAMOND_BITS;
    }
  else if (csr >= CLUB_ACE && csr <= CLUB_K)
    {
      c->card |= CLUB_BITS;
    }

  switch (csr)
    {
    case SPADE_ACE:
    case HEART_ACE:
    case DIAMOND_ACE:
    case CLUB_ACE:
      c->card |= ACE_BITS;
      break;
    case SPADE_2:
    case HEART_2:
    case DIAMOND_2:
    case CLUB_2:
      c->card |= R2_BITS;
      break;
    case SPADE_3:
    case HEART_3:
    case DIAMOND_3:
    case CLUB_3:
      c->card |= R3_BITS;
      break;
    case SPADE_4:
    case HEART_4:
    case DIAMOND_4:
    case CLUB_4:
      c->card |= R4_BITS;
      break;
    case SPADE_5:
    case HEART_5:
    case DIAMOND_5:
    case CLUB_5:
      c->card |= R5_BITS;
      break;
    case SPADE_6:
    case HEART_6:
    case DIAMOND_6:
    case CLUB_6:
      c->card |= R6_BITS;
      break;
    case SPADE_7:
    case HEART_7:
    case DIAMOND_7:
    case CLUB_7:
      c->card |= R7_BITS;
      break;
    case SPADE_8:
    case HEART_8:
    case DIAMOND_8:
    case CLUB_8:
      c->card |= R8_BITS;
      break;
    case SPADE_9:
    case HEART_9:
    case DIAMOND_9:
    case CLUB_9:
      c->card |= R9_BITS;
      break;
    case SPADE_10:
    case HEART_10:
    case DIAMOND_10:
    case CLUB_10:
      c->card |= R10_BITS;
      break;
    case SPADE_J:
    case HEART_J:
    case DIAMOND_J:
    case CLUB_J:
      c->card |= J_BITS;
      break;
    case SPADE_Q:
    case HEART_Q:
    case DIAMOND_Q:
    case CLUB_Q:
      c->card |= Q_BITS;
      break;
    case SPADE_K:
    case HEART_K:
    case DIAMOND_K:
    case CLUB_K:
      c->card |= K_BITS;
      break;
    }
}

enum card_suit_rank
get_card_suit_rank (const card *c)
{
  enum card_suit_rank csr;
  enum card_suit cs = get_card_suit (c);
  enum card_rank cr = get_card_rank (c);

  if (cs == INVALID_SUIT || cr == INVALID_RANK)
    {
      return INVALID_CARD;
    }

  switch (cs)
    {
    case SPADE:
      csr = SPADE_ACE;
      break;
    case HEART:
      csr = HEART_ACE;
      break;
    case DIAMOND:
      csr = DIAMOND_ACE;
      break;
    case CLUB:
      csr = CLUB_ACE;
      break;
    }

  return csr + cr;
}

enum card_rank
get_card_rank (const card *c)
{
  uint8_t r = (c->card & RANK_BITS);

  if (r < ACE_BITS || r > K_BITS)
    {
      return INVALID_RANK;
    }

  return r - 1;
}

enum card_suit
get_card_suit (const card *c)
{
  uint8_t s = c->card & SUIT_BITS;

  if (s < SPADE_BITS || s > CLUB_BITS)
    {
      return INVALID_SUIT;
    }

  return (s >> 5) - 1;
}

const card *
create_card (enum card_suit_rank csr)
{
  card *c;

  c = malloc (sizeof (*c));

  if (c == NULL)
    {
      return NULL;
    }

  write_card (csr, c);

  if (c->card == INVALID_CARD_BITS)
    {
      free (c);
      return NULL;
    }

  return c;
}

int
sort_card_after (const card *before, const card *new, const card *after)
{
  if (after == NULL)
    {
      return 1;
    }

  return 0;
}

int
sort_card_by_rank (const card *before, const card *new, const card *after)
{
  enum card_rank r = get_card_rank (new);

  if (after == NULL
      || ((before == NULL || r > get_card_rank (before))
	  && r <= get_card_rank (after)))
    {
      return 1;
    }

  return 0;
}

