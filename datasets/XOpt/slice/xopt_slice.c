/* Verbatim excerpt of c/snprintf.c: getnumsep (number of thousands separators for a digit
 * count), with the configuration of the original build: HAVE_LOCALECONV is not defined, so
 * the localeconv() branch (struct lconv, NUL-terminated separator string) is preprocessed
 * away. Everything else in snprintf.c / xopt.c formats into or parses char strings, takes
 * floating-point values or is variadic (see NOTES.md). */

static int
getnumsep(int digits)
{
	int separators = (digits - ((digits % 3 == 0) ? 1 : 0)) / 3;
#if HAVE_LOCALECONV && HAVE_LCONV_THOUSANDS_SEP
	int strln;
	struct lconv *lc = localeconv();

	/* We support an arbitrary separator length (including zero). */
	if (lc->thousands_sep != NULL) {
		for (strln = 0; lc->thousands_sep[strln] != '\0'; strln++)
			continue;
		separators *= strln;
	}
#endif	/* HAVE_LOCALECONV && HAVE_LCONV_THOUSANDS_SEP */
	return separators;
}
