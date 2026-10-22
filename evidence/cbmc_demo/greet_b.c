/* the C under test (unchanged) */
struct person { int age; int name; };
unsigned greet(struct person p) { return 1000u + (unsigned)p.name; }

/* the plan's rules, written as C */
struct Person_rs { int age; };                                         /* proposed Rust type: Person { age } */
static struct Person_rs alpha(struct person p) { struct Person_rs r = { p.age }; return r; }
static unsigned beta(unsigned ret) { return ret; }

/* check B by self-composition: same Rust input  =>  same required Rust output */
struct person nondet_person(void);
int main(void) {
  struct person x1 = nondet_person(), x2 = nondet_person();            /* two arbitrary C inputs */
  __CPROVER_assume(alpha(x1).age == alpha(x2).age);                    /* M1 agrees */
  __CPROVER_assert(beta(greet(x1)) == beta(greet(x2)), "check B: greet is realizable");  /* M2 must agree */
  return 0;
}
