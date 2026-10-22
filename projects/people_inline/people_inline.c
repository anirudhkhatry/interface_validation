/* Variant of projects/people: the greeting is computed inline in `run`, so no target
 * function other than `run` ever needs the name. Used to show a mapping that every
 * per-function check accepts but the global observation check (D) rejects. */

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

//@ requires valid(greeting, 1)
int run(struct record r, unsigned *greeting) {
    struct person p = extract(r);
    *greeting = 1000u + (unsigned)p.name;
    return eligible(p);
}
