/* Bank account withdrawal: status codes + out-parameters in C, Result/bool/&mut in Rust. */

struct account { int id; int balance; int limit; int frozen; };

//@ requires a.balance >= -100000 && a.balance <= 1000000 && a.limit >= 0 && a.limit <= 100000
int available(struct account a) {
    return a.balance + a.limit;
}

int within(int amount, int cap) {
    return amount > 0 && amount <= cap;
}

//@ requires a.balance >= -100000 && a.balance <= 1000000 && a.limit >= 0 && a.limit <= 100000
int can_withdraw(struct account a, int amount) {
    if (a.frozen)
        return 0;
    return within(amount, available(a));
}

//@ requires amount >= -1000000 && amount <= 1000000
int total_cost(int amount) {
    return amount + (amount >= 1000 ? 2 : 1);   /* amount plus a transaction fee */
}

//@ requires valid(a, 1) && valid(err, 1)
//@ requires a->balance >= -100000 && a->balance <= 1000000 && a->limit >= 0 && a->limit <= 100000
int withdraw(struct account *a, int amount, int *err) {
    if (!can_withdraw(*a, amount)) {
        *err = a->frozen ? 2 : 1;      /* 2: frozen, 1: insufficient funds or bad amount */
        return 0;
    }
    a->balance = a->balance - amount;
    *err = 0;
    return 1;
}

//@ requires valid(a, 1) && valid(err, 1) && valid(new_balance, 1)
//@ requires a->balance >= -100000 && a->balance <= 1000000 && a->limit >= 0 && a->limit <= 100000
//@ requires amount >= -1000000 && amount <= 1000000
int process(struct account *a, int amount, int *err, int *new_balance) {
    int total = total_cost(amount);
    int ok = withdraw(a, total, err);
    *new_balance = a->balance;
    return ok;
}
