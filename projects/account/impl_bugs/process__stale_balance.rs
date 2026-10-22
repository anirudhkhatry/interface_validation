// bug: new balance read before the withdrawal (stale copy)
// witness: process(&{id 0, balance 100, limit 0, frozen 0}, 10, &err, &nb): C nb = 89
fn process(a: &mut Account, amount: i32) -> Result<i32, i32> {
    let before = a.balance;
    let total = total_cost(amount);
    withdraw(a, total)?;
    Ok(before)
}
