/* Verbatim excerpt of c/lex.c (starts_operator, ttype_one_char) and the TokenType enum of
 * c/token.h. Excluded: everything reading the Lexer's FILE*, NUL-terminated string functions
 * (in_string, valid_operator_sequence, ttype_many_chars, ttype_from_string), string tables
 * (ttype_name), is_valid_numeric_or_id_char (isalnum). No annotations added. */
typedef enum {
    TT_LITERAL,    // a quote, integer, floating-point thing, etc.
    TT_IDENTIFIER, // an identifier, including user-defined types!
    TT_OPAREN,     // (
    TT_CPAREN,     // )
    TT_OBRACE,     // {
    TT_CBRACE,     // }
    TT_OBRACKET,   // [
    TT_CBRACKET,   // ]
    TT_SEMI,       // ;
    TT_NO_TOKEN,   // Not a token
    TT_EOF,     // End-of-file, so we can lex until we hit the end of the file
    TT_NEWLINE, // Newline, used in preprocessing
    TT_POUND,      // # for preprocessing

    TT_PERIOD,           // .
    TT_COMMA,            // ,
    TT_QMARK,            // ?
    TT_MINUS,            // -
    TT_PLUS,             // +
    TT_STAR,             // *
    TT_SLASH,            // /
    TT_ASSIGN,           // =
    TT_COLON,            // :
    TT_MOD,              // %
    TT_BAND,             // &
    TT_LAND,             // &&
    TT_BOR,              // |
    TT_LOR,              // ||
    TT_DEC,              // -=
    TT_INC,              // +=
    TT_PLUSPLUS,         // ++
    TT_MINUSMINUS,       // --
    TT_DIVEQ,            // /=
    TT_MULEQ,            // *=
    TT_MODEQ,            // %=
    TT_BANDEQ,           // &=
    TT_BOREQ,            // |=
    TT_LANDEQ,           // &&=
    TT_LOREQ,            // ||=
    TT_GREATER,          // >
    TT_LESS,             // <
    TT_LESSEQ,           // <=
    TT_GREATEREQ,        // >=
    TT_LEFTSHIFT,        // <<
    TT_RIGHTSHIFT,       // >>
    TT_LNOT,             // !
    TT_BNOT,             // ~
    TT_EQUALS,           // ==
    TT_NOTEQ,            // !=
    TT_XOR,              // ^
    TT_XOREQ,            // ^=
    TT_POINT,            // ->
    TT_LEFTSHIFTEQUALS,  // <<=
    TT_RIGHTSHIFTEQUALS, // >>=

    TT_AUTO,     // auto
    TT_BREAK,    // break
    TT_CHAR,     // char
    TT_CONST,    // const
    TT_CASE,     // case
    TT_CONTINUE, // continue
    TT_DOUBLE,   // double
    TT_DO,       // do
    TT_DEFAULT,  // default
    TT_ENUM,     // enum
    TT_ELSE,     // else
    TT_EXTERN,   // extern
    TT_FLOAT,    // float
    TT_FOR,      // for
    TT_GOTO,     // goto
    TT_IF,       // if
    TT_INT,      // int
    TT_LONG,     // long
    TT_RETURN,   // return
    TT_REGISTER, // register
    TT_STATIC,   // static
    TT_SWITCH,   // switch
    TT_SHORT,    // short
    TT_SIGNED,   // signed
    TT_STRUCT,   // struct
    TT_SIZEOF,   // sizeof
    TT_TYPEDEF,  // typedef
    TT_UNSIGNED, // unsigned
    TT_UNION,    // union
    TT_VOID,     // void
    TT_VOLATILE, // volitile
    TT_WHILE,    // while
} TokenType;

int starts_operator(char c) {
    switch (c) {
    case '-': case '+': case '*': case '/': case '=': case ':': case '%':
    case '&': case '|': case '<': case '>': case '!': case '~': case '^':
        return 1;
    default:
        return 0;
    }
}

// This is a function for parsing single char tokens
// Now handles all cases of single char tokens
TokenType ttype_one_char(char c) {
    switch (c) {
    case '(':
        return TT_OPAREN; // (
    case ')':
        return TT_CPAREN; // )
    case '{':
        return TT_OBRACE; // {
    case '}':
        return TT_CBRACE; // }
    case '[':
        return TT_OBRACKET; // [
    case ']':
        return TT_CBRACKET; // ]
    case ';':
        return TT_SEMI; // ;
    case '.':
        return TT_PERIOD; // .
    case ',':
        return TT_COMMA; // ,
    case '-':
        return TT_MINUS; // -
    case '+':
        return TT_PLUS; // +
    case '*':
        return TT_STAR; // *
    case '/':
        return TT_SLASH; // /
    case '=':
        return TT_ASSIGN; // =
    case ':':
        return TT_COLON; // :
    case '%':
        return TT_MOD; // %
    case '&':
        return TT_BAND; // &
    case '|':
        return TT_BOR; // |
    case '>':
        return TT_GREATER; // >
    case '<':
        return TT_LESS; // <
    case '!':
        return TT_LNOT; // !
    case '~':
        return TT_BNOT; // ~
    case '^':
        return TT_XOR; // ^
    case '#':
        return TT_POUND;
    case '?':
        return TT_QMARK;
    default:
		if (isdigit(c)) {
			return TT_LITERAL;
		} else {
			return TT_IDENTIFIER;
		}
    }
}
