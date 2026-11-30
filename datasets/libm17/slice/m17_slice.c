/* Verbatim excerpt of c/math.c (Golay encoder and the soft-logic fixed-point helpers) and
 * CRC_M17 + M17_CRC_POLY from c/payload.c. Only //@ requires are added: the documented maxima
 * ("Maximum length is 16") and the array lengths. Excluded: floating point (rrc taps, eucl_norm,
 * slice_symbols, m17.c), the 12-element soft Golay decoder (s_calc_checksum, s_detect_errors,
 * golay24_sdecode: memcpy through uint8_t* casts of uint16_t arrays), LICH, Viterbi (globals),
 * the 368-element interleaver/randomizer (sizes far beyond the bound). */
const uint16_t encode_matrix[12]=
{
    0x8eb, 0x93e, 0xa97, 0xdc6, 0x367, 0x6cd,
    0xd99, 0x3da, 0x7b4, 0xf68, 0x63b, 0xc75
};

const uint16_t M17_CRC_POLY = 0x5935;

uint32_t golay24_encode(const uint16_t data)
{
    uint16_t checksum=0;

    for(uint8_t i=0; i<12; i++)
    {
        if(data&(1<<i))
        {
            checksum ^= encode_matrix[i];
        }
    }

    return ((uint32_t)data<<12) | checksum;
}

//@ requires valid(in, siz)
uint32_t s_popcount(const uint16_t* in, uint8_t siz)
{
	uint32_t tmp=0;

	for(uint8_t i=0; i<siz; i++)
		tmp+=in[i];

	return tmp;
}

uint16_t q_abs_diff(const uint16_t v1, const uint16_t v2)
{
    if(v2 > v1) return v2 - v1;
    return v1 - v2;
}

//@ requires len <= 16 && valid(out, len)
void int_to_soft(uint16_t* out, const uint16_t in, const uint8_t len)
{
	for(uint8_t i=0; i<len; i++)
	{
		(in>>i)&1 ? (out[i]=0xFFFF) : (out[i]=0);
	}
}

//@ requires len <= 16 && valid(in, len)
uint16_t soft_to_int(const uint16_t* in, const uint8_t len)
{
	uint16_t tmp=0;

	for(uint8_t i=0; i<len; i++)
	{
		if(in[i]>0x7FFFU)
			tmp|=(1<<i);
	}

	return tmp;
}

uint16_t add16(const uint16_t a, const uint16_t b)
{
	uint32_t r=(uint32_t)a+b;
	
	return r<=0xFFFFU ? r : 0xFFFFU;
}

uint16_t sub16(const uint16_t a, const uint16_t b)
{	
	if(a>=b)
		return a-b;
	else
		return 0x0000U;
}

uint16_t div16(const uint16_t a, const uint16_t b)
{
	uint32_t aa=(uint32_t)a<<16;
	uint32_t r=aa/b;

	return r<=0xFFFFU ? r : 0xFFFFU;
}

uint16_t mul16(const uint16_t a, const uint16_t b)
{
	return (uint16_t)(((uint32_t)a*b)>>16);
}

uint16_t soft_bit_XOR(const uint16_t a, const uint16_t b)
{
	//a(1-b)+b(1-a)
	//return mul16(div16(0xFFFF-b, 0xFFFF), div16(a, 0xFFFF)) + mul16(div16(b, 0xFFFF), div16(0xFFFF-a, 0xFFFF));
	return add16(mul16(a, sub16(0xFFFF, b)), mul16(b, sub16(0xFFFF, a)));
}

uint16_t soft_bit_NOT(const uint16_t a)
{
	return 0xFFFFU-a;
}

//@ requires valid(out, len) && valid(a, len) && valid(b, len)
void soft_XOR(uint16_t* out, const uint16_t* a, const uint16_t* b, const uint8_t len)
{
	for(uint8_t i=0; i<len; i++)
		out[i]=soft_bit_XOR(a[i], b[i]);
}

//@ requires valid(in, len)
uint16_t CRC_M17(const uint8_t* in, const uint16_t len)
{
	uint32_t crc=0xFFFF; //init val

	for(uint16_t i=0; i<len; i++)
	{
		crc^=in[i]<<8;
		for(uint8_t j=0; j<8; j++)
		{
			crc<<=1;
			if(crc&0x10000)
				crc=(crc^M17_CRC_POLY)&0xFFFF;
		}
	}

	return crc&(0xFFFF);
}
