#ifndef LEX_H
#define LEX_H

#include "diag.h"

typedef enum {
    TOK_END,        // end of the line or start of a comment
    TOK_WORD,       // letters, digits, '_' and '.': RUN, T1.GO, .out, 433
    TOK_ARROW,      // ->
    TOK_PUNCT,      // one of : ? | , = ^ [ ] + - *
    TOK_STRING,     // "uart_tx.s", with its quotes
    TOK_CHAR,       // 'A' or '\n', with its quotes (main core); not checked
    TOK_BAD,        // any other character
} TokenKind;

typedef struct {
    TokenKind kind;
    char      punct;
    Span      at;
} Token;

// Reads one source line, with one token of lookahead in `tok`.
typedef struct {
    const Source *src;
    size_t        line, col;
    Token         tok;
} Lexer;

void lex_start(Lexer *lx, const Source *src, size_t line);
void lex_next(Lexer *lx);

// A token for "expected ..., found ...". Valid until the next call.
const char *token_text(const Token *tok);

#endif
