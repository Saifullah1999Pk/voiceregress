# Feature Specification: Names and addresses the agent captured

**Feature Branch**: `030-names-from-arguments`
**Created**: 2026-12-31
**Status**: Draft (Milestone 30)
**Input**: The README's "not yet" list: "Find names, or addresses you gave no pattern for." Import replaces phone numbers
and what the project's own patterns match; a caller's name or address stays in the stored call, the drafted tests and
anything published from them. A pattern cannot list every name. But an agent that takes a booking or an order passes
the caller's name, address or email to a tool (`book(customer_name="Sara Malik", ...)`): the call itself says which
words are personal, and where.

## User Scenarios & Testing

### User Story 1 - The names a tool was given are gone from the call (Priority: P1)

A developer imports a call in which the caller gave their name and address and the agent booked with them. The stored
call holds `[name-A]` and `[address-A]` wherever those were: in the caller's and the agent's lines, the tool's
arguments and its result. The caller's first name said alone ("Thanks, Sara") is `[name-A]` too.

1. **Given** a tool call with `customer_name: "Sara Malik"`, **When** the call is imported, **Then** "Sara Malik",
   "sara malik", "Sara" and "Malik" are `[name-A]` in every text of the call, and the argument is `[name-A]`.
2. **Given** `arguments: {}`, **Then** nothing is replaced this way.
3. **Given** a project's own argument names (`patient: [patient_full_name]`), **Then** those are replaced with
   `[patient-A]`.

## Requirements

- **FR-001** (as amended by the review): `redact.arguments` maps a kind of personal data to the tool-argument names
  that hold it, added to the usual ones (`default_arguments: false` leaves them out). The usual ones are
  `name: [customer_name, caller_name, full_name, first_name, last_name, contact_name]` (not a bare `name`, which a
  tool may use for a thing), `address: [address, street_address, home_address]`, `email: [email, email_address]`.
  Kinds follow the rules of `patterns` kinds; `phone`, or one argument under two kinds, is refused.
- **FR-002** (as amended by the reviews): Import first collects, from every tool call's arguments at any depth, each
  string value of a named argument (trimmed, at least 2 characters, with a letter, not a placeholder,
  and for a name not only titles). Each value is
  then replaced wherever it stands as whole words in any text the call's redaction reads (case ignored, and whatever
  stands between its words), as written and as the patterns and phone numbers leave it, with one label per value. For
  kind `name`, each word of the value (at least 2 letters, not a title, particle or placeholder word) is replaced too,
  with the value's label. Longer values go before shorter ones. This runs after the patterns and phone numbers and
  never cuts into a label.
- **FR-003**: `import` counts these replacements with the others; a call with none is unchanged.
- **FR-004**: README "Personal data" and the "not yet" list; configuration description.

## Success Criteria

- **SC-001**: A call where the caller says a name and an address as the agent then books them imports with no trace
  of either in its text.
- **SC-002**: Tests drafted from it still verify against it: the model sees the label in the caller's line and is
  judged on the label in the tool call.

## Assumptions and limits

- A name the agent never passed to a tool, or one the recogniser heard differently from what the tool got ("Sarah"
  for "Sara"), stays. A word of a name that is also a common word ("Will", "May") is replaced wherever it stands:
  a doubt is replaced, as with phone numbers.
- A call imported before keeps its text; import it again to redact it.

## Review

0 critical, 5 important, 12 minor. Fixed: the values are replaced last, after the patterns and phone numbers, and
never inside a label (a name took the spoken "oh" of a phone number, and name words nested inside labels); a value
that says no name was given is left, and a name's titles and particles are not replaced alone; punctuation between a
value's words may differ; a project's argument names add to the usual ones (`default_arguments: false` leaves those
out), so naming one no longer drops the rest; a kind `phone`, or one argument under two kinds, is refused. Documented
in the README: names spelled out, emails said aloud, accents, names only in results or instructions, and a person's
argument given something else.

Second review: 0 critical, 1 important, 6 minor. Fixed: a value a phone number or a pattern took part of (an address
ending in a phone number, an email with one inside) leaked its rest, since the values went last; each value now also
matches as the patterns and phones leave it, labels and all. Near placeholders ("Unknown Caller"), values with no
letter or only particles, and a name's placeholder words alone are left; a project kind cannot take one of the usual
argument names while they are on; the marks that complete a letter (Indic vowel signs) belong to its word. Accepted
and in the README: a pattern that took part of a name by the words around it can leave that person two labels.

Third check: 0 critical, 2 important, 5 minor. Fixed: a one-word surname that is also a particle ("Le", "Van", "Al")
is replaced as a value again, only titles make a value no name, and "na" and "nil" are no placeholders; a label in a
value's cleaned form stands for any label of its kind (the call may say a number otherwise, with digits after it or
next to another), and a value a pattern took wholly keeps that pattern's label; composed and decomposed accents both
match. Accepted and in the README: a pattern that takes part of a value by the words around it can leave the rest of
an address in the text; label letters follow the order of the captured values.

Fourth check: 0 critical, 2 important, 4 minor; no leak. Fixed: a value's labels stand for any label of their kind
only with two words around them (a value such as "Tel 0300 1234567" took another number's label), the exact cleaned
form still applies; values of filler and placeholder words ("the caller") are left; a surname that is a particle is
replaced after a title ("Ms Le"). Documented: values with a number in them can share a label with another of the same
kind; a one-word particle name is replaced wherever it stands; label letters follow the captured values' order.

Fifth check: 0 critical, 0 important, 3 minor. Fixed: a given name that is also a filler word ("An" of "An Nguyen")
is replaced alone; a particle surname first in a name ("Le Thi Hoa") is replaced after a title. Accepted and in the
README: a value with only one word besides its label keeps the exact form only, so where the call labels its number
otherwise that word can stay (the alternative merged different people's labels); a value of only filler words is
replaced wherever it stands.
