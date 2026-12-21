#include "lex.h"

#include <stdio.h>
#include <string.h>

static bool is_word(char c)
{
    return (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') ||
           c == '_' || c == '.';
}

void lex_start(Lexer *lx, const Source *src, size_t line)
{
    *lx = (Lexer){ .src = src, .line = line };
    lex_next(lx);
}

void lex_next(Lexer *lx)
{
    size_t len, end;
    const char *text = source_line(lx->src, lx->line, &len);

    while (lx->col < len && (text[lx->col] == ' ' || text[lx->col] == '\t'))
        lx->col++;

    Token tok = { .kind = TOK_END };
    end = lx->col;
    if (end < len && text[end] != ';') {
        if (is_word(text[end])) {
            tok.kind = TOK_WORD;
            while (end < len && is_word(text[end]))
                end++;
        } else if (text[end] == '-' && end + 1 < len && text[end + 1] == '>') {
            tok.kind = TOK_ARROW;
            end += 2;
        } else if (text[end] && strchr(":?|,=^[]+-*", text[end])) {
            tok.kind = TOK_PUNCT;
            tok.punct = text[end++];
        } else if (text[end] == '"') {
            const char *close = memchr(text + end + 1, '"', len - end - 1);
            tok.kind = close ? TOK_STRING : TOK_BAD;
            end = close ? (size_t)(close + 1 - text) : len;
        } else if (text[end] == '\'') {
            // Up to the closing quote; a backslash hides the next character. The
            // assembler checks that there is one character or one escape.
            size_t close = end + 1;
            while (close < len && text[close] != '\'')
                close += text[close] == '\\' && close + 1 < len ? 2 : 1;
            tok.kind = close < len ? TOK_CHAR : TOK_BAD;
            end = close < len ? close + 1 : len;
        } else {
            tok.kind = TOK_BAD;
            end++;
            while (end < len && ((unsigned char)text[end] & 0xC0) == 0x80)
                end++;          // rest of a UTF-8 character
        }
    }
    tok.at = (Span){ lx->src, lx->line, lx->col, end - lx->col };
    lx->col = end;
    lx->tok = tok;
}

const char *token_text(const Token *tok)
{
    static char text[48];

    if (tok->kind == TOK_END)
        return "the end of the line";
    snprintf(text, sizeof text, "`%.*s`%s", tok->at.len > 40 ? 40 : (int)tok->at.len,
             span_text(tok->at), tok->at.len > 40 ? "..." : "");
    return text;
}
