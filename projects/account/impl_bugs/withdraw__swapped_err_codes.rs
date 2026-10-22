// bug: error codes swapped: frozen -> 1, insufficient funds -> 2
// witness: withdraw(&{id 0, balance 0, limit 0, frozen 1}, 5, &err): C sets err = 2
fn withdraw(a: &mut Account, amount: i32) -> Result<(), i32> {
    if !can_withdraw(a, amount) {
        return Err(if a.frozen { 1 } else { 2 });
    }
    a.balance -= amount;
    Ok(())
}
