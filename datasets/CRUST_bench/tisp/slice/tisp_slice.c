/* Verbatim excerpt of c/tisp.c: frac_reduce, esc_char. Excluded: everything on Val / Rec /
 * Tsp (tagged union with double fields and string pointers, hash records of string keys,
 * the reader state's char *file), string helpers (strchr / strspn on literals), I/O.
 * Only //@ requires annotations are added. */

/* reduce fraction by modifying supplied numerator and denominator */
//@ requires valid(num, 1) && valid(den, 1) && *den != 0 && *num != -2147483648 && *den != -2147483648
static void
frac_reduce(int *num, int *den)
{
	int a = abs(*num), b = abs(*den), c = a % b;
	while (c > 0) {
		a = b;
		b = c;
		c = a % b;
	}
	*num = *num / b;
	*den = *den / b;
}

/* return character for escape */
static char
esc_char(char c)
{
	switch (c) {
	case 'n': return '\n';
	case 'r': return '\r';
	case 't': return '\t';
	case '\n': return ' ';
	case '\\':
	case '"':
	default:  return c;
	}
}
