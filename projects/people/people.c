/* C version of README-2's running example.
 * A record carries an id, an age and an (interned) name; `run` is the entry point:
 * it reports eligibility and writes a greeting code computed from the name. */

struct record { int id; int age; int name; };
struct person { int age; int name; };

struct person extract(struct record r) {
    struct person p;
    p.age = r.age;
    p.name = r.name;
    return p;
}

int eligible(struct person p) {
    return p.age >= 18;
}

unsigned greet(struct person p) {
    return 1000u + (unsigned)p.name;   /* "Hello " + name, as a greeting code */
}

//@ requires valid(greeting, 1)
int run(struct record r, unsigned *greeting) {
    struct person p = extract(r);
    *greeting = greet(p);
    return eligible(p);
}
