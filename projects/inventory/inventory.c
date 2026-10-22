/* Inventory audit: an item's stock value, low-stock check, category discount
 * (status + out-parameter), restocking through a struct pointer. */

struct item { int id; unsigned qty; unsigned price; int category; };

struct item clamp_qty(struct item it, unsigned cap) {
    if (it.qty > cap)
        it.qty = cap;
    return it;
}

unsigned line_value(struct item it) {
    return it.qty * it.price;          /* unsigned: wraps modulo 2^32 */
}

int is_low(struct item it, unsigned threshold) {
    return it.qty < threshold;
}

/* Returns 1 and writes the discount (a tenth of the line value) for category 3;
 * otherwise returns 0 and leaves *out unchanged. */
//@ requires valid(out, 1)
int discount(struct item it, unsigned *out) {
    if (it.category == 3) {
        *out = line_value(it) / 10u;
        return 1;
    }
    return 0;
}

//@ requires valid(it, 1)
void restock(struct item *it, unsigned n) {
    it->qty = it->qty + n;              /* unsigned: wraps */
}

/* Entry point: -1 = low stock, 1 = discounted (value = discount), 0 = normal (value = line value). */
//@ requires valid(value, 1)
int audit(struct item it, unsigned threshold, unsigned *value) {
    struct item c = clamp_qty(it, 1000u);
    *value = line_value(c);
    if (is_low(c, threshold))
        return -1;
    if (discount(c, value))
        return 1;
    return 0;
}
