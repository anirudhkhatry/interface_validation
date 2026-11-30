/* Excerpt of c/coroutine.c: coroutine_running (verbatim body). struct schedule is PROJECTED onto
 * its integer fields: `char stack[STACK_SIZE]`, `ucontext_t main` (libc type; the verbatim struct
 * is a parse error for the front end) and `struct coroutine **co` (pointer to pointers: "struct
 * field of type void**" even when ucontext_t is replaced) are removed. coroutine_running reads only
 * `running`. Every other function is out of the subset (see NOTES). */
#define COROUTINE_DEAD 0
#define COROUTINE_READY 1
#define COROUTINE_RUNNING 2
#define COROUTINE_SUSPEND 3

struct schedule {
	int nco;
	int cap;
	int running;
};

int 
coroutine_running(struct schedule * S) {
	return S->running;
}
