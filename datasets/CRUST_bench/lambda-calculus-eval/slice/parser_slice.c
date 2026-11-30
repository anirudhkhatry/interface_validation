/* Verbatim excerpt of c/parser.c (parse_token, is_variable, is_uppercase) with the tokens_t
 * enum from c/common.h. Excluded: everything reading FILE* streams (peek, next, consume,
 * parse_*), building or printing AstNode trees (tagged unions of malloc'd structs holding
 * char*), the string-keyed hash table, alpha_convert (uses the mutable global `n` and
 * sprintf), and the typechecker/reducer (trees, strings). No annotations are needed. */
#include <stdbool.h>

typedef enum {
  L_PAREN,
  R_PAREN,
  LAMBDA,
  DOT,
  VARIABLE,
  ERROR,
  WHITESPACE,
  NEWLINE,
  EQ,
  QUOTE,
  COLON,
} tokens_t;

bool is_variable(char token);

tokens_t parse_token(char token) {
  if (token == '(') {
    return L_PAREN;
  } else if (token == ')') {
    return R_PAREN;
  } else if (token == '@') {
    return LAMBDA;
  } else if (token == '.') {
    return DOT;
  } else if (is_variable(token)) {
    return VARIABLE;
  } else if (token == ' ') {
    return WHITESPACE;
  } else if (token == '\n') {
    return NEWLINE;
  } else if (token == '=') {
    return EQ;
  } else if (token == '"') {
    return QUOTE;
  } else if (token == ':') {
    return COLON;
  }
  return ERROR;
}

bool is_variable(char token) {
  int cmp = (int)token;
  if (cmp == '_') return true;
  if ((cmp >= 97 && cmp <= 122) || (cmp >= 65 && cmp <= 90)) {
    return true;
  }
  return false;
}

bool is_uppercase(char c) {
  return c >= 'A' && c <= 'Z';
}
