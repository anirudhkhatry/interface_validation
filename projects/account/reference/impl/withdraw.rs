fn withdraw(a: &mut Account, amount: i32) -> Result<(), i32> {
    if !can_withdraw(a, amount) {
        return Err(if a.frozen { 2 } else { 1 });
    }
    a.balance -= amount;
    Ok(())
}
